"""独占 PG16 上验证声明对象的只读采集；literal/golden 是专用测试资产，不是 Q60 安装。"""

from collections.abc import Iterator
from hashlib import sha256

import pytest
from sqlalchemy import Connection, Engine, create_engine, event, text
from sqlalchemy.engine import ExecutionContext
from sqlalchemy.engine.interfaces import DBAPICursor
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations import _f0_extension_catalog as catalog
from dayu.investment.storage.migrations._f0_extension_catalog import read_f0_extension_catalog
from dayu.investment.storage.migrations._f0_extension_manifest import (
    F0ExtensionManifest, F0ExtensionPhase, read_f0_extension_manifest,
)
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, acquire_migration_lock
from tests.integration.investment.conftest import _cleanup_cluster, _start_cluster
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters

pytestmark = pytest.mark.integration
_SCHEMA = "f0_extension_fixture"
_OWNER = "postgres"
_READER_A = "f0_extension_reader_a"
_READER_B = "f0_extension_reader_b"
_GUARD_BODY = "BEGIN RETURN NEW; END;"
_ECHO_BODY = "SELECT value"
_LITERAL = """
CREATE ROLE f0_extension_reader_a NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE ROLE f0_extension_reader_b NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS;
CREATE SCHEMA f0_extension_fixture AUTHORIZATION postgres;
REVOKE ALL ON SCHEMA f0_extension_fixture FROM PUBLIC;
GRANT USAGE ON SCHEMA f0_extension_fixture TO f0_extension_reader_b,f0_extension_reader_a;
CREATE FUNCTION f0_extension_fixture.echo(value uuid) RETURNS uuid
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE SET search_path=pg_catalog AS 'SELECT value';
REVOKE ALL ON FUNCTION f0_extension_fixture.echo(uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION f0_extension_fixture.echo(uuid) TO f0_extension_reader_b,f0_extension_reader_a;
CREATE FUNCTION f0_extension_fixture.guard_rows() RETURNS trigger
LANGUAGE plpgsql AS 'BEGIN RETURN NEW; END;';
REVOKE ALL ON FUNCTION f0_extension_fixture.guard_rows() FROM PUBLIC;
CREATE TABLE f0_extension_fixture.items(id uuid NOT NULL);
ALTER TABLE f0_extension_fixture.items ENABLE ROW LEVEL SECURITY;
ALTER TABLE f0_extension_fixture.items FORCE ROW LEVEL SECURITY;
GRANT SELECT ON f0_extension_fixture.items TO f0_extension_reader_b,f0_extension_reader_a;
CREATE TRIGGER items_guard BEFORE INSERT OR UPDATE ON f0_extension_fixture.items
FOR EACH ROW EXECUTE FUNCTION f0_extension_fixture.guard_rows();
ALTER TABLE f0_extension_fixture.items ENABLE ALWAYS TRIGGER items_guard;
"""
_GOLDEN_DDL = (
    "1875d610b71fef1e49c46a9a65144a14c29338ce21854241b5881ee488b4c705",
    "61ab8bb9c5013a077e24e270650fb774f861dbad9ecba079bc6426aa4b0117c7",
    "fe0be553a6e382040d0a9db57d1e3ec45e76f4146613c7e1a7d450ba4d3cc134",
    "ed00ccdd5a5e067ee3fd632ab8a7ae616ecf79cf184c3c03fc9fc25145cf356b",
)
_LITERAL_SHA256 = "4746c0a0dd30eba5554787b7d8ef6b5c7a9589b6d05c4f3a79343ca0198d5a39"
_TABLE_PRIVILEGES = ("DELETE", "INSERT", "REFERENCES", "SELECT", "TRIGGER", "TRUNCATE", "UPDATE")
_SNAPSHOT = """WITH ns AS (SELECT oid FROM pg_namespace WHERE nspname='f0_extension_fixture'),
 relations AS (SELECT oid FROM pg_class WHERE relnamespace IN (SELECT oid FROM ns)),
 routines AS (SELECT oid FROM pg_proc WHERE pronamespace IN (SELECT oid FROM ns))
SELECT jsonb_build_object(
 'schema',(SELECT jsonb_agg(to_jsonb(n) ORDER BY oid) FROM pg_namespace n WHERE oid IN (SELECT oid FROM ns)),
 'relations',(SELECT jsonb_agg(to_jsonb(c) ORDER BY oid) FROM pg_class c WHERE oid IN (SELECT oid FROM relations)),
 'attributes',(SELECT jsonb_agg(to_jsonb(a) ORDER BY attrelid,attnum) FROM pg_attribute a WHERE attrelid IN (SELECT oid FROM relations)),
 'defaults',(SELECT jsonb_agg(to_jsonb(a) ORDER BY oid) FROM pg_attrdef a WHERE adrelid IN (SELECT oid FROM relations)),
 'constraints',(SELECT jsonb_agg(to_jsonb(k) ORDER BY oid) FROM pg_constraint k WHERE connamespace IN (SELECT oid FROM ns)),
 'indexes',(SELECT jsonb_agg(to_jsonb(i) ORDER BY indexrelid) FROM pg_index i WHERE indrelid IN (SELECT oid FROM relations)),
 'policies',(SELECT jsonb_agg(to_jsonb(p) ORDER BY oid) FROM pg_policy p WHERE polrelid IN (SELECT oid FROM relations)),
 'triggers',(SELECT jsonb_agg(to_jsonb(t) ORDER BY oid) FROM pg_trigger t WHERE tgrelid IN (SELECT oid FROM relations)),
 'routines',(SELECT jsonb_agg(to_jsonb(p) ORDER BY oid) FROM pg_proc p WHERE oid IN (SELECT oid FROM routines)),
 'dependencies',(SELECT jsonb_agg(to_jsonb(d) ORDER BY classid,objid,objsubid,refclassid,refobjid,refobjsubid)
 FROM pg_depend d WHERE (classid='pg_class'::regclass AND objid IN (SELECT oid FROM relations))
 OR (classid='pg_proc'::regclass AND objid IN (SELECT oid FROM routines))),
 'roles',(SELECT jsonb_agg(to_jsonb(r) ORDER BY rolname) FROM pg_roles r WHERE rolname LIKE 'f0_extension_reader_%')
)::text"""


