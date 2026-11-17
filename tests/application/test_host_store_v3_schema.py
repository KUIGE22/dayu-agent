"""在合成 SQLite 文件中核对 HostStore v3 目录、种子及旧库识别。"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path

import pytest

from dayu.host.host_store import HostStore
from dayu.host.host_store_schema import (
    HostStoreSchemaError,
    LegacyHostStoreCatalog,
    identify_legacy_host_store_catalog,
    initialize_host_store_v3_staging,
    verify_host_store_v3_catalog,
    verify_host_store_v3_seed,
)

pytestmark = pytest.mark.unit

_ESCROW_INSERT = """
INSERT INTO run_outcome_escrows(
    run_id, tenant_id, job_run_id, correlation_id, original_invocation_attempt_id,
    send_authority_id, send_authority_fence, send_authority_expires_at_utc_us,
    start_dispatch_version, sink_key_sha256, binding_fingerprint, authority_fingerprint,
    state, version, created_at_utc_us, updated_at_utc_us,
    envelope_bytes, envelope_sha256, provider_receipt_manifest_root_sha256,
    sink_receipt_bytes, sink_receipt_sha256, recovery_owner_id, recovery_fence,
    recovery_lease_until_utc_us
) VALUES (
    'run_synthetic', zeroblob(16), zeroblob(16), zeroblob(16), zeroblob(16),
    zeroblob(16), 1, 0, 0, printf('%064d',0), printf('%064d',0), printf('%064d',0),
    ?, 0, 0, 0, ?, ?, ?, ?, ?, ?, ?, ?
)
"""


@pytest.fixture
def staging(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    """提供已开启外键约束的可回滚合成文件连接。

    Args:
        tmp_path: 测试专属临时目录。

    Yields:
        事务由各测试显式开启的 SQLite 连接。

    Raises:
        sqlite3.Error: SQLite 文件创建失败。
    """
    with closing(sqlite3.connect(tmp_path / "staging.sqlite", isolation_level=None)) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        yield conn


def test_fresh_seed_persists_and_read_only_catalog_rejects_drift(staging: sqlite3.Connection) -> None:
    """建库事务提交后由独立只读连接验收，并拒绝新增目录对象。

    Args:
        staging: 合成 SQLite 文件连接。

    Returns:
        无。

    Raises:
        AssertionError: 验证结果不符。
    """
    path = Path(staging.execute("PRAGMA database_list").fetchone()[2])
    staging.execute("BEGIN IMMEDIATE")
    initialize_host_store_v3_staging(staging)
    staging.commit()

    uri = f"{path.as_uri()}?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as reader:
        reader.row_factory = sqlite3.Row
        verify_host_store_v3_seed(reader)
        with pytest.raises(HostStoreSchemaError, match="HOST_STORE_MIGRATION_CONFLICT"):
            identify_legacy_host_store_catalog(reader)
        staging.execute("CREATE VIEW unexpected AS SELECT 1")
        with pytest.raises(HostStoreSchemaError, match="HOST_STORE_MIGRATION_CONFLICT"):
            verify_host_store_v3_catalog(reader)


def test_staging_requires_open_transaction_and_rolls_back(staging: sqlite3.Connection) -> None:
    """验证启动前置条件，以及回滚同时撤销目录、种子和版本。

    Args:
        staging: 合成 SQLite 文件连接。

    Returns:
        无。

    Raises:
        AssertionError: 验证结果不符。
    """
    with pytest.raises(HostStoreSchemaError, match="HOST_STORE_V3_STAGING_TRANSACTION_REQUIRED"):
        initialize_host_store_v3_staging(staging)
    staging.execute("PRAGMA foreign_keys=OFF")
    staging.execute("BEGIN IMMEDIATE")
    with pytest.raises(HostStoreSchemaError, match="HOST_STORE_V3_STAGING_TRANSACTION_REQUIRED"):
        initialize_host_store_v3_staging(staging)
    staging.rollback()

    staging.execute("PRAGMA foreign_keys=ON")
    staging.execute("BEGIN IMMEDIATE")
    initialize_host_store_v3_staging(staging)
    assert staging.in_transaction
    with pytest.raises(HostStoreSchemaError, match="HOST_STORE_MIGRATION_CONFLICT"):
        initialize_host_store_v3_staging(staging)
    staging.rollback()
    assert staging.execute("PRAGMA user_version").fetchone() == (0,)
    assert staging.execute("SELECT name FROM sqlite_schema").fetchall() == []


def test_current_and_pre_cancel_catalogs(tmp_path: Path) -> None:
    """以真实旧 HostStore 建库并验证两个明确准入的旧结构签名。

    Args:
        tmp_path: 测试专属临时目录。

    Returns:
        无。

    Raises:
        AssertionError: 验证结果不符。
    """
    store = HostStore(tmp_path / "legacy.sqlite")
    try:
        store.initialize_schema()
        connection = store.get_connection()
        assert identify_legacy_host_store_catalog(connection) is LegacyHostStoreCatalog.CURRENT_FIVE
        connection.execute("ALTER TABLE runs DROP COLUMN cancel_requested_at")
        connection.execute("ALTER TABLE runs DROP COLUMN cancel_requested_reason")
        connection.execute("ALTER TABLE runs DROP COLUMN cancel_reason")
        assert identify_legacy_host_store_catalog(connection) is LegacyHostStoreCatalog.PRE_RUN_CANCEL
        connection.execute("DROP INDEX idx_permits_lane")
        with pytest.raises(HostStoreSchemaError, match="HOST_STORE_MIGRATION_CONFLICT"):
            identify_legacy_host_store_catalog(connection)
    finally:
        store.close()


def test_empty_nonzero_header_is_not_a_legacy_catalog(staging: sqlite3.Connection) -> None:
    """带真实 SQLite 文件头的空目录触发单独的错误码。

    Args:
        staging: 合成 SQLite 文件连接。

    Returns:
        无。

    Raises:
        AssertionError: 验证结果不符。
    """
    staging.execute("VACUUM")
    path = Path(staging.execute("PRAGMA database_list").fetchone()[2])
    assert path.stat().st_size > 0
    with pytest.raises(HostStoreSchemaError, match="HOST_STORE_NONZERO_EMPTY_HEADER_PREDECESSOR_UNSUPPORTED"):
        identify_legacy_host_store_catalog(staging)


def test_seed_requires_exact_singleton(staging: sqlite3.Connection) -> None:
    """覆盖语法合法但超出种子定义的写者行，以及写者行缺失。

    Args:
        staging: 合成 SQLite 文件连接。

    Returns:
        无。

    Raises:
        AssertionError: 验证结果不符。
    """
    staging.execute("BEGIN IMMEDIATE")
    initialize_host_store_v3_staging(staging)
    staging.execute("UPDATE host_store_writer_state SET last_transaction_sha256=printf('%064d',1)")
    with pytest.raises(HostStoreSchemaError, match="HOST_STORE_V3_SEED_DRIFT"):
        verify_host_store_v3_seed(staging)
    staging.execute("DELETE FROM host_store_writer_state")
    with pytest.raises(HostStoreSchemaError, match="HOST_STORE_V3_SEED_DRIFT"):
        verify_host_store_v3_seed(staging)


def test_escrow_hash_pairs_and_lease_require_all_members(staging: sqlite3.Connection) -> None:
    """用 SQLite 实写验证摘要对、恢复租约和种子时期的空关系。

    Args:
        staging: 合成 SQLite 文件连接。

    Returns:
        无。

    Raises:
        AssertionError: 验证结果不符。
    """
    staging.execute("BEGIN IMMEDIATE")
    initialize_host_store_v3_staging(staging)
    staging.execute(
        "INSERT INTO runs(run_id, service_type, created_at, owner_pid) "
        "VALUES ('run_synthetic','shadow','2026-11-17T00:00:00Z',1)"
    )
    digest = "a" * 64
    owner = b"x" * 16
    reserved = "RUNTIME_SLOT_RESERVED_NO_IO"
    committed = "SINK_COMMITTED"
    incomplete = (
        (reserved, b"envelope", None, None, None, None, None, None, None),
        (reserved, None, digest, None, None, None, None, None, None),
        (committed, b"envelope", digest, digest, b"receipt", None, None, None, None),
        (reserved, None, None, None, None, None, owner, None, 1),
        (reserved, None, None, None, None, None, owner, 1, None),
    )
    for values in incomplete:
        with pytest.raises(sqlite3.IntegrityError, match="CHECK constraint failed"):
            staging.execute(_ESCROW_INSERT, values)

    staging.execute(
        _ESCROW_INSERT, (committed, b"envelope", digest, digest, b"receipt", digest, owner, 1, 1)
    )
    with pytest.raises(HostStoreSchemaError, match="HOST_STORE_V3_SEED_DRIFT"):
        verify_host_store_v3_seed(staging)
