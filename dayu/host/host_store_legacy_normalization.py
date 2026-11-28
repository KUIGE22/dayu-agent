"""HostStore 旧取消列的受控补列和同快照数据证明。"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from functools import partial
from typing import ClassVar

from dayu.host.host_store_legacy_content import (
    LegacyHostStoreContentRoots,
    LegacyHostStoreTableRoot,
    LegacyRowValue,
    _open_legacy_snapshot,
    _snapshot_table_roots,
)
from dayu.host.host_store_legacy_preflight import _LegacyRow, _validate_row, preflight_legacy_host_store
from dayu.host.host_store_schema import (
    LegacyHostStoreCatalog,
    _catalog_sha256,
    _LEGACY_CATALOG_VARIANTS,
    _LEGACY_USER_VERSION,
    _tuple_cursor,
)

_RUN_CANCEL_COLUMNS = ("cancel_requested_at", "cancel_requested_reason", "cancel_reason")
_NORMALIZED_CATALOG_SHA256 = "0f55daa20290dbd280e24fe3e75053e85d704d8d23ea85ce5dac366584a1be7c"
_NORMALIZER_SAVEPOINT = "dayu_legacy_run_cancel_v1"
_PREDECESSOR_REQUIRED = "HOST_STORE_LEGACY_PRE_RUN_CANCEL_REQUIRED"
_NORMALIZATION_DRIFT = "HOST_STORE_LEGACY_PREDECESSOR_NORMALIZATION_DRIFT"


class LegacyHostStoreNormalizationError(RuntimeError):
    """旧取消列补齐失败，或读回与当前证明不一致。"""


@dataclass(frozen=True, slots=True)
class LegacyRunCancelNormalizationProof:
    """固定的前后目录及逐表证明，由持有维护锁的调用者持久化。"""

    receipt_type: ClassVar[str] = "LEGACY_PREDECESSOR_NORMALIZED_V1"
    before: LegacyHostStoreContentRoots
    after_catalog_sha256: bytes
    after_tables: tuple[LegacyHostStoreTableRoot, ...]


def _validate_normalized_row(cursor: sqlite3.Cursor, table: str, values: dict[str, LegacyRowValue]) -> None:
    """在显式证明新列为 NULL 后复用原始变体的字段校验。

    Args:
        cursor: 同一快照的父查询游标。
        table: 已匹配中间目录的旧表。
        values: 已校验存储类型的列。

    Returns:
        无。

    Raises:
        LegacyHostStoreSemanticError: 新列有值或原始语义规则失败。
        sqlite3.Error: 父查询失败。
    """
    if table == "runs":
        row = _LegacyRow(table, values)
        for column in _RUN_CANCEL_COLUMNS:
            if values[column] is not None:
                row.fail(column, "NORMALIZED_COLUMN_NOT_NULL")
        values = {column: value for column, value in values.items() if column not in _RUN_CANCEL_COLUMNS}
    _validate_row(cursor, table, values)


def _prove_normalized_snapshot(
    connection: sqlite3.Connection,
    before: LegacyHostStoreContentRoots,
) -> LegacyRunCancelNormalizationProof:
    """验证中间目录，复检旧语义，并证明每个原有字段保持原二进制表示。

    Args:
        connection: 调用者持有的同代 SQLite 快照。
        before: 补列前真实预检取得的原始内容根。

    Returns:
        包含前后目录和全量读回的补列证明。

    Raises:
        LegacyHostStoreNormalizationError: 前后目录或原有数据不一致。
        LegacyHostStoreSemanticError: 补列后数据无法按历史语义解释。
        sqlite3.Error: SQLite 读操作失败。
    """
    cursor = _open_legacy_snapshot(connection)
    if (
        before.catalog is not LegacyHostStoreCatalog.PRE_RUN_CANCEL
        or _LEGACY_CATALOG_VARIANTS.get(before.catalog_sha256.hex()) is not before.catalog
    ):
        raise LegacyHostStoreNormalizationError(_PREDECESSOR_REQUIRED)
    if (
        cursor.execute("PRAGMA main.user_version").fetchone() != (_LEGACY_USER_VERSION,)
        or _catalog_sha256(cursor) != _NORMALIZED_CATALOG_SHA256
    ):
        raise LegacyHostStoreNormalizationError(_NORMALIZATION_DRIFT)

    normalized_sha256 = bytes.fromhex(_NORMALIZED_CATALOG_SHA256)
    after = _snapshot_table_roots(
        cursor, normalized_sha256, partial(_validate_normalized_row, _tuple_cursor(connection)),
    )
    # 原始目录身份和原始列投影共同进入帧，新增 NULL 列不会掩盖原数据漂移。
    if _snapshot_table_roots(
        cursor, before.catalog_sha256, None, omitted_run_columns=_RUN_CANCEL_COLUMNS
    ) != before.tables:
        raise LegacyHostStoreNormalizationError(_NORMALIZATION_DRIFT)
    return LegacyRunCancelNormalizationProof(before, normalized_sha256, after)


def normalize_legacy_run_cancel_columns(connection: sqlite3.Connection) -> LegacyRunCancelNormalizationProof:
    """在维护所有者的写事务内预检、补列并原子读回。

    Args:
        connection: 调用者持有维护锁并已开启 BEGIN IMMEDIATE 的旧库连接。

    Returns:
        已在同事务中核验的证明。调用者决定外部写事务的提交与证明持久化。

    Raises:
        LegacyHostStoreNormalizationError: 源目录或数据不支持补列。
        LegacyHostStoreSemanticError: 源数据未通过预检或读回复检。
        sqlite3.Error: SQLite DDL、回滚或读回失败。
    """
    before = preflight_legacy_host_store(connection)
    if before.catalog is not LegacyHostStoreCatalog.PRE_RUN_CANCEL:
        raise LegacyHostStoreNormalizationError(_PREDECESSOR_REQUIRED)

    connection.execute(f"SAVEPOINT {_NORMALIZER_SAVEPOINT}")
    try:
        for column in _RUN_CANCEL_COLUMNS:
            connection.execute(f"ALTER TABLE main.runs ADD COLUMN {column} TEXT")
        proof = _prove_normalized_snapshot(connection, before)
        connection.execute(f"RELEASE {_NORMALIZER_SAVEPOINT}")
    except BaseException:
        if connection.in_transaction:
            connection.execute(f"ROLLBACK TO {_NORMALIZER_SAVEPOINT}")
            connection.execute(f"RELEASE {_NORMALIZER_SAVEPOINT}")
        raise
    return proof


def verify_normalized_legacy_run_cancel(
    connection: sqlite3.Connection, proof: LegacyRunCancelNormalizationProof
) -> None:
    """在明确的补列证明下校验源、只读快照或备份的中间目录和数据。

    Args:
        connection: 同代 SQLite 读事务连接。
        proof: 在维护锁内取得的同代补列证明。

    Returns:
        无。

    Raises:
        LegacyHostStoreNormalizationError: 库和补列证明的内容不一致。
        LegacyHostStoreSemanticError: 当前快照未通过复检。
        sqlite3.Error: SQLite 读操作失败。
    """
    if _prove_normalized_snapshot(connection, proof.before) != proof:
        raise LegacyHostStoreNormalizationError(_NORMALIZATION_DRIFT)
