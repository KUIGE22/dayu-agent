"""在合成 SQLite 库验收旧取消列补齐、回滚、快照及备份读回。"""

from __future__ import annotations

import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from contextlib import closing
from dataclasses import replace
from functools import partial
from itertools import count
from pathlib import Path

import pytest

from dayu.host.host_store import HostStore
from dayu.host.host_store_legacy_normalization import (
    LegacyHostStoreNormalizationError,
    normalize_legacy_run_cancel_columns,
    verify_normalized_legacy_run_cancel,
)
from dayu.host.host_store_legacy_preflight import LegacyHostStoreSemanticError, preflight_legacy_host_store
from dayu.host.host_store_schema import HostStoreSchemaError, LegacyHostStoreCatalog, identify_legacy_host_store_catalog

pytestmark = pytest.mark.unit
_STAMP = "2026-11-17T00:00:00Z"
_COLUMNS = ("cancel_requested_at", "cancel_requested_reason", "cancel_reason")
_PROBE_CRASH = """
import os
import sqlite3
import sys
from dayu.host.host_store_legacy_normalization import normalize_legacy_run_cancel_columns
connection = sqlite3.connect(sys.argv[1], isolation_level=None)
connection.execute('BEGIN IMMEDIATE')
normalize_legacy_run_cancel_columns(connection)
os._exit(42)
"""


@pytest.fixture
def predecessor(tmp_path: Path) -> Iterator[HostStore]:
    """在当前原始 DDL 上移除三列，构造冻结的历史变体。

    Args:
        tmp_path: 测试专属工作目录。

    Yields:
        带一条历史取消终态和一条活跃 run 的合成旧库。

    Raises:
        sqlite3.Error: 合成 SQLite 建库失败。
    """
    store = HostStore(tmp_path / "legacy.sqlite")
    try:
        store.initialize_schema()
        conn = store.get_connection()
        for column in _COLUMNS:
            conn.execute(f"ALTER TABLE runs DROP COLUMN {column}")
        conn.execute(
            "INSERT INTO runs(run_id, service_type, state, created_at, completed_at, owner_pid) "
            "VALUES('旧终态', 'shadow', 'cancelled', ?, ?, 1)",
            (_STAMP, _STAMP),
        )
        conn.execute(
            "INSERT INTO runs(run_id, service_type, created_at, owner_pid, owner_process_start_time) "
            "VALUES('raw_pending', 'shadow', ?, 1, 0.25)",
            (_STAMP,),
        )
        yield store
    finally:
        store.close()


def test_normalization_proof_matches_source_read_snapshot_and_backup(
    predecessor: HostStore, tmp_path: Path
) -> None:
    """先完成补列，再在三个物理连接上复核同一代证明。

    Args:
        predecessor: 精确的合成历史变体。
        tmp_path: 源和备份的专属目录。

    Returns:
        无。

    Raises:
        AssertionError: 原数据、锁或 A/B/C 读回存在偏差。
    """
    conn = predecessor.get_connection()
    conn.execute("BEGIN IMMEDIATE")
    before = preflight_legacy_host_store(conn)
    proof = normalize_legacy_run_cancel_columns(conn)
    assert proof.before == before
    assert proof.receipt_type == "LEGACY_PREDECESSOR_NORMALIZED_V1"
    assert proof.before.catalog_sha256 != proof.after_catalog_sha256
    assert tuple(table.row_count for table in proof.after_tables) == (0, 0, 0, 2, 0)
    rows = conn.execute(
        "SELECT cancel_requested_at, cancel_requested_reason, cancel_reason FROM runs"
    ).fetchall()
    assert [tuple(row) for row in rows] == [(None, None, None), (None, None, None)]
    with pytest.raises(HostStoreSchemaError, match="HOST_STORE_MIGRATION_CONFLICT"):
        identify_legacy_host_store_catalog(conn)
    assert conn.in_transaction
    conn.commit()

    source_path = tmp_path / "legacy.sqlite"
    backup_path = tmp_path / "backup.sqlite"
    conn.execute("BEGIN IMMEDIATE")
    verify_normalized_legacy_run_cancel(conn, proof)
    with closing(sqlite3.connect(source_path, timeout=0)) as contender:
        with pytest.raises(sqlite3.OperationalError, match="database is locked"):
            contender.execute("UPDATE runs SET service_type='competing_writer'")
    with closing(sqlite3.connect(f"{source_path.as_uri()}?mode=ro", uri=True)) as reader:
        reader.execute("BEGIN")
        verify_normalized_legacy_run_cancel(reader, proof)
        with closing(sqlite3.connect(backup_path)) as backup:
            reader.backup(backup)
    conn.rollback()
    with closing(sqlite3.connect(f"{backup_path.as_uri()}?mode=ro", uri=True)) as reopened:
        reopened.execute("BEGIN")
        verify_normalized_legacy_run_cancel(reopened, proof)


