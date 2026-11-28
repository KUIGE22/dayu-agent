"""B5 回退前的持锁空表检查。"""

from sqlalchemy.engine import Connection

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_predecessor import _LOCK_PARENTS
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_IDENTITY_CONFLICT = "MIGRATION_AUTHORITY_IDENTITY_CONFLICT"
_INVERSE_DATA_PRESENT = "MIGRATION_INVERSE_DATA_PRESENT"
_ADMISSION = """
SELECT r.rolsuper AND current_user = session_user
   AND pg_catalog.current_setting('server_version_num') = '160014'
   AND pg_catalog.current_setting('transaction_isolation') = 'read committed'
   AND pg_catalog.current_setting('transaction_read_only') = 'off'
   AND pg_catalog.current_setting('session_replication_role') = 'origin'
FROM pg_catalog.pg_roles AS r
WHERE r.rolname = current_user
"""
_LOCK_OUTCOMES = """
LOCK TABLE dayu_platform.agent_run_outcome_commits IN SHARE ROW EXCLUSIVE MODE
"""
_DATA_PRESENT = """
SELECT EXISTS (SELECT 1 FROM dayu_platform.agent_run_correlations),
       EXISTS (SELECT 1 FROM dayu_platform.agent_run_outcome_commits)
"""


def assert_f0_inverse_data_empty(connection: Connection, lock: MigrationLockWitness) -> None:
    """在已核准的回退根事务中锁五表，检查两张 F0 表是否无行。

    Args:
        connection: 已验证 installed endpoint 和回执的迁移连接。
        lock: 同一根事务的 P10A 全局锁见证。

    Returns:
        无。锁由调用方根事务持有。

    Raises:
        PlatformMigrationAdmissionError: 锁、事务准入或空表检查失败。
        DBAPIError: PostgreSQL 执行失败，由调用方整体回滚。
    """

    assert_migration_lock(connection, lock)
    if connection.exec_driver_sql(_ADMISSION).scalar_one_or_none() is not True:
        raise PlatformMigrationAdmissionError(_IDENTITY_CONFLICT)

    connection.exec_driver_sql(_LOCK_PARENTS)
    connection.exec_driver_sql(_LOCK_OUTCOMES)
    # 等待写者后使用独立的 READ COMMITTED 语句快照。
    correlations_present, outcomes_present = connection.exec_driver_sql(_DATA_PRESENT).one()
    if correlations_present is not False or outcomes_present is not False:
        raise PlatformMigrationAdmissionError(_INVERSE_DATA_PRESENT)
