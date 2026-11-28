"""真0008→provision/anchor/UUID→0010上的父表读取；最小类型夹具不是完整Q60或诊断bootstrap。"""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from secrets import token_urlsafe
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
from psycopg import Connection as PsycopgConnection, Error as PgError, sql
import pytest
from sqlalchemy import Connection, Engine, create_engine, event, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.config import DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV
from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.domain.jobs import JobCancellationRequest, JobEnqueueRequest, JobHandlerDescriptor, JobLeaseHandle, build_canonical_document
from dayu.investment.storage.db import DEFAULT_ORGANIZATION_ID, PlatformMigrationAdmissionError, create_platform_session_factory
from dayu.investment.storage.migrations._f0_alembic_admission import _OPERATION
from dayu.investment.storage.migrations._migration_authority_provision import provision_migration_authority
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from dayu.investment.storage.q60_formal import parent_read
from tests.integration.investment.test_b0_f0_predecessor_lineage import _original_cluster
from utils.audit_m3_predecessor_closure import split_statements

pytestmark = pytest.mark.integration
_ROOT = Path(__file__).resolve().parents[3]
_ASSETS = _ROOT / "docs/plans/q60-formal-20261125"
_SOURCE = _ROOT / "docs/plans/shadow-execution-owner-20261114/staged-o15-buy-t1-obligation.sql"
_NS = "dayu_q60_parent_read_v1"
_T1_READ = text("SELECT definition_id FROM dayu_q60_parent_read_v1.read_t1_definition_v1(:tenant,:definition)")
_LEASE_READ = text("SELECT * FROM dayu_q60_parent_read_v1.read_execution_lease_v1(:tenant,:job,:attempt,:fence,:token)")
_OLD_STATE = """SELECT jsonb_build_object(
 'relations',(SELECT jsonb_agg(jsonb_build_array(c.relname,pg_get_userbyid(c.relowner),c.relacl::text,
    c.relrowsecurity,c.relforcerowsecurity) ORDER BY c.relname) FROM pg_class c
    WHERE c.relnamespace='dayu_platform'::regnamespace),
 'columns',(SELECT jsonb_agg(jsonb_build_array(c.relname,a.attname,a.attacl::text) ORDER BY c.relname,a.attnum)
    FROM pg_attribute a JOIN pg_class c ON c.oid=a.attrelid
    WHERE c.relnamespace='dayu_platform'::regnamespace AND a.attnum>0),
 'policies',(SELECT jsonb_agg(to_jsonb(p) ORDER BY p.oid) FROM pg_policy p
    JOIN pg_class c ON c.oid=p.polrelid WHERE c.relnamespace='dayu_platform'::regnamespace),
 'memberships',(SELECT jsonb_agg(to_jsonb(m) ORDER BY m.roleid,m.member) FROM pg_auth_members m),
 'guards',(SELECT jsonb_agg(jsonb_build_array(p.oid,pg_get_functiondef(p.oid),p.proacl::text) ORDER BY p.oid)
    FROM pg_proc p WHERE p.pronamespace='dayu_platform'::regnamespace
      AND p.proname IN('job_leases_single_release','guard_agent_run_correlations_immutable_columns'))
)::text"""
_READ_COUNT = """SELECT COALESCE(sum(COALESCE(seq_scan,0)+COALESCE(idx_scan,0)
 +COALESCE(seq_tup_read,0)+COALESCE(idx_tup_fetch,0)),0)::bigint
 FROM pg_stat_xact_user_tables WHERE schemaname='dayu_platform'
 AND relname IN('job_runs','job_attempts','job_leases','job_definitions')"""


@dataclass(frozen=True, slots=True)
class ParentReadPG:
    """本模块独占的真实前驱、runtime登录及发行定位。"""

    admin: Engine
    app: Engine
    anchor: Path
    t1_definition: UUID


