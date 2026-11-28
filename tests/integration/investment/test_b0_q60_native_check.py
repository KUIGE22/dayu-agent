"""独占原 real-I 上验证独立 PG CHECK 见证、绑定前检与失败全根恢复；不签发正式安装回执。"""

from dataclasses import dataclass, field
from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
import time

from psycopg import Error as PgError
import pytest
from sqlalchemy import Connection, event
from sqlalchemy.engine import ExecutionContext
from sqlalchemy.engine.interfaces import DBAPICursor
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, acquire_migration_lock
from tests.integration.investment.test_b0_q60_post_create_policy import _source
from tests.integration.investment.test_b0_q60_real_i_frontier import RealIState, real_i as real_i
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters
from utils import q60_check_binding_catalog as bindings
from utils import q60_constraint_post_create as constraints
from utils import q60_native_check as native
from utils import q60_table_post_create as tables
from utils.q60_pg16_ast import record

pytestmark = pytest.mark.integration
_METRICS = "dayu_platform.assessment_calibration_metrics"
_PINS = {
    "a015:p0061": "c4ff8f2cd33ea2263c33e4f4bd35e8bd98d401113cb41f26e72669fcac3ebbde",
    "a015:p0070": "1e55f2d923ff12cd848e7639e91cfaa66f62b06645ad4dc913677661a569830e",
    "a015:p1607": "10df662386f68a4e6ad881f3b8c84d4fd114f1fb4ea5c300fe973c6f57fe5322",
}
_N98 = "99999999999999999999999999999999999998"
_N99 = "99999999999999999999999999999999999999"
_PROBE_PREFIX = "_q60_native_expected_"
_QUIET_SECONDS = 30.0
_POLL_SECONDS = 0.1
_ORIGINAL_CREATE = native._create_expected_constraint
_ORIGINAL_DROP = native._drop_expected_constraint
_CANARY_TABLE = "dayu_platform.q60_native_canary"


@pytest.fixture(scope="module", autouse=True)
def _quiet_exclusive_cluster(real_i: RealIState) -> None:
    """参数为独占真实I；返回无；仅暂停自身临时集群autovacuum并等零worker，超时抛异常，不删任何快照字段。"""
    with real_i.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql("ALTER SYSTEM SET autovacuum='off'")
        assert conn.exec_driver_sql("SELECT pg_catalog.pg_reload_conf()").scalar_one() is True
        deadline = time.monotonic() + _QUIET_SECONDS
        while conn.exec_driver_sql("SELECT current_setting('autovacuum')='off' AND NOT EXISTS(SELECT FROM pg_catalog.pg_stat_activity WHERE backend_type='autovacuum worker')").scalar_one() is not True:
            if time.monotonic() >= deadline:
                raise TimeoutError("Q60_NATIVE_TEST_CLUSTER_NOT_QUIET")
            time.sleep(_POLL_SECONDS)


def _snapshot(state: RealIState) -> dict[str, JsonValue]:
    """参数为原real-I；返回原锁/严格M3下含core摘要、解析环境和全部TOAST的完整目录；准入或查询失败传播。"""
    with state.engine.begin() as conn:
        witness = acquire_migration_lock(conn)
        require_human_session_schema(conn, witness)
        return tables.capture_table_catalog(conn, witness)


def _restored(state: RealIState, original: dict[str, JsonValue], anchor: bytes) -> None:
    """参数为真实I及原根目录/anchor；返回无；任何对象、core摘要、GUC、TOAST、历史或anchor残留抛断言。"""
    assert _snapshot(state) == original
    assert state.anchor.read_bytes() == anchor
    print("Q60_NATIVE_CHECK_ROOT_RESTORE: full catalog/core/parse_env/TOAST/dependencies/history/anchor PASS", flush=True)


@contextmanager
def _rollback_root(state: RealIState) -> Iterator[Connection]:
    """参数为独占I；产出只会整根回滚的连接；原错误及变异DID NOT RAISE均原样传播，绝不提交负控制。"""
    with state.engine.connect() as conn:
        transaction = conn.begin()
        try:
            yield conn
        finally:
            if transaction.is_active:
                transaction.rollback()


