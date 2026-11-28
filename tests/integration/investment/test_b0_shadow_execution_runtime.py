"""真实应用 JobStore 经公开 v6 完成影子经济和原 attempt 回执。"""

from dataclasses import replace
from datetime import datetime, timedelta
from json import loads
from uuid import UUID

import pytest
from psycopg import Connection as PsycopgConnection, OperationalError
from sqlalchemy import Engine, PoolProxiedConnection, text

from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.domain.jobs import (
    AttemptReceiptOutcome,
    JobCancellationRequest,
    JobInputError,
    JobLeaseLostError,
    JobRepositoryFailureError,
    SafeJobErrorCode,
)
from dayu.investment.storage._shadow_execution_runtime import (
    SHADOW_EXECUTION_JOB_DESCRIPTOR,
    complete_shadow_execution_job,
    execute_claimed_shadow_request,
)
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_buy_admission_write as admission
from tests.integration.investment import test_b0_buy_combined_public_deployment as public
from tests.integration.investment import test_b0_buy_fill_write as fill
from tests.integration.investment import test_b0_o15_replay_runtime as o15
from tests.integration.investment import test_b0_shadow_buy_locked_capture as locked
from tests.integration.investment import test_b0_shadow_fill_config_source as config
from tests.integration.investment.buy_fill_economic_fixture import seed_buy_fill_unit_policy
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("cancelled", (False, True))
def test_live_claim_executes_public_v6_and_recovers_both_commit_acknowledgements(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch, cancelled: bool,
) -> None:
    """提交经济和终态后分别丢失确认，并从真实原生行收敛。"""
    admin, app = shadow_v6_candidate_pg
    public._install(admin)
    monkeypatch.setattr(config, "_BODY", public._COMBINED_BODY_SHA)
    with admin.connect() as conn:
        stamp = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
    assert isinstance(stamp, datetime)
    due = stamp + timedelta(days=1)
    claim_keys, _, _ = locked._issued_locked_capture(admin, app, next_open=due, source_callback=seed_buy_fill_unit_policy)
    tenant = claim_keys["tenant"]
    assert isinstance(tenant, UUID)
    worker_scope = Principal(tenant_id=TenantId(str(tenant)), user_id="synthetic-fill-source-selection").to_scope()
    store = PostgresJobStore(create_platform_session_factory(app))
    with admin.begin() as conn:
        lease = public._lease(conn, claim_keys)
        o15._seed_pending_job_definition(conn, tenant, UUID(int=1), due, due + timedelta(seconds=30))
        knowledge_scope = dict(conn.execute(text("""
            SELECT tenant_id,experiment_id,experiment_version,experiment_config_sha256
            FROM dayu_platform.shadow_portfolios WHERE tenant_id=:tenant
        """), claim_keys).mappings().one())
        head, _ = o15.seed_settlement_knowledge_genesis(conn, knowledge_scope)
        o15._insert(conn, "settlement_knowledge_heads", head)
    claim = store.heartbeat(worker_scope, lease).claim
    assert claim.descriptor == SHADOW_EXECUTION_JOB_DESCRIPTOR
    before = fill._snapshot(admin)
    with monkeypatch.context() as patch:
        patch.setattr(app, "hide_parameters", False)
        with pytest.raises(JobRepositoryFailureError, match="SHADOW_BUSINESS_UNSAFE_SQL_LOGGING"):
            execute_claimed_shadow_request(store, worker_scope, claim)
    with pytest.raises(JobInputError, match="SHADOW_EXECUTION_INPUT_INVALID"):
        execute_claimed_shadow_request(
            store, worker_scope, replace(claim, descriptor=replace(claim.descriptor, max_attempts=4)),
        )
    assert fill._snapshot(admin) == before

    real_commit = app.dialect.do_commit
    commits: list[int] = []

    def commit_then_lose_first_ack(connection: PoolProxiedConnection) -> None:
        """真实提交完成后一次性丢失确认。"""
        driver = connection.driver_connection
        assert isinstance(driver, PsycopgConnection)
        backend = driver.info.backend_pid
        real_commit(connection)
        commits.append(backend)
        if len(commits) == 1:
            driver.close()
            raise OperationalError("synthetic shadow v6 commit acknowledgement loss")

    with monkeypatch.context() as patch:
        patch.setattr(app.dialect, "do_commit", commit_then_lose_first_ack)
        result = execute_claimed_shadow_request(store, worker_scope, claim)
    assert len(commits) == 2 and commits[0] != commits[1] and result.replayed
    document = result.document
    parsed = loads(document.canonical_bytes)
    assert (parsed["request_id"], parsed["job_run_id"], parsed["tenant_id"]) == (
        str(claim_keys["request"]), str(claim.job_id), str(tenant),
    )
    assert [entry["economic_commit_ordinal"] for entry in parsed["effects"]] == [2, 3]
    assert [(entry["economic_commit_ordinal"], entry["economic_transaction_ordinal"])
            for entry in parsed["transactions"]] == [(2, 0), (3, 0), (3, 1), (3, 2)]
    economics = fill._snapshot(admin)
    assert len(economics[admission._RETAINED]) == len(economics[fill._RETAINED]) == 1
    assert execute_claimed_shadow_request(store, worker_scope, claim) == result

    if cancelled:
        store.cancel(worker_scope, JobCancellationRequest(claim.job_id, "synthetic cancellation after public v6"))
    commits.clear()
    with monkeypatch.context() as patch:
        patch.setattr(app.dialect, "do_commit", commit_then_lose_first_ack)
        receipt = complete_shadow_execution_job(store, worker_scope, claim, result)
    assert len(commits) == 1
    assert (receipt.tenant_id, receipt.job_id, receipt.attempt_id) == (claim.tenant_id, claim.job_id, claim.attempt_id)
    if cancelled:
        assert receipt.outcome is AttemptReceiptOutcome.CANCELLED
        assert receipt.safe_error_code is SafeJobErrorCode.CANCELLED and receipt.result is None
    else:
        assert receipt.outcome is AttemptReceiptOutcome.SUCCEEDED
        assert receipt.safe_error_code is None and receipt.result == document
    assert complete_shadow_execution_job(store, worker_scope, claim, result) == receipt
    with pytest.raises(JobLeaseLostError, match="SHADOW_CLAIM_LOST"):
        execute_claimed_shadow_request(store, worker_scope, claim)
    assert fill._snapshot(admin) == economics
