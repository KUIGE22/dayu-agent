"""在隔离 PostgreSQL 验证冻结 v6 请求的原生权限边界和候选 Job 权限。"""

from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from queue import Queue
from secrets import token_urlsafe
from time import monotonic, sleep
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, create_engine, event, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.sql.elements import TextClause

from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.domain.jobs import (
    JobEnqueueRequest,
    JobHandlerDescriptor,
    build_canonical_document,
    job_enqueue_request_fingerprint,
)
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_planner_bytes as pins
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_o44_reservation_runtime as physical
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment.conftest import (
    _cleanup_cluster,
    _create_database,
    _start_cluster,
    create_temporary_login,
)
from tests.integration.investment.test_b0_o15_replay_runtime import _NATIVE, _NATIVE_SHA
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar, _add_grant

pytestmark = pytest.mark.integration

_V6 = (
    "full88-next-business-owner-existing22-corrective-runtime-v6-20261026/"
    "dayu/investment/storage/sql/shadow_execution"
)
_V6_PINS = {
    "001_schema.sql": "fc2b000267493b1314249c75207f717e7b345030efa93567723667ed0aed9cf8",
    "002_codecs.sql": "5cc18ec595b219702b358e5f373aec275ff70df60169ea724fc14aca2cf7ff4b",
    "003_auth.sql": "85d461ae55da1386f0c5f83d4ad04eeaced28f6dcbee6236ca825dd9201272aa",
    "004_requests.sql": "dd7dcb4392247fb9560fc3921c11e2545c923b52cde65de3b7192ec9e1a62671",
    "005_execution.sql": "bc22246284a63cbd9a8503780e2cb5dbbdc6dd801466e8fa72dfe643bc1f581b",
    "006_finalizer.sql": "38fe68ef59844f82d9954468ad8fda37014efdcf4f0c6b58a26caea9d52e9a36",
    "007_grants.sql": "5050bca2eed30ae51b36ca7cb7a565a978b409623f070283426dff5c5978a963",
}
_CANDIDATE = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/job-owner-access.sql"
_CANDIDATE_SHA = "bece54368c933f5a45e44006da18b03427466834a43ae845b8a5478e17809f65"
_PURPOSE = "investment.shadow.simulation.execute"
_DEFAULT_GRANT_BASE = 5200
_DESCRIPTOR = JobHandlerDescriptor(
    job_type=f"{_PURPOSE}.v1",
    payload_schema_name="shadow_execution_request.v1",
    payload_schema_version=1,
    max_attempts=3,
    retry_base_seconds=1,
    retry_max_seconds=5,
    lease_duration_seconds=30,
)
_LOOKUP = text("""
    SELECT request_id FROM dayu_shadow_execution.lookup_request_v1(
        :tenant, :request, :proposal, :proposal_version, CAST(:proposal_sha AS char(64)), :bearer
    )
""")
_ISSUE = text("""
    SELECT request_id FROM dayu_shadow_execution.issue_request_v1(
        :tenant, :request, :job, :proposal, :proposal_version, CAST(:proposal_sha AS char(64)), :bearer
    )
""")
_EXECUTE = text("""
    SELECT dayu_shadow_execution.execute_request_v1(
        :tenant, :request, :job, :attempt, CAST(:fence AS bigint), :lease_token
    )
""")
_REQUESTS = "dayu_shadow_execution.shadow_execution_requests"
_JOBS = "dayu_platform.job_runs"
_ATTEMPTS = "dayu_platform.job_attempts"
_LEASES = "dayu_platform.job_leases"
_EVENTS = "dayu_platform.job_events"
_OWNER = "dayu_platform_function_owner"
_LOCK_WAIT_SECONDS = 5
_JOB_SECURITY = text("""
    SELECT c.relname, c.relacl::text,
           ARRAY(SELECT a.attacl::text FROM pg_catalog.pg_attribute AS a
                 WHERE a.attrelid=c.oid AND a.attnum>0 ORDER BY a.attnum),
           ARRAY(SELECT to_jsonb(p)::text FROM pg_catalog.pg_policy AS p
                 WHERE p.polrelid=c.oid ORDER BY p.polname)
    FROM pg_catalog.pg_class AS c
    WHERE c.oid IN ('dayu_platform.job_definitions'::regclass, 'dayu_platform.job_runs'::regclass,
                    'dayu_platform.job_attempts'::regclass, 'dayu_platform.job_leases'::regclass)
    ORDER BY c.relname
""")
_UNCHANGED_RELATIONS = (
    _REQUESTS,
    "dayu_platform.job_definitions",
    _JOBS,
    _ATTEMPTS,
    _LEASES,
    _EVENTS,
    "dayu_platform.shadow_portfolios",
    "dayu_platform.shadow_position_lots",
    "dayu_platform.shadow_projection_receipts",
    "dayu_platform.shadow_cash_accounts",
    "dayu_platform.shadow_reservations",
    "dayu_platform.shadow_orders",
    "dayu_platform.shadow_fills",
    "dayu_platform.execution_effect_bundles",
    "dayu_platform.shadow_fee_accruals",
    "dayu_platform.shadow_ledger_transactions",
    "dayu_platform.shadow_ledger_postings",
)