def _assume_app(connection: Connection) -> None:
    """参数为真实runtime连接；仅切入其已有app成员角色，不改成员关系；失败传播DBAPIError。"""
    connection.exec_driver_sql("SET LOCAL ROLE dayu_platform_app")


def _tenant(connection: Connection, tenant: UUID = UUID(DEFAULT_ORGANIZATION_ID)) -> None:
    """参数为连接和实际租户；设置原事务GUC，返回无；失败传播DBAPIError。"""
    connection.execute(text("SELECT set_config('app.tenant_id',:tenant,true)"), {"tenant": str(tenant)})


def _runtime_engine(admin: Engine) -> Engine:
    """只在独占容器创建实际非超级LOGIN；秘密不进入日志或命令行。

    Args:
        admin: 测试容器管理引擎。
    Returns:
        使用已有app角色、无BYPASSRLS的runtime引擎。
    Raises:
        AssertionError: 不是实际psycopg。
        DBAPIError: 测试登录配置失败。
    """
    login, credential = f"q60_parent_{uuid4().hex}", token_urlsafe(32)
    with admin.begin() as connection:
        driver = connection.connection.driver_connection
        assert isinstance(driver, PsycopgConnection)
        with driver.cursor() as cursor:
            cursor.execute(sql.SQL("CREATE ROLE {} LOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD {}")
                           .format(sql.Identifier(login), sql.Literal(credential)))
            cursor.execute(sql.SQL("GRANT dayu_platform_app TO {} WITH INHERIT FALSE, SET TRUE, ADMIN FALSE").format(sql.Identifier(login)))
    app = create_engine(admin.url.set(username=login, password=credential), hide_parameters=True)
    event.listen(app, "begin", _assume_app)
    return app


@pytest.fixture(scope="module")
def parent_pg(tmp_path_factory: pytest.TempPathFactory) -> Iterator[ParentReadPG]:
    """由真八迁移和原F0协议起库，不stamp、不安装诊断父链。

    Args:
        tmp_path_factory: 原anchor独占临时目录。
    Yields:
        本模块创建并最终清理的实际数据库边界。
    Raises:
        Exception: 原迁移、原件或安装失败时传播并清理容器。
    """
    directory = tmp_path_factory.mktemp("q60-parent-authority")
    directory.chmod(0o700)
    anchor = directory / "anchor.json"
    with contextmanager(_original_cluster)() as admin, pytest.MonkeyPatch.context() as patch:
        patch.setenv(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV, str(anchor))
        with admin.connect() as connection:
            provision_migration_authority(connection, anchor)
            config = Config(str(_ROOT / "alembic.ini"), ini_section="shadow_f0",
                            attributes={"connection": connection, _OPERATION: uuid4()})
            command.upgrade(config, "head")
        app = _runtime_engine(admin)
        try:
            with admin.begin() as connection:
                before = connection.exec_driver_sql(_OLD_STATE).scalar_one()
                lock = acquire_migration_lock(connection)
                admission = parent_read.admit_parent_read_migration(connection, lock, authority_anchor=anchor)
                assert parent_read.install_parent_read_v1(connection, lock, admission=admission)
                assert not parent_read.install_parent_read_v1(connection, lock, admission=admission)
                assert connection.exec_driver_sql(_OLD_STATE).scalar_one() == before
                definition = uuid4()
                connection.execute(text("""INSERT INTO dayu_platform.job_definitions
                    (id,tenant_id,job_type,payload_schema_name,payload_schema_version,max_attempts,
                     retry_base_seconds,retry_max_seconds,lease_duration_seconds,status)
                    VALUES(:id,:tenant,'SHADOW_T1_SETTLEMENT','investment.shadow-settlement-continuation',1,1,30,30,900,'active')"""),
                    {"id": definition, "tenant": DEFAULT_ORGANIZATION_ID})
                _compile_real_o15_predecessor(connection)
                assert parent_read.install_o15_read_successor_v1(connection, lock, admission=admission)
                assert not parent_read.install_o15_read_successor_v1(connection, lock, admission=admission)
            yield ParentReadPG(admin, app, anchor, definition)
        finally:
            app.dispose()


