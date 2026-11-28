"""独占真实I上执行固定source_locks原件的有限正控制、错实建/保护/未证明类拒绝及完整根回滚；不声称prefix已到该步。"""

from dataclasses import dataclass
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
from utils import q60_surgery_post_create as surgery
from utils import q60_table_post_create as tables

pytestmark = pytest.mark.integration
_SOURCE = "a102:s0008"
_PREDECESSORS = ("a015:p0012", "a015:p0013", "a015:p0014", "a015:p0015", "a015:p0017",
                 "a015:p0024", "a015:p0025", "a017:s0001", "a017:s0016", "a017:s0017")
_QUIET_TIMEOUT_SECONDS = 30.0
_POLL_SECONDS = 0.1


@pytest.fixture(scope="module", autouse=True)
def _quiet_exclusive_cluster(real_i: RealIState) -> None:
    """参数为本模块独占原I；返回无；仅暂停临时集群autovacuum并等待零worker，失败或超时抛异常。"""
    with real_i.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.exec_driver_sql("ALTER SYSTEM SET autovacuum='off'")
        assert conn.exec_driver_sql("SELECT pg_catalog.pg_reload_conf()").scalar_one() is True
        deadline = time.monotonic() + _QUIET_TIMEOUT_SECONDS
        while conn.exec_driver_sql("SELECT current_setting('autovacuum')='off' AND NOT EXISTS(SELECT FROM pg_catalog.pg_stat_activity WHERE backend_type='autovacuum worker')").scalar_one() is not True:
            if time.monotonic() >= deadline:
                raise TimeoutError("Q60_SURGERY_TEST_CLUSTER_NOT_QUIET")
            time.sleep(_POLL_SECONDS)


def _snapshot(state: RealIState) -> dict[str, JsonValue]:
    """参数为独占真实I；返回含原头/历史及全部TOAST的完整持锁快照；准入或查询失败传播异常。"""
    with state.engine.begin() as conn:
        witness = acquire_migration_lock(conn)
        require_human_session_schema(conn, witness)
        return tables.capture_table_catalog(conn, witness)


def _prepare_original_sources(conn: Connection) -> None:
    """参数为原根连接；原样执行十个已固定的必要前驱DDL并返回无；缺原件/依赖或原生DDL失败传播，不伪造I或完整prefix。"""
    for identity in _PREDECESSORS:
        conn.exec_driver_sql(surgery._unit(identity).decode(), execution_options={"no_parameters": True})


@dataclass(eq=False)
class SourceTap:
    """真实驱动层的原件发送计数与负例替换，不触及磁盘源或生产handler。"""

    source: str
    replacement: str
    calls: int = 0

    def __call__(self, conn: Connection, cursor: DBAPICursor, statement: str, parameters: SqlParameters,
                 context: ExecutionContext, executemany: bool) -> tuple[str, SqlParameters]:
        """参数为SQLAlchemy真实执行事件；返回原语句或显式负例及原参数；无预期异常。"""
        del conn, cursor, context, executemany
        if statement == self.source:
            self.calls += 1
            return self.replacement, parameters
        return statement, parameters


def test_original_source_locks_executes_once_with_exact_seven_triggers(real_i: RealIState) -> None:
    """参数为真实I；返回无；固定原件未执行一次、七对象/依赖后验失败或全根回滚不完整时抛断言。"""
    original = _snapshot(real_i)
    source = surgery._unit(_SOURCE)
    tap = SourceTap(source.decode(), source.decode())
    with real_i.engine.begin() as conn:
        witness = acquire_migration_lock(conn)
        protected = tables.capture_table_catalog(conn, witness)
        _prepare_original_sources(conn)
        before = tables.capture_table_catalog(conn, witness)
        event.listen(conn, "before_cursor_execute", tap, retval=True)
        try:
            receipt = surgery.execute_verified_surgery(conn, witness, before, source, protected)
        finally:
            event.remove(conn, "before_cursor_execute", tap)
        assert tap.calls == 1 and receipt["source_execution_count"] == 1
        assert receipt["result"] == "pass" and receipt["validation_status"] == "ran"
        assert receipt["source_semantics_match"] is receipt["exact_object_delta"] is receipt["protected_unchanged"] is True
        rows = receipt["created_triggers"]
        assert isinstance(rows, list) and len(rows) == 7
        assert receipt["catalog"] == tables.capture_table_catalog(conn, witness)
        print("Q60_SURGERY_BOUNDED_POSITIVE: original real-I + ten pinned original DDL only; original a102:s0008 once; seven ALWAYS triggers/full dependency delta PASS; not complete prefix")
        conn.rollback()
    assert _snapshot(real_i) == original


