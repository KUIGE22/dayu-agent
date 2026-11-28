"""在独占 PG16.14 验证原租约守卫的 U1G 精确替换。"""

from hashlib import sha256

import pytest
from psycopg.errors import RaiseException
from sqlalchemy import Connection, Engine
from sqlalchemy.exc import DBAPIError

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_baseline import read_f0_baseline
from dayu.investment.storage.migrations._f0_correlation_schema import install_f0_correlation_schema
from dayu.investment.storage.migrations._f0_lease_release_guard import _REPLACE, install_f0_lease_release_guard
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock
from tests.integration.investment.test_b0_f0_predecessor_lineage import _Correlation, _seed, original_pg as original_pg

pytestmark = pytest.mark.integration

_LEASE = "dayu_platform.job_leases"
_FUNCTION = "dayu_platform.job_leases_single_release()"
_TRIGGER = "job_leases_single_release_trigger"
_IDENTITY = f"""
SELECT p.prosrc, p.oid, t.oid, p.proowner, p.proacl::text, p.proconfig,
       p.prosecdef, pg_catalog.pg_get_triggerdef(t.oid), t.tgenabled::text
FROM pg_catalog.pg_proc AS p JOIN pg_catalog.pg_trigger AS t ON t.tgfoid=p.oid
WHERE p.oid='{_FUNCTION}'::regprocedure AND t.tgrelid='{_LEASE}'::regclass AND t.tgname='{_TRIGGER}'
"""
_CLEAR = "released_at=NULL, release_reason=NULL"
_RELEASE = "released_at=acquired_at, release_reason='lease_expired'"
_READ_STATE = f"SELECT released_at IS NOT NULL, release_reason FROM {_LEASE}"


def _assert_guard_refuses(connection: Connection, statement: str, message: str) -> None:
    """在保存点核对原守卫的实际固定错误。

    Args:
        connection: 当前持有前驱锁的隔离连接。
        statement: 仅作用于合成租约的固定 SQL。
        message: 原守卫期望的固定消息。

    Returns:
        无。调用方事务保持可用。

    Raises:
        AssertionError: SQL 未拒绝，或拒绝来源不是原守卫。
    """
    with pytest.raises(DBAPIError) as caught, connection.begin_nested():
        connection.exec_driver_sql(statement)
    assert isinstance(caught.value.orig, RaiseException)
    assert caught.value.orig.diag.message_primary == message


def test_f0_replaces_lease_guard_in_place_and_preserves_rollback(original_pg: Engine) -> None:
    """先复现原释放字段可清除，再证明替换的身份、行为和回滚。

    Args:
        original_pg: 独占原 0008 的 PostgreSQL 引擎。

    Returns:
        无。

    Raises:
        AssertionError: 冻结字节、实际目录、守卫行为或回滚有差异。
    """
    assert sha256(_REPLACE.encode()).hexdigest() == "9cbd2a39f0b770f7dc5e276852452f01c24cb8bfa4d31798666dd322505b6bc5"
    with original_pg.connect() as connection, connection.begin() as transaction:
        lock = acquire_migration_lock(connection)
        _seed(connection, (_Correlation("host_succeeded", released=True), _Correlation("reserved")))
        original = tuple(connection.exec_driver_sql(_IDENTITY).one())
        with connection.begin_nested() as old_behavior:
            assert connection.exec_driver_sql(f"UPDATE {_LEASE} SET {_CLEAR} WHERE fence=1").rowcount == 1
            assert connection.exec_driver_sql(f"{_READ_STATE} WHERE fence=1").one() == (False, None)
            old_behavior.rollback()

        install_f0_lease_release_guard(connection, lock)
        successor = tuple(connection.exec_driver_sql(_IDENTITY).one())
        assert successor[1:] == original[1:] and successor[0] != original[0]
        _assert_guard_refuses(connection, f"UPDATE {_LEASE} SET {_CLEAR} WHERE fence=1", "job lease already released")
        _assert_guard_refuses(connection, f"UPDATE {_LEASE} SET version=version WHERE fence=1", "job lease already released")

        assert connection.exec_driver_sql(f"UPDATE {_LEASE} SET {_CLEAR} WHERE fence=2").rowcount == 1
        _assert_guard_refuses(
            connection, f"UPDATE {_LEASE} SET release_reason='lease_expired' WHERE fence=2",
            "job lease release fields must be paired",
        )
        _assert_guard_refuses(
            connection, f"UPDATE {_LEASE} SET released_at=acquired_at WHERE fence=2",
            "job lease release fields invalid",
        )
        assert connection.exec_driver_sql(f"UPDATE {_LEASE} SET {_RELEASE} WHERE fence=2").rowcount == 1
        assert connection.exec_driver_sql(f"{_READ_STATE} ORDER BY fence").all() == [
            (True, "lease_expired"), (True, "lease_expired"),
        ]
        _assert_guard_refuses(connection, f"UPDATE {_LEASE} SET {_RELEASE} WHERE fence=2", "job lease already released")
        assert connection.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() == (
            "0008_candidate_intake"
        )
        transaction.rollback()
    with original_pg.connect() as connection:
        assert tuple(connection.exec_driver_sql(_IDENTITY).one()) == original


