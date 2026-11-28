"""原 real-I 上固定 p1363 的独立 PG 原生 CHECK 证明及反例；变异针对完整原生树比较，全部根回滚。"""

from hashlib import sha256
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
import subprocess
import sys
import time

from psycopg import Error as PgError
import pytest
from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.test_b0_q60_post_create_policy import _source
from tests.integration.investment.test_b0_q60_real_i_frontier import RealIState, real_i as real_i
from utils import q60_constraint_post_create as constraints
from utils import q60_table_post_create as tables
from utils.q60_expression_columns import ExpressionColumn, read_expression_columns
from utils.q60_pg16_ast import array, record
from utils.q60_pg_expression import canonical_expression

pytestmark = pytest.mark.integration
_ROOT = Path(__file__).resolve().parents[3]
_TABLE_ID = "a015:p0061"
_TABLE_SHA = "c4ff8f2cd33ea2263c33e4f4bd35e8bd98d401113cb41f26e72669fcac3ebbde"
_CONSTRAINT_ID = "a015:p1363"
_CONSTRAINT_SHA = "6478ee89febe5758e182cec074cb578820fbee49c229c3e44cd9eb538a214e26"
_RELATION = "dayu_platform.assessment_calibration_metrics"
_COLUMN = "weighted_error_sum_ppm"
_EXACT_CAST = b"weighted_error_sum_ppm::pg_catalog.numeric(38,0)"
_WRONG_CAST = b"weighted_error_sum_ppm::pg_catalog.numeric(38,2)"
_MISMATCH = "Q60_CONSTRAINT_CHECK_EXPRESSION_MISMATCH:ck_calibration_value_exact"
_NUMERIC_PRECISION = 38
_TYPEMOD_PRECISION_SHIFT = 16
_VAR_HEADER_BYTES = 4
_QUIET_SECONDS = 30.0
_POLL_SECONDS = 0.1
_MUTANT_TIMEOUT_SECONDS = 180
_MUTANT_CASES = (
    "tests/integration/investment/test_b0_q60_identity_cast.py::test_numeric_38_2_cast_is_not_identity_in_either_comparison_direction[actual]",
    "tests/integration/investment/test_b0_q60_native_check.py::test_38_digit_wrong_constant_is_rejected_by_native_value",
)
_MUTANT_SCRIPT = '''
import ast
from pathlib import Path
import sys
import types
import pytest
import utils
import utils.q60_native_check as original

class NativeEqualityMutator(ast.NodeTransformer):
    """仅删除真实 native 完整树不等拒绝分支，不伪造目录、回执或 SQL 执行。"""

    def __init__(self) -> None:
        """参数无；初始化删除计数并返回无；无预期异常。"""
        self.removed = 0

    def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.AST:
        """参数为函数节点；返回只删除指定独立 if 的树；意外 else 或非唯一分支抛断言。"""
        if node.name != "_assert_native_equal":
            return node
        kept: list[ast.stmt] = []
        for statement in node.body:
            if (isinstance(statement, ast.If) and isinstance(statement.test, ast.Compare)
                and isinstance(statement.test.left, ast.Name) and statement.test.left.id == "expected"
                and len(statement.test.ops) == 1 and isinstance(statement.test.ops[0], ast.NotEq)
                and len(statement.test.comparators) == 1 and isinstance(statement.test.comparators[0], ast.Name)
                and statement.test.comparators[0].id == "actual"):
                assert not statement.orelse
                self.removed += 1
            else:
                kept.append(statement)
        node.body = kept
        return node

path = Path(original.__file__).resolve()
transformer = NativeEqualityMutator()
tree = transformer.visit(ast.parse(path.read_text(encoding="utf-8")))
assert isinstance(tree, ast.Module) and transformer.removed == 1
ast.fix_missing_locations(tree)
module = types.ModuleType(original.__name__)
module.__file__ = str(path)
module.__package__ = "utils"
sys.modules[module.__name__] = module
exec(compile(tree, str(path), "exec"), module.__dict__)
utils.q60_native_check = module
print("Q60_NATIVE_EQUALITY_MUTANT: removed exactly one native equality rejection if; disk source untouched", flush=True)
raise SystemExit(pytest.main(["-q", "-s", "-p", "no:cacheprovider", "--maxfail=1", sys.argv[1]]))
'''