def _shadow_v6_database(
    candidate: bytes | None = None, *, install_platform: Callable[[Engine, bytes], None] | None = None,
) -> Iterator[tuple[Engine, Engine]]:
    """参数为已核验的候选 SQL。产出独占管理和应用引擎，缺件或安装失败时抛异常。"""
    bootstrap = archive._archived_sql(archive._BOOTSTRAP, archive._BOOTSTRAP_SHA)
    native = archive._archived_sql(_NATIVE, _NATIVE_SHA)
    sources = [archive._archived_sql(f"{_V6}/{name}", pin) for name, pin in _V6_PINS.items()]
    cluster = _start_cluster()
    try:
        database = f"dayu_shadow_v6_{cluster.suffix}".replace("-", "")
        _create_database(cluster.bootstrap_dsn, database)
        admin = create_engine(cluster.dsn_for_database(database, "postgres"), hide_parameters=True)
        try:
            if install_platform is not None:
                install_platform(admin, bootstrap)
            with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
                assert conn.exec_driver_sql("SHOW server_version_num").scalar_one() == "160014"
                if install_platform is None:
                    conn.exec_driver_sql("SET dayu.bootstrap_profile = 'root-owned-fresh-empty-v1'")
                    conn.exec_driver_sql(bootstrap.decode(), execution_options=archive._NO_PARAMETERS)
                    conn.exec_driver_sql("RESET dayu.bootstrap_profile")
                conn.exec_driver_sql(native.decode(), execution_options=archive._NO_PARAMETERS)
            with admin.begin() as conn:
                for source in sources:
                    conn.exec_driver_sql(source.decode(), execution_options=archive._NO_PARAMETERS)
                if candidate is not None:
                    conn.exec_driver_sql(candidate.decode(), execution_options=archive._NO_PARAMETERS)
            login = create_temporary_login(cluster, database, member_of="")
            with admin.begin() as conn:
                conn.exec_driver_sql(f'ALTER ROLE "{login.role}" NOINHERIT')
                conn.exec_driver_sql(
                    f'GRANT dayu_platform_app TO "{login.role}" WITH INHERIT FALSE, SET TRUE, ADMIN FALSE'
                )
            app = create_engine(login.dsn, hide_parameters=True)
            event.listen(app, "begin", _assume_app_role)
            try:
                yield admin, app
            finally:
                app.dispose()
        finally:
            admin.dispose()
    finally:
        _cleanup_cluster(cluster.container_name, cluster.network_name, cluster.owner_label)


@pytest.fixture
def shadow_v6_pg() -> Iterator[tuple[Engine, Engine]]:
    """无参数。产出冻结原生基线引擎，缺件或安装失败时抛异常。"""
    yield from _shadow_v6_database()


@pytest.fixture
def shadow_v6_candidate_pg() -> Iterator[tuple[Engine, Engine]]:
    """无参数。另起数据库安装固定候选权限，返回引擎，摘要或安装失败时抛异常。"""
    yield from _shadow_v6_database(pins._pinned(_CANDIDATE, _CANDIDATE_SHA))


