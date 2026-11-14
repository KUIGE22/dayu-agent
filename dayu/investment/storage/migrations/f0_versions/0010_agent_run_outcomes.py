"""安装或回退候选 F0 Job 关联与结果存储。"""

from dayu.investment.storage.migrations._f0_alembic_operation import F0AlembicOperation

revision = "0010_agent_run_outcomes"
down_revision = "0008_candidate_intake"
branch_labels = None
depends_on = None


def upgrade(f0: F0AlembicOperation) -> None:
    """在 Alembic 根事务内安装候选对象；准入或 DDL 失败时传播异常。"""
    f0.upgrade()


def downgrade(f0: F0AlembicOperation) -> None:
    """在 Alembic 根事务内执行空库逆迁移；准入或 DDL 失败时传播异常。"""
    f0.downgrade()
