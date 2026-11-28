"""用真实 Job 和 SYSTEM 回执验证结算领取隔离。"""

from datetime import datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import Engine, text

from dayu.investment.domain.identifiers import TenantScope
from dayu.investment.domain.jobs import JobEnqueueRequest, JobHandlerDescriptor, build_canonical_document
from dayu.investment.storage._settlement_job_enqueue import SHADOW_SETTLEMENT_JOB_DESCRIPTOR, enqueue_settlement_job
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as confirmation
from tests.integration.investment.test_b0_native_treatment_lineage import RetainedA2Fill
from tests.integration.investment.test_b0_o44_planner_bytes import _pinned
from tests.integration.investment.test_b0_settlement_job_enqueue import _keys
from tests.integration.investment.test_b0_settlement_job_enqueue import pending_settlement_job as pending_settlement_job
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg

pytestmark = pytest.mark.integration

_SOURCE = confirmation._SOURCE.with_name("staged-o15-buy-t1-claim.sql")
_SHA = "311c072fbf2e1265ffa6f2b71367414b684a5365be58390eb3927eff44f3d236"
_SIGNATURE = "dayu_platform.is_settlement_claim_confirmed_v1(uuid,uuid,timestamptz)"
_GENERIC_WORKER = "synthetic-generic-claim"
_SETTLEMENT_WORKER = "synthetic-settlement-qualified-claim"
_CONTROL = JobHandlerDescriptor("FIXTURE_CLAIM_CONTROL", "fixture.claim-control", 1, 1, 30, 30, 900)
_JOB_TABLES = ("job_runs", "job_attempts", "job_leases", "job_attempt_receipts", "job_events")
_JOB_STATE = text("""
    SELECT j.state,j.current_attempt_number,
           (SELECT array_agg(e.event_type ORDER BY e.sequence_number)
            FROM dayu_platform.job_events e WHERE (e.tenant_id,e.job_run_id)=(j.tenant_id,j.id)),
           (SELECT count(*) FROM dayu_platform.job_attempts a
            WHERE (a.tenant_id,a.job_run_id)=(j.tenant_id,j.id)),
           (SELECT count(*) FROM dayu_platform.job_leases l
            WHERE (l.tenant_id,l.job_run_id)=(j.tenant_id,j.id)),
           (SELECT count(*) FROM dayu_platform.job_attempt_receipts r
            WHERE (r.tenant_id,r.job_run_id)=(j.tenant_id,j.id))
    FROM dayu_platform.job_runs j WHERE (j.tenant_id,j.id)=(:tenant,:job)
""")


def install_staged_o15_claim_fixture(admin: Engine) -> None:
    """安装与确认候选配套的领取资格 SQL。

    Args:
        admin: 隔离 PostgreSQL 的管理员引擎。
    Returns:
        无。
    Raises:
        AssertionError: 文件摘要与固定候选不一致。
        DBAPIError: PostgreSQL 安装失败。
    """
    with admin.begin() as conn:
        conn.exec_driver_sql(_pinned(_SOURCE, _SHA).decode(), execution_options=archive._NO_PARAMETERS)
        assert conn.execute(text("""
            SELECT p.prosecdef,p.provolatile,pg_catalog.pg_get_userbyid(p.proowner),
                   ARRAY(SELECT pg_catalog.pg_get_userbyid(g.grantee) FROM pg_catalog.aclexplode(p.proacl) g
                         WHERE g.privilege_type='EXECUTE' AND g.grantee<>p.proowner ORDER BY 1)
            FROM pg_catalog.pg_proc p WHERE p.oid=pg_catalog.to_regprocedure(:signature)
        """), {"signature": _SIGNATURE}).one() == (True, "s", v6._OWNER, ["dayu_platform_app"])