def _seed_request(
    admin: Engine, *, request_proposal_sha: str | None = None,
    seal_fixture: Callable[[Connection, dict[str, SqlScalar]], str] | None = None,
    retained_proposal: dict[str, SqlScalar] | None = None,
    enqueue_job: bool = True, grant_base: int = _DEFAULT_GRANT_BASE,
) -> tuple[dict[str, SqlScalar], UUID]:
    """准备合成提案、授权和定义。

    Args:
        admin: 隔离管理引擎。
        request_proposal_sha: 可选的请求提案摘要。
        seal_fixture: 可选的合成提案封存函数。
        retained_proposal: 已封存的现有提案键。
        enqueue_job: 是否同时建立作业。
        grant_base: 全库唯一的合成授权身份基数。
    Returns:
        调用参数及授权 ID。
    Raises:
        AssertionError: 合成提案范围或返回值失配。
        DBAPIError: 隔离库拒绝合成父链。
    """
    if retained_proposal is None:
        portfolio, receipt = genesis._parents_and_genesis(admin)
        tenant = portfolio["tenant_id"]
    else:
        assert seal_fixture is None
        portfolio = receipt = None
        tenant = retained_proposal["tenant_id"]
    assert isinstance(tenant, UUID)
    actor, token, request_id, definition, job = (uuid4() for _ in range(5))
    raw_bearer = token_urlsafe(32).encode()
    with admin.begin() as conn:
        phase.snapshots._set_tenant(conn, tenant)
        if retained_proposal is None:
            assert portfolio is not None and receipt is not None
            genesis._insert(conn, genesis._PORTFOLIO, portfolio)
            genesis._insert(conn, genesis._RECEIPT, receipt)
            proposal = physical.seed_risk_chain(conn, portfolio, runtime._lot(conn, portfolio), side="BUY")
        else:
            proposal = dict(conn.execute(text("""
                SELECT tenant_id, proposal_id, proposal_version, proposal_sha256
                FROM dayu_platform.trade_proposals
                WHERE tenant_id=:tenant_id AND proposal_id=:proposal_id AND proposal_version=:proposal_version
                  AND state='SEALED' AND row_version=1
            """), retained_proposal).mappings().one())
        proposal_sha = proposal["proposal_sha256"] if seal_fixture is None else seal_fixture(conn, proposal)
        params: dict[str, SqlScalar] = {
            "tenant": tenant, "actor": actor, "token": token, "bearer": raw_bearer,
            "request": request_id, "definition": definition, "job": job,
            "proposal": proposal["proposal_id"], "proposal_version": proposal["proposal_version"],
            "proposal_sha": proposal_sha if request_proposal_sha is None else request_proposal_sha,
        }
        conn.execute(text("""
            INSERT INTO dayu_platform.users (id, tenant_id, subject, display_name, status)
            VALUES (:actor, :tenant, 'synthetic-shadow-v6', 'Synthetic actor', 'active')
        """), params)
        conn.execute(text("""
            INSERT INTO dayu_platform.api_tokens (id, tenant_id, user_id, name, token_hash, status, expires_at)
            VALUES (:token, :tenant, :actor, 'Synthetic bearer', :bearer_sha, 'active', clock_timestamp() + interval '1 hour')
        """), {**params, "bearer_sha": sha256(raw_bearer).hexdigest()})
        grant = _add_grant(conn, tenant, actor, _PURPOSE, grant_base)
        conn.execute(text("""
            INSERT INTO dayu_platform.job_definitions (
                id, tenant_id, job_type, payload_schema_name, payload_schema_version,
                max_attempts, retry_base_seconds, retry_max_seconds, lease_duration_seconds, status
            )
            VALUES (:definition, :tenant, :job_type, :schema, 1, 3, 1, 5, 30, 'active')
        """), {**params, "job_type": _DESCRIPTOR.job_type, "schema": _DESCRIPTOR.payload_schema_name})
        if not enqueue_job:
            return params, grant.role_permission
        version = params["proposal_version"]
        assert isinstance(version, int)
        payload = build_canonical_document(
            {
                "proposal_id": str(params["proposal"]), "proposal_sha256": str(params["proposal_sha"]),
                "proposal_version": version, "request_id": str(request_id), "schema_version": 1,
            },
            schema_name=_DESCRIPTOR.payload_schema_name,
            schema_version=_DESCRIPTOR.payload_schema_version,
        )
        stamp = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
        assert isinstance(stamp, datetime)
        enqueue = JobEnqueueRequest(
            _DESCRIPTOR, f"shadow-execution/v1/{request_id}", payload, stamp, stamp + timedelta(seconds=119),
        )
        conn.execute(text("""
            INSERT INTO dayu_platform.job_runs (
                id, tenant_id, definition_id, idempotency_key, request_fingerprint, payload_bytes,
                payload_sha256, state, available_at, deadline_at, created_at, updated_at,
                original_available_at, request_payload_schema_name, request_payload_schema_version
            ) VALUES (
                :job, :tenant, :definition, :key, :fingerprint, :payload, :payload_sha, 'ready',
                :stamp, :deadline, :stamp, :stamp, :stamp, :schema, 1
            )
        """), {
            **params, "key": enqueue.idempotency_key, "fingerprint": job_enqueue_request_fingerprint(enqueue),
            "payload": payload.canonical_bytes, "payload_sha": payload.sha256,
            "stamp": stamp, "deadline": enqueue.deadline_at, "schema": payload.schema_name,
        })
    return params, grant.role_permission