@pytest.fixture
def actual_lease(parent_pg: ParentReadPG) -> JobLeaseHandle:
    """通过真实app PostgresJobStore入队和领取，禁止手填token/fence/lease行。

    Args:
        parent_pg: 独占前驱与runtime登录。
    Returns:
        实际claim产生的原领取凭据。
    Raises:
        AssertionError: 领取不是本次真实Job。
        JobRepositoryFailureError: 真实存储链失败。
    """
    scope = Principal(tenant_id=TenantId(str(DEFAULT_ORGANIZATION_ID)), user_id="q60-parent-test").to_scope()
    store = PostgresJobStore(create_platform_session_factory(parent_pg.app), shadow_execution_only=True)
    with parent_pg.app.begin() as connection:
        now = connection.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
    assert isinstance(now, datetime)
    descriptor = JobHandlerDescriptor("investment.shadow.simulation.execute.v1", "shadow_execution_request.v1", 1, 3, 1, 5, 30)
    queued = store.enqueue(scope, JobEnqueueRequest(descriptor, uuid4().hex,
        build_canonical_document({"request_id": str(uuid4())}, schema_name="shadow_execution_request.v1", schema_version=1),
        now, now + timedelta(minutes=10)))
    claim = store.claim(scope, "q60-real-worker")
    assert claim is not None and claim.job_id == queued.job_id
    return claim.lease


def _lease_parameters(lease: JobLeaseHandle) -> dict[str, UUID | int | str]:
    """参数为真实claim；返回固定五参数，不生成新凭据；字段不符由reader拒绝。"""
    return {"tenant": DEFAULT_ORGANIZATION_ID, "job": lease.job_id, "attempt": lease.attempt_id,
            "fence": lease.fence, "token": lease.raw_token}


def _parent_row_bytes(connection: Connection) -> tuple[str, ...]:
    """参数为只读测试连接；返回四张原Job表全量规范JSON，不将计数等同字节；查询失败传播DBAPIError。"""
    rows: list[str] = []
    for table in ("job_runs", "job_attempts", "job_leases", "job_definitions"):
        raw = connection.exec_driver_sql(
            f"SELECT COALESCE(jsonb_agg(to_jsonb(r) ORDER BY to_jsonb(r)::text),'[]'::jsonb)::text FROM dayu_platform.{table} r"
        ).scalar_one()
        assert isinstance(raw, str)
        rows.append(raw)
    return tuple(rows)


def test_real_app_reads_exact_definition_and_actual_claim_without_old_acl_expansion(
    parent_pg: ParentReadPG, actual_lease: JobLeaseHandle,
) -> None:
    """参数为真前驱与claim；返回列严格且父表权限/策略/守卫不变；失配抛断言。"""
    with parent_pg.admin.connect() as admin:
        before = admin.exec_driver_sql(_OLD_STATE).scalar_one()
        before_rows = _parent_row_bytes(admin)
    with parent_pg.app.begin() as connection:
        _tenant(connection)
        assert connection.execute(_T1_READ, {"tenant": DEFAULT_ORGANIZATION_ID, "definition": parent_pg.t1_definition}).scalar_one() == parent_pg.t1_definition
        result = connection.execute(_LEASE_READ, _lease_parameters(actual_lease)).one()
        assert result.job_run_id == actual_lease.job_id and result.attempt_id == actual_lease.attempt_id
        assert result.fence == actual_lease.fence and result.lease_expires_at > connection.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
    with parent_pg.admin.connect() as admin:
        assert admin.exec_driver_sql(_OLD_STATE).scalar_one() == before
        assert _parent_row_bytes(admin) == before_rows


