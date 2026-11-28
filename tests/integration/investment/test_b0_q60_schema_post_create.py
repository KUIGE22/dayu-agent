"""在独占真实 I 的 PG 16.14 上验证 schema 分派、错语义拒绝及整根回滚。"""

from hashlib import sha256

from psycopg import Error as PgError
import pytest
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.test_b0_q60_cross_migration import _quiesce_own_cluster as _quiesce_own_cluster
from tests.integration.investment.test_b0_q60_real_i_frontier import RealIState, real_i as real_i
from utils import q60_schema_post_create as schemas
from utils import q60_pg16_ast as pgast
from utils import q60_table_post_create as tables
from utils.run_q60_ordered_prefix import StatementExecution, execute_prefix_statement

pytestmark = pytest.mark.integration
_SOURCE = b"CREATE SCHEMA q60_schema_check;"
_NAMESPACE = "q60_schema_check"
_ROLE = "q60_schema_effective_owner"
_EXISTING = "q60_schema_existing"
_PG_VERSION = "160014"


class _Rollback(Exception):
    """正例核验后退出整个根事务。"""


def _snapshot(state: RealIState) -> tuple[dict[str, JsonValue], dict[str, JsonValue], bytes]:
    """参数为独占库和 anchor；返回完整目录、namespace 范围及锚点字节；版本、锁或准入异常传播。"""
    with state.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        assert connection.exec_driver_sql("SHOW server_version_num").scalar_one() == _PG_VERSION
        return tables.capture_table_catalog(connection, witness), schemas._capture_scope(connection), state.anchor.read_bytes()


def _assert_failure(error: DBAPIError, sqlstate: str, message: str) -> None:
    """参数为 PG 异常及预期 SQLSTATE、消息；返回无；诊断失配抛断言。"""
    assert isinstance(error.orig, PgError)
    assert error.orig.sqlstate == sqlstate
    assert error.orig.diag.message_primary == message


@pytest.mark.parametrize("set_role", [False, True])
def test_real_schema_dispatch_and_owner_dependency(real_i: RealIState, set_role: bool) -> None:
    """参数为真实 I 及角色切换模式；返回无；属主、依赖、执行状态或全根回滚有偏差时抛断言。"""
    baseline = _snapshot(real_i)
    execution = StatementExecution()
    with pytest.raises(_Rollback), real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        if set_role:
            # 临时角色只存在于这个隔离根，保留读取完整真实 I 目录所需权限。
            connection.exec_driver_sql(f"CREATE ROLE {_ROLE} SUPERUSER NOLOGIN")
            connection.exec_driver_sql(f"SET LOCAL ROLE {_ROLE}")
        before = tables.capture_table_catalog(connection, witness)
        checked = execute_prefix_statement(connection, witness, _SOURCE, before=before, kind="schema",
                                           bindings={}, protected=baseline[0], execution=execution)
        owner, session = connection.exec_driver_sql("SELECT current_user::text, session_user::text").one()
        namespace_oid, owner_oid, acl = connection.exec_driver_sql(
            "SELECT oid::bigint,nspowner::text,nspacl FROM pg_catalog.pg_namespace WHERE nspname=%s",
            (_NAMESPACE,)).one()
        assert checked["result"] == "pass" and execution.completed
        assert checked["source_semantics_match"] is checked["exact_object_delta"] is True
        assert checked["classid"] == "pg_catalog.pg_namespace" and checked["oid"] == namespace_oid
        assert checked["owner"] == owner_oid and checked["owner_name"] == owner
        assert (owner != session) is set_role
        assert acl is None and checked["source_sha256"] == sha256(_SOURCE).hexdigest()
        local = connection.exec_driver_sql("""
            SELECT count(*) FROM pg_catalog.pg_depend
            WHERE (classid='pg_catalog.pg_namespace'::regclass AND objid=%s::oid)
               OR (refclassid='pg_catalog.pg_namespace'::regclass AND refobjid=%s::oid)
            """, (namespace_oid, namespace_oid)).scalar_one()
        shared = connection.exec_driver_sql("""
            SELECT dbid::bigint, objsubid, refclassid::regclass::text, refobjid::text, deptype
            FROM pg_catalog.pg_shdepend
            WHERE dbid=%s::oid AND classid='pg_catalog.pg_namespace'::regclass AND objid=%s::oid
            """, (witness.database_oid, namespace_oid)).all()
        assert local == 0
        expected = [(witness.database_oid, 0, "pg_authid", owner_oid, "o")] if set_role else []
        assert shared == expected
        raise _Rollback
    assert _snapshot(real_i) == baseline


