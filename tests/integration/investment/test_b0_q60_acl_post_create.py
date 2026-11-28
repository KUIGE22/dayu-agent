"""独占真实I上的原GRANT/REVOKE精确转移、初始保护、错源拒绝与完整根回滚；不改正式ACL或固定产物。"""

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import time

from psycopg import Error as PgError
import pytest
from sqlalchemy import Connection, event
from sqlalchemy.engine import ExecutionContext
from sqlalchemy.engine.interfaces import DBAPICursor
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.test_b0_q60_real_i_frontier import RealIState, real_i as real_i
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters
from utils import check_q60_acl_resolution as parser
from utils import q60_acl_post_create as acl
from utils import q60_table_post_create as tableguard

pytestmark = pytest.mark.integration
_ROOT = Path(__file__).resolve().parents[3]
_PROOF = "docs/plans/q60-formal-20261125/install-order-acl-resolution-v1.json"
_PROOF_SHA = "1f4687d24254f98fb63d44778e6ddc3102fafb5da05410024003a1882252f21a"
_PREPARE = b"""CREATE SCHEMA q60_acl_work;
CREATE TABLE q60_acl_work.a (first integer, second text);
CREATE TABLE q60_acl_work.b (first integer, second text);
CREATE FUNCTION q60_acl_work.f(integer) RETURNS integer LANGUAGE sql AS 'SELECT $1';
CREATE FUNCTION q60_acl_work.g(integer) RETURNS integer LANGUAGE sql AS 'SELECT $1';
CREATE TYPE q60_acl_work.kind AS ENUM ('first','second');
CREATE TYPE q60_acl_work.other_kind AS ENUM ('first','second');"""
_AUTOVACUUM_TIMEOUT_SECONDS = 30.0
_POLL_INTERVAL_SECONDS = 0.1
_MUTANT_TIMEOUT_SECONDS = 180
_MUTANT_SCRIPT = '''
import ast
from pathlib import Path
import sys
import types
import pytest
import utils

class Mutator(ast.NodeTransformer):
    """仅在子进程内删除指定核心节点，不写回磁盘源码。"""

    def __init__(self, mode: str) -> None:
        """参数为变异模式；返回无；无预期异常。"""
        self.mode = mode
        self.removed = 0

    def visit_Expr(self, node: ast.Expr) -> ast.AST | None:
        """参数为表达式节点；返回原节点或删去的空值；无预期异常。"""
        call = node.value
        if isinstance(call, ast.Call) and isinstance(call.func, ast.Name):
            if self.mode == "preflight" and call.func.id == "_preflight_protected":
                self.removed += 1
                return None
            if self.mode == "protected_projection" and call.func.id == "_protected_projection" and len(call.args) > 1 and isinstance(call.args[1], ast.Name) and call.args[1].id == "before":
                self.removed += 1
                return None
        return self.generic_visit(node)

    def visit_If(self, node: ast.If) -> ast.AST | None:
        """参数为分支节点；返回原分支或删除结果；无预期异常。"""
        marker = "Q60_ACL_SOURCE_TRANSITION_MISMATCH" if self.mode == "transition" else "Q60_ACL_PUBLIC_GRANT_OPTION_UNSUPPORTED" if self.mode == "public_option" else ""
        if marker and any(isinstance(child, ast.Constant) and child.value == marker for child in ast.walk(node)):
            self.removed += 1
            return None
        return self.generic_visit(node)

path = Path("utils/q60_acl_post_create.py").resolve()
transformer = Mutator(sys.argv[1])
tree = transformer.visit(ast.parse(path.read_text(encoding="utf-8")))
assert isinstance(tree, ast.Module) and transformer.removed == 1, "mutation must delete exactly one real core node"
ast.fix_missing_locations(tree)
module = types.ModuleType("utils.q60_acl_post_create")
module.__file__ = str(path)
sys.modules[module.__name__] = module
exec(compile(tree, str(path), "exec"), module.__dict__)
utils.q60_acl_post_create = module
raise SystemExit(pytest.main(["-q", "-p", "no:cacheprovider", "--maxfail=1", sys.argv[2]]))
'''