def _pinned(identity: str) -> bytes:
    """参数为固定步骤键；返回重核base、完整源、selector及独立SHA后的原字节；任何漂移抛断言。"""
    source, digest, _ = _source(identity)
    assert digest == _PINS[identity] == sha256(source).hexdigest()
    return source


def _prepare_parent(conn: Connection, witness: MigrationLockWitness, table_id: str = "a015:p0061") -> dict[str, JsonValue]:
    """参数为原根/原锁及原表步骤；返回建表前真实原I保护像后原样建表；准入/固定DDL失败传播，不伪造保护面。"""
    require_human_session_schema(conn, witness)
    conn.exec_driver_sql("SET LOCAL search_path=pg_catalog,pg_temp")
    protected = tables.capture_table_catalog(conn, witness)
    conn.exec_driver_sql(_pinned(table_id).decode(), execution_options={"no_parameters": True})
    return protected


def _check(expression: str, name: str = "q60_native_numeric") -> bytes:
    """参数为明确的测试表达式及固定约束名；返回临时分析CHECK字节；无预期异常，不修改固定SQL。"""
    return f"ALTER TABLE {_METRICS} ADD CONSTRAINT {name} CHECK ({expression});".encode()


@dataclass(eq=False)
class SqlTrace:
    """记录真实驱动SQL并可在原拒绝DO发出前只读canary；不建SAVEPOINT、不替换SQL或生成回执。"""

    statements: list[str] = field(default_factory=list)
    observe_canary: bool = False
    canary_counts: list[int] = field(default_factory=list)

    def __call__(self, conn: Connection, cursor: DBAPICursor, statement: str, parameters: SqlParameters,
                 context: ExecutionContext, executemany: bool) -> None:
        """参数为真实驱动事件；返回无并记录语句；无预期异常。"""
        del cursor, parameters, context, executemany
        self.statements.append(statement)
        if self.observe_canary and statement.startswith("DO $q60_failure$"):
            count: JsonValue = conn.exec_driver_sql(f"SELECT pg_catalog.count(*) FROM {_CANARY_TABLE}").scalar_one()
            assert type(count) is int
            self.canary_counts.append(count)

    def probe_add_count(self) -> int:
        """参数无；返回实际见证ADD语句数；无预期异常，不把只读名称查询计为DDL。"""
        return sum(statement.startswith("ALTER TABLE ONLY ") and " ADD CONSTRAINT " in statement and _PROBE_PREFIX in statement for statement in self.statements)


def _execute(conn: Connection, witness: MigrationLockWitness, protected: dict[str, JsonValue], before: dict[str, JsonValue],
             source: bytes, actual: bytes | None = None) -> dict[str, JsonValue]:
    """参数为真实双前像、原件及可选错执行负控制；前检后执行实际DDL并返回原生验后；任何拒绝原码传播。"""
    constraints.preflight_created_constraint(conn, witness, before, source, protected=protected)
    conn.exec_driver_sql((source if actual is None else actual).decode(), execution_options={"no_parameters": True})
    return constraints.verify_created_constraint(conn, witness, before, source, protected=protected)


def _assert_refusal(error: DBAPIError, code: str, message: str) -> None:
    """参数为真实PG异常及精确预期诊断；返回无；SQLSTATE或诊断变化抛断言。"""
    assert isinstance(error.orig, PgError) and error.orig.sqlstate == code
    assert error.orig.diag.message_primary == message