@pytest.mark.parametrize(("actual", "mutation", "message"), [
    ("CREATE SCHEMA q60_wrong_name", "", "Q60_SCHEMA_NAMESPACE_SEMANTICS_MISMATCH"),
    (_SOURCE.decode(), f"ALTER SCHEMA {_NAMESPACE} OWNER TO dayu_platform_app",
     "Q60_SCHEMA_NAMESPACE_SEMANTICS_MISMATCH"),
    (_SOURCE.decode(), f"GRANT USAGE ON SCHEMA {_NAMESPACE} TO PUBLIC",
     "Q60_SCHEMA_NAMESPACE_SEMANTICS_MISMATCH"),
    (_SOURCE.decode(), "CREATE SCHEMA q60_extra", "Q60_SCHEMA_NAMESPACE_DELTA_MISMATCH"),
    (_SOURCE.decode(), f"ALTER SCHEMA {_EXISTING} RENAME TO q60_replaced",
     "Q60_TABLE_OLD_CATALOG_CHANGED:namespaces"),
    (f"CREATE SCHEMA {_NAMESPACE} CREATE TABLE marker(id integer)", "", "Q60_SCHEMA_PG_DEPEND_DELTA_MISMATCH"),
    (_SOURCE.decode(), f"COMMENT ON SCHEMA {_NAMESPACE} IS 'extra'", "Q60_SCHEMA_CATALOG_DELTA_MISMATCH:comments"),
    (_SOURCE.decode(), f"""
     INSERT INTO pg_catalog.pg_depend (classid, objid, objsubid, refclassid, refobjid, refobjsubid, deptype)
     SELECT 'pg_catalog.pg_namespace'::regclass, new.oid, 0, 'pg_catalog.pg_namespace'::regclass, old.oid, 0, 'n'
     FROM pg_catalog.pg_namespace new CROSS JOIN pg_catalog.pg_namespace old
     WHERE new.nspname='{_NAMESPACE}' AND old.nspname='{_EXISTING}'
     """, "Q60_SCHEMA_PG_DEPEND_DELTA_MISMATCH"),
])
def test_wrong_schema_or_extra_catalog_change(real_i: RealIState, actual: str, mutation: str, message: str) -> None:
    """参数为真实 I、替换 DDL、附加写入及精确诊断；返回无；错误被接纳或根回滚不完整时抛断言。"""
    baseline = _snapshot(real_i)
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        connection.exec_driver_sql(f"CREATE SCHEMA {_EXISTING}")
        before = tables.capture_table_catalog(connection, witness)
        prepared = schemas.preflight_schema_create(connection, witness, before, _SOURCE)
        connection.exec_driver_sql(actual)
        if mutation:
            connection.exec_driver_sql(mutation)
        schemas.verify_created_schema(connection, witness, before, prepared)
    _assert_failure(refused.value, "55000", message)
    assert _snapshot(real_i) == baseline


def test_real_wrong_shared_owner_dependency(real_i: RealIState) -> None:
    """参数为真实 I；返回无；移除非固定有效属主的共享依赖后须以 55000 整根回滚。"""
    baseline = _snapshot(real_i)
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        connection.exec_driver_sql(f"CREATE ROLE {_ROLE} SUPERUSER NOLOGIN")
        connection.exec_driver_sql(f"SET LOCAL ROLE {_ROLE}")
        before = tables.capture_table_catalog(connection, witness)
        prepared = schemas.preflight_schema_create(connection, witness, before, _SOURCE)
        connection.exec_driver_sql(_SOURCE.decode())
        changed = connection.exec_driver_sql("""
            DELETE FROM pg_catalog.pg_shdepend
            WHERE dbid=%s::oid AND classid='pg_catalog.pg_namespace'::regclass AND deptype='o'
              AND objid=(SELECT oid FROM pg_catalog.pg_namespace WHERE nspname=%s)
            """, (witness.database_oid, _NAMESPACE))
        assert changed.rowcount == 1
        schemas.verify_created_schema(connection, witness, before, prepared)
    _assert_failure(refused.value, "55000", "Q60_SCHEMA_SHARED_DEPENDENCY_DELTA_MISMATCH")
    assert _snapshot(real_i) == baseline


