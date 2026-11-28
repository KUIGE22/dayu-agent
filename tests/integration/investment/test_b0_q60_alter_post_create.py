"""真实I独占库验证非ACL ALTER：原清单全集、声明差量、保护旧对象及全根回滚，目录字段不裁减。"""

from functools import lru_cache, partial
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from time import monotonic, sleep

from psycopg import Error as PgError
import pytest
from sqlalchemy import Connection, Engine, event
from sqlalchemy.engine import ExecutionContext
from sqlalchemy.engine.interfaces import DBAPICursor
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.test_b0_q60_real_i_frontier import RealIState, real_i as real_i
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters
from utils import q60_table_post_create as tables
from utils import check_q60_install_order as order
from utils.build_q60_formal_inputs import read_source
from utils.q60_alter_post_create import compile_alter_source, execute_verified_alter, inventory_resolved_alters
from utils.q60_pg16_ast import array, parse_statement, record

pytestmark = pytest.mark.integration
_ROOT = Path(__file__).resolve().parents[3]
_QUIESCE_SECONDS = 10.0
_POLL_SECONDS = 0.05
_ROLLBACK = "Q60_ALTER_ROOT_ROLLBACK"
_TABLE = "dayu_platform.q60_alter_table"
_FUNCTION = "dayu_platform.q60_alter_function(integer)"
_TYPE = "dayu_platform.q60_alter_type"
_VIEW = "dayu_platform.q60_alter_view"
_SCHEMA = "q60_alter_schema"
_OWNER = "dayu_platform_function_owner"
_MUTATION_TIMEOUT_SECONDS = 120
_MUTATION_CHILD = r'''
"""隔离进程只在内存删除生产AST验后调用，然后运行原真实PG负例，不写磁盘。"""
import ast
from pathlib import Path
import sys
from types import ModuleType
import pytest

path = Path.cwd() / "utils/q60_alter_post_create.py"
tree = ast.parse(path.read_bytes(), filename=str(path))
function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "execute_verified_alter")
deleted = [node for node in function.body if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)
           and isinstance(node.value.func, ast.Name) and node.value.func.id == "_verify_after"]
assert len(deleted) == 1
function.body = [node for node in function.body if node is not deleted[0]]
ast.fix_missing_locations(tree)
mutant = ModuleType("utils.q60_alter_post_create")
mutant.__file__ = str(path)
mutant.__package__ = "utils"
sys.modules[mutant.__name__] = mutant
exec(compile(tree, str(path) + "::memory_AST_mutant", "exec"), mutant.__dict__)
raise SystemExit(pytest.main([
    "tests/integration/investment/test_b0_q60_alter_post_create.py", "-q", "-x", "--tb=short",
    "-k", "test_wrong_actual_alter_body_or_extra_object_is_rejected",
]))
'''


class _Rollback(Exception):
    """正例验收后自然退出整个根事务，不提交任何业务对象或权限变更。"""


@pytest.fixture(scope="module", autouse=True)
def _quiesce_own_cluster(real_i: RealIState) -> None:
    """参数为本模块独占且结束销毁的真实I集群；返回无；暂停维护或等待失败传播异常，不删目录字段。"""
    with real_i.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.exec_driver_sql("ALTER SYSTEM SET autovacuum='off'")
        assert connection.exec_driver_sql("SELECT pg_catalog.pg_reload_conf()").scalar_one() is True
        deadline = monotonic() + _QUIESCE_SECONDS
        while True:
            disabled = connection.exec_driver_sql("SHOW autovacuum").scalar_one() == "off"
            workers = connection.exec_driver_sql("SELECT count(*) FROM pg_stat_activity WHERE backend_type='autovacuum worker'").scalar_one()
            if disabled and workers == 0:
                break
            assert monotonic() < deadline
            sleep(_POLL_SECONDS)