@pytest.mark.parametrize("drift", (
    pytest.param(f"ALTER FUNCTION {_FUNCTION} SET search_path=pg_catalog", id="function-config"),
    pytest.param(f"REVOKE EXECUTE ON FUNCTION {_FUNCTION} FROM PUBLIC", id="function-acl"),
    pytest.param(f"ALTER TABLE {_LEASE} DISABLE TRIGGER {_TRIGGER}", id="trigger-disabled"),
))
def test_f0_rejects_altered_predecessor_guard(original_pg: Engine, drift: str) -> None:
    """先改变一项原有目录属性，确认替换入口拒绝并保留原对象。

    Args:
        original_pg: 独占原 0008 的 PostgreSQL 引擎。
        drift: 仅修改本事务内原有合成目录的固定 SQL。

    Returns:
        无。

    Raises:
        AssertionError: 守卫目录偏离未被识别，或拒绝前已经修改守卫。
    """
    with original_pg.connect() as connection, connection.begin() as transaction:
        lock = acquire_migration_lock(connection)
        connection.exec_driver_sql(drift)
        changed = tuple(connection.exec_driver_sql(_IDENTITY).one())
        with pytest.raises(PlatformMigrationAdmissionError, match="^F0 lease release guard catalog drift$"):
            install_f0_lease_release_guard(connection, lock)
        assert tuple(connection.exec_driver_sql(_IDENTITY).one()) == changed
        transaction.rollback()


def test_f0_requires_original_lineage_before_guard_replacement(original_pg: Engine) -> None:
    """谱系不合格时保持守卫原字节和原 OID。

    Args:
        original_pg: 独占原 0008 的 PostgreSQL 引擎。

    Returns:
        无。

    Raises:
        AssertionError: 原前驱拒绝未传播，或守卫已发生变化。
    """
    with original_pg.connect() as connection, connection.begin() as transaction:
        lock = acquire_migration_lock(connection)
        _seed(connection, (_Correlation("host_succeeded", missing_lease=True),))
        original = tuple(connection.exec_driver_sql(_IDENTITY).one())
        with pytest.raises(PlatformMigrationAdmissionError, match="^AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID$"):
            install_f0_lease_release_guard(connection, lock)
        assert tuple(connection.exec_driver_sql(_IDENTITY).one()) == original
        transaction.rollback()


def test_f0_guard_precedes_correlation_backfill_in_one_transaction(original_pg: Engine) -> None:
    """用已释放的原租约验证 U1G 与 ARC 回填按顺序组合及整体回滚。

    Args:
        original_pg: 独占原 0008 的 PostgreSQL 引擎。

    Returns:
        无。

    Raises:
        AssertionError: 组合调用的读回、对象身份或回滚不符。
    """
    with original_pg.connect() as connection, connection.begin() as transaction:
        lock = acquire_migration_lock(connection)
        _seed(connection, (_Correlation("host_succeeded", released=True), _Correlation("reserved")))
        baseline = read_f0_baseline(connection, lock)
        original_guard = tuple(connection.exec_driver_sql(_IDENTITY).one())
        install_f0_lease_release_guard(connection, lock)
        install_f0_correlation_schema(connection)
        installed_guard = tuple(connection.exec_driver_sql(_IDENTITY).one())
        assert installed_guard[1:] == original_guard[1:] and installed_guard[0] != original_guard[0]
        assert connection.exec_driver_sql("""
            SELECT count(*)
            FROM dayu_platform.agent_run_correlations
            WHERE original_invocation_attempt_id = attempt_id
              AND original_invocation_attempt_fence > 0
        """).scalar_one() == 2
        _assert_guard_refuses(connection, f"UPDATE {_LEASE} SET {_CLEAR} WHERE fence=1", "job lease already released")
        transaction.rollback()

    with original_pg.connect() as connection, connection.begin():
        lock = acquire_migration_lock(connection)
        assert read_f0_baseline(connection, lock) == baseline
        assert tuple(connection.exec_driver_sql(_IDENTITY).one()) == original_guard
        assert connection.exec_driver_sql("""
            SELECT NOT EXISTS (
                SELECT FROM pg_catalog.pg_attribute
                WHERE attrelid = 'dayu_platform.agent_run_correlations'::regclass
                  AND attname = 'original_invocation_attempt_id' AND NOT attisdropped
            )
        """).scalar_one() is True
