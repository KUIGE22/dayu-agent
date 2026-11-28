"""隔离原生 B1 试点的同后端准入、真实保留和物理恢复。"""

from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from hashlib import sha256
from json import dumps
from secrets import token_hex
from threading import Event
from time import monotonic, sleep
from typing import Never, ParamSpec, TypeVar
from uuid import UUID, uuid4

import pytest
from psycopg import Connection as PsycopgConnection
from psycopg import Error as PsycopgError
from sqlalchemy import Connection, Engine, RowMapping, create_engine, event, text
from sqlalchemy.engine.interfaces import DBAPICursor, Dialect, ExceptionContext, ExecutionContext
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import ConnectionPoolEntry, PoolProxiedConnection

from dayu.investment.domain.identifiers import Principal, TenantId, TenantScope
from dayu.investment.domain.jobs import (
    SHADOW_RESEARCH_CONTINUATION_DESCRIPTOR,
    AgentRunCorrelation,
    AgentRunOutcomeCommitKeyV1,
    JobCancellationRequest,
    JobClaim,
    JobCompletion,
    JobCorrelationInvariantError,
    JobDeadlineExceededError,
    JobEnqueueRequest,
    JobFailure,
    JobLeaseHandle,
    JobLeaseLostError,
    JobRepositoryFailureError,
    JobStateConflictError,
    SafeJobErrorCode,
    build_canonical_document,
)
from dayu.investment.storage import postgres_jobs as jobs
from dayu.investment.storage._b1_reserve_pilot import _B1ReservePilotAdmission, _B1ReservePilotIdentity
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.migrations import _f0_correlation_v2 as installed
from dayu.investment.storage.protocols import BoundAgentSendAuthorityStoreRequestV1
from dayu.services.job_service import (
    JobExecutionRegistry,
    JobHandlerRegistry,
    JobService,
    _map_run_record_to_observation,
)
from dayu.services.shadow_research_continuation import research_continuation_payload
from tests.integration.investment import test_b0_f0_correlation_v2 as b1
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o20_issue_send_authority as issuer
from tests.integration.investment.conftest import (
    PlatformCluster,
    _run_docker,
    _start_cluster,
    _wait_postgres_ready,
    create_temporary_login,
    drop_temporary_login,
)
from tests.integration.investment.o28_research_parent import _DESCRIPTOR, Row
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters, SqlScalar
from tests.investment.test_agent_run_outcome_storage_contract import _lease as _outcome_lease
from tests.investment.test_agent_run_outcome_storage_contract import _request as _outcome_request
from tests.investment.test_agent_run_outcome_storage_contract import _scope as _outcome_scope

pytestmark = pytest.mark.integration

_APP = "dayu_platform_app"
_OWNER = "dayu_platform_function_owner"
_ACL_ROLES = (_APP, "dayu_platform_audit", "dayu_platform_system_executor")
_READ_ROLES = (*_ACL_ROLES, _OWNER)
_TABLES = (
    "organizations", "job_definitions", "job_runs", "job_attempts", "job_leases",
    "job_events", "job_attempt_receipts", "agent_run_correlations",
)
_SUFFIX = ("result_kind", "transaction_now", "database_now")
_LOCAL = """
    SELECT d.oid::bigint AS database_oid, d.datname::text AS database_name,
           pg_catalog.pg_postmaster_start_time() AS postmaster_start_at,
           pg_catalog.current_setting('server_version_num')::integer AS server_version_num,
           pg_catalog.pg_backend_pid() AS pid,
           session_user::text AS login_name, current_user::text AS effective_name,
           a.oid::bigint AS login_oid, r.oid::bigint AS effective_oid,
           ARRAY[a.rolcanlogin,a.rolinherit,a.rolsuper,a.rolbypassrls,
                 a.rolcreatedb,a.rolcreaterole,a.rolreplication] AS login_flags
    FROM pg_catalog.pg_database d
    JOIN pg_catalog.pg_roles a ON a.rolname=session_user
    JOIN pg_catalog.pg_roles r ON r.rolname=current_user
    WHERE d.datname=pg_catalog.current_database()
"""
_LOGIN_LOCAL = text(f"""
    SELECT local.*, activity.backend_start
    FROM ({_LOCAL}) local
    JOIN pg_catalog.pg_stat_activity activity
      ON activity.pid=local.pid AND activity.datid::bigint=local.database_oid
      AND activity.datname=local.database_name AND activity.usesysid::bigint=local.login_oid
      AND activity.usename=local.login_name
    WHERE activity.backend_type='client backend' AND activity.state='active'
""")
_APP_LOCAL = text(f"""
    SELECT local.*, 'dayu_platform'::regnamespace::oid::bigint AS schema_oid,
           'dayu_platform.agent_run_correlations'::regclass::oid::bigint AS correlation_table_oid,
           pg_catalog.has_schema_privilege(CAST(local.login_oid AS oid),
               'dayu_platform'::regnamespace::oid,'USAGE') AS login_has_usage
    FROM ({_LOCAL}) local
""")
_ADMIN_LOCAL = text(f"""
    SELECT local.*, control.system_identifier::text AS system_identifier
    FROM ({_LOCAL}) local CROSS JOIN pg_catalog.pg_control_system() control
""")
_APP_NAME = "SELECT pg_catalog.current_setting('application_name')"
_SET_NAME = text("SELECT pg_catalog.set_config('application_name', CAST(:value AS text), true)")
_OBSERVE = text("""
    SELECT count(*) FROM pg_catalog.pg_stat_activity
    WHERE pid=CAST(:pid AS integer) AND backend_start=CAST(:backend_start AS timestamptz)
      AND datid::bigint=CAST(:database_oid AS bigint) AND datname::text=:database_name
      AND usesysid::bigint=CAST(:login_oid AS bigint) AND usename::text=:login_name
      AND application_name=:nonce AND backend_type='client backend'
""")
_DIRECTORY_RELATIONS = (
    "organizations", "job_definitions", "job_runs", "job_attempts", "job_leases", "agent_run_correlations",
)
# 独立原生 oracle 在已冻结的空库安装路径上收集目录，不使用试点实现或其观测结果。
# test_directory_oracle.py 958697207f18de85e8aea604ef9677a67a48552739cc27dea03b24b901653f7f
# directory-oracle.log 9d5e2e638dea7dedb2c21a9dacaf24c6ab6aa64a251ffb63e41575ba30886b58
_DIRECTORY_EXPECTED = {
    "policy": (24, "ee6012956beffc318ec3ff70f990dfb5458e3d9a532f33637460e7ac1c2da59f"),
    "relation_acl": (60, "bd36083ed035c52742e42d18c0cb07988a850a5b6936a918858d2fd8a381f3b1"),
    "column_acl": (152, "2ce93abd2f40006a2189cb3c86fa123bd45282915c72269b5bcc7b10a46315e5"),
}
_DIRECTORY_QUERIES = {
    "policy": text("""
        SELECT c.relname::text AS relation,p.polname::text,p.polcmd::text,p.polpermissive,
               ARRAY(SELECT CASE WHEN u.oid=0 THEN 'PUBLIC' ELSE pg_get_userbyid(u.oid) END
                     FROM unnest(p.polroles) AS u(oid) ORDER BY 1),
               pg_get_expr(p.polqual,p.polrelid,false),pg_get_expr(p.polwithcheck,p.polrelid,false)
        FROM pg_policy p JOIN pg_class c ON c.oid=p.polrelid
        WHERE c.relnamespace='dayu_platform'::regnamespace AND c.relname::text=ANY(:names)
        ORDER BY c.relname::text COLLATE "C",p.polname::text COLLATE "C"
    """),
    "relation_acl": text("""
        SELECT c.relname::text, pg_get_userbyid(c.relowner), c.relrowsecurity,c.relforcerowsecurity,
               CASE WHEN x.grantee=0 THEN 'PUBLIC' ELSE pg_get_userbyid(x.grantee) END,
               pg_get_userbyid(x.grantor),x.privilege_type,x.is_grantable
        FROM pg_class c CROSS JOIN LATERAL aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) AS x
        WHERE c.relnamespace='dayu_platform'::regnamespace AND c.relname::text=ANY(:names)
        ORDER BY 1,5,6,7,8
    """),
    "column_acl": text("""
        SELECT c.relname::text,a.attname::text,
               CASE WHEN x.grantee=0 THEN 'PUBLIC' ELSE pg_get_userbyid(x.grantee) END,
               pg_get_userbyid(x.grantor),x.privilege_type,x.is_grantable
        FROM pg_class c JOIN pg_attribute a ON a.attrelid=c.oid CROSS JOIN LATERAL aclexplode(a.attacl) AS x
        WHERE c.relnamespace='dayu_platform'::regnamespace AND c.relname::text=ANY(:names)
          AND a.attnum>0 AND NOT a.attisdropped
        ORDER BY 1,2,3,4,5,6
    """),
}
_POLICY_OIDS = text("""
    SELECT p.oid FROM pg_catalog.pg_policy p JOIN pg_catalog.pg_class c ON c.oid=p.polrelid
    WHERE c.relnamespace='dayu_platform'::regnamespace AND c.relname::text=ANY(:names)
    ORDER BY p.oid
""")
_ROLE_SQL = text("""
    SELECT rolname::text,oid,rolcanlogin,rolinherit,rolsuper,rolbypassrls,
           rolcreatedb,rolcreaterole,rolreplication FROM pg_catalog.pg_roles
    WHERE rolname::text=ANY(:names) ORDER BY rolname
""")
_MEMBERSHIP_SQL = text("""
    SELECT parent.rolname::text,m.inherit_option,m.set_option,m.admin_option
    FROM pg_catalog.pg_auth_members m JOIN pg_catalog.pg_roles parent ON parent.oid=m.roleid
    WHERE m.member=:login_oid ORDER BY parent.rolname
""")
# PG16.14 原始 ARC shape oracle，独立于试点。
# test_arc_shape_oracle.py 8a6c7eba348611215703313b131905596bf2183c914a9b1ab1546842c850b670
# arc-shape-oracle.log a0bb88bca24a29b384d6bf889156f949c628b4c3ecf956b6afbe3a7fc680ca10
_ARC_EXPECTED = {
    "arc_columns": (26, "ab7e6689e45bdcb4b989f5f353ce1fafcbc7ed3c90edb00f06e6a5c2c6c0ec0e"),
    "arc_constraints": (31, "d167bf47845dc56e127f5c99ec57cc5a44a4d1ce3ae7610bcfa440db3b1efcd3"),
    "arc_unique_indexes": (8, "b06e57c08bc9c4a55487e659a9875c089c96fc5caf96e4443a8b72812f0bf7e1"),
}
_ARC_QUERIES = {
    "arc_columns": text("""
        SELECT a.attnum,a.attname::text,pg_catalog.format_type(a.atttypid,a.atttypmod),a.attnotnull
        FROM pg_catalog.pg_attribute a
        WHERE a.attrelid='dayu_platform.agent_run_correlations'::pg_catalog.regclass
          AND a.attnum>0 AND NOT a.attisdropped
        ORDER BY 1
    """),
    "arc_constraints": text("""
        SELECT c.conname::text,c.contype::text,c.convalidated,c.condeferrable,c.condeferred,
               pg_catalog.pg_get_constraintdef(c.oid,false)
        FROM pg_catalog.pg_constraint c
        WHERE c.conrelid='dayu_platform.agent_run_correlations'::pg_catalog.regclass
        ORDER BY c.conname::text COLLATE "C"
    """),
    "arc_unique_indexes": text("""
        SELECT x.relname::text,i.indisunique,i.indisvalid,i.indisready,
               pg_catalog.pg_get_indexdef(i.indexrelid,0,false)
        FROM pg_catalog.pg_index i JOIN pg_catalog.pg_class x ON x.oid=i.indexrelid
        WHERE i.indrelid='dayu_platform.agent_run_correlations'::pg_catalog.regclass AND i.indisunique
        ORDER BY x.relname::text COLLATE "C"
    """),
}


