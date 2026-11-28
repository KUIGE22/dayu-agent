"""同一维护事务内执行 HostStore 旧表重建和提交确认读回。"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import cast

from dayu.host.host_store_legacy_backup import (
    LegacyHostStoreBackup,
    LegacyHostStoreBackupError,
    _LegacySnapshot,
    _load_verified_preimage,
    write_or_verify_legacy_host_store_backup,
)
from dayu.host.host_store_legacy_content import (
    LegacyHostStoreContentError,
    LegacyHostStoreContentRoots,
    _Column,
    _quote,
    _table_columns,
    _table_content_root,
    _TABLES,
)
from dayu.host.host_store_legacy_normalization_receipt import (
    LegacyMigrationReceiptScope,
    LegacyNormalizationReceiptError,
    _legacy_database_path,
)
from dayu.host.host_store_legacy_preflight import LegacyHostStoreSemanticError, preflight_legacy_host_store
from dayu.host.host_store_schema import (
    HOST_STORE_USER_VERSION,
    HostStoreSchemaError,
    LegacyHostStoreCatalog,
    verify_host_store_v3_catalog,
    _execute_schema_ddl,
    _HOST_STORE_V3_FINAL_DDL,
    _HOST_STORE_V3_LEGACY_TABLES_DDL,
    _MIGRATION_CONFLICT,
    _tuple_cursor,
    _verify_host_store_v3_seed_integrity,
)
from dayu.host.host_store_v3_operation_contracts import (
    HOST_STORE_WRITER_STATE_COLUMNS_V1,
    HostStoreOperationReadError,
    HostStoreReadScalarV1,
    _FIRST_ADMIN_LEGACY_CATALOG,
    _FIRST_ADMIN_OPERATION,
    _FIRST_ADMIN_RESULT,
    _writer_record_from_sqlite,
    _ZERO_HASH,
)

_REBUILD_SAVEPOINT = "dayu_host_store_v3_rebuild"
_REBUILD_TEMP_PREFIX = "__v3_"
_REBUILD_TRANSACTION_REQUIRED = "HOST_STORE_LEGACY_REBUILD_TRANSACTION_REQUIRED"
_COPY_MISMATCH = "HOST_STORE_LEGACY_REBUILD_COPY_MISMATCH"
_CANCEL_LINEAGE_EXPRESSION = "CASE WHEN cancel_requested_at IS NULL THEN 'NONE' ELSE 'LEGACY_TERMINAL' END"
_FIRST_ADMIN_PREDECESSOR_INVALID = "HOST_STORE_FIRST_ADMIN_PREDECESSOR_INVALID"
_FIRST_ADMIN_TARGET_INVALID = "HOST_STORE_FIRST_ADMIN_TARGET_INVALID"
_FIRST_ADMIN_WRITER_SQL = (
    "SELECT " + ", ".join(HOST_STORE_WRITER_STATE_COLUMNS_V1) + " FROM main.host_store_writer_state LIMIT 2"
)
_FIRST_ADMIN_RECEIPT_SQL = """
SELECT receipt_ordinal, segment_id, segment_receipt_ordinal, operation_id, operation_version, operation_class,
       result_code, pre_writer_epoch, post_writer_epoch, receipt_sha256,
       canonical_receipt_byte_count, canonical_archive_index_byte_count
FROM main.host_store_operation_receipts LIMIT 2
"""
_FIRST_ADMIN_NONEMPTY_SQL = """
SELECT 1 WHERE EXISTS (SELECT 1 FROM main.run_outcome_escrows)
            OR EXISTS (SELECT 1 FROM main.run_provider_receipts)
            OR EXISTS (SELECT 1 FROM main.host_store_receipt_segments)
