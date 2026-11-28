"""同根迁移锁下运行独立 M3 版本图，原八文件与 authority/history 保持只读。"""

from pathlib import Path

from alembic import context
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, text

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.human_session_migrations.bootstrap import M3_BOOTSTRAP_DDL
from dayu.investment.storage.human_session_migrations import M3_MIGRATION_LOCK_KEY
from dayu.investment.storage.human_session_migrations.platform_frontier import require_human_session_platform_frontier
from dayu.investment.storage.migrations._migration_lock import acquire_migration_lock, assert_migration_lock

_EXTENSION = Path(__file__).resolve().parent / "versions/0009_human_sessions.py"


def run_migrations() -> None:
    """只接受 init 插件持有的真实 PostgreSQL 根事务，不读取或回显 DSN。

    Args:
        无；连接由 Alembic Config.attributes 注入。
    Returns:
        无。
    Raises:
        PlatformMigrationAdmissionError: 离线、连接、角色或原八文件/扩展 DAG 不符。
        DBAPIError: 迁移失败，由调用方回滚根事务。
    """
    connection = context.config.attributes.get("connection")
    if context.is_offline_mode() or not isinstance(connection, Connection) or not connection.in_transaction():
        raise PlatformMigrationAdmissionError("M3_MIGRATION_ROOT_TRANSACTION_REQUIRED")
    if connection.in_nested_transaction() or connection.dialect.name != "postgresql":
        raise PlatformMigrationAdmissionError("M3_MIGRATION_ROOT_TRANSACTION_REQUIRED")
    original_path = connection.exec_driver_sql("SELECT pg_catalog.current_setting('search_path')").scalar_one()
    if type(original_path) is not str:
        raise PlatformMigrationAdmissionError("M3_MIGRATION_CONTEXT_INVALID")
    connection.exec_driver_sql("SET LOCAL search_path=pg_catalog")
    if connection.exec_driver_sql("""
        SELECT current_user=session_user AND current_setting('role')='none'
          AND current_setting('transaction_read_only')='off'
          AND current_setting('transaction_isolation')='read committed'
          AND EXISTS(SELECT FROM pg_catalog.pg_roles WHERE rolname=session_user AND rolsuper)
    """).scalar_one() is not True:
        raise PlatformMigrationAdmissionError("M3_BOOTSTRAP_AUTHORITY_REQUIRED")
    witness = acquire_migration_lock(connection)
    context.config.attributes[M3_MIGRATION_LOCK_KEY] = witness
    require_human_session_platform_frontier(connection, witness)
    script = ScriptDirectory.from_config(context.config)
    revisions = tuple(script.walk_revisions())
    if len(revisions) != 1 or revisions[0].revision != "0009_human_sessions" or revisions[0].down_revision is not None:
        raise PlatformMigrationAdmissionError("M3_MIGRATION_DAG_MISMATCH")
    if Path(revisions[0].path).resolve() != _EXTENSION:
        raise PlatformMigrationAdmissionError("M3_MIGRATION_DAG_MISMATCH")
    if connection.exec_driver_sql("SELECT to_regnamespace('dayu_human_session_v1')").scalar_one() is None:
        connection.exec_driver_sql(M3_BOOTSTRAP_DDL, execution_options={"no_parameters": True})
    elif connection.exec_driver_sql("SELECT to_regclass('dayu_human_session_v1.alembic_version')").scalar_one() is None:
        raise PlatformMigrationAdmissionError("M3_PARTIAL_SCHEMA_DENIED")
    context.configure(connection=connection, transaction_per_migration=False, version_table_schema="dayu_human_session_v1",
                      dayu_m3_migration_lock_witness=witness)
    migration = context.get_context()
    with context.begin_transaction():
        context.run_migrations()
    assert_migration_lock(connection, witness)
    require_human_session_platform_frontier(connection, witness)
    connection.execute(text("SELECT pg_catalog.set_config('search_path',:path,true)"), {"path": original_path})


run_migrations()
