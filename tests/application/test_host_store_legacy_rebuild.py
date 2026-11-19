"""SQLite v3 重建的原列保真、故障回滚与独立提交读回。"""

from __future__ import annotations

import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from contextlib import closing
from functools import partial
from pathlib import Path
from typing import cast
from uuid import UUID

import pytest

from dayu.host import host_store_legacy_rebuild as rebuild
from dayu.host.host_store import HostStore
from dayu.host.host_store_legacy_backup import LegacyHostStoreBackupError
from dayu.host.host_store_legacy_normalization_receipt import (
    LegacyMigrationReceiptScope,
    prepare_legacy_run_cancel_normalization,
)
from dayu.host.host_store_legacy_preflight import preflight_legacy_host_store
from dayu.host.host_store_legacy_rebuild import (
    HostStoreLegacyRebuildError,
    prepare_legacy_host_store_v3_upgrade,
    verify_legacy_host_store_v3_upgrade,
)
from dayu.host.host_store_schema import (
    LegacyHostStoreCatalog,
    identify_legacy_host_store_catalog,
    initialize_host_store_v3_staging,
    verify_host_store_v3_seed,
)

pytestmark = pytest.mark.unit
_MIGRATION = UUID("419f667d-15b4-4cec-a145-9754cc9dcc08")
_NONCE = bytes(range(32))
_STAMP = "2026-11-17T00:00:00Z"
_BEGIN = "BEGIN IMMEDIATE"
_OLD_RUN_IDS = ("run_aaaaaaaaaaaa", "run_" + "b" * 32)
_PREDECESSOR_RELATIONS = (
    ("sessions", "session_id"), ("runs", "run_id"), ("pending_conversation_turns", "pending_turn_id"),
    ("reply_outbox", "delivery_id"), ("permits", "permit_id"),
)
_SqlValue = int | float | str | bytes | None
_TableSnapshot = tuple[tuple[_SqlValue, ...], ...]
_CATALOG = "SELECT type,name,tbl_name,sql FROM main.sqlite_schema ORDER BY type,name"
_PROBE_CUT = """
import os
import sqlite3
import sys
from pathlib import Path
from uuid import UUID
from dayu.host.host_store_legacy_normalization_receipt import LegacyMigrationReceiptScope
from dayu.host.host_store_legacy_rebuild import prepare_legacy_host_store_v3_upgrade

source, evidence, lock, migration, nonce, phase = sys.argv[1:]
identity = Path(lock).stat()
scope = LegacyMigrationReceiptScope(UUID(migration), identity.st_dev, identity.st_ino, bytes.fromhex(nonce))
conn = sqlite3.connect(source, isolation_level=None)
conn.execute("PRAGMA foreign_keys=ON")
conn.execute("BEGIN IMMEDIATE")
prepare_legacy_host_store_v3_upgrade(conn, Path(evidence), scope)
if phase == "after_commit":
    conn.commit()
os._exit(44)
"""


@pytest.fixture
def legacy(tmp_path: Path) -> Iterator[tuple[HostStore, Path, LegacyMigrationReceiptScope]]:
    """构造包含全部关系和带旧请求的取消终态的合成旧库。

    Args:
        tmp_path: 各测试专属的库和证据目录。

    Yields:
        合成 SQLite 源库和维护范围。

    Raises:
        sqlite3.Error: 合成数据写入失败。
    """
    directory = tmp_path / "evidence"
    directory.mkdir()
    lock = tmp_path / "maintenance.lock"
    lock.touch()
    identity = lock.stat()
    scope = LegacyMigrationReceiptScope(_MIGRATION, identity.st_dev, identity.st_ino, _NONCE)
    store = HostStore(tmp_path / "legacy.sqlite")
    try:
        store.initialize_schema()
        conn = store.get_connection()
        conn.execute(
            "INSERT INTO sessions(session_id,source,scene_name,created_at,last_activity_at) "
            "VALUES('合成会话','internal','shadow',?,?)",
            (_STAMP, _STAMP),
        )
        conn.execute(
            """
            INSERT INTO runs(run_id,session_id,service_type,scene_name,state,
                             created_at,completed_at,cancel_requested_at,cancel_requested_reason,
                             cancel_reason,owner_pid,owner_process_start_time)
            VALUES ('run_synthetic','合成会话','shadow','shadow','cancelled',
                    ?,?,?,'timeout','timeout',1,0.25)
            """,
            (_STAMP, _STAMP, _STAMP),
        )
        conn.execute(
            """
            INSERT INTO pending_conversation_turns(
                pending_turn_id,session_id,scene_name,user_text,source_run_id,
                created_at,updated_at,resumable,state
            ) VALUES ('pending','合成会话','shadow','synthetic','run_synthetic',?, ?, 1,'accepted_by_host')
            """,
            (_STAMP, _STAMP),
        )
        conn.execute(
            """
            INSERT INTO reply_outbox(
                delivery_id,delivery_key,session_id,scene_name,source_run_id,
                reply_content,state,created_at,updated_at
            ) VALUES ('delivery','key','合成会话','shadow','run_synthetic','synthetic','pending_delivery',?,?)
            """,
            (_STAMP, _STAMP),
        )
        conn.execute("INSERT INTO permits VALUES ('permit','shadow',1,0.25,NULL,?)", (_STAMP,))
        yield store, directory, scope
    finally:
        store.close()