@pytest.mark.parametrize(("old", "new"), [
    (b"ENABLE ALWAYS TRIGGER", b"ENABLE TRIGGER"),
    (b"UPDATE OF created_at", b"UPDATE OF tenant_id"),
    (b"UPDATE OF created_at", b"UPDATE"),
    (b"dayu_shadow_execution._immutable_request_v1()", b"pg_catalog.suppress_redundant_updates_trigger()"),
    (b"BEFORE UPDATE", b"AFTER UPDATE"),
    (b"$source_locks$;", b"$source_locks$; CREATE TABLE dayu_platform.q60_surgery_extra(id integer);"),
    (b"$source_locks$;", b"$source_locks$; ALTER FUNCTION dayu_shadow_execution._immutable_request_v1() COST 123;"),
    (b"$source_locks$;", b"$source_locks$; ALTER FUNCTION dayu_shadow_execution._immutable_request_v1() OWNER TO dayu_platform_app;"),
    (b"$source_locks$;", b"$source_locks$; GRANT EXECUTE ON FUNCTION dayu_shadow_execution._immutable_request_v1() TO PUBLIC;"),
])
def test_wrong_actual_ddl_cannot_pass_original_source(real_i: RealIState, old: bytes, new: bytes) -> None:
    """参数为真实I及错实建变体；返回无；只按DO成功放行、属性/额外对象漏检或完整根回滚失败时抛断言。"""
    original = _snapshot(real_i)
    source = surgery._unit(_SOURCE)
    wrong = source.replace(old, new)
    assert wrong != source
    tap = SourceTap(source.decode(), wrong.decode())
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as conn:
        witness = acquire_migration_lock(conn)
        protected = tables.capture_table_catalog(conn, witness)
        _prepare_original_sources(conn)
        before = tables.capture_table_catalog(conn, witness)
        event.listen(conn, "before_cursor_execute", tap, retval=True)
        try:
            surgery.execute_verified_surgery(conn, witness, before, source, protected)
        finally:
            event.remove(conn, "before_cursor_execute", tap)
    assert tap.calls == 1
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "55000"
    assert _snapshot(real_i) == original


def test_protected_target_is_denied_before_original_do(real_i: RealIState) -> None:
    """参数为真实I；返回无；显式加严保护表仍被发送原DO、非42501或根回滚有残留时抛断言。"""
    original = _snapshot(real_i)
    source = surgery._unit(_SOURCE)
    tap = SourceTap(source.decode(), source.decode())
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as conn:
        witness = acquire_migration_lock(conn)
        _prepare_original_sources(conn)
        before = tables.capture_table_catalog(conn, witness)
        event.listen(conn, "before_cursor_execute", tap, retval=True)
        try:
            surgery.execute_verified_surgery(conn, witness, before, source, before)
        finally:
            event.remove(conn, "before_cursor_execute", tap)
    assert tap.calls == 0
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "42501"
    assert refused.value.orig.diag.message_primary == "Q60_SURGERY_PROTECTED_OBJECT_CHANGE"
    assert _snapshot(real_i) == original