def _assume_app_role(conn: Connection) -> None:
    """参数为应用连接。在每个应用事务内启用应用角色，无返回值，失败时传播数据库异常。"""
    conn.exec_driver_sql("SET LOCAL ROLE dayu_platform_app")


def _tenant(conn: Connection, params: dict[str, SqlScalar]) -> None:
    """参数为应用连接和请求参数。设置当前事务租户，无返回值，失败时传播数据库异常。"""
    phase.snapshots._set_tenant(conn, params["tenant"])


def _assert_rejected(
    app: Engine, entry: TextClause, params: dict[str, SqlScalar], sqlstate: str, message: str,
) -> None:
    """参数为应用引擎、入口、绑定值和预期错误。验证独立事务拒绝，无返回值，漂移时抛断言。"""
    with pytest.raises(DBAPIError) as denied:
        with app.begin() as conn:
            _tenant(conn, params)
            conn.execute(entry, params).one_or_none()
    runtime._assert_rejection(denied.value, sqlstate, message)


def _revoke_permission(admin: Engine, role_permission: UUID) -> None:
    """参数为管理引擎与授权关联 ID。撤销真实授权，无返回值，失败时传播数据库异常。"""
    with admin.begin() as conn:
        conn.exec_driver_sql("SET LOCAL lock_timeout = '5s'")
        removed = conn.execute(
            text("DELETE FROM dayu_platform.role_permissions WHERE id=:id RETURNING id"),
            {"id": role_permission},
        ).scalar_one()
        assert removed == role_permission


def _execute_waiting(app: Engine, params: dict[str, SqlScalar], backends: Queue[int]) -> None:
    """参数为应用引擎、执行参数和 PID 队列。发出执行请求，无返回值，失败时传播数据库异常。"""
    with app.begin() as conn:
        _tenant(conn, params)
        conn.exec_driver_sql("SET LOCAL statement_timeout = '10s'")
        pid = conn.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
        assert isinstance(pid, int)
        backends.put(pid)
        conn.execute(_EXECUTE, params).one()