def test_undeclared_extension_is_not_fake_i_and_app_cannot_replace_body(parent_pg: ParentReadPG) -> None:
    """参数为真前驱；未声明扩展不能冒充I，app无CREATE不能替换正文；失配抛断言。"""
    with parent_pg.admin.begin() as connection:
        before = connection.exec_driver_sql("SELECT oid,xmin::text,prosrc FROM pg_proc WHERE pronamespace='dayu_q60_parent_read_v1'::regnamespace ORDER BY oid").all()
        with pytest.raises(PlatformMigrationAdmissionError, match="^MIGRATION_AUTHORITY_IDENTITY_CONFLICT$"):
            parent_read.admit_parent_read_migration(connection, acquire_migration_lock(connection), authority_anchor=parent_pg.anchor)
        assert connection.exec_driver_sql("SELECT oid,xmin::text,prosrc FROM pg_proc WHERE pronamespace='dayu_q60_parent_read_v1'::regnamespace ORDER BY oid").all() == before
    with parent_pg.app.begin() as connection:
        assert not connection.exec_driver_sql("SELECT has_schema_privilege(current_user,'dayu_q60_parent_read_v1','CREATE')").scalar_one()
        definition = parent_read.load_parent_read_assets().reader_sql
        start = definition.index(b"CREATE FUNCTION dayu_q60_parent_read_v1.read_t1_definition_v1(")
        end = definition.index(b"$definition_reader$;", start) + len(b"$definition_reader$;")
        replacement = definition[start:end].replace(b"CREATE FUNCTION ", b"CREATE OR REPLACE FUNCTION ", 1)
        with pytest.raises(DBAPIError) as denied, connection.begin_nested():
            connection.exec_driver_sql(replacement.decode(), execution_options={"no_parameters": True})
        assert isinstance(denied.value.orig, PgError) and denied.value.orig.sqlstate == "42501"


_DEFINITION_SIGNATURE = "dayu_q60_parent_read_v1.read_t1_definition_v1(uuid,uuid)"
_DRIFT_SQL = {
    "owner": f"ALTER FUNCTION {_DEFINITION_SIGNATURE} OWNER TO dayu_platform_function_owner",
    "public-acl": f"GRANT EXECUTE ON FUNCTION {_DEFINITION_SIGNATURE} TO PUBLIC",
    "grant-option": f"GRANT EXECUTE ON FUNCTION {_DEFINITION_SIGNATURE} TO dayu_platform_function_owner WITH GRANT OPTION",
    "missing-acl": f"REVOKE EXECUTE ON FUNCTION {_DEFINITION_SIGNATURE} FROM dayu_platform_function_owner",
    "search-path": f"ALTER FUNCTION {_DEFINITION_SIGNATURE} SET search_path=public",
    "row-security": f"ALTER FUNCTION {_DEFINITION_SIGNATURE} SET row_security=off",
    "security": f"ALTER FUNCTION {_DEFINITION_SIGNATURE} SECURITY INVOKER",
    "volatility": f"ALTER FUNCTION {_DEFINITION_SIGNATURE} STABLE",
    "cost": f"ALTER FUNCTION {_DEFINITION_SIGNATURE} COST 101",
    "missing-reader": f"DROP FUNCTION {_DEFINITION_SIGNATURE}",
    "wrong-signature": f"ALTER FUNCTION {_DEFINITION_SIGNATURE} RENAME TO read_t1_definition_wrong_v1",
    "namespace-create": "GRANT CREATE ON SCHEMA dayu_q60_parent_read_v1 TO dayu_platform_app",
    "namespace-owner": "ALTER SCHEMA dayu_q60_parent_read_v1 OWNER TO dayu_platform_app",
}


def _definition_source() -> str:
    """参数无；返回独立固定资产中的单个CREATE函数语句；缺件或边界漂移抛准入错误。"""
    raw = parent_read.load_parent_read_assets().reader_sql
    start = raw.index(b"CREATE FUNCTION dayu_q60_parent_read_v1.read_t1_definition_v1(")
    end = raw.index(b"$definition_reader$;", start) + len(b"$definition_reader$;")
    return raw[start:end].decode().replace("CREATE FUNCTION ", "CREATE OR REPLACE FUNCTION ", 1)