@dataclass(frozen=True)
class _Owned:
    """原 fixture 在本进程创建并负责销毁的一套合成资源。"""

    admin: Engine
    app: Engine
    cluster: PlatformCluster = field(repr=False)


@contextmanager
def _owned_candidate(monkeypatch: pytest.MonkeyPatch, *, install: bool = True) -> Iterator[_Owned]:
    """装载冻结候选，捕获本测试拥有的容器句柄并沿原 fixture 清理。"""
    owned: list[PlatformCluster] = []

    def start() -> PlatformCluster:
        """启动原容器并捕获其原生所有权句柄。"""
        cluster = _start_cluster()
        owned.append(cluster)
        return cluster

    source = v6.pins._pinned(v6._CANDIDATE, v6._CANDIDATE_SHA)
    with monkeypatch.context() as patch:
        patch.setattr(v6, "_start_cluster", start)
        with contextmanager(v6._shadow_v6_database)(source) as (admin, app):
            if install:
                issuer._install_predecessors(admin)
            cluster, = owned
            yield _Owned(admin, app, cluster)


@contextmanager
def _observer(admin: Engine, *, repeatable: bool = False) -> Iterator[Connection]:
    """开启独立只读观察快照，清除 PostgreSQL 的进程统计缓存。"""
    with admin.begin() as conn:
        isolation = "REPEATABLE READ" if repeatable else "READ COMMITTED"
        conn.exec_driver_sql(f"SET TRANSACTION ISOLATION LEVEL {isolation}, READ ONLY")
        conn.exec_driver_sql("SELECT pg_catalog.pg_stat_clear_snapshot()")
        yield conn


def _aware(value: SqlScalar) -> datetime:
    """要求有限的原生带时区时间。"""
    assert type(value) is datetime and value.utcoffset() is not None
    assert 1 < value.year < 9999
    return value


def _directory(owned: _Owned) -> _B1ReservePilotIdentity:
    """独立复核固定 B1 源和真实 coinstall 目录后捕获实例身份。"""
    login = owned.app.url.username
    assert isinstance(login, str)
    with _observer(owned.admin, repeatable=True) as conn:
        conn.exec_driver_sql("SET LOCAL search_path=pg_catalog, pg_temp")
        admin = conn.execute(_ADMIN_LOCAL).mappings().one()
        assert admin["login_name"] == admin["effective_name"] == "postgres"
        assert admin["server_version_num"] == 160014
        roles = {row[0]: tuple(row[1:]) for row in conn.execute(_ROLE_SQL, {"names": [*_READ_ROLES, login]})}
        assert set(roles) == {*_READ_ROLES, login}
        assert roles[_OWNER][1:] == (False, False, False, False, False, False, False)
        assert (roles[_APP][1], *roles[_APP][3:]) == (False, False, False, False, False, False)
        login_oid = roles[login][0]
        assert tuple(roles[login][1:]) == (True, False, False, False, False, False, False)
        assert tuple(conn.execute(_MEMBERSHIP_SQL, {"login_oid": login_oid})) == ((_APP, False, True, False),)
        functions = installed._read_routines(conn, roles[_OWNER][0], installed=True, runtime_grants_applied=True)
        function_oids = tuple(oid for _, oid in functions)
        assert len(function_oids) == 4 and len(set(function_oids)) == 4
        columns = tuple(conn.exec_driver_sql(installed._ARC_COLUMNS_SQL).scalars())
        assert columns == b1._COLUMNS
        # 名称、列类型、约束/索引定义、完整策略、表及列授权，
        # 均以独立原生 oracle 的预期值核验，不把当前库目录摘要当预期。
        params = {"names": list(_DIRECTORY_RELATIONS)}
        directory_groups: list[tuple[str, int, str]] = []
        for group, query in (_DIRECTORY_QUERIES | _ARC_QUERIES).items():
            rows = [list(row) for row in conn.execute(query, params if group in _DIRECTORY_QUERIES else {})]
            wire = dumps(rows, ensure_ascii=True, separators=(",", ":")).encode()
            digest = sha256(wire).hexdigest()
            assert (len(rows), digest) == (_DIRECTORY_EXPECTED | _ARC_EXPECTED)[group], f"frozen B1 {group} directory differs"
            directory_groups.append((group, len(rows), digest))
        policy_oids = tuple(conn.execute(_POLICY_OIDS, params).scalars())
        assert len(policy_oids) == _DIRECTORY_EXPECTED["policy"][0] and len(set(policy_oids)) == len(policy_oids)
        schema_oid, table_oid = conn.exec_driver_sql("""
            SELECT 'dayu_platform'::regnamespace::oid::bigint,
                   'dayu_platform.agent_run_correlations'::regclass::oid::bigint
        """).one()
        directory_sha = sha256(repr((functions, columns, directory_groups, policy_oids, roles)).encode()).hexdigest()
        return _B1ReservePilotIdentity(
            uuid4(), uuid4(), admin["system_identifier"], _aware(admin["postmaster_start_at"]),
            admin["database_oid"], admin["database_name"], login_oid, login,
            roles[_APP][0], _APP, 160014, schema_oid, table_oid,
            (function_oids[0], function_oids[1], function_oids[2], function_oids[3]),
            policy_oids, directory_sha,
        )