def _acl(grantee: str, privileges: tuple[str, ...]) -> list[JsonValue]:
    """从独立 literal 授权规范构造具名 ACL，不读取数据库。

    Args:
        grantee: literal 中固定的角色名。
        privileges: 已按权限名称排列的固定权限。
    Returns:
        PostgreSQL ACL 的独立期望数组。
    Raises:
        无。
    """
    return [[_OWNER, grantee, privilege, False] for privilege in privileges]


def _golden_documents() -> tuple[dict[str, JsonValue], ...]:
    """逐字段描述专用 literal 的规范目录，禁止接收 observed。

    Args:
        无；全部取值来自本文件独立 DDL 规范与 PostgreSQL 固定默认值。
    Returns:
        echo、guard、schema、table 的四份独立 golden。
    Raises:
        无。
    """
    function: dict[str, JsonValue] = {
        "schema": _SCHEMA, "name": "echo", "language": "sql", "kind": "f", "result": "uuid",
        "argument_names": ["value"], "argument_modes": None, "all_argument_types": None, "defaults": None,
        "volatility": "i", "strict": True, "security_definer": False, "parallel": "s", "leakproof": False,
        "returns_set": False, "cost": 100, "rows": 0, "config": ["search_path=pg_catalog"], "binary": None,
        "variadic_type": None, "support": None, "transforms": None, "sql_body": None,
    }
    namespace_dependency: JsonValue = {"source": "object", "kind": "n", "class": "pg_namespace",
                                       "identity": "schema f0_extension_fixture"}
    echo: dict[str, JsonValue] = {
        "kind": "function", "owner": _OWNER, "signature": f"{_SCHEMA}.echo(uuid)", "body": _ECHO_BODY,
        "definition": function,
        "acl": _acl(_READER_A, ("EXECUTE",)) + _acl(_READER_B, ("EXECUTE",)) + _acl(_OWNER, ("EXECUTE",)),
        "dependencies": [namespace_dependency],
    }
    guard: dict[str, JsonValue] = {
        "kind": "function", "owner": _OWNER, "signature": f"{_SCHEMA}.guard_rows()", "body": _GUARD_BODY,
        "definition": {**function, "name": "guard_rows", "language": "plpgsql", "result": "trigger",
                       "argument_names": None, "volatility": "v", "strict": False, "parallel": "u", "config": None},
        "acl": _acl(_OWNER, ("EXECUTE",)),
        "dependencies": [{"source": "object", "kind": "n", "class": "pg_language", "identity": "language plpgsql"},
                         namespace_dependency],
    }
    schema: dict[str, JsonValue] = {
        "kind": "schema", "owner": _OWNER, "signature": "", "body": None,
        "definition": {"schema": _SCHEMA},
        "acl": _acl(_READER_A, ("USAGE",)) + _acl(_READER_B, ("USAGE",)) + _acl(_OWNER, ("CREATE", "USAGE")),
        "dependencies": [],
    }
    table: dict[str, JsonValue] = {
        "kind": "table", "owner": _OWNER, "signature": "", "body": None,
        "definition": {
            "schema": _SCHEMA, "name": "items", "kind": "r", "persistence": "p", "rls": True,
            "force_rls": True, "replica_identity": "d", "access_method": "heap", "options": None,
            "tablespace": None, "partition_key": None, "partition_bound": None, "parents": [],
            "columns": [{"ordinal": 1, "name": "id", "type": "uuid", "not_null": True, "dropped": False,
                         "identity": "", "generated": "", "default": None, "storage": "p", "compression": "",
                         "statistics": -1, "options": None, "collation": None}],
            "constraints": [], "indexes": [], "policies": [], "rules": [],
            "triggers": [{"name": "items_guard", "internal": False, "type": 23, "enabled": "A",
                          "function": "function f0_extension_fixture.guard_rows()", "arguments": "", "columns": "",
                          "when": None, "deferrable": False, "deferred": False, "constraint": None,
                          "constraint_table": None, "old_table": None, "new_table": None,
                          "definition": "CREATE TRIGGER items_guard BEFORE INSERT OR UPDATE ON f0_extension_fixture.items "
                                        "FOR EACH ROW EXECUTE FUNCTION f0_extension_fixture.guard_rows()"}],
        },
        "acl": {"table": _acl(_READER_A, ("SELECT",)) + _acl(_READER_B, ("SELECT",)) + _acl(_OWNER, _TABLE_PRIVILEGES),
                "columns": [{"column": "id", "acl": []}]},
        "dependencies": [namespace_dependency, {"source": "trigger:items_guard", "kind": "n", "class": "pg_proc",
                                               "identity": "function f0_extension_fixture.guard_rows()"}],
    }
    return echo, guard, schema, table


