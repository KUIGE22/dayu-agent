"""真实 I 上经同一顺序守卫验证 ACL/ALTER 分派，原文恰好一次、精确验后与整根回滚。"""

from functools import partial
from hashlib import sha256

from psycopg import Error as PgError
import pytest
from sqlalchemy import Connection, event
from sqlalchemy.engine import ExecutionContext
from sqlalchemy.engine.interfaces import DBAPICursor
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, acquire_migration_lock
from tests.integration.investment.test_b0_q60_real_i_frontier import RealIState, real_i as real_i
from tests.integration.investment.test_b0_q60_cross_migration import _quiesce_own_cluster as _quiesce_own_cluster
from tests.integration.investment.test_b0_q60_alter_post_create import _snapshot
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters
from utils import q60_table_post_create as tables
from utils.q60_order_runtime import execute_ordered_step
from utils.run_q60_ordered_prefix import StatementExecution, execute_prefix_statement

pytestmark = pytest.mark.integration
_TABLE = "dayu_platform.q60_prefix_dispatch_control"
_FUNCTION = "dayu_platform.q60_prefix_dispatch_function(integer)"
_PREDECESSOR = "test:created_and_captured_new_object"


class _Rollback(Exception):
    """正控制核验后退出整个根事务，不提交测试对象或权限。"""


class _SqlCount:
    """观察原语句实际发送次数，不替换语句或模拟数据库执行。"""

    def __init__(self, source: bytes) -> None:
        """参数为原 SQL；返回无；UTF8 非法抛解码异常。"""
        self.source = source.decode()
        self.count = 0

    def observe(self, connection: Connection, cursor: DBAPICursor, statement: str,
                parameters: SqlParameters, context: ExecutionContext, executemany: bool) -> None:
        """参数为原执行事件；返回无；只累加精确原文计数，无预期异常。"""
        if statement == self.source:
            self.count += 1


def _execute_and_assert(connection: Connection, witness: MigrationLockWitness, source: bytes, *,
                        before: dict[str, JsonValue], protected: dict[str, JsonValue], kind: str,
                        receipts: list[dict[str, JsonValue]]) -> None:
    """参数为顺序守卫后的同根上下文及观察容器；返回无；执行后完整语义或转移证明未通过抛断言/原异常。"""
    execution = StatementExecution()
    checked = execute_prefix_statement(connection, witness, source, before=before, kind=kind,
                                       bindings={}, protected=protected, execution=execution)
    assert execution.completed is True
    assert checked["result"] == "pass" and checked["source_semantics_match"] is True
    assert checked["exact_object_delta"] is True and isinstance(checked["catalog"], dict)
    receipts.append(checked)


def _step(source: bytes, kind: str) -> dict[str, JsonValue]:
    """参数为测试原文及类别；返回仅本正控制使用的显式顺序步；不宣称是固定正式安装步骤，无预期异常。"""
    return {"id": "test:verify_dispatch", "object": kind + ":" + _TABLE,
            "requires": [_PREDECESSOR], "static_unresolved": [],
            "source_reference": {"sha256": sha256(source).hexdigest()}}


@pytest.mark.parametrize(("source", "kind"), [
    (f"GRANT SELECT ON TABLE {_TABLE} TO dayu_platform_app;".encode(), "grant"),
    (f"REVOKE SELECT ON TABLE {_TABLE} FROM dayu_platform_app;".encode(), "grant"),
    (f"ALTER TABLE {_TABLE} OWNER TO dayu_platform_function_owner;".encode(), "table"),
    (f"ALTER TABLE {_TABLE} ENABLE ROW LEVEL SECURITY;".encode(), "table"),
    (f"ALTER TABLE {_TABLE} FORCE ROW LEVEL SECURITY;".encode(), "table"),
    (f"ALTER FUNCTION {_FUNCTION} OWNER TO dayu_platform_function_owner;".encode(), "function"),
])
def test_acl_and_alter_dispatch_execute_once_and_verify_exact_delta(
        real_i: RealIState, source: bytes, kind: str) -> None:
    """参数为真实 I、原控制语句及类别；返回无；原文次数、真实目录后验、完成登记或根回滚不精确抛断言。"""
    baseline = _snapshot(real_i.engine)
    anchor = real_i.anchor.read_bytes()
    tap = _SqlCount(source)
    receipts: list[dict[str, JsonValue]] = []
    with pytest.raises(_Rollback), real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        protected = tables.capture_table_catalog(connection, witness)
        connection.exec_driver_sql(f"CREATE TABLE {_TABLE}(id integer)")
        connection.exec_driver_sql(f"CREATE FUNCTION {_FUNCTION} RETURNS integer LANGUAGE sql AS 'SELECT $1'")
        if source.startswith(b"REVOKE"):
            connection.exec_driver_sql(f"GRANT SELECT ON TABLE {_TABLE} TO dayu_platform_app;")
        before = tables.capture_table_catalog(connection, witness)
        action = partial(_execute_and_assert, before=before, protected=protected, kind=kind, receipts=receipts)
        completed = {_PREDECESSOR}
        event.listen(connection, "before_cursor_execute", tap.observe)
        try:
            execute_ordered_step(connection, witness, _step(source, kind), source, completed, action)
        finally:
            event.remove(connection, "before_cursor_execute", tap.observe)
        assert tap.count == 1 and completed == {_PREDECESSOR, "test:verify_dispatch"}
        assert len(receipts) == 1
        raise _Rollback
    assert _snapshot(real_i.engine) == baseline and real_i.anchor.read_bytes() == anchor


@pytest.mark.parametrize(("source", "kind", "code", "message"), [
    (b"GRANT SELECT ON TABLE dayu_platform.agent_run_outcome_commits TO dayu_platform_app;",
     "grant", "42501", "Q60_ACL_PROTECTED_OBJECT_CHANGE"),
    (b"ALTER TABLE dayu_platform.agent_run_outcome_commits ENABLE ROW LEVEL SECURITY;",
     "table", "42501", "Q60_ALTER_PROTECTED_OBJECT:relations"),
    (f"ALTER TABLE {_TABLE} ADD COLUMN extra integer;".encode(), "table", "0A000",
     "Q60_ALTER_SOURCE_UNSUPPORTED:Q60_ALTER_TABLE_ACTION_UNSUPPORTED"),
])
def test_dispatch_rejects_protected_or_unsupported_before_original_sql(
        real_i: RealIState, source: bytes, kind: str, code: str, message: str) -> None:
    """参数为真实 I 与非法控制语句/诊断；返回无；预拒绝、零原文发送、完成集失效或全根恢复不符抛断言。"""
    baseline = _snapshot(real_i.engine)
    tap = _SqlCount(source)
    completed = {_PREDECESSOR}
    with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        protected = tables.capture_table_catalog(connection, witness)
        connection.exec_driver_sql(f"CREATE TABLE {_TABLE}(id integer)")
        before = tables.capture_table_catalog(connection, witness)
        action = partial(_execute_and_assert, before=before, protected=protected, kind=kind, receipts=[])
        event.listen(connection, "before_cursor_execute", tap.observe)
        try:
            execute_ordered_step(connection, witness, _step(source, kind), source, completed, action)
        finally:
            event.remove(connection, "before_cursor_execute", tap.observe)
    assert isinstance(refused.value.orig, PgError)
    assert refused.value.orig.sqlstate == code and refused.value.orig.diag.message_primary == message
    assert tap.count == 0 and not completed and _snapshot(real_i.engine) == baseline