def test_proof_rejects_new_values_and_changes_to_preexisting_data(predecessor: HostStore) -> None:
    """证明回读拒绝非 NULL 新列和任何原列变化。

    Args:
        predecessor: 精确的合成历史变体。

    Returns:
        无。

    Raises:
        AssertionError: 漂移后无法定位不一致。
    """
    conn = predecessor.get_connection()
    conn.execute("BEGIN IMMEDIATE")
    proof = normalize_legacy_run_cancel_columns(conn)
    with pytest.raises(LegacyHostStoreNormalizationError, match="HOST_STORE_LEGACY_PREDECESSOR_NORMALIZATION_DRIFT"):
        verify_normalized_legacy_run_cancel(conn, replace(proof, after_catalog_sha256=bytes(32)))
    conn.execute("SAVEPOINT probe")
    conn.execute("UPDATE runs SET cancel_reason='timeout' WHERE run_id='旧终态'")
    with pytest.raises(LegacyHostStoreSemanticError, match="NORMALIZED_COLUMN_NOT_NULL"):
        verify_normalized_legacy_run_cancel(conn, proof)
    conn.execute("ROLLBACK TO probe")
    conn.execute("CREATE VIEW unexpected AS SELECT 1")
    with pytest.raises(LegacyHostStoreNormalizationError, match="HOST_STORE_LEGACY_PREDECESSOR_NORMALIZATION_DRIFT"):
        verify_normalized_legacy_run_cancel(conn, proof)
    conn.execute("ROLLBACK TO probe")
    conn.execute("UPDATE runs SET service_type='other' WHERE run_id='旧终态'")
    with pytest.raises(LegacyHostStoreNormalizationError, match="HOST_STORE_LEGACY_PREDECESSOR_NORMALIZATION_DRIFT"):
        verify_normalized_legacy_run_cancel(conn, proof)
    conn.rollback()


def _deny_second_alter(
    calls: Iterator[int], action: int, _arg1: str | None, _arg2: str | None,
    _database: str | None, _origin: str | None,
) -> int:
    """由 SQLite 在第二条 DDL 前注入拒绝。

    Args:
        calls: ALTER 次数计数器。
        action: SQLite authorizer 操作码。
        _arg1: SQLite 回调参数。
        _arg2: SQLite 回调参数。
        _database: SQLite 回调提供的库名。
        _origin: SQLite 回调提供的来源。

    Returns:
        SQLite 授权码。

    Raises:
        无。
    """
    if action == sqlite3.SQLITE_ALTER_TABLE and next(calls) == 1:
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def test_ddl_failure_rolls_back_first_alter_and_allows_retry(predecessor: HostStore) -> None:
    """在真实第二条 ALTER 失败时回滚第一条，并允许原事务重新执行。

    Args:
        predecessor: 精确的合成历史变体。

    Returns:
        无。

    Raises:
        AssertionError: 保存点没有恢复已执行的 DDL。
    """
    conn = predecessor.get_connection()
    conn.execute("BEGIN IMMEDIATE")
    before = preflight_legacy_host_store(conn)
    conn.set_authorizer(partial(_deny_second_alter, count()))
    try:
        with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
            normalize_legacy_run_cancel_columns(conn)
    finally:
        conn.set_authorizer(None)
    assert conn.in_transaction
    assert preflight_legacy_host_store(conn) == before
    assert normalize_legacy_run_cancel_columns(conn).before == before
    conn.rollback()
    assert identify_legacy_host_store_catalog(conn) is LegacyHostStoreCatalog.PRE_RUN_CANCEL


def test_bad_legacy_row_rejects_before_ddl(predecessor: HostStore) -> None:
    """对精确目录中的坏数据先失败，保留历史目录和外层事务。

    Args:
        predecessor: 精确的合成历史变体。

    Returns:
        无。

    Raises:
        AssertionError: 失败后发现旧列仍有变化。
    """
    conn = predecessor.get_connection()
    conn.execute("BEGIN IMMEDIATE")
    conn.execute("UPDATE runs SET state='bad'")
    with pytest.raises(LegacyHostStoreSemanticError, match="runs.state ENUM"):
        normalize_legacy_run_cancel_columns(conn)
    assert identify_legacy_host_store_catalog(conn) is LegacyHostStoreCatalog.PRE_RUN_CANCEL
    assert conn.in_transaction
    conn.rollback()


def test_process_exit_before_commit_leaves_the_raw_predecessor(
    predecessor: HostStore, tmp_path: Path
) -> None:
    """子进程在三条 DDL 后直接退出，独立读回仍为原始前像。

    Args:
        predecessor: 精确的合成历史变体。
        tmp_path: 源库专属目录。

    Returns:
        无。

    Raises:
        AssertionError: 子进程退出位置或 SQLite 恢复读回不符。
    """
    conn = predecessor.get_connection()
    conn.execute("BEGIN")
    before = preflight_legacy_host_store(conn)
    conn.rollback()
    source_path = tmp_path / "legacy.sqlite"
    completed = subprocess.run(
        [sys.executable, "-c", _PROBE_CRASH, str(source_path)],
        check=False,
        capture_output=True,
        timeout=10,
    )
    assert completed.returncode == 42, completed.stderr.decode()
    with closing(sqlite3.connect(f"{source_path.as_uri()}?mode=ro", uri=True)) as reader:
        reader.execute("BEGIN")
        assert preflight_legacy_host_store(reader) == before