@pytest.fixture(scope="module", autouse=True)
def _quiet_exclusive_cluster(real_i: RealIState) -> None:
    """参数为本模块独占真实I；返回无；关闭该临时集群autovacuum并等零worker，超时或设置失败抛异常。"""
    with real_i.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.exec_driver_sql("ALTER SYSTEM SET autovacuum = 'off'")
        assert connection.exec_driver_sql("SELECT pg_catalog.pg_reload_conf()").scalar_one() is True
        deadline = time.monotonic() + _AUTOVACUUM_TIMEOUT_SECONDS
        while connection.exec_driver_sql("SELECT pg_catalog.current_setting('autovacuum')='off' AND NOT EXISTS(SELECT FROM pg_catalog.pg_stat_activity WHERE backend_type='autovacuum worker')").scalar_one() is not True:
            if time.monotonic() >= deadline:
                raise TimeoutError("Q60_ACL_EXCLUSIVE_AUTOVACUUM_NOT_QUIET")
            time.sleep(_POLL_INTERVAL_SECONDS)


def _snapshot(real_i: RealIState) -> dict[str, JsonValue]:
    """参数为独占真实I；返回含完整TOAST、依赖、ACL及原历史的持锁快照；准入或查询失败传播异常。"""
    with real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        return tableguard.capture_table_catalog(connection, witness)


def _sql(connection: Connection, source: bytes) -> None:
    """参数为真实原连接与原SQL；原样执行并返回无；原生PG异常传播，不签发回执。"""
    connection.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})


@dataclass(eq=False)
class DclSubstitution:
    """仅用于负例的真实驱动语句替换器；记录目标原DCL是否实际发送，生产handler无此旁路。"""

    original: str
    replacement: str
    calls: int = 0

    def __call__(self, connection: Connection, cursor: DBAPICursor, statement: str, parameters: SqlParameters,
                 context: ExecutionContext, executemany: bool) -> tuple[str, SqlParameters]:
        """参数为SQLAlchemy真实驱动事件；返回负例原/替换SQL及原参数；无预期异常，不修改任何文件。"""
        del connection, cursor, context, executemany
        if statement == self.original:
            self.calls += 1
            return self.replacement, parameters
        return statement, parameters