@dataclass(frozen=True)
class _SeenBackend:
    """不携权限的单次物理后端观察。"""

    pid: int
    backend_start: datetime
    database_oid: int
    database_name: str
    login_oid: int
    login_name: str
    nonce: str = field(repr=False)


def _capture(conn: Connection) -> _SeenBackend:
    """同原生事务在 LOGIN 下读取自身统计，再恢复正常 app 角色。"""
    conn.exec_driver_sql("SET LOCAL ROLE NONE")
    login = conn.execute(_LOGIN_LOCAL).mappings().one()
    assert login["login_oid"] == login["effective_oid"] and login["login_name"] == login["effective_name"]
    assert login["login_flags"] == [True, False, False, False, False, False, False]
    backend_start = _aware(login["backend_start"])
    conn.exec_driver_sql("SET LOCAL ROLE dayu_platform_app")
    effective = conn.execute(text(_LOCAL)).mappings().one()
    assert effective["effective_name"] == _APP and effective["pid"] == login["pid"]
    app = conn.execute(_APP_LOCAL).mappings().one()
    assert app["effective_name"] == _APP and app["effective_oid"] != app["login_oid"]
    assert app["login_has_usage"] is False
    assert all(login[name] == app[name] for name in (
        "pid", "database_oid", "database_name", "login_oid", "login_name", "postmaster_start_at",
    ))
    return _SeenBackend(
        login["pid"], backend_start, login["database_oid"], login["database_name"],
        login["login_oid"], login["login_name"], "dayu-b1-" + token_hex(16),
    )


def _observe_backend(conn: Connection, proof: _SeenBackend) -> bool:
    """观察当前持有的具体后端及事务局部标记。"""
    return conn.execute(_OBSERVE, {
        "pid": proof.pid, "backend_start": proof.backend_start, "database_oid": proof.database_oid,
        "database_name": proof.database_name, "login_oid": proof.login_oid, "login_name": proof.login_name,
        "nonce": proof.nonce,
    }).scalar_one() == 1


def _set_name(conn: Connection, value: str) -> None:
    """写入精确事务局部 application_name。"""
    assert conn.execute(_SET_NAME, {"value": value}).scalar_one() == value


@dataclass
class _Pilot:
    """测试独占签发者及公开 Service/真实 PostgresJobStore。"""

    owned: _Owned
    identity: _B1ReservePilotIdentity
    store: jobs.PostgresJobStore
    service: JobService
    accepted: list[_SeenBackend]
    rejected: list[datetime]
    rejected_observers: list[str]
    retire: Callable[[], None]


class _NoHost:
    """保留与拒绝用例的 Host 陷阱。"""

    def get_run(self, run_id: str) -> Never:
        """试点触达 Host 时立即使测试失败。"""
        pytest.fail("B1 pilot reached Host")


@contextmanager
def _pilot(owned: _Owned) -> Iterator[_Pilot]:
    """签发一世代准入，只让同 Engine 的真实 app 接入普通 Service。"""
    identity = _directory(owned)
    factory = create_platform_session_factory(owned.app)
    accepted: list[_SeenBackend] = []
    rejected: list[datetime] = []
    rejected_observers: list[str] = []
    active = True

    def is_active(candidate: _B1ReservePilotIdentity) -> bool:
        """确认当前 fixture 以原实例证据存活。"""
        return active and candidate is identity

    def retire() -> None:
        """解除当前世代的准入。"""
        nonlocal active
        active = False

    def verify(conn: Connection) -> None:
        """在同 app Connection 和原 owner 管理连接之间核对物理后端。"""
        assert active and conn.engine is owned.app and conn.in_transaction()
        original = conn.exec_driver_sql(_APP_NAME).scalar_one()
        backend = _capture(conn)
        app = conn.execute(_APP_LOCAL).mappings().one()
        generation = _aware(app["postmaster_start_at"])
        if generation != identity.postmaster_start_at:
            rejected.append(generation)
            raise ValueError("unexpected PostgreSQL postmaster generation")
        assert (app["server_version_num"], app["schema_oid"], app["correlation_table_oid"], app["effective_oid"]) == (
            identity.server_version_num, identity.schema_oid, identity.correlation_table_oid, identity.effective_app_oid,
        )
        assert (backend.database_oid, backend.database_name, backend.login_oid, backend.login_name) == (
            identity.database_oid, identity.database_name, identity.session_login_oid, identity.session_login_name,
        )
        assert len(backend.nonce.encode("ascii")) == 40
        _set_name(conn, backend.nonce)
        with _observer(owned.admin) as observer:
            actual = observer.execute(_ADMIN_LOCAL).mappings().one()
            system_identifier = actual["system_identifier"]
            assert type(system_identifier) is str
            if system_identifier != identity.system_identifier:
                rejected_observers.append(system_identifier)
                raise ValueError("unexpected PostgreSQL observer system identifier")
            assert actual["pid"] != backend.pid
            assert (actual["postmaster_start_at"], actual["database_oid"], actual["database_name"]) == (
                identity.postmaster_start_at, identity.database_oid, identity.database_name,
            )
            assert active and _observe_backend(observer, backend)
        _set_name(conn, original)
        assert conn.exec_driver_sql(_APP_NAME).scalar_one() == original
        restored = conn.execute(_APP_LOCAL).mappings().one()
        assert conn.in_transaction() and restored == app
        accepted.append(backend)

    admission = _B1ReservePilotAdmission(owned.app, factory, identity, is_active, verify)
    store = jobs.PostgresJobStore(factory, _b1_reserve_pilot=admission)
    descriptors = JobHandlerRegistry()
    descriptors.register_descriptor(_DESCRIPTOR)
    descriptors.seal()
    execution = JobExecutionRegistry(descriptors)
    execution.seal()
    service = JobService(job_store=store, descriptor_registry=descriptors, execution_registry=execution, host_run_reader=_NoHost())
    try:
        yield _Pilot(owned, identity, store, service, accepted, rejected, rejected_observers, retire)
    finally:
        retire()


def _queue(pilot: _Pilot, *, deadline_seconds: int = 120) -> tuple[TenantScope, JobClaim]:
    """从原合成项目父链通过同一实际 Service 入队并领取。"""
    admin = pilot.owned.admin
    portfolio, receipt = issuer.genesis._parents_and_genesis(admin)
    tenant = portfolio["tenant_id"]
    assert type(tenant) is UUID
    with admin.begin() as conn:
        b1._set_tenant(conn, tenant)
        issuer.genesis._insert(conn, issuer.genesis._PORTFOLIO, portfolio)
        issuer.genesis._insert(conn, issuer.genesis._RECEIPT, receipt)
        unit, _ = issuer.physical._unit_scope(conn, portfolio, issuer.runtime._lot(conn, portfolio))
        issuer.phase._set_batch_phase(conn, unit, "FROZEN")
    scope = Principal(tenant_id=TenantId(str(tenant)), user_id="synthetic-b1-pilot").to_scope()
    now = issuer._pg_clock(admin)
    payload = build_canonical_document(
        {name: str(unit[name]) for name in issuer.phase._UNIT_KEY},
        schema_name=_DESCRIPTOR.payload_schema_name, schema_version=_DESCRIPTOR.payload_schema_version,
    )
    queued = pilot.service.enqueue(scope, JobEnqueueRequest(
        _DESCRIPTOR, f"research-primary:{unit['unit_id']}:b1", payload,
        now - timedelta(seconds=1), now + timedelta(seconds=deadline_seconds),
    ))
    claim = pilot.service.claim(scope, "synthetic-b1-pilot")
    assert claim is not None and claim.job_id == queued.job_id and claim.payload == payload
    assert claim.descriptor == _DESCRIPTOR and claim.lease.expires_at - claim.lease.acquired_at == timedelta(seconds=300)
    return scope, claim


