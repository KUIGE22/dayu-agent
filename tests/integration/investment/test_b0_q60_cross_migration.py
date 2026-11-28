"""原协议独占真实 I 上验证跨迁移前置拒绝发生在原 ACL 执行前，完整根事务无残留。"""

from hashlib import sha256
import json
from time import monotonic, sleep

from psycopg import Error as PgError
import pytest
from sqlalchemy import event
from sqlalchemy.engine import Connection, ExecutionContext
from sqlalchemy.engine.interfaces import DBAPICursor
from sqlalchemy.exc import DBAPIError

from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.test_b0_q60_real_i_frontier import RealIState, real_i as real_i
from tests.integration.investment.test_b0_q60_alter_post_create import _snapshot
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters
from utils import check_q60_cross_migration as cross
from utils import check_q60_install_order as order
from utils import q60_table_post_create as tables
from utils.build_q60_formal_inputs import read_source
from utils.q60_acl_post_create import execute_verified_acl

pytestmark = pytest.mark.integration
_QUIESCE_SECONDS = 10.0
_POLL_SECONDS = 0.05


class _Rollback(Exception):
    """正控制验收后主动退出整个根事务，不保留任何对象或 ACL。"""


@pytest.fixture(scope="module", autouse=True)
def _quiesce_own_cluster(real_i: RealIState) -> None:
    """参数为本文件独占且最终销毁的真实 I；返回无；系统目录维护未静止抛断言，不放宽快照。"""
    with real_i.engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.exec_driver_sql("ALTER SYSTEM SET autovacuum='off'")
        assert connection.exec_driver_sql("SELECT pg_catalog.pg_reload_conf()").scalar_one() is True
        deadline = monotonic() + _QUIESCE_SECONDS
        while connection.exec_driver_sql("SHOW autovacuum").scalar_one() != "off" or connection.exec_driver_sql(
                "SELECT count(*) FROM pg_catalog.pg_stat_activity WHERE backend_type='autovacuum worker'").scalar_one() != 0:
            assert monotonic() < deadline
            sleep(_POLL_SECONDS)


@pytest.mark.parametrize("identifier", ["a010:s0015", "a010:s0016", "a010:s0017", "a010:s0018",
                                       "a010:s0020", "a010:s0021", "a151:s0008", "a151:s0012"])
def test_original_acl_missing_upstream_object_rejects_before_dcl_and_rolls_back(
        real_i: RealIState, identifier: str) -> None:
    """参数为真实 I 和固定原 ACL 步；返回无；存在性诊断、零 DCL 执行或完整根回滚不符抛断言。"""
    manifest = cross.build_manifest(cross.ROOT)
    entry = next(entry for entry in order.rows(manifest, "entries") if entry["id"] == identifier)
    raw = read_source(cross.ROOT, cross.ROOT.parent, order.text_value(entry["source"]))
    selector = entry["selector"]
    assert isinstance(selector, list)
    start, end = selector
    assert type(start) is int and type(end) is int
    source = raw[start:end]
    assert sha256(source).hexdigest() == entry["sql_sha256"]
    before = _snapshot(real_i.engine)
    anchor = real_i.anchor.read_bytes()
    seen: list[str] = []
    listener = _DclListener(source.decode(), seen)
    event.listen(real_i.engine, "before_cursor_execute", listener.record)
    try:
        with pytest.raises(DBAPIError) as refused, real_i.engine.begin() as connection:
            witness = acquire_migration_lock(connection)
            require_human_session_schema(connection, witness)
            protected = tables.capture_table_catalog(connection, witness)
            connection.exec_driver_sql("CREATE TABLE dayu_platform.q60_precondition_rollback_sentinel(id integer)")
            catalog = tables.capture_table_catalog(connection, witness)
            execute_verified_acl(connection, witness, catalog, source, protected)
    finally:
        event.remove(real_i.engine, "before_cursor_execute", listener.record)
    assert isinstance(refused.value.orig, PgError)
    target = order.rows(entry, "targets")[0]
    expected = "Q60_CROSS_MIGRATION_PRECONDITION_MISSING:" + identifier + ":" + order.text_value(target["identity"])
    assert refused.value.orig.sqlstate == "55000"
    assert refused.value.orig.diag.message_primary == expected
    assert seen == []
    assert _snapshot(real_i.engine) == before and real_i.anchor.read_bytes() == anchor
    print(json.dumps({"id": identifier, "sqlstate": "55000", "message": expected,
                      "dcl_executed": False, "root_rollback_exact": True}))


class _DclListener:
    """只记录原 DCL 是否真实送到数据库，不代理或替换执行。"""

    def __init__(self, source: str, seen: list[str]) -> None:
        """参数为原语句与观察列表；返回无；无预期异常。"""
        self.source = source
        self.seen = seen

    def record(self, connection: Connection, cursor: DBAPICursor, statement: str,
               parameters: SqlParameters, context: ExecutionContext, executemany: bool) -> None:
        """参数为 SQLAlchemy 原执行事件；返回无；仅记录原文执行，不修改 SQL 或参数，无预期异常。"""
        if statement == self.source:
            self.seen.append(statement)


def test_unregistered_new_target_acl_receipt_does_not_claim_external_authority(real_i: RealIState) -> None:
    """参数为真实 I；返回无；新建正控制的精确 ACL 转移失败或回执虚构外部 authority、根回滚不精确抛断言。"""
    before = _snapshot(real_i.engine)
    with pytest.raises(_Rollback), real_i.engine.begin() as connection:
        witness = acquire_migration_lock(connection)
        require_human_session_schema(connection, witness)
        protected = tables.capture_table_catalog(connection, witness)
        connection.exec_driver_sql("CREATE TABLE dayu_platform.q60_precondition_acl_control(id integer)")
        catalog = tables.capture_table_catalog(connection, witness)
        source = b"GRANT SELECT ON TABLE dayu_platform.q60_precondition_acl_control TO dayu_platform_app;"
        receipt = execute_verified_acl(connection, witness, catalog, source, protected)
        assert receipt["result"] == "pass" and receipt["source_semantics_match"] is True
        assert receipt["cross_migration_preconditions"] == []
        raise _Rollback
    assert _snapshot(real_i.engine) == before