def _snapshot(engine: Engine) -> bytes:
    """参数为独占引擎；返回原锁/严格I下全部目录、TOAST、依赖和历史字节；准入或读取失败传播异常。"""
    with engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        return json.dumps(tables.capture_table_catalog(connection, witness), sort_keys=True, separators=(",", ":")).encode()


def _setup(connection: Connection) -> None:
    """参数为测试根连接；返回无；创建本根的新表、索引、函数、类型、schema和trigger前驱，错误传播原异常。"""
    connection.exec_driver_sql(f"CREATE TABLE {_TABLE}(id integer PRIMARY KEY,payload text)")
    connection.exec_driver_sql("CREATE FUNCTION dayu_platform.q60_alter_function(p integer) RETURNS text LANGUAGE sql IMMUTABLE SET search_path=pg_catalog AS 'SELECT p::text'")
    connection.exec_driver_sql(f"CREATE TYPE {_TYPE} AS (id integer,payload text)")
    connection.exec_driver_sql(f"CREATE VIEW {_VIEW} WITH (security_barrier=true) AS SELECT id,payload FROM {_TABLE}")
    connection.exec_driver_sql(f"CREATE SCHEMA {_SCHEMA}")
    connection.exec_driver_sql("CREATE FUNCTION dayu_platform.q60_alter_trigger_fn() RETURNS trigger LANGUAGE plpgsql AS 'BEGIN RETURN NEW; END;'")
    connection.exec_driver_sql(f"CREATE TRIGGER q60_alter_trigger BEFORE INSERT ON {_TABLE} FOR EACH ROW EXECUTE FUNCTION dayu_platform.q60_alter_trigger_fn()")


def _restored(state: RealIState, snapshot: bytes, anchor: bytes) -> None:
    """参数为真实I及原目录/anchor；返回无；全根回滚、全字段或严格I恢复失败抛断言。"""
    assert _snapshot(state.engine) == snapshot and state.anchor.read_bytes() == anchor


def test_all_resolved_non_acl_alter_forms_have_fixed_sources_and_handlers() -> None:
    """参数无；返回无；任一固定源/selector/SHA或683条ALTER形态遗漏抛异常，不把静态数当实跑数。"""
    result = inventory_resolved_alters(_ROOT, _ROOT.parent)
    assert result["count"] == 683
    assert result["counts"] == {"function:owner": 410, "type:owner": 3,
        "table:owner": 88, "table:enable_rls": 88, "table:force_rls": 88, "view:owner": 6}
    assert result["database_access"] is result["installable"] is False


