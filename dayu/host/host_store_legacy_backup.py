"""维护事务中产生和重读 HostStore 旧库的 SQLite 备份和清单。"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import stat
from contextlib import closing
from dataclasses import asdict, dataclass
from pathlib import Path

from dayu.host.host_store_legacy_content import LegacyHostStoreTableRoot, _quote, _TABLES
from dayu.host.host_store_legacy_normalization import (
    LegacyRunCancelNormalizationProof,
    _NORMALIZED_CATALOG_SHA256,
    verify_normalized_legacy_run_cancel,
)
from dayu.host.host_store_legacy_normalization_receipt import (
    LegacyMigrationReceiptScope,
    _legacy_database_path,
    _publish_exclusive_file,
    _read_receipt,
    _receipt_prefix,
    _RECEIPT_NAME,
    _sync_directory,
    prepare_legacy_run_cancel_normalization,
)
from dayu.host.host_store_legacy_preflight import preflight_legacy_host_store
from dayu.host.host_store_schema import LegacyHostStoreCatalog, _catalog_sha256, _tuple_cursor

_BACKUP_INVALID = "HOST_STORE_LEGACY_PREIMAGE_INVALID"
_MISSING_MANIFEST = "HOST_STORE_LEGACY_PREIMAGE_MANIFEST_MISSING"
_NORMALIZATION_REQUIRED = "HOST_STORE_LEGACY_PREIMAGE_NORMALIZATION_REQUIRED"
_MANIFEST_NAME = "legacy-preimage-v1.json"
_BACKUP_PREFIX = "preimage-"
_STAGING_NAME = ".legacy-preimage.sqlite.staging"
_MANIFEST_MAX_BYTES = 32768


class LegacyHostStoreBackupError(RuntimeError):
    """旧库备份、安全写入范围或持久清单不符合预期。"""


@dataclass(frozen=True, slots=True)
class LegacyHostStoreBackup:
    """已核验的数据库备份和持久清单身份。"""

    database_path: Path
    database_sha256: str
    manifest_path: Path
    manifest_sha256: str


@dataclass(frozen=True, slots=True)
class _LegacySnapshot:
    """SQLite 同代备份所需的逻辑页面、精确目录和行内容。"""

    user_version: int
    writer_state_absent: bool
    page_count: int
    page_size: int
    catalog_sha256: str
    columns_sha256: str
    indexes_sha256: str
    table_roots: tuple[LegacyHostStoreTableRoot, ...]


def _snapshot(connection: sqlite3.Connection, normalization: LegacyRunCancelNormalizationProof | None) -> _LegacySnapshot:
    """在调用者的读事务中读回精确旧库快照。

    Args:
        connection: 当前 SQLite 内部读接口。
        normalization: 声明较早版本补列后的原有列证明。

    Returns:
        经过语义检查的旧表和逻辑页面元数据。

    Raises:
        LegacyHostStoreBackupError: 需要先完成旧取消列补齐。
        LegacyHostStoreSemanticError: 语义或谱系错误。
        sqlite3.Error: SQLite 读操作失败。
    """
    if normalization is None:
        roots = preflight_legacy_host_store(connection)
        if roots.catalog is not LegacyHostStoreCatalog.CURRENT_FIVE:
            raise LegacyHostStoreBackupError(_NORMALIZATION_REQUIRED)
        catalog_sha256, table_roots = roots.catalog_sha256, roots.tables
    else:
        verify_normalized_legacy_run_cancel(connection, normalization)
        catalog_sha256, table_roots = normalization.after_catalog_sha256, normalization.after_tables
    cursor = _tuple_cursor(connection)
    columns = hashlib.sha256()
    indexes = hashlib.sha256()
    for table, _ in _TABLES:
        name = _quote(table)
        columns.update(json.dumps([table, cursor.execute(f"PRAGMA main.table_xinfo({name})").fetchall()]).encode())
        for index in cursor.execute(f"PRAGMA main.index_list({name})").fetchall():
            quoted_index = _quote(index[1])
            details = cursor.execute(f"PRAGMA main.index_xinfo({quoted_index})").fetchall()
            indexes.update(json.dumps([table, index, details]).encode())
    return _LegacySnapshot(
        user_version=cursor.execute("PRAGMA main.user_version").fetchone()[0],
        writer_state_absent=True,
        page_count=cursor.execute("PRAGMA main.page_count").fetchone()[0],
        page_size=cursor.execute("PRAGMA main.page_size").fetchone()[0],
        catalog_sha256=catalog_sha256.hex(),
        columns_sha256=columns.hexdigest(),
        indexes_sha256=indexes.hexdigest(),
        table_roots=table_roots,
    )


def _file_identity(path: Path) -> tuple[int, int]:
    """读取有且只有一个链接的普通备份文件身份。

    Args:
        path: 已确定的源或备份文件。

    Returns:
        设备和 inode。

    Raises:
        LegacyHostStoreBackupError: 文件类型或链接不符。
        OSError: 无法读取路径属性。
    """
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise LegacyHostStoreBackupError(_BACKUP_INVALID)
    return info.st_dev, info.st_ino


def _read_backup(
    path: Path, source: _LegacySnapshot, normalization: LegacyRunCancelNormalizationProof | None
) -> tuple[tuple[int, int], str]:
    """重新打开 C，验证逻辑内容、完整性和物理摘要。

    Args:
        path: 待核对的已关闭备份路径。
        source: 维护事务的逻辑快照。
        normalization: 适用时携带完整补列证明。

    Returns:
        C 的文件身份和字节摘要。

    Raises:
        LegacyHostStoreBackupError: 快照或文件身份漂移。
        sqlite3.Error: 备份无法独立读回。
        OSError: 备份无法同步或读取。
    """
    identity = _file_identity(path)
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro&immutable=1", uri=True)) as conn:
        conn.execute("BEGIN")
        if (
            _snapshot(conn, normalization) != source
            or conn.execute("PRAGMA main.foreign_key_check").fetchone() is not None
            or conn.execute("PRAGMA main.integrity_check").fetchall() != [("ok",)]
        ):
            raise LegacyHostStoreBackupError(_BACKUP_INVALID)
    with path.open("rb") as stream:
        info = os.fstat(stream.fileno())
        if (info.st_dev, info.st_ino) != identity or info.st_size != source.page_count * source.page_size:
            raise LegacyHostStoreBackupError(_BACKUP_INVALID)
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        os.fsync(stream.fileno())
    return identity, digest


def _backup_progress(status: int, _remaining: int, _total: int) -> None:
    """拒绝意外的 SQLite 备份锁冲突，避免无限重试。

    Args:
        status: SQLite 最近一轮备份状态码。
        _remaining: 尚待复制的页数。
        _total: 当前逻辑库总页数。

    Returns:
        无。

    Raises:
        LegacyHostStoreBackupError: 达到 SQLite 的锁冲突分支。
    """
    if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
        raise LegacyHostStoreBackupError(_BACKUP_INVALID)


def _copy_from_read_snapshot(
    directory: Path, source_path: Path, source_identity: tuple[int, int],
    source: _LegacySnapshot, normalization: LegacyRunCancelNormalizationProof | None,
) -> tuple[Path, tuple[int, int], str]:
    """在 B 核对同一快照后使用 SQLite online backup 保存 C。

    Args:
        directory: 维护所有者独占的备份目录。
        source_path: 活跃旧库路径。
        source_identity: A 实际打开的主库身份。
        source: A 持有的逻辑快照。
        normalization: 适用时携带完整补列证明。

    Returns:
        已同步的 C 暂存路径、文件身份和字节摘要。

    Raises:
        LegacyHostStoreBackupError: 发现路径别名、布局或快照漂移。
        sqlite3.Error: SQLite 在线备份失败。
        OSError: 文件操作失败。
    """
    staging = directory / _STAGING_NAME
    # 崩溃遗留的只允许是本迁移的固定暂存文件及其 SQLite journal。
    for path in (staging, staging.with_name(staging.name + "-journal")):
        try:
            identity = _file_identity(path)
        except FileNotFoundError:
            continue
        if identity == source_identity:
            raise LegacyHostStoreBackupError(_BACKUP_INVALID)
        path.unlink()
    fd = os.open(staging, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    os.close(fd)
    try:
        with closing(sqlite3.connect(f"{source_path.as_uri()}?mode=ro", uri=True)) as reader:
            reader.execute("BEGIN")
            if _file_identity(_legacy_database_path(reader)) != source_identity or _snapshot(reader, normalization) != source:
                raise LegacyHostStoreBackupError(_BACKUP_INVALID)
            with closing(sqlite3.connect(staging)) as backup:
                reader.backup(backup, pages=128, progress=_backup_progress)
            reader.commit()
        identity, digest = _read_backup(staging, source, normalization)
        if _file_identity(source_path) != source_identity or identity == source_identity:
            raise LegacyHostStoreBackupError(_BACKUP_INVALID)
    except BaseException:
        staging.unlink()
        raise
    return staging, identity, digest


def _manifest_bytes(
    source: _LegacySnapshot, scope: LegacyMigrationReceiptScope, source_identity: tuple[int, int],
    backup_identity: tuple[int, int], backup_sha256: str, normalized_receipt_sha256: str | None,
) -> bytes:
    """将维护范围和三个已核验角色编码为固定 JSON。

    Args:
        source: 已在 A、B、C 三个角色一致读回的旧库逻辑内容。
        scope: 当前迁移和维护锁身份。
        source_identity: A 和 B 的共同文件身份。
        backup_identity: C 的文件身份。
        backup_sha256: 已关闭 C 的物理字节摘要。
        normalized_receipt_sha256: 补列回执存在时绑定其确切字节。

    Returns:
        可精确重放比较的 canonical JSON 字节。

    Raises:
        无。
    """
    snapshot_fields = asdict(source)
    snapshot_fields["table_roots"] = [
        {"table": table.table, "row_count": table.row_count, "sha256": table.sha256.hex()}
        for table in source.table_roots
    ]
    data = {
        "type": "HOST_STORE_LEGACY_PREIMAGE_V1",
        "migration_id": str(scope.migration_id),
        "lock_identity": [scope.lock_device, scope.lock_inode],
        "fence_nonce": scope.fence_nonce.hex(),
        "predecessor": (
            LegacyHostStoreCatalog.PRE_RUN_CANCEL if normalized_receipt_sha256 is not None
            else LegacyHostStoreCatalog.CURRENT_FIVE
        ),
        "normalization_receipt_sha256": normalized_receipt_sha256,
        "legacy_snapshot": snapshot_fields,
        "roles": {
            "A": {"role": "ACTIVE_LEGACY_SOURCE", "identity": source_identity, "writer_state_absent": True},
            "B": {"role": "READ_SNAPSHOT", "identity": source_identity, "writer_state_absent": True},
            "C": {"role": "LEGACY_PREIMAGE_BACKUP", "identity": backup_identity,
                  "writer_state_absent": True, "database_sha256": backup_sha256},
        },
    }
    return (json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")


def write_or_verify_legacy_host_store_backup(
    connection: sqlite3.Connection, directory: Path, scope: LegacyMigrationReceiptScope
) -> LegacyHostStoreBackup:
    """验证并持久化同一维护事务下的 SQLite 旧库前像。

    Args:
        connection: 持有 BEGIN IMMEDIATE 的源 SQLite A。调用者负责整个迁移围栏。
        directory: 维护所有者独占且与源库同文件系统的备份目录。
        scope: 经维护所有者核验的迁移和围栏身份。

    Returns:
        精确匹配的已持久化备份和清单。

    Raises:
        LegacyHostStoreBackupError: 目录、备份、源或挂起的清单不合法。
        LegacyHostStoreSemanticError: 源数据未通过迁移预检。
        sqlite3.Error: SQLite 查询或备份失败。
        OSError: 文件操作失败。
    """
    _receipt_prefix(connection, scope)
    source_path = _legacy_database_path(connection)
    source_identity = _file_identity(source_path)
    directory = directory.absolute()
    info = directory.lstat()
    if not connection.in_transaction or not stat.S_ISDIR(info.st_mode) or info.st_dev != source_identity[0]:
        raise LegacyHostStoreBackupError(_BACKUP_INVALID)

    normalization = None
    receipt_sha256 = None
    if _catalog_sha256(_tuple_cursor(connection)) == _NORMALIZED_CATALOG_SHA256:
        normalization = prepare_legacy_run_cancel_normalization(connection, directory, scope)
        receipt = _read_receipt(directory / _RECEIPT_NAME)
        if receipt is None:
            raise LegacyHostStoreBackupError(_BACKUP_INVALID)
        receipt_sha256 = hashlib.sha256(receipt).hexdigest()
    source = _snapshot(connection, normalization)
    manifest = directory / _MANIFEST_NAME
    existing = [path for path in directory.iterdir() if path.name.startswith(_BACKUP_PREFIX)]
    manifest_exists = os.path.lexists(manifest)
    if len(existing) > 1 or (manifest_exists and not existing):
        raise LegacyHostStoreBackupError(_BACKUP_INVALID)
    if existing and not manifest_exists:
        raise LegacyHostStoreBackupError(_MISSING_MANIFEST)

    if existing:
        database = existing[0]
        identity, digest = _read_backup(database, source, normalization)
        if database.name != f"{_BACKUP_PREFIX}{digest}.sqlite" or identity == source_identity:
            raise LegacyHostStoreBackupError(_BACKUP_INVALID)
    else:
        staging, identity, digest = _copy_from_read_snapshot(
            directory, source_path, source_identity, source, normalization,
        )
        database = directory / f"{_BACKUP_PREFIX}{digest}.sqlite"
        os.replace(staging, database)
        _sync_directory(directory)
    payload = _manifest_bytes(source, scope, source_identity, identity, digest, receipt_sha256)
    if manifest_exists:
        fd = os.open(manifest, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            if (
                not stat.S_ISREG(os.fstat(stream.fileno()).st_mode)
                or stream.read(_MANIFEST_MAX_BYTES + 1) != payload
            ):
                raise LegacyHostStoreBackupError(_BACKUP_INVALID)
    else:
        _publish_exclusive_file(manifest, payload)
    # 也覆盖上次清单已公布、目录同步尚未确认便退出的重开路径。
    _sync_directory(directory)
    return LegacyHostStoreBackup(database, digest, manifest, hashlib.sha256(payload).hexdigest())
