"""HostStore 旧库迁移的只读内容证明。"""

from __future__ import annotations

import hashlib
import math
import sqlite3
import struct
from collections.abc import Callable
from dataclasses import dataclass

from dayu.host.host_store_schema import LegacyHostStoreCatalog, _identify_legacy_catalog, _tuple_cursor

_DOMAIN = b"dayu.host-store.legacy-content-root.v1"
_GRAMMAR_VERSION = 1
_U32 = struct.Struct(">I")
_U64 = struct.Struct(">Q")
_INT64 = struct.Struct(">q")
_FLOAT64 = struct.Struct(">d")
_TABLES = (
    ("pending_conversation_turns", "pending_turn_id"),
    ("permits", "permit_id"),
    ("reply_outbox", "delivery_id"),
    ("runs", "run_id"),
    ("sessions", "session_id"),
)
_STORAGE_TAG = {"null": b"\x00", "integer": b"\x01", "real": b"\x02", "text": b"\x03", "blob": b"\x04"}
_LEGACY_CONTENT_UNREPRESENTABLE = "HOST_STORE_LEGACY_CONTENT_UNREPRESENTABLE"
_SQLITE_UTF8 = ("UTF-8",)
_Scalar = int | float | bytes | None
LegacyRowValue = str | int | float | None
_LegacyRowValidator = Callable[[str, dict[str, LegacyRowValue]], None]


@dataclass(frozen=True, slots=True)
class LegacyHostStoreTableRoot:
    """绑定单张旧表的名称、行数和内容摘要。"""

    table: str
    row_count: int
    sha256: bytes


@dataclass(frozen=True, slots=True)
class LegacyHostStoreContentRoots:
    """同一 SQLite 快照的旧库目录身份和五张表的内容摘要。"""

    catalog: LegacyHostStoreCatalog
    catalog_sha256: bytes
    tables: tuple[LegacyHostStoreTableRoot, ...]


@dataclass(frozen=True, slots=True)
class _Column:
    """匹配冻结目录后的列名、存储类型及空值约束。"""

    name: str
    storage: str
    nullable: bool


class LegacyHostStoreContentError(RuntimeError):
    """稳定的内容表示错误，不回显旧库原始行数据。"""

    def __init__(self, table: str, primary_key_sha256: str | None, column: str, reason: str) -> None:
        """构造可以绑定故障位置的内容错误。

        Args:
            table: 冻结表名。
            primary_key_sha256: 非空主键存储值的 SHA-256。无法获得主键时为 None。
            column: 冻结列名或源级监测项。
            reason: 固定语义原因。

        Returns:
            无。

        Raises:
            无。
        """
        super().__init__(f"{_LEGACY_CONTENT_UNREPRESENTABLE} {table}.{column} {reason}")
        self.table = table
        self.primary_key_sha256 = primary_key_sha256
        self.column = column
        self.reason = reason


def _length_prefixed(value: bytes) -> bytes:
    """按照 u32be 长度为域名和标识符分帧。

    Args:
        value: 冻结的 UTF-8 名称或域名。

    Returns:
        长度前缀与原字节。

    Raises:
        struct.error: 长度超出 u32。
    """
    return _U32.pack(len(value)) + value


def _quote(identifier: str) -> str:
    """为来自已经匹配的 SQLite 目录的标识符加引号。

    Args:
        identifier: 冻结的表名或列名。

    Returns:
        SQL 标识符。

    Raises:
        无。
    """
    return '"' + identifier.replace('"', '""') + '"'


def _column_payload(storage: str, value: _Scalar) -> bytes:
    """把 SQLite 读回的存储值编码为内容帧负载。

    Args:
        storage: 同一 SQLite 行的 typeof 值。
        value: 原始值。TEXT 由 SQLite 以不转码的 BLOB 投影返回。

    Returns:
        与存储类相符的无损字节。

    Raises:
        ValueError: 存储类、值、有限性或 UTF-8 不受支持。
        struct.error: 整数不能编码为 int64。
    """
    if storage == "null" and value is None:
        return b""
    if storage == "integer" and type(value) is int:
        return _INT64.pack(value)
    if storage == "real" and type(value) is float and math.isfinite(value):
        return _FLOAT64.pack(value)
    if storage == "text" and isinstance(value, bytes):
        value.decode("utf-8", errors="strict")
        return value
    if storage == "blob" and isinstance(value, bytes):
        return value
    raise ValueError("VALUE_ENCODING")