@pytest.fixture(scope="module", autouse=True)
def _quiet_exclusive_cluster(real_i: RealIState) -> None:
    """参数为独占原协议 I；返回无；仅关闭此临时集群 autovacuum 并等零 worker，超时抛异常，不裁减目录字段。"""
    with real_i.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql("ALTER SYSTEM SET autovacuum='off'")
        assert conn.exec_driver_sql("SELECT pg_catalog.pg_reload_conf()").scalar_one() is True
        deadline = time.monotonic() + _QUIET_SECONDS
        while conn.exec_driver_sql("SELECT current_setting('autovacuum')='off' AND NOT EXISTS(SELECT FROM pg_catalog.pg_stat_activity WHERE backend_type='autovacuum worker')").scalar_one() is not True:
            if time.monotonic() >= deadline:
                raise TimeoutError("Q60_IDENTITY_CAST_CLUSTER_NOT_QUIET")
            time.sleep(_POLL_SECONDS)


def _snapshot(state: RealIState) -> dict[str, JsonValue]:
    """参数为原 real-I；返回严格准入/原锁下完整目录、全部 TOAST 及依赖；准入或读取失败传播异常。"""
    with state.engine.begin() as conn:
        witness = acquire_migration_lock(conn)
        require_human_session_schema(conn, witness)
        return tables.capture_table_catalog(conn, witness)


def _restored(state: RealIState, original: dict[str, JsonValue], anchor: bytes) -> None:
    """参数为独占 I 及初始目录/anchor；返回无；任意根目录、TOAST、依赖、权限、历史或 anchor 残留抛断言。"""
    assert _snapshot(state) == original
    assert state.anchor.read_bytes() == anchor
    print("Q60_IDENTITY_CAST_ROOT_RESTORE: full catalog/TOAST/dependencies/ACL/history/anchor PASS", flush=True)


@contextmanager
def _rollback_root(state: RealIState) -> Iterator[Connection]:
    """参数为独占I；产出必回滚原根连接；即使变异导致DID NOT RAISE也不提交，原异常传播。"""
    with state.engine.connect() as conn:
        transaction = conn.begin()
        try:
            yield conn
        finally:
            if transaction.is_active:
                transaction.rollback()


def _sources() -> tuple[bytes, bytes]:
    """参数无；返回复核原清单、完整源及 selector 后的两份原字节；任意来源/pin 漂移抛断言。"""
    table, table_sha, _ = _source(_TABLE_ID)
    constraint, constraint_sha, _ = _source(_CONSTRAINT_ID)
    assert table_sha == _TABLE_SHA == sha256(table).hexdigest()
    assert constraint_sha == _CONSTRAINT_SHA == sha256(constraint).hexdigest()
    assert constraint.count(_EXACT_CAST) == 1
    return table, constraint


def _actual_columns(conn: Connection) -> dict[str, ExpressionColumn]:
    """参数为已建原表的同根连接；返回实际列证据并核 weighted 的完整五字段；OID、typmod 或反解不精确抛断言。"""
    relation: JsonValue = conn.exec_driver_sql("SELECT pg_catalog.to_regclass(%s)::oid::bigint", (_RELATION,)).scalar_one()
    numeric_oid: JsonValue = conn.exec_driver_sql("SELECT 'pg_catalog.numeric'::regtype::oid::bigint").scalar_one()
    assert type(relation) is int and type(numeric_oid) is int
    columns = read_expression_columns(conn, relation)
    expected = ExpressionColumn(numeric_oid, (_NUMERIC_PRECISION << _TYPEMOD_PRECISION_SHIFT) + _VAR_HEADER_BYTES,
                                "pg_catalog", "numeric", "numeric(38,0)")
    assert columns[_COLUMN] == expected
    assert columns[_COLUMN].type_modifier == 2490372
    return columns