@pytest.mark.parametrize("source", [
    f"ALTER TABLE {_TABLE} OWNER TO CURRENT_USER;",
    f"ALTER TABLE {_TABLE} OWNER TO {_OWNER};",
    f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY;",
    f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY;",
    f"ALTER FUNCTION {_FUNCTION} OWNER TO {_OWNER};",
    f"ALTER TYPE {_TYPE} OWNER TO {_OWNER};",
    f"ALTER VIEW {_VIEW} OWNER TO {_OWNER};",
    f"ALTER SCHEMA {_SCHEMA} OWNER TO {_OWNER};",
    f"ALTER TABLE {_TABLE} ENABLE ALWAYS TRIGGER q60_alter_trigger;",
])
def test_actual_new_object_alter_has_only_declared_catalog_delta(real_i: RealIState, source: str) -> None:
    """参数为真实I及每种原生动作；返回无；实际OID/owner、隐式传播、完整后像或根恢复不符抛异常。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(_Rollback, match=_ROLLBACK), real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        protected = tables.capture_table_catalog(connection, witness)
        _setup(connection)
        before = tables.capture_table_catalog(connection, witness)
        result = execute_verified_alter(connection, witness, before, source.encode(), protected)
        assert result["validation_status"] == "ran" and result["result"] == "pass"
        assert result["source_semantics_match"] is result["exact_object_delta"] is True
        assert type(result["oid"]) is int and isinstance(result["owner"], str)
        row = result["catalog_row"]
        assert isinstance(row, dict) and row["oid"] == str(result["oid"])
        assert result["catalog"] == tables.capture_table_catalog(connection, witness)
        if source.startswith("ALTER FUNCTION"):
            body = result["body"]
            assert isinstance(body, dict) and body["result"] == "pass"
            assert body["prosrc_unchanged"] is body["proconfig_unchanged"] is body["signature_unchanged"] is True
        raise _Rollback(_ROLLBACK)
    _restored(real_i, original, anchor)


@pytest.mark.parametrize("kind", ["function", "table", "view", "schema"])
def test_owner_acl_rewrite_preserves_exact_rights_and_implicit_dependencies(real_i: RealIState, kind: str) -> None:
    """参数为真实I与有显式ACL的新对象种类；返回无；owner引起的原权限映射/合并或根恢复不符抛异常。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(_Rollback, match=_ROLLBACK), real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        protected = tables.capture_table_catalog(connection, witness)
        _setup(connection)
        if kind == "function":
            connection.exec_driver_sql(f"REVOKE ALL ON FUNCTION {_FUNCTION} FROM PUBLIC")
            connection.exec_driver_sql(f"GRANT EXECUTE ON FUNCTION {_FUNCTION} TO dayu_platform_app")
            source = f"ALTER FUNCTION {_FUNCTION} OWNER TO {_OWNER};"
        elif kind == "table":
            connection.exec_driver_sql(f"GRANT SELECT(payload) ON {_TABLE} TO dayu_platform_app")
            source = f"ALTER TABLE {_TABLE} OWNER TO {_OWNER};"
        elif kind == "view":
            connection.exec_driver_sql(f"GRANT SELECT(payload) ON {_VIEW} TO dayu_platform_app")
            source = f"ALTER VIEW {_VIEW} OWNER TO {_OWNER};"
        else:
            connection.exec_driver_sql(f"GRANT USAGE ON SCHEMA {_SCHEMA} TO dayu_platform_app")
            source = f"ALTER SCHEMA {_SCHEMA} OWNER TO {_OWNER};"
        before = tables.capture_table_catalog(connection, witness)
        result = execute_verified_alter(connection, witness, before, source.encode(), protected)
        assert result["result"] == "pass"
        raise _Rollback(_ROLLBACK)
    _restored(real_i, original, anchor)


def _rewrite(connection: Connection, cursor: DBAPICursor, statement: str, parameters: SqlParameters,
             context: ExecutionContext, executemany: bool, *, expected: str, actual: str) -> tuple[str, SqlParameters]:
    """参数为执行事件及测试专用原/错DDL；返回注入后的语句/参数；无预期异常，不修改生产handler。"""
    del connection, cursor, context, executemany
    return (actual if statement == expected else statement), parameters