def _snapshot(admin: Engine) -> dict[str, tuple[str, ...]]:
    """用独立只读事务比较两个租户的完整 Job、ARC 和补集关系。"""
    with _observer(admin, repeatable=True) as conn:
        conn.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
        return {
            name: tuple(conn.exec_driver_sql(f"""
                SELECT pg_catalog.row_to_json(r)::text FROM dayu_platform.{name} r ORDER BY 1
            """).scalars())
            for name in _TABLES
        }


def _arc(admin: Engine, scope: TenantScope) -> Row:
    """独立读回真实 26 列，无发行调用。"""
    with _observer(admin, repeatable=True) as conn:
        b1._set_tenant(conn, UUID(scope.tenant_id.value))
        row = conn.execute(text("""
            SELECT * FROM dayu_platform.agent_run_correlations WHERE tenant_id=CAST(:tenant_id AS uuid)
        """), {"tenant_id": scope.tenant_id.value}).mappings().one()
        assert tuple(row) == b1._COLUMNS
        return dict(row)


@contextmanager
def _statements(engine: Engine) -> Iterator[list[str]]:
    """记录实际 app SQL 文本，保持绑定值及 raw token 私有。"""
    statements: list[str] = []

    def record(
        _connection: Connection, _cursor: DBAPICursor, statement: str, _parameters: SqlParameters,
        _context: ExecutionContext | None, _executemany: bool,
    ) -> None:
        """逐次观察经物理 Connection 发出的 SQL。"""
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", record)


def _assert_no_business(statements: list[str]) -> None:
    """允许 backend/角色探针，要求事务租户根和所有业务语句为零。"""
    assert not any(
        "app.tenant_id" in statement or "dayu_platform.organizations" in statement
        or "reserve_agent_run_correlation_v2" in statement or "dayu_platform.job_runs" in statement
        or "INSERT INTO" in statement or "UPDATE dayu_platform" in statement
        for statement in statements
    )


def _assert_reserve_order(statements: list[str]) -> None:
    """验证恢复 application_name 后才触及 tenant/root/lower。"""
    restore = [index for index, stmt in enumerate(statements) if "set_config('application_name'" in stmt]
    tenant = [index for index, stmt in enumerate(statements) if "set_config('app.tenant_id'" in stmt]
    root = [index for index, stmt in enumerate(statements) if "dayu_platform.organizations" in stmt]
    lower = [index for index, stmt in enumerate(statements) if "reserve_agent_run_correlation_v2" in stmt]
    assert len(restore) == 2 and len(tenant) == len(root) == len(lower) == 1
    assert restore[0] < restore[1] < tenant[0] < root[0] < lower[0]
    assert not any("INSERT INTO dayu_platform" in stmt for stmt in statements)


def _capture_results(monkeypatch: pytest.MonkeyPatch) -> list[Row]:
    """观察真实仓储 mapper 输入，原映射和真实 SQL 均照常运行。"""
    observed: list[Row] = []
    decoder = jobs._decode_b1_reserve_row

    def capture(row: RowMapping, tenant_id: TenantId, lease: JobLeaseHandle, token_sha256: str) -> jobs._B1ReserveResult:
        """逐列记录真实返回和校验结果。"""
        result = decoder(row, tenant_id, lease, token_sha256)
        assert tuple(row) == (*b1._COLUMNS, *_SUFFIX)
        observed.append(dict(row))
        return result

    monkeypatch.setattr(jobs, "_decode_b1_reserve_row", capture)
    return observed


def _expire_attempt(admin: Engine, scope: TenantScope, claim: JobClaim, *, in_future: timedelta) -> datetime:
    """安排合成可续 attempt 的实库到期边界，保留不可变 lease 父行。"""
    stamp = issuer._pg_clock(admin) + in_future
    with admin.begin() as conn:
        b1._set_tenant(conn, UUID(scope.tenant_id.value))
        row = conn.execute(text("""
            UPDATE dayu_platform.job_attempts SET lease_expires_at=:stamp
            WHERE (tenant_id,job_run_id,id)=(CAST(:tenant AS uuid),:job,:attempt)
            RETURNING lease_expires_at
        """), {"tenant": scope.tenant_id.value, "job": claim.job_id, "attempt": claim.attempt_id, "stamp": stamp}).one()
        assert row[0] == stamp
    return stamp


def _assert_created(scope: TenantScope, claim: JobClaim, correlation_id: UUID, row: Row) -> None:
    """独立复算 ARC 的原 slot 指纹、全部初始字段以及两次 PG 时钟。"""
    persisted = {name: row[name] for name in b1._COLUMNS}
    when = _aware(row["transaction_now"])
    tenant = UUID(scope.tenant_id.value)
    assert row["result_kind"] == "CREATED" and when <= _aware(row["database_now"])
    token_sha = sha256(claim.lease.raw_token.encode()).hexdigest()
    base = b1._expected_reserved(b1._Parents(tenant, tenant, claim.job_id, claim.attempt_id, str(row["idempotency_key"])),
                                correlation_id, when)
    base["original_invocation_attempt_fence"] = claim.lease.fence
    base["original_invocation_attempt_token_sha256"] = token_sha
    base["invocation_authority_slot_fingerprint"] = b1._slot_fingerprint(
        tenant, claim.job_id, correlation_id, f"run_{claim.attempt_id.hex}", claim.attempt_id, claim.lease.fence, token_sha,
    )
    assert persisted == base


def test_b1_pilot_service_commit_ack_reconnect_and_historical_replay(monkeypatch: pytest.MonkeyPatch) -> None:
    """证明真实 Service 提交、关闭原 backend、同句柄换连与过期读回。"""
    with _owned_candidate(monkeypatch) as owned, _pilot(owned) as pilot:
        scope, claim = _queue(pilot)
        _queue(pilot)
        before = _snapshot(owned.admin)
        directory_before = issuer._catalog(owned.admin)
        with pytest.raises(DBAPIError) as raw_denied:
            jobs.PostgresJobStore(create_platform_session_factory(owned.app)).reserve_agent_run_correlation(scope, claim.lease)
        cause = raw_denied.value.orig
        assert isinstance(cause, PsycopgError) and cause.sqlstate == "42501"
        result_rows = _capture_results(monkeypatch)
        commit = owned.app.dialect.do_commit
        committed: list[int] = []

        def lose_ack(conn: PoolProxiedConnection) -> None:
            """仅在真实 server COMMIT 后关闭原物理 backend。"""
            driver = conn.driver_connection
            assert isinstance(driver, PsycopgConnection)
            pid = driver.info.backend_pid
            commit(conn)
            driver.close()
            committed.append(pid)
            raise OSError("synthetic B1 confirmation lost")

        with _statements(owned.app) as statements, monkeypatch.context() as patch:
            patch.setattr(owned.app.dialect, "do_commit", lose_ack)
            with pytest.raises(JobRepositoryFailureError):
                pilot.service.reserve_agent_run_correlation(scope, claim.lease)
        _assert_reserve_order(statements)
        assert len(committed) == 1 and committed[0] == pilot.accepted[-1].pid
        durable = _arc(owned.admin, scope)
        assert isinstance(correlation_id := durable["id"], UUID)
        _assert_created(scope, claim, correlation_id, result_rows[0])
        assert {key: result_rows[0][key] for key in b1._COLUMNS} == durable
        after = _snapshot(owned.admin)
        assert len(after["agent_run_correlations"]) == 1
        assert {**after, "agent_run_correlations": ()} == before

        with _statements(owned.app) as replay_statements:
            replay = pilot.service.reserve_agent_run_correlation(scope, claim.lease)
        _assert_reserve_order(replay_statements)
        assert pilot.accepted[-1].pid != committed[0]
        assert replay.id == correlation_id and replay.created_at == durable["created_at"]
        assert replay.attempt_id == claim.attempt_id and replay.tenant_id == scope.tenant_id
        assert replay.reserved_host_run_id == durable["reserved_host_run_id"]
        assert result_rows[1] == {**durable, "result_kind": "EXACT_REPLAY", "transaction_now": None, "database_now": None}
        assert _snapshot(owned.admin) == after

        expired_at = _expire_attempt(owned.admin, scope, claim, in_future=timedelta(milliseconds=50))
        issuer._wait_clock(owned.admin, expired_at)
        historical_snapshot = _snapshot(owned.admin)
        assert pilot.service.reserve_agent_run_correlation(scope, claim.lease) == replay
        assert result_rows[2] == result_rows[1]
        assert _snapshot(owned.admin) == historical_snapshot
        assert issuer._catalog(owned.admin) == directory_before


