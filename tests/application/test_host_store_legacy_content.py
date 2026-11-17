"""用真实合成 SQLite 快照验收旧库内容根。"""

from __future__ import annotations

import hashlib
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest

from dayu.host.host_store import HostStore
from dayu.host.host_store_legacy_content import (
    LegacyHostStoreContentError,
    _column_payload,
    read_legacy_host_store_content_roots,
)
from dayu.host.host_store_schema import HostStoreSchemaError, LegacyHostStoreCatalog

pytestmark = pytest.mark.unit
_STAMP = "2026-11-17T00:00:00Z"
_INSERT_PERMIT = "INSERT INTO permits VALUES (?, ?, ?, ?, ?, ?)"


@pytest.fixture
def legacy(tmp_path: Path) -> Iterator[HostStore]:
    """通过现有 HostStore 初始化真实的合成旧库。

    Args:
        tmp_path: 测试专属临时目录。

    Yields:
        已建表的合成 HostStore。

    Raises:
        sqlite3.Error: 旧库创建失败。
    """
    store = HostStore(tmp_path / "legacy.sqlite")
    try:
        store.initialize_schema()
        yield store
    finally:
        store.close()


def test_content_root_matches_fixed_vector_and_backup_snapshots(legacy: HostStore, tmp_path: Path) -> None:
    """核对独立编码向量，并在 A、只读 B 和实际备份 C 三个句柄读回。

    Args:
        legacy: 已建表的合成 HostStore。
        tmp_path: 测试专属临时目录。

    Returns:
        无。

    Raises:
        AssertionError: 内容或结构证明不匹配。
    """
    source_path = tmp_path / "legacy.sqlite"
    copy_path = tmp_path / "preimage.sqlite"
    source = legacy.get_connection()
    source.execute(_INSERT_PERMIT, ("Z", "合成", 7, 0.25, None, _STAMP))
    source.execute("BEGIN IMMEDIATE")
    root_a = read_legacy_host_store_content_roots(source)
    assert root_a.catalog is LegacyHostStoreCatalog.CURRENT_FIVE
    assert tuple(table.table for table in root_a.tables) == (
        "pending_conversation_turns", "permits", "reply_outbox", "runs", "sessions",
    )
    assert tuple(table.row_count for table in root_a.tables) == (0, 1, 0, 0, 0)
    assert root_a.tables[1].sha256.hex() == "bf7038f7e2a48a2099580abb97f1e38ce2a809d415df5940ed97d0228bfe99a6"

    with closing(sqlite3.connect(f"{source_path.as_uri()}?mode=ro", uri=True)) as reader:
        reader.execute("BEGIN")
        assert read_legacy_host_store_content_roots(reader) == root_a
        with closing(sqlite3.connect(copy_path)) as copy:
            reader.backup(copy)
    source.rollback()
    with closing(sqlite3.connect(f"{copy_path.as_uri()}?mode=ro", uri=True)) as copy_reader:
        copy_reader.execute("BEGIN")
        assert read_legacy_host_store_content_roots(copy_reader) == root_a


def test_table_root_distinguishes_null_from_empty_and_orders_by_binary_key(legacy: HostStore) -> None:
    """使用真实 UTF-8 主键和 NULL/空文本验证行排序与帧区分。

    Args:
        legacy: 已建表的合成 HostStore。

    Returns:
        无。

    Raises:
        AssertionError: 行顺序或内容变化处理不正确。
    """
    conn = legacy.get_connection()
    conn.execute("BEGIN IMMEDIATE")
    rows = (("é", "合成", 1, None, None, _STAMP), ("Z", "lane", 2, 1.5, "", _STAMP))
    conn.executemany(_INSERT_PERMIT, rows)
    first = read_legacy_host_store_content_roots(conn)
    conn.execute("DELETE FROM permits")
    conn.executemany(_INSERT_PERMIT, reversed(rows))
    assert read_legacy_host_store_content_roots(conn) == first
    conn.execute("UPDATE permits SET owner_boot_id = '' WHERE permit_id = 'é'")
    changed = read_legacy_host_store_content_roots(conn)
    assert changed.tables[1] != first.tables[1]
    assert changed.tables[:1] + changed.tables[2:] == first.tables[:1] + first.tables[2:]
    conn.rollback()


