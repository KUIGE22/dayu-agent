"""在真实 PostgreSQL 上核对经济已提交但 Job 尚未完成的恢复。"""

from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.identifiers import Principal, TenantId, TenantScope
from dayu.investment.domain.jobs import (
    AttemptReceiptOutcome,
    AttemptState,
    JobCancellationRequest,
    JobCompletion,
    JobState,
    SafeJobErrorCode,
)
from dayu.investment.storage._settlement_job_dispatch import _commit_claimed_settlement
from dayu.investment.storage._settlement_job_enqueue import enqueue_settlement_job
from dayu.investment.storage._settlement_job_recovery import SettlementJobRecoveryConflict, read_settled_job_outcome
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o15_replay_runtime as o15
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as confirmation
from tests.integration.investment.test_b0_native_treatment_lineage import RetainedA2Fill
from tests.integration.investment.test_b0_o44_planner_bytes import _pinned
from tests.integration.investment.test_b0_settlement_job_claim_admission import install_staged_o15_claim_fixture
from tests.integration.investment.test_b0_settlement_job_enqueue import _keys
from tests.integration.investment.test_b0_settlement_job_enqueue import pending_settlement_job as pending_settlement_job
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg
from tests.integration.investment.test_b0_staged_o15_t1_dispatch import install_staged_o15_dispatch_fixture

pytestmark = pytest.mark.integration

_SOURCE = confirmation._SOURCE.with_name("staged-o15-buy-t1-recovery.sql")
_SHA = "d3200743fe059378de639698b39ede61fa45e3431b8a2253ff7b2063bc06ecb8"
_SIGNATURE = "dayu_platform.read_committed_settlement_continuation_v1(uuid,uuid,uuid,char(64))"
_WORKER = "synthetic-settlement-recovery"
_JOB_TABLES = ("job_runs", "job_attempts", "job_leases", "job_attempt_receipts", "job_events")


def install_staged_o15_recovery_fixture(admin: Engine) -> None:
    """安装固定的恢复候选并核对实际执行授权。

    Args:
        admin: 隔离 PostgreSQL 的管理员引擎。
    Returns:
        无。
    Raises:
        AssertionError: SQL 摘要、函数所有权或角色授权不符。
        DBAPIError: PostgreSQL 安装或目录查询失败。
    """
    with admin.begin() as conn:
        conn.exec_driver_sql(_pinned(_SOURCE, _SHA).decode(), execution_options=archive._NO_PARAMETERS)
        assert conn.execute(text("""
            SELECT p.prosecdef,pg_catalog.pg_get_userbyid(p.proowner),
                   ARRAY(SELECT pg_catalog.pg_get_userbyid(g.grantee) FROM pg_catalog.aclexplode(p.proacl) g
                         WHERE g.privilege_type='EXECUTE' AND g.grantee<>p.proowner ORDER BY 1)
            FROM pg_catalog.pg_proc p WHERE p.oid=pg_catalog.to_regprocedure(:signature)
        """), {"signature": _SIGNATURE}).one() == (True, v6._OWNER, ["dayu_platform_app"])


def _expire_actual_lease(admin: Engine, tenant: UUID, job: UUID, attempt: UUID) -> None:
    """在真实 claim 后缩短合成租约，保留实际 Job、attempt 与 fence。

    Args:
        admin: 隔离数据库管理员引擎。
        tenant: 合成租户。
        job: 实际领取的 Job。
        attempt: 实际领取的 attempt。
    Returns:
        无。
    Raises:
        AssertionError: 时间未经过或租约匹配失败。
        DBAPIError: PostgreSQL 更新时间失败。
    """
    with admin.begin() as conn:
        params = {"tenant": tenant, "job": job, "attempt": attempt}
        assert conn.execute(text("""
            WITH cut AS MATERIALIZED (SELECT clock_timestamp() AS now)
            UPDATE dayu_platform.job_attempts a
            SET lease_expires_at=a.claimed_at+(cut.now-a.claimed_at)/2
            FROM cut
            WHERE (a.tenant_id,a.job_run_id,a.id)=(:tenant,:job,:attempt)
              AND a.state='leased' AND a.claimed_at<cut.now
            RETURNING a.lease_expires_at
        """), params).scalar_one() is not None
        assert conn.execute(text("""
            UPDATE dayu_platform.job_leases l
            SET expires_at=a.lease_expires_at
            FROM dayu_platform.job_attempts a
            WHERE (l.tenant_id,l.job_run_id,l.attempt_id,l.fence)=(a.tenant_id,a.job_run_id,a.id,a.fence)
              AND (a.tenant_id,a.job_run_id,a.id)=(:tenant,:job,:attempt)
              AND l.released_at IS NULL
            RETURNING l.expires_at
        """), params).scalar_one() is not None