def _restore_test_readers(parent_pg: ParentReadPG) -> None:
    """参数为独占容器；仅重建本测试损坏的新namespace，不自动修复生产；失败传播DBAPIError。"""
    with parent_pg.admin.begin() as connection:
        connection.exec_driver_sql("DROP SCHEMA dayu_q60_parent_read_v1 CASCADE")
        connection.exec_driver_sql(parent_read.load_parent_read_assets().reader_sql.decode(), execution_options={"no_parameters": True})


@pytest.mark.parametrize("fault", (*_DRIFT_SQL, "body", "read-column", "result-column"))
def test_contract_drift_is_rejected_before_any_job_read(parent_pg: ParentReadPG, fault: str) -> None:
    """参数为真实元数据/正文/列扩张故障；guard先拒绝且四Job表扫描计数不变；失配抛断言。"""
    with parent_pg.admin.connect() as connection:
        before_acl = connection.exec_driver_sql(_OLD_STATE).scalar_one()
        before_rows = _parent_row_bytes(connection)
    try:
        with parent_pg.admin.begin() as connection:
            if fault in _DRIFT_SQL:
                statement = _DRIFT_SQL[fault]
            elif fault == "body":
                statement = _definition_source().replace("BEGIN\n", "BEGIN\n\n", 1)
            elif fault == "read-column":
                statement = _definition_source().replace("SELECT d.id INTO definition_id", "SELECT d.id,d.created_at INTO definition_id")
            else:
                connection.exec_driver_sql(f"DROP FUNCTION {_DEFINITION_SIGNATURE}")
                statement = _definition_source().replace("RETURNS TABLE(definition_id uuid)", "RETURNS TABLE(definition_id uuid,unneeded text)")
            connection.exec_driver_sql(statement, execution_options={"no_parameters": True})
        with parent_pg.app.begin() as connection:
            _tenant(connection)
            reads_before = connection.exec_driver_sql(_READ_COUNT).scalar_one()
            with pytest.raises(DBAPIError) as denied, connection.begin_nested():
                connection.exec_driver_sql("SELECT dayu_q60_parent_read_v1._assert_reader_contract_v1()")
            assert isinstance(denied.value.orig, PgError) and denied.value.orig.sqlstate == "55000"
            assert "Q60_PARENT_READ_CONTRACT_DRIFT" in str(denied.value.orig)
            assert connection.exec_driver_sql(_READ_COUNT).scalar_one() == reads_before
            # 使用未损坏的lease入口证明生产读取入口自身先检查另一reader的漂移。
            with pytest.raises(DBAPIError) as entry_denied, connection.begin_nested():
                connection.execute(_LEASE_READ, {"tenant": DEFAULT_ORGANIZATION_ID, "job": uuid4(),
                    "attempt": uuid4(), "fence": 1, "token": "0" * 64})
            assert isinstance(entry_denied.value.orig, PgError) and entry_denied.value.orig.sqlstate == "55000"
            assert "Q60_PARENT_READ_CONTRACT_DRIFT" in str(entry_denied.value.orig)
            assert connection.exec_driver_sql(_READ_COUNT).scalar_one() == reads_before
            with pytest.raises(RuntimeError, match="^scan-counter-control$"), connection.begin_nested():
                connection.exec_driver_sql("SELECT count(*) FROM dayu_platform.job_definitions").scalar_one()
                raise RuntimeError("scan-counter-control")
            assert connection.exec_driver_sql(_READ_COUNT).scalar_one() > reads_before
    finally:
        _restore_test_readers(parent_pg)
    with parent_pg.admin.connect() as connection:
        assert connection.exec_driver_sql(_OLD_STATE).scalar_one() == before_acl
        assert _parent_row_bytes(connection) == before_rows