def _predecessor_snapshot(
    connection: sqlite3.Connection, columns: dict[str, tuple[str, ...]],
) -> dict[str, _TableSnapshot]:
    """以原始列和原 storage class 独立读取五表，不混入新字段。

    Args:
        connection: 测试拥有的旧库或已重建 SQLite。
        columns: 从原真实目录读出的逐表显式列。
    Returns:
        按 binary 主键固定顺序的原值和逐列 SQLite storage class。
    Raises:
        sqlite3.Error: 合成前或后像目录缺失预期原列。
    """
    observed: dict[str, _TableSnapshot] = {}
    for table, key in _PREDECESSOR_RELATIONS:
        names = tuple(f'"{name}"' for name in columns[table])
        projected = ", ".join((*names, *(f"typeof({name})" for name in names)))
        rows = connection.execute(f'SELECT {projected} FROM main."{table}" ORDER BY "{key}" COLLATE BINARY')
        observed[table] = tuple(cast(tuple[_SqlValue, ...], tuple(row)) for row in rows)
    return observed


@pytest.mark.parametrize("normalize", (False, True))
def test_upgrade_matches_fresh_catalog_and_preserves_five_tables(
    legacy: tuple[HostStore, Path, LegacyMigrationReceiptScope], normalize: bool
) -> None:
    """两个前驱均与 fresh v3 目录及启动种子逐项一致。

    Args:
        legacy: 合成旧库及证据目录。
        normalize: 是否先恢复明确的旧取消列变体。

    Returns:
        无。

    Raises:
        AssertionError: 内容、重放或目录有偏差。
    """
    store, directory, scope = legacy
    conn = store.get_connection()
    assert tuple(conn.execute("PRAGMA journal_mode").fetchone()) == ("wal",)
    assert tuple(conn.execute("PRAGMA synchronous").fetchone()) == (2,)
    assert tuple(conn.execute("PRAGMA foreign_keys").fetchone()) == (1,)
    conn.executemany(
        "INSERT INTO runs(run_id,service_type,created_at,owner_pid,owner_process_start_time,metadata_json) "
        "VALUES(?,'shadow',?,1,?,?)",
        (
            (_OLD_RUN_IDS[0], "2026-11-17T00:00:00.250+00:00", None, '{"delivery_target":"合成"}'),
            (_OLD_RUN_IDS[1], "2026-11-17T00:00:00.250+00:00", 42.5, '{ "chat_key": "合成" }'),
        ),
    )
    if normalize:
        for column in ("cancel_requested_at", "cancel_requested_reason", "cancel_reason"):
            conn.execute(f"ALTER TABLE runs DROP COLUMN {column}")
        assert identify_legacy_host_store_catalog(conn) is LegacyHostStoreCatalog.PRE_RUN_CANCEL
    else:
        assert identify_legacy_host_store_catalog(conn) is LegacyHostStoreCatalog.CURRENT_FIVE
    original_columns = {
        table: tuple(cast(str, row[1]) for row in conn.execute(f'PRAGMA main.table_xinfo("{table}")'))
        for table, _ in _PREDECESSOR_RELATIONS
    }
    original = _predecessor_snapshot(conn, original_columns)
    if normalize:
        conn.execute(_BEGIN)
        prepare_legacy_run_cancel_normalization(conn, directory, scope)
        conn.commit()
        assert _predecessor_snapshot(conn, original_columns) == original
    conn.execute(_BEGIN)
    backup = prepare_legacy_host_store_v3_upgrade(conn, directory, scope)
    assert conn.in_transaction
    verify_host_store_v3_seed(conn)
    expected_lineage = "NONE" if normalize else "LEGACY_TERMINAL"
    assert tuple(conn.execute(
        "SELECT cancel_request_lineage,run_visibility FROM runs WHERE run_id='run_synthetic'",
    ).fetchone()) == (expected_lineage, "ORDINARY")
    assert [
        tuple(row) for row in conn.execute(
            "SELECT run_id,state,row_version,run_visibility FROM runs WHERE run_id IN (?,?) ORDER BY run_id COLLATE BINARY",
            _OLD_RUN_IDS,
        )
    ] == [(run_id, "created", 0, "ORDINARY") for run_id in _OLD_RUN_IDS]
    assert _predecessor_snapshot(conn, original_columns) == original
    expected_catalog = [tuple(row) for row in conn.execute(_CATALOG)]
    with closing(sqlite3.connect(store.db_path.with_name("fresh-catalog.sqlite"))) as fresh:
        assert fresh.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
        fresh.execute("PRAGMA synchronous=FULL")
        assert fresh.execute("PRAGMA synchronous").fetchone() == (2,)
        fresh.execute("PRAGMA foreign_keys=ON")
        fresh.execute(_BEGIN)
        initialize_host_store_v3_staging(fresh)
        assert fresh.execute(_CATALOG).fetchall() == expected_catalog
    conn.commit()
    conn.execute(_BEGIN)
    assert prepare_legacy_host_store_v3_upgrade(conn, directory, scope) == backup
    conn.rollback()