@pytest.mark.parametrize(("seed", "source"), [
    (b"", b"GRANT SELECT,INSERT ON TABLE q60_acl_work.a TO dayu_platform_app;"),
    (b"GRANT ALL ON TABLE q60_acl_work.a TO dayu_platform_app;", b"REVOKE ALL ON TABLE q60_acl_work.a FROM dayu_platform_app;"),
    (b"", b"GRANT SELECT(first,second),UPDATE(second),INSERT(first) ON TABLE q60_acl_work.a,q60_acl_work.b TO dayu_platform_app,dayu_platform_audit;"),
    (b"GRANT SELECT(first),UPDATE(second) ON TABLE q60_acl_work.a TO dayu_platform_app;", b"REVOKE SELECT,UPDATE ON TABLE q60_acl_work.a FROM dayu_platform_app;"),
    (b"", b"GRANT SELECT ON TABLE q60_acl_work.a TO dayu_platform_app WITH GRANT OPTION;"),
    (b"GRANT SELECT ON TABLE q60_acl_work.a TO dayu_platform_app WITH GRANT OPTION;", b"REVOKE GRANT OPTION FOR SELECT ON TABLE q60_acl_work.a FROM dayu_platform_app RESTRICT;"),
    (b"", b"REVOKE ALL ON FUNCTION q60_acl_work.f(integer),q60_acl_work.g(integer) FROM PUBLIC;"),
    (b"REVOKE ALL ON FUNCTION q60_acl_work.f(integer) FROM PUBLIC;", b"GRANT EXECUTE ON FUNCTION q60_acl_work.f(integer) TO dayu_platform_function_owner;"),
    (b"", b"GRANT EXECUTE ON FUNCTION q60_acl_work.f(integer) TO PUBLIC;"),
    (b"", b"REVOKE ALL ON FUNCTION q60_acl_work.f(integer) FROM dayu_platform_app;"),
    (b"ALTER FUNCTION q60_acl_work.f(integer) OWNER TO dayu_platform_function_owner;", b"GRANT EXECUTE ON FUNCTION q60_acl_work.f(integer) TO dayu_platform_app;"),
    (b"ALTER TABLE q60_acl_work.a OWNER TO dayu_platform_function_owner;", b"GRANT SELECT ON TABLE q60_acl_work.a TO dayu_platform_app;"),
    (b"", b"GRANT USAGE,CREATE ON SCHEMA q60_acl_work TO dayu_platform_app;"),
    (b"GRANT ALL ON SCHEMA q60_acl_work TO dayu_platform_app;", b"REVOKE ALL ON SCHEMA q60_acl_work FROM dayu_platform_app;"),
    (b"", b"REVOKE ALL ON TYPE q60_acl_work.kind,q60_acl_work.other_kind FROM PUBLIC,dayu_platform_app;"),
    (b"REVOKE ALL ON TYPE q60_acl_work.kind FROM PUBLIC;", b"GRANT USAGE ON TYPE q60_acl_work.kind TO dayu_platform_function_owner;"),
])
def test_original_dcl_executes_with_exact_transition_and_root_rollback(real_i: RealIState, seed: bytes, source: bytes) -> None:
    """参数为真实I、根内准备ACL及原DCL；返回无；任何权限/列/option/目录验证或整根恢复不符抛断言。"""
    original = _snapshot(real_i)
    with real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        protected = tableguard.capture_table_catalog(connection, witness)
        _sql(connection, _PREPARE)
        if seed:
            _sql(connection, seed)
        before = tableguard.capture_table_catalog(connection, witness)
        receipt = acl.execute_verified_acl(connection, witness, before, source, protected)
        assert receipt["validation_status"] == "ran" and receipt["result"] == "pass"
        assert receipt["source_semantics_match"] is receipt["exact_object_delta"] is receipt["protected_unchanged"] is True
        assert receipt["source_sha256"] == sha256(source).hexdigest()
        proofs = guard_records(receipt, "actual_acl")
        assert proofs
        for proof in proofs:
            assert proof["expected_privileges"] == proof["actual_privileges"]
            assert proof["source_transition_match"] is True and proof["owner"]
        assert receipt["catalog"] == tableguard.capture_table_catalog(connection, witness)
        connection.rollback()
    assert _snapshot(real_i) == original


def guard_records(document: dict[str, JsonValue], key: str) -> list[dict[str, JsonValue]]:
    """参数为JSON对象及列表键；返回严格记录列表；错误形状抛ValueError。"""
    values = document[key]
    if not isinstance(values, list) or any(not isinstance(value, dict) for value in values):
        raise ValueError("Q60_ACL_TEST_RECORDS_REQUIRED")
    return [value for value in values if isinstance(value, dict)]


@pytest.mark.parametrize("source", [
    b"GRANT ALL ON TABLE q60_acl_work.a TO PUBLIC;",
    b"GRANT EXECUTE ON FUNCTION q60_acl_work.f(integer) TO dayu_platform_app;",
    b"GRANT EXECUTE ON FUNCTION q60_acl_work.f(integer) TO PUBLIC;",
    b"GRANT USAGE ON SCHEMA q60_acl_work TO dayu_platform_app;",
    b"GRANT USAGE ON TYPE q60_acl_work.kind TO dayu_platform_app;",
    b"GRANT SELECT(first) ON TABLE q60_acl_work.a TO dayu_platform_app;",
    b"REVOKE EXECUTE ON FUNCTION q60_acl_work.f(integer) FROM PUBLIC;",
], ids=("table", "function", "function_public_noop", "schema", "type", "column", "revoke"))
def test_explicitly_protected_objects_are_denied_before_dcl(real_i: RealIState, source: bytes) -> None:
    """参数为真实I及要求改变显式加严保护对象的DCL；返回无；DCL实际发送、非42501或根回滚残留抛断言。"""
    original = _snapshot(real_i)
    tap = DclSubstitution(source.decode(), source.decode())
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        _sql(connection, _PREPARE)
        protected = tableguard.capture_table_catalog(connection, witness)
        event.listen(connection, "before_cursor_execute", tap, retval=True)
        try:
            acl.execute_verified_acl(connection, witness, protected, source, protected)
        finally:
            event.remove(connection, "before_cursor_execute", tap)
    assert tap.calls == 0
    assert isinstance(refused.value.orig, PgError)
    assert refused.value.orig.sqlstate == "42501" and refused.value.orig.diag.message_primary == "Q60_ACL_PROTECTED_OBJECT_CHANGE"
    assert _snapshot(real_i) == original