def _manifest() -> F0ExtensionManifest:
    """把独立 golden 与预先固定摘要编码为测试声明，不采样实库。

    Args:
        无。
    Returns:
        原件摘要核验后的四对象声明。
    Raises:
        AssertionError: literal 或 golden 的固定字节漂移。
        PlatformMigrationAdmissionError: 声明解析失败。
    """
    assert sha256(_LITERAL.encode()).hexdigest() == _LITERAL_SHA256
    members: list[JsonValue] = []
    for document, digest, name in zip(_golden_documents(), _GOLDEN_DDL, ("echo", "guard_rows", _SCHEMA, "items"), strict=True):
        assert sha256(canonical_json_bytes(document)).hexdigest() == digest
        body = document["body"]
        assert body is None or isinstance(body, str)
        members.append({
            "kind": document["kind"], "schema_name": _SCHEMA, "name": name, "signature": document["signature"],
            "owner": _OWNER, "ddl_sha256": digest, "acl_sha256": sha256(canonical_json_bytes(document["acl"])).hexdigest(),
            "prosrc_sha256": sha256(body.encode()).hexdigest() if body is not None else None,
        })
    raw = canonical_json_bytes({"format": "DAYU_F0_EXPLICIT_EXTENSION_V1", "extension_id": "literal_fixture_only",
                                "issuer": "owner", "objects": members})
    return read_f0_extension_manifest(raw, owner_issued_sha256=sha256(raw).hexdigest())


