"""真实 I 上验证原 Q60 前驱次序、原生缺边、整根回滚及删除核心断言的敏感性。"""

from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from time import monotonic, sleep

from psycopg import Error as PgError
import pytest
from sqlalchemy import Connection
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import (
    MigrationLockWitness, acquire_migration_lock, assert_migration_lock,
)
from tests.integration.investment.test_b0_q60_real_i_frontier import RealIState, real_i as real_i
from utils import q60_creation_policy_baseline as previous
from utils import check_q60_creation_policy as policy
from utils import check_q60_install_order as order
from utils import q60_order_runtime as runtime
from utils import q60_table_post_create as tables
from utils.run_q60_creation_slice import _source

pytestmark = pytest.mark.integration
_ROOT = Path(__file__).resolve().parents[3]
_FRONTIER = "external:original-0010-real-I-and-M3-0009"
_CREATOR = "a015:p0004"
_CONSUMER = "a015:p0103"
_TABLE = "dayu_platform.quant_artifacts"
_CONSTRAINT = "ck_q02_artifact_content_sha256"
_OLD_POLICY_SHA = "b0fab53cc7404a0fda62d6237fa9aa45a23354679a64a5c3b55136450f6248a9"
_QUIESCE_SECONDS = 30.0
_POLL_SECONDS = 0.1
_MUTANT_TIMEOUT_SECONDS = 180
_MUTATION_CHILD = r'''
"""仅删除运行时真实核心前驱调用，再执行原真实 PG 负例；不写回源码。"""
import ast
from pathlib import Path
import sys
from types import ModuleType
import pytest
import utils

path = Path("utils/q60_order_runtime.py").resolve()
tree = ast.parse(path.read_bytes(), filename=str(path))
function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "execute_ordered_step")
body = next(node for node in function.body if isinstance(node, ast.Try))
calls = [node for node in body.body if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call)
         and isinstance(node.value.func, ast.Name) and node.value.func.id == "assert_completed_predecessors"]
assert len(calls) == 1, "must delete exactly the real predecessor call"
body.body = [node for node in body.body if node is not calls[0]]
ast.fix_missing_locations(tree)
mutant = ModuleType("utils.q60_order_runtime")
mutant.__file__ = str(path)
mutant.__package__ = "utils"
sys.modules[mutant.__name__] = mutant
utils.q60_order_runtime = mutant
exec(compile(tree, str(path) + "::memory_AST_mutant", "exec"), mutant.__dict__)
raise SystemExit(pytest.main([
    "tests/integration/investment/test_b0_q60_order_runtime.py::test_physical_object_without_completed_predecessor_is_denied",
    "-q", "-s", "--tb=short", "--maxfail=1", "--no-cov", "-p", "no:cacheprovider", "--timeout=90",
]))
'''


@pytest.fixture(scope="module", autouse=True)
def _quiet_exclusive_cluster(real_i: RealIState) -> None:
    """只暂停本模块独占且最终销毁的集群维护，保留全部物理目录字段比对。

    Args:
        real_i: 原协议真实安装的独占临时集群，不是生产或共享库。
    Returns:
        无；等待 autovacuum 关闭且 worker 已退出。
    Raises:
        TimeoutError: 独占维护未及时停止。
        DBAPIError: 配置或查询失败。
    """
    with real_i.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.exec_driver_sql("ALTER SYSTEM SET autovacuum = 'off'")
        assert connection.exec_driver_sql("SELECT pg_catalog.pg_reload_conf()").scalar_one() is True
        deadline = monotonic() + _QUIESCE_SECONDS
        while connection.exec_driver_sql("""SELECT pg_catalog.current_setting('autovacuum')='off'
            AND NOT EXISTS(SELECT FROM pg_catalog.pg_stat_activity WHERE backend_type='autovacuum worker')""").scalar_one() is not True:
            if monotonic() >= deadline:
                raise TimeoutError("Q60_ORDER_EXCLUSIVE_AUTOVACUUM_NOT_QUIET")
            sleep(_POLL_SECONDS)


@lru_cache(maxsize=1)
def _policy_steps() -> tuple[dict[str, JsonValue], ...]:
    """读取独立固定的 v1 并应用纯静态侧片转换，不从实际对象反向签发期望。

    Args:
        无。
    Returns:
        原步骤身份、原 selector、原摘要和原 requires 的 v2 测试输入。
    Raises:
        ValueError: 旧策略原件或步骤形状漂移。
        OSError: 原件无法读取。
    """
    original = previous._pinned_document(_ROOT, previous._POLICY, _OLD_POLICY_SHA)
    return tuple(policy._derive_step(step, index) for index, step in enumerate(order.rows(original, "steps")))


def _step(identity: str) -> dict[str, JsonValue]:
    """取得可独立变异的固定步骤，不修改缓存或磁盘清单。

    Args:
        identity: 原安装步骤身份。
    Returns:
        该步骤的深副本。
    Raises:
        StopIteration: 固定清单没有该步骤。
    """
    return deepcopy(next(step for step in _policy_steps() if step["id"] == identity))


