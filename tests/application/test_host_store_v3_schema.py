"""在合成 SQLite 文件中核对 HostStore v3 目录、种子及旧库识别。"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from uuid import UUID

import pytest

from dayu.host.host_store import HostStore, LegacyHostStoreAdmissionError, create_host_store_connection
from dayu.host.host_store_legacy_normalization_receipt import LegacyMigrationReceiptScope
from dayu.host.host_store_legacy_rebuild import prepare_legacy_host_store_v3_upgrade, verify_legacy_host_store_v3_upgrade
from dayu.host.host_store_v3_operation_contracts import HostStoreOperationReadError, HostStoreSchemaVerifyRequestV3
from dayu.host.host_store_schema import (
    HostStoreSchemaError,
    LegacyHostStoreCatalog,
    identify_legacy_host_store_catalog,
    initialize_host_store_v3_staging,
    verify_host_store_v3_catalog,
    verify_host_store_v3_seed,
    _HOST_STORE_V3_FINAL_DDL,
    _HOST_STORE_V3_LEGACY_TABLES_DDL,
)
from dayu.packaging.host_store_v3.runtime_broker_handlers import _verify_schema_v3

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


_STAMP = "2026-01-02T03:04:05Z"
_VISIBILITY_TRANSITION_INVALID = "^HOST_STORE_RUN_VISIBILITY_TRANSITION_INVALID$"
_OLD_V3_CATALOG_SHA256 = "da0047f565e8daa3906af65ed78120ec39e7ca7bb0e31385e901ec0ea42988d1"
_VISIBILITY_V3_CATALOG_SHA256 = "c07bd62f895316d65bce8341c9cdd61ffe299a1c0e51ea0b78c1706a555db750"
_CURRENT_V3_CATALOG_SHA256 = "b7f5cb376bf3a3aab0b6395fbfeeed85437c79a95254ca7c46ff7364060ca626"
_CATALOG = "SELECT type,name,tbl_name,sql FROM main.sqlite_schema ORDER BY type,name"
_INSERT_RUN = "INSERT INTO main.runs(run_id,service_type,created_at,owner_pid) VALUES(?,'shadow',?,1)"
_INSERT_VISIBILITY = (
    "INSERT INTO main.runs(run_id,service_type,created_at,owner_pid,run_visibility,state,row_version) "
    "VALUES(?,'shadow',?,1,?,?,?)"
)
_PROMOTE = (
    "UPDATE main.runs SET run_visibility='OUTCOME_VISIBLE',state='running',row_version=1,started_at=? "
    "WHERE run_id=? AND run_visibility='PREPARATION' AND state='created' AND row_version=0"
)


def _catalog_sha256(connection: sqlite3.Connection) -> str:
    """独立复算实际主库目录的规范摘要。

    Args:
        connection: 合成 SQLite 连接。
    Returns:
        目录四元组的 SHA-256。
    Raises:
        sqlite3.Error: 目录读取失败。
    """
    rows = connection.execute(_CATALOG).fetchall()
    return sha256(json.dumps(rows, ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()


def _visibility_stage(staging: sqlite3.Connection) -> Path:
    """在真正 WAL/FULL/FK 环境初始化并提交空 V3 候选。

    Args:
        staging: 测试专有空文件连接。
    Returns:
        从 SQLite 确认的文件路径。
    Raises:
        AssertionError 或 sqlite3.Error: 模式或实际初始化失败。
    """
    assert staging.execute("PRAGMA journal_mode=WAL").fetchone() == ("wal",)
    staging.execute("PRAGMA synchronous=FULL")
    assert staging.execute("PRAGMA synchronous").fetchone() == (2,)
    assert staging.execute("PRAGMA foreign_keys").fetchone() == (1,)
    staging.execute("BEGIN IMMEDIATE")
    initialize_host_store_v3_staging(staging)
    staging.commit()
    return Path(staging.execute("PRAGMA database_list").fetchone()[2])


def test_run_visibility_native_facts_and_preactivation_seed(staging: sqlite3.Connection) -> None:
    """真实 V3 新目录只增加列和两个触发器，孤立隐藏父关闭 seed。

    Args:
        staging: 测试专有的合成 SQLite 文件。
    Returns:
        无。
    Raises:
        AssertionError: 物理目录、默认值、隐藏标识或只读投影漂移。
    """
    _visibility_stage(staging)
    assert _catalog_sha256(staging) == _CURRENT_V3_CATALOG_SHA256
    assert len(staging.execute(_CATALOG).fetchall()) == 59
    columns = staging.execute("PRAGMA main.table_xinfo(runs)").fetchall()
    assert len(columns) == 20 and columns[-1] == (19, "run_visibility", "TEXT", 1, "'ORDINARY'", 0, 0)
    assert staging.execute("PRAGMA main.foreign_key_list(run_outcome_escrows)").fetchall() == [
        (0, 0, "runs", "run_id", "run_id", "NO ACTION", "RESTRICT", "NONE"),
    ]
    staging.execute("BEGIN IMMEDIATE")
    staging.execute(_INSERT_RUN, ("run_aaaaaaaaaaaa", _STAMP))
    staging.execute(_INSERT_VISIBILITY, ("run_" + "a" * 32, _STAMP, "ORDINARY", "created", 0))
    assert staging.execute(
        "SELECT DISTINCT run_visibility,typeof(run_visibility),state,row_version FROM main.runs",
    ).fetchall() == [("ORDINARY", "text", "created", 0)]
    verify_host_store_v3_seed(staging)
    for visibility, state, version in (
        (None, "created", 0), (1, "created", 0), (b"ORDINARY", "created", 0), ("ordinary", "created", 0),
        ("PREPARATION", "running", 0), ("PREPARATION", "created", 1),
    ):
        with pytest.raises(sqlite3.IntegrityError):
            staging.execute(_INSERT_VISIBILITY, ("bad", _STAMP, visibility, state, version))
    staging.execute(_INSERT_VISIBILITY, ("hidden", _STAMP, "PREPARATION", "created", 0))
    staging.commit()
    assert staging.execute("SELECT count(*) FROM main.run_outcome_escrows").fetchone() == (0,)
    verify_host_store_v3_catalog(staging)
    with pytest.raises(HostStoreSchemaError, match="^HOST_STORE_V3_SEED_DRIFT$"):
        verify_host_store_v3_seed(staging)
    staging.execute("PRAGMA query_only=ON")
    staging.execute("BEGIN")
    result = _verify_schema_v3(staging, HostStoreSchemaVerifyRequestV3())
    assert result.catalog_sha256.hex() == _CURRENT_V3_CATALOG_SHA256
    staging.rollback()


def test_run_visibility_native_parent_fk_and_one_way_transition(staging: sqlite3.Connection) -> None:
    """使用实际 FK 与触发器检查父行及 COLLECTING 前提的同事务转移。

    Args:
        staging: 测试专有 SQLite。
    Returns:
        无。
    Raises:
        AssertionError: 不合法的出生或转移被接受，或失败事务留下部分状态。
    """
    path = _visibility_stage(staging)
    staging.execute(_INSERT_RUN, ("ordinary", _STAMP))
    args = ("RUNTIME_SLOT_RESERVED_NO_IO", None, None, None, None, None, None, None, None)
    with pytest.raises(sqlite3.IntegrityError) as fk:
        staging.execute(_ESCROW_INSERT, args)
    assert fk.value.sqlite_errorname == "SQLITE_CONSTRAINT_FOREIGNKEY"
    assert staging.execute("SELECT count(*) FROM main.run_outcome_escrows").fetchone() == (0,)
    with pytest.raises(sqlite3.IntegrityError, match=_VISIBILITY_TRANSITION_INVALID) as direct:
        staging.execute(_INSERT_VISIBILITY, ("direct", _STAMP, "OUTCOME_VISIBLE", "running", 1))
    assert direct.value.sqlite_errorname == "SQLITE_CONSTRAINT_TRIGGER"
    for value in ("PREPARATION", "OUTCOME_VISIBLE"):
        with pytest.raises(sqlite3.IntegrityError, match=_VISIBILITY_TRANSITION_INVALID):
            staging.execute("UPDATE main.runs SET run_visibility=? WHERE run_id='ordinary'", (value,))
    staging.execute("BEGIN IMMEDIATE")
    staging.execute(_INSERT_VISIBILITY, ("run_synthetic", _STAMP, "PREPARATION", "created", 0))
    staging.execute(_ESCROW_INSERT, args)
    with pytest.raises(sqlite3.IntegrityError, match=_VISIBILITY_TRANSITION_INVALID) as wrong_class:
        staging.execute("UPDATE main.runs SET run_visibility='ORDINARY' WHERE run_id='run_synthetic'")
    assert wrong_class.value.sqlite_errorname == "SQLITE_CONSTRAINT_TRIGGER"
    with pytest.raises(sqlite3.IntegrityError, match=_VISIBILITY_TRANSITION_INVALID) as early:
        staging.execute(_PROMOTE, (_STAMP, "run_synthetic"))
    assert early.value.sqlite_errorname == "SQLITE_CONSTRAINT_TRIGGER"
    staging.execute(
        "UPDATE main.run_outcome_escrows SET state='SEND_INTENT_COMMITTED',version=8 WHERE run_id='run_synthetic'",
    )
    with pytest.raises(sqlite3.IntegrityError, match=_VISIBILITY_TRANSITION_INVALID):
        staging.execute(_PROMOTE, (_STAMP, "run_synthetic"))
    staging.commit()

    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as reader:
        reader.execute("BEGIN")
        assert reader.execute(
            "SELECT run_visibility,state,row_version FROM main.runs WHERE run_id='run_synthetic'",
        ).fetchone() == ("PREPARATION", "created", 0)
        staging.execute("BEGIN IMMEDIATE")
        staging.execute(
            "UPDATE main.run_outcome_escrows SET state='COLLECTING',version=9 WHERE run_id='run_synthetic'",
        )
        for invalid in (
            "UPDATE main.runs SET run_visibility='OUTCOME_VISIBLE',state='running',row_version=2 WHERE run_id='run_synthetic'",
            "UPDATE main.runs SET run_visibility='OUTCOME_VISIBLE',state='running',row_version=1,"
            "run_id='wrong-id' WHERE run_id='run_synthetic'",
        ):
            with pytest.raises(sqlite3.IntegrityError, match=_VISIBILITY_TRANSITION_INVALID):
                staging.execute(invalid)
        assert staging.execute(_PROMOTE, (_STAMP, "run_synthetic")).rowcount == 1
        staging.rollback()
        assert reader.execute("SELECT state,version FROM main.run_outcome_escrows").fetchone() == ("SEND_INTENT_COMMITTED", 8)
        assert staging.execute(
            "SELECT run_visibility,state,row_version FROM main.runs WHERE run_id='run_synthetic'",
        ).fetchone() == ("PREPARATION", "created", 0)
        staging.execute("BEGIN IMMEDIATE")
        staging.execute(
            "UPDATE main.run_outcome_escrows SET state='COLLECTING',version=9 WHERE run_id='run_synthetic'",
        )
        assert staging.execute(_PROMOTE, (_STAMP, "run_synthetic")).rowcount == 1
        staging.commit()
        assert reader.execute("SELECT state,version FROM main.run_outcome_escrows").fetchone() == ("SEND_INTENT_COMMITTED", 8)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as fresh:
        assert fresh.execute("SELECT state,version FROM main.run_outcome_escrows").fetchone() == ("COLLECTING", 9)
        assert fresh.execute(
            "SELECT run_visibility,state,row_version FROM main.runs WHERE run_id='run_synthetic'",
        ).fetchone() == ("OUTCOME_VISIBLE", "running", 1)
    staging.execute("DELETE FROM main.run_outcome_escrows WHERE run_id='run_synthetic'")
    for value in ("PREPARATION", "ORDINARY"):
        with pytest.raises(sqlite3.IntegrityError, match=_VISIBILITY_TRANSITION_INVALID):
            staging.execute(
                "UPDATE main.runs SET run_visibility=?,state='created',row_version=0 WHERE run_id='run_synthetic'",
                (value,),
            )
    assert staging.execute("PRAGMA main.foreign_key_check").fetchall() == []
    assert staging.execute("SELECT writer_epoch FROM main.host_store_writer_state").fetchone() == (0,)
    assert staging.execute("SELECT count(*) FROM main.host_store_operation_receipts").fetchone() == (0,)


_EXPANDED_RECEIPT_CHECKS = """    canonical_result_bytes BLOB NOT NULL CHECK (
        typeof(canonical_result_bytes)='blob' AND
        (length(canonical_result_bytes) BETWEEN 1 AND 65536 OR
         (operation_id='RUN_CANCEL_REQUEST_V1' COLLATE BINARY AND operation_version=1 AND
          operation_class='MUTATION' COLLATE BINARY AND result_code='APPLIED' COLLATE BINARY AND
          length(canonical_result_bytes) BETWEEN 65537 AND 33688579 AND
          substr(canonical_result_bytes,1,3)=X'A50002'))
    ),
    canonical_receipt_byte_count INTEGER NOT NULL CHECK (
        typeof(canonical_receipt_byte_count)='integer' AND
        ((length(canonical_result_bytes)<=65536 AND canonical_receipt_byte_count BETWEEN 602 AND 131072) OR
         (length(canonical_result_bytes)>65536 AND
          canonical_receipt_byte_count BETWEEN length(canonical_result_bytes)+1 AND 33722544))
    ),"""
_LEGACY_RECEIPT_CHECKS = """    canonical_result_bytes BLOB NOT NULL CHECK (typeof(canonical_result_bytes)='blob' AND length(canonical_result_bytes) BETWEEN 1 AND 65536),
    canonical_receipt_byte_count INTEGER NOT NULL CHECK (typeof(canonical_receipt_byte_count)='integer' AND canonical_receipt_byte_count BETWEEN 602 AND 131072),"""


def _old_visibility_final_ddl() -> str:
    """仅反演完整的两条已核扩容约束，恢复 c07 精确文本。

    Args:
        无。
    Returns:
        保留原 visibility guard 的物理 DDL。
    Raises:
        AssertionError: 继任的两个原 CHECK 块漂移或重复。
    """
    assert _HOST_STORE_V3_FINAL_DDL.count(_EXPANDED_RECEIPT_CHECKS) == 1
    return _HOST_STORE_V3_FINAL_DDL.replace(_EXPANDED_RECEIPT_CHECKS, _LEGACY_RECEIPT_CHECKS)


@pytest.mark.parametrize("visibility", (True, False), ids=("c07", "da0047"))
def test_old_preactivation_v3_exact_catalog_is_rejected_without_change(tmp_path: Path, visibility: bool) -> None:
    """同一 user_version 的旧实际目录不适用当前 staging 或升级确认。

    Args:
        tmp_path: 测试专有合成 SQLite 及维护证据目录。
        visibility: 选择准确的 c07 或 c07 以前的 da0047。
    Returns:
        无。
    Raises:
        AssertionError: 原字节未精确复原、旧V3被准入或其内容变化。
    """
    old_file = tmp_path / "old-v3.sqlite"
    visibility_final = _old_visibility_final_ddl()
    tables = _HOST_STORE_V3_LEGACY_TABLES_DDL
    final = visibility_final
    expected = _VISIBILITY_V3_CATALOG_SHA256
    expected_count = 59
    if not visibility:
        prefix, separator, rest = tables.partition("    run_visibility TEXT ")
        assert separator
        old_cancel_check = rest[rest.index("    CHECK ((cancel_request_lineage="):]
        tables = prefix + old_cancel_check
        final_prefix, separator, _ = visibility_final.partition("CREATE TRIGGER runs_visibility_no_direct_publish")
        assert separator
        final = final_prefix + "PRAGMA user_version = 3;\n"
        expected = _OLD_V3_CATALOG_SHA256
        expected_count = 57
    with closing(sqlite3.connect(old_file)) as writer:
        writer.executescript(tables + final)
        assert _catalog_sha256(writer) == expected
        assert writer.execute("PRAGMA main.user_version").fetchone() == (3,)
        verify_shape = writer.execute(_CATALOG).fetchall()
        assert len(verify_shape) == expected_count
        writer.execute(_INSERT_RUN, ("legacy-staged", _STAMP))
        writer.commit()
        original_rows = tuple(writer.iterdump())
    with closing(sqlite3.connect(":memory:")) as anchor:
        anchor.executescript(
            _HOST_STORE_V3_LEGACY_TABLES_DDL + (_HOST_STORE_V3_FINAL_DDL if visibility else visibility_final),
        )
        assert _catalog_sha256(anchor) == (_CURRENT_V3_CATALOG_SHA256 if visibility else _VISIBILITY_V3_CATALOG_SHA256)
        old = {(kind, name): (table, sql) for kind, name, table, sql in verify_shape}
        new = {(kind, name): (table, sql) for kind, name, table, sql in anchor.execute(_CATALOG)}
        changed = {key for key in old.keys() | new.keys() if old.get(key) != new.get(key)}
        assert changed == ({("table", "host_store_operation_receipts")} if visibility else {
            ("table", "runs"), ("trigger", "runs_visibility_no_direct_publish"), ("trigger", "runs_visibility_promote_only"),
        })
    maintenance = tmp_path / "lock"
    maintenance.touch()
    st = maintenance.stat()
    scope = LegacyMigrationReceiptScope(UUID(int=1), st.st_dev, st.st_ino, bytes(range(32)))
    before = old_file.read_bytes()
    with closing(sqlite3.connect(old_file.as_uri() + "?mode=ro", uri=True)) as reader:
        reader.execute("PRAGMA query_only=ON")
        reader.execute("BEGIN")
        for verify in (verify_host_store_v3_catalog, verify_host_store_v3_seed):
            with pytest.raises(HostStoreSchemaError, match="^HOST_STORE_MIGRATION_CONFLICT$"):
                verify(reader)
        with pytest.raises(HostStoreOperationReadError, match="^SCHEMA_DRIFT$"):
            _verify_schema_v3(reader, HostStoreSchemaVerifyRequestV3())
        with pytest.raises(HostStoreSchemaError, match="^HOST_STORE_MIGRATION_CONFLICT$"):
            verify_legacy_host_store_v3_upgrade(reader, tmp_path / "absent-backup", scope)
        assert reader.execute("PRAGMA main.user_version").fetchone() == (3,)
        assert reader.execute(_CATALOG).fetchall() == verify_shape
        assert tuple(reader.iterdump()) == original_rows
        assert reader.execute("SELECT run_id,state,row_version FROM main.runs").fetchall() == [("legacy-staged", "created", 0)]
    with closing(sqlite3.connect(old_file)) as rebound:
        rebound.execute("PRAGMA foreign_keys=ON")
        rebound.execute("BEGIN IMMEDIATE")
        with pytest.raises(HostStoreSchemaError, match="^HOST_STORE_MIGRATION_CONFLICT$"):
            initialize_host_store_v3_staging(rebound)
        with pytest.raises(HostStoreSchemaError, match="^HOST_STORE_MIGRATION_CONFLICT$"):
            prepare_legacy_host_store_v3_upgrade(rebound, tmp_path / "absent-backup", scope)
        rebound.rollback()
    with pytest.raises(LegacyHostStoreAdmissionError, match="^HOST_STORE_WORKSPACE_OWNER_RUNTIME_BOUNDARY_INVALID$"):
        create_host_store_connection(old_file)
    assert before == old_file.read_bytes() and not (tmp_path / "absent-backup").exists()


@pytest.mark.parametrize("change", ("trigger", "default", "fk"))
def test_run_visibility_catalog_drift_rejected_with_same_header(staging: sqlite3.Connection, change: str) -> None:
    """新目录仅变更一个真实物理条件也须在相同 V3 header 下拒绝。

    Args:
        staging: 测试专有合成 SQLite。
        change: 注入触发器缺失、默认值替换或原 FK 动作漂移。
    Returns:
        无。
    Raises:
        AssertionError: 变造结构进入已冻结 V3。
    """
    if change == "trigger":
        _visibility_stage(staging)
        staging.execute("DROP TRIGGER main.runs_visibility_promote_only")
    elif change == "default":
        canonical = "run_visibility TEXT NOT NULL DEFAULT 'ORDINARY'"
        assert _HOST_STORE_V3_LEGACY_TABLES_DDL.count(canonical) == 1
        altered = _HOST_STORE_V3_LEGACY_TABLES_DDL.replace(canonical, "run_visibility TEXT NOT NULL DEFAULT 'PREPARATION'")
        staging.executescript(altered + _HOST_STORE_V3_FINAL_DDL)
    else:
        canonical = "FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE RESTRICT"
        prefix, table_opening, remaining = _HOST_STORE_V3_FINAL_DDL.partition("CREATE TABLE run_outcome_escrows (")
        table_body, index_opening, suffix = remaining.partition("CREATE INDEX idx_run_outcome_escrows_state_updated")
        assert table_opening and index_opening and table_body.count(canonical) == 1
        altered_body = table_body.replace(canonical, "FOREIGN KEY (run_id) REFERENCES runs(run_id) ON DELETE CASCADE")
        staging.executescript(_HOST_STORE_V3_LEGACY_TABLES_DDL + prefix + table_opening + altered_body + index_opening + suffix)
        assert staging.execute("PRAGMA main.foreign_key_list(run_outcome_escrows)").fetchone()[6] == "CASCADE"
        provider_run_keys = [
            row for row in staging.execute("PRAGMA main.foreign_key_list(run_provider_receipts)") if row[2] == "runs"
        ]
        assert len(provider_run_keys) == 1 and provider_run_keys[0][3:7] == ("run_id", "run_id", "NO ACTION", "RESTRICT")
    assert staging.execute("PRAGMA main.user_version").fetchone() == (3,)
    assert _catalog_sha256(staging) != _CURRENT_V3_CATALOG_SHA256
    with pytest.raises(HostStoreSchemaError, match="^HOST_STORE_MIGRATION_CONFLICT$"):
        verify_host_store_v3_catalog(staging)
    staging.execute("PRAGMA query_only=ON")
    staging.execute("BEGIN")
    with pytest.raises(HostStoreOperationReadError, match="^SCHEMA_DRIFT$"):
        _verify_schema_v3(staging, HostStoreSchemaVerifyRequestV3())
    staging.rollback()