def _deny_writer_seed(
    action: int, table: str | None, _argument: str | None, _database: str | None, _origin: str | None,
) -> int:
    """用 SQLite authorizer 在已完成旧表交换后注入写者种子失败。

    Args:
        action: SQLite 操作码。
        table: SQLite 操作对象。
        _argument: SQLite 附加参数。
        _database: SQLite 数据库名。
        _origin: SQLite 语句来源。

    Returns:
        只拒绝写者种子的 SQLite 授权码。

    Raises:
        无。
    """
    return sqlite3.SQLITE_DENY if action == sqlite3.SQLITE_INSERT and table == "host_store_writer_state" else sqlite3.SQLITE_OK


def test_seed_failure_rolls_back_the_swap_and_can_retry(
    legacy: tuple[HostStore, Path, LegacyMigrationReceiptScope]
) -> None:
    """验证晚期失败后原五表、根和已公布备份仍可用于重试。

    Args:
        legacy: 合成旧库及证据目录。

    Returns:
        无。

    Raises:
        AssertionError: 晚期故障后没有恢复旧表。
    """
    store, directory, scope = legacy
    conn = store.get_connection()
    conn.execute(_BEGIN)
    before = preflight_legacy_host_store(conn)
    conn.set_authorizer(_deny_writer_seed)
    try:
        with pytest.raises(sqlite3.DatabaseError, match="not authorized"):
            prepare_legacy_host_store_v3_upgrade(conn, directory, scope)
    finally:
        conn.set_authorizer(None)
    assert preflight_legacy_host_store(conn) == before
    assert prepare_legacy_host_store_v3_upgrade(conn, directory, scope).database_path.is_file()
    conn.rollback()


def _record_first_rename(
    operations: list[int], action: int, _table: str | None, _argument: str | None,
    _database: str | None, _origin: str | None,
) -> int:
    """记录首次旧表交换是否被触及。

    Args:
        operations: 用于统计实际 SQLite ALTER 操作的列表。
        action: SQLite 操作码。
        _table: SQLite 对象名。
        _argument: SQLite 附加参数。
        _database: SQLite 数据库名。
        _origin: SQLite 语句来源。

    Returns:
        正常 SQLite 授权码。

    Raises:
        无。
    """
    if action == sqlite3.SQLITE_ALTER_TABLE:
        operations.append(action)
    return sqlite3.SQLITE_OK