def _snapshot(state: RealIState) -> bytes:
    """读取完整目录、全部依赖、TOAST、头和真实历史，绝不删维护字段。

    Args:
        state: 独占真实 I。
    Returns:
        经原锁与严格 M3 准入读取的规范完整目录字节。
    Raises:
        PlatformMigrationAdmissionError: 原身份或目录失配。
        DBAPIError: 读取失败。
    """
    with state.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        return canonical_json_bytes(tables.capture_table_catalog(connection, witness))


def _assert_original(state: RealIState, before: bytes, anchor: bytes) -> None:
    """核对失败后全部原目录字节及真实 anchor 原件仍未改变。

    Args:
        state: 独占真实 I。
        before: 全字段原目录字节。
        anchor: 原 anchor 字节。
    Returns:
        无。
    Raises:
        AssertionError: 任何目录、头、历史、ACL或 anchor 漂移。
    """
    assert _snapshot(state) == before
    assert state.anchor.read_bytes() == anchor


def _execute_and_verify(connection: Connection, witness: MigrationLockWitness, source: bytes) -> None:
    """测试中执行原文一次并实际 OID 读回；只证明顺序守卫，不冒充完整创建验收 handler。

    Args:
        connection: 实际执行连接。
        witness: 该根原锁见证。
        source: 固定原表或 CHECK 语句。
    Returns:
        无；确认该原件实际产生的对象存在。
    Raises:
        AssertionError: 实物缺失或不支持此测试原件。
        DBAPIError: 实际目录读取失败。
    """
    assert_migration_lock(connection, witness)
    connection.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
    assert connection.exec_driver_sql("SELECT pg_catalog.to_regclass(%s)::oid::bigint", (_TABLE,)).scalar_one() is not None
    if order.tokens(source)[:2] == ("alter", "table"):
        assert connection.exec_driver_sql("""SELECT count(*) FROM pg_catalog.pg_constraint
            WHERE conrelid=pg_catalog.to_regclass(%s) AND conname=%s""", (_TABLE, _CONSTRAINT)).scalar_one() == 1
    else:
        assert order.tokens(source)[:2] == ("create", "table")


def test_removed_requires_edge_and_legal_topology_still_hits_native_missing_relation(real_i: RealIState) -> None:
    """删除原边并合法提前消费者，证明图合法不等于真实执行依赖完整。

    Args:
        real_i: 独占原 0010/I 和 M3。
    Returns:
        无；真实 42P01 被规范为缺边，原消息与根回滚均有证据。
    Raises:
        AssertionError: 拓扑不合法、未产生原生缺关系或未完整回滚。
    """
    original, anchor = _snapshot(real_i), real_i.anchor.read_bytes()
    base = previous._pinned_document(_ROOT, previous._BASE, previous._BASE_SHA)
    steps = order.rows(base, "steps")
    consumer = next(step for step in steps if step["id"] == _CONSUMER)
    consumer["requires"] = [item for item in previous._strings(consumer["requires"]) if item != _CREATOR]
    steps.remove(consumer)
    steps.insert(1, consumer)
    base["steps"] = [step for step in steps]
    # 这里只证明故障注入图合法，绝不把该变异图当作发行策略的独立真源。
    order.validate_order(order.render_order(base).encode(), base)
    step = _step(_CONSUMER)
    step["requires"] = consumer["requires"]
    completed = {_FRONTIER}
    with real_i.engine.connect() as connection:
        with pytest.raises(runtime.Q60OrderEdgeMissing) as refused, connection.begin():
            witness = acquire_migration_lock(connection)
            require_human_session_schema(connection, witness)
            connection.exec_driver_sql("CREATE TABLE dayu_platform.q60_order_rollback_probe(id integer)")
            runtime.execute_ordered_step(connection, witness, step, _source(_ROOT, step), completed, _execute_and_verify)
        assert not connection.in_transaction()
    error = refused.value
    assert error.sqlstate == "42P01" and error.identity == _TABLE
    assert str(error) == "Q60_ORDER_EDGE_MISSING:" + _TABLE
    assert error.native_message == 'relation "dayu_platform.quant_artifacts" does not exist'
    assert isinstance(error.__cause__, DBAPIError) and isinstance(error.__cause__.orig, PgError)
    assert error.__cause__.orig.sqlstate == error.sqlstate
    assert error.__cause__.orig.diag.message_primary == error.native_message
    assert not completed
    _assert_original(real_i, original, anchor)
    print("Q60_ORDER_NATIVE_EDGE: removed requires; legal consumer-first topology; native42P01 preserved; full root rollback")


