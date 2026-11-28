"""在隔离 PostgreSQL 验证原子 Job 入队与 v6 签发。"""

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import timedelta
from queue import Queue
from secrets import token_urlsafe
from threading import Event
from time import monotonic, sleep
from uuid import UUID, uuid4

import pytest
from psycopg import Connection as PsycopgConnection
from psycopg import OperationalError
from sqlalchemy import Connection, Engine, PoolProxiedConnection, create_engine, event, text
from sqlalchemy.engine.interfaces import DBAPICursor, ExecutionContext
from sqlalchemy.orm import sessionmaker

from dayu.investment.domain.identifiers import Principal, TenantId, TenantScope
from dayu.investment.domain.jobs import JobRepositoryFailureError, JobStateConflictError
from dayu.investment.storage._shadow_execution_issue import IssuedShadowExecution, issue_shadow_execution_request
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_fill_config_binding as binding
from tests.integration.investment import test_b0_shadow_fill_config_source as config
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters

pytestmark = pytest.mark.integration

_TABLES = (v6._JOBS, v6._EVENTS, v6._REQUESTS, binding._BINDINGS)
_IN_TRANSACTION_JOB = text(f"""
    SELECT j.id,pg_catalog.pg_current_xact_id_if_assigned()::text
    FROM {v6._JOBS} j WHERE (j.tenant_id,j.idempotency_key)=(:tenant,:key)
""")
_BLOCKING = text("SELECT :leader = ANY(pg_catalog.pg_blocking_pids(:waiter))")
_WORKER = "synthetic-atomic-issue-observer"


@pytest.fixture
def atomic_shadow_issue_worker(shadow_v6_candidate_pg: tuple[Engine, Engine]) -> Iterator[PostgresJobStore]:
    """从独立连接池以同一原应用角色领取，避免进入签发者的提交故障钩子。"""
    _, app = shadow_v6_candidate_pg
    worker = create_engine(app.url, hide_parameters=True)
    try:
        yield PostgresJobStore(create_platform_session_factory(worker), shadow_execution_only=True)
    finally:
        worker.dispose()


@dataclass(frozen=True, slots=True)
class _Scenario:
    """保留同一合成提案、服务端授权与待签发的独立请求。"""

    admin: Engine
    app: Engine
    scope: TenantScope
    store: PostgresJobStore
    seed: Row
    tenant: UUID
    request_id: UUID

    @property
    def locator(self) -> Row:
        """返回不含 bearer 的业务定位键。"""
        return {"tenant": self.tenant, "request": self.request_id, "key": f"shadow-execution/v1/{self.request_id}"}


def _prepare(admin: Engine, app: Engine, *, enqueue_job: bool = True) -> _Scenario:
    """加载冻结 v6 和配置绑定家族，可保留或省略合成对照 Job。"""
    binding._install(admin)
    seed, _ = v6._seed_request(admin, enqueue_job=enqueue_job)
    tenant = seed["tenant"]
    assert isinstance(tenant, UUID)
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id="synthetic-atomic-shadow-issue").to_scope()
    store = PostgresJobStore(create_platform_session_factory(app), shadow_execution_only=True)
    return _Scenario(admin, app, scope, store, seed, tenant, uuid4())


def _issue(
    scenario: _Scenario, *, raw_bearer: bytes | None = None, deadline_seconds: int = 119,
) -> IssuedShadowExecution:
    """用真实应用会话签发同一定位，允许测试显式替换认证或期限。"""
    proposal, version, digest, trusted_bearer = (
        scenario.seed[key] for key in ("proposal", "proposal_version", "proposal_sha", "bearer")
    )
    assert isinstance(proposal, UUID) and isinstance(version, int) and isinstance(digest, str)
    assert isinstance(trusted_bearer, bytes)
    return issue_shadow_execution_request(
        scenario.store, scenario.scope, request_id=scenario.request_id, proposal_id=proposal, proposal_version=version,
        proposal_sha256=digest, raw_bearer=trusted_bearer if raw_bearer is None else raw_bearer,
        deadline_seconds=deadline_seconds,
    )


