"""用真实应用 JobStore 验证待结算入队与独立 ACK 恢复。"""

from collections.abc import Iterator
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.pool import PoolProxiedConnection

from dayu.investment.domain.identifiers import Principal, TenantId, TenantScope
from dayu.investment.domain.jobs import JobRepositoryFailureError
from dayu.investment.storage._settlement_job_enqueue import (
    SHADOW_SETTLEMENT_JOB_DESCRIPTOR,
    SettlementJobIdentityError,
    enqueue_settlement_job,
)
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_o15_replay_runtime as o15
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o14_t1_parent as o14
from tests.integration.investment import test_b0_staged_o15_t1_obligation as pending
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_native_treatment_lineage import RetainedA2Fill, seed_retained_a2_fill
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg

pytestmark = pytest.mark.integration


@pytest.fixture
def pending_settlement_job(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> Iterator[tuple[Engine, Engine, RetainedA2Fill, PostgresJobStore, TenantScope]]:
    """实际 staged O14/O15 写入 PENDING，留下未入队的真实义务。"""
    admin, app = shadow_v6_candidate_pg
    yield stage_pending_settlement_job(admin, app)


def stage_pending_settlement_job(
    admin: Engine, app: Engine, *, research_installed: bool = False,
) -> tuple[Engine, Engine, RetainedA2Fill, PostgresJobStore, TenantScope]:
    """为指定隔离库建立待确认义务。输入为隔离引擎及研究例程状态，写入失败时传播异常。"""
    o14.install_staged_o14_fixture(admin)
    pending._install(admin)
    staged = seed_retained_a2_fill(
        admin, app, stage_t1_parent=o14.stage_t1_parent_with_mutation_checks, research_installed=research_installed,
        pending_owner=o15.PendingT1OwnerFixture(
            pending._prepare,
            _create_with_owner,
        ),
    )
    tenant = staged.obligation["tenant_id"]
    assert isinstance(tenant, UUID)
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id="synthetic-settlement-application").to_scope()
    return admin, app, staged, PostgresJobStore(create_platform_session_factory(app)), scope


def _create_with_owner(
    conn: Connection, obligation: Row, posts: tuple[Row, ...],
) -> Row:
    """在候选写入事务使用既有私有 O15 入口。"""
    conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
    actual = pending._create(conn, obligation, posts)
    conn.exec_driver_sql("RESET ROLE")
    return {**obligation, **actual}


def _keys(staged: RetainedA2Fill) -> tuple[UUID, str]:
    """返回已经持久化的 generation 0 义务身份。"""
    obligation = staged.obligation["obligation_id"]
    identity = staged.obligation["continuation_request_identity_sha256"]
    assert isinstance(obligation, UUID) and isinstance(identity, str)
    return obligation, identity


def test_enqueue_settlement_job_recovers_actual_lost_commit_and_reuses_original_identity(
    pending_settlement_job: tuple[Engine, Engine, RetainedA2Fill, PostgresJobStore, TenantScope],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """实际提交 Job 和原 event，失去 ACK 后按同一冻结 Q21 重放。"""
    admin, app, staged, store, scope = pending_settlement_job
    obligation, identity = _keys(staged)
    with pytest.raises(SettlementJobIdentityError):
        enqueue_settlement_job(store, scope, obligation, "0" * 64)
    foreign = Principal(tenant_id=TenantId(str(uuid4())), user_id="synthetic-settlement-application").to_scope()
    with pytest.raises(JobRepositoryFailureError):
        enqueue_settlement_job(store, foreign, obligation, identity)
    old_commit = app.dialect.do_commit

    def lose_ack(connection: PoolProxiedConnection) -> None:
        """提交到 PostgreSQL 后仅让这个应用连接回报失败。"""
        old_commit(connection)
        raise OSError("synthetic settlement Job enqueue ACK lost")

    with monkeypatch.context() as patch, pytest.raises(JobRepositoryFailureError):
        patch.setattr(app.dialect, "do_commit", lose_ack)
        enqueue_settlement_job(store, scope, obligation, identity)
    app.dispose()
    retained = enqueue_settlement_job(store, scope, obligation, identity)
    assert retained.descriptor == SHADOW_SETTLEMENT_JOB_DESCRIPTOR
    assert retained == store.get_by_idempotency_key(
        scope, descriptor=retained.descriptor, idempotency_key=retained.idempotency_key,
    )
    with admin.begin() as conn:
        assert conn.execute(text("""
            SELECT j.id, j.original_available_at, j.request_fingerprint,
                   array_agg(e.event_type ORDER BY e.sequence_number), o.enqueue_state, o.row_version
            FROM dayu_platform.job_runs j
            JOIN dayu_platform.job_events e ON (e.tenant_id, e.job_run_id)=(j.tenant_id, j.id)
            JOIN dayu_platform.shadow_settlement_obligations o ON (o.tenant_id, o.continuation_job_definition_id,
                   o.continuation_job_idempotency_key)=(j.tenant_id, j.definition_id, j.idempotency_key)
            WHERE o.tenant_id=:tenant_id AND o.obligation_id=:obligation_id
            GROUP BY j.id, j.original_available_at, j.request_fingerprint, o.enqueue_state, o.row_version
        """), staged.obligation).one() == (
            retained.job_id, retained.original_available_at, retained.request_fingerprint, ["job_created"], "PENDING", 0,
        )
        conn.execute(text("""
            UPDATE dayu_platform.job_runs SET available_at=original_available_at+interval '1 second'
            WHERE tenant_id=:tenant_id AND id=:job_id
        """), {**staged.obligation, "job_id": retained.job_id})
    assert enqueue_settlement_job(store, scope, obligation, identity) == retained
