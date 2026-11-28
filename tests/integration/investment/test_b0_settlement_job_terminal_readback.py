"""用实际应用角色验证结算 Job 的持久回执与 ACK 恢复。"""

from dataclasses import replace
from uuid import uuid4

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.pool import PoolProxiedConnection

from dayu.investment.domain.identifiers import Principal, TenantId, TenantScope
from dayu.investment.domain.jobs import (
    AttemptReceiptOutcome,
    GenericAttemptReceiptReason,
    JobCancellationRequest,
    JobCompletion,
    JobLeaseLostError,
    JobRepositoryFailureError,
    JobState,
    SafeJobErrorCode,
    build_canonical_document,
    build_generic_attempt_receipt,
)
from dayu.investment.storage._settlement_job_dispatch import complete_settlement_job, settle_claimed_job
from dayu.investment.storage._settlement_job_enqueue import enqueue_settlement_job
from dayu.investment.storage._settlement_job_terminal_readback import (
    SettlementJobCompletionConflict,
    read_completed_settlement_job,
)
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o15_replay_runtime as o15
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as confirmation
from tests.integration.investment.test_b0_native_treatment_lineage import RetainedA2Fill
from tests.integration.investment.test_b0_settlement_job_claim_admission import install_staged_o15_claim_fixture
from tests.integration.investment.test_b0_settlement_job_enqueue import _keys
from tests.integration.investment.test_b0_settlement_job_enqueue import pending_settlement_job as pending_settlement_job
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg
from tests.integration.investment.test_b0_staged_o15_t1_dispatch import install_staged_o15_dispatch_fixture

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


def test_app_recovers_cancelled_settlement_job_receipt_after_lost_completion_ack(
    pending_settlement_job: tuple[Engine, Engine, RetainedA2Fill, PostgresJobStore, TenantScope],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """核对原 O15 提交后真实取消优先和丢失的 Job 提交确认。

    Args:
        pending_settlement_job: 原生 A2 义务和隔离应用数据库。
        monkeypatch: 应用驱动提交确认的合成故障注入。
    Returns:
        无。
    Raises:
        AssertionError: 持久取消回执或已提交经济数据偏离契约。
    """
    admin, app, staged, store, scope = pending_settlement_job
    obligation, identity = _keys(staged)
    confirmation.install_staged_o15_confirmation_fixture(admin)
    install_staged_o15_claim_fixture(admin)
    install_staged_o15_dispatch_fixture(admin)
    job = enqueue_settlement_job(store, scope, obligation, identity)
    with confirmation.staged_system_engine(admin) as system, system.begin() as conn:
        phase.snapshots._set_tenant(conn, staged.obligation["tenant_id"])
        assert conn.execute(confirmation._CONFIRM, staged.obligation).mappings().one()["job_run_id"] == job.job_id
    store = PostgresJobStore(create_platform_session_factory(app), settlement_only=True)
    claim = store.claim(scope, _WORKER)
    assert claim is not None and claim.job_id == job.job_id
    with admin.begin() as conn:
        o15._assert_order_at_cas(conn)
    completion = settle_claimed_job(store, scope, claim)
    keys = {"job_id": claim.job_id, "attempt_id": claim.attempt_id, "fence": claim.lease.fence}
    with admin.begin() as conn:
        o15._assert_committed_settlement(conn, staged.obligation)
        settled = o15._snapshot(conn, staged.obligation)

    cancellation = store.cancel(scope, JobCancellationRequest(job.job_id, "synthetic cancellation after O15"))
    assert cancellation.job_state is JobState.CANCEL_REQUESTED and cancellation.receipt is None
    assert read_completed_settlement_job(store, scope, **keys, result=completion.result, allow_cancelled=True) is None

    original_commit = app.dialect.do_commit
    lost_ack = False

    def lose_ack(connection: PoolProxiedConnection) -> None:
        """在真实取消提交后丢弃应用收到的确认。

        Args:
            connection: 完成事务使用的真实应用连接。
        Returns:
            无。
        Raises:
            OSError: 真实 PostgreSQL 提交后的合成 ACK 丢失。
        """
        nonlocal lost_ack
        assert read_completed_settlement_job(
            store, scope, **keys, result=completion.result, allow_cancelled=True,
        ) is None
        original_commit(connection)
        app.dispose()
        lost_ack = True
        raise OSError("synthetic cancelled settlement Job completion ACK lost")

    with monkeypatch.context() as patch:
        patch.setattr(app.dialect, "do_commit", lose_ack)
        recovered = complete_settlement_job(store, scope, claim.lease, completion)
    assert lost_ack
    assert (recovered.tenant_id, recovered.job_id, recovered.attempt_id) == (
        scope.tenant_id, job.job_id, claim.attempt_id,
    )
    assert recovered.outcome is AttemptReceiptOutcome.CANCELLED
    assert recovered.result is None and recovered.safe_error_code is SafeJobErrorCode.CANCELLED
    assert recovered.receipt == build_generic_attempt_receipt(
        job_id=job.job_id, attempt_id=claim.attempt_id, outcome=AttemptReceiptOutcome.CANCELLED,
        reason=GenericAttemptReceiptReason.CANCEL_INTENT, safe_error_code=SafeJobErrorCode.CANCELLED, result_ref=None,
    )
    assert read_completed_settlement_job(
        store, scope, **keys, result=completion.result, allow_cancelled=True,
    ) == recovered
    with pytest.raises(SettlementJobCompletionConflict):
        read_completed_settlement_job(store, scope, **keys, result=completion.result)
    with pytest.raises(SettlementJobCompletionConflict):
        read_completed_settlement_job(
            store, scope, **{**keys, "fence": claim.lease.fence + 1},
            result=completion.result, allow_cancelled=True,
        )
    with admin.begin() as conn:
        assert o15._snapshot(conn, staged.obligation) == settled
        assert conn.execute(text("""
            SELECT j.state,a.state,l.release_reason,r.outcome,r.safe_error_code,r.result_bytes,r.result_sha256,
                   r.receipt_bytes,r.receipt_sha256,
                   (SELECT array_agg(e.event_type ORDER BY e.sequence_number)
                    FROM dayu_platform.job_events e WHERE (e.tenant_id,e.job_run_id)=(j.tenant_id,j.id)),
                   (SELECT count(*) FROM dayu_platform.job_attempt_receipts same_job
                    WHERE (same_job.tenant_id,same_job.job_run_id)=(j.tenant_id,j.id))
            FROM dayu_platform.job_runs j
            JOIN dayu_platform.job_attempts a ON (a.tenant_id,a.job_run_id)=(j.tenant_id,j.id)
            JOIN dayu_platform.job_leases l ON (l.tenant_id,l.job_run_id,l.attempt_id,l.fence)=(a.tenant_id,a.job_run_id,a.id,a.fence)
            JOIN dayu_platform.job_attempt_receipts r ON (r.tenant_id,r.job_run_id,r.attempt_id)=(a.tenant_id,a.job_run_id,a.id)
            WHERE (j.tenant_id,j.id,a.id)=(CAST(:tenant AS uuid),:job_id,:attempt_id)
        """), {**keys, "tenant": scope.tenant_id.value}).one() == (
            "cancelled", "cancelled", "cancel_intent", "cancelled", "cancelled", None, None,
            recovered.receipt.canonical_bytes, recovered.receipt.sha256,
            ["job_created", "job_claimed", "job_cancel_requested", "job_cancelled"], 1,
        )