def test_b1_pilot_rejects_unadopted_methods_before_session(monkeypatch: pytest.MonkeyPatch) -> None:
    """穷尽公开 Store 入口，验证旧 START/观测/结算等边在 SQL 前封口。"""
    with _owned_candidate(monkeypatch) as owned, _pilot(owned) as pilot:
        scope, claim = _queue(pilot)
        corr = pilot.service.reserve_agent_run_correlation(scope, claim.lease)
        before = _snapshot(owned.admin)
        calls = len(pilot.accepted)
        legacy = jobs.PostgresJobStore(create_platform_session_factory(owned.app))
        checkouts: list[int] = []

        def checkout(conn: PsycopgConnection, _record: ConnectionPoolEntry, _proxy: PoolProxiedConnection) -> None:
            """在执行 SQL 前计数任何物理 checkout。"""
            checkouts.append(conn.info.backend_pid)

        with _statements(owned.app) as statements:
            event.listen(owned.app.pool, "checkout", checkout)
            try:
                with pytest.raises(JobRepositoryFailureError):
                    legacy._reserve_agent_run_correlation_v2(scope, claim.lease)
                _assert_blocked(pilot, scope, claim, corr)
            finally:
                event.remove(owned.app.pool, "checkout", checkout)
        assert not statements and not checkouts and len(pilot.accepted) == calls
        assert _snapshot(owned.admin) == before


_BlockedParameters = ParamSpec("_BlockedParameters")
_BlockedResult = TypeVar("_BlockedResult")


def _blocked_store_call(
    method: Callable[_BlockedParameters, _BlockedResult], /,
    *args: _BlockedParameters.args, **kwargs: _BlockedParameters.kwargs,
) -> str:
    """以静态签名调用一个真实 store 方法，并记下被实际覆盖的方法名。

    Args:
        method: 待核验的 store 绑定方法。
        *args: 该方法声明的位置参数。
        **kwargs: 该方法声明的关键字参数。
    Returns:
        实际调用并拒绝的公开方法名。
    Raises:
        AssertionError: 该方法未按预期在仓储边界拒绝。
    """
    with pytest.raises(JobRepositoryFailureError):
        method(*args, **kwargs)
    return method.__name__


def _assert_blocked(pilot: _Pilot, scope: TenantScope, claim: JobClaim, corr: AgentRunCorrelation) -> None:
    """走真实旧 Store 和 Service 入口，确定拒绝发生在任何下一步之前。

    Args:
        pilot: 持有真实试点 store 与 Service 的原连接作用域。
        scope: 当前合成工作单元的租户。
        claim: 持有合成 lease 的原领取结果。
        corr: 该 lease 实际绑定的 correlation。
    Returns:
        无。
    Raises:
        AssertionError: 公开入口未全部覆盖，或原拒绝条件失效。
    """
    store, lease = pilot.store, claim.lease
    outcome = _outcome_request()
    outcome_scope = _outcome_scope(outcome)
    observation = _map_run_record_to_observation(
        correlation_id=corr.id, reserved_host_run_id=corr.reserved_host_run_id, record=None,
    )
    issue = BoundAgentSendAuthorityStoreRequestV1(
        1, corr.id, corr.reserved_host_run_id, uuid4(), 1, "a" * 64, "b" * 64, 1_000,
    )
    observed = {
        _blocked_store_call(store.get_by_idempotency_key, scope, descriptor=_DESCRIPTOR, idempotency_key="synthetic"),
        _blocked_store_call(store.heartbeat, scope, lease),
        _blocked_store_call(store.complete, scope, lease, JobCompletion(claim.payload)),
        _blocked_store_call(store.fail, scope, lease, JobFailure(SafeJobErrorCode.HANDLER_REJECTED, False)),
        _blocked_store_call(store.cancel, scope, JobCancellationRequest(claim.job_id, "synthetic")),
        _blocked_store_call(store.recover, scope),
        _blocked_store_call(store.get_agent_run_correlation, scope, corr.id),
        _blocked_store_call(store.list_expired_agent_run_correlations, scope),
        _blocked_store_call(store.list_governable_agent_runs, scope, None, limit=1),
        _blocked_store_call(store.authorize_agent_run_start, scope, lease, corr.id),
        _blocked_store_call(store.reconcile_agent_run_terminal, scope, corr.id, observation),
        _blocked_store_call(store.recover_agent_run_after_no_host, scope, corr.id, observation.sha256),
        _blocked_store_call(store.issue_bound_agent_send_authority, scope, lease, request=issue),
        _blocked_store_call(store.commit_agent_run_outcome, outcome_scope, _outcome_lease(outcome), outcome),
        _blocked_store_call(store.read_agent_run_outcome, outcome_scope, AgentRunOutcomeCommitKeyV1(
            outcome_scope.tenant_id, outcome.sink_key_sha256,
        )),
    }
    assert {name for name, value in vars(jobs.PostgresJobStore).items()
            if not name.startswith("_") and callable(value)} == {
        *observed, "enqueue", "claim", "reserve_agent_run_correlation",
    }
    with pytest.raises(JobRepositoryFailureError):
        pilot.service.authorize_agent_run_start(scope, claim.lease, corr.id)
    with pytest.raises(JobRepositoryFailureError):
        pilot.service.reconcile_agent_run_terminal(scope, corr.id)
    with pytest.raises(JobRepositoryFailureError):
        pilot.service.govern_agent_runs(scope, None, limit=1)
    with pytest.raises(JobRepositoryFailureError):
        pilot.service.recover(scope)
    pilot.retire()
    with pytest.raises(JobRepositoryFailureError):
        pilot.service.reserve_agent_run_correlation(scope, claim.lease)


@contextmanager
def _retarget(app: Engine, replacement: Engine) -> Iterator[list[tuple[int, str]]]:
    """保持原 Engine/factory，仅替换当次实际 psycopg 连接以验证拒绝。"""
    app.dispose()
    diverted: list[tuple[int, str]] = []

    def redirect(
        _dialect: Dialect, _record: ConnectionPoolEntry, _args: list[str], _kwargs: dict[str, str],
    ) -> PsycopgConnection:
        """用独占合成连接实际进入另一个后端。"""
        args, kwargs = replacement.dialect.create_connect_args(replacement.url)
        conn = replacement.dialect.connect(*args, **kwargs)
        assert isinstance(conn, PsycopgConnection)
        diverted.append((conn.info.backend_pid, conn.info.user))
        return conn

    event.listen(app, "do_connect", redirect)
    try:
        yield diverted
    finally:
        event.remove(app, "do_connect", redirect)
        app.dispose()


@contextmanager
def _other_login(owned: _Owned) -> Iterator[Engine]:
    """另一个私有合成 LOGIN 仅具有与原夹具相同的精确 app membership。"""
    database = owned.app.url.database
    assert type(database) is str
    login = create_temporary_login(owned.cluster, database, member_of="")
    try:
        with owned.admin.begin() as conn:
            name = conn.dialect.identifier_preparer.quote_identifier(login.role)
            conn.exec_driver_sql(f"ALTER ROLE {name} NOINHERIT")
            conn.exec_driver_sql(f"GRANT dayu_platform_app TO {name} WITH INHERIT FALSE, SET TRUE, ADMIN FALSE")
        engine = create_engine(login.dsn, hide_parameters=True)
        try:
            yield engine
        finally:
            engine.dispose()
    finally:
        drop_temporary_login(owned.cluster, login)


