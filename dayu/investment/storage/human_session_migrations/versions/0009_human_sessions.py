"""独立安装 M3 组件；原平台保持0008，不依赖安装期 Q60 对象。

Revision ID: 0009_human_sessions
Revises: M3 独立组件根；平台前驱由原迁移链保持0008。
"""

from alembic import op
from sqlalchemy import text

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.human_session_migrations.schema import M3_SCHEMA_DDL
from dayu.investment.storage.human_session_migrations import M3_MIGRATION_LOCK_KEY
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

revision = "0009_human_sessions"
down_revision = None
branch_labels = None
depends_on = None

_PREDECESSOR = text("""
 SELECT current_user=session_user AND current_setting('role')='none'
   AND current_setting('transaction_isolation')='read committed'
   AND current_setting('transaction_read_only')='off'
   AND EXISTS(SELECT FROM pg_catalog.pg_roles WHERE rolname=session_user AND rolsuper)
""")


def upgrade() -> None:
    """在同一根事务新增独立 M3；Q60 依赖延迟到决策期，不修改原平台。

    Args:
        无；由 Alembic 提供当前根连接。
    Returns:
        无。
    Raises:
        PlatformMigrationAdmissionError: 原边界、独立角色或锁身份不合法。
        DBAPIError: 新对象安装失败，交由外层根事务整体回滚。
    """
    connection = op.get_bind()
    witness = op.get_context().opts.get(M3_MIGRATION_LOCK_KEY)
    if not isinstance(witness, MigrationLockWitness):
        raise PlatformMigrationAdmissionError("M3_MIGRATION_LOCK_REQUIRED")
    assert_migration_lock(connection, witness)
    if connection.execute(_PREDECESSOR).scalar_one() is not True:
        raise PlatformMigrationAdmissionError("M3_PREDECESSOR_AUTHORITY_REQUIRED")
    connection.exec_driver_sql(M3_SCHEMA_DDL, execution_options={"no_parameters": True})
    assert_migration_lock(connection, witness)


def downgrade() -> None:
    """拒绝自动删除身份与人工决策历史。

    Args:
        无。
    Returns:
        永不返回。
    Raises:
        PlatformMigrationAdmissionError: 回退涉及审计数据，必须由 owner 单独审查。
    """
    raise PlatformMigrationAdmissionError("M3_DESTRUCTIVE_DOWNGRADE_REQUIRES_OWNER_REVIEW")