def _assert_revoke_during_lock_wait(
    admin: Engine, app: Engine, params: dict[str, SqlScalar], role_permission: UUID,
) -> None:
    """参数为引擎、执行参数和授权 ID。验证执行锁等待期间提交撤权，无返回值，漂移时抛断言。"""
    blocking = text("SELECT :locker = ANY(pg_catalog.pg_blocking_pids(:waiting))")
    backends: Queue[int] = Queue()
    with ThreadPoolExecutor(max_workers=1) as pool:
        with admin.begin() as locker, admin.connect() as observer:
            assert locker.execute(text("""
                SELECT id FROM dayu_platform.job_runs WHERE tenant_id=:tenant AND id=:job FOR UPDATE
            """), params).scalar_one() == params["job"]
            locker_pid = locker.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
            result = pool.submit(_execute_waiting, app, params, backends)
            pids = {"locker": locker_pid, "waiting": backends.get(timeout=_LOCK_WAIT_SECONDS)}
            deadline = monotonic() + _LOCK_WAIT_SECONDS
            while observer.execute(blocking, pids).scalar_one() is not True:
                assert not result.done() and monotonic() < deadline, "未观察到执行连接等待合成 Job 行锁"
                sleep(0.02)
            # 撤权由第三个连接提交，执行连接仍被原 Job 行锁阻塞。
            _revoke_permission(admin, role_permission)
            assert observer.execute(blocking, pids).scalar_one() is True
        with pytest.raises(DBAPIError) as revoked:
            result.result(timeout=_LOCK_WAIT_SECONDS)
        runtime._assert_rejection(revoked.value, "42501", "SHADOW_AUTHORIZATION_DENIED")


def _snapshot(admin: Engine) -> dict[str, tuple[str, ...]]:
    """参数为管理引擎。返回请求、Job 和经济相关表的稳定整行快照，读取失败时抛异常。"""
    with admin.connect() as conn:
        return {
            relation: tuple(conn.exec_driver_sql(
                f"SELECT to_jsonb(source)::text FROM {relation} AS source ORDER BY 1"
            ).scalars())
            for relation in _UNCHANGED_RELATIONS
        }


def _assert_candidate_owner_rls(admin: Engine, params: dict[str, SqlScalar]) -> None:
    """参数为管理引擎和合成请求。核验 owner 可见范围和锁列写入拒绝，无返回值，漂移时抛断言。"""
    other_tenant, local_definition, remote_definition, local_job, remote_job = (uuid4() for _ in range(5))
    controls = {
        **params, "other_tenant": other_tenant, "local_definition": local_definition,
        "remote_definition": remote_definition, "local_job": local_job, "remote_job": remote_job,
    }
    with admin.begin() as conn:
        conn.execute(text("""
            INSERT INTO dayu_platform.organizations (id, slug, display_name, status)
            VALUES (:other_tenant, 'shadow-v6-other-tenant', 'Synthetic control tenant', 'active')
        """), controls)
        conn.execute(text("""
            INSERT INTO dayu_platform.job_definitions (
                id, tenant_id, job_type, payload_schema_name, payload_schema_version,
                max_attempts, retry_base_seconds, retry_max_seconds, lease_duration_seconds, status
            )
            SELECT ctl.id, ctl.tenant_id, ctl.job_type, source.payload_schema_name, source.payload_schema_version,
                   source.max_attempts, source.retry_base_seconds, source.retry_max_seconds,
                   source.lease_duration_seconds, source.status
            FROM dayu_platform.job_definitions AS source CROSS JOIN (VALUES
                (:local_definition, :tenant, 'synthetic.unrelated.v1'),
                (:remote_definition, :other_tenant, :job_type)
            ) AS ctl(id, tenant_id, job_type)
            WHERE source.id=:definition
        """), {**controls, "job_type": _DESCRIPTOR.job_type})
        conn.execute(text("""
            INSERT INTO dayu_platform.job_runs (
                id, tenant_id, definition_id, idempotency_key, request_fingerprint, payload_bytes, payload_sha256,
                state, available_at, deadline_at, created_at, updated_at, original_available_at,
                request_payload_schema_name, request_payload_schema_version
            )
            SELECT ctl.id, ctl.tenant_id, ctl.definition_id, source.idempotency_key, source.request_fingerprint,
                   source.payload_bytes, source.payload_sha256, 'ready', source.available_at, source.deadline_at,
                   source.created_at, source.created_at, source.original_available_at,
                   source.request_payload_schema_name, source.request_payload_schema_version
            FROM dayu_platform.job_runs AS source CROSS JOIN (VALUES
                (:local_job, :tenant, :local_definition), (:remote_job, :other_tenant, :remote_definition)
            ) AS ctl(id, tenant_id, definition_id)
            WHERE source.id=:job
        """), controls)
    before = _snapshot(admin)
    assert len(before[_JOBS]) == 3
    with admin.begin() as conn:
        _tenant(conn, params)
        conn.exec_driver_sql(f"SET LOCAL ROLE {_OWNER}")
        assert conn.exec_driver_sql("SELECT id FROM dayu_platform.job_definitions").scalars().all() == [
            params["definition"],
        ]
        assert conn.exec_driver_sql("SELECT id FROM dayu_platform.job_runs FOR UPDATE").scalars().all() == [
            params["job"],
        ]
    for table in (_JOBS, _ATTEMPTS, _LEASES):
        with pytest.raises(DBAPIError) as denied:
            with admin.begin() as conn:
                _tenant(conn, params)
                conn.exec_driver_sql(f"SET LOCAL ROLE {_OWNER}")
                conn.execute(text(f"UPDATE {table} SET version=version WHERE tenant_id=:tenant"), params)
        runtime._assert_rejection(
            denied.value, "42501", f'new row violates row-level security policy for table "{table.split(".")[-1]}"',
        )
    assert _snapshot(admin) == before