def test_b1_pilot_physical_wrong_checkout_and_independent_nonce(monkeypatch: pytest.MonkeyPatch) -> None:
    """同 Engine 真实错接先拒绝，另测正反统计共观测原语。"""
    with _owned_candidate(monkeypatch) as owned, _pilot(owned) as pilot, _owned_candidate(monkeypatch, install=False) as foreign:
        scope, claim = _queue(pilot)
        before = _snapshot(owned.admin)
        with _observer(foreign.admin) as reader:
            other = reader.execute(_ADMIN_LOCAL).mappings().one()
            foreign_generation = _aware(other["postmaster_start_at"])
            assert other["system_identifier"] != pilot.identity.system_identifier
            assert foreign_generation != pilot.identity.postmaster_start_at
        with foreign.app.begin() as connection:
            probe = _capture(connection)
            original = connection.exec_driver_sql(_APP_NAME).scalar_one()
            _set_name(connection, probe.nonce)
            with _observer(foreign.admin) as owner, _observer(owned.admin) as independent:
                assert _observe_backend(owner, probe)
                assert not _observe_backend(independent, probe)
            _set_name(connection, original)
            assert connection.exec_driver_sql(_APP_NAME).scalar_one() == original
            assert connection.exec_driver_sql("SELECT pg_catalog.pg_current_xact_id_if_assigned() IS NULL").scalar_one() is True

        foreign_login = foreign.app.url.username
        assert type(foreign_login) is str
        with _retarget(owned.app, foreign.app) as diverted, _statements(owned.app) as statements:
            with _checked_rollback(owned.app, foreign_login), pytest.raises(JobRepositoryFailureError):
                pilot.service.reserve_agent_run_correlation(scope, claim.lease)
        assert len(diverted) == 1 and pilot.rejected == [foreign_generation]
        _assert_no_business(statements)
        assert _snapshot(owned.admin) == before
        with _observer(foreign.admin) as reader:
            assert not tuple(reader.exec_driver_sql("SELECT * FROM dayu_platform.agent_run_correlations"))
        _assert_foreign_observer_refused(pilot, scope, claim, foreign, str(other["system_identifier"]))
        assert _snapshot(owned.admin) == before
        assert pilot.service.reserve_agent_run_correlation(scope, claim.lease).attempt_id == claim.attempt_id


def _idle_backend_identity(driver: PsycopgConnection) -> tuple[int, str, str, str]:
    """在正常 begin listener 前读取 idle 物理连接的名称与角色，再清理读事务。"""
    try:
        with driver.cursor() as cursor:
            cursor.execute("""
                SELECT pg_catalog.pg_backend_pid(),pg_catalog.current_setting('application_name'),
                       session_user::text,current_user::text
            """)
            row = cursor.fetchone()
            assert row is not None
            pid, app_name, login, current_role = row
            assert type(pid) is int
            assert type(app_name) is str and type(login) is str and type(current_role) is str
            return pid, app_name, login, current_role
    finally:
        driver.rollback()


@contextmanager
def _checked_rollback(app: Engine, expected_login: str) -> Iterator[str]:
    """证明实际失败 Session 的原 driver 回滚、回池并恢复角色及名称。"""
    with app.connect() as conn:
        driver = conn.connection.driver_connection
        assert isinstance(driver, PsycopgConnection)
        original = _idle_backend_identity(driver)
        assert original[2:] == (expected_login, expected_login)

    events: list[tuple[str, PsycopgConnection]] = []

    def checked_out(raw: PsycopgConnection, _record: ConnectionPoolEntry, _proxy: PoolProxiedConnection) -> None:
        """记录失败调用实际借出的原生连接。"""
        events.append(("checkout", raw))

    def rolled_back(conn: Connection) -> None:
        """记录事务回滚使用的原生连接。"""
        raw = conn.connection.driver_connection
        assert isinstance(raw, PsycopgConnection)
        events.append(("rollback", raw))

    def checked_in(raw: PsycopgConnection | None, _record: ConnectionPoolEntry) -> None:
        """要求原连接回池，不能靠丢弃连接清理。"""
        assert isinstance(raw, PsycopgConnection)
        events.append(("checkin", raw))

    event.listen(app.pool, "checkout", checked_out)
    event.listen(app, "rollback", rolled_back)
    event.listen(app.pool, "checkin", checked_in)
    try:
        yield original[1]
    finally:
        event.remove(app.pool, "checkout", checked_out)
        event.remove(app, "rollback", rolled_back)
        event.remove(app.pool, "checkin", checked_in)

    assert [op for op, _ in events] == ["checkout", "rollback", "checkin"]
    assert all(raw is driver for _, raw in events)
    with app.connect() as conn:
        assert conn.connection.driver_connection is driver
        assert _idle_backend_identity(driver) == original


def _assert_foreign_observer_refused(
    pilot: _Pilot, scope: TenantScope, claim: JobClaim, foreign: _Owned, foreign_system_identifier: str,
) -> None:
    """真实受信 app 遇到异库 observer 后验证原物理连接清理。"""
    app = pilot.owned.app
    app.dispose()
    prior_name = "synthetic-b1-observer-baseline"
    with app.begin() as conn:
        assert conn.execute(text("""
            SELECT pg_catalog.set_config('application_name', :value, false)
        """), {"value": prior_name}).scalar_one() == prior_name

    with _retarget(pilot.owned.admin, foreign.admin) as diverted, _statements(app) as statements:
        with _checked_rollback(app, pilot.identity.session_login_name) as original:
            assert original == prior_name
            with pytest.raises(JobRepositoryFailureError):
                pilot.service.reserve_agent_run_correlation(scope, claim.lease)
    assert len(diverted) == 1 and pilot.rejected_observers == [foreign_system_identifier]
    markers = [statement for statement in statements if "set_config('application_name'" in statement]
    assert len(markers) == 1
    _assert_no_business(statements)


def test_b1_pilot_rejects_postmaster_restart_with_original_data(monkeypatch: pytest.MonkeyPatch) -> None:
    """重启原拥有容器，系统 ID、schema、行相同且旧世代仍被拒。"""
    with _owned_candidate(monkeypatch) as owned, _pilot(owned) as pilot:
        scope, claim = _queue(pilot)
        issued = pilot.service.reserve_agent_run_correlation(scope, claim.lease)
        before = _snapshot(owned.admin)
        target = owned.cluster.container_name
        label = _run_docker(["container", "inspect", "--format", '{{ index .Config.Labels "dayu-slice11.owner" }}', target])
        container_id = _run_docker(["container", "inspect", "--format", "{{.Id}}", target])
        assert label == owned.cluster.owner_label and len(container_id) == 64
        owned.app.dispose()
        owned.admin.dispose()
        _run_docker(["container", "restart", "--time", "10", container_id])
        _wait_postgres_ready(target)
        assert _run_docker(["container", "inspect", "--format", "{{.Id}}", target]) == container_id
        with _observer(owned.admin) as reader:
            current = reader.execute(_ADMIN_LOCAL).mappings().one()
            generation = _aware(current["postmaster_start_at"])
            assert current["system_identifier"] == pilot.identity.system_identifier
            assert current["database_oid"] == pilot.identity.database_oid
            assert generation > pilot.identity.postmaster_start_at
        assert _snapshot(owned.admin) == before
        assert _arc(owned.admin, scope)["id"] == issued.id
        with _statements(owned.app) as statements, _checked_rollback(owned.app, pilot.identity.session_login_name):
            with pytest.raises(JobRepositoryFailureError):
                pilot.service.reserve_agent_run_correlation(scope, claim.lease)
        assert pilot.rejected == [generation]
        _assert_no_business(statements)
        assert _snapshot(owned.admin) == before