@pytest.mark.parametrize("fault", ("tenant", "attempt", "fence", "token", "empty-token"))
def test_real_claim_mismatches_fail_closed(parent_pg: ParentReadPG, actual_lease: JobLeaseHandle, fault: str) -> None:
    """参数为真claim与单字段错误；错误不得消费或改Job状态；未拒绝抛断言。"""
    parameters = _lease_parameters(actual_lease)
    parameters[{"tenant": "tenant", "attempt": "attempt", "fence": "fence", "token": "token", "empty-token": "token"}[fault]] = {
        "tenant": uuid4(), "attempt": uuid4(), "fence": actual_lease.fence + 1,
        "token": "0" * 64, "empty-token": "",
    }[fault]
    with parent_pg.admin.connect() as connection:
        before_rows = _parent_row_bytes(connection)
    with parent_pg.app.begin() as connection:
        _tenant(connection)
        with pytest.raises(DBAPIError) as denied, connection.begin_nested():
            connection.execute(_LEASE_READ, parameters)
        assert isinstance(denied.value.orig, PgError) and denied.value.orig.sqlstate in ("42501", "55000")
    with parent_pg.admin.connect() as connection:
        assert _parent_row_bytes(connection) == before_rows


def test_original_cancelled_claim_is_rejected_without_reader_writes(parent_pg: ParentReadPG, actual_lease: JobLeaseHandle) -> None:
    """参数为实际claim；由原app存储取消后reader拒绝且无额外Job写入；失配抛断言。"""
    scope = Principal(tenant_id=TenantId(DEFAULT_ORGANIZATION_ID), user_id="q60-parent-test").to_scope()
    store = PostgresJobStore(create_platform_session_factory(parent_pg.app), shadow_execution_only=True)
    store.cancel(scope, JobCancellationRequest(actual_lease.job_id, "q60-parent-test-cancel"))
    with parent_pg.admin.connect() as connection:
        before_rows = _parent_row_bytes(connection)
    with parent_pg.app.begin() as connection:
        _tenant(connection)
        with pytest.raises(DBAPIError) as denied, connection.begin_nested():
            connection.execute(_LEASE_READ, _lease_parameters(actual_lease))
        assert isinstance(denied.value.orig, PgError) and denied.value.orig.sqlstate == "55000"
        assert "SHADOW_CLAIM_LOST" in str(denied.value.orig)
    with parent_pg.admin.connect() as connection:
        assert _parent_row_bytes(connection) == before_rows


@pytest.mark.parametrize("guc", ("", "not-a-uuid", "00000000-0000-0000-0000-000000000000"))
def test_invalid_tenant_context_fails_before_job_read(parent_pg: ParentReadPG, guc: str) -> None:
    """参数为非法租户GUC；原tenant不匹配应先拒绝且零Job扫描；失配抛断言。"""
    with parent_pg.app.begin() as connection:
        connection.execute(text("SELECT set_config('app.tenant_id',:tenant,true)"), {"tenant": guc})
        reads_before = connection.exec_driver_sql(_READ_COUNT).scalar_one()
        with pytest.raises(DBAPIError) as denied, connection.begin_nested():
            connection.execute(_T1_READ, {"tenant": DEFAULT_ORGANIZATION_ID, "definition": parent_pg.t1_definition})
        assert isinstance(denied.value.orig, PgError) and denied.value.orig.sqlstate == "42501"
        assert "Q60_PARENT_READ_SESSION_DENIED" in str(denied.value.orig)
        assert connection.exec_driver_sql(_READ_COUNT).scalar_one() == reads_before