@pytest.mark.parametrize(("source", "setup", "message"), [
    (b"CREATE SCHEMA IF NOT EXISTS q60_schema_check;", "", "Q60_SCHEMA_SOURCE_UNSUPPORTED"),
    (b"CREATE SCHEMA q60_schema_check AUTHORIZATION CURRENT_USER;", "", "Q60_SCHEMA_SOURCE_UNSUPPORTED"),
    (b"CREATE SCHEMA q60_schema_check CREATE TABLE marker(id integer);", "", "Q60_SCHEMA_SOURCE_UNSUPPORTED"),
    (_SOURCE, "ALTER DEFAULT PRIVILEGES GRANT USAGE ON SCHEMAS TO PUBLIC", "Q60_SCHEMA_CUSTOM_DEFAULT_ACL_UNSUPPORTED"),
])
def test_out_of_scope_plain_or_extended_source_rejected_before_ddl(
        real_i: RealIState, source: bytes, setup: str, message: str) -> None:
    """参数为真实 I、越界原文或默认 ACL 布置；返回无；前检阶段、拒绝码或整根回滚错误时抛断言。"""
    baseline = _snapshot(real_i)
    execution = StatementExecution()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        if setup:
            connection.exec_driver_sql(setup)
        before = tables.capture_table_catalog(connection, witness)
        execute_prefix_statement(connection, witness, source, before=before, kind="schema",
                                 bindings={}, protected=baseline[0], execution=execution)
    _assert_failure(refused.value, "0A000", message)
    assert not execution.completed
    assert _snapshot(real_i) == baseline


@pytest.mark.parametrize("source", [b'CREATE SCHEMA "Upper;""Name";', 'CREATE SCHEMA "évidence";'.encode()])
def test_quoted_utf8_schema_exact_catalog(real_i: RealIState, source: bytes) -> None:
    """参数为真实 I 与引用/UTF8 原文；返回无；原文名称、完整差集或整根回滚失配抛断言。"""
    baseline = _snapshot(real_i)
    with pytest.raises(_Rollback), real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        before = tables.capture_table_catalog(connection, witness)
        result = execute_prefix_statement(connection, witness, source, before=before, kind="schema",
                                         bindings={}, protected=baseline[0], execution=StatementExecution())
        assert result["result"] == "pass"
        assert schemas.compile_schema_source(source) == pgast.record(result["catalog_row"])["nspname"]
        raise _Rollback
    assert _snapshot(real_i) == baseline


def test_active_event_trigger_rejected_before_schema_ddl(real_i: RealIState) -> None:
    """参数为真实 I；返回无；活动事件触发器未在 DDL 前拒绝或整根回滚失配抛断言。"""
    baseline = _snapshot(real_i)
    execution = StatementExecution()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        connection.exec_driver_sql("CREATE FUNCTION public.q60_event_guard() RETURNS event_trigger "
            "LANGUAGE plpgsql AS $$BEGIN END;$$")
        connection.exec_driver_sql("CREATE EVENT TRIGGER q60_event_guard ON ddl_command_end "
            "EXECUTE FUNCTION public.q60_event_guard()")
        before = tables.capture_table_catalog(connection, witness)
        execute_prefix_statement(connection, witness, _SOURCE, before=before, kind="schema",
                                 bindings={}, protected=baseline[0], execution=execution)
    _assert_failure(refused.value, "0A000", "Q60_SCHEMA_EVENT_TRIGGER_UNSUPPORTED")
    assert execution.completed is False
    assert _snapshot(real_i) == baseline
