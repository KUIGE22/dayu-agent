"""把独立 M3 Alembic 组件纳入 init；缺 verifier 配置时保持未装配。"""

from collections.abc import Mapping
import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from dayu.investment.config import DAYU_PLATFORM_POSTGRES_DSN_ENV
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.human_session_migrations.catalog import require_human_session_schema
from dayu.investment.storage.human_session_migrations import M3_MIGRATION_LOCK_KEY
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness

DAYU_HUMAN_SESSION_VERIFIER_DSN_ENV = "DAYU_HUMAN_SESSION_VERIFIER_DSN"
_VERIFIER_ROLE = "dayu_human_session_verifier"
_ROOT = Path(__file__).resolve().parents[3]
_M3_MIGRATIONS = _ROOT / "dayu/investment/storage/human_session_migrations"
_OTHER_RUNTIME_DSNS = ("DAYU_PLATFORM_APP_POSTGRES_DSN", "DAYU_O20_RECOVERY_DSN", "DAYU_O20_HOST_RELAY_DSN")
_PG_DEFAULT_PORT = 5432


def m3_alembic_config() -> Config:
    """构造独立 M3 revision 图，不携带 DSN、不改变原平台版本表。

    Args:
        无。
    Returns:
        仅包含 M3 0009、版本表留在 M3 schema 的环境配置。
    Raises:
        无。
    """
    config = Config(str(_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(_M3_MIGRATIONS))
    config.set_main_option("path_separator", "os")
    config.set_main_option("version_locations", str(_M3_MIGRATIONS / "versions"))
    return config


def upgrade_human_session_schema(connection: Connection) -> None:
    """通过 Alembic 在调用方根事务内安装或验证已安装 head，不手写旁路 DDL。

    Args:
        connection: init 或隔离测试持有的真实 PostgreSQL 根事务。
    Returns:
        无，提交权保留给调用方。
    Raises:
        PlatformMigrationAdmissionError: 连接、原历史、扩展点或权限不合法。
        DBAPIError: 迁移失败，调用方须回滚根事务。
    """
    if connection.dialect.name != "postgresql" or not connection.in_transaction() or connection.in_nested_transaction():
        raise PlatformMigrationAdmissionError("M3_MIGRATION_ROOT_TRANSACTION_REQUIRED")
    config = m3_alembic_config()
    config.attributes["connection"] = connection
    try:
        command.upgrade(config, "head")
        witness = config.attributes.get(M3_MIGRATION_LOCK_KEY)
        if not isinstance(witness, MigrationLockWitness):
            raise PlatformMigrationAdmissionError("M3_MIGRATION_LOCK_WITNESS_REQUIRED")
        require_human_session_schema(connection, witness)
    except BaseException:
        connection.rollback()
        raise


def migrate_human_sessions(environment: Mapping[str, str] = os.environ) -> bool:
    """显式配置独立 verifier 时运行包含原历史的正式 M3 Alembic 插件。

    Args:
        environment: 固定配置名的环境映射，不回显其值。
    Returns:
        实际升级或核验 M3 head 时为 True；未装配 verifier 时为 False。
    Raises:
        PlatformMigrationAdmissionError: DSN 缺失、跨库、复用身份或迁移被拒绝。
        DBAPIError: 安装失败，整笔根事务回滚。
    """
    if DAYU_HUMAN_SESSION_VERIFIER_DSN_ENV not in environment:
        return False
    try:
        verifier = make_url(environment[DAYU_HUMAN_SESSION_VERIFIER_DSN_ENV])
        bootstrap = make_url(environment[DAYU_PLATFORM_POSTGRES_DSN_ENV])
        if verifier.drivername != "postgresql+psycopg" or bootstrap.drivername != "postgresql+psycopg":
            raise ValueError
        if verifier.username != _VERIFIER_ROLE or verifier.username == bootstrap.username:
            raise ValueError
        if (verifier.host, verifier.port or _PG_DEFAULT_PORT, verifier.database) != (
            bootstrap.host, bootstrap.port or _PG_DEFAULT_PORT, bootstrap.database,
        ):
            raise ValueError
        for name in _OTHER_RUNTIME_DSNS:
            other_value = environment.get(name)
            if other_value and make_url(other_value).username == verifier.username:
                raise ValueError
    except (KeyError, ValueError, ArgumentError):
        raise PlatformMigrationAdmissionError("M3_INDEPENDENT_VERIFIER_CONFIGURATION_REQUIRED") from None
    engine = create_engine(bootstrap, hide_parameters=True)
    try:
        with engine.begin() as connection:
            upgrade_human_session_schema(connection)
    finally:
        engine.dispose()
    return True