def _publish(scenario: _Scenario) -> str:
    """由独立发布登录封存并激活真实配置，返回原配置哈希。"""
    with binding._publisher_engine(scenario.admin) as (publisher, login):
        with scenario.admin.begin() as conn:
            parents = [config._seed_parent(conn, scenario.tenant, schema) for _, schema in config._PARENT_SCHEMAS]
            document, _ = config._config(scenario.tenant, parents)
            release = binding._release(conn, scenario.tenant, login, document, version=1)
        with publisher.begin() as conn:
            binding._scope_publisher(conn, release)
            conn.execute(binding._PUBLISH, release).one()
            conn.execute(binding._ACTIVATE, binding._activate_params(release, expected=(None, None, None))).one()
    digest = release["config_hash"]
    assert isinstance(digest, str)
    return digest


def _snapshot(scenario: _Scenario) -> dict[str, tuple[str, ...]]:
    """通过同一独立只读快照比较完整 Job、事件、请求与配置绑定。"""
    with scenario.admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, scenario.locator)
        return {
            relation: tuple(conn.execute(text(f"""
                SELECT pg_catalog.row_to_json(r)::text FROM {relation} r WHERE r.tenant_id=:tenant ORDER BY 1
            """), scenario.locator).scalars())
            for relation in _TABLES
        }


def _check_committed(scenario: _Scenario, result: IssuedShadowExecution, config_sha: str) -> str:
    """核对实际原始 Job、事件、签发及绑定共享同一提交事务。"""
    with scenario.admin.connect() as conn:
        v6._tenant(conn, scenario.locator)
        row = conn.execute(text(f"""
            SELECT j.id,j.definition_id,j.payload_bytes,j.payload_sha256,j.request_fingerprint,
                   j.created_at,j.original_available_at,j.deadline_at,j.state,j.current_attempt_number,
                   q.actor_id,q.token_id,q.request_record_sha256,q.job_run_id,q.job_payload_sha256,
                   q.job_request_fingerprint,q.available_at,q.deadline_at AS request_deadline_at,
                   b.binding_kind,b.producer_rule_version,b.config_version,b.config_hash,
                   b.request_record_sha256 AS binding_request_sha256,
                   e.sequence_number,e.attempt_id,
                   j.xmin::text AS job_xid,q.xmin::text AS request_xid,b.xmin::text AS binding_xid,e.xmin::text AS event_xid
            FROM {v6._JOBS} j
            JOIN {v6._REQUESTS} q ON (q.tenant_id,q.job_run_id)=(j.tenant_id,j.id)
            JOIN {binding._BINDINGS} b ON (b.tenant_id,b.request_id)=(q.tenant_id,q.request_id)
            JOIN {v6._EVENTS} e ON (e.tenant_id,e.job_run_id)=(j.tenant_id,j.id)
            WHERE (j.tenant_id,j.idempotency_key,q.request_id)=(:tenant,:key,:request)
        """), scenario.locator).one()
    job = result.job
    assert (result.request_id, job.tenant_id, job.descriptor, job.idempotency_key, job.definition_id) == (
        scenario.request_id, TenantId(str(scenario.tenant)), v6._DESCRIPTOR, scenario.locator["key"], scenario.seed["definition"],
    )
    assert (row.id, row.definition_id, row.payload_bytes, row.payload_sha256, row.request_fingerprint) == (
        job.job_id, job.definition_id, job.payload.canonical_bytes, job.payload_sha256, job.request_fingerprint,
    )
    assert (row.created_at, row.original_available_at, row.deadline_at, row.state, row.current_attempt_number) == (
        job.original_available_at, job.original_available_at, job.deadline_at, "ready", 0,
    )
    assert job.deadline_at - job.original_available_at == timedelta(seconds=119)
    assert (row.actor_id, row.token_id, row.request_record_sha256, row.job_run_id, row.job_payload_sha256,
            row.job_request_fingerprint, row.available_at, row.request_deadline_at) == (
        scenario.seed["actor"], scenario.seed["token"], result.request_record_sha256, job.job_id, job.payload_sha256,
        job.request_fingerprint, job.original_available_at, job.deadline_at,
    )
    assert (row.binding_kind, row.producer_rule_version, row.config_version,
            row.config_hash, row.sequence_number, row.attempt_id) == ("CONFIG", 1, 1, config_sha, 1, None)
    assert row.binding_request_sha256 == result.request_record_sha256
    assert isinstance(row.job_xid, str) and row.job_xid == row.request_xid == row.binding_xid == row.event_xid
    return row.job_xid


