"""补列证明的先写回执和 SQLite 提交结果读回。"""

from __future__ import annotations

import os
import sqlite3
import stat
import struct
import tempfile
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from dayu.host.host_store_legacy_content import LegacyHostStoreContentRoots, LegacyHostStoreTableRoot, _TABLES
from dayu.host.host_store_legacy_normalization import (
    LegacyRunCancelNormalizationProof,
    _NORMALIZED_CATALOG_SHA256,
    normalize_legacy_run_cancel_columns,
    verify_normalized_legacy_run_cancel,
)
from dayu.host.host_store_schema import LegacyHostStoreCatalog, _catalog_sha256, _tuple_cursor

_RECEIPT_MAGIC = b"LEGACY_PREDECESSOR_NORMALIZED_V1\x00"
_RECEIPT_NAME = "legacy-predecessor-normalized.v1"
_RECEIPT_SAVEPOINT = "dayu_legacy_normalization_receipt_v1"
_RECEIPT_INVALID = "HOST_STORE_LEGACY_NORMALIZATION_RECEIPT_INVALID"
_RECEIPT_MISSING = "HOST_STORE_LEGACY_NORMALIZATION_RECEIPT_REQUIRED"
_BEGIN_REQUIRED = "HOST_STORE_LEGACY_NORMALIZATION_WRITE_TRANSACTION_REQUIRED"
_INODE_PAIR = struct.Struct(">QQ")
_TABLE_ROOT = struct.Struct(">Q32s")
_HASH_BYTES = 32
_ROOTS_BYTES = _HASH_BYTES + len(_TABLES) * _TABLE_ROOT.size
_PREFIX_BYTES = len(_RECEIPT_MAGIC) + 16 + 2 * _INODE_PAIR.size + _HASH_BYTES
_RECEIPT_BYTES = _PREFIX_BYTES + 2 * _ROOTS_BYTES


class LegacyNormalizationReceiptError(RuntimeError):
    """持久补列回执缺失或与维护范围或数据库不一致。"""


@dataclass(frozen=True, slots=True)
class LegacyMigrationReceiptScope:
    """由维护所有者提供的迁移和锁身份。"""

    migration_id: UUID
    lock_device: int
    lock_inode: int
    fence_nonce: bytes


def _receipt_prefix(connection: sqlite3.Connection, scope: LegacyMigrationReceiptScope) -> bytes:
    """绑定迁移、锁和 SQLite 主库实际文件身份。

    Args:
        connection: 维护所有者持有的 SQLite 连接。
        scope: 已校验的维护范围。

    Returns:
        当前范围的固定回执头。

    Raises:
        LegacyNormalizationReceiptError: 范围或源库身份不支持。
        OSError: 无法获取源文件身份。
    """
    if (
        scope.migration_id.int == 0
        or scope.lock_device < 0
        or scope.lock_inode <= 0
        or len(scope.fence_nonce) != _HASH_BYTES
        or not any(scope.fence_nonce)
    ):
        raise LegacyNormalizationReceiptError(_RECEIPT_INVALID)
    source = _legacy_database_path(connection).lstat()
    try:
        return (
            _RECEIPT_MAGIC + scope.migration_id.bytes + scope.fence_nonce
            + _INODE_PAIR.pack(scope.lock_device, scope.lock_inode)
            + _INODE_PAIR.pack(source.st_dev, source.st_ino)
        )
    except struct.error:
        raise LegacyNormalizationReceiptError(_RECEIPT_INVALID) from None


def _legacy_database_path(connection: sqlite3.Connection) -> Path:
    """在维护所有者的范围内识别 SQLite 主库的普通文件。

    Args:
        connection: 维护所有者持有的连接。

    Returns:
        SQLite 报告的主库路径。

    Raises:
        LegacyNormalizationReceiptError: 主库不可绑定到普通文件。
        OSError: 无法读取主库文件属性。
    """
    cursor = _tuple_cursor(connection)
    paths = tuple(file for _, name, file in cursor.execute("PRAGMA database_list") if name == "main")
    if len(paths) != 1 or not paths[0]:
        raise LegacyNormalizationReceiptError(_RECEIPT_INVALID)
    path = Path(paths[0])
    if not stat.S_ISREG(path.lstat().st_mode):
        raise LegacyNormalizationReceiptError(_RECEIPT_INVALID)
    return path


def _encode_roots(catalog_sha256: bytes, tables: tuple[LegacyHostStoreTableRoot, ...]) -> bytes:
    """按固定表顺序编码一组完整内容根。

    Args:
        catalog_sha256: 目录身份。
        tables: 按固定顺序排列的五表证明。

    Returns:
        固定宽度回执字段。

    Raises:
        LegacyNormalizationReceiptError: 表顺序或摘要长度错误。
    """
    if (
        len(catalog_sha256) != _HASH_BYTES
        or tuple(table.table for table in tables) != tuple(table for table, _ in _TABLES)
        or any(len(table.sha256) != _HASH_BYTES for table in tables)
    ):
        raise LegacyNormalizationReceiptError(_RECEIPT_INVALID)
    return catalog_sha256 + b"".join(_TABLE_ROOT.pack(table.row_count, table.sha256) for table in tables)


def _decode_roots(payload: bytes) -> tuple[bytes, tuple[LegacyHostStoreTableRoot, ...]]:
    """解码已校验宽度的原始目录和五个表根。

    Args:
        payload: 一组固定宽度的回执字段。

    Returns:
        目录摘要和完整表根。

    Raises:
        struct.error: 固定宽度不匹配。
    """
    return payload[:_HASH_BYTES], tuple(
        LegacyHostStoreTableRoot(table, *values)
        for (table, _), values in zip(_TABLES, _TABLE_ROOT.iter_unpack(payload[_HASH_BYTES:]), strict=True)
    )