@pytest.mark.parametrize("change", ("old-column", "visibility-seed"))
def test_a_valid_but_changed_copy_is_rejected_before_rename(
    legacy: tuple[HostStore, Path, LegacyMigrationReceiptScope], monkeypatch: pytest.MonkeyPatch, change: str,
) -> None:
    """在复制后注入仍合法的旧列或新种子变化，交换前停止。

    Args:
        legacy: 合成旧库及证据目录。
        monkeypatch: 用于代入含错误投影的固定 SQL。
        change: 仅变异原 lane 或可见性种子。

    Returns:
        无。

    Raises:
        AssertionError: 复制发生漂移后仍汇报成功或执行了交换。
    """
    store, directory, scope = legacy
    conn = store.get_connection()
    if change == "visibility-seed":
        conn.execute(
            "INSERT INTO runs(run_id,service_type,created_at,owner_pid) VALUES('ordinary-copy','shadow',?,1)", (_STAMP,),
        )
        bad_ddl = rebuild._COPY_DDL + "UPDATE __v3_runs SET run_visibility='PREPARATION' WHERE run_id='ordinary-copy';"
        diagnostic = r"^HOST_STORE_LEGACY_REBUILD_COPY_MISMATCH runs\.seed$"
    else:
        bad_ddl = rebuild._COPY_DDL.replace("SELECT permit_id,lane,owner_pid", "SELECT permit_id,upper(lane),owner_pid")
        diagnostic = "^HOST_STORE_LEGACY_REBUILD_COPY_MISMATCH permits$"
    conn.execute(_BEGIN)
    before = preflight_legacy_host_store(conn)
    operations: list[int] = []
    conn.set_authorizer(partial(_record_first_rename, operations))
    monkeypatch.setattr(rebuild, "_COPY_DDL", bad_ddl)
    try:
        with pytest.raises(HostStoreLegacyRebuildError, match=diagnostic):
            prepare_legacy_host_store_v3_upgrade(conn, directory, scope)
    finally:
        conn.set_authorizer(None)
    assert operations == []
    assert preflight_legacy_host_store(conn) == before
    conn.rollback()


@pytest.mark.parametrize("phase", ("before_commit", "after_commit"))
def test_child_exit_at_commit_boundary_is_resolved_by_reopen(
    legacy: tuple[HostStore, Path, LegacyMigrationReceiptScope], tmp_path: Path, phase: str
) -> None:
    """通过真实进程退出验证未提交回滚与已提交响应丢失。

    Args:
        legacy: 合成旧库及证据目录。
        tmp_path: 源文件所在的合成目录。
        phase: 子进程在 SQLite 提交前还是提交后退出。

    Returns:
        无。

    Raises:
        AssertionError: 子进程切点或重开回读与预期不符。
    """
    store, directory, scope = legacy
    source = tmp_path / "legacy.sqlite"
    child = subprocess.run(
        [
            sys.executable, "-c", _PROBE_CUT, str(source), str(directory),
            str(tmp_path / "maintenance.lock"), str(_MIGRATION), _NONCE.hex(), phase,
        ],
        check=False,
        capture_output=True,
        timeout=10,
    )
    assert child.returncode == 44, child.stderr.decode()
    if phase == "before_commit":
        conn = store.get_connection()
        conn.execute(_BEGIN)
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 0
        prepare_legacy_host_store_v3_upgrade(conn, directory, scope)
        conn.commit()
    with closing(sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True)) as reader:
        reader.execute("BEGIN")
        proof = verify_legacy_host_store_v3_upgrade(reader, directory, scope)
        assert proof.manifest_path.is_file()
        assert reader.execute("PRAGMA user_version").fetchone() == (3,)
        assert reader.execute("SELECT run_visibility,typeof(run_visibility) FROM runs").fetchall() == [("ORDINARY", "text")]


def test_confirmation_rejects_seeded_row_or_manifest_drift(
    legacy: tuple[HostStore, Path, LegacyMigrationReceiptScope]
) -> None:
    """读回要求旧列、新列和持久清单仍与 v3 seed 同代。

    Args:
        legacy: 合成旧库及证据目录。

    Returns:
        无。

    Raises:
        AssertionError: 发生漂移时仍确认成功。
    """
    store, directory, scope = legacy
    conn = store.get_connection()
    conn.execute(_BEGIN)
    backup = prepare_legacy_host_store_v3_upgrade(conn, directory, scope)
    conn.commit()
    conn.execute(_BEGIN)
    conn.execute("UPDATE sessions SET row_version=1")
    with pytest.raises(HostStoreLegacyRebuildError, match="HOST_STORE_LEGACY_REBUILD_COPY_MISMATCH sessions.seed"):
        verify_legacy_host_store_v3_upgrade(conn, directory, scope)
    conn.rollback()
    conn.execute(_BEGIN)
    backup.manifest_path.unlink()
    with pytest.raises(LegacyHostStoreBackupError, match="HOST_STORE_LEGACY_PREIMAGE_MANIFEST_MISSING"):
        verify_legacy_host_store_v3_upgrade(conn, directory, scope)
    conn.rollback()