def _preflight_refusal(conn: Connection, witness: MigrationLockWitness, protected: dict[str, JsonValue], before: dict[str, JsonValue],
                       source: bytes, message: str, trace: SqlTrace) -> None:
    """参数为真实原根/原锁/双前像/原件/诊断/记录；返回无；无SAVEPOINT地核原生拒绝与发拒绝前canary，随后必须全根回滚。"""
    event.listen(conn, "before_cursor_execute", trace)
    try:
        with pytest.raises(DBAPIError) as refused:
            _execute(conn, witness, protected, before, source)
    finally:
        event.remove(conn, "before_cursor_execute", trace)
    _assert_refusal(refused.value, "0A000", message)
    assert source.decode() not in trace.statements and trace.probe_add_count() == 0
    if trace.observe_canary:
        assert trace.canary_counts == [0]


def test_original_p1607_native_integer_width_and_witness_restoration(real_i: RealIState) -> None:
    """参数为原real-I；返回无；原p1607误拒、跨宽operator丢失、见证/目录/path不恢复或全根残留抛异常。"""
    original, anchor = _snapshot(real_i), real_i.anchor.read_bytes()
    source = _pinned("a015:p1607")
    trace = SqlTrace()
    try:
        with _rollback_root(real_i) as conn:
            witness = acquire_migration_lock(conn)
            protected = _prepare_parent(conn, witness, "a015:p0070")
            conn.exec_driver_sql('SET LOCAL search_path="pg_catalog",pg_temp')
            path: JsonValue = conn.exec_driver_sql("SHOW search_path").scalar_one()
            before = tables.capture_table_catalog(conn, witness)
            event.listen(conn, "before_cursor_execute", trace)
            try:
                receipt = _execute(conn, witness, protected, before, source)
            finally:
                event.remove(conn, "before_cursor_execute", trace)
            proof = record(receipt["check_expression"])
            assert proof["source_structure"] == proof["actual_structure"]
            assert "'-1'::integer" in str(proof["deparsed"])
            assert record(proof["witness"])["dropped"] is record(proof["witness"])["catalog_restored"] is True
            assert record(proof["actual_bindings"])["native_bindings_verified"] is True
            assert conn.exec_driver_sql("SHOW search_path").scalar_one() == path
            assert trace.statements.count(source.decode()) == 1 and trace.probe_add_count() == 1
            current = tables.capture_table_catalog(conn, witness)
            assert not any(_PROBE_PREFIX in str(row["conname"]) for row in _rows(current, "constraints"))
            conn.rollback()
    finally:
        _restored(real_i, original, anchor)


def _rows(snapshot: dict[str, JsonValue], key: str) -> list[dict[str, JsonValue]]:
    """参数为实际目录和集合键；返回行列表，null视为空；形状异常抛断言，不改目录。"""
    value = snapshot[key]
    if value is None:
        return []
    assert isinstance(value, list)
    return [record(row) for row in value]


def test_38_digit_wrong_constant_is_rejected_by_native_value(real_i: RealIState) -> None:
    """参数为原real-I；返回无；同绑定不同38位常量未真实55000拒绝或全根恢复失败抛断言，也是native比较变异原case。"""
    original, anchor = _snapshot(real_i), real_i.anchor.read_bytes()
    source, actual = _check("weighted_error_sum_ppm <= " + _N98), _check("weighted_error_sum_ppm <= " + _N99)
    try:
        with pytest.raises(DBAPIError) as refused, _rollback_root(real_i) as conn:
            witness = acquire_migration_lock(conn)
            protected = _prepare_parent(conn, witness)
            before = tables.capture_table_catalog(conn, witness)
            _execute(conn, witness, protected, before, source, actual)
        _assert_refusal(refused.value, "55000", "Q60_CONSTRAINT_CHECK_EXPRESSION_MISMATCH:q60_native_numeric")
    finally:
        _restored(real_i, original, anchor)