def test_v6_request_issuance_is_blocked_by_native_job_acl(shadow_v6_pg: tuple[Engine, Engine]) -> None:
    """用独占引擎核验授权查询、原生发行拒绝、撤权与整行不变，漂移时抛断言。"""
    admin, app = shadow_v6_pg
    params, role_permission = _seed_request(admin)
    with app.begin() as conn:
        _tenant(conn, params)
        assert conn.execute(_LOOKUP, params).one_or_none() is None
        assert conn.execute(text("""
            SELECT state, current_attempt_number,
                   available_at=created_at AND original_available_at=available_at,
                   created_at<=clock_timestamp() AND clock_timestamp()<deadline_at,
                   deadline_at-created_at=interval '119 seconds'
            FROM dayu_platform.job_runs WHERE tenant_id=:tenant AND id=:job
        """), params).one() == ("ready", 0, True, True, True)
    before = _snapshot(admin)
    assert before[_REQUESTS] == ()
    assert before[_ATTEMPTS] == ()
    assert before[_LEASES] == ()
    assert before["dayu_platform.execution_effect_bundles"] == ()
    assert before["dayu_platform.shadow_ledger_transactions"] == ()
    _assert_rejected(app, _ISSUE, params, "42501", "permission denied for table job_runs")
    assert _snapshot(admin) == before

    _revoke_permission(admin, role_permission)
    for entry in (_LOOKUP, _ISSUE):
        _assert_rejected(app, entry, params, "42501", "SHADOW_AUTHORIZATION_DENIED")
    assert _snapshot(admin) == before


def test_v6_candidate_rejects_broad_predecessor_job_policy(shadow_v6_pg: tuple[Engine, Engine]) -> None:
    """用冻结原生引擎验证宽泛 owner 策略阻断候选安装。无返回值，漂移或策略权限变动时抛断言。"""
    admin, _ = shadow_v6_pg
    candidate = pins._pinned(_CANDIDATE, _CANDIDATE_SHA)
    with admin.begin() as conn:
        conn.exec_driver_sql(f"""
            CREATE POLICY synthetic_broad_owner ON {_JOBS}
            FOR ALL TO {_OWNER} USING (true) WITH CHECK (true)
        """)
        before = conn.execute(_JOB_SECURITY).all()
        assert len(before) == 4
    with pytest.raises(DBAPIError) as denied:
        with admin.begin() as conn:
            conn.exec_driver_sql(candidate.decode(), execution_options=archive._NO_PARAMETERS)
    runtime._assert_rejection(denied.value, "55000", "SHADOW_JOB_OWNER_BASELINE_DRIFT")
    with admin.connect() as conn:
        assert conn.execute(_JOB_SECURITY).all() == before