@pytest.mark.parametrize("mutation", [
    b"GRANT CREATE ON SCHEMA dayu_platform TO dayu_platform_app;",
    b"ALTER TABLE dayu_platform.agent_run_outcome_commits OWNER TO dayu_platform_app;",
    b"ALTER ROLE dayu_platform_app CREATEROLE;",
], ids=("acl", "owner", "role"))
def test_prior_protected_surface_change_is_rejected_before_dcl(real_i: RealIState, mutation: bytes) -> None:
    """参数为真实I及根内先前保护面漂移；返回无；旧ACL/owner/角色改变后仍发送下一DCL或回滚不全抛断言。"""
    original = _snapshot(real_i)
    source = b"GRANT SELECT ON TABLE q60_acl_work.a TO dayu_platform_app;"
    tap = DclSubstitution(source.decode(), source.decode())
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        protected = tableguard.capture_table_catalog(connection, witness)
        _sql(connection, _PREPARE)
        _sql(connection, mutation)
        before = tableguard.capture_table_catalog(connection, witness)
        event.listen(connection, "before_cursor_execute", tap, retval=True)
        try:
            acl.execute_verified_acl(connection, witness, before, source, protected)
        finally:
            event.remove(connection, "before_cursor_execute", tap)
    assert tap.calls == 0
    assert isinstance(refused.value.orig, PgError)
    assert refused.value.orig.sqlstate == "42501" and refused.value.orig.diag.message_primary == "Q60_ACL_PROTECTED_OBJECT_CHANGE"
    assert _snapshot(real_i) == original


@pytest.mark.parametrize("source", [
    b"GRANT ALL ON TABLE dayu_platform.agent_run_outcome_commits TO PUBLIC;",
    b"GRANT CREATE ON SCHEMA dayu_platform TO PUBLIC;",
])
def test_original_real_I_acl_never_expands(real_i: RealIState, source: bytes) -> None:
    """参数为真实I及要求放宽原对象的DCL；返回无；原I表/schema权限被改变或根回滚不全时抛断言。"""
    original = _snapshot(real_i)
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        acl.execute_verified_acl(connection, witness, original, source, original)
    assert isinstance(refused.value.orig, PgError)
    assert refused.value.orig.sqlstate == "42501" and refused.value.orig.diag.message_primary == "Q60_ACL_PROTECTED_OBJECT_CHANGE"
    assert _snapshot(real_i) == original


def test_existing_protected_explicit_acl_noop_is_verified_without_relaxing_guard(real_i: RealIState) -> None:
    """参数为真实I；返回无；原schema已存在的显式owner权限无法精确no-op或原I目录变化时抛断言。"""
    original = _snapshot(real_i)
    with real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        owner: JsonValue = connection.exec_driver_sql("SELECT pg_catalog.pg_get_userbyid(nspowner)::text FROM pg_catalog.pg_namespace WHERE nspname='dayu_platform'").scalar_one()
        assert isinstance(owner, str)
        source = f"GRANT USAGE ON SCHEMA dayu_platform TO {owner};".encode()
        receipt = acl.execute_verified_acl(connection, witness, original, source, original)
        assert receipt["result"] == "pass" and receipt["catalog"] == original
        connection.rollback()
    assert _snapshot(real_i) == original


