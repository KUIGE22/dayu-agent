"""原 P10A 全局迁移锁的同连接事务准入。"""

from dataclasses import dataclass, field
import re

from psycopg import Connection as PsycopgConnection
from psycopg.pq import TransactionStatus
from sqlalchemy.engine import Connection

from dayu.investment.storage.db import PlatformMigrationAdmissionError

# 两条 SQL 逐字取自 adopted-global-lock-probe.json。
_PROBE = "SELECT pg_catalog.pg_backend_pid() AS backend_pid, d.oid AS database_oid, pg_catalog.pg_current_xact_id()::text AS top_xid8, (SELECT count(*) FROM pg_catalog.pg_locks l WHERE l.locktype = 'advisory' AND l.database = d.oid AND l.pid = pg_catalog.pg_backend_pid() AND l.classid = 1145133397::oid AND l.objid = 1296648018::oid AND l.objsubid = 2) AS owned_key_row_count, (SELECT count(*) FROM pg_catalog.pg_locks l WHERE l.locktype = 'advisory' AND l.database = d.oid AND l.pid = pg_catalog.pg_backend_pid() AND l.classid = 1145133397::oid AND l.objid = 1296648018::oid AND l.objsubid = 2 AND l.mode = 'ExclusiveLock' AND l.granted) AS exact_owned_exclusive_count FROM pg_catalog.pg_database d WHERE d.datname = pg_catalog.current_database()"
_ACQUIRE = 'SELECT pg_catalog.pg_try_advisory_xact_lock(1145133397::integer,1296648018::integer) AS acquired'

_DRIVER_NOT_IDLE = "MIGRATION_DRIVER_NOT_IDLE"
_DRIVER_UNSUPPORTED = "MIGRATION_DRIVER_UNSUPPORTED"
_ACTIVE = "MIGRATION_RUN_ALREADY_ACTIVE"
_IDENTITY_INVALID = "MIGRATION_LOCK_IDENTITY_INVALID"
_UINT32_MAX = 2**32 - 1
_UINT64_MAX = 2**64 - 1
_POSITIVE_DECIMAL = re.compile(r"[1-9][0-9]{0,19}")


@dataclass(frozen=True, slots=True)
class MigrationLockWitness:
    """绑定真实后端、数据库、顶层事务和物理连接的锁回执。"""

    backend_pid: int
    database_oid: int
    top_xid8: str
    _driver: PsycopgConnection = field(repr=False, compare=False)


def _require_driver(
    connection: Connection, *, root_transaction: bool, allow_savepoint: bool = False,
) -> PsycopgConnection:
    """确认根事务和真实非自动提交的 psycopg 连接。

    Args:
        connection: 当前 Alembic 连接。
        root_transaction: 是否要求已开启 SQLAlchemy 根事务。
        allow_savepoint: 是否允许在该根事务的保存点内读取。

    Returns:
        同一个 psycopg 物理连接。

    Raises:
        PlatformMigrationAdmissionError: 连接或事务不符合准入条件。
    """

    if (
        connection.closed
        or connection.invalidated
        or connection.in_transaction() != root_transaction
        or (connection.in_nested_transaction() and not allow_savepoint)
    ):
        raise PlatformMigrationAdmissionError(_DRIVER_NOT_IDLE)
    driver = connection.connection.driver_connection
    if not isinstance(driver, PsycopgConnection):
        raise PlatformMigrationAdmissionError(_DRIVER_UNSUPPORTED)
    allowed = (TransactionStatus.IDLE, TransactionStatus.INTRANS) if root_transaction else (TransactionStatus.IDLE,)
    if driver.closed or driver.autocommit or driver.info.transaction_status not in allowed:
        raise PlatformMigrationAdmissionError(_DRIVER_NOT_IDLE)
    return driver


def require_idle_migration_connection(connection: Connection) -> PsycopgConnection:
    """在任何 SQL 前确认连接可以进入迁移根事务。

    Args:
        connection: 由 Alembic 或调用方持有的连接。

    Returns:
        已准入的物理 psycopg 连接。

    Raises:
        PlatformMigrationAdmissionError: 连接不是真实、空闲的 psycopg 连接。
    """

    return _require_driver(connection, root_transaction=False)


def _probe(
    connection: Connection, driver: PsycopgConnection,
) -> tuple[MigrationLockWitness, int, int]:
    """从同一连接读取严格类型的锁与事务身份。

    Args:
        connection: 已准入的根事务连接。
        driver: 已确认的物理连接。

    Returns:
        后端身份、当前键的锁行数及其排他已授予锁行数。

    Raises:
        PlatformMigrationAdmissionError: 返回形状或事务身份异常。
        DBAPIError: 查询执行失败时传播。
    """

    rows = connection.exec_driver_sql(_PROBE).fetchmany(2)
    if len(rows) != 1 or driver.info.transaction_status is not TransactionStatus.INTRANS:
        raise PlatformMigrationAdmissionError(_IDENTITY_INVALID)
    pid, oid, xid, total, exclusive = rows[0]
    if (
        type(pid) is not int or not 0 < pid <= _UINT32_MAX
        or type(oid) is not int or not 0 < oid <= _UINT32_MAX
        or type(xid) is not str or _POSITIVE_DECIMAL.fullmatch(xid) is None or int(xid) > _UINT64_MAX
        or type(total) is not int or total < 0
        or type(exclusive) is not int or not 0 <= exclusive <= total
    ):
        raise PlatformMigrationAdmissionError(_IDENTITY_INVALID)
    return MigrationLockWitness(pid, oid, xid, driver), total, exclusive


def acquire_migration_lock(connection: Connection) -> MigrationLockWitness:
    """在调用方已开启的根事务内尝试一次全局排他锁。

    Args:
        connection: 现有 Alembic 根事务连接。

    Returns:
        当前物理连接、数据库和事务的锁回执。

    Raises:
        PlatformMigrationAdmissionError: 事务无效、已有锁、被占用或锁身份异常。
        DBAPIError: 数据库操作失败，调用方负责事务终态。
    """

    driver = _require_driver(connection, root_transaction=True)
    witness, total, exclusive = _probe(connection, driver)
    if (total, exclusive) != (0, 0):
        raise PlatformMigrationAdmissionError(_IDENTITY_INVALID)

    rows = connection.exec_driver_sql(_ACQUIRE).fetchmany(2)
    if len(rows) != 1 or type(rows[0][0]) is not bool:
        raise PlatformMigrationAdmissionError(_IDENTITY_INVALID)
    if rows[0][0] is False:
        raise PlatformMigrationAdmissionError(_ACTIVE)
    assert_migration_lock(connection, witness)
    return witness


def assert_migration_lock(
    connection: Connection, witness: MigrationLockWitness, *, allow_savepoint: bool = False,
) -> None:
    """在提交前核对同一物理连接、根事务及唯一排他锁。

    Args:
        connection: 现有 Alembic 根事务连接。
        witness: 本次获取锁时记录的回执。
        allow_savepoint: 允许在释放保存点前校验原顶层事务及排他锁。

    Returns:
        无。

    Raises:
        PlatformMigrationAdmissionError: 事务、锁或回执身份发生漂移。
        DBAPIError: 数据库操作失败，调用方负责事务终态。
    """

    driver = _require_driver(connection, root_transaction=True, allow_savepoint=allow_savepoint)
    if driver is not witness._driver:
        raise PlatformMigrationAdmissionError(_IDENTITY_INVALID)
    actual, total, exclusive = _probe(connection, driver)
    if actual != witness or (total, exclusive) != (1, 1):
        raise PlatformMigrationAdmissionError(_IDENTITY_INVALID)