def test_original_p1363_uses_exact_actual_numeric_column_metadata(real_i: RealIState) -> None:
    """参数为原 real-I；返回无；原表/约束误拒、实际 numeric(38,0) 元数据不精确或完整根恢复失败抛异常。"""
    table, source = _sources()
    original, anchor = _snapshot(real_i), real_i.anchor.read_bytes()
    try:
        with _rollback_root(real_i) as conn:
            witness = acquire_migration_lock(conn)
            require_human_session_schema(conn, witness)
            conn.exec_driver_sql("SET LOCAL search_path=pg_catalog,pg_temp")
            protected = tables.capture_table_catalog(conn, witness)
            conn.exec_driver_sql(table.decode(), execution_options={"no_parameters": True})
            columns = _actual_columns(conn)
            before = tables.capture_table_catalog(conn, witness)
            constraints.preflight_created_constraint(conn, witness, before, source, protected=protected)
            conn.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
            receipt = constraints.verify_created_constraint(conn, witness, before, source, protected=protected)
            assert receipt["validation_status"] == "ran" and receipt["result"] == "pass"
            assert receipt["source_semantics_match"] is receipt["exact_object_delta"] is True
            expression = record(receipt["check_expression"])
            assert expression["format"] == "Q60_NATIVE_CHECK_EVIDENCE_V1"
            assert expression["source_structure"] == expression["actual_structure"]
            probe = record(expression["witness"])
            assert probe["dropped"] is probe["catalog_restored"] is True
            column_types = [record(value) for value in array(expression["column_types"])]
            weighted = columns[_COLUMN]
            assert len(column_types) == len(columns)
            assert [value for value in column_types if value["column"] == _COLUMN] == [{
                "column": _COLUMN, "atttypid": weighted.type_oid, "atttypmod": weighted.type_modifier,
                "type_schema": "pg_catalog", "type_name": "numeric", "formatted_type": "numeric(38,0)"}]
            print("Q60_IDENTITY_CAST_ORIGINAL: a015:p0061 + a015:p1363 actual OID/typmod=2490372/numeric(38,0) PASS", flush=True)
            conn.rollback()
    finally:
        _restored(real_i, original, anchor)


@pytest.mark.parametrize("wrong_side", ("source", "actual"))
def test_numeric_38_2_cast_is_not_identity_in_either_comparison_direction(real_i: RealIState, wrong_side: str) -> None:
    """参数为原 I 及错源/错实建方向；返回无；实际 numeric(38,0) 却放过 numeric(38,2)、非55000或根残留抛断言。"""
    table, source = _sources()
    wrong = source.replace(_EXACT_CAST, _WRONG_CAST)
    assert wrong != source
    executed, expected = (source, wrong) if wrong_side == "source" else (wrong, source)
    original, anchor = _snapshot(real_i), real_i.anchor.read_bytes()
    try:
        with pytest.raises(DBAPIError) as refused, _rollback_root(real_i) as conn:
            witness = acquire_migration_lock(conn)
            require_human_session_schema(conn, witness)
            conn.exec_driver_sql("SET LOCAL search_path=pg_catalog,pg_temp")
            protected = tables.capture_table_catalog(conn, witness)
            conn.exec_driver_sql(table.decode(), execution_options={"no_parameters": True})
            columns = _actual_columns(conn)
            assert canonical_expression(_EXACT_CAST.decode(), columns) != canonical_expression(_WRONG_CAST.decode(), columns)
            before = tables.capture_table_catalog(conn, witness)
            constraints.preflight_created_constraint(conn, witness, before, expected, protected=protected)
            conn.exec_driver_sql(executed.decode(), execution_options={"no_parameters": True})
            constraints.verify_created_constraint(conn, witness, before, expected, protected=protected)
        assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
        assert refused.value.orig.diag.message_primary == _MISMATCH
        print(f"Q60_IDENTITY_CAST_TYPMOD_REJECTED: wrong_{wrong_side}; 55000 {_MISMATCH}", flush=True)
    finally:
        _restored(real_i, original, anchor)