@pytest.fixture(scope="module")
def catalog_pg() -> Iterator[Engine]:
    """启动独占测试容器，只执行本文件 literal，不安装 Q60 或改变旧 F0 源码。

    Args:
        无。
    Yields:
        本模块持有的 PostgreSQL 16 管理引擎。
    Raises:
        Exception: 容器、专用资产或清理失败时传播原异常。
    """
    _manifest()
    cluster = _start_cluster()
    engine = create_engine(cluster.bootstrap_dsn, hide_parameters=True)
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(_LITERAL)
        yield engine
    finally:
        engine.dispose()
        _cleanup_cluster(cluster.container_name, cluster.network_name, cluster.owner_label)


@pytest.fixture
def catalog_case(catalog_pg: Engine) -> Iterator[tuple[Connection, MigrationLockWitness]]:
    """给每个用例同连接根锁，所有故障变更最终回滚。

    Args:
        catalog_pg: 本模块独占测试引擎。
    Yields:
        已持锁的真实根连接及其原迁移锁见证。
    Raises:
        Exception: 事务或锁失败时传播；退出时回滚本用例事务。
    """
    with catalog_pg.connect() as connection, connection.begin() as transaction:
        yield connection, acquire_migration_lock(connection)
        transaction.rollback()


def _snapshot(connection: Connection) -> str:
    """读取原始目录行用于前后零写比较，不用于构造 golden。

    Args:
        connection: 同一测试连接。
    Returns:
        同实例完整逻辑前后像；这里允许保留 OID 以发现对象替换。
    Raises:
        AssertionError: 结果不是文本。
        DBAPIError: 查询失败。
    """
    value = connection.exec_driver_sql(_SNAPSHOT, execution_options={"no_parameters": True}).scalar_one()
    assert isinstance(value, str)
    return value


def _only_reads(
    connection: Connection, cursor: DBAPICursor, statement: str, parameters: SqlParameters,
    context: ExecutionContext, executemany: bool,
) -> None:
    """禁止采集期间出现写语句或事务控制。

    Args:
        connection: 实际连接。
        cursor: 实际游标。
        statement: 即将执行的 SQL。
        parameters: 原绑定参数。
        context: SQLAlchemy 执行上下文。
        executemany: 批量执行标志。
    Returns:
        无。
    Raises:
        AssertionError: 不是固定 SELECT/WITH 只读查询。
    """
    del connection, cursor, parameters, context, executemany
    assert statement.lstrip().upper().startswith(("SELECT ", "WITH "))


@pytest.mark.parametrize("phase", tuple(F0ExtensionPhase))
def test_literal_golden_and_role_sorted_acl_match_without_catalog_writes(
    catalog_case: tuple[Connection, MigrationLockWitness], phase: F0ExtensionPhase,
) -> None:
    """参数为真实根锁与阶段；独立golden相等、路径恢复且目录零写；失败抛断言。"""
    connection, lock = catalog_case
    manifest = _manifest()
    before = _snapshot(connection)
    original = connection.exec_driver_sql("SHOW search_path").scalar_one()
    event.listen(connection, "before_cursor_execute", _only_reads)
    try:
        assert read_f0_extension_catalog(connection, lock, manifest, phase=phase) == manifest.objects
    finally:
        event.remove(connection, "before_cursor_execute", _only_reads)
    assert connection.exec_driver_sql("SHOW search_path").scalar_one() == original
    assert _snapshot(connection) == before


