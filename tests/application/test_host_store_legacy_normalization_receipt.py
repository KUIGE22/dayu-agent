"""补列回执的掉进程和提交结果恢复测试。"""

from __future__ import annotations

import dataclasses
import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from uuid import UUID

import pytest

from dayu.host.host_store import HostStore
from dayu.host.host_store_legacy_normalization import normalize_legacy_run_cancel_columns
from dayu.host.host_store_legacy_normalization_receipt import (
    LegacyMigrationReceiptScope,
    LegacyNormalizationReceiptError,
    prepare_legacy_run_cancel_normalization,
)
from dayu.host.host_store_schema import HostStoreSchemaError, LegacyHostStoreCatalog, identify_legacy_host_store_catalog

pytestmark = pytest.mark.unit
_RECEIPT_NAME = "legacy-predecessor-normalized.v1"
_MIGRATION_ID = UUID("7a855a08-8a5d-4c11-8280-9a6c379672fe")
_NONCE = bytes(range(32))
_PROBE_CHILD = """
import os
import sqlite3
import sys
from pathlib import Path
from uuid import UUID
from dayu.host.host_store_legacy_normalization_receipt import (
    LegacyMigrationReceiptScope, prepare_legacy_run_cancel_normalization,
)
source, evidence, lock, migration_id, nonce, operation = sys.argv[1:]
identity = Path(lock).stat()
scope = LegacyMigrationReceiptScope(
    UUID(migration_id), identity.st_dev, identity.st_ino, bytes.fromhex(nonce)
)
connection = sqlite3.connect(source, isolation_level=None)
connection.execute('BEGIN IMMEDIATE')
prepare_legacy_run_cancel_normalization(connection, Path(evidence), scope)
if operation == 'commit':
    connection.commit()
os._exit(42)
"""


@pytest.fixture
def predecessor(tmp_path: Path) -> Iterator[HostStore]:
    """创建带真实旧 run 行和独占证据目录的合成旧库。

    Args:
        tmp_path: 测试专属工作目录。

    Yields:
        已写入一条 run 的 pre-cancel 旧库。

    Raises:
        sqlite3.Error: 建库或写入某行失败。
    """
    (tmp_path / "evidence").mkdir()
    (tmp_path / "maintenance.lock").touch()
    store = HostStore(tmp_path / "legacy.sqlite")
    try:
        store.initialize_schema()
        conn = store.get_connection()
        for column in ("cancel_requested_at", "cancel_requested_reason", "cancel_reason"):
            conn.execute(f"ALTER TABLE runs DROP COLUMN {column}")
        conn.execute(
            "INSERT INTO runs(run_id, service_type, created_at, owner_pid) "
            "VALUES('synthetic_run','synthetic','2026-11-17T00:00:00Z',1)"
        )
        yield store
    finally:
        store.close()


def _scope(tmp_path: Path) -> LegacyMigrationReceiptScope:
    """取合成证据目录对应的作用域。

    Args:
        tmp_path: 测试专属工作目录。

    Returns:
        与合成锁文件身份绑定的作用域。

    Raises:
        OSError: 无法获取合成锁文件元数据。
    """
    lock = (tmp_path / "maintenance.lock").stat()
    return LegacyMigrationReceiptScope(_MIGRATION_ID, lock.st_dev, lock.st_ino, _NONCE)


@pytest.mark.parametrize("operation", ("before_commit", "commit"))
def test_process_exit_recovers_identical_receipt_and_schema(
    predecessor: HostStore, tmp_path: Path, operation: str
) -> None:
    """用真实子进程验收回执持久后 SQL 提交前后的两条恢复路径。

    Args:
        predecessor: 精确的合成历史变体。
        tmp_path: 合成旧库及证据目录。
        operation: 选择子进程是在 SQL 提交前还是提交后退出。

    Returns:
        无。

    Raises:
        AssertionError: 子进程退出位置或独立读回不符。
    """
    evidence = tmp_path / "evidence"
    source = tmp_path / "legacy.sqlite"
    child = subprocess.run(
        [
            sys.executable, "-c", _PROBE_CHILD, str(source), str(evidence),
            str(tmp_path / "maintenance.lock"), str(_MIGRATION_ID), _NONCE.hex(), operation,
        ],
        check=False,
        capture_output=True,
        timeout=10,
    )
    assert child.returncode == 42, child.stderr.decode()
    receipt = evidence / _RECEIPT_NAME
    original = receipt.read_bytes()
    receipt_identity = receipt.stat().st_ino
    conn = predecessor.get_connection()
    conn.execute("BEGIN IMMEDIATE")
    if operation == "before_commit":
        assert identify_legacy_host_store_catalog(conn) is LegacyHostStoreCatalog.PRE_RUN_CANCEL
    else:
        with pytest.raises(HostStoreSchemaError, match="HOST_STORE_MIGRATION_CONFLICT"):
            identify_legacy_host_store_catalog(conn)
    proof = prepare_legacy_run_cancel_normalization(conn, evidence, _scope(tmp_path))
    assert proof.before.catalog is LegacyHostStoreCatalog.PRE_RUN_CANCEL
    conn.commit()
    assert receipt.read_bytes() == original
    assert receipt.stat().st_ino == receipt_identity
    conn.execute("BEGIN")
    assert prepare_legacy_run_cancel_normalization(conn, evidence, _scope(tmp_path)) == proof
    conn.rollback()