@pytest.mark.parametrize("with_typmod", (True, False))
def test_noncolumn_arithmetic_cast_cannot_fold_into_wrong_actual_without_cast(real_i: RealIState, with_typmod: bool) -> None:
    """参数为原 I 与是否保留typmod；返回无；有typmod错实建须拒绝，无typmod由独立PG树证明等价；错误判定或根残留抛断言。"""
    table, source = _sources()
    argument = b"(weighted_error_sum_ppm + 0)"
    converted = argument + (b"::pg_catalog.numeric(38,0)" if with_typmod else b"::pg_catalog.numeric")
    expected, executed = source.replace(_EXACT_CAST, converted), source.replace(_EXACT_CAST, argument)
    assert expected != executed and source != expected and source != executed
    original, anchor = _snapshot(real_i), real_i.anchor.read_bytes()
    try:
        with _rollback_root(real_i) as conn:
            witness = acquire_migration_lock(conn)
            require_human_session_schema(conn, witness)
            conn.exec_driver_sql("SET LOCAL search_path=pg_catalog,pg_temp")
            protected = tables.capture_table_catalog(conn, witness)
            conn.exec_driver_sql(table.decode(), execution_options={"no_parameters": True})
            columns = _actual_columns(conn)
            assert canonical_expression(converted.decode(), columns) != canonical_expression(argument.decode(), columns)
            before = tables.capture_table_catalog(conn, witness)
            constraints.preflight_created_constraint(conn, witness, before, expected, protected=protected)
            conn.exec_driver_sql(executed.decode(), execution_options={"no_parameters": True})
            if with_typmod:
                with pytest.raises(DBAPIError) as refused:
                    constraints.verify_created_constraint(conn, witness, before, expected, protected=protected)
                assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
                assert refused.value.orig.diag.message_primary == _MISMATCH
            else:
                receipt = constraints.verify_created_constraint(conn, witness, before, expected, protected=protected)
                expression = record(receipt["check_expression"])
                assert expression["source_structure"] == expression["actual_structure"]
                assert record(expression["witness"])["catalog_restored"] is True
                print("Q60_IDENTITY_CAST_NONCOLUMN_NATIVE_EQUIVALENT: typmod=False; old canonical differs but independent PG trees equal", flush=True)
            conn.rollback()
    finally:
        _restored(real_i, original, anchor)


def test_in_memory_identity_branch_deletion_makes_original_real_pg_case_fail() -> None:
    """参数无；返回无；内存删原生比较核心后原错typmod/38位常量case未以DID NOT RAISE失败、缺根恢复或磁盘SHA变化抛断言。"""
    paths = (_ROOT / "utils/q60_native_check.py", _ROOT / "utils/q60_pg_node_tree.py",
             _ROOT / "utils/q60_check_binding_catalog.py", _ROOT / "utils/q60_constraint_post_create.py", Path(__file__).resolve(),
             _ROOT / "tests/integration/investment/test_b0_q60_native_check.py")
    original = {path: sha256(path.read_bytes()).hexdigest() for path in paths}
    for node_id in _MUTANT_CASES:
        completed = subprocess.run([sys.executable, "-c", _MUTANT_SCRIPT, node_id], cwd=_ROOT,
            capture_output=True, text=True, timeout=_MUTANT_TIMEOUT_SECONDS, check=False)
        assert {path: sha256(path.read_bytes()).hexdigest() for path in paths} == original
        assert completed.returncode == 1, completed.stdout[-6000:] + completed.stderr[-2000:]
        assert "REAL_I_CLEAN" in completed.stdout and "removed exactly one native equality rejection if" in completed.stdout
        assert "FAILED" in completed.stdout and node_id.split("::")[1].split("[")[0] in completed.stdout
        assert "DID NOT RAISE" in completed.stdout, completed.stdout[-6000:]
        assert "_ROOT_RESTORE:" in completed.stdout
        print(f"Q60_NATIVE_EQUALITY_AST_MUTANT: {node_id}; child_exit=1; DID NOT RAISE; disk SHA unchanged; complete root restore PASS", flush=True)