def _row_parts(
    table: str,
    columns: tuple[_Column, ...],
    row: tuple[str | _Scalar, ...],
    validate_row: _LegacyRowValidator | None,
) -> list[bytes]:
    """编码一行的各帧，并保留 SQLite 存储类与 NULL 的区别。

    Args:
        table: 已匹配的旧库表。
        columns: 冻结顺序的列信息，主键位于第一列。
        row: typeof 和值交错的 SQL 投影。
        validate_row: 可选的同快照语义校验。

    Returns:
        组成行帧的字节块，分开保存避免重新复制大字段。

    Raises:
        LegacyHostStoreContentError: 一列的存储类或实际值不能表示。
    """
    parts = [_U32.pack(len(columns))]
    decoded: dict[str, LegacyRowValue] = {}
    raw_key = row[1]
    key_digest = hashlib.sha256(raw_key).hexdigest() if isinstance(raw_key, bytes) else None
    for index, column in enumerate(columns):
        storage, value = row[2 * index: 2 * index + 2]
        if not isinstance(storage, str) or (
            storage != column.storage and (storage != "null" or not column.nullable)
        ):
            raise LegacyHostStoreContentError(table, key_digest, column.name, "STORAGE_CLASS")
        if isinstance(value, str):
            raise LegacyHostStoreContentError(table, key_digest, column.name, "VALUE_ENCODING")
        try:
            payload = _column_payload(storage, value)
        except (ValueError, struct.error):
            raise LegacyHostStoreContentError(table, key_digest, column.name, "VALUE_ENCODING") from None
        parts.extend((_length_prefixed(column.name.encode("utf-8")), _STORAGE_TAG[storage],
                      _U64.pack(len(payload)), payload))
        if validate_row is not None:
            decoded[column.name] = value.decode("utf-8") if isinstance(value, bytes) else value
    if validate_row is not None:
        validate_row(table, decoded)
    return parts


def _table_content_root(
    cursor: sqlite3.Cursor,
    table: str,
    primary_key: str,
    catalog_sha256: bytes,
    validate_row: _LegacyRowValidator | None,
    *,
    omitted_columns: tuple[str, ...] = (),
    physical_table: str | None = None,
    source_columns: tuple[_Column, ...] | None = None,
) -> LegacyHostStoreTableRoot:
    """在同一 SQLite 快照中按主键顺序计算表内容摘要。

    Args:
        cursor: 使用原生元组读回的 SQLite 游标。
        table: 已匹配的旧库表名。
        primary_key: 完整的单列主键。
        catalog_sha256: 已匹配的数据库逻辑目录 SHA-256。
        validate_row: 可选的同快照语义校验。
        omitted_columns: 仅补列前后证明允许略去已知的新列。
        physical_table: 比较重建前像时的实际表名。
        source_columns: 比较重建前像时按旧表顺序保留的列定义。

    Returns:
        按域和版本分隔的独立表内容摘要。

    Raises:
        LegacyHostStoreContentError: 目录列、行数、存储类型或值不受支持。
        sqlite3.Error: 无法执行 SQLite 读操作。
    """
    quoted_table = _quote(physical_table or table)
    all_columns = source_columns if source_columns is not None else _table_columns(cursor, table)
    columns = tuple(column for column in all_columns if column.name not in omitted_columns)
    if not columns or columns[0].name != primary_key:
        raise LegacyHostStoreContentError(table, None, primary_key, "PRIMARY_KEY")
    row_count, = cursor.execute(f"SELECT count(*) FROM main.{quoted_table}").fetchone()
    root = hashlib.sha256()
    for part in (
        _length_prefixed(_DOMAIN),
        _U32.pack(_GRAMMAR_VERSION),
        _length_prefixed(table.encode("utf-8")),
        catalog_sha256,
        _U64.pack(row_count),
    ):
        root.update(part)

    projection: list[str] = []
    for column in columns:
        field = _quote(column.name)
        storage = f"typeof({field})"
        projection.extend((storage, f"CASE {storage} WHEN 'text' THEN CAST({field} AS BLOB) ELSE {field} END"))
    sql = f"SELECT {', '.join(projection)} FROM main.{quoted_table} ORDER BY {_quote(primary_key)} COLLATE BINARY"
    observed_count = 0
    for row in cursor.execute(sql):
        parts = _row_parts(table, columns, row, validate_row)
        root.update(_U64.pack(sum(map(len, parts))))
        for part in parts:
            root.update(part)
        observed_count += 1
    if observed_count != row_count:
        raise LegacyHostStoreContentError(table, None, primary_key, "ROW_COUNT")
    return LegacyHostStoreTableRoot(table, row_count, root.digest())