def test_wrong_scope_corrupt_receipt_and_old_value_drift_do_not_normalize(
    predecessor: HostStore, tmp_path: Path
) -> None:
    """拒绝错误围栏、持久证据破坏或原有数据漂移。

    Args:
        predecessor: 精确的合成历史变体。
        tmp_path: 合成旧库及证据目录。

    Returns:
        无。

    Raises:
        AssertionError: 错误作用域或数据被误认为相同代。
    """
    evidence = tmp_path / "evidence"
    scope = _scope(tmp_path)
    conn = predecessor.get_connection()
    conn.execute("BEGIN IMMEDIATE")
    prepare_legacy_run_cancel_normalization(conn, evidence, scope)
    conn.rollback()
    receipt = evidence / _RECEIPT_NAME
    original = receipt.read_bytes()

    conn.execute("BEGIN IMMEDIATE")
    wrong_scope = dataclasses.replace(scope, fence_nonce=b"x" * 32)
    with pytest.raises(LegacyNormalizationReceiptError, match="HOST_STORE_LEGACY_NORMALIZATION_RECEIPT_INVALID"):
        prepare_legacy_run_cancel_normalization(conn, evidence, wrong_scope)
    receipt.write_bytes(original[:-1])
    with pytest.raises(LegacyNormalizationReceiptError, match="HOST_STORE_LEGACY_NORMALIZATION_RECEIPT_INVALID"):
        prepare_legacy_run_cancel_normalization(conn, evidence, scope)
    receipt.write_bytes(original)
    conn.execute("UPDATE runs SET service_type='drift'")
    with pytest.raises(LegacyNormalizationReceiptError, match="HOST_STORE_LEGACY_NORMALIZATION_RECEIPT_INVALID"):
        prepare_legacy_run_cancel_normalization(conn, evidence, scope)
    assert identify_legacy_host_store_catalog(conn) is LegacyHostStoreCatalog.PRE_RUN_CANCEL
    assert receipt.read_bytes() == original
    conn.rollback()


def test_normalized_without_receipt_fails_closed(predecessor: HostStore, tmp_path: Path) -> None:
    """中间目录必须具备持久证据才可以继续。

    Args:
        predecessor: 精确的合成历史变体。
        tmp_path: 合成旧库及证据目录。

    Returns:
        无。

    Raises:
        AssertionError: 缺少回执时没有停止。
    """
    conn = predecessor.get_connection()
    conn.execute("BEGIN IMMEDIATE")
    normalize_legacy_run_cancel_columns(conn)
    with pytest.raises(LegacyNormalizationReceiptError, match="HOST_STORE_LEGACY_NORMALIZATION_RECEIPT_REQUIRED"):
        prepare_legacy_run_cancel_normalization(conn, tmp_path / "evidence", _scope(tmp_path))
    conn.rollback()


def test_directory_fsync_failure_rolls_back_sql_and_is_retryable(
    predecessor: HostStore, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """在回执公布后目录同步失败时保留原始库，重试同步同一回执。

    Args:
        predecessor: 精确的合成历史变体。
        tmp_path: 合成旧库及证据目录。
        monkeypatch: 用来注入一次确定的目录同步故障。

    Returns:
        无。

    Raises:
        AssertionError: SQL 回滚、回执内容或重试不符。
    """
    conn = predecessor.get_connection()
    evidence = tmp_path / "evidence"
    scope = _scope(tmp_path)
    original_fsync = os.fsync
    conn.execute("BEGIN IMMEDIATE")
    with monkeypatch.context() as scoped:
        scoped.setattr(os, "fsync", _fail_second_fsync(original_fsync))
        with pytest.raises(OSError, match="directory_sync_probe"):
            prepare_legacy_run_cancel_normalization(conn, evidence, scope)
    assert identify_legacy_host_store_catalog(conn) is LegacyHostStoreCatalog.PRE_RUN_CANCEL
    assert (evidence / _RECEIPT_NAME).is_file()
    prepare_legacy_run_cancel_normalization(conn, evidence, scope)
    conn.commit()


def _fail_second_fsync(fsync: Callable[[int], None]) -> Callable[[int], None]:
    """构造仅对本回执第二次同步报错的故障注入。

    Args:
        fsync: 真实同步原语。

    Returns:
        第一次真实同步、第二次抛异常的函数。

    Raises:
        无。
    """
    calls = 0

    def injected(fd: int) -> None:
        """同步一次文件，在随后的目录同步点抛异常。

        Args:
            fd: 待同步的文件描述符。

        Returns:
            无。

        Raises:
            OSError: 命中目录同步故障。
        """
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("directory_sync_probe")
        fsync(fd)

    return injected