def _read_receipt(path: Path) -> bytes | None:
    """只读获取固定大小的普通回执文件。

    Args:
        path: 当前迁移目录内的回执路径。

    Returns:
        完整回执。文件缺席返回 None。

    Raises:
        LegacyNormalizationReceiptError: 回执不是普通文件或尺寸漂移。
        OSError: 文件无法读取。
    """
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size != _RECEIPT_BYTES:
            raise LegacyNormalizationReceiptError(_RECEIPT_INVALID)
        payload = stream.read(_RECEIPT_BYTES + 1)
        if len(payload) != _RECEIPT_BYTES:
            raise LegacyNormalizationReceiptError(_RECEIPT_INVALID)
        return payload


def _publish_receipt(path: Path, payload: bytes) -> None:
    """先持久化回执内容，再原子公布文件名并同步目录。

    Args:
        path: 当前迁移目录内的回执路径。
        payload: 已绑定源库和维护范围的完整回执。

    Returns:
        无。

    Raises:
        LegacyNormalizationReceiptError: 存在不一致的同名回执。
        OSError: 持久文件或目录同步失败。
    """
    try:
        _publish_exclusive_file(path, payload)
    except FileExistsError:
        if _read_receipt(path) != payload:
            raise LegacyNormalizationReceiptError(_RECEIPT_INVALID) from None
    _sync_directory(path.parent)


def _publish_exclusive_file(path: Path, payload: bytes) -> None:
    """同步文件内容并以不覆盖现有文件的方式公布。

    Args:
        path: 同代证据目录内的目标路径。
        payload: 已经编码的恰当证据。

    Returns:
        无。调用者随后同步目录。

    Raises:
        FileExistsError: 目标已存在。
        OSError: 文件同步或公布失败。
    """
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".legacy-evidence-", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
            os.link(temporary, path)
        finally:
            temporary.unlink()


def _sync_directory(path: Path) -> None:
    """持久化证据目录的文件名变更。

    Args:
        path: 持有维护所有权的证据目录。

    Returns:
        无。

    Raises:
        OSError: 打开或同步目录失败。
    """
    directory = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def _decode_receipt(payload: bytes, prefix: bytes) -> LegacyRunCancelNormalizationProof:
    """在同一维护和文件身份下解码补列证明。

    Args:
        payload: 从持久普通文件读取的固定宽度回执。
        prefix: 当前实际作用域。

    Returns:
        可交给 SQLite 核对的补列证明。

    Raises:
        LegacyNormalizationReceiptError: 回执与当前源文件或维护范围不匹配。
    """
    if not payload.startswith(prefix):
        raise LegacyNormalizationReceiptError(_RECEIPT_INVALID)
    after_offset = _PREFIX_BYTES + _ROOTS_BYTES
    before_sha, before_tables = _decode_roots(payload[_PREFIX_BYTES:after_offset])
    after_sha, after_tables = _decode_roots(payload[after_offset:])
    before = LegacyHostStoreContentRoots(LegacyHostStoreCatalog.PRE_RUN_CANCEL, before_sha, before_tables)
    return LegacyRunCancelNormalizationProof(before, after_sha, after_tables)


def prepare_legacy_run_cancel_normalization(
    connection: sqlite3.Connection, directory: Path, scope: LegacyMigrationReceiptScope
) -> LegacyRunCancelNormalizationProof:
    """在 SQLite 提交前持久化证明，并兼容同一代重开读回。

    Args:
        connection: 维护所有者持有的 BEGIN IMMEDIATE 连接。外层事务由所有者提交。
        directory: 该迁移独占的已存在回执目录。
        scope: 已取得的迁移和维护锁身份。

    Returns:
        已持久回执对应的证明。当前 SQLite 快照已经补列并核验。

    Raises:
        LegacyNormalizationReceiptError: 无事务、回执缺失或身份或证明漂移。
        LegacyHostStoreSemanticError: 原始或补列后的旧库语义无效。
        LegacyHostStoreNormalizationError: 目录或数据证明无效。
        sqlite3.Error: SQLite 写入或读回失败。
        OSError: 回执文件操作失败。
    """
    if not connection.in_transaction:
        raise LegacyNormalizationReceiptError(_BEGIN_REQUIRED)
    prefix = _receipt_prefix(connection, scope)
    path = directory / _RECEIPT_NAME
    payload = _read_receipt(path)
    prior = _decode_receipt(payload, prefix) if payload is not None else None
    if _catalog_sha256(_tuple_cursor(connection)) == _NORMALIZED_CATALOG_SHA256:
        if prior is None:
            raise LegacyNormalizationReceiptError(_RECEIPT_MISSING)
        verify_normalized_legacy_run_cancel(connection, prior)
        return prior

    connection.execute(f"SAVEPOINT {_RECEIPT_SAVEPOINT}")
    try:
        proof = normalize_legacy_run_cancel_columns(connection)
        if prior is not None and prior != proof:
            raise LegacyNormalizationReceiptError(_RECEIPT_INVALID)
        canonical = (
            prefix + _encode_roots(proof.before.catalog_sha256, proof.before.tables)
            + _encode_roots(proof.after_catalog_sha256, proof.after_tables)
        )
        # 同名回执即使先前已经公布，也必须再次同步后才允许上层提交。
        _publish_receipt(path, canonical)
        connection.execute(f"RELEASE {_RECEIPT_SAVEPOINT}")
    except BaseException:
        if connection.in_transaction:
            connection.execute(f"ROLLBACK TO {_RECEIPT_SAVEPOINT}")
            connection.execute(f"RELEASE {_RECEIPT_SAVEPOINT}")
        raise
    return proof