@pytest.mark.parametrize(("source", "actual"), [
    (f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY;", f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY;"),
    (f"ALTER FUNCTION {_FUNCTION} OWNER TO {_OWNER};", f"ALTER FUNCTION {_FUNCTION} OWNER TO dayu_platform_app;"),
    (f"ALTER VIEW {_VIEW} OWNER TO {_OWNER};", f"ALTER VIEW {_VIEW} OWNER TO dayu_platform_app;"),
    (f"ALTER VIEW {_VIEW} OWNER TO {_OWNER};", f"ALTER VIEW {_VIEW} OWNER TO {_OWNER}; ALTER VIEW {_VIEW} SET (security_barrier=false);"),
    (f"ALTER TABLE {_TABLE} ENABLE ALWAYS TRIGGER q60_alter_trigger;", f"ALTER TABLE {_TABLE} DISABLE TRIGGER q60_alter_trigger;"),
    (f"ALTER FUNCTION {_FUNCTION} OWNER TO {_OWNER};", f"ALTER FUNCTION {_FUNCTION} OWNER TO {_OWNER}; CREATE OR REPLACE FUNCTION dayu_platform.q60_alter_function(p integer) RETURNS text LANGUAGE sql AS 'SELECT ''hijacked''';"),
    (f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY;", f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY; CREATE TYPE dayu_platform.q60_unexpected AS (id integer);"),
])
def test_wrong_actual_alter_body_or_extra_object_is_rejected(real_i: RealIState, source: str, actual: str) -> None:
    """参数为真实I、正确源与错误实际执行；返回无；错owner/标志/正文/新对象未拒绝或未全根恢复抛断言。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        protected = tables.capture_table_catalog(connection, witness)
        _setup(connection)
        before = tables.capture_table_catalog(connection, witness)
        rewrite = partial(_rewrite, expected=source, actual=actual)
        event.listen(connection, "before_cursor_execute", rewrite, retval=True)
        try:
            execute_verified_alter(connection, witness, before, source.encode(), protected)
        finally:
            event.remove(connection, "before_cursor_execute", rewrite)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
    _restored(real_i, original, anchor)


@pytest.mark.parametrize("source", [
    "ALTER TABLE dayu_platform.organizations OWNER TO CURRENT_USER;",
    "ALTER TABLE dayu_platform.organizations ENABLE ROW LEVEL SECURITY;",
    "ALTER TABLE dayu_platform.organizations FORCE ROW LEVEL SECURITY;",
    "ALTER SCHEMA dayu_platform OWNER TO CURRENT_USER;",
    "ALTER TYPE dayu_platform.organizations OWNER TO CURRENT_USER;",
])
def test_protected_original_object_is_denied_even_for_noop_owner(real_i: RealIState, source: str) -> None:
    """参数为真实I和原对象动作；返回无；即使noop也须在原DDL之前稳定42501拒绝并全根恢复。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        protected = tables.capture_table_catalog(connection, witness)
        execute_verified_alter(connection, witness, protected, source.encode(), protected)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "42501"
    _restored(real_i, original, anchor)


def test_missing_role_is_real_42704_before_alter(real_i: RealIState) -> None:
    """参数为独占真实I；返回无；不存在owner不得创建/猜测角色，必须42704拒绝并全根恢复。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        protected = tables.capture_table_catalog(connection, witness)
        _setup(connection)
        before = tables.capture_table_catalog(connection, witness)
        execute_verified_alter(connection, witness, before,
            f"ALTER FUNCTION {_FUNCTION} OWNER TO q60_nonexistent_role;".encode(), protected)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "42704"
    _restored(real_i, original, anchor)


def test_unknown_non_acl_alter_is_not_swallowed(real_i: RealIState) -> None:
    """参数为真实I；返回无；计划外SET参数不被当成OWNER/RLS成功，须0A000拒绝并全根恢复。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        protected = tables.capture_table_catalog(connection, witness)
        _setup(connection)
        before = tables.capture_table_catalog(connection, witness)
        execute_verified_alter(connection, witness, before,
            f"ALTER TABLE {_TABLE} SET (fillfactor=80);".encode(), protected)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "0A000"
    _restored(real_i, original, anchor)