def _enqueue_control(store: PostgresJobStore, scope: TenantScope, now: datetime, key: str) -> UUID:
    """通过真实 JobStore 入队一个已到期的普通合成 Job。

    Args:
        store: 普通应用 Job 仓储。
        scope: 与结算 Job 相同的合成租户。
        now: PostgreSQL 读出的当前 UTC 时间。
        key: 区分同一租户内的两个普通 Job。
    Returns:
        普通 Job 的持久 ID。
    Raises:
        JobInputError: 请求不符合原 Job 契约。
    """
    payload = build_canonical_document(
        {"purpose": "claim-control"}, schema_name=_CONTROL.payload_schema_name,
        schema_version=_CONTROL.payload_schema_version,
    )
    receipt = store.enqueue(scope, JobEnqueueRequest(
        _CONTROL, key, payload, now - timedelta(seconds=1), now + timedelta(minutes=5),
    ))
    return receipt.job_id


def _job_snapshot(admin: Engine, tenant: UUID) -> dict[str, tuple[str, ...]]:
    """从独立连接核对被拒绝的领取没有改变 Job、租约、回执或事件。

    Args:
        admin: 隔离 PostgreSQL 管理员引擎。
        tenant: 合成租户 UUID。
    Returns:
        按表分组的完整持久行。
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


def _assert_conflicting_receipt_blocks_claim(
    admin: Engine, qualified: PostgresJobStore, scope: TenantScope, tenant: UUID, job: UUID,
) -> None:
    """插入可通过物理外键但具有不同请求身份的合成 Q77。

    Args:
        admin: 隔离 PostgreSQL 管理员引擎，用于构造与清理异常事实。
        qualified: 受限应用的专用结算领取仓储。
        scope: 同一合成租户。
        tenant: 该租户的 UUID。
        job: 真实入队并由 SYSTEM 确认的结算 Job。
    Returns:
        无。
    Raises:
        AssertionError: 冲突存在时仍领取，或修改了原 Job。
        DBAPIError: 隔离数据库无法构造或清理冲突。
    """
    params = {"tenant": tenant, "job": job, "conflicting_identity": "f" * 64}
    with admin.begin() as conn:
        conflicting = conn.execute(text("""
            INSERT INTO dayu_platform.settlement_job_request_receipts
            SELECT sealed.*
            FROM dayu_platform.settlement_job_request_receipts r
            CROSS JOIN LATERAL dayu_platform._stage_o15_q77_seal_v1(
                ROW(r.tenant_id,r.job_run_id,r.job_definition_id,r.job_type,r.payload_schema_name,r.payload_schema_version,
                    r.max_attempts,r.retry_base_seconds,r.retry_max_seconds,r.lease_duration_seconds,r.idempotency_key,
                    r.canonical_job_document_schema_name,r.canonical_job_document_schema_version,r.payload_bytes,r.payload_sha256,
                    r.original_available_at,r.deadline_at,r.request_fingerprint,CAST(:conflicting_identity AS char(64)),
                    NULL,r.request_receipt_version,NULL,r.created_at)::dayu_platform.settlement_job_request_receipts
            ) sealed
            WHERE (r.tenant_id,r.job_run_id)=(:tenant,:job)
            RETURNING request_receipt_id
        """), params).scalar_one()
    try:
        before = _job_snapshot(admin, tenant)
        assert qualified.claim(scope, _SETTLEMENT_WORKER) is None
        assert _job_snapshot(admin, tenant) == before
    finally:
        with admin.begin() as conn:
            conn.execute(text("""
                DELETE FROM dayu_platform.settlement_job_request_receipts
                WHERE (tenant_id,job_run_id,request_receipt_id)=(:tenant,:job,:receipt)
            """), {**params, "receipt": conflicting})


def _assert_older_commit_clock_drift_blocks_claim(
    admin: Engine, qualified: PostgresJobStore, scope: TenantScope, tenant: UUID, obligation: UUID,
) -> None:
    """保持原外键，将较早的 CREATED 知识提交时钟与事件错开。

    Args:
        admin: 一次性 PostgreSQL 管理员引擎。
        qualified: 专用结算领取仓储。
        scope: 原合成租户。
        tenant: 该租户的 UUID。
        obligation: 已由 SYSTEM 确认的结算义务。
    Returns:
        无。
    Raises:
        AssertionError: 改变旧时钟后仍领取，或写入原 Job。
        DBAPIError: PostgreSQL 无法构造或清理测试异常。
    """
    params = {"tenant": tenant, "obligation": obligation}
    with admin.begin() as conn:
        original = conn.execute(text("""
            UPDATE dayu_platform.settlement_knowledge_commits k
            SET created_at=e.created_at+interval '1 microsecond'
            FROM dayu_platform.shadow_settlement_obligation_events e
            WHERE (e.tenant_id,e.obligation_id)=(:tenant,:obligation) AND e.event_kind='CREATED'
              AND (k.tenant_id,k.experiment_id,k.experiment_version,k.knowledge_commit_ordinal,
                   k.knowledge_manifest_root_sha256,k.knowledge_commit_sha256,k.created_at)
               = (e.tenant_id,e.experiment_id,e.experiment_version,e.knowledge_commit_ordinal,
                   e.knowledge_manifest_root_sha256,e.knowledge_commit_sha256,e.created_at)
            RETURNING k.experiment_id,k.experiment_version,k.knowledge_commit_ordinal,e.created_at
        """), params).one()
    try:
        before = _job_snapshot(admin, tenant)
        assert qualified.claim(scope, _SETTLEMENT_WORKER) is None
        assert _job_snapshot(admin, tenant) == before
    finally:
        with admin.begin() as conn:
            conn.execute(text("""
                UPDATE dayu_platform.settlement_knowledge_commits SET created_at=:created_at
                WHERE (tenant_id,experiment_id,experiment_version,knowledge_commit_ordinal)
                    =(:tenant,:experiment_id,:experiment_version,:knowledge_commit_ordinal)
                RETURNING knowledge_commit_ordinal
            """), {"tenant": tenant, **original._mapping}).scalar_one()


def test_only_qualified_worker_claims_after_committed_system_confirmation(
    pending_settlement_job: tuple[Engine, Engine, RetainedA2Fill, PostgresJobStore, TenantScope],
) -> None:
    """用独立应用连接跨越 Q77 提交，核对两条领取路由和唯一实际 attempt。

    Args:
        pending_settlement_job: 原生 A2 FILL、PENDING 义务和受限应用仓储。
    Returns:
        无。
    Raises:
        AssertionError: 领取资格、事务可见性或原 Job 持久行偏离契约。
        DBAPIError: 意外 PostgreSQL 错误。
    """
    admin, app, staged, generic, scope = pending_settlement_job
    obligation, identity = _keys(staged)
    tenant = staged.obligation["tenant_id"]
    assert isinstance(tenant, UUID)
    confirmation.install_staged_o15_confirmation_fixture(admin)
    install_staged_o15_claim_fixture(admin)
    qualified = PostgresJobStore(create_platform_session_factory(app), settlement_only=True)
    settlement = enqueue_settlement_job(generic, scope, obligation, identity)
    params = {"tenant": tenant, "job": settlement.job_id}
    with admin.begin() as conn:
        now = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
        assert isinstance(now, datetime)
        assert settlement.original_available_at <= now < settlement.deadline_at
        assert conn.execute(_JOB_STATE, params).one() == ("ready", 0, ["job_created"], 0, 0, 0)

    before = _job_snapshot(admin, tenant)
    assert generic.claim(scope, _GENERIC_WORKER) is None
    assert qualified.claim(scope, _SETTLEMENT_WORKER) is None
    assert _job_snapshot(admin, tenant) == before
    with confirmation.staged_system_engine(admin) as system, system.begin() as conn:
        phase.snapshots._set_tenant(conn, tenant)
        confirmed = conn.execute(confirmation._CONFIRM, staged.obligation).mappings().one()
        assert confirmed["job_run_id"] == settlement.job_id
        assert qualified.claim(scope, _SETTLEMENT_WORKER) is None
        assert _job_snapshot(admin, tenant) == before

    with admin.begin() as conn:
        assert conn.execute(text("""
            SELECT o.enqueue_state,r.request_receipt_id,r.request_identity_sha256
            FROM dayu_platform.shadow_settlement_obligations o
            JOIN dayu_platform.settlement_job_request_receipts r
              ON (r.tenant_id,r.job_run_id,r.request_receipt_id,r.request_receipt_sha256)
               = (o.tenant_id,o.continuation_job_run_id,o.job_request_receipt_id,o.job_request_receipt_sha256)
            WHERE (o.tenant_id,o.obligation_id)=(:tenant,:obligation)
        """), {**params, "obligation": obligation}).one() == ("CONFIRMED", confirmed["request_receipt_id"], identity)
    assert generic.claim(scope, _GENERIC_WORKER) is None
    assert _job_snapshot(admin, tenant) == before
    _assert_conflicting_receipt_blocks_claim(admin, qualified, scope, tenant, settlement.job_id)
    _assert_older_commit_clock_drift_blocks_claim(admin, qualified, scope, tenant, obligation)

    control = _enqueue_control(generic, scope, now, "synthetic-claim-admission-control")
    ordinary = generic.claim(scope, _GENERIC_WORKER)
    assert ordinary is not None and ordinary.job_id == control
    assert generic.claim(scope, _GENERIC_WORKER) is None

    with admin.begin() as conn:
        conn.execute(text("""
            UPDATE dayu_platform.job_runs SET available_at=clock_timestamp()+interval '1 minute'
            WHERE (tenant_id,id)=(:tenant,:job) AND clock_timestamp()+interval '1 minute'<deadline_at
            RETURNING id
        """), params).scalar_one()
    delayed = _job_snapshot(admin, tenant)
    assert qualified.claim(scope, _SETTLEMENT_WORKER) is None
    assert _job_snapshot(admin, tenant) == delayed
    with admin.begin() as conn:
        conn.execute(text("""
            UPDATE dayu_platform.job_runs SET available_at=original_available_at
            WHERE (tenant_id,id)=(:tenant,:job)
            RETURNING id
        """), params).scalar_one()

    claim = qualified.claim(scope, _SETTLEMENT_WORKER)
    assert claim is not None and claim.job_id == settlement.job_id
    assert claim.descriptor == settlement.descriptor and claim.payload == settlement.payload
    assert claim.lease.fence == 1
    assert qualified.claim(scope, _SETTLEMENT_WORKER) is None
    assert generic.claim(scope, _GENERIC_WORKER) is None

    exclusive_control = _enqueue_control(generic, scope, now, "synthetic-claim-exclusivity-control")
    with admin.begin() as conn:
        assert conn.execute(_JOB_STATE, params).one() == ("leased", 1, ["job_created", "job_claimed"], 1, 1, 0)
    assert qualified.claim(scope, _SETTLEMENT_WORKER) is None
    ordinary = generic.claim(scope, _GENERIC_WORKER)
    assert ordinary is not None and ordinary.job_id == exclusive_control

    descriptor = SHADOW_SETTLEMENT_JOB_DESCRIPTOR
    expired = generic.enqueue(scope, JobEnqueueRequest(
        descriptor, "synthetic-expired-before-confirmation",
        build_canonical_document({"purpose": "expired-control"}, schema_name=descriptor.payload_schema_name,
                                 schema_version=descriptor.payload_schema_version),
        now - timedelta(minutes=2), now - timedelta(minutes=1),
    ))
    expired_params = {"tenant": tenant, "job": expired.job_id}
    assert generic.claim(scope, _GENERIC_WORKER) is None
    with admin.begin() as conn:
        assert conn.execute(_JOB_STATE, expired_params).one() == ("ready", 0, ["job_created"], 0, 0, 0)
    assert qualified.claim(scope, _SETTLEMENT_WORKER) is None
    with admin.begin() as conn:
        assert conn.execute(_JOB_STATE, expired_params).one() == (
            "failed", 0, ["job_created", "job_deadline_exceeded"], 0, 0, 0,
        )