@pytest.mark.parametrize(("case", "mutation", "diagnostic"), [
    ("missing-function", "DROP FUNCTION dayu_shadow_execution._immutable_request_v1()", "Q60_SURGERY_TRIGGER_FUNCTION_PREDECESSOR_REQUIRED"),
    ("wrong-function-body", "CREATE OR REPLACE FUNCTION dayu_shadow_execution._immutable_request_v1() RETURNS trigger LANGUAGE plpgsql AS $$BEGIN RETURN NEW; END;$$", "Q60_SURGERY_TRIGGER_FUNCTION_PREDECESSOR_REQUIRED"),
    ("wrong-column-type", "ALTER TABLE dayu_platform.quant_experiments ALTER COLUMN created_at TYPE text", "Q60_SURGERY_TABLE_SOURCE_PROFILE_REQUIRED"),
    ("missing-table", "DROP TABLE dayu_platform.quant_experiments", "Q60_SURGERY_TABLE_PREDECESSOR_REQUIRED"),
])
def test_unproven_predecessor_is_stable_0a_before_original_do(real_i: RealIState, case: str, mutation: str, diagnostic: str) -> None:
    """参数为真实I及前驱负例/诊断；返回无；缺证据却执行DO、错误不稳定或全根未恢复时抛断言。"""
    del case
    original = _snapshot(real_i)
    source = surgery._unit(_SOURCE)
    tap = SourceTap(source.decode(), source.decode())
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as conn:
        witness = acquire_migration_lock(conn)
        protected = tables.capture_table_catalog(conn, witness)
        _prepare_original_sources(conn)
        conn.exec_driver_sql(mutation, execution_options={"no_parameters": True})
        before = tables.capture_table_catalog(conn, witness)
        event.listen(conn, "before_cursor_execute", tap, retval=True)
        try:
            surgery.execute_verified_surgery(conn, witness, before, source, protected)
        finally:
            event.remove(conn, "before_cursor_execute", tap)
    assert tap.calls == 0
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "0A000"
    assert refused.value.orig.diag.message_primary == diagnostic
    assert _snapshot(real_i) == original


@pytest.mark.parametrize(("identity", "diagnostic"), (
    ("a042:s0001", "Q60_SURGERY_DERIVATION_PREDECESSOR_CLOSURE_REQUIRED"),
    ("a043:s0001", "Q60_SURGERY_DERIVATION_PREDECESSOR_CLOSURE_REQUIRED"),
    ("a075:s0031", "Q60_SURGERY_BATCH_PREDECESSOR_PROFILE_REQUIRED"),
    ("a108:s0001", "Q60_SURGERY_CLONE_EXPECTED_ROW_REQUIRED"),
    ("a110:s0027", "Q60_SURGERY_PROSRC_EXPECTED_RECIPE_REQUIRED"),
    ("a114:s0018", "Q60_SURGERY_REATTACH_EXPECTED_DELTA_REQUIRED"),
    ("a125:s0001", "Q60_SURGERY_PROSRC_EXPECTED_RECIPE_REQUIRED"),
    ("a035:s0008", "Q60_SURGERY_PROSRC_EXPECTED_RECIPE_REQUIRED"),
    ("a052:s0011", "Q60_SURGERY_PROSRC_EXPECTED_RECIPE_REQUIRED"),
    ("a121:s0006", "Q60_SURGERY_PROSRC_EXPECTED_RECIPE_REQUIRED"),
))
def test_other_ten_mutating_blocks_fail_closed_without_generic_exec(real_i: RealIState, identity: str, diagnostic: str) -> None:
    """参数为真实I、其余十个修改块原键及预期诊断；返回无；未证明类被通用execDO放行或错误不稳定时抛断言。"""
    original = _snapshot(real_i)
    source = surgery._unit(identity)
    tap = SourceTap(source.decode(), source.decode())
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as conn:
        witness = acquire_migration_lock(conn)
        before = tables.capture_table_catalog(conn, witness)
        event.listen(conn, "before_cursor_execute", tap, retval=True)
        try:
            surgery.execute_verified_surgery(conn, witness, before, source, before)
        finally:
            event.remove(conn, "before_cursor_execute", tap)
    assert tap.calls == 0
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "0A000"
    assert refused.value.orig.diag.message_primary == diagnostic
    assert _snapshot(real_i) == original


def test_one_byte_source_drift_is_denied_without_execution(real_i: RealIState) -> None:
    """参数为真实I；返回无；非allowlist原字节被执行、非稳定0A或回滚不全时抛断言。"""
    original = _snapshot(real_i)
    source = surgery._unit(_SOURCE) + b" "
    tap = SourceTap(source.decode(), source.decode())
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as conn:
        witness = acquire_migration_lock(conn)
        before = tables.capture_table_catalog(conn, witness)
        event.listen(conn, "before_cursor_execute", tap, retval=True)
        try:
            surgery.execute_verified_surgery(conn, witness, before, source, before)
        finally:
            event.remove(conn, "before_cursor_execute", tap)
    assert tap.calls == 0
    assert isinstance(refused.value.orig, PgError) and refused.value.orig.sqlstate == "0A000"
    assert refused.value.orig.diag.message_primary == "Q60_SURGERY_SOURCE_NOT_ALLOWLISTED"
    assert _snapshot(real_i) == original