@pytest.mark.parametrize(("source", "wrong"), [
    (b"GRANT SELECT ON TABLE q60_acl_work.a TO dayu_platform_app;", b"GRANT INSERT ON TABLE q60_acl_work.a TO dayu_platform_app;"),
    (b"GRANT SELECT ON TABLE q60_acl_work.a TO dayu_platform_app;", b"GRANT SELECT ON TABLE q60_acl_work.b TO dayu_platform_app;"),
    (b"GRANT SELECT ON TABLE q60_acl_work.a TO dayu_platform_app;", b"GRANT SELECT ON TABLE q60_acl_work.a TO dayu_platform_audit;"),
    (b"GRANT SELECT ON TABLE q60_acl_work.a TO dayu_platform_app;", b"GRANT SELECT ON TABLE q60_acl_work.a TO dayu_platform_app WITH GRANT OPTION;"),
    (b"GRANT SELECT(first) ON TABLE q60_acl_work.a TO dayu_platform_app;", b"GRANT SELECT(second) ON TABLE q60_acl_work.a TO dayu_platform_app;"),
    (b"GRANT EXECUTE ON FUNCTION q60_acl_work.f(integer) TO dayu_platform_app;", b"GRANT EXECUTE ON FUNCTION q60_acl_work.g(integer) TO dayu_platform_app;"),
    (b"GRANT USAGE ON SCHEMA q60_acl_work TO dayu_platform_app;", b"GRANT CREATE ON SCHEMA q60_acl_work TO dayu_platform_app;"),
    (b"GRANT USAGE ON TYPE q60_acl_work.kind TO dayu_platform_app;", b"GRANT USAGE ON TYPE q60_acl_work.other_kind TO dayu_platform_app;"),
    (b"GRANT SELECT ON TABLE q60_acl_work.a TO dayu_platform_app;", b"GRANT SELECT ON TABLE q60_acl_work.a TO dayu_platform_app; CREATE TABLE q60_acl_work.extra(id integer);"),
    (b"GRANT SELECT ON TABLE q60_acl_work.a TO dayu_platform_app;", b"GRANT SELECT ON TABLE q60_acl_work.a TO dayu_platform_app; CREATE ROLE q60_acl_unexpected;"),
    (b"GRANT SELECT ON TABLE q60_acl_work.a TO dayu_platform_app;", b"GRANT SELECT ON TABLE q60_acl_work.a TO dayu_platform_app; ALTER TABLE q60_acl_work.a OWNER TO dayu_platform_app;"),
    (b"GRANT SELECT ON TABLE q60_acl_work.a TO dayu_platform_app;", b"GRANT SELECT ON TABLE q60_acl_work.a TO dayu_platform_app; GRANT SELECT(second) ON TABLE q60_acl_work.a TO dayu_platform_audit;"),
    (b"GRANT SELECT ON TABLE q60_acl_work.a TO dayu_platform_app;", b"GRANT SELECT ON TABLE q60_acl_work.a TO dayu_platform_app; ALTER FUNCTION q60_acl_work.f(integer) COST 123;"),
])
def test_wrong_executed_dcl_cannot_pass_original_source(real_i: RealIState, source: bytes, wrong: bytes) -> None:
    """参数为真实I、正确原文及驱动负例；返回无；错误角色/目标/列/权限/option通过或根回滚不全抛断言。"""
    original = _snapshot(real_i)
    tap = DclSubstitution(source.decode(), wrong.decode())
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        protected = tableguard.capture_table_catalog(connection, witness)
        _sql(connection, _PREPARE)
        before = tableguard.capture_table_catalog(connection, witness)
        event.listen(connection, "before_cursor_execute", tap, retval=True)
        try:
            acl.execute_verified_acl(connection, witness, before, source, protected)
        finally:
            event.remove(connection, "before_cursor_execute", tap)
    assert tap.calls == 1
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
    assert _snapshot(real_i) == original


@pytest.mark.parametrize(("source", "state"), [
    (b"GRANT SELECT ON TABLE q60_acl_work.absent TO dayu_platform_app;", "42704"),
    (b"GRANT SELECT ON TABLE q60_acl_work.a TO q60_acl_absent;", "42704"),
    (b"GRANT SELECT(absent) ON TABLE q60_acl_work.a TO dayu_platform_app;", "42703"),
    (b"REVOKE ALL ON ALL FUNCTIONS IN SCHEMA q60_acl_work FROM PUBLIC;", "0A000"),
    (b"REVOKE SELECT ON TABLE q60_acl_work.a FROM dayu_platform_app CASCADE;", "0A000"),
    (b"ALTER DEFAULT PRIVILEGES GRANT SELECT ON TABLES TO dayu_platform_app;", "0A000"),
    (b"GRANT EXECUTE ON FUNCTION q60_acl_work.f(integer) TO PUBLIC WITH GRANT OPTION;", "0A000"),
], ids=("target", "role", "column", "wildcard", "cascade", "default_acl", "public_option"))
def test_missing_prerequisites_and_unsupported_never_execute(real_i: RealIState, source: bytes, state: str) -> None:
    """参数为真实I、缺依赖/未支持源及诊断；返回无；先执行后拒绝或静默跳过时抛断言。"""
    original = _snapshot(real_i)
    tap = DclSubstitution(source.decode(), source.decode())
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        protected = tableguard.capture_table_catalog(connection, witness)
        _sql(connection, _PREPARE)
        before = tableguard.capture_table_catalog(connection, witness)
        event.listen(connection, "before_cursor_execute", tap, retval=True)
        try:
            acl.execute_verified_acl(connection, witness, before, source, protected)
        finally:
            event.remove(connection, "before_cursor_execute", tap)
    assert tap.calls == 0
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == state
    assert _snapshot(real_i) == original


