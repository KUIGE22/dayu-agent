"""合成 SQLite A/B/C 备份与持久清单的行为验证。"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from uuid import UUID

import pytest

from dayu.host.host_store import HostStore
from dayu.host.host_store_legacy_backup import LegacyHostStoreBackupError, write_or_verify_legacy_host_store_backup
from dayu.host.host_store_legacy_normalization_receipt import (
    LegacyMigrationReceiptScope,
    prepare_legacy_run_cancel_normalization,
)

pytestmark = pytest.mark.unit
_MIGRATION = UUID("e9645d7f-d25c-4d96-a3c6-a2b4c9b8b4d1")
_NONCE = bytes(range(32))
_BACKUP_TRANSACTION = "BEGIN IMMEDIATE"
_PROBE_EXIT_BEFORE_MANIFEST = """
import os
import sqlite3
import sys
from pathlib import Path
from uuid import UUID
import dayu.host.host_store_legacy_backup as backup
from dayu.host.host_store_legacy_normalization_receipt import LegacyMigrationReceiptScope

def exit_before_manifest(*args):
    os._exit(43)

source, directory, lock, migration, nonce = sys.argv[1:]
identity = Path(lock).stat()
scope = LegacyMigrationReceiptScope(UUID(migration), identity.st_dev, identity.st_ino, bytes.fromhex(nonce))
connection = sqlite3.connect(source, isolation_level=None)
connection.execute('BEGIN IMMEDIATE')
backup._publish_exclusive_file = exit_before_manifest
backup.write_or_verify_legacy_host_store_backup(connection, Path(directory), scope)
"""


@pytest.fixture
def legacy(tmp_path: Path) -> Iterator[tuple[HostStore, Path, LegacyMigrationReceiptScope]]:
    """创建真实 WAL 旧库、独占证据目录和合成锁身份。

    Args:
        tmp_path: 测试专属目录。

    Yields:
        旧库、备份目录和维护作用域。

    Raises:
        sqlite3.Error: 合成源库创建失败。
    """
    directory = tmp_path / "backup"
    directory.mkdir()
    lock = tmp_path / "maintenance.lock"
    lock.touch()
    info = lock.stat()
    scope = LegacyMigrationReceiptScope(_MIGRATION, info.st_dev, info.st_ino, _NONCE)
    store = HostStore(tmp_path / "legacy.sqlite")
    try:
        store.initialize_schema()
        store.get_connection().execute(
            "INSERT INTO permits VALUES ('合成','shadow',1,0.25,NULL,'2026-11-17T00:00:00Z')"
        )
        yield store, directory, scope
    finally:
        store.close()


@pytest.mark.parametrize("normalize", (False, True))
def test_backup_is_durable_and_reopens_with_identical_manifest(
    legacy: tuple[HostStore, Path, LegacyMigrationReceiptScope], normalize: bool
) -> None:
    """两个前驱均通过持久化和精确读回，补列路径绑定其已落盘回执。

    Args:
        legacy: 合成旧库和同代备份目录。
        normalize: 是否走旧取消列补齐路径。

    Returns:
        无。

    Raises:
        AssertionError: 备份文件或清单身份不匹配。
    """
    store, directory, scope = legacy
    conn = store.get_connection()
    if normalize:
        for column in ("cancel_requested_at", "cancel_requested_reason", "cancel_reason"):
            conn.execute(f"ALTER TABLE runs DROP COLUMN {column}")
        conn.execute(_BACKUP_TRANSACTION)
        prepare_legacy_run_cancel_normalization(conn, directory, scope)
        conn.commit()
    conn.execute(_BACKUP_TRANSACTION)
    created = write_or_verify_legacy_host_store_backup(conn, directory, scope)
    source_before = conn.total_changes
    assert conn.in_transaction
    conn.rollback()
    conn.execute(_BACKUP_TRANSACTION)
    again = write_or_verify_legacy_host_store_backup(conn, directory, scope)
    assert again == created
    assert conn.total_changes == source_before
    conn.rollback()

    assert hashlib.sha256(created.database_path.read_bytes()).hexdigest() == created.database_sha256
    manifest = created.manifest_path.read_bytes()
    assert hashlib.sha256(manifest).hexdigest() == created.manifest_sha256
    data = json.loads(manifest)
    assert set(data["roles"]) == {"A", "B", "C"}
    assert all(role["writer_state_absent"] for role in data["roles"].values())
    assert data["roles"]["A"]["identity"] == data["roles"]["B"]["identity"]
    assert data["roles"]["B"]["identity"] != data["roles"]["C"]["identity"]
    assert data["roles"]["C"]["database_sha256"] == created.database_sha256
    assert data["legacy_snapshot"]["user_version"] == 0
    assert len(data["legacy_snapshot"]["table_roots"]) == 5
    if normalize:
        receipt = directory / "legacy-predecessor-normalized.v1"
        assert data["normalization_receipt_sha256"] == hashlib.sha256(receipt.read_bytes()).hexdigest()
        assert data["predecessor"] == "L0-PRE-RUN-CANCEL"
    else:
        assert data["predecessor"] == "L0-CURRENT-FIVE"
        assert data["normalization_receipt_sha256"] is None


def test_no_backup_when_a_contains_changes_unseen_by_b(
    legacy: tuple[HostStore, Path, LegacyMigrationReceiptScope]
) -> None:
    """确保未提交快照与独立连接不同步时没有公布任何备份。

    Args:
        legacy: 合成旧库和同代备份目录。

    Returns:
        无。

    Raises:
        AssertionError: B 读取不同代时仍公布了备份。
    """
    store, directory, scope = legacy
    conn = store.get_connection()
    conn.execute(_BACKUP_TRANSACTION)
    conn.execute("UPDATE permits SET lane='invisible_to_b'")
    with pytest.raises(LegacyHostStoreBackupError, match="HOST_STORE_LEGACY_PREIMAGE_INVALID"):
        write_or_verify_legacy_host_store_backup(conn, directory, scope)
    assert list(directory.iterdir()) == []
    conn.rollback()


def test_process_exit_after_database_publication_blocks_on_missing_manifest(
    legacy: tuple[HostStore, Path, LegacyMigrationReceiptScope], tmp_path: Path
) -> None:
    """子进程公布备份后立即退出，恢复仍保留文件并拒绝孤立证据。

    Args:
        legacy: 合成旧库和同代备份目录。
        tmp_path: 测试专属目录。

    Returns:
        无。

    Raises:
        AssertionError: 没有命中预期的真实进程退出点。
    """
    store, directory, scope = legacy
    child = subprocess.run(
        [
            sys.executable, "-c", _PROBE_EXIT_BEFORE_MANIFEST,
            str(tmp_path / "legacy.sqlite"), str(directory), str(tmp_path / "maintenance.lock"),
            str(_MIGRATION), _NONCE.hex(),
        ],
        check=False,
        capture_output=True,
        timeout=10,
    )
    assert child.returncode == 43, child.stderr.decode()
    only_file, = directory.iterdir()
    assert only_file.name.startswith("preimage-") and only_file.name.endswith(".sqlite")
    before = only_file.stat()
    conn = store.get_connection()
    conn.execute(_BACKUP_TRANSACTION)
    with pytest.raises(LegacyHostStoreBackupError, match="HOST_STORE_LEGACY_PREIMAGE_MANIFEST_MISSING"):
        write_or_verify_legacy_host_store_backup(conn, directory, scope)
    assert list(directory.iterdir()) == [only_file]
    assert only_file.stat().st_ino == before.st_ino
    conn.rollback()


def test_stale_temporary_file_is_removed_but_source_alias_is_rejected(
    legacy: tuple[HostStore, Path, LegacyMigrationReceiptScope], tmp_path: Path
) -> None:
    """重启清理只触及已知暂存文件，拒绝指向活跃源的链接。

    Args:
        legacy: 合成旧库和同代备份目录。
        tmp_path: 测试专属目录。

    Returns:
        无。

    Raises:
        AssertionError: 错误清理或未成功重试。
    """
    store, directory, scope = legacy
    staging = directory / ".legacy-preimage.sqlite.staging"
    staging.symlink_to(tmp_path / "legacy.sqlite")
    conn = store.get_connection()
    conn.execute(_BACKUP_TRANSACTION)
    with pytest.raises(LegacyHostStoreBackupError, match="HOST_STORE_LEGACY_PREIMAGE_INVALID"):
        write_or_verify_legacy_host_store_backup(conn, directory, scope)
    assert staging.is_symlink()
    staging.unlink()
    staging.write_bytes(b"synthetic-interrupted-copy")
    assert write_or_verify_legacy_host_store_backup(conn, directory, scope).manifest_path.is_file()
    assert not staging.exists()
    conn.rollback()


def test_changed_manifest_blocks_exact_replay(
    legacy: tuple[HostStore, Path, LegacyMigrationReceiptScope]
) -> None:
    """清单内容变动时保留数据库和原路径，拒绝重放。

    Args:
        legacy: 合成旧库和同代备份目录。

    Returns:
        无。

    Raises:
        AssertionError: 重放覆盖了已公布的前像或清单。
    """
    store, directory, scope = legacy
    conn = store.get_connection()
    conn.execute(_BACKUP_TRANSACTION)
    backup = write_or_verify_legacy_host_store_backup(conn, directory, scope)
    # 公布清单名后、删除同 inode 暂存名之前中断，精确读回仍可继续。
    interrupted_stage = directory / ".legacy-evidence-interrupted"
    interrupted_stage.hardlink_to(backup.manifest_path)
    assert write_or_verify_legacy_host_store_backup(conn, directory, scope) == backup
    interrupted_stage.unlink()
    original = backup.database_path.read_bytes()
    edited = backup.manifest_path.read_bytes() + b" "
    backup.manifest_path.write_bytes(edited)
    with pytest.raises(LegacyHostStoreBackupError, match="HOST_STORE_LEGACY_PREIMAGE_INVALID"):
        write_or_verify_legacy_host_store_backup(conn, directory, scope)
    assert backup.database_path.read_bytes() == original
    assert backup.manifest_path.read_bytes() == edited
    conn.rollback()