def test_function_array_and_typmod_identity_keeps_exact_prosrc_and_signature(real_i: RealIState) -> None:
    """参数为真实I；返回无；带复合数组/char typmod的原生签名绑定或正文/配置保持不成立抛断言。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(_Rollback, match=_ROLLBACK), real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        protected = tables.capture_table_catalog(connection, witness)
        _setup(connection)
        connection.exec_driver_sql(f"CREATE FUNCTION dayu_platform.q60_alter_array(p {_TYPE}[],code char(64),stamp timestamptz) RETURNS text LANGUAGE sql IMMUTABLE AS 'SELECT code::text'")
        before = tables.capture_table_catalog(connection, witness)
        source = f"ALTER FUNCTION dayu_platform.q60_alter_array({_TYPE}[],char(64),timestamptz) OWNER TO {_OWNER};".encode()
        result = execute_verified_alter(connection, witness, before, source, protected)
        body = result["body"]
        assert isinstance(body, dict)
        assert body["prosrc_unchanged"] is body["proconfig_unchanged"] is body["signature_unchanged"] is True
        raise _Rollback(_ROLLBACK)
    _restored(real_i, original, anchor)


def test_original_guard_function_owner_is_protected_before_sql(real_i: RealIState) -> None:
    """参数为真实I；返回无；旧守卫函数不能因只改owner而豁免42501，完整目录和原I必须恢复。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        protected = tables.capture_table_catalog(connection, witness)
        functions = protected["routines"]
        assert isinstance(functions, list)
        guards = [row for row in functions if isinstance(row, dict) and isinstance(row.get("proname"), str)
                  and "guard" in str(row["proname"]) and row.get("prokind") == "f"]
        assert guards
        signature: JsonValue = connection.exec_driver_sql("SELECT oid::regprocedure::text FROM pg_proc WHERE oid=%s::oid", (str(guards[0]["oid"]),)).scalar_one()
        assert isinstance(signature, str)
        execute_verified_alter(connection, witness, protected,
            f"ALTER FUNCTION {signature} OWNER TO CURRENT_USER;".encode(), protected)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "42501"
    _restored(real_i, original, anchor)


def test_new_trigger_on_original_relation_is_still_a_protected_guard(real_i: RealIState) -> None:
    """参数为真实I；返回无；新trigger身份不能绕过原父表守卫保护，必须42501并全根回滚。"""
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        protected = tables.capture_table_catalog(connection, witness)
        _setup(connection)
        connection.exec_driver_sql("CREATE TRIGGER q60_original_guard BEFORE INSERT ON dayu_platform.organizations FOR EACH ROW EXECUTE FUNCTION dayu_platform.q60_alter_trigger_fn()")
        before = tables.capture_table_catalog(connection, witness)
        execute_verified_alter(connection, witness, before,
            b"ALTER TABLE dayu_platform.organizations ENABLE ALWAYS TRIGGER q60_original_guard;", protected)
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "42501"
    _restored(real_i, original, anchor)


def test_ast_removed_postcheck_fails_same_original_real_pg_negative_case() -> None:
    """参数无；返回无；隔离内存AST删核心验后call后，原PG负例必须DID NOT RAISE失败，磁盘源字节不变。"""
    path = _ROOT / "utils/q60_alter_post_create.py"
    original = sha256(path.read_bytes()).hexdigest()
    completed = subprocess.run([sys.executable, "-c", _MUTATION_CHILD], cwd=_ROOT, capture_output=True,
                               text=True, timeout=_MUTATION_TIMEOUT_SECONDS, check=False)
    assert sha256(path.read_bytes()).hexdigest() == original
    assert completed.returncode == 1, completed.stdout + completed.stderr
    assert "DID NOT RAISE" in completed.stdout and "REAL_I_CLEAN" in completed.stdout
    assert "FAILED tests/integration/investment/test_b0_q60_alter_post_create.py::test_wrong_actual_alter_body_or_extra_object_is_rejected" in completed.stdout
    evidence = "\n".join(line for line in completed.stdout.splitlines()
                         if "DID NOT RAISE" in line or "REAL_I_CLEAN" in line or "FAILED tests/" in line)
    print("Q60_ALTER_AST_MUTATION: deleted _verify_after call=1; child_exit=1; disk_source_sha256=" + original)
    print(evidence)