@pytest.mark.parametrize("expired", ("lease", "deadline"))
def test_b1_pilot_uses_postlock_time_and_refuses_hostile_lineage(
    monkeypatch: pytest.MonkeyPatch, expired: str,
) -> None:
    """真正 Job 锁阻塞到时限后只返回原类型错误，保持全关系无变更。"""
    with _owned_candidate(monkeypatch) as owned, _pilot(owned) as pilot:
        scope, claim = _queue(pilot, deadline_seconds=8 if expired == "deadline" else 120)
        other_scope, _ = _queue(pilot)
        prior = _snapshot(owned.admin)
        with _statements(owned.app) as denied:
            with pytest.raises(JobLeaseLostError):
                pilot.service.reserve_agent_run_correlation(other_scope, claim.lease)
        assert not denied
        with pytest.raises(JobLeaseLostError):
            pilot.service.reserve_agent_run_correlation(scope, replace(claim.lease, raw_token=token_hex(32)))
        for lease in (
            replace(claim.lease, job_id=uuid4()),
            replace(claim.lease, attempt_id=uuid4()),
            replace(claim.lease, fence=claim.lease.fence + 1),
        ):
            with pytest.raises(JobLeaseLostError):
                pilot.service.reserve_agent_run_correlation(scope, lease)
        assert _snapshot(owned.admin) == prior
        if expired == "lease":
            cut = _expire_attempt(owned.admin, scope, claim, in_future=timedelta(seconds=3))
        else:
            cut = claim.deadline_at
        before = _snapshot(owned.admin)
        with owned.admin.connect() as locker, ThreadPoolExecutor(max_workers=1) as pool:
            transaction = locker.begin()
            b1._set_tenant(locker, UUID(scope.tenant_id.value))
            locker.execute(text("SELECT id FROM dayu_platform.job_runs WHERE id=:job FOR UPDATE"), {"job": claim.job_id}).one()
            pid = locker.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
            accepted_before = len(pilot.accepted)
            future = pool.submit(pilot.service.reserve_agent_run_correlation, scope, claim.lease)
            try:
                until = monotonic() + 8
                with _observer(owned.admin) as reader:
                    while True:
                        if len(pilot.accepted) > accepted_before and reader.execute(issuer._BLOCKED, {
                            "locker": pid, "waiting": pilot.accepted[-1].pid, "relation": "dayu_platform.job_runs",
                        }).scalar_one():
                            break
                        assert not future.done() and monotonic() < until
                        sleep(0.02)
                assert issuer._pg_clock(owned.admin) < cut
                issuer._wait_clock(owned.admin, cut)
            finally:
                transaction.rollback()
            reason = JobLeaseLostError if expired == "lease" else JobDeadlineExceededError
            with pytest.raises(reason):
                future.result(timeout=8)
        assert _snapshot(owned.admin) == before


def test_b1_pilot_same_key_contention_and_cancel(monkeypatch: pytest.MonkeyPatch) -> None:
    """真实等待首个 COMMIT 后同句柄只回读，fresh cancel 则拒绝。"""
    with _owned_candidate(monkeypatch) as owned, _pilot(owned) as pilot:
        scope, claim = _queue(pilot)
        result_rows = _capture_results(monkeypatch)
        release = Event()
        parked = Event()
        owners: list[int] = []
        commit = owned.app.dialect.do_commit

        def hold_first(conn: PoolProxiedConnection) -> None:
            """置留第一物理事务，第二连接随后真实等待 Job 元组锁。"""
            driver = conn.driver_connection
            assert isinstance(driver, PsycopgConnection)
            if not owners:
                owners.append(driver.info.backend_pid)
                parked.set()
                assert release.wait(timeout=16)
            commit(conn)

        with ThreadPoolExecutor(max_workers=2) as pool, monkeypatch.context() as patch:
            patch.setattr(owned.app.dialect, "do_commit", hold_first)
            left = pool.submit(pilot.service.reserve_agent_run_correlation, scope, claim.lease)
            try:
                assert parked.wait(timeout=8)
                accepted_before = len(pilot.accepted)
                right = pool.submit(pilot.service.reserve_agent_run_correlation, scope, claim.lease)
                until = monotonic() + 8
                with _observer(owned.admin) as reader:
                    while True:
                        if len(pilot.accepted) > accepted_before and reader.execute(issuer._BLOCKED, {
                            "locker": owners[0], "waiting": pilot.accepted[-1].pid, "relation": "dayu_platform.job_runs",
                        }).scalar_one():
                            break
                        assert not right.done() and monotonic() < until
                        sleep(0.02)
                assert not left.done() and not right.done()
            finally:
                release.set()
            primary: AgentRunCorrelation = left.result(timeout=8)
            assert primary == right.result(timeout=8)
        durable = _arc(owned.admin, scope)
        _assert_created(scope, claim, primary.id, result_rows[0])
        assert result_rows[1] == {**durable, "result_kind": "EXACT_REPLAY", "transaction_now": None, "database_now": None}

        cancel_scope, other = _queue(pilot)
        jobs.PostgresJobStore(create_platform_session_factory(owned.app)).cancel(
            cancel_scope, JobCancellationRequest(other.job_id, "synthetic-cancel"),
        )
        before = _snapshot(owned.admin)
        with pytest.raises(JobStateConflictError):
            pilot.service.reserve_agent_run_correlation(cancel_scope, other.lease)
        assert _snapshot(owned.admin) == before


@pytest.mark.parametrize("changed", ("policy", "column_acl"))
def test_b1_pilot_exact_directory_refuses_material_drift(monkeypatch: pytest.MonkeyPatch, changed: str) -> None:
    """只在独占合成库放宽策略或列权限，证明目录变化阻断签发。"""
    with _owned_candidate(monkeypatch) as owned:
        before = _directory(owned)
        with owned.admin.begin() as conn:
            conn.exec_driver_sql("SET LOCAL search_path=pg_catalog, pg_temp")
            if changed == "policy":
                predicate = """
                    SELECT pg_catalog.pg_get_expr(p.polqual,p.polrelid,false)
                    FROM pg_catalog.pg_policy p
                    WHERE p.polrelid='dayu_platform.job_attempts'::regclass
                      AND p.polname='staged_o15_attempt_scope_v1'
                """
                original = conn.exec_driver_sql(predicate).scalar_one()
                # 仍保留原 descriptor 谓词，额外允许任何同视域 attempt。
                conn.exec_driver_sql(f"""
                    ALTER POLICY staged_o15_attempt_scope_v1 ON dayu_platform.job_attempts
                    USING (({original}) OR true)
                """)
                broadened = conn.exec_driver_sql(predicate).scalar_one()
                assert broadened != original and broadened.rstrip(")").endswith(" OR true")
                assert all(fragment in broadened for fragment in (
                    "fixture_research_primary", "fixture.research-primary", "lease_duration_seconds = 300",
                    "investment.shadow.research.continue.v1", "investment.shadow.research-continuation",
                    "lease_duration_seconds = 30",
                ))
            else:
                privilege = """
                    SELECT pg_catalog.has_column_privilege(
                        'dayu_platform_function_owner','dayu_platform.job_attempts','worker_id','UPDATE'
                    )
                """
                assert conn.exec_driver_sql(privilege).scalar_one() is False
                conn.exec_driver_sql("""
                    GRANT UPDATE (worker_id) ON dayu_platform.job_attempts TO dayu_platform_function_owner
                """)
                assert conn.exec_driver_sql(privilege).scalar_one() is True

        def denied_issuance() -> Never:
            """发现目录漂移后绝不能到达试点准入构造。"""
            pytest.fail("drifted B1 directory reached admission issuance")

        with _statements(owned.app) as statements, monkeypatch.context() as patch:
            patch.setattr(f"{__name__}._B1ReservePilotAdmission", denied_issuance)
            with pytest.raises(AssertionError, match=f"frozen B1 {changed} directory differs"):
                with _pilot(owned):
                    pytest.fail("drifted B1 directory entered a Service scope")
        assert not statements
        with _observer(owned.admin) as reader:
            assert reader.execute(_ADMIN_LOCAL).mappings().one()["system_identifier"] == before.system_identifier
            assert not tuple(reader.exec_driver_sql("SELECT * FROM dayu_platform.agent_run_correlations"))