def test_physical_object_without_completed_predecessor_is_denied(real_i: RealIState) -> None:
    """原表真实存在却未登记完成，必须在消费者 SQL 前以缺前驱拒绝。

    Args:
        real_i: 独占真实 I。
    Returns:
        无；真实 55000 指明缺失 creator，整根恢复原字节。
    Raises:
        AssertionError: 用物理存在替代 completed、执行消费者或回滚不全。
    """
    original, anchor = _snapshot(real_i), real_i.anchor.read_bytes()
    creator, consumer = _step(_CREATOR), _step(_CONSUMER)
    completed = {_FRONTIER}
    with real_i.engine.connect() as connection:
        with pytest.raises(DBAPIError) as refused, connection.begin():
            witness = acquire_migration_lock(connection)
            require_human_session_schema(connection, witness)
            connection.exec_driver_sql(_source(_ROOT, creator).decode(), execution_options={"no_parameters": True})
            assert connection.exec_driver_sql("SELECT pg_catalog.to_regclass(%s)", (_TABLE,)).scalar_one() is not None
            assert _CREATOR not in completed
            runtime.execute_ordered_step(connection, witness, consumer, _source(_ROOT, consumer), completed, _execute_and_verify)
        assert not connection.in_transaction()
    assert isinstance(refused.value.orig, PgError)
    assert refused.value.orig.sqlstate == "55000"
    assert refused.value.orig.diag.message_primary == "Q60_ORDER_PREDECESSOR_NOT_EXECUTED:" + _CREATOR
    assert not completed
    _assert_original(real_i, original, anchor)
    print("Q60_ORDER_COMPLETED_GUARD: object exists but creator not completed; native55000; zero residual objects")


def test_success_registers_only_after_actual_sql_and_postcheck(real_i: RealIState) -> None:
    """按原边执行表与 CHECK 正控制，完成登记必须来自实际 SQL 和验后读回。

    Args:
        real_i: 独占真实 I。
    Returns:
        无；测试结束主动整根回滚，不签发安装结果。
    Raises:
        AssertionError: 原边、对象读回、完成集合或回滚不符。
    """
    original, anchor = _snapshot(real_i), real_i.anchor.read_bytes()
    completed = {_FRONTIER}
    with real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        for identity in (_CREATOR, _CONSUMER):
            step = _step(identity)
            runtime.execute_ordered_step(connection, witness, step, _source(_ROOT, step), completed, _execute_and_verify)
            assert identity in completed
        assert completed == {_FRONTIER, _CREATOR, _CONSUMER}
        connection.rollback()
    _assert_original(real_i, original, anchor)


@pytest.mark.parametrize(("source", "sqlstate", "missing"), (
    (b"CREATE TABLE dayu_platform.q60_order_type_probe(value dayu_platform.q60_order_missing_type);", "42704", "dayu_platform.q60_order_missing_type"),
    (b"CREATE VIEW dayu_platform.q60_order_call_probe AS SELECT dayu_platform.q60_order_missing_function();", "42883", "dayu_platform.q60_order_missing_function()"),
))
def test_other_native_undefined_states_keep_original_diagnostic(real_i: RealIState, source: bytes, sqlstate: str, missing: str) -> None:
    """参数为真实 I、故障原文及原生码/身份；返回无；归一丢码、丢消息或根未回滚时抛断言。"""
    original, anchor = _snapshot(real_i), real_i.anchor.read_bytes()
    step: dict[str, JsonValue] = {
        "id": "probe:undefined", "object": "probe:consumer", "requires": [_FRONTIER],
        "static_unresolved": [], "source_reference": {"sha256": sha256(source).hexdigest()},
    }
    completed = {_FRONTIER}
    with pytest.raises(runtime.Q60OrderEdgeMissing) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        runtime.execute_ordered_step(connection, witness, step, source, completed, _execute_and_verify)
    assert refused.value.sqlstate == sqlstate and refused.value.identity == missing
    assert isinstance(refused.value.__cause__, DBAPIError)
    native = refused.value.__cause__.orig
    assert isinstance(native, PgError) and native.diag.message_primary == refused.value.native_message
    assert not completed
    _assert_original(real_i, original, anchor)


def test_ast_deleting_real_guard_makes_original_pg_case_fail() -> None:
    """删除真实生产核心调用后，原物理存在负例必须 childexit1，而不是替换测试断言。

    Args:
        无；子进程独立建立自己的 real_i。
    Returns:
        无；不改磁盘源码，子进程失败正是本 mutation 测试通过的条件。
    Raises:
        AssertionError: 删除数量不为一、原例未失败、未真实起库或磁盘源码改变。
        subprocess.TimeoutExpired: 独立测试超过限时。
    """
    module = _ROOT / "utils/q60_order_runtime.py"
    original = module.read_bytes()
    result = subprocess.run([sys.executable, "-B", "-c", _MUTATION_CHILD], cwd=_ROOT,
        capture_output=True, text=True, timeout=_MUTANT_TIMEOUT_SECONDS, check=False)
    assert module.read_bytes() == original
    assert result.returncode == 1, result.stdout[-6000:] + result.stderr[-2000:]
    assert "REAL_I_CLEAN" in result.stdout
    assert "DID NOT RAISE" in result.stdout, result.stdout[-6000:]
    assert "test_physical_object_without_completed_predecessor_is_denied" in result.stdout
    print("Q60_ORDER_AST_MUTATION: deleted assert_completed_predecessors call=1; childexit1; original PG case DID NOT RAISE; disk unchanged")
