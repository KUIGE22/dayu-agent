"""用实际应用角色验证结算 Job 的持久回执与 ACK 恢复。"""

from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.pool import PoolProxiedConnection

from dayu.investment.domain.identifiers import Principal, TenantId, TenantScope
from dayu.investment.domain.jobs import (
    AttemptReceiptOutcome,
    JobCompletion,
    JobLeaseLostError,
    JobRepositoryFailureError,
    build_canonical_document,
)
from dayu.investment.storage._settlement_job_enqueue import enqueue_settlement_job
from dayu.investment.storage._settlement_job_terminal_readback import (
    SettlementJobCompletionConflict,
    read_completed_settlement_job,
)
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as confirmation
from tests.integration.investment.test_b0_native_treatment_lineage import RetainedA2Fill
from tests.integration.investment.test_b0_settlement_job_claim_admission import install_staged_o15_claim_fixture
from tests.integration.investment.test_b0_settlement_job_enqueue import _keys
from tests.integration.investment.test_b0_settlement_job_enqueue import pending_settlement_job as pending_settlement_job
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg

pytestmark = pytest.mark.integration

_WORKER = "synthetic-settlement-terminal-readback"
_RESULT_SCHEMA = "investment.shadow-settlement-terminal-readback-test"


def test_app_recovers_original_settlement_job_receipt_after_lost_completion_ack(
    pending_settlement_job: tuple[Engine, Engine, RetainedA2Fill, PostgresJobStore, TenantScope],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """用合成义务、应用仓储与提交故障核对原回执及读回隔离性。

    Args:
        pending_settlement_job: 真实 O15 PENDING 与隔离应用数据库。
        monkeypatch: PostgreSQL 客户端提交故障注入。
    Returns:
        无。
    Raises:
        AssertionError: 丢失 ACK 或持久回执行为偏离契约。
    """
    admin, app, staged, store, scope = pending_settlement_job
    obligation, identity = _keys(staged)
    confirmation.install_staged_o15_confirmation_fixture(admin)
    install_staged_o15_claim_fixture(admin)
    job = enqueue_settlement_job(store, scope, obligation, identity)
    with confirmation.staged_system_engine(admin) as system, system.begin() as conn:
        phase.snapshots._set_tenant(conn, staged.obligation["tenant_id"])
        assert conn.execute(confirmation._CONFIRM, staged.obligation).mappings().one()["job_run_id"] == job.job_id
    store = PostgresJobStore(create_platform_session_factory(app), settlement_only=True)
    claim = store.claim(scope, _WORKER)
    assert claim is not None and claim.job_id == job.job_id
    result = build_canonical_document({"settled": True}, schema_name=_RESULT_SCHEMA, schema_version=1)
    completion = JobCompletion(result)
    keys = {"job_id": claim.job_id, "attempt_id": claim.attempt_id, "fence": claim.lease.fence}
    assert read_completed_settlement_job(store, scope, **keys, result=result) is None

    original_commit = app.dialect.do_commit

    def reject_commit(connection: PoolProxiedConnection) -> None:
        """在驱动提交前拒绝本次写入。

        Args:
            connection: 正在提交的应用驱动连接。
        Returns:
            无。
        Raises:
            OSError: 合成的提交前故障。
        """
        assert connection.driver_connection is not None
        raise OSError("synthetic settlement Job completion failed before commit")

    with monkeypatch.context() as patch, pytest.raises(JobRepositoryFailureError):
        patch.setattr(app.dialect, "do_commit", reject_commit)
        store.complete(scope, claim.lease, completion)
    assert read_completed_settlement_job(store, scope, **keys, result=result) is None

    def lose_ack(connection: PoolProxiedConnection) -> None:
        """先真正提交 PostgreSQL，再让应用调用失去 ACK。

        Args:
            connection: 正在提交的应用驱动连接。
        Returns:
            无。
        Raises:
            OSError: 已提交的合成 ACK 丢失。
        """
        assert read_completed_settlement_job(store, scope, **keys, result=result) is None
        original_commit(connection)
        raise OSError("synthetic settlement Job completion ACK lost")

    with monkeypatch.context() as patch, pytest.raises(JobRepositoryFailureError):
        patch.setattr(app.dialect, "do_commit", lose_ack)
        store.complete(scope, claim.lease, completion)

    app.dispose()
    retained = read_completed_settlement_job(store, scope, **keys, result=result)
    assert retained is not None and retained.outcome is AttemptReceiptOutcome.SUCCEEDED
    assert retained.result == result
    assert read_completed_settlement_job(store, scope, **keys, result=result) == retained
    with pytest.raises(JobLeaseLostError):
        store.complete(scope, claim.lease, completion)
    with pytest.raises(SettlementJobCompletionConflict):
        read_completed_settlement_job(store, scope, **{**keys, "fence": claim.lease.fence + 1}, result=result)
    different = build_canonical_document({"settled": False}, schema_name=_RESULT_SCHEMA, schema_version=1)
    with pytest.raises(SettlementJobCompletionConflict):
        read_completed_settlement_job(store, scope, **keys, result=different)
    with pytest.raises(SettlementJobCompletionConflict):
        read_completed_settlement_job(store, scope, **keys, result=replace(result, sha256="0" * 64))

    other_tenant = uuid4()
    with admin.begin() as conn:
        conn.execute(text("""
            INSERT INTO dayu_platform.organizations (id, slug, display_name, status)
            VALUES (:other, 'settlement-receipt-control', 'Synthetic control tenant', 'active')
        """), {"other": other_tenant})
        persisted = conn.execute(text("""
            SELECT r.receipt_bytes, r.receipt_sha256, r.result_bytes, r.result_sha256,
                   (SELECT array_agg(e.event_type ORDER BY e.sequence_number)
                    FROM dayu_platform.job_events e
                    WHERE (e.tenant_id, e.job_run_id)=(r.tenant_id, r.job_run_id))
            FROM dayu_platform.job_attempt_receipts r
            WHERE r.tenant_id=:tenant AND r.job_run_id=:job_id
        """), {"tenant": retained.tenant_id.value, "job_id": claim.job_id}).one()
        assert persisted == (
            retained.receipt.canonical_bytes, retained.receipt.sha256, result.canonical_bytes,
            result.sha256, ["job_created", "job_claimed", "job_completed"],
        )
    foreign = Principal(tenant_id=TenantId(str(other_tenant)), user_id=_WORKER).to_scope()
    assert read_completed_settlement_job(store, foreign, **keys, result=result) is None