@lru_cache(maxsize=1)
def _original_cases() -> dict[str, tuple[tuple[bytes, ...], bytes]]:
    """参数无；返回五类固定原文及其真实CREATE前驱；源/selector/SHA或原生名称不匹配抛断言/读取异常。"""
    inventory = inventory_resolved_alters(_ROOT, _ROOT.parent)
    policy: JsonValue = json.loads((_ROOT / "docs/plans/q60-formal-20261125/creation-policy-v1.json").read_bytes())
    assert isinstance(policy, dict)
    cache: dict[str, bytes] = {}
    units: dict[str, bytes] = {}
    for step in order.rows(policy, "steps"):
        reference = record(step["source_reference"])
        if reference.get("source") is None or reference.get("selector") is None:
            continue
        path = order.text_value(reference["source"])
        if path not in cache:
            cache[path] = read_source(_ROOT, _ROOT.parent, path)
        raw = cache[path]
        assert len(raw) == reference["asset_bytes"] and sha256(raw).hexdigest() == reference["asset_sha256"]
        start, end = array(reference["selector"])
        assert type(start) is int and type(end) is int
        source = raw[start:end]
        assert sha256(source).hexdigest() == reference["sha256"]
        units[order.text_value(step["id"])] = source
    creates: dict[str, bytes] = {}
    for source in units.values():
        if not any(name in source for name in (b"quant_artifacts", b"knowledge_int4_json_v1", b"economic_effect_ref_v1", b"CREATE SCHEMA dayu_shadow_execution")):
            continue
        statement = parse_statement(source)
        if "CreateStmt" in statement:
            relation = record(record(statement["CreateStmt"])["relation"])
            if relation.get("relname") == "quant_artifacts":
                creates["table"] = source
        elif "CreateFunctionStmt" in statement:
            names = record(statement["CreateFunctionStmt"])["funcname"]
            if record(record(array(names)[-1])["String"])["sval"] == "knowledge_int4_json_v1":
                creates["function"] = source
        elif "CompositeTypeStmt" in statement:
            if record(record(statement["CompositeTypeStmt"])["typevar"]).get("relname") == "economic_effect_ref_v1":
                creates["type"] = source
        elif "CreateSchemaStmt" in statement:
            if record(statement["CreateSchemaStmt"]).get("schemaname") == "dayu_shadow_execution":
                creates["schema"] = source
    result: dict[str, tuple[tuple[bytes, ...], bytes]] = {}
    for entry in order.rows(inventory, "entries"):
        source = units[order.text_value(entry["id"])]
        specification = compile_alter_source(source)
        selected = {"table": "quant_artifacts", "function": "knowledge_int4_json_v1", "type": "economic_effect_ref_v1"}.get(specification.kind)
        if selected is None or selected not in specification.name:
            continue
        prerequisites = (creates["schema"], creates["type"]) if specification.kind == "type" else (creates[specification.kind],)
        result[order.text_value(entry["category"])] = prerequisites, source
    assert len(result) == 5
    return result


@pytest.mark.parametrize("category", ["table:owner", "table:enable_rls", "table:force_rls", "function:owner", "type:owner"])
def test_fixed_original_alter_and_original_create_prerequisites_are_really_executed(real_i: RealIState, category: str) -> None:
    """参数为真实I与固定原件类别；返回无；原文不变执行后完整属性/正文/隐式传播或根恢复失败抛异常。"""
    prerequisites, source = _original_cases()[category]
    original, anchor = _snapshot(real_i.engine), real_i.anchor.read_bytes()
    with pytest.raises(_Rollback, match=_ROLLBACK), real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        protected = tables.capture_table_catalog(connection, witness)
        for prerequisite in prerequisites:
            connection.exec_driver_sql(prerequisite.decode(), execution_options={"no_parameters": True})
        before = tables.capture_table_catalog(connection, witness)
        result = execute_verified_alter(connection, witness, before, source, protected)
        assert result["result"] == "pass" and result["source_semantics_match"] is True
        assert result["catalog"] == tables.capture_table_catalog(connection, witness)
        raise _Rollback(_ROLLBACK)
    _restored(real_i, original, anchor)
