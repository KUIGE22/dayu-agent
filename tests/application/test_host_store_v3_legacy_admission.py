"""用真实 SQLite 验证 v3 文件拒绝旧 Host 路径及已打开的旧写句柄。"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from dayu.host.host_store import HostStore, LegacyHostStoreAdmissionError, create_host_store_connection, write_transaction
from dayu.host.host_store_schema import initialize_host_store_v3_staging

pytestmark = pytest.mark.unit
_BOUNDARY_INVALID = "HOST_STORE_WORKSPACE_OWNER_RUNTIME_BOUNDARY_INVALID"


def test_v3_rejects_legacy_opener_before_journal_change(tmp_path: Path) -> None:
    """真实 v3 以 DELETE 日志模式创建，旧入口拒绝且不切换模式。

    Args:
        tmp_path: 合成库目录。

    Returns:
        无。

    Raises:
        AssertionError: 旧入口修改了已切换的库。
    """
    path = tmp_path / "host.sqlite"
    with closing(sqlite3.connect(path)) as owner:
        owner.execute("PRAGMA foreign_keys=ON")
        owner.execute("BEGIN IMMEDIATE")
        initialize_host_store_v3_staging(owner)
        owner.commit()
    before = path.read_bytes()
    store = HostStore(path)
    try:
        with pytest.raises(LegacyHostStoreAdmissionError, match=_BOUNDARY_INVALID):
            store.initialize_schema()
        with pytest.raises(LegacyHostStoreAdmissionError, match=_BOUNDARY_INVALID):
            create_host_store_connection(path)
    finally:
        store.close()
    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as owner:
        assert owner.execute("PRAGMA journal_mode").fetchone() == ("delete",)


def test_old_cached_connection_and_writer_detect_current_wal_version(tmp_path: Path) -> None:
    """WAL 中的 v3 版本能阻断既有句柄读写，即使主文件仍显示旧版本。

    Args:
        tmp_path: 合成库目录。

    Returns:
        无。

    Raises:
        AssertionError: 持有旧句柄时仍能通过官方写事务。
    """
    path = tmp_path / "host.sqlite"
    store = HostStore(path)
    try:
        store.initialize_schema()
        stale = store.get_connection()
        stale.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        with closing(sqlite3.connect(path)) as cutover:
            cutover.execute("PRAGMA wal_autocheckpoint=0")
            cutover.execute("BEGIN IMMEDIATE")
            cutover.execute("PRAGMA user_version=3")
            cutover.commit()
        assert int.from_bytes(path.read_bytes()[60:64], "big") == 0
        with pytest.raises(LegacyHostStoreAdmissionError, match=_BOUNDARY_INVALID):
            store.get_connection()
        with pytest.raises(LegacyHostStoreAdmissionError, match=_BOUNDARY_INVALID):
            with write_transaction(stale):
                pytest.fail("旧写事务已被放行")
        assert not stale.in_transaction
        with pytest.raises(LegacyHostStoreAdmissionError, match=_BOUNDARY_INVALID):
            create_host_store_connection(path)
    finally:
        store.close()


def test_unknown_version_requires_explicit_migration(tmp_path: Path) -> None:
    """未知非零版本通过固定迁移错误拒绝，文件保持原样。

    Args:
        tmp_path: 合成库目录。

    Returns:
        无。

    Raises:
        AssertionError: 未知版本被自动初始化。
    """
    path = tmp_path / "host.sqlite"
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA user_version=7")
    before = path.read_bytes()
    with pytest.raises(LegacyHostStoreAdmissionError, match="HOST_STORE_MIGRATION_REQUIRED"):
        create_host_store_connection(path)
    assert path.read_bytes() == before