def test_legal_pg_rowcompare_is_unknown_and_fail_closed(real_i: RealIState) -> None:
    """参数为原real-I；返回无；真实PG合法ROWCOMPAREEXPR被native接纳或触发见证DDL时抛断言；直接实建仅负控制。"""
    original, anchor = _snapshot(real_i), real_i.anchor.read_bytes()
    source = _check("(denominator_count,numerator_count) > (0::bigint,0::bigint)", "q60_native_rowcompare")
    trace = SqlTrace()
    try:
        with pytest.raises(DBAPIError) as refused, _rollback_root(real_i) as conn:
            witness = acquire_migration_lock(conn)
            protected = _prepare_parent(conn, witness)
            before = tables.capture_table_catalog(conn, witness)
            conn.exec_driver_sql(source.decode(), execution_options={"no_parameters": True})
            node: JsonValue = conn.exec_driver_sql("SELECT conbin::text FROM pg_catalog.pg_constraint WHERE conname='q60_native_rowcompare'").scalar_one()
            assert isinstance(node, str) and "ROWCOMPAREEXPR" in node
            event.listen(conn, "before_cursor_execute", trace)
            try:
                constraints.verify_created_constraint(conn, witness, before, source, protected=protected)
            finally:
                event.remove(conn, "before_cursor_execute", trace)
        assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "0A000"
        assert "ROWCOMPAREEXPR" in str(refused.value.orig.diag.message_primary)
        assert trace.probe_add_count() == 0
    finally:
        _restored(real_i, original, anchor)


@pytest.mark.parametrize("mode", ("shadow_path", "noncore_function", "domain", "event_trigger"))
def test_unsafe_source_preflight_has_zero_actual_and_probe_ddl_and_canary(real_i: RealIState, mode: str) -> None:
    """参数为原real-I及越界输入；返回无；路径/UDF/domain/event未前拒、实际或probeDDL非零、canary非零或根残留抛断言。"""
    original, anchor = _snapshot(real_i), real_i.anchor.read_bytes()
    trace = SqlTrace(observe_canary=True)
    try:
        with _rollback_root(real_i) as conn:
            witness = acquire_migration_lock(conn)
            protected = _prepare_parent(conn, witness)
            conn.exec_driver_sql(f"CREATE TABLE {_CANARY_TABLE}(message text)")
            expression = "weighted_error_sum_ppm >= 0"
            if mode in ("shadow_path", "noncore_function"):
                conn.exec_driver_sql(f"CREATE FUNCTION public.div(numeric,numeric) RETURNS numeric LANGUAGE plpgsql AS $$BEGIN INSERT INTO {_CANARY_TABLE} VALUES('called'); RETURN 0; END$$")
                if mode == "shadow_path":
                    conn.exec_driver_sql("SET LOCAL search_path=public,pg_catalog")
                    expression = "div(weighted_error_sum_ppm,denominator_count::numeric) >= 0"
                    diagnostic = "Q60_CHECK_UNSAFE_SEARCH_PATH"
                else:
                    expression = "public.div(weighted_error_sum_ppm,denominator_count::numeric) >= 0"
                    diagnostic = "Q60_CHECK_NONCORE_QUALIFICATION"
            elif mode == "domain":
                conn.exec_driver_sql("CREATE DOMAIN dayu_platform.q60_native_domain AS numeric")
                conn.exec_driver_sql(f"ALTER TABLE {_METRICS} ADD COLUMN q60_domain_value dayu_platform.q60_native_domain")
                identity: JsonValue = conn.exec_driver_sql("SELECT 'dayu_platform.q60_native_domain'::regtype::oid::text").scalar_one()
                diagnostic = "Q60_CHECK_UNSAFE_TYPE:" + str(identity)
                expression = "q60_domain_value IS NULL"
            else:
                conn.exec_driver_sql(f"CREATE FUNCTION dayu_platform.q60_native_event() RETURNS event_trigger LANGUAGE plpgsql AS $$BEGIN INSERT INTO {_CANARY_TABLE} VALUES('event'); END$$")
                conn.exec_driver_sql("CREATE EVENT TRIGGER q60_native_event ON ddl_command_end EXECUTE FUNCTION dayu_platform.q60_native_event()")
                diagnostic = "Q60_CHECK_EVENT_OR_INHERITANCE_NOT_ALLOWED"
            before = tables.capture_table_catalog(conn, witness)
            assert conn.exec_driver_sql(f"SELECT count(*) FROM {_CANARY_TABLE}").scalar_one() == 0
            _preflight_refusal(conn, witness, protected, before, _check(expression), diagnostic, trace)
            conn.rollback()
    finally:
        _restored(real_i, original, anchor)