def _table_columns(cursor: sqlite3.Cursor, table: str) -> tuple[_Column, ...]:
    """读取已验证 SQLite 目录中表的原始列顺序。

    Args:
        cursor: 当前快照的 SQLite 游标。
        table: 已匹配的旧表名。

    Returns:
        目录中实际的列顺序和允许存储类。

    Raises:
        sqlite3.Error: 目录无法读回。
    """
    return tuple(
        _Column(name, declared_type.lower(), not not_null and not pk_order)
        for _, name, declared_type, not_null, _, pk_order, _ in cursor.execute(
            f"PRAGMA main.table_xinfo({_quote(table)})"
        )
    )


def read_legacy_host_store_content_roots(connection: sqlite3.Connection) -> LegacyHostStoreContentRoots:
    """用同一个快照核对只读源、备份读回和恢复前像的内容。

    Args:
        connection: 迁移所有者在维护边界内持有的 SQLite 事务连接。

    Returns:
        按 UTF-8 表名排序的五个摘要。原文件页布局不参与摘要。

    Raises:
        LegacyHostStoreContentError: 缺少事务、UTF-8 身份或无损内容表示。
        HostStoreSchemaError: 旧库版本或目录不受支持。
        sqlite3.Error: SQLite 读操作失败。
    """
    return _scan_legacy_host_store(connection, None)


def _scan_legacy_host_store(
    connection: sqlite3.Connection, validate_row: _LegacyRowValidator | None
) -> LegacyHostStoreContentRoots:
    """在一个事务中扫描实际存储类型，并可先校验每行的语义。

    Args:
        connection: 迁移所有者持有的 SQLite 事务连接。
        validate_row: 可选校验。每行的 UTF-8 和存储类型已通过检查。

    Returns:
        五张表的独立摘要。

    Raises:
        LegacyHostStoreContentError: 源快照或数据表示不受支持。
        HostStoreSchemaError: 旧库版本或目录不受支持。
        sqlite3.Error: SQLite 读操作失败。
    """
    cursor = _open_legacy_snapshot(connection)
    catalog, catalog_sha256 = _identify_legacy_catalog(cursor)
    tables = _snapshot_table_roots(cursor, catalog_sha256, validate_row)
    return LegacyHostStoreContentRoots(catalog, catalog_sha256, tables)


def _open_legacy_snapshot(connection: sqlite3.Connection) -> sqlite3.Cursor:
    """检查旧库快照的事务和编码。

    Args:
        connection: 所有者持有的 SQLite 连接。

    Returns:
        同一事务的 SQLite 元组游标。

    Raises:
        LegacyHostStoreContentError: 事务未开启或数据库编码不是 UTF-8。
        sqlite3.Error: SQLite 读操作失败。
    """
    if not connection.in_transaction:
        raise LegacyHostStoreContentError("main", None, "transaction", "SNAPSHOT_REQUIRED")
    cursor = _tuple_cursor(connection)
    if cursor.execute("PRAGMA main.encoding").fetchone() != _SQLITE_UTF8:
        raise LegacyHostStoreContentError("main", None, "encoding", "UTF8_REQUIRED")
    return cursor


def _snapshot_table_roots(
    cursor: sqlite3.Cursor,
    catalog_sha256: bytes,
    validate_row: _LegacyRowValidator | None,
    *,
    omitted_run_columns: tuple[str, ...] = (),
) -> tuple[LegacyHostStoreTableRoot, ...]:
    """对已验证目录计算五表摘要。

    Args:
        cursor: 旧库快照的 SQLite 元组游标。
        catalog_sha256: 帧绑定的目录身份。
        validate_row: 可选的同快照语义校验。
        omitted_run_columns: 补列一致性证明使用的 runs 投影。

    Returns:
        五张表的独立摘要。

    Raises:
        LegacyHostStoreContentError: 数据不可无损表示。
        sqlite3.Error: SQLite 读操作失败。
    """
    return tuple(
        _table_content_root(
            cursor, table, primary_key, catalog_sha256, validate_row,
            omitted_columns=omitted_run_columns if table == "runs" else (),
        )
        for table, primary_key in _TABLES
    )
