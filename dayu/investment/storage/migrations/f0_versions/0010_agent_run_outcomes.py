"""安装或回退候选 F0 Job 关联与结果存储。"""

from alembic import op

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_alembic_operation import current_f0_alembic_operation

revision = "0010_agent_run_outcomes"
down_revision = "0008_candidate_intake"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """在 Alembic 根事务内安装候选对象；准入或 DDL 失败时传播异常。"""
    operation = current_f0_alembic_operation(op.get_bind())
    if operation is None:
        raise PlatformMigrationAdmissionError("MIGRATION_AUTHORITY_IDENTITY_CONFLICT")
    operation.upgrade()


def downgrade() -> None:
    """在 Alembic 根事务内执行空库逆迁移；准入或 DDL 失败时传播异常。"""
    operation = current_f0_alembic_operation(op.get_bind())
    if operation is None:
        raise PlatformMigrationAdmissionError("MIGRATION_AUTHORITY_IDENTITY_CONFLICT")
    operation.downgrade()