def test_static_2037_source_coverage_is_not_runtime_acceptance() -> None:
    """参数无；返回无；已解析2037源有漏支持、wildcard消失或静态解析被冒充执行时抛断言。"""
    raw = (_ROOT / _PROOF).read_bytes()
    assert sha256(raw).hexdigest() == _PROOF_SHA
    proof: JsonValue = json.loads(raw)
    assert isinstance(proof, dict)
    entries = guard_records(proof, "entries")
    assert len(entries) == 2062
    resolved = unsupported = supported = 0
    for entry in entries:
        source = entry["sql_text"]
        assert isinstance(source, str)
        assert sha256(source.encode()).hexdigest() == entry["original_acl_source_sha256"]
        if entry["resolved_acl"] is True:
            specification = acl.validate_acl_source(source.encode())
            assert parser._semantic(specification) == entry["parsed"]
            resolved += 1
            supported += 1
        elif isinstance(entry["parsed"], dict) and entry["parsed"]["object_type"] == "function_wildcard":
            with pytest.raises(ValueError, match="Q60_ACL_WILDCARD_OR_CASCADE_UNSUPPORTED"):
                acl.validate_acl_source(source.encode())
            unsupported += 1
        else:
            acl.validate_acl_source(source.encode())
            supported += 1
    assert resolved == 2037 and unsupported == 2 and supported == 2060


@pytest.mark.parametrize(("mode", "original_case", "diagnostic"), [
    ("preflight", "test_explicitly_protected_objects_are_denied_before_dcl[table]", "assert 1 == 0"),
    ("transition", "test_wrong_executed_dcl_cannot_pass_original_source", "DID NOT RAISE"),
    ("public_option", "test_missing_prerequisites_and_unsupported_never_execute[public_option]", "assert 1 == 0"),
    ("protected_projection", "test_prior_protected_surface_change_is_rejected_before_dcl[acl]", "assert 1 == 0"),
])
def test_ast_mutants_make_original_real_pg_cases_fail(mode: str, original_case: str, diagnostic: str) -> None:
    """参数为真实AST删除模式、原pytest用例及失败证据；返回无；子进程未启动独占原I、原case未非零失败或改磁盘时抛断言。"""
    module = _ROOT / "utils/q60_acl_post_create.py"
    before = module.read_bytes()
    node_id = "tests/integration/investment/test_b0_q60_acl_post_create.py::" + original_case
    completed = subprocess.run([sys.executable, "-c", _MUTANT_SCRIPT, mode, node_id], cwd=_ROOT,
        capture_output=True, text=True, timeout=_MUTANT_TIMEOUT_SECONDS, check=False)
    assert module.read_bytes() == before
    assert completed.returncode == 1, completed.stdout[-6000:] + completed.stderr[-2000:]
    assert "REAL_I_CLEAN" in completed.stdout
    assert diagnostic in completed.stdout, completed.stdout[-6000:]
    assert "FAILED" in completed.stdout and original_case.split("[")[0] in completed.stdout
    evidence = [line.strip() for line in completed.stdout.splitlines() if diagnostic in line]
    print(f"Q60_ACL_AST_MUTANT mode={mode} original_case={original_case} child_exit={completed.returncode} source_unchanged=true")
    for line in evidence:
        print("Q60_ACL_AST_MUTANT_EVIDENCE " + line)
