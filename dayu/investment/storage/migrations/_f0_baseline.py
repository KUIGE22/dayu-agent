"""在同一迁移事务绑定原八份迁移源码与 0008 关系及列身份。"""

from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import stat

from alembic.script import ScriptDirectory
from alembic.util import CommandError
from sqlalchemy.engine import Connection

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_baseline_acl import F0BaselineSchemaACL
from dayu.investment.storage.migrations._f0_baseline_relations import F0BaselineRelation, read_f0_baseline_relations
from dayu.investment.storage.migrations._f0_baseline_routines import F0BaselineRoutine
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_DRIFT = "MIGRATION_DAG_ORACLE_MISMATCH"
_VERSIONS = Path(__file__).resolve().with_name("versions")
_DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_SOURCE_FLAGS = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
_INIT = "__init__.py"


@dataclass(frozen=True, slots=True)
class HistoricalRevisionSource:
    """冻结主仓迁移的字面路径与完整源码身份。"""

    revision: str
    down_revision: str | None
    size: int
    sha256: str


# 原 Main 2ef42916d3560ac69a4f4c28d3480e3dec407021 的 Git blob 字节。
# 摘要覆盖全部源码，包括 revision、down_revision、branch_labels 和 depends_on。
_SOURCES = (
    HistoricalRevisionSource(
        "0001_platform_foundation", None, 30839,
        "9c666192ca251cf8e4153125fd5702044796eb6035a04cf050f9676007efe518",
    ),
    HistoricalRevisionSource(
        "0002_workspace_import", "0001_platform_foundation", 12063,
        "ab727e038f0f9efccaccd0c55c3aa3fbe289e72dc21356e521cedf1b08a1cc87",
    ),
    HistoricalRevisionSource(
        "0003_durable_jobs", "0002_workspace_import", 36049,
        "08c46c705f3cfe019ee69c50685f1935301a1dd6a09c9f853b01ae667b4b32b0",
    ),
    HistoricalRevisionSource(
        "0004_durable_schedules", "0003_durable_jobs", 26810,
        "6e45bfcc1890dccf5b4b675fb54d531fb81e653387932ecb041b7bc81212536e",
    ),
    HistoricalRevisionSource(
        "0005_source_connectors_health", "0004_durable_schedules", 104809,
        "90b66245012ea33eb97fa7f222b8744b48b4d9cf12a2ff5a51c9d2ff04e23b09",
    ),
    HistoricalRevisionSource(
        "0006_job_request_identity", "0005_source_connectors_health", 65099,
        "33dd4f9ba71c4aed2e167a6887979324dad1b5651f60a56b2c3bb3f75c4bd01d",
    ),
    HistoricalRevisionSource(
        "0007_strict_evidence", "0006_job_request_identity", 44136,
        "1a4197b34b7d732b48bf6f30bb78ddfc2f52468f6e8e7cbedd1763b5c0a14ce6",
    ),
    HistoricalRevisionSource(
        "0008_candidate_intake", "0007_strict_evidence", 15163,
        "4f7630abd3aba54a38de6d7558e139ab0c8571f536bff4c166ecddb63f38ec55",
    ),
)
_SOURCE_NAMES = frozenset(f"{source.revision}.py" for source in _SOURCES)
_REVISION_SUFFIXES = {".py", ".pyc", ".pyo"}


@dataclass(frozen=True, slots=True)
class F0BaselineRelations:
    """同次读取的原迁移源身份和 0008 关系身份。"""

    sources: tuple[HistoricalRevisionSource, ...]
    relations: tuple[F0BaselineRelation, ...]
    routines: tuple[F0BaselineRoutine, ...]
    schema_acl: F0BaselineSchemaACL


def _file_identity(info: os.stat_result) -> tuple[int, int, int, int, int, int]:
    """取得文件 info 的设备、inode、大小、时间戳及模式。返回身份元组，无异常。"""
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns, info.st_mode