@pytest.mark.parametrize(
    ("column", "bad_sql", "reason"),
    (
        ("permit_id", "NULL", "STORAGE_CLASS"),
        ("lane", "x'64617975'", "STORAGE_CLASS"),
        ("lane", "CAST(x'c080' AS TEXT)", "VALUE_ENCODING"),
        ("owner_pid", "7.25", "STORAGE_CLASS"),
        ("owner_process_start_time", "1e999", "VALUE_ENCODING"),
    ),
)
def test_invalid_storage_is_locatable_and_read_only(
    legacy: HostStore, column: str, bad_sql: str, reason: str
) -> None:
    """在原五表 SQLite 中实写脏存储并核对首个拒绝位置与零写入。

    Args:
        legacy: 已建表的合成 HostStore。
        column: 被破坏的冻结列。
        bad_sql: 测试专用 SQLite 字面量。
        reason: 预期的稳定诊断原因。

    Returns:
        无。

    Raises:
        AssertionError: 错误定位或零写入验证失败。
    """
    conn = legacy.get_connection()
    conn.execute("BEGIN IMMEDIATE")
    conn.execute(_INSERT_PERMIT, ("Z", "shadow", 7, 0.25, None, _STAMP))
    conn.execute(f"UPDATE permits SET {column} = {bad_sql}")
    before = conn.total_changes
    with pytest.raises(LegacyHostStoreContentError, match="HOST_STORE_LEGACY_CONTENT_UNREPRESENTABLE") as error:
        read_legacy_host_store_content_roots(conn)
    assert error.value.table == "permits"
    assert error.value.column == column
    assert error.value.reason == reason
    assert error.value.primary_key_sha256 == (None if column == "permit_id" else hashlib.sha256(b"Z").hexdigest())
    assert conn.total_changes == before
    conn.rollback()


def test_requires_transaction_and_supports_exact_pre_cancel_catalog(legacy: HostStore) -> None:
    """验证事务门和明确支持的无取消列旧库变体。

    Args:
        legacy: 已建表的合成 HostStore。

    Returns:
        无。

    Raises:
        AssertionError: 事务门或旧库目录身份不符。
    """
    conn = legacy.get_connection()
    with pytest.raises(LegacyHostStoreContentError, match="SNAPSHOT_REQUIRED"):
        read_legacy_host_store_content_roots(conn)
    conn.execute("BEGIN IMMEDIATE")
    current = read_legacy_host_store_content_roots(conn)
    cancel_columns = ("cancel_requested_at", "cancel_requested_reason", "cancel_reason")
    for name in cancel_columns:
        conn.execute(f"ALTER TABLE runs DROP COLUMN {name}")
    pre_cancel = read_legacy_host_store_content_roots(conn)
    assert pre_cancel.catalog is LegacyHostStoreCatalog.PRE_RUN_CANCEL
    assert pre_cancel.catalog_sha256 != current.catalog_sha256
    assert pre_cancel.tables != current.tables
    for name in cancel_columns:
        conn.execute(f"ALTER TABLE runs ADD COLUMN {name} TEXT")
    # SQLite 将列加在末尾。这个中间目录不能被当作第三种可直接准入的旧库。
    with pytest.raises(HostStoreSchemaError, match="HOST_STORE_MIGRATION_CONFLICT"):
        read_legacy_host_store_content_roots(conn)
    conn.rollback()


def test_real_encoder_preserves_observed_negative_zero() -> None:
    """REAL 编码保留读回值中的符号位，且与整数的负载不同。

    Returns:
        无。

    Raises:
        AssertionError: REAL 符号位或存储类型不符。
    """
    assert _column_payload("real", -0.0) == bytes.fromhex("8000000000000000")
    assert _column_payload("real", 0.0) == bytes(8)
    assert _column_payload("integer", -1) == bytes.fromhex("ffffffffffffffff")