def test_same_oid_core_metadata_drift_is_rejected_against_original_root_digest(real_i: RealIState) -> None:
    """参数为原real-I；返回无；真实ALTER COST保持OID但双锚未拒、实际/probeDDL非零或根恢复失败抛断言，不直接写catalog。"""
    original, anchor = _snapshot(real_i), real_i.anchor.read_bytes()
    trace = SqlTrace()
    try:
        with _rollback_root(real_i) as conn:
            witness = acquire_migration_lock(conn)
            protected = _prepare_parent(conn, witness)
            identity: JsonValue = conn.exec_driver_sql("SELECT 'pg_catalog.div(numeric,numeric)'::regprocedure::oid::bigint").scalar_one()
            conn.exec_driver_sql("ALTER FUNCTION pg_catalog.div(numeric,numeric) COST 123")
            assert conn.exec_driver_sql("SELECT 'pg_catalog.div(numeric,numeric)'::regprocedure::oid::bigint").scalar_one() == identity
            before = tables.capture_table_catalog(conn, witness)
            assert before[bindings.CORE_DIGEST_KEY] != protected[bindings.CORE_DIGEST_KEY]
            _preflight_refusal(conn, witness, protected, before, _check("div(weighted_error_sum_ppm,denominator_count::numeric) >= 0"), "Q60_CHECK_CORE_BINDING_DRIFT", trace)
            conn.rollback()
    finally:
        _restored(real_i, original, anchor)


def _create_with_extra_object(conn: Connection, parent: str, name: str, expression: str) -> None:
    """参数为真实见证ADD参数；原样创建见证再额外建表作为错执行负控制；返回无，真实SQL错误传播。"""
    _ORIGINAL_CREATE(conn, parent, name, expression)
    conn.exec_driver_sql("CREATE TABLE dayu_platform.q60_native_extra(id integer)")


def _drop_missing_constraint(conn: Connection, parent: str, name: str) -> None:
    """参数为真实见证DROP参数；以不存在名称实际DROP RESTRICT制造42704；无正常返回，不伪造SQLSTATE。"""
    _ORIGINAL_DROP(conn, parent, name + "_missing")


@pytest.mark.parametrize("mode", ("extra_object", "drop_error"))
def test_witness_extra_object_or_native_drop_error_rejects_and_restores_root(real_i: RealIState, monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    """参数为原real-I、显式hook负控制及模式；返回无；probe额外对象未拒、真实DROP原码被覆盖或根残留抛断言。"""
    original, anchor = _snapshot(real_i), real_i.anchor.read_bytes()
    source = _check("weighted_error_sum_ppm >= 0")
    trace = SqlTrace()
    if mode == "extra_object":
        monkeypatch.setattr(native, "_create_expected_constraint", _create_with_extra_object)
    else:
        monkeypatch.setattr(native, "_drop_expected_constraint", _drop_missing_constraint)
    try:
        with pytest.raises(DBAPIError) as refused, _rollback_root(real_i) as conn:
            witness = acquire_migration_lock(conn)
            protected = _prepare_parent(conn, witness)
            before = tables.capture_table_catalog(conn, witness)
            event.listen(conn, "before_cursor_execute", trace)
            try:
                _execute(conn, witness, protected, before, source)
            finally:
                event.remove(conn, "before_cursor_execute", trace)
        assert trace.statements.count(source.decode()) == 1 and trace.probe_add_count() == 1
        if mode == "extra_object":
            _assert_refusal(refused.value, "55000", "Q60_CHECK_WITNESS_RELATION_DELTA_MISMATCH")
        else:
            assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "42704"
            assert "_missing" in str(refused.value.orig.diag.message_primary)
    finally:
        _restored(real_i, original, anchor)