def _job_snapshot(admin: Engine, tenant: UUID) -> dict[str, tuple[str, ...]]:
    """从独立连接读回租户的 Job、原回执与事件。

    Args:
        admin: 隔离数据库管理员引擎。
        tenant: 合成租户。
    Returns:
        按表名分组的完整持久行。
    Raises:
        DBAPIError: PostgreSQL 查询失败。
    """
    with admin.begin() as conn:
        return {
            table: tuple(conn.execute(text(f"""
                SELECT row_to_json(x)::text FROM dayu_platform.{table} x WHERE tenant_id=:tenant ORDER BY 1
            """), {"tenant": tenant}).scalars())
            for table in _JOB_TABLES
        }


def _repoint_checkpoint(admin: Engine, tenant: UUID, obligation: UUID, effect_kind: str) -> None:
    """在一次性数据库内切换 Q48 的同范围 Q66 父键并重算原摘要。

    Args:
        admin: 隔离数据库管理员引擎。
        tenant: 合成租户。
        obligation: 同一单位的合成义务。
        effect_kind: 该单位已持久化的 FILL 或 SETTLEMENT。
    Returns:
        无。
    Raises:
        DBAPIError: 原生外键、更新或摘要校验失败。
    """
    params = {"tenant": tenant, "obligation": obligation, "kind": effect_kind}
    with admin.begin() as conn:
        assert conn.execute(text("""
            UPDATE dayu_platform.unit_arm_continuation_checkpoints c
            SET (last_decision_batch_id,last_decision_batch_version,last_decision_batch_sha256,
                 last_unit_id,last_unit_version,last_unit_sha256,last_candidate_id,last_security_id,
                 last_execution_window_id,last_effect_kind,last_effect_ordinal,last_effect_bundle_id,
                 last_effect_bundle_version,last_effect_bundle_sha256)
                = (e.decision_batch_id,e.decision_batch_version,e.decision_batch_sha256,
                   e.unit_id,e.unit_version,e.unit_sha256,e.candidate_id,e.security_id,
                   e.execution_window_id,e.effect_kind,e.effect_ordinal,e.execution_effect_bundle_id,
                   e.effect_bundle_version,e.effect_bundle_sha256)
            FROM dayu_platform.shadow_settlement_obligations o
            JOIN dayu_platform.execution_effect_bundles e
              ON (e.tenant_id,e.decision_batch_id,e.arm_id,e.portfolio_id,e.unit_id,e.execution_window_id)
               = (o.tenant_id,o.decision_batch_id,o.arm_id,o.portfolio_id,o.unit_id,o.execution_window_id)
            WHERE (o.tenant_id,o.obligation_id)=(:tenant,:obligation) AND e.effect_kind=:kind
              AND (c.tenant_id,c.decision_batch_id,c.arm_id,c.portfolio_id,c.unit_id,c.execution_window_id)
               = (o.tenant_id,o.decision_batch_id,o.arm_id,o.portfolio_id,o.unit_id,o.execution_window_id)
              AND c.state='SETTLED'
            RETURNING c.checkpoint_id
        """), params).scalar_one() is not None
        assert conn.execute(text("""
            UPDATE dayu_platform.unit_arm_continuation_checkpoints c
            SET checkpoint_sha256=dayu_platform._normal_settlement_q048_hash_v1_internal(c)
            FROM dayu_platform.shadow_settlement_obligations o
            WHERE (o.tenant_id,o.obligation_id)=(:tenant,:obligation)
              AND (c.tenant_id,c.decision_batch_id,c.arm_id,c.portfolio_id,c.unit_id,c.execution_window_id)
               = (o.tenant_id,o.decision_batch_id,o.arm_id,o.portfolio_id,o.unit_id,o.execution_window_id)
              AND c.last_effect_kind=:kind
            RETURNING c.checkpoint_sha256
        """), params).scalar_one() is not None