def test_b1_pilot_rejects_login_and_effective_role_drift(monkeypatch: pytest.MonkeyPatch) -> None:
    """真实不同 LOGIN 和错误恢复 APP 都在 tenant/root 之前失败。"""
    with _owned_candidate(monkeypatch) as owned, _pilot(owned) as pilot:
        scope, claim = _queue(pilot)
        before = _snapshot(owned.admin)
        checked = len(pilot.accepted)
        with _other_login(owned) as foreign, _retarget(owned.app, foreign) as diverted:
            expected_login = foreign.url.username
            assert type(expected_login) is str
            with _statements(owned.app) as login_statements, _checked_rollback(owned.app, expected_login):
                with pytest.raises(JobRepositoryFailureError):
                    pilot.service.reserve_agent_run_correlation(scope, claim.lease)
        (_, login_name), = diverted
        assert login_name != pilot.identity.session_login_name
        assert any("activity.backend_start" in stmt for stmt in login_statements)
        _assert_no_business(login_statements)

        captured_login = False
        restored_roles: list[str] = []

        def reset_app(
            _conn: Connection, cursor: DBAPICursor, stmt: str, _params: SqlParameters,
            _context: ExecutionContext | None, _executemany: bool,
        ) -> None:
            """同后端读取 LOGIN 后，只在恢复 APP 的原步骤模拟角色漂移。"""
            nonlocal captured_login
            if "activity.backend_start" in stmt:
                captured_login = True
            if captured_login and stmt.strip() == "SET LOCAL ROLE dayu_platform_app":
                cursor.execute("SET LOCAL ROLE NONE")
                cursor.execute("SELECT current_user::text")
                row = cursor.fetchone()
                assert row is not None and type(row[0]) is str
                restored_roles.append(row[0])

        event.listen(owned.app, "after_cursor_execute", reset_app)
        try:
            with _statements(owned.app) as role_statements, _checked_rollback(owned.app, pilot.identity.session_login_name):
                with pytest.raises(JobRepositoryFailureError):
                    pilot.service.reserve_agent_run_correlation(scope, claim.lease)
        finally:
            event.remove(owned.app, "after_cursor_execute", reset_app)
        assert restored_roles == [pilot.identity.session_login_name]
        _assert_no_business(role_statements)
        assert len(pilot.accepted) == checked and _snapshot(owned.admin) == before


def test_b1_pilot_callback_rejects_nonce_identity_and_restore_drift(monkeypatch: pytest.MonkeyPatch) -> None:
    """实际 Service callback 在独立观察拒绝四种偏差及真实名称恢复失配。"""
    with _owned_candidate(monkeypatch) as owned, _pilot(owned) as pilot:
        scope, claim = _queue(pilot)
        before = _snapshot(owned.admin)
        checked = len(pilot.accepted)
        observe = _observe_backend
        stale_nonce = pilot.accepted[-1].nonce
        bad_proofs: tuple[Callable[[_SeenBackend], _SeenBackend], ...] = (
            lambda proof: replace(proof, nonce=stale_nonce),
            lambda proof: replace(proof, backend_start=proof.backend_start + timedelta(microseconds=1)),
            lambda proof: replace(proof, login_oid=pilot.identity.effective_app_oid),
            lambda proof: replace(proof, database_oid=0),
        )
        namespace = f"{__name__}._observe_backend"
        for mutate in bad_proofs:
            witnessed: list[int] = []

            def observe_wrong(conn: Connection, proof: _SeenBackend) -> bool:
                """保持原实际后端活跃，观测偏差证据不能匹配。"""
                assert observe(conn, proof)
                wrong = mutate(proof)
                assert wrong != proof and wrong.pid == proof.pid
                witnessed.append(proof.pid)
                return observe(conn, wrong)

            with monkeypatch.context() as patch, _statements(owned.app) as statements:
                patch.setattr(namespace, observe_wrong)
                with _checked_rollback(owned.app, pilot.identity.session_login_name), pytest.raises(JobRepositoryFailureError):
                    pilot.service.reserve_agent_run_correlation(scope, claim.lease)
            assert len(witnessed) == 1
            _assert_no_business(statements)

        set_name = _set_name
        writes: list[str] = []

        def restore_wrong(conn: Connection, value: str) -> None:
            """在第二次实际 SET 写入不同名称，保留原 verifier 读回。"""
            writes.append(value)
            set_name(conn, ("synthetic-b1-restore-drift" if len(writes) == 2 else value))

        with monkeypatch.context() as patch, _statements(owned.app) as statements:
            patch.setattr(f"{__name__}._set_name", restore_wrong)
            with _checked_rollback(owned.app, pilot.identity.session_login_name) as original:
                with pytest.raises(JobRepositoryFailureError):
                    pilot.service.reserve_agent_run_correlation(scope, claim.lease)
        assert len(writes) == 2 and writes[1] == original
        _assert_no_business(statements)
        assert len(pilot.accepted) == checked and _snapshot(owned.admin) == before


def test_b1_pilot_later_claim_cannot_replace_original_active_slot(monkeypatch: pytest.MonkeyPatch) -> None:
    """以真实第二次领取验证同 Job 的原 active slot 和历史读回。"""
    with _owned_candidate(monkeypatch) as owned, _pilot(owned) as pilot:
        scope, _ = _queue(pilot)
        # 同 R3 历史夹具使用原准入的短租约 descriptor，由既有队列实际领取并恢复。
        # 为了重建历史前像，先用试点生成原 slot 但在 COMMIT 前回滚。
        queue = jobs.PostgresJobStore(create_platform_session_factory(owned.app), research_continuation_only=True)
        now = issuer._pg_clock(owned.admin)
        request = JobEnqueueRequest(
            SHADOW_RESEARCH_CONTINUATION_DESCRIPTOR, f"synthetic-b1-history:{uuid4()}",
            research_continuation_payload(uuid4()), now - timedelta(seconds=1), now + timedelta(seconds=120),
        )
        enqueued = queue.enqueue(scope, request)
        original = queue.claim(scope, "synthetic-b1-original-attempt")
        assert original is not None and original.job_id == enqueued.job_id
        observed = _capture_results(monkeypatch)
        empty = _snapshot(owned.admin)

        def rollback_cut(_driver: PoolProxiedConnection) -> None:
            """中止真实 reserve 的第一次 COMMIT，留存原 row for fixture。"""
            raise OSError("synthetic B1 precommit history fixture cut")

        with monkeypatch.context() as patch:
            patch.setattr(owned.app.dialect, "do_commit", rollback_cut)
            with pytest.raises(JobRepositoryFailureError):
                pilot.service.reserve_agent_run_correlation(scope, original.lease)
        assert len(observed) == 1 and observed[0]["result_kind"] == "CREATED"
        assert _snapshot(owned.admin) == empty
        persisted = {name: observed[0][name] for name in b1._COLUMNS}

        stamp = _expire_attempt(owned.admin, scope, original, in_future=timedelta(milliseconds=50))
        issuer._wait_clock(owned.admin, stamp)
        recovered, = queue.recover(scope)
        assert recovered.job_id == original.job_id and recovered.attempt_id == original.attempt_id
        assert recovered.next_available_at is not None
        issuer._wait_clock(owned.admin, recovered.next_available_at)
        later = queue.claim(scope, "synthetic-b1-later-attempt")
        assert later is not None and later.job_id == original.job_id
        assert later.attempt_number == original.attempt_number + 1
        assert later.lease != original.lease and later.attempt_id != original.attempt_id
        with owned.admin.begin() as conn:
            b1._set_tenant(conn, UUID(scope.tenant_id.value))
            assembled = conn.execute(text("""
                INSERT INTO dayu_platform.agent_run_correlations
                SELECT (pg_catalog.jsonb_populate_record(NULL::dayu_platform.agent_run_correlations,CAST(:wire AS jsonb))).*
                RETURNING *
            """), {"wire": dumps(persisted, default=str)}).mappings().one()
            assert dict(assembled) == persisted
        before = _snapshot(owned.admin)
        rejected: list[tuple[str | None, str | None]] = []

        def safe_error(context: ExceptionContext) -> None:
            """记录原低层净化错误，区别史槽拒绝与任意前置失败。"""
            cause = context.original_exception
            if isinstance(cause, PsycopgError):
                rejected.append((cause.sqlstate, cause.diag.message_primary))

        event.listen(owned.app, "handle_error", safe_error)
        try:
            with pytest.raises(JobCorrelationInvariantError):
                pilot.service.reserve_agent_run_correlation(scope, later.lease)
        finally:
            event.remove(owned.app, "handle_error", safe_error)
        assert rejected == [("P0001", "AGENT_CORRELATION_ACTIVE_SLOT_OWNED_BY_HISTORY")]
        assert pilot.service.reserve_agent_run_correlation(scope, original.lease).id == persisted["id"]
        assert len(observed) == 2 and observed[1] == {
            **persisted, "result_kind": "EXACT_REPLAY", "transaction_now": None, "database_now": None,
        }
        assert _snapshot(owned.admin) == before
