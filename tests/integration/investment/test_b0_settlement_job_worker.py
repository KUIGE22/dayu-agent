"""真实领取、受保护结算与原完成回执的隔离恢复回归。"""

from dataclasses import replace
from uuid import UUID

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import PoolProxiedConnection

from dayu.investment.domain.identifiers import TenantScope
from dayu.investment.domain.jobs import AttemptReceiptOutcome, build_canonical_document
from dayu.investment.storage._settlement_job_dispatch import execute_claimed_settlement
from dayu.investment.storage._settlement_job_enqueue import enqueue_settlement_job
from dayu.investment.storage._settlement_job_terminal_readback import read_completed_settlement_job
from dayu.investment.storage._shadow_settlement_readback import read_shadow_settlement
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o15_replay_runtime as o15
from tests.integration.investment.test_b0_native_treatment_lineage import RetainedA2Fill
from tests.integration.investment.test_b0_settlement_job_claim_admission import install_staged_o15_claim_fixture
from tests.integration.investment.test_b0_settlement_job_enqueue import _keys
from tests.integration.investment.test_b0_settlement_job_enqueue import pending_settlement_job as pending_settlement_job
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg
from tests.integration.investment.test_b0_staged_o15_t1_confirmation import (
    _CONFIRM,
    install_staged_o15_confirmation_fixture,
    staged_system_engine,
)
from tests.integration.investment.test_b0_staged_o15_t1_dispatch import install_staged_o15_dispatch_fixture

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("lose_acks", (True, False), ids=("independent-ack-loss", "normal-dispatch"))
def test_due_claim_dispatches_original_o15_and_persists_job_completion(
    pending_settlement_job: tuple[Engine, Engine, RetainedA2Fill, PostgresJobStore, TenantScope],
    monkeypatch: pytest.MonkeyPatch,
    lose_acks: bool,
) -> None:
    """真实 claim 结算，按相同 lease 恢复经济提交并核对独立 Job 完成。"""
    admin, app, staged, store, scope = pending_settlement_job
    obligation, identity = _keys(staged)
    tenant = staged.obligation["tenant_id"]
    assert isinstance(tenant, UUID)
    install_staged_o15_confirmation_fixture(admin)
    install_staged_o15_dispatch_fixture(admin)
    install_staged_o15_claim_fixture(admin)
    job = enqueue_settlement_job(store, scope, obligation, identity)
    with staged_system_engine(admin) as system, system.begin() as conn:
        phase.snapshots._set_tenant(conn, tenant)
        confirmed = conn.execute(_CONFIRM, staged.obligation).mappings().one()
        assert confirmed["job_run_id"] == job.job_id
    store = PostgresJobStore(create_platform_session_factory(app), settlement_only=True)
    claim = store.claim(scope, "synthetic-settlement-worker")
    assert claim is not None and claim.job_id == job.job_id
    with admin.begin() as conn:
        o15._assert_order_at_cas(conn)
        before = o15._snapshot(conn, staged.obligation)
    wrong_claim = replace(claim, lease=replace(claim.lease, raw_token="0" * 64))
    with pytest.raises(DBAPIError, match="SETTLEMENT_CLAIM_LOST"):
        execute_claimed_settlement(store, scope, wrong_claim)
    with admin.begin() as conn:
        assert o15._snapshot(conn, staged.obligation) == before
        conn.execute(text("""
            SELECT 1 FROM dayu_platform.settlement_knowledge_heads
            WHERE (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
                = (:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
            FOR UPDATE
        """), staged.obligation).one()
        with pytest.raises(DBAPIError, match="could not obtain lock"):
            execute_claimed_settlement(store, scope, claim)
        assert o15._snapshot(conn, staged.obligation) == before

    if lose_acks:
        original_commit = app.dialect.do_commit
        commits = 0

        def lose_ack(conn: PoolProxiedConnection) -> None:
            """丢弃首笔经济提交和第三笔 Job 完成的 ACK，保留第二笔经济重放。"""
            nonlocal commits
            original_commit(conn)
            commits += 1
            if commits == 1:
                with admin.begin() as observer:
                    o15._assert_committed_settlement(observer, staged.obligation)
                app.dispose()
            if commits in (1, 3):
                raise OSError("synthetic claimed settlement ACK loss")

        with monkeypatch.context() as patch:
            patch.setattr(app.dialect, "do_commit", lose_ack)
            receipt = execute_claimed_settlement(store, scope, claim)
        assert commits == 3
    else:
        receipt = execute_claimed_settlement(store, scope, claim)

    assert receipt.outcome is AttemptReceiptOutcome.SUCCEEDED and receipt.result is not None
    assert receipt.job_id == claim.job_id and receipt.attempt_id == claim.attempt_id
    assert read_completed_settlement_job(
        store, scope, job_id=claim.job_id, attempt_id=claim.attempt_id, fence=claim.lease.fence, result=receipt.result,
    ) == receipt
    with pytest.raises(DBAPIError, match="SETTLEMENT_CLAIM_LOST"):
        execute_claimed_settlement(store, scope, claim)
    with admin.begin() as conn:
        o15._assert_committed_settlement(conn, staged.obligation)
        retained = read_shadow_settlement(conn, tenant, obligation)
        assert retained.economic_ordinal == 4 and retained.knowledge_ordinal == 4
        assert receipt.result == build_canonical_document({
            "obligation_id": str(obligation),
            "economic_commit_ordinal": retained.economic_ordinal,
            "economic_manifest_root_sha256": retained.economic_manifest_sha256,
            "economic_commit_sha256": retained.economic_commit_sha256,
            "ledger_transaction_id": str(retained.ledger_transaction_id),
            "transaction_fingerprint": retained.ledger_transaction_sha256,
            "event_ordinal": retained.settlement_event_ordinal,
            "event_sha256": retained.settlement_event_sha256,
            "knowledge_commit_ordinal": retained.knowledge_ordinal,
            "knowledge_commit_sha256": retained.knowledge_commit_sha256,
        }, schema_name="investment.shadow-settlement-result", schema_version=1)
        assert conn.execute(text("""
            SELECT j.state,a.state,l.release_reason,
                   (SELECT array_agg(e.event_type ORDER BY e.sequence_number)
                    FROM dayu_platform.job_events e WHERE (e.tenant_id,e.job_run_id)=(j.tenant_id,j.id)),
                   (SELECT count(*) FROM dayu_platform.job_attempt_receipts r
                    WHERE (r.tenant_id,r.job_run_id,r.attempt_id)=(j.tenant_id,j.id,a.id))
            FROM dayu_platform.job_runs j
            JOIN dayu_platform.job_attempts a ON (a.tenant_id,a.job_run_id)=(j.tenant_id,j.id)
            JOIN dayu_platform.job_leases l ON (l.tenant_id,l.job_run_id,l.attempt_id)=(a.tenant_id,a.job_run_id,a.id)
            WHERE j.tenant_id=:tenant AND j.id=:job AND a.id=:attempt
        """), {"tenant": tenant, "job": claim.job_id, "attempt": claim.attempt_id}).one() == (
            "succeeded", "succeeded", "completion", ["job_created", "job_claimed", "job_completed"], 1,
        )