_DRIFT_SQL = (
    "ALTER SCHEMA f0_extension_fixture OWNER TO f0_extension_reader_a",
    "ALTER TABLE f0_extension_fixture.items OWNER TO f0_extension_reader_a",
    "ALTER FUNCTION f0_extension_fixture.echo(uuid) OWNER TO f0_extension_reader_a",
    "GRANT CREATE ON SCHEMA f0_extension_fixture TO f0_extension_reader_a",
    "GRANT INSERT ON f0_extension_fixture.items TO f0_extension_reader_a",
    "GRANT SELECT(id) ON f0_extension_fixture.items TO f0_extension_reader_a",
    "REVOKE EXECUTE ON FUNCTION f0_extension_fixture.echo(uuid) FROM f0_extension_reader_a",
    "CREATE OR REPLACE FUNCTION f0_extension_fixture.echo(value uuid) RETURNS uuid LANGUAGE sql AS 'SELECT NULL::uuid'",
    "DROP FUNCTION f0_extension_fixture.echo(uuid); CREATE FUNCTION f0_extension_fixture.echo(value text) RETURNS text LANGUAGE sql AS 'SELECT value'",
    "ALTER TABLE f0_extension_fixture.items ADD COLUMN amount integer DEFAULT 1",
    "ALTER TABLE f0_extension_fixture.items ALTER COLUMN id DROP NOT NULL",
    "ALTER TABLE f0_extension_fixture.items ADD CONSTRAINT not_zero CHECK(id<>'00000000-0000-0000-0000-000000000000'::uuid)",
    "CREATE INDEX items_id_index ON f0_extension_fixture.items(id)",
    "CREATE POLICY explicit_reader ON f0_extension_fixture.items FOR SELECT TO f0_extension_reader_a USING(id IS NOT NULL)",
    "ALTER TABLE f0_extension_fixture.items DISABLE ROW LEVEL SECURITY",
    "ALTER TABLE f0_extension_fixture.items NO FORCE ROW LEVEL SECURITY",
    "ALTER TABLE f0_extension_fixture.items DISABLE TRIGGER items_guard",
    "ALTER TABLE f0_extension_fixture.items ENABLE REPLICA TRIGGER items_guard",
    "DROP TRIGGER items_guard ON f0_extension_fixture.items",
    "DROP FUNCTION f0_extension_fixture.echo(uuid)",
    "DROP TABLE f0_extension_fixture.items",
    "DROP SCHEMA f0_extension_fixture CASCADE",
)


@pytest.mark.parametrize("phase", tuple(F0ExtensionPhase))
@pytest.mark.parametrize("mutation", _DRIFT_SQL)
def test_real_drift_or_missing_object_rejects_without_collector_writes(
    catalog_case: tuple[Connection, MigrationLockWitness], phase: F0ExtensionPhase, mutation: str,
) -> None:
    """参数为真实目录故障；阶段错误码精确、拒绝后目录与路径不变；失配抛断言。"""
    connection, lock = catalog_case
    connection.exec_driver_sql(mutation)
    before = _snapshot(connection)
    original = connection.exec_driver_sql("SHOW search_path").scalar_one()
    code = "MIGRATION_DAG_ORACLE_MISMATCH" if phase is F0ExtensionPhase.BASELINE else "F0_INSTALLED_CATALOG_CONFLICT"
    event.listen(connection, "before_cursor_execute", _only_reads)
    try:
        with pytest.raises(PlatformMigrationAdmissionError, match=f"^{code}$"):
            read_f0_extension_catalog(connection, lock, _manifest(), phase=phase)
    finally:
        event.remove(connection, "before_cursor_execute", _only_reads)
    assert connection.exec_driver_sql("SHOW search_path").scalar_one() == original
    assert _snapshot(connection) == before


def test_undeclared_namespace_member_is_deliberately_not_a_union_scan(
    catalog_case: tuple[Connection, MigrationLockWitness],
) -> None:
    """参数为根锁；新增未声明表不在本组件责任内，不能据此声称并集准入；失配抛断言。"""
    connection, lock = catalog_case
    connection.exec_driver_sql("CREATE TABLE f0_extension_fixture.not_declared(id integer)")
    manifest = _manifest()
    assert read_f0_extension_catalog(connection, lock, manifest, phase=F0ExtensionPhase.BASELINE) == manifest.objects