@pytest.mark.parametrize(
    ("settled_first", "terminal"),
    (
        (True, JobState.FAILED),
        (True, JobState.CANCELLED),
        (True, JobState.SUCCEEDED),
        (False, JobState.FAILED),
    ),
    ids=("economic-then-expiry", "economic-then-cancel", "economic-and-complete", "expiry-without-economics"),
)
def test_recover_economic_commit_with_original_terminal_job_receipt(
    pending_settlement_job: tuple[Engine, Engine, RetainedA2Fill, PostgresJobStore, TenantScope],
    settled_first: bool,
    terminal: JobState,
) -> None:
    """在真实经济事务与原 Job 终结事务之间模拟进程中断。

    Args:
        pending_settlement_job: 原始父链、真实 PENDING 义务与受限连接。
        settled_first: 是否先提交原 O15 经济事务。
        terminal: 由原 JobStore 产生的预期终态。
    Returns:
        无。
    Raises:
        AssertionError: 经济父链、Job 终态或恢复结果偏离预期。
        DBAPIError: 意外数据库错误。
    """
    admin, app, staged, store, scope = pending_settlement_job
    obligation, identity = _keys(staged)
    tenant = staged.obligation["tenant_id"]
    assert isinstance(tenant, UUID)
    confirmation.install_staged_o15_confirmation_fixture(admin)
    install_staged_o15_dispatch_fixture(admin)
    install_staged_o15_recovery_fixture(admin)
    install_staged_o15_claim_fixture(admin)
    job = enqueue_settlement_job(store, scope, obligation, identity)
    assert read_settled_job_outcome(
        store, scope, obligation_id=obligation, job_id=job.job_id, attempt_id=uuid4(), fence=1, request_identity=identity,
    ) is None
    with confirmation.staged_system_engine(admin) as system, system.begin() as conn:
        phase.snapshots._set_tenant(conn, tenant)
        assert conn.execute(confirmation._CONFIRM, staged.obligation).mappings().one()["job_run_id"] == job.job_id
    store = PostgresJobStore(create_platform_session_factory(app), settlement_only=True)
    claim = store.claim(scope, _WORKER)
    assert claim is not None and claim.job_id == job.job_id
    keys = {
        "obligation_id": obligation, "job_id": claim.job_id, "attempt_id": claim.attempt_id,
        "fence": claim.lease.fence, "request_identity": identity,
    }
    assert read_settled_job_outcome(store, scope, **keys) is None

    result = _commit_claimed_settlement(store, scope, claim).completion_document() if settled_first else None
    with admin.begin() as conn:
        if settled_first:
            o15._assert_committed_settlement(conn, staged.obligation)
        economic_rows = o15._snapshot(conn, staged.obligation)
    assert read_settled_job_outcome(store, scope, **keys) is None

    if terminal is JobState.SUCCEEDED:
        assert result is not None
        receipt = store.complete(scope, claim.lease, JobCompletion(result))
        assert receipt.outcome is AttemptReceiptOutcome.SUCCEEDED and receipt.result == result
    else:
        if terminal is JobState.CANCELLED:
            cancellation = store.cancel(scope, JobCancellationRequest(claim.job_id, "synthetic recovery"))
            assert cancellation.job_state is JobState.CANCEL_REQUESTED and cancellation.receipt is None
        _expire_actual_lease(admin, tenant, claim.job_id, claim.attempt_id)
        before_recover = _job_snapshot(admin, tenant)
        assert PostgresJobStore(create_platform_session_factory(app)).recover(scope) == ()
        assert _job_snapshot(admin, tenant) == before_recover
        (recovered,) = store.recover(scope)
        assert recovered.job_id == claim.job_id and recovered.attempt_id == claim.attempt_id
        assert recovered.job_state is terminal and recovered.receipt is not None
        receipt = recovered.receipt
        assert receipt.result is None
        if terminal is JobState.CANCELLED:
            assert recovered.attempt_state is AttemptState.CANCELLED
            assert receipt.outcome is AttemptReceiptOutcome.CANCELLED
            assert receipt.safe_error_code is SafeJobErrorCode.CANCELLED
        else:
            assert recovered.attempt_state is AttemptState.ABANDONED
            assert receipt.outcome is AttemptReceiptOutcome.FAILED
            assert receipt.safe_error_code is SafeJobErrorCode.RETRY_EXHAUSTED

    blocked = "SETTLEMENT_DISPATCH_CANCELLED" if terminal is JobState.CANCELLED else "SETTLEMENT_CLAIM_LOST"
    with pytest.raises(DBAPIError, match=blocked):
        _commit_claimed_settlement(store, scope, claim)
    job_rows = _job_snapshot(admin, tenant)
    assert len(job_rows["job_attempt_receipts"]) == 1
    assert store.recover(scope) == ()
    app.dispose()
    retained = read_settled_job_outcome(store, scope, **keys)
    if result is None:
        assert retained is None
    else:
        assert retained is not None
        assert retained.settlement == result and retained.receipt == receipt and retained.job_state is terminal
        with pytest.raises(SettlementJobRecoveryConflict):
            read_settled_job_outcome(store, scope, **{**keys, "fence": claim.lease.fence + 1})
        with pytest.raises(SettlementJobRecoveryConflict):
            read_settled_job_outcome(store, scope, **{**keys, "attempt_id": uuid4()})
        with pytest.raises(SettlementJobRecoveryConflict):
            read_settled_job_outcome(store, scope, **{**keys, "request_identity": "0" * 64})
        if terminal is JobState.FAILED:
            _repoint_checkpoint(admin, tenant, obligation, "FILL")
            try:
                with pytest.raises(SettlementJobRecoveryConflict):
                    read_settled_job_outcome(store, scope, **keys)
            finally:
                _repoint_checkpoint(admin, tenant, obligation, "SETTLEMENT")
    assert read_settled_job_outcome(store, scope, **keys) == retained

    other_tenant = uuid4()
    with admin.begin() as conn:
        conn.execute(text("""
            INSERT INTO dayu_platform.organizations (id, slug, display_name, status)
            VALUES (:other, 'settlement-recovery-control', 'Synthetic control tenant', 'active')
        """), {"other": other_tenant})
        assert o15._snapshot(conn, staged.obligation) == economic_rows
    foreign = Principal(tenant_id=TenantId(str(other_tenant)), user_id=_WORKER).to_scope()
    assert read_settled_job_outcome(store, foreign, **keys) is None
    assert _job_snapshot(admin, tenant) == job_rows
