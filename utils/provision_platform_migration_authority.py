"""由数据库迁移 operator 显式建立技术回执和外部信任锚。"""

import os
import sys
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError, SQLAlchemyError

from dayu.investment.config import (
    DAYU_PLATFORM_POSTGRES_DSN_ENV,
    DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV,
)
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._migration_authority_provision import provision_migration_authority


def main() -> int:
    """读取受控配置并运行一次显式 bootstrap。

    Args:
        无。

    Returns:
        成功提交并发布返回 0，失败或提交未知返回 1。

    Raises:
        无。已知准入和 SQLAlchemy 故障均输出安全诊断。
    """

    path = os.environ.get(DAYU_PLATFORM_SCHEMA_AUTHORITY_ANCHOR_PATH_ENV)
    if not path:
        print("MIGRATION_AUTHORITY_ANCHOR_REQUIRED", file=sys.stderr)
        return 1
    try:
        url = make_url(os.environ.get(DAYU_PLATFORM_POSTGRES_DSN_ENV, "").strip())
    except (ArgumentError, ValueError):
        print("MIGRATION_DRIVER_UNSUPPORTED", file=sys.stderr)
        return 1
    if url.drivername != "postgresql+psycopg":
        print("MIGRATION_DRIVER_UNSUPPORTED", file=sys.stderr)
        return 1
    try:
        engine = create_engine(url, hide_parameters=True)
        try:
            with engine.connect() as connection:
                provision_migration_authority(connection, Path(path))
        finally:
            engine.dispose()
    except PlatformMigrationAdmissionError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (SQLAlchemyError, OSError):
        print("MIGRATION_AUTHORITY_PROVISION_FAILED_OR_UNKNOWN", file=sys.stderr)
        return 1
    print("MIGRATION_AUTHORITY_PROVISIONED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