def test_atomic_shadow_issue_rolls_back_real_job_when_native_signing_refuses(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """证明确有未提交 Job，再由原无有效配置拒绝触发整笔回滚。"""
    admin, app = shadow_v6_candidate_pg
    scenario = _prepare(admin, app)
    before = _snapshot(scenario)
    observed: list[UUID] = []

    with app.begin() as caller:
        outer = caller.get_transaction()
        tenant_before = caller.exec_driver_sql("SELECT pg_catalog.current_setting('app.tenant_id',true)").scalar_one()
        joined_store = PostgresJobStore(sessionmaker(bind=caller, join_transaction_mode="create_savepoint"))
        with pytest.raises(JobRepositoryFailureError, match="^JOB_OWNED_TRANSACTION_REQUIRED$"):
            _issue(replace(scenario, store=joined_store))
        assert outer is not None and outer.is_active and caller.get_transaction() is outer
        assert caller.exec_driver_sql("SELECT pg_catalog.current_setting('app.tenant_id',true)").scalar_one() == tenant_before
    assert _snapshot(scenario) == before

    def observe_real_job(
        connection: Connection, cursor: DBAPICursor, statement: str,
        parameters: SqlParameters, context: ExecutionContext, executemany: bool,
    ) -> None:
        """用签发所在应用事务读实际 Job，独立连接此刻仍看不到写入。"""
        del cursor, parameters, context, executemany
        if "dayu_shadow_execution.issue_request_v1(" not in statement:
            return
        job, xid = connection.execute(_IN_TRANSACTION_JOB, scenario.locator).one()
        assert isinstance(job, UUID) and job != scenario.seed["job"] and isinstance(xid, str)
        observed.append(job)
        assert _snapshot(scenario) == before

    event.listen(app, "before_cursor_execute", observe_real_job)
    try:
        with pytest.raises(JobStateConflictError, match="^SHADOW_AUTHORIZATION_DENIED$"):
            _issue(scenario, raw_bearer=token_urlsafe(32).encode())
        assert not observed and _snapshot(scenario) == before
        with pytest.raises(JobRepositoryFailureError, match="^SHADOW_BUSINESS_REPOSITORY_FAILURE$"):
            _issue(scenario)
    finally:
        event.remove(app, "before_cursor_execute", observe_real_job)
    aborted_job, = observed
    assert _snapshot(scenario) == before

    config_sha = _publish(scenario)
    result = _issue(scenario)
    assert not result.replayed and result.job.job_id != aborted_job
    _check_committed(scenario, result, config_sha)


def _assert_waits_for_leader(admin: Engine, leader: int, waiter: int) -> None:
    """用 PostgreSQL 实际锁图证明另一后台在等待同一请求锁。"""
    cutoff = monotonic() + 1.5
    with admin.connect() as conn:
        while monotonic() < cutoff:
            if conn.execute(_BLOCKING, {"leader": leader, "waiter": waiter}).scalar_one():
                return
            sleep(0.01)
    raise AssertionError("并发签发未等待原请求的已持事务锁")


def test_atomic_shadow_issue_is_visible_on_commit_and_recovers_concurrent_ack_loss(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
    atomic_shadow_issue_worker: PostgresJobStore,
) -> None:
    """让原请求锁串行化两次调用，真实提交后丢失首次确认并逐项回读。"""
    admin, app = shadow_v6_candidate_pg
    scenario = _prepare(admin, app, enqueue_job=False)
    config_sha = _publish(scenario)
    before = _snapshot(scenario)
    assert all(not rows for rows in before.values())
    lookups: Queue[int] = Queue()
    pre_issue_jobs: list[UUID] = []
    leader_waiting, release_commit = Event(), Event()
    committed: list[tuple[int, str | None]] = []
    real_commit = app.dialect.do_commit

    def observe_issuance(
        connection: Connection, cursor: DBAPICursor, statement: str,
        parameters: SqlParameters, context: ExecutionContext, executemany: bool,
    ) -> None:
        """记录原 lookup 后台，并在真正签发前验证 Worker 看不到实际新 Job。"""
        del cursor, parameters, context, executemany
        if "dayu_shadow_execution.lookup_request_v1(" in statement:
            pid = connection.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
            assert isinstance(pid, int)
            lookups.put(pid)
        elif "dayu_shadow_execution.issue_request_v1(" in statement:
            job, _ = connection.execute(_IN_TRANSACTION_JOB, scenario.locator).one()
            assert isinstance(job, UUID)
            assert atomic_shadow_issue_worker.claim(scenario.scope, _WORKER) is None
            pre_issue_jobs.append(job)

    def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
        """首后台持有真实未提交写入，随后提交并且仅丢弃其客户端确认。"""
        driver = connection.driver_connection
        assert isinstance(driver, PsycopgConnection)
        pid = driver.info.backend_pid
        with driver.cursor() as cursor:
            cursor.execute("SELECT pg_catalog.pg_current_xact_id_if_assigned()::text")
            value = cursor.fetchone()
        assert value is not None and (value[0] is None or isinstance(value[0], str))
        first = not leader_waiting.is_set()
        if first:
            assert value[0] is not None
            leader_waiting.set()
            assert release_commit.wait(timeout=8)
        committed.append((pid, value[0]))
        real_commit(connection)
        if first:
            driver.close()
            raise OperationalError("synthetic atomic shadow issue COMMIT acknowledgement loss")

    event.listen(app, "before_cursor_execute", observe_issuance)
    try:
        with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=2) as pool:
            patch.setattr(app.dialect, "do_commit", commit_then_lose_ack)
            leader = pool.submit(_issue, scenario)
            try:
                leader_pid = lookups.get(timeout=5)
                assert leader_waiting.wait(timeout=5)
                assert _snapshot(scenario) == before
                assert atomic_shadow_issue_worker.claim(scenario.scope, _WORKER) is None
                waiter = pool.submit(_issue, scenario)
                waiter_pid = lookups.get(timeout=5)
                assert waiter_pid != leader_pid
                _assert_waits_for_leader(admin, leader_pid, waiter_pid)
                assert _snapshot(scenario) == before
            finally:
                release_commit.set()
            winner, replay = leader.result(timeout=8), waiter.result(timeout=8)
    finally:
        event.remove(app, "before_cursor_execute", observe_issuance)

    assert winner.replayed and replay == winner
    assert pre_issue_jobs == [winner.job.job_id]
    assert len(committed) == 3 and committed[0][0] == leader_pid
    assert all(pid != leader_pid for pid, _ in committed[1:])
    after = _snapshot(scenario)
    assert all(len(after[relation]) == len(before[relation]) + 1 for relation in _TABLES)
    assert _check_committed(scenario, winner, config_sha) == committed[0][1]
    assert _issue(scenario) == replay
    with pytest.raises(JobStateConflictError, match="^SHADOW_REQUEST_CONFLICT$"):
        _issue(scenario, deadline_seconds=118)
    assert _snapshot(scenario) == after
    claim = atomic_shadow_issue_worker.claim(scenario.scope, _WORKER)
    assert claim is not None
    assert (claim.job_id, claim.payload, claim.descriptor, claim.attempt_number) == (
        winner.job.job_id, winner.job.payload, winner.job.descriptor, 1,
    )
    assert atomic_shadow_issue_worker.claim(scenario.scope, _WORKER) is None