"""

# F0 §6.4 的固定复制和交换顺序。每个旧列都保持原值。
_COPY_DDL = """
INSERT INTO __v3_sessions(session_id,source,state,scene_name,created_at,last_activity_at,metadata_json,session_incarnation,row_version,clear_intent_state,clear_archive_stage,clear_sweep_stage,clear_replay_stage)
SELECT session_id,source,state,scene_name,created_at,last_activity_at,metadata_json,1,0,'NONE','NONE','NONE','NONE' FROM sessions ORDER BY session_id;
INSERT INTO __v3_runs(run_id,session_id,service_type,scene_name,state,created_at,started_at,completed_at,error_summary,cancel_requested_at,cancel_requested_reason,first_cancel_request_id,cancel_request_lineage,cancel_reason,owner_pid,owner_process_start_time,owner_boot_id,metadata_json,row_version,run_visibility)
SELECT run_id,session_id,service_type,scene_name,state,created_at,started_at,completed_at,error_summary,cancel_requested_at,cancel_requested_reason,NULL,CASE WHEN cancel_requested_at IS NULL THEN 'NONE' ELSE 'LEGACY_TERMINAL' END,cancel_reason,owner_pid,owner_process_start_time,owner_boot_id,metadata_json,0,'ORDINARY' FROM runs ORDER BY run_id;
INSERT INTO __v3_pending_conversation_turns(pending_turn_id,session_id,scene_name,user_text,source_run_id,created_at,updated_at,resumable,state,resume_source_json,resume_attempt_count,last_resume_error_message,pre_resume_state,resume_lease_id,metadata_json)
SELECT pending_turn_id,session_id,scene_name,user_text,source_run_id,created_at,updated_at,resumable,state,resume_source_json,resume_attempt_count,last_resume_error_message,pre_resume_state,resume_lease_id,metadata_json FROM pending_conversation_turns ORDER BY pending_turn_id;
INSERT INTO __v3_reply_outbox(delivery_id,delivery_key,session_id,scene_name,source_run_id,reply_content,state,delivery_attempt_count,last_error_message,created_at,updated_at,metadata_json,lease_id)
SELECT delivery_id,delivery_key,session_id,scene_name,source_run_id,reply_content,state,delivery_attempt_count,last_error_message,created_at,updated_at,metadata_json,lease_id FROM reply_outbox ORDER BY delivery_id;
INSERT INTO __v3_permits(permit_id,lane,owner_pid,owner_process_start_time,owner_boot_id,acquired_at)
SELECT permit_id,lane,owner_pid,owner_process_start_time,owner_boot_id,acquired_at FROM permits ORDER BY permit_id;
"""

_SWAP_DDL = """
ALTER TABLE sessions RENAME TO __v3_old_sessions;
ALTER TABLE runs RENAME TO __v3_old_runs;
ALTER TABLE pending_conversation_turns RENAME TO __v3_old_pending_conversation_turns;
ALTER TABLE reply_outbox RENAME TO __v3_old_reply_outbox;
ALTER TABLE permits RENAME TO __v3_old_permits;
ALTER TABLE __v3_sessions RENAME TO sessions;
ALTER TABLE __v3_runs RENAME TO runs;
ALTER TABLE __v3_pending_conversation_turns RENAME TO pending_conversation_turns;
ALTER TABLE __v3_reply_outbox RENAME TO reply_outbox;
ALTER TABLE __v3_permits RENAME TO permits;
DROP TABLE __v3_old_sessions;
DROP TABLE __v3_old_runs;
DROP TABLE __v3_old_pending_conversation_turns;
DROP TABLE __v3_old_reply_outbox;
DROP TABLE __v3_old_permits;
"""

class HostStoreLegacyRebuildError(RuntimeError):
    """旧表重建的事务或逐列读回未通过。"""


def _replacement_tables_ddl() -> str:
    """从新建路径的同一套定义取得五张替换表。

    Returns:
        仅以冻结替换名创建旧五表的 DDL。

    Raises:
        无。
    """
    ddl = _HOST_STORE_V3_LEGACY_TABLES_DDL
    for table, _ in _TABLES:
        ddl = ddl.replace(_quote(table), _quote(_REBUILD_TEMP_PREFIX + table))
    return ddl


def _verify_new_fields(
    cursor: sqlite3.Cursor, table: str, physical_table: str, legacy_columns: tuple[_Column, ...]
) -> None:
    """核对重建引入的各列具有精确初始值。

    Args:
        cursor: 当前维护事务的 SQLite 游标。
        table: 原始逻辑表名。
        physical_table: 当前验证的物理表名。
        legacy_columns: 已证明的旧字段定义。

    Returns:
        无。

    Raises:
        HostStoreLegacyRebuildError: 新列值和初始定义不一致。
        sqlite3.Error: SQLite 读操作失败。
    """
    quoted = _quote(physical_table)
    legacy_names = {column.name for column in legacy_columns}
    differences: list[str] = []
    for _, name, _, _, default, _, hidden in cursor.execute(f"PRAGMA main.table_xinfo({quoted})"):
        if name not in legacy_names and hidden == 0:
            expected = _CANCEL_LINEAGE_EXPRESSION if table == "runs" and name == "cancel_request_lineage" else default
            differences.append(f"{_quote(name)} IS NOT ({expected if expected is not None else 'NULL'})")
    if differences and cursor.execute(
        f"SELECT 1 FROM main.{quoted} WHERE {' OR '.join(differences)} LIMIT 1"
    ).fetchone() is not None:
        raise HostStoreLegacyRebuildError(f"{_COPY_MISMATCH} {table}.seed")


def _verify_legacy_projection(
    cursor: sqlite3.Cursor,
    backup: LegacyHostStoreBackup,
    legacy: _LegacySnapshot,
    *,
    temporary: bool,
) -> None:
    """用前像的原列顺序和存储类核对替换表或已提交 v3 表。

    Args:
        cursor: 活跃库 SQLite 游标。
        backup: 已验证的 SQLite 在线备份。
        legacy: 已绑定备份清单的旧库快照。
        temporary: 是否验证交换前的五张替换表。

    Returns:
        无。

    Raises:
        HostStoreLegacyRebuildError: 行数、原列或新种子列不一致。
        sqlite3.Error: SQLite 读操作失败。
    """
    catalog_sha256 = bytes.fromhex(legacy.catalog_sha256)
    uri = f"{backup.database_path.as_uri()}?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as before:
        before.execute("BEGIN")
        source_cursor = _tuple_cursor(before)
        for (table, primary_key), expected in zip(_TABLES, legacy.table_roots, strict=True):
            columns = _table_columns(source_cursor, table)
            physical_table = _REBUILD_TEMP_PREFIX + table if temporary else table
            rebuilt_columns = {column.name: column for column in _table_columns(cursor, physical_table)}
            if any(rebuilt_columns.get(column.name) != column for column in columns):
                raise HostStoreLegacyRebuildError(f"{_COPY_MISMATCH} {table}.schema")
            observed = _table_content_root(
                cursor, table, primary_key, catalog_sha256, None,
                physical_table=physical_table, source_columns=columns,
            )
            if observed != expected:
                raise HostStoreLegacyRebuildError(f"{_COPY_MISMATCH} {table}")
            _verify_new_fields(cursor, table, physical_table, columns)


def verify_legacy_host_store_v3_upgrade(
    connection: sqlite3.Connection, directory: Path, scope: LegacyMigrationReceiptScope
) -> LegacyHostStoreBackup:
    """用独立快照核对一次已经提交的旧库升级。

    Args:
        connection: 已在同一代维护范围内开启读事务的源文件连接。
        directory: 该迁移的持久备份证据目录。
        scope: 同一代维护身份。

    Returns:
        与已提交 v3 内容一致的精确前像证据。

    Raises:
        HostStoreLegacyRebuildError: 没有事务或原列不一致。
        HostStoreSchemaError: v3 结构、版本或者启动种子不匹配。
        LegacyHostStoreBackupError: 持久备份证据无效。
        sqlite3.Error: SQLite 读失败。
        OSError: 无法读取备份文件。
    """
    if not connection.in_transaction:
        raise HostStoreLegacyRebuildError(_REBUILD_TRANSACTION_REQUIRED)
    _verify_host_store_v3_seed_integrity(connection)
    backup, legacy = _load_verified_preimage(connection, directory, scope)
    _verify_legacy_projection(_tuple_cursor(connection), backup, legacy, temporary=False)
    return backup

def _first_admin_read_cursor(connection: sqlite3.Connection) -> sqlite3.Cursor:
    """取得调用方已固定的只读 SQLite 快照游标。

    Args:
        connection: 同一代 owner 持有的现存连接。
    Returns:
        主库原生元组游标。
    Raises:
        HostStoreLegacyRebuildError: 没有只读事务或连接无法读取。
    """
    try:
        if connection.in_transaction:
            cursor = _tuple_cursor(connection)
            if cursor.execute("PRAGMA query_only").fetchone() == (1,):
                return cursor
    except sqlite3.Error:
        raise HostStoreLegacyRebuildError(_REBUILD_TRANSACTION_REQUIRED) from None
    raise HostStoreLegacyRebuildError(_REBUILD_TRANSACTION_REQUIRED)


def _observe_first_admin_legacy_predecessor_v1(connection: sqlite3.Connection) -> LegacyHostStoreContentRoots:
    """读回首个 ADMIN 支持的原始 CURRENT_FIVE 五表前像。

    Args:
        connection: 已在同一代 owner 边界取得的 query_only 读事务。
    Returns:
        原语义预检核验的未补列目录和原五表完整内容根。
    Raises:
        HostStoreLegacyRebuildError: 不是支持的原始前驱或没有只读事务。
    """
    _first_admin_read_cursor(connection)
    try:
        _legacy_database_path(connection)
        roots = preflight_legacy_host_store(connection)
    except (HostStoreSchemaError, LegacyHostStoreSemanticError, LegacyNormalizationReceiptError, OSError, sqlite3.Error):
        raise HostStoreLegacyRebuildError(_FIRST_ADMIN_PREDECESSOR_INVALID) from None
    if roots.catalog != LegacyHostStoreCatalog.CURRENT_FIVE or roots.catalog_sha256 != _FIRST_ADMIN_LEGACY_CATALOG:
        raise HostStoreLegacyRebuildError(_FIRST_ADMIN_PREDECESSOR_INVALID)
    return roots


def _verify_first_admin_epoch_one(cursor: sqlite3.Cursor) -> None:
    """只验证第一笔提交的 writer/receipt 几何及其封闭关系范围。

    Args:
        cursor: 已核目标目录和物理完整性的同一主库游标。
    Returns:
        无。当前形状属于首办后的 epoch 1。
    Raises:
        HostStoreLegacyRebuildError: writer、回执或关系形状不成立。
        sqlite3.Error: 原生读取失败。
    """
    rows = cast(list[tuple[HostStoreReadScalarV1, ...]], cursor.execute(_FIRST_ADMIN_WRITER_SQL).fetchall())
    if len(rows) != 1:
        raise HostStoreLegacyRebuildError(_FIRST_ADMIN_TARGET_INVALID)
    try:
        writer = _writer_record_from_sqlite(rows[0])
    except HostStoreOperationReadError:
        raise HostStoreLegacyRebuildError(_FIRST_ADMIN_TARGET_INVALID) from None
    defining_sha256 = writer.defining_receipt_sha256
    if (
        writer.writer_epoch != 1 or writer.transform_bitmap != 0
        or (writer.defining_receipt_segment_id, writer.defining_receipt_ordinal) != (1, 1)
        or defining_sha256 is None or defining_sha256 == _ZERO_HASH
        or (writer.active_segment_id, writer.active_segment_first_receipt_ordinal, writer.active_segment_receipt_count) != (1, 1, 1)
        or writer.receipt_rotation_state != "OPEN" or writer.receipt_archive_root_sha256 != _ZERO_HASH
        or writer.receipt_chain_head_sha256 != defining_sha256
    ):
        raise HostStoreLegacyRebuildError(_FIRST_ADMIN_TARGET_INVALID)

    # 这里只核物理几何。完整 A0 解码与预期授权身份核对归独占 owner。
    receipts = cursor.execute(_FIRST_ADMIN_RECEIPT_SQL).fetchall()
    if receipts != [(
        1, 1, 1, _FIRST_ADMIN_OPERATION, 1, "ADMIN", _FIRST_ADMIN_RESULT, 0, 1, defining_sha256.hex(),
        writer.active_segment_canonical_byte_count, writer.active_segment_archive_index_byte_count,
    )] or cursor.execute(_FIRST_ADMIN_NONEMPTY_SQL).fetchone() is not None:
        raise HostStoreLegacyRebuildError(_FIRST_ADMIN_TARGET_INVALID)


def _observe_first_admin_legacy_projection_v1(
    connection: sqlite3.Connection, directory: Path, scope: LegacyMigrationReceiptScope,
) -> tuple[LegacyHostStoreBackup, LegacyHostStoreContentRoots]:
    """冷读首办 epoch 1 后仍精确匹配原 CURRENT_FIVE 的目标投影。

    Args:
        connection: 已打开 query_only 读事务的目标主库连接。
        directory: 原迁移的持久备份证据目录。
        scope: 从独立可信原始起源取得的原迁移作用域。
    Returns:
        原已核 C 的备份身份和原五表完整根。
    Raises:
        HostStoreSchemaError: 目标目录或目标物理完整性失败。
        HostStoreLegacyRebuildError: 未持只读快照，目标几何、原 C 或投影失效。
    """
    cursor = _first_admin_read_cursor(connection)
    try:
        verify_host_store_v3_catalog(connection)
        if (
            cursor.execute("PRAGMA main.foreign_key_check").fetchone() is not None
            or cursor.execute("PRAGMA main.integrity_check").fetchall() != [("ok",)]
        ):
            raise HostStoreSchemaError(_MIGRATION_CONFLICT)
    except sqlite3.Error:
        raise HostStoreSchemaError(_MIGRATION_CONFLICT) from None
    try:
        _verify_first_admin_epoch_one(cursor)
    except sqlite3.Error:
        raise HostStoreLegacyRebuildError(_FIRST_ADMIN_TARGET_INVALID) from None

    try:
        backup, legacy = _load_verified_preimage(connection, directory, scope)
    except (
        HostStoreSchemaError, LegacyHostStoreBackupError, LegacyHostStoreContentError,
        LegacyHostStoreSemanticError, LegacyNormalizationReceiptError, OSError, sqlite3.Error,
    ):
        raise HostStoreLegacyRebuildError(_FIRST_ADMIN_PREDECESSOR_INVALID) from None
    if legacy.catalog_sha256 != _FIRST_ADMIN_LEGACY_CATALOG.hex():
        raise HostStoreLegacyRebuildError(_FIRST_ADMIN_PREDECESSOR_INVALID)
    try:
        _verify_legacy_projection(cursor, backup, legacy, temporary=False)
    except (HostStoreLegacyRebuildError, LegacyHostStoreContentError, OSError, sqlite3.Error):
        raise HostStoreLegacyRebuildError(_COPY_MISMATCH) from None
    return backup, LegacyHostStoreContentRoots(
        LegacyHostStoreCatalog.CURRENT_FIVE, _FIRST_ADMIN_LEGACY_CATALOG, legacy.table_roots,
    )


def prepare_legacy_host_store_v3_upgrade(
    connection: sqlite3.Connection, directory: Path, scope: LegacyMigrationReceiptScope
) -> LegacyHostStoreBackup:
    """在既有维护写事务内备份、重建和核对 v3。

    Args:
        connection: 由维护所有者持有的 BEGIN IMMEDIATE SQLite A，已启用外键。
        directory: 该迁移的独占备份证据目录。
        scope: 已验证的同一代维护身份。

    Returns:
        已持久化并验证的旧库前像证据。外层事务由维护所有者提交。

    Raises:
        HostStoreLegacyRebuildError: 没有迁移写事务、存在临时对象或复制不一致。
        HostStoreSchemaError: 最终结构或启动种子不匹配。
        LegacyHostStoreBackupError: 备份证据无效。
        sqlite3.Error: SQLite 操作失败。
        OSError: 证据文件操作失败。
    """
    cursor = _tuple_cursor(connection)
    if not connection.in_transaction:
        raise HostStoreLegacyRebuildError(_REBUILD_TRANSACTION_REQUIRED)
    if cursor.execute("PRAGMA main.user_version").fetchone() == (HOST_STORE_USER_VERSION,):
        return verify_legacy_host_store_v3_upgrade(connection, directory, scope)
    if (
        cursor.execute("PRAGMA foreign_keys").fetchone() != (1,)
        or cursor.execute("SELECT 1 FROM temp.sqlite_schema LIMIT 1").fetchone() is not None
    ):
        raise HostStoreLegacyRebuildError(_REBUILD_TRANSACTION_REQUIRED)

    expected_backup = write_or_verify_legacy_host_store_backup(connection, directory, scope)
    backup, legacy = _load_verified_preimage(connection, directory, scope)
    if expected_backup != backup:
        raise HostStoreLegacyRebuildError(_COPY_MISMATCH)

    cursor.execute(f"SAVEPOINT {_REBUILD_SAVEPOINT}")
    try:
        _execute_schema_ddl(cursor, _replacement_tables_ddl())
        _execute_schema_ddl(cursor, _COPY_DDL)
        _verify_legacy_projection(cursor, backup, legacy, temporary=True)
        _execute_schema_ddl(cursor, _SWAP_DDL)
        _execute_schema_ddl(cursor, _HOST_STORE_V3_FINAL_DDL)
        _verify_host_store_v3_seed_integrity(connection)
        _verify_legacy_projection(cursor, backup, legacy, temporary=False)
        cursor.execute(f"RELEASE {_REBUILD_SAVEPOINT}")
    except BaseException:
        if connection.in_transaction:
            cursor.execute(f"ROLLBACK TO {_REBUILD_SAVEPOINT}")
            cursor.execute(f"RELEASE {_REBUILD_SAVEPOINT}")
        raise
    return backup