def test_bootstrap_cannot_be_used_as_runtime_even_with_app_role(parent_pg: ParentReadPG) -> None:
    """参数为独占bootstrap；即使SET ROLE app也不允许超级SESSION_USER读原Job；失配抛断言。"""
    with parent_pg.admin.begin() as connection:
        connection.exec_driver_sql("SET LOCAL ROLE dayu_platform_app")
        _tenant(connection)
        reads_before = connection.exec_driver_sql(_READ_COUNT).scalar_one()
        with pytest.raises(DBAPIError) as denied, connection.begin_nested():
            connection.execute(_T1_READ, {"tenant": DEFAULT_ORGANIZATION_ID, "definition": parent_pg.t1_definition})
        assert isinstance(denied.value.orig, PgError) and denied.value.orig.sqlstate == "42501"
        assert "Q60_PARENT_READ_SESSION_DENIED" in str(denied.value.orig)
        assert connection.exec_driver_sql(_READ_COUNT).scalar_one() == reads_before


def _compile_real_o15_predecessor(connection: Connection) -> None:
    """只编译原函数所需的真实P1行类型，不把最小类型夹具冒称完整Q60。

    Args:
        connection: 本容器bootstrap测试连接。
    Returns:
        无；不执行原诊断bootstrap/parentdelta，不安装或伪造I。
    Raises:
        AssertionError: P1原件漂移。
        DBAPIError: 真实行类型或函数编译失败。
    """
    source = (_ROOT.parent / "full88-native-original-schema-bootstrap-v2-parent-source-20261025/p1.sql").read_bytes()
    assert sha256(source).hexdigest() == "e4c93ffe4eb3e1ff241d6de8b2eb35d04ff30f523032f78505fba1bcecb3b3ac"
    tables = {"settlement_knowledge_heads", "settlement_knowledge_commits", "shadow_settlement_obligation_events",
              "shadow_ledger_transactions", "shadow_fills", "shadow_position_lots", "shadow_settlement_obligations", "shadow_ledger_postings"}
    connection.exec_driver_sql("CREATE SCHEMA dayu_shadow_execution AUTHORIZATION dayu_platform_function_owner")
    for statement in split_statements(source):
        if statement.kind == "table" and statement.subject.removeprefix("dayu_platform.") in tables:
            connection.exec_driver_sql(statement.body.decode(), execution_options={"no_parameters": True})
    original = _SOURCE.read_bytes()
    start = original.index(b"CREATE FUNCTION dayu_shadow_execution._create_o15_buy_t1_obligation_v1(")
    end = original.index(b"$body$;", start) + len(b"$body$;")
    connection.exec_driver_sql(original[start:end].decode(), execution_options={"no_parameters": True})
    signature = "dayu_shadow_execution._create_o15_buy_t1_obligation_v1(dayu_platform.shadow_settlement_obligations,dayu_platform.shadow_ledger_postings[])"
    connection.exec_driver_sql(f"ALTER FUNCTION {signature} OWNER TO dayu_platform_function_owner")
    connection.exec_driver_sql(f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor")


def test_successor_actual_prosrc_preserves_original_write_bytes(parent_pg: ParentReadPG) -> None:
    """参数为真实0010；最小真实类型上编译原函数并验后继写块，不宣称已跑经济写入；失配抛断言。"""
    with parent_pg.admin.begin() as connection:
        acquire_migration_lock(connection)
        before_acl = connection.exec_driver_sql(_OLD_STATE).scalar_one()
        signature = parent_read.load_parent_read_assets().routines[-1].signature
        raw = connection.execute(text("SELECT prosrc FROM pg_proc WHERE oid=to_regprocedure(:signature)"), {"signature": signature}).scalar_one()
        assert isinstance(raw, str)
        encoded = raw.encode()
        start = encoded.index(b"    SELECT x.* INTO STRICT tx FROM dayu_platform.shadow_ledger_transactions AS x\n")
        parent_read.verify_write_tail(encoded[start:])
        assert sha256(encoded).hexdigest() == "c3a1f074a60e7b384b3fe49577c12800a026514be771b2b35a67a7f77ef32669"
        assert connection.exec_driver_sql(_OLD_STATE).scalar_one() == before_acl