def test_wrong_connection_savepoint_and_nonbootstrap_are_denied(
    catalog_case: tuple[Connection, MigrationLockWitness], catalog_pg: Engine,
) -> None:
    """参数为实际连接；外连接见证、保存点和SET ROLE均不得取得采集权限；失配抛断言。"""
    connection, lock = catalog_case
    manifest = _manifest()
    with catalog_pg.connect() as other, other.begin():
        with pytest.raises(PlatformMigrationAdmissionError, match="^MIGRATION_LOCK_IDENTITY_INVALID$"):
            read_f0_extension_catalog(other, lock, manifest, phase=F0ExtensionPhase.BASELINE)
    with connection.begin_nested():
        with pytest.raises(PlatformMigrationAdmissionError, match="^MIGRATION_DRIVER_NOT_IDLE$"):
            read_f0_extension_catalog(connection, lock, manifest, phase=F0ExtensionPhase.BASELINE)
    connection.exec_driver_sql("SET LOCAL ROLE f0_extension_reader_a")
    with pytest.raises(PlatformMigrationAdmissionError, match="^F0_EXTENSION_BOOTSTRAP_REQUIRED$"):
        read_f0_extension_catalog(connection, lock, manifest, phase=F0ExtensionPhase.BASELINE)
    connection.exec_driver_sql("RESET ROLE")


def test_fixed_path_ignores_shadow_functions_and_restores_exact_caller_path(
    catalog_case: tuple[Connection, MigrationLockWitness],
) -> None:
    """参数为真实根锁；恶意路径不替换目录内建函数，返回后恢复原文；失配抛断言。"""
    connection, lock = catalog_case
    connection.exec_driver_sql("""CREATE FUNCTION f0_extension_fixture.pg_get_userbyid(oid)
        RETURNS name LANGUAGE sql AS 'SELECT ''shadowed''::name'""")
    connection.exec_driver_sql("SET LOCAL search_path=f0_extension_fixture,pg_catalog")
    original = connection.exec_driver_sql("SHOW search_path").scalar_one()
    manifest = _manifest()
    assert read_f0_extension_catalog(connection, lock, manifest, phase=F0ExtensionPhase.BASELINE) == manifest.objects
    assert connection.exec_driver_sql("SHOW search_path").scalar_one() == original


def test_real_sql_read_error_leaves_root_rollback_with_caller_and_restores_path(
    catalog_pg: Engine, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """参数为隔离引擎及查询故障；真实SQL错误不抢占回滚权，原目录/路径恢复；失配抛断言。"""
    with catalog_pg.connect() as connection:
        before = _snapshot(connection)
        original = connection.exec_driver_sql("SHOW search_path").scalar_one()
        connection.rollback()
        transaction = connection.begin()
        lock = acquire_migration_lock(connection)
        monkeypatch.setattr(catalog, "_DEPENDENCIES", text("SELECT 1 / 0"))
        with pytest.raises(DBAPIError):
            read_f0_extension_catalog(connection, lock, _manifest(), phase=F0ExtensionPhase.BASELINE)
        assert transaction.is_active and connection.in_transaction()
        transaction.rollback()
        assert connection.exec_driver_sql("SHOW search_path").scalar_one() == original
        assert _snapshot(connection) == before


def test_same_literal_in_second_database_has_same_golden_despite_different_oids(catalog_pg: Engine) -> None:
    """参数为独占实例；另库重放相同literal，对同一独立golden证明摘要无跨库OID；失配抛断言。"""
    database = "f0_extension_second_database"
    with catalog_pg.connect().execution_options(isolation_level="AUTOCOMMIT") as administrator:
        administrator.exec_driver_sql(f"CREATE DATABASE {database}")
    second = create_engine(catalog_pg.url.set(database=database), hide_parameters=True)
    try:
        with second.begin() as connection:
            connection.exec_driver_sql(_LITERAL[_LITERAL.index("CREATE SCHEMA"):])
        with catalog_pg.connect() as first, second.begin() as connection:
            identity_query = "SELECT oid FROM pg_namespace WHERE nspname='f0_extension_fixture'"
            assert first.exec_driver_sql(identity_query).scalar_one() != connection.exec_driver_sql(identity_query).scalar_one()
            manifest = _manifest()
            assert read_f0_extension_catalog(connection, acquire_migration_lock(connection), manifest,
                                             phase=F0ExtensionPhase.INSTALLED) == manifest.objects
    finally:
        second.dispose()
        with catalog_pg.connect().execution_options(isolation_level="AUTOCOMMIT") as administrator:
            administrator.exec_driver_sql(f"DROP DATABASE {database}")