def test_v6_candidate_claim_stops_before_missing_producer(shadow_v6_candidate_pg: tuple[Engine, Engine]) -> None:
    """用独占候选引擎核验发行、领取、错误凭据、等待期间撤权和缺失 producer，漂移时抛断言。"""
    admin, app = shadow_v6_candidate_pg
    params, role_permission = _seed_request(admin)
    before = _snapshot(admin)
    assert before[_REQUESTS] == ()
    with app.begin() as conn:
        _tenant(conn, params)
        assert conn.execute(_LOOKUP, params).one_or_none() is None
        assert conn.execute(_ISSUE, params).scalar_one() == params["request"]
    with app.begin() as conn:
        _tenant(conn, params)
        assert conn.execute(_LOOKUP, params).scalar_one() == params["request"]
    issued = _snapshot(admin)
    assert len(issued[_REQUESTS]) == 1
    assert issued == {**before, _REQUESTS: issued[_REQUESTS]}

    scope = Principal(tenant_id=TenantId(str(params["tenant"])), user_id="synthetic-shadow-worker").to_scope()
    worker = PostgresJobStore(create_platform_session_factory(app), shadow_execution_only=True)
    claim = worker.claim(scope, "synthetic-shadow-worker")
    assert claim is not None
    assert (claim.job_id, claim.definition_id, claim.attempt_number, claim.lease.fence) == (
        params["job"], params["definition"], 1, 1,
    )
    assert claim.descriptor == _DESCRIPTOR
    execution: dict[str, SqlScalar] = {
        "tenant": params["tenant"], "request": params["request"], "job": claim.job_id,
        "attempt": claim.attempt_id, "fence": claim.lease.fence, "lease_token": claim.lease.raw_token,
    }
    claimed = _snapshot(admin)
    assert len(claimed[_ATTEMPTS]) == len(claimed[_LEASES]) == len(claimed[_EVENTS]) == 1
    assert claimed[_JOBS] != issued[_JOBS]
    assert claimed == {**issued, **{name: claimed[name] for name in (_JOBS, _ATTEMPTS, _LEASES, _EVENTS)}}
    lease_hash = sha256(claim.lease.raw_token.encode()).hexdigest()
    with admin.connect() as conn:
        assert conn.execute(text("""
            SELECT to_regprocedure('dayu_shadow_execution._produce_proposal_effects_v1(uuid,uuid,uuid,uuid,bigint)')
        """)).scalar_one() is None
        assert conn.execute(text("""
            SELECT j.state, a.state, a.fence, l.fence, l.released_at,
                   a.lease_token_sha256, l.token_sha256, a.lease_expires_at>clock_timestamp()
            FROM dayu_platform.job_runs j
            JOIN dayu_platform.job_attempts a ON (a.tenant_id, a.job_run_id)=(j.tenant_id, j.id)
            JOIN dayu_platform.job_leases l ON (l.tenant_id, l.job_run_id, l.attempt_id)=(a.tenant_id, a.job_run_id, a.id)
            WHERE j.tenant_id=:tenant AND j.id=:job AND a.id=:attempt
        """), execution).one() == (
            "leased", "leased", claim.lease.fence, claim.lease.fence, None,
            lease_hash, lease_hash, True,
        )
    _assert_rejected(app, _EXECUTE, execution, "55000", "SHADOW_PRODUCER_UNAVAILABLE")
    assert _snapshot(admin) == claimed
    _assert_rejected(app, _EXECUTE, {**execution, "fence": claim.lease.fence + 1}, "55000", "SHADOW_CLAIM_LOST")
    assert _snapshot(admin) == claimed
    replacement = "1" if claim.lease.raw_token.startswith("0") else "0"
    wrong_token = replacement + claim.lease.raw_token[1:]
    _assert_rejected(app, _EXECUTE, {**execution, "lease_token": wrong_token}, "55000", "SHADOW_CLAIM_LOST")
    assert _snapshot(admin) == claimed
    _assert_revoke_during_lock_wait(admin, app, execution, role_permission)
    assert _snapshot(admin) == claimed
    _assert_candidate_owner_rls(admin, params)