def _check_revision_source(directory: int, source: HistoricalRevisionSource) -> None:
    """从已打开的 directory 读取 source 并核对完整摘要及实际名称身份。

    Returns:
        无。

    Raises:
        OSError: 文件打开或读取失败。
        PlatformMigrationAdmissionError: 源文件类型、长度、身份或摘要不符。
    """
    name = f"{source.revision}.py"
    descriptor = os.open(name, _SOURCE_FLAGS, dir_fd=directory)
    with os.fdopen(descriptor, "rb") as stream:
        initial = os.fstat(stream.fileno())
        if not stat.S_ISREG(initial.st_mode) or initial.st_size != source.size:
            raise PlatformMigrationAdmissionError(_DRIFT)
        content = stream.read(source.size + 1)
        if (
            len(content) != source.size or sha256(content).hexdigest() != source.sha256
            or _file_identity(initial) != _file_identity(os.fstat(stream.fileno()))
            or _file_identity(initial) != _file_identity(os.stat(name, dir_fd=directory, follow_symlinks=False))
        ):
            raise PlatformMigrationAdmissionError(_DRIFT)


def _check_historical_sources(versions: Path) -> None:
    """核对 versions 平铺目录的八份冻结迁移源文件。

    Returns:
        无。该检查绑定源码字节，执行前还需要核对实际加载闭包。

    Raises:
        PlatformMigrationAdmissionError: 版本文件集合或字节不符。
    """
    try:
        directory = os.open(versions, _DIRECTORY_FLAGS)
        try:
            initial = os.fstat(directory)
            names = frozenset(
                name for name in os.listdir(directory) if Path(name).suffix in _REVISION_SUFFIXES and name != _INIT
            )
            if names != _SOURCE_NAMES:
                raise PlatformMigrationAdmissionError(_DRIFT)
            for source in _SOURCES:
                _check_revision_source(directory, source)
            if (
                _file_identity(initial) != _file_identity(os.fstat(directory))
                or _file_identity(initial) != _file_identity(versions.stat(follow_symlinks=False))
            ):
                raise PlatformMigrationAdmissionError(_DRIFT)
        finally:
            os.close(directory)
    except OSError:
        raise PlatformMigrationAdmissionError(_DRIFT) from None


def assert_historical_migration_scripts(script: ScriptDirectory | None) -> None:
    """在允许 Alembic 处理请求前核对实际 script 目录、磁盘源和历史图头。

    Args:
        script: 当前 Alembic 环境实际持有的脚本目录。

    Returns:
        无。校验原八份迁移的磁盘源码和 Alembic 图头。执行体与加载依赖身份须另证。

    Raises:
        PlatformMigrationAdmissionError: 脚本配置、源码或迁移图偏离。
    """
    try:
        if (
            script is None or script.sourceless or script.recursive_version_locations
            or Path(script.versions).absolute() != _VERSIONS
        ):
            raise PlatformMigrationAdmissionError(_DRIFT)
        _check_historical_sources(_VERSIONS)
        actual = tuple(
            (node.revision, node.down_revision, node.branch_labels, node.dependencies, Path(node.path).absolute())
            for node in script.walk_revisions()
        )
    except (CommandError, OSError, ValueError):
        raise PlatformMigrationAdmissionError(_DRIFT) from None
    expected = tuple(
        (source.revision, source.down_revision, set(), None, _VERSIONS / f"{source.revision}.py")
        for source in reversed(_SOURCES)
    )
    if actual != expected:
        raise PlatformMigrationAdmissionError(_DRIFT)
    _check_historical_sources(_VERSIONS)


def read_f0_baseline(connection: Connection, witness: MigrationLockWitness) -> F0BaselineRelations:
    """在已持全局迁移锁的根事务中核对原源码及 0008 平台关系。

    Args:
        connection: 当前 bootstrap 连接。
        witness: 绑定同一物理连接和顶层事务的锁见证。

    Returns:
        原八份源码身份及 34 张平台表的实际关系、行类型、owner 和列身份。

    Raises:
        PlatformMigrationAdmissionError: 连接、源码、head 或平台关系目录不符。
        DBAPIError: PostgreSQL 读取失败。
    """
    assert_migration_lock(connection, witness)
    _check_historical_sources(_VERSIONS)
    catalog = read_f0_baseline_relations(connection, witness)
    _check_historical_sources(_VERSIONS)
    return F0BaselineRelations(_SOURCES, catalog.relations, catalog.routines, catalog.schema_acl)
