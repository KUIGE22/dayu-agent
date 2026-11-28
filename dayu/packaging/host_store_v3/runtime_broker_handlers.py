"""Host V3 中心 broker 的私有读取和切换传输原语。"""

from errno import EMFILE, ENFILE, ENOMEM
import fcntl
import json
import os
import select
import socket
import sqlite3
import stat
import subprocess
import sys
from collections.abc import Iterable
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from functools import partial
from hashlib import file_digest, sha256
from math import isfinite
from pathlib import Path
from struct import Struct, pack
from threading import TIMEOUT_MAX, Lock, get_ident
from typing import Callable, Generator, Iterator, Literal, NoReturn, Protocol, SupportsIndex, TypeVar, cast

from dayu import process_liveness
from dayu.contracts.agent_execution import (
    ProviderLifecycleStateV1,
    ProviderObservationAuthorityV1,
    ProviderOperationIdentityStateV1,
    ReceiptEntryV1,
    RunProviderReceiptV1,
    UsageKindV1,
    UsageObservationV1,
    encode_receipt_entry_v1,
    encode_run_provider_receipt_v1,
    encode_usage_observation_v1,
    hash_run_provider_receipt_v1,
    hash_usage_observation_v1,
    parse_receipt_entry_v1,
    parse_run_provider_receipt_v1,
    provider_operation_identity_sha256_v1,
)
from dayu.contracts.host_store_v3_cutover_first_frame import (
    HOST_STORE_CUTOVER_CHALLENGE_BYTES_V1,
    HOST_STORE_CUTOVER_FIRST_FRAME_BYTES_V1,
    HostStoreCutoverChallengeV1,
    HostStoreCutoverFirstFrameError,
    HostStoreCutoverFirstFrameV1,
    decode_host_store_cutover_first_frame_v1,
    encode_host_store_cutover_challenge_v1,
)
from dayu.contracts.official_launcher_evidence import (
    HostStoreQuiescenceCancellationV1,
    HostStoreQuiescenceMonotonicClockV1,
)
from dayu.contracts.reply_outbox import ReplyOutboxState
from dayu.host.host_store_legacy_backup import (
    LegacyHostStoreBackup,
    _load_verified_preimage,
    write_or_verify_legacy_host_store_backup,
)
from dayu.host.host_store_legacy_content import (
    LegacyHostStoreContentRoots,
    _TABLES as _LEGACY_TABLES,
    _table_columns,
    _table_content_root,
)
from dayu.host.host_store_legacy_normalization_receipt import LegacyMigrationReceiptScope, _legacy_database_path
from dayu.host.host_store_legacy_preflight import _DOCUMENT_BYTES, _unique_json_object, preflight_legacy_host_store
from dayu.host.host_store_legacy_rebuild import (
    _FIRST_ADMIN_NONEMPTY_SQL,
    _observe_first_admin_legacy_projection_v1,
    _verify_new_fields,
    prepare_legacy_host_store_v3_upgrade,
)
from dayu.host.prepared_turn import PendingTurnSnapshotValue
from dayu.host.host_store_schema import (
    HOST_STORE_USER_VERSION,
    HostStoreSchemaError,
    LegacyHostStoreCatalog,
    _catalog_sha256,
    _tuple_cursor,
    _verify_host_store_v3_seed_integrity,
    _V3_CATALOG_SHA256,
    verify_host_store_v3_catalog,
)
from dayu.host.host_send_projection import HostSendCommitCaptureV1, HostSendCommitScopeV1
from dayu.host.host_store_schema_fence import (
    HostStoreSchemaFenceError,
    HostStoreSchemaFenceMode,
    HostStoreSchemaGenerationFence,
    acquire_host_store_schema_generation_fence,
)
from dayu.host.host_store_v3_cutover_protocol import (
    HostStoreCutoverOuterErrorV2,
    HostStoreCutoverOuterReadyV2,
    _Binding,
    _child_binding,
    _close_bindings,
    _directory_hash,
)
from dayu.host.host_store_v3_operation_contracts import (
    HOST_STORE_V3_REQUIRED_OPERATION_IDS_V1,
    HOST_STORE_WRITER_STATE_COLUMNS_V1,
    HostStoreAdminInitializeRequestV1,
    HostStoreAdminInitializedResultV1,
    HostStoreConcurrencyReadRequestV1,
    HostStoreConcurrencyReadResponseV1,
    HostStoreFirstAdminPostBusinessFactsV1,
    HostStoreFirstAdminSourceFactsV1,
    HostStoreFirstAdminTableFactV1,
    HostStoreOneLaneRequestV1,
    HostStorePendingSessionSceneRequestV1,
    HostStorePendingTurnIdRequestV1,
    HostStorePendingTurnListRequestV1,
    HostStorePendingTurnReadRequestV1,
    HostStorePendingTurnReadResponseV1,
    HostStoreReplyOutboxListRequestV1,
    HostStoreReplyOutboxReadByIdRequestV1,
    HostStoreReplyOutboxReadRequestV1,
    HostStoreRunListActiveForOwnerRequestV1,
    HostStoreRunListFilteredRequestV1,
    HostStoreRunListRequestV1,
    HostStoreRunReadRequestV1,
    HostStoreRuntimeSlotReserveRequestV1,
    HostStoreRunCancelFirstResultV1,
    HostStoreRunCancelIdentityError,
    HostStoreRunVisibilityV1,
    HostStoreSessionListRequestV1,
    HostStoreSessionReadRequestV1,
    HostStoreSessionReadResponseV1,
    LaneReadRowV1,
    PendingTurnReadRowV1,
    ReplyOutboxReadRowV1,
    SessionReadRowV1,
    RunRecordV1,
    HostStoreOperationReadError,
    HostStoreOperationReadErrorCode,
    HostStoreReadScalarV1,
    HostStoreSchemaVerifyRequestV3,
    HostStoreSchemaVerifyResponseV3,
    HostStoreWriterStateReadRequestV1,
    HostStoreWriterStateReadResponseV1,
    WriterRecordV1,
    _ADMIN_TRANSFORM_APPLIED,
    _ADMIN_TRANSFORM_CAPABILITY,
    _ADMIN_TRANSFORM_NOOP,
    _AdminTransformOperation,
    _AdminTransformOrdinal,
    _AdminTransformPurpose,
    _HostStoreAdminTransformReadbackV1,
    _HostStoreAdminTransformRequestV1,
    _HostStoreAdminTransformResultV1,
    admin_transform_spec_v1,
    _decode_host_store_admin_transform_readback_v1,
    _decode_host_store_admin_transform_request_v1,
    _decode_host_store_admin_transform_result_v1,
    decode_host_store_first_send_intent_request_v1,
    _encode_host_store_admin_transform_readback_v1,
    _encode_host_store_admin_transform_request_v1,
    _encode_host_store_admin_transform_result_v1,
    _FIRST_SEND_OPERATION,
    HostStoreFirstSendIntentRequestV1,
    _I64_MAX,
    _MAX_UTC_US,
    _OBSERVATION_ID_CAP,
    _OBSERVATION_LIST_CAP,
    _OBSERVATION_LONG_TEXT_CAP,
    _OBSERVATION_SHORT_TEXT_CAP,
    _OUTBOX_ERROR_CAP,
    _pack_reply_outbox_observation_v1,
    decode_host_store_reply_outbox_list_request_v1,
    decode_host_store_reply_outbox_read_request_v1,
    _RUN_ACTIVE_STATES,
    _RUN_CANCEL_OPERATION,
    _RunCancelFirstCandidateV1,
    _RunCancelOriginalRequiredV1,
    _classify_sessionless_run_cancel_v1,
    _plan_run_cancel_first_v1,
    _RUN_CANCEL_ID_CAP,
    _RUN_ERROR_CAP,
    _RUN_PENDING,
    _RUNTIME_SLOT_OPERATION,
    _RUNTIME_SLOT_STATE,
    _SEED,
    _WRITER_HASH_KEYS,
    _RunReader,
    _bounded_text,
    _encode_scalar,
    first_send_request_wire_v1,
    _header,
    _host_store_admin_initialize_semantic_key_v1,
    _is_bytes,
    _obs_scalar,
    runtime_slot_request_wire_v1,
    runtime_slot_result_wire_v1,
    _RUNTIME_SLOT_RESULT_DOMAIN,
    _run_map,
    _in_range,
    _pack_pending_turn_list_v1,
    _pack_run_observation_v1,
    _pack_session_list_v1,
    _read_delivery_metadata,
    _run_start_value,
    _schema_require,
    _validate_observation_time,
    _writer_record_from_sqlite,
    decode_host_store_admin_initialize_request_v1,
    decode_host_store_runtime_slot_reserve_request_v1,
    decode_host_store_admin_initialized_result_v1,
    decode_host_store_run_cancel_first_result_v1,
    encode_host_store_admin_initialize_request_v1,
    encode_host_store_admin_initialized_result_v1,
    encode_host_store_concurrency_read_request_v1,
    encode_host_store_concurrency_read_response_v1,
    encode_host_store_pending_turn_list_request_v1,
    encode_host_store_pending_turn_read_request_v1,
    encode_host_store_pending_turn_read_response_v1,
    encode_host_store_run_list_request_v1,
    encode_host_store_run_read_request_v1,
    encode_host_store_session_list_request_v1,
    encode_host_store_session_read_request_v1,
    encode_host_store_session_read_response_v1,
    host_store_first_admin_post_business_root_v1,
    host_store_first_admin_source_root_v1,
)
from dayu.host.host_store_v3_quiescence import (
    HOST_STORE_FILESYSTEM_LIMITS_V1,
    HostStoreMaintenanceScopeV1,
    HostStoreMaintenancePersistenceError,
    _HeldMaintenanceScope,
    _hold_maintenance_directory_scope_v1,
    _hold_maintenance_scope,
    _stat_identity,
)

from dayu.packaging.host_store_v3._receipt_history_files import (
    _HostStoreReceiptHistoryBusyError,
    _HostStoreReceiptHistoryIntegrityError,
    _HostStoreReceiptHistoryResourceError,
    _ReceiptHistoryInspectorV1,
    _hold_receipt_history_inspector_v1,
    _receipt_history_remaining_v1,
)
from dayu.packaging.host_store_v3.receipt_archive import (
    HOST_STORE_OPERATION_RECEIPT_COLUMNS_V1,
    HostStoreOperationReceiptBodyV1,
    HostStoreOperationReceiptSchemaError,
    HostStoreOperationReceiptV1,
    HostStoreReceiptArchiveCandidateV1,
    HostStoreReceiptArchiveCheckpointV1,
    HostStoreReceiptArchiveError,
    HostStoreReceiptArchiveOpenStateV1,
    HostStoreReceiptArchiveSegmentV1,
    HostStoreReceiptArchiveSerializerV1,
    HostStoreReceiptArchiveVerifiedWriterOpenV1,
    HostStoreReceiptScalarV1,
    _HistoryPrefixMeasure,
    _HistoryReceiptRef,
    _LOWER_HEX64,
    _MAX_ARCHIVE_RECEIPTS,
    _MAX_CANCEL_APPLIED_RECEIPT_BYTES,
    _MAX_INDEX_BYTES,
    _MIN_RECEIPT_BYTES,
    _MAX_RECEIPT_BYTES,
    _PREPARE_ROTATION,
    _TOKEN_KINDS,
    _SegmentScan,
    _WriterBootFold,
    _archive_outer_bytes,
    _history_prefix_measure,
    _history_receipt_ref,
    _scan_from_prior,
    _verify_archive_in_scan,
    _Key as _ReceiptKey,
)
from dayu.packaging.host_store_v3.static_activation_registry import StaticActivationRegistryV1
from dayu.process_liveness import OwnerIdentity
from dayu.workspace_paths import build_host_store_default_path

_WRITER_SQL = (
    "SELECT " + ", ".join(HOST_STORE_WRITER_STATE_COLUMNS_V1)
    + " FROM main.host_store_writer_state WHERE singleton_id=1 LIMIT 2"
)


def _ensure_read_snapshot(connection: sqlite3.Connection) -> None:
    """验证 owner 已持有只读事务，不创建替代连接。

    Args:
        connection: 唯一中心 owner 的当前连接。
    Returns:
        无。
    Raises:
        HostStoreOperationReadError: 当前连接未进入已持有的只读快照。
        sqlite3.Error: 原生读失败，留给中心 owner。
    """
    if not connection.in_transaction or _tuple_cursor(connection).execute("PRAGMA query_only").fetchone() != (1,):
        raise HostStoreOperationReadError("SCHEMA_DRIFT")


def _verify_schema_v3(
    connection: sqlite3.Connection, request: HostStoreSchemaVerifyRequestV3,
) -> HostStoreSchemaVerifyResponseV3:
    """在同一只读快照验证 V3 catalog，不由投影判定激活。

    Args:
        connection: 中心 owner 已取得围栏与数据库身份的同一连接。
        request: 入口已完成严格三字节解析的目录请求。
    Returns:
        经过原 catalog oracle 验证的版本和摘要。
    Raises:
        HostStoreOperationReadError: 请求、事务或 catalog 漂移。
        sqlite3.Error: 原生读取失败，由 owner 分类。
    """
    if type(request) is not HostStoreSchemaVerifyRequestV3:
        raise HostStoreOperationReadError("INVALID_REQUEST")
    _ensure_read_snapshot(connection)
    try:
        verify_host_store_v3_catalog(connection)
    except HostStoreSchemaError:
        raise HostStoreOperationReadError("SCHEMA_DRIFT") from None
    return HostStoreSchemaVerifyResponseV3(sqlite_user_version=3, catalog_sha256=bytes.fromhex(_V3_CATALOG_SHA256))


def _read_writer_state_v1(
    connection: sqlite3.Connection, request: HostStoreWriterStateReadRequestV1,
) -> HostStoreWriterStateReadResponseV1:
    """读取 exact singleton 投影，不修改 writer 或证明生产准入。

    Args:
        connection: 中心 owner 已取得围栏与数据库身份的同一连接。
        request: 入口已完成严格三字节解析的 writer 请求。
    Returns:
        原十九列状态，摘要值恢复为字节。
    Raises:
        HostStoreOperationReadError: 请求、事务、选中行或投影形态不成立。
        sqlite3.Error: 原生读取失败，由 owner 分类。
    """
    if type(request) is not HostStoreWriterStateReadRequestV1:
        raise HostStoreOperationReadError("INVALID_REQUEST")
    _ensure_read_snapshot(connection)
    rows = cast(list[tuple[HostStoreReadScalarV1, ...]], _tuple_cursor(connection).execute(_WRITER_SQL).fetchall())
    if len(rows) != 1:
        raise HostStoreOperationReadError("SCHEMA_DRIFT")
    return HostStoreWriterStateReadResponseV1(_writer_record_from_sqlite(rows[0]))


_ENCODING_NAMES = {"UTF-8": "utf-8", "UTF-16le": "utf-16-le", "UTF-16be": "utf-16-be"}
_NativeEncoding = Literal["utf-8", "utf-16-le", "utf-16-be"]
_Parameters = tuple[str | int | float | None, ...]
_PhysicalRow = tuple[HostStoreReadScalarV1 | float, ...]
_Projection = TypeVar("_Projection", SessionReadRowV1, PendingTurnReadRowV1)
_TextColumn = tuple[str, int]
_SESSION_TEXT_COLUMNS: tuple[_TextColumn, ...] = (
    ("session_id", _OBSERVATION_ID_CAP),
    ("source", _OBSERVATION_SHORT_TEXT_CAP),
    ("state", _OBSERVATION_SHORT_TEXT_CAP),
    ("scene_name", _OBSERVATION_ID_CAP),
    ("created_at", _OBSERVATION_SHORT_TEXT_CAP),
    ("last_activity_at", _OBSERVATION_SHORT_TEXT_CAP),
    ("metadata_json", _OBSERVATION_LONG_TEXT_CAP),
)
_PENDING_TEXT_COLUMNS: tuple[_TextColumn, ...] = (
    ("pending_turn_id", _OBSERVATION_ID_CAP),
    ("session_id", _OBSERVATION_ID_CAP),
    ("scene_name", _OBSERVATION_ID_CAP),
    ("user_text", _OBSERVATION_LONG_TEXT_CAP),
    ("source_run_id", _OBSERVATION_ID_CAP),
    ("state", _OBSERVATION_SHORT_TEXT_CAP),
    ("metadata_json", _OBSERVATION_LONG_TEXT_CAP),
)
_PENDING_ORDER_TEXT_COLUMN = ("updated_at", _OBSERVATION_SHORT_TEXT_CAP)
_SESSION_VISIBLE = (
    "NOT (state COLLATE BINARY='clear_intent_absent_tombstone' AND source COLLATE BINARY='__system_clear_intent__')"
)
_SESSION_LIST_WHERE = (
    " FROM main.sessions WHERE " + _SESSION_VISIBLE
    + " AND (?1 IS NULL OR state COLLATE BINARY=?1)"
    " AND (?2 IS NULL OR source COLLATE BINARY=?2)"
    " AND (?3 IS NULL OR scene_name COLLATE BINARY=?3)"
)
_PENDING_LIST_WHERE = (
    " FROM main.pending_conversation_turns"
    " WHERE (?1 IS NULL OR session_id COLLATE BINARY=?1)"
    " AND (?2 IS NULL OR scene_name COLLATE BINARY=?2)"
    " AND (?3 IS NULL OR state COLLATE BINARY=?3)"
    " AND (?4=0 OR resumable=1)"
)
_SESSION_SORT_COLUMN = ("created_at", _OBSERVATION_SHORT_TEXT_CAP)
_LANE_COUNT_SQL = "SELECT COUNT(*) FROM main.permits WHERE lane COLLATE BINARY=?"
_LIMIT_LIST = f" LIMIT {_OBSERVATION_LIST_CAP + 1}"



@dataclass(frozen=True, slots=True)
class HostStoreConcurrencyLaneInventoryV1:
    """独占 owner 已解析的生效配置，不接受请求端赋予 cap。"""

    lanes: tuple[tuple[str, int], ...]

    def __post_init__(self) -> None:
        """验证真实配置 inventory 的大小、唯一 lane 和 cap。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreOperationReadError: owner 配置形状不可解释。
        """
        _schema_require(type(self.lanes) is tuple and 1 <= len(self.lanes) <= _OBSERVATION_LIST_CAP)
        seen: set[str] = set()
        for item in self.lanes:
            _schema_require(type(item) is tuple and len(item) == 2)
            lane, cap = item
            _bounded_text(lane, _OBSERVATION_ID_CAP, identifier=True)
            _schema_require(lane not in seen and _in_range(cap, 1, _I64_MAX))
            seen.add(lane)


def _snapshot_encoding(connection: sqlite3.Connection) -> _NativeEncoding:
    """在 owner 的同一只读事务采样原库的编码。

    Args:
        connection: 持有围栏和数据库身份的同一连接。
    Returns:
        已确认的原生 TEXT 编码，无 fallback。
    Raises:
        HostStoreOperationReadError: 快照前提或编码形状不合法。
        sqlite3.Error: 原生查询故障，留给 owner。
    """
    _ensure_read_snapshot(connection)
    row = cast(_PhysicalRow | None, _tuple_cursor(connection).execute("PRAGMA main.encoding").fetchone())
    if row is None or len(row) != 1 or type(row[0]) is not str or row[0] not in _ENCODING_NAMES:
        raise HostStoreOperationReadError("SCHEMA_DRIFT")
    return cast(_NativeEncoding, _ENCODING_NAMES[row[0]])


def _observed_text_selection(
    columns: tuple[_TextColumn, ...], encoding: _NativeEncoding, *, native_caps: dict[str, int] | None = None,
) -> str:
    """只投影每个原 TEXT 的类型、字节宽度和有界 BLOB。

    Args:
        columns: 代码内冻结的观察列和 UTF-8 cap。
        encoding: 同一快照已取得的原生库编码。
        native_caps: 存在独立物理 CHECK 的列的上界。
    Returns:
        不含用户输入标识的固定 SQL 片段。
    Raises:
        无。
    """
    fields: list[str] = []
    for column, cap in columns:
        storage = f"typeof({column})"
        is_text = f"{storage}='text'"
        raw = f"CAST({column} AS BLOB)"
        width = f"length({raw})"
        fields.extend((
            storage,
            f"CASE WHEN {is_text} THEN {width} END",
            f"CASE WHEN {_is_bounded_text_sql(column, cap, encoding, native_caps)} THEN {raw} END",
        ))
    return ", ".join(fields)


def _native_text_cap(
    column: str, cap: int, encoding: _NativeEncoding, native_caps: dict[str, int] | None,
) -> int:
    """结合 wire 宽度和已存在的独立物理列宽度。

    Args:
        column: 固定列名。
        cap: canonical UTF-8 宽度。
        encoding: 已知主库 encoding。
        native_caps: 存在独立物理 CHECK 的列上界。
    Returns:
        可被 SQLite 读取接口输出的最大 native 字节数。
    Raises:
        无。
    """
    if native_caps is not None and column in native_caps:
        return native_caps[column]
    return cap if encoding == "utf-8" else 2 * cap


def _is_bounded_text_sql(
    column: str, cap: int, encoding: _NativeEncoding, native_caps: dict[str, int] | None = None,
) -> str:
    """生成固定观察字段的 SQLite 原生 TEXT 宽度检查。

    Args:
        column: 代码中固定的物理标识列。
        cap: 规范 UTF-8 的边界。
        encoding: 同一读快照中取得的原生编码。
        native_caps: 存在独立物理 CHECK 的列上界。
    Returns:
        仅含冻结列名与原生大小约束的 SQL 条件。
    Raises:
        无。
    """
    native_cap = _native_text_cap(column, cap, encoding, native_caps)
    return f"typeof({column})='text' AND length(CAST({column} AS BLOB))<={native_cap}"


def _read_physical_texts(
    row: _PhysicalRow,
    columns: tuple[_TextColumn, ...],
    encoding: _NativeEncoding,
    *,
    nullable_indexes: frozenset[int],
    native_caps: dict[str, int] | None = None,
) -> tuple[str | None, ...]:
    """按原库 encoding 解码已隔离的 TEXT，重测 wire UTF-8。

    Args:
        row: SQL 给出的三列一组原物理 witness。
        columns: 按观察合同排列的物理列和 wire cap。
        encoding: 同一快照采样的原生库编码。
        nullable_indexes: 真正接受 SQL NULL 的字段位置。
        native_caps: 存在独立物理 CHECK 的列上界。
    Returns:
        只含保真文本和合法 null 的类型投影。
    Raises:
        HostStoreOperationReadError: 物理类型、native 长度、严格解码或 wire 大小漂移。
    """
    _schema_require(type(row) is tuple and len(row) == 3 * len(columns))
    values: list[str | None] = []
    for index, (column, cap) in enumerate(columns):
        start = 3 * index
        storage, width, raw = row[start:start + 3]
        if index in nullable_indexes and type(storage) is str and storage == "null" and width is None and raw is None:
            values.append(None)
            continue
        native_cap = _native_text_cap(column, cap, encoding, native_caps)
        if (
            type(storage) is not str or storage != "text" or type(width) is not int
            or type(raw) is not bytes or not 0 <= width <= native_cap or width != len(raw)
        ):
            raise HostStoreOperationReadError("SCHEMA_DRIFT")
        try:
            value = raw.decode(encoding)
        except UnicodeDecodeError:
            raise HostStoreOperationReadError("SCHEMA_DRIFT") from None
        values.append(_bounded_text(value, cap, allow_empty=True))
    return tuple(values)


def _session_row(row: _PhysicalRow, encoding: _NativeEncoding) -> SessionReadRowV1:
    """解释精确七列普通 Session 事实。

    Args:
        row: 仅包含按计划组织的物理列。
        encoding: 同一只读快照库编码。
    Returns:
        经过严格物理校验的 Session 观察记录。
    Raises:
        HostStoreOperationReadError: 物理行、列或交付 JSON 不成立。
    """
    session_id, source, state, scene, created, activity, metadata = cast(
        tuple[str, str, str, str | None, str, str, str],
        _read_physical_texts(row, _SESSION_TEXT_COLUMNS, encoding, nullable_indexes=frozenset({3})),
    )
    return SessionReadRowV1(session_id, source, state, scene, created, activity, _read_delivery_metadata(metadata))


def _pending_row(row: _PhysicalRow, encoding: _NativeEncoding, *, ordered: bool) -> PendingTurnReadRowV1:
    """解释待办普通观察，规范检查辅助排序日期并丢弃它。

    Args:
        row: 原摘要列，列表额外含辅助日期。
        encoding: 同一只读快照库编码。
        ordered: 本次是否为带 updated_at 校验的物理列表。
    Returns:
        原八字段普通待办摘要。
    Raises:
        HostStoreOperationReadError: 物理投影、resumable、时间或交付 JSON 错误。
    """
    columns = (*_PENDING_TEXT_COLUMNS, _PENDING_ORDER_TEXT_COLUMN) if ordered else _PENDING_TEXT_COLUMNS
    values = _read_physical_texts(row[:-1], columns, encoding, nullable_indexes=frozenset())
    resumable = row[-1]
    _schema_require(type(resumable) is int and resumable in (0, 1))
    pending_id, session_id, scene, text, source, state, metadata = cast(
        tuple[str, str, str, str, str, str, str], values[:len(_PENDING_TEXT_COLUMNS)],
    )
    if ordered:
        _validate_observation_time(values[-1])
    return PendingTurnReadRowV1(pending_id, session_id, scene, text, source, bool(resumable), state, _read_delivery_metadata(metadata))


def _selected_one(cursor: sqlite3.Cursor) -> _PhysicalRow | None:
    """读取 LIMIT 2 下的本应可唯一匹配的选中行。

    Args:
        cursor: 当前事务的固定精确查询游标。
    Returns:
        选中物理行，或真正未选中时的 null。
    Raises:
        HostStoreOperationReadError: 命中多条原行。
        sqlite3.Error: 原生读取失败，留给 owner。
    """
    rows = cast(list[_PhysicalRow], cursor.fetchall())
    _schema_require(len(rows) < 2)
    return rows[0] if rows else None


def _selected_list_count(connection: sqlite3.Connection, fixed_from: str, parameters: _Parameters) -> int:
    """在同一快照用仅计数的有界查询先测规范 array 头。

    Args:
        connection: 真实同一只读事务。
        fixed_from: 代码冻结的表及条件片段。
        parameters: 已验过滤条件。
    Returns:
        同下面单行消费查询的精确 count。
    Raises:
        HostStoreOperationReadError: 计数漂移或合法结果集合越界。
        sqlite3.Error: 原生查询失败传给 owner。
    """
    sql = "SELECT COUNT(*) FROM (SELECT 1" + fixed_from + _LIMIT_LIST + ")"
    return _observed_count(_tuple_cursor(connection).execute(sql, parameters), maximum=_OBSERVATION_LIST_CAP)


def _observed_count(cursor: sqlite3.Cursor, *, maximum: int) -> int:
    """取得唯一精确 SQLite count，检查相应资源限制。

    Args:
        cursor: 固定 COUNT 查询。
        maximum: 此读操作允许的最大 count。
    Returns:
        捕获到的原非负整数。
    Raises:
        HostStoreOperationReadError: count 物理形状漂移或资源边界溢出。
        sqlite3.Error: 原生读取失败传给 owner。
    """
    row = cast(_PhysicalRow | None, cursor.fetchone())
    if row is None or len(row) != 1 or type(row[0]) is not int or not 0 <= row[0] <= _I64_MAX:
        raise HostStoreOperationReadError("SCHEMA_DRIFT")
    if row[0] > maximum:
        raise HostStoreOperationReadError("INTERNAL_INTEGRITY")
    return row[0]


def _list_key_cursor(
    connection: sqlite3.Connection,
    fixed_from: str,
    parameters: _Parameters,
    primary: _TextColumn,
    order_by_time: _TextColumn,
    encoding: _NativeEncoding,
) -> sqlite3.Cursor:
    """以 SQLite 原生 BINARY 排序有界主键且只向 sorter 提供窄列。

    Args:
        connection: 同一 owner 的 SQLite 只读事务。
        fixed_from: 代码冻结的实体表和筛选条件。
        parameters: 经验证的绑定值。
        primary: 原实体真实主键的物理列及其字节边界。
        order_by_time: 已冻结的排序时间列及其字节边界。
        encoding: 当前库已验证的原生编码。
    Returns:
        只返回原主键 witness 的排序游标。
    Raises:
        sqlite3.Error: 原生筛选或排序失败，传给 owner。
    """
    key, key_cap = primary
    order_time, time_cap = order_by_time
    key_guard = _is_bounded_text_sql(key, key_cap, encoding)
    time_guard = _is_bounded_text_sql(order_time, time_cap, encoding)
    # 两个 CASE 保持 BINARY TEXT 比较。非法过宽值进入后续选中行校验且不会成为大排序键。
    order = (
        f" ORDER BY (CASE WHEN {time_guard} THEN {order_time} END) COLLATE BINARY DESC,"
        f" (CASE WHEN {key_guard} THEN {key} END) COLLATE BINARY ASC"
    )
    sql = "SELECT " + _observed_text_selection((primary,), encoding) + fixed_from + order + _LIMIT_LIST
    return _tuple_cursor(connection).execute(sql, parameters)


def _list_observation_rows(
    keys: sqlite3.Cursor,
    rows: sqlite3.Cursor,
    primary: _TextColumn,
    row_sql: str,
    encoding: _NativeEncoding,
    project: Callable[[_PhysicalRow, _NativeEncoding], _Projection],
) -> Iterator[_Projection]:
    """按先前锁定快照内的主键顺序读出每一个有界完整投影。

    Args:
        keys: 同一只读快照中只含主键有界 witness 的排序游标。
        rows: 同一快照内只运行固定原主键等值查找的游标。
        primary: 实体真实主键的物理列及其 byte cap。
        row_sql: 代码冻结的原表主键参数化查询。
        encoding: 同一快照已验证的原生编码。
        project: 实体固定的物理行校验与 DTO 构造。
    Yields:
        每次一个完整观察行，已释放该行的原物理字节。
    Raises:
        HostStoreOperationReadError: 选中主键或其精确行的形状不成立。
        sqlite3.Error: 原生读取失败由 owner 分类。
    """
    for witness in keys:
        (key,) = _read_physical_texts(
            cast(_PhysicalRow, witness), (primary,), encoding, nullable_indexes=frozenset(),
        )
        _bounded_text(key, primary[1], identifier=True)
        row = _selected_one(rows.execute(row_sql, (key,)))
        if row is None:
            raise HostStoreOperationReadError("SCHEMA_DRIFT")
        observation = project(row, encoding)
        del row
        yield observation
        del observation


def _read_session_v1(connection: sqlite3.Connection, request: HostStoreSessionReadRequestV1) -> bytes:
    """从原 sessions 读取可见普通记录并编码完整有界结果。

    Args:
        connection: 具备真实 owner 资格的同一只读事务连接。
        request: 精确原 session_id。
    Returns:
        已验证的规范 SESSION_RECORD 或 null。
    Raises:
        HostStoreOperationReadError: 请求、快照、行形状或资源约束失败。
        sqlite3.Error: 原生 SQLite 故障传给 owner。
    """
    encode_host_store_session_read_request_v1(request)
    encoding = _snapshot_encoding(connection)
    columns = _observed_text_selection(_SESSION_TEXT_COLUMNS, encoding)
    sql = f"SELECT {columns} FROM main.sessions WHERE session_id COLLATE BINARY=? AND {_SESSION_VISIBLE} LIMIT 2"
    row = _selected_one(_tuple_cursor(connection).execute(sql, (request.session_id,)))
    return encode_host_store_session_read_response_v1(
        HostStoreSessionReadResponseV1(None if row is None else _session_row(row, encoding)),
    )


def _list_sessions_v1(connection: sqlite3.Connection, request: HostStoreSessionListRequestV1) -> bytes:
    """读取原 Session 过滤列表并按 native BINARY 顺序单行编码。

    Args:
        connection: 同一真实 owner 的只读事务连接。
        request: 三个独立可为空筛选条件。
    Returns:
        全部已选的完整规范列表。
    Raises:
        HostStoreOperationReadError: 请求、快照、物理状态或资源限制不成立。
        sqlite3.Error: 原生故障传给 owner。
    """
    encode_host_store_session_list_request_v1(request)
    encoding = _snapshot_encoding(connection)
    parameters = (request.state, request.source, request.scene_name)
    count = _selected_list_count(connection, _SESSION_LIST_WHERE, parameters)
    primary = _SESSION_TEXT_COLUMNS[0]
    columns = _observed_text_selection(_SESSION_TEXT_COLUMNS, encoding)
    row_sql = f"SELECT {columns} FROM main.sessions WHERE session_id COLLATE BINARY=? LIMIT 2"
    with (
        closing(_list_key_cursor(connection, _SESSION_LIST_WHERE, parameters, primary, _SESSION_SORT_COLUMN, encoding)) as keys,
        closing(_tuple_cursor(connection)) as rows,
    ):
        selected = _list_observation_rows(keys, rows, primary, row_sql, encoding, _session_row)
        return _pack_session_list_v1(selected, count)


def _lane_row(connection: sqlite3.Connection, lane: str, cap: int) -> LaneReadRowV1:
    """查一个允许 lane 的真实 permit 数量，保留独立 cap。

    Args:
        connection: 已建立的同一快照。
        lane: 精确 lane。
        cap: 真实配置值或未知 lane 的 0。
    Returns:
        仅三项允许的普通观察标量。
    Raises:
        HostStoreOperationReadError: SQLite count 形态非法。
        sqlite3.Error: 原生故障传给 owner。
    """
    cursor = _tuple_cursor(connection).execute(_LANE_COUNT_SQL, (lane,))
    return LaneReadRowV1(lane, cap, _observed_count(cursor, maximum=_I64_MAX))


def _read_concurrency_v1(
    connection: sqlite3.Connection,
    request: HostStoreConcurrencyReadRequestV1,
    inventory: HostStoreConcurrencyLaneInventoryV1,
) -> bytes:
    """按真实生效配置读取指定或全部 lane，含零持有项。

    Args:
        connection: 同一真实 owner 的只读事务连接。
        request: 已验证的 ONE 或 ALL 选择。
        inventory: owner 的真实已解析配置投影。
    Returns:
        已验证规范 lane 列表。
    Raises:
        HostStoreOperationReadError: 请求、快照、inventory 或物理计数不成立。
        sqlite3.Error: 原生故障传给 owner。
    """
    encode_host_store_concurrency_read_request_v1(request)
    _schema_require(type(inventory) is HostStoreConcurrencyLaneInventoryV1)
    _ensure_read_snapshot(connection)
    configured = dict(inventory.lanes)
    if type(request) is HostStoreOneLaneRequestV1:
        cap = configured.get(request.lane, 0)
        result = HostStoreConcurrencyReadResponseV1("ONE_LANE", (_lane_row(connection, request.lane, cap),))
    else:
        ordered = sorted(configured, key=str.encode)
        result = HostStoreConcurrencyReadResponseV1(
            "ALL_LANES", tuple(_lane_row(connection, lane, configured[lane]) for lane in ordered),
        )
    return encode_host_store_concurrency_read_response_v1(result)


def _read_pending_turn_v1(connection: sqlite3.Connection, request: HostStorePendingTurnReadRequestV1) -> bytes:
    """读取原单行待办普通摘要。

    Args:
        connection: 同一真实 owner 的只读事务连接。
        request: 精确待办 ID 或 session-scene 唯一键。
    Returns:
        规范待办普通摘要或真实 null。
    Raises:
        HostStoreOperationReadError: 请求、快照、选中行或资源约束错误。
        sqlite3.Error: 原生故障传给 owner。
    """
    encode_host_store_pending_turn_read_request_v1(request)
    encoding = _snapshot_encoding(connection)
    columns = _observed_text_selection(_PENDING_TEXT_COLUMNS, encoding)
    parameters: _Parameters
    if type(request) is HostStorePendingTurnIdRequestV1:
        predicate = "pending_turn_id COLLATE BINARY=?"
        parameters = (request.pending_turn_id,)
    else:
        predicate = "session_id COLLATE BINARY=? AND scene_name COLLATE BINARY=?"
        matched = cast(HostStorePendingSessionSceneRequestV1, request)
        parameters = (matched.session_id, matched.scene_name)
    sql = f"SELECT {columns}, resumable FROM main.pending_conversation_turns WHERE {predicate} LIMIT 2"
    row = _selected_one(_tuple_cursor(connection).execute(sql, parameters))
    return encode_host_store_pending_turn_read_response_v1(
        HostStorePendingTurnReadResponseV1(None if row is None else _pending_row(row, encoding, ordered=False)),
    )


def _list_pending_turns_v1(connection: sqlite3.Connection, request: HostStorePendingTurnListRequestV1) -> bytes:
    """读取待办筛选摘要并保持 native BINARY 顺序。

    Args:
        connection: 同一真实 owner 的只读事务连接。
        request: 待办筛选值及精确 resumable 开关。
    Returns:
        未截断的完整规范待办列表。
    Raises:
        HostStoreOperationReadError: 请求、快照、选中行或包络错误。
        sqlite3.Error: 原生故障传给 owner。
    """
    encode_host_store_pending_turn_list_request_v1(request)
    encoding = _snapshot_encoding(connection)
    parameters = (request.session_id, request.scene_name, request.state, int(request.resumable_only))
    count = _selected_list_count(connection, _PENDING_LIST_WHERE, parameters)
    primary = _PENDING_TEXT_COLUMNS[0]
    columns = _observed_text_selection((*_PENDING_TEXT_COLUMNS, _PENDING_ORDER_TEXT_COLUMN), encoding)
    row_sql = (
        f"SELECT {columns}, resumable FROM main.pending_conversation_turns"
        " WHERE pending_turn_id COLLATE BINARY=? LIMIT 2"
    )
    with (
        closing(_list_key_cursor(connection, _PENDING_LIST_WHERE, parameters, primary, _PENDING_ORDER_TEXT_COLUMN, encoding)) as keys,
        closing(_tuple_cursor(connection)) as rows,
    ):
        selected = _list_observation_rows(keys, rows, primary, row_sql, encoding, partial(_pending_row, ordered=True))
        return _pack_pending_turn_list_v1(selected, count)


_RUN_KEY = ("r.run_id", _OBSERVATION_ID_CAP)
_RUN_TIME = ("r.created_at", _OBSERVATION_SHORT_TEXT_CAP)
_RUN_CANCEL_ID = "r.first_cancel_request_id"
_RUN_TEXT_COLUMNS: tuple[_TextColumn, ...] = (
    _RUN_KEY, ("r.session_id", _OBSERVATION_ID_CAP), ("r.service_type", _OBSERVATION_ID_CAP),
    ("r.scene_name", _OBSERVATION_ID_CAP), ("r.state", _OBSERVATION_SHORT_TEXT_CAP), _RUN_TIME,
    ("r.started_at", _OBSERVATION_SHORT_TEXT_CAP), ("r.completed_at", _OBSERVATION_SHORT_TEXT_CAP),
    ("r.error_summary", _RUN_ERROR_CAP), ("r.cancel_requested_at", _OBSERVATION_SHORT_TEXT_CAP),
    ("r.cancel_requested_reason", _OBSERVATION_SHORT_TEXT_CAP), (_RUN_CANCEL_ID, _RUN_CANCEL_ID_CAP),
    ("r.cancel_request_lineage", _OBSERVATION_SHORT_TEXT_CAP), ("r.cancel_reason", _OBSERVATION_SHORT_TEXT_CAP),
    ("r.owner_boot_id", _OBSERVATION_ID_CAP), ("r.metadata_json", _OBSERVATION_LONG_TEXT_CAP),
    ("r.run_visibility", _OBSERVATION_SHORT_TEXT_CAP),
)
_RUN_NULLABLE_TEXT = frozenset({1, 3, 6, 7, 8, 9, 10, 11, 13, 14})
_RUN_NATIVE_TEXT_CAPS = {_RUN_CANCEL_ID: _RUN_CANCEL_ID_CAP}
_RUN_VISIBLE = "r.run_visibility IS NOT 'PREPARATION' COLLATE BINARY"
_RUN_FROM = " FROM main.runs AS r WHERE "
_RUN_PRIMARY_KEY = "r.run_id COLLATE BINARY=?"
_RUN_ACTIVE_FILTER = "r.state COLLATE BINARY IN (" + ",".join(f"'{state}'" for state in _RUN_ACTIVE_STATES) + ")"
_RUN_OWNER_FILTER = (
    "r.owner_pid=? AND (r.owner_process_start_time IS NULL OR ? IS NULL OR r.owner_process_start_time=?)"
    " AND (r.owner_boot_id IS NULL OR ? IS NULL OR r.owner_boot_id COLLATE BINARY=?)"
)
_RUN_NUMBER_FIELDS = (
    ", typeof(r.owner_pid), r.owner_pid, typeof(r.owner_process_start_time), r.owner_process_start_time,"
    " typeof(r.row_version), r.row_version"
)


@dataclass(frozen=True, slots=True)
class _RunPhysicalRecordV1:
    """原主库的公开十九列及仅 broker 可见的原始分类。"""

    record: RunRecordV1
    visibility: HostStoreRunVisibilityV1


def _run_physical_record(row: _PhysicalRow, encoding: _NativeEncoding) -> _RunPhysicalRecordV1:
    """从有界 SQLite 原值验证私有三态并构造完整运行记录。

    Args:
        row: 按固定原始列顺序选中的有界物理投影。
        encoding: 同一 snapshot 已验主库 encoding。
    Returns:
        内含公开十九列和独立三态的物理记录。
    Raises:
        HostStoreOperationReadError: 原列数、存储类别或可见性前像漂移。
    """
    _schema_require(len(row) == len(_RUN_TEXT_COLUMNS) * 3 + 6)
    values = _read_physical_texts(
        row[:-6], _RUN_TEXT_COLUMNS, encoding, nullable_indexes=_RUN_NULLABLE_TEXT, native_caps=_RUN_NATIVE_TEXT_CAPS,
    )
    pid_type, pid, start_type, start, version_type, version = row[-6:]
    _schema_require(type(pid_type) is str and pid_type == "integer" and type(pid) is int)
    _schema_require(type(version_type) is str and version_type == "integer" and type(version) is int)
    _schema_require(
        type(start_type) is str and ((start_type == "null" and start is None) or (start_type == "real" and type(start) is float)),
    )
    start_bytes = pack(">d", cast(float, start)) if start is not None else None
    visibility = values[16]
    _schema_require(visibility in ("ORDINARY", "PREPARATION", "OUTCOME_VISIBLE"))
    record = RunRecordV1(
        cast(str, values[0]), values[1], cast(str, values[2]), values[3], cast(str, values[4]), cast(str, values[5]),
        values[6], values[7], values[8], values[9], values[10], values[11], cast(str, values[12]), values[13],
        cast(int, pid), start_bytes, values[14], cast(str, values[15]), cast(int, version),
    )
    if visibility == "PREPARATION":
        _schema_require(record.state == "created" and record.row_version == 0)
    if visibility == "OUTCOME_VISIBLE":
        _schema_require(record.state != "created" and record.row_version > 0)
    _schema_require(record.state != _RUN_PENDING or visibility == "OUTCOME_VISIBLE")
    return _RunPhysicalRecordV1(record, cast(HostStoreRunVisibilityV1, visibility))


def _run_sort_cursor(
    connection: sqlite3.Connection, predicates: str, parameters: _Parameters, encoding: _NativeEncoding,
) -> sqlite3.Cursor:
    """以数据库原生 BINARY 对两个受限字面键排序。

    Args:
        connection: 同一已钉住的只读快照。
        predicates: 代码内固定的候选筛选。
        parameters: 已验证的绑定值。
        encoding: 原主库 encoding。
    Returns:
        只输出 bounded key/time BLOB 的游标。
    Raises:
        sqlite3.Error: 原生读取失败交给 owner。
    """
    key_column, key_cap = _RUN_KEY
    time_column, time_cap = _RUN_TIME
    key_guard = _is_bounded_text_sql(key_column, key_cap, encoding)
    time_guard = _is_bounded_text_sql(time_column, time_cap, encoding)
    sql = (
        f"SELECT CASE WHEN {key_guard} THEN CAST({key_column} AS BLOB) END, "
        f"CASE WHEN {time_guard} THEN CAST({time_column} AS BLOB) END" + _RUN_FROM + predicates
        + f" ORDER BY CASE WHEN {time_guard} THEN {time_column} END COLLATE BINARY DESC, "
        f"CASE WHEN {key_guard} THEN {key_column} END COLLATE BINARY ASC"
    )
    return _tuple_cursor(connection).execute(sql, parameters)


def _decode_run_sort_keys(witness: _PhysicalRow, encoding: _NativeEncoding) -> tuple[str, str]:
    """解出窄排序脉络，损坏的键不被误判为缺失。

    Args:
        witness: 固定 SQLite 窄排序游标的两个 BLOB。
        encoding: 原主库 encoding。
    Returns:
        精确 run_id 和排序时间文本。
    Raises:
        HostStoreOperationReadError: SQL guard sentinel 或真实文本漂移。
    """
    _schema_require(type(witness) is tuple and len(witness) == 2)
    key, order_time = witness
    if type(key) is not bytes or type(order_time) is not bytes:
        raise HostStoreOperationReadError("SCHEMA_DRIFT")
    try:
        key_text = key.decode(encoding)
        time_text = order_time.decode(encoding)
    except UnicodeDecodeError:
        raise HostStoreOperationReadError("SCHEMA_DRIFT") from None
    _bounded_text(key_text, _OBSERVATION_ID_CAP, identifier=True)
    _validate_observation_time(time_text)
    return key_text, time_text


def _run_lookup_sql(predicates: str, encoding: _NativeEncoding) -> str:
    """生成无排序、定值且被原 PK 索引约束的物理投影。

    Args:
        predicates: 与 count 和 key sort 相同的固定列条件。
        encoding: 原主库 encoding。
    Returns:
        精确一主键的参数化 SQL。
    Raises:
        无。列名与 c07 catalog 固定。
    """
    selection = _observed_text_selection(_RUN_TEXT_COLUMNS, encoding, native_caps=_RUN_NATIVE_TEXT_CAPS)
    return (
        "SELECT " + selection + _RUN_NUMBER_FIELDS
        + " FROM main.runs AS r INDEXED BY sqlite_autoindex_runs_1 WHERE " + _RUN_PRIMARY_KEY
        + " AND " + predicates + " LIMIT 2"
    )


def _selected_run_rows(
    keys: sqlite3.Cursor, rows: sqlite3.Cursor, row_sql: str, parameters: _Parameters, encoding: _NativeEncoding,
    owner: OwnerIdentity | None,
) -> Iterator[RunRecordV1]:
    """在同一物理快照按真实排序键逐行补齐公开数据。

    Args:
        keys: 只持有顺序和两个短原生键的真实游标。
        rows: 同一连接专门的 PK 游标。
        row_sql: 子查询使用的固定 SQL。
        parameters: 固定选择谓词的绑定值。
        encoding: 同一连接读出的主库 encoding。
        owner: ACTIVE_FOR_OWNER 的真实条件，其余操作为 None。
    Yields:
        一条完整公开行，移除私有可见性。
    Raises:
        HostStoreOperationReadError: 主键、读取或 owner 形状漂移。
        sqlite3.Error: 原生失败交中央 owner。
    """
    for item in keys:
        key, order_time = _decode_run_sort_keys(cast(_PhysicalRow, item), encoding)
        physical = _selected_one(rows.execute(row_sql, (key, *parameters)))
        if physical is None:
            raise HostStoreOperationReadError("SCHEMA_DRIFT")
        observed = _run_physical_record(physical, encoding)
        row = observed.record
        _schema_require(observed.visibility != "PREPARATION" and (row.run_id, row.created_at) == (key, order_time))
        if owner is not None:
            actual = OwnerIdentity(
                pid=row.owner_pid, process_start_time=_run_start_value(row.owner_process_start_time, "SCHEMA_DRIFT"),
                boot_id=row.owner_boot_id,
            )
            _schema_require(actual.matches(owner))
        del physical, observed
        yield row
        del row


def _pack_run_read_snapshot(
    connection: sqlite3.Connection, predicates: str, parameters: _Parameters,
    *, maximum: int, owner: OwnerIdentity | None = None,
) -> bytes:
    """共同 owner 读取原 writer，随后在同快照观察 runs。

    Args:
        connection: 已由唯一 owner 持有的同一个只读事务。
        predicates: 仅由闭合 operation 选择的检索条件。
        parameters: 有界的已验绑定。
        maximum: 当前操作允许的最大条数。
        owner: 需要逐行原语义复核的 owner 条件。
    Returns:
        未截断的完整规范回复。
    Raises:
        HostStoreOperationReadError: 观测差异、物理值或数量/容量不符。
        sqlite3.Error: 原生查询失败。
    """
    writer = _read_writer_state_v1(connection, HostStoreWriterStateReadRequestV1()).writer
    encoding = _snapshot_encoding(connection)
    if maximum == 1:
        count_sql = "SELECT COUNT(*) FROM (SELECT 1" + _RUN_FROM + predicates + " LIMIT 2)"
        with closing(_tuple_cursor(connection).execute(count_sql, parameters)) as count_cursor:
            count = _observed_count(count_cursor, maximum=2)
        _schema_require(count <= maximum)
    else:
        count = _selected_list_count(connection, _RUN_FROM + predicates, parameters)
    row_sql = _run_lookup_sql(predicates, encoding)
    with closing(_run_sort_cursor(connection, predicates, parameters, encoding)) as keys:
        with closing(_tuple_cursor(connection)) as payload:
            rows = _selected_run_rows(keys, payload, row_sql, parameters, encoding, owner)
            return _pack_run_observation_v1(
                rows, count, writer.writer_epoch, writer.receipt_chain_head_sha256, maximum=maximum,
            )


def _read_run_v1(connection: sqlite3.Connection, request: HostStoreRunReadRequestV1) -> bytes:
    """在现有 SQLite 只读快照中查 exact 普通可见运行。

    Args:
        connection: 已由中央 owner 持有的代际和数据库范围。
        request: 唯一 EXACT_ID 请求。
    Returns:
        公共单行结果及真实观察。
    Raises:
        HostStoreOperationReadError: 请求、读取或响应合同失配。
        sqlite3.Error: 原生读失败交给 owner。
    """
    encode_host_store_run_read_request_v1(request)
    return _pack_run_read_snapshot(connection, _RUN_VISIBLE + " AND " + _RUN_PRIMARY_KEY, (request.run_id,), maximum=1)


def _list_runs_v1(connection: sqlite3.Connection, request: HostStoreRunListRequestV1) -> bytes:
    """在现有快照中完整读取闭合的三个普通 RUN 列表。

    Args:
        connection: 同一个受限 SQLite 只读事务。
        request: 已解析的 FILTERED、ACTIVE 或 ACTIVE_FOR_OWNER。
    Returns:
        原生顺序的公共记录、根和 writer 头。
    Raises:
        HostStoreOperationReadError: 请求、物理行、owner 或容量漂移。
        sqlite3.Error: 原生错误保留给中央 owner。
    """
    encode_host_store_run_list_request_v1(request)
    filters = [_RUN_VISIBLE]
    bindings: _Parameters = ()
    owner: OwnerIdentity | None = None
    if isinstance(request, HostStoreRunListFilteredRequestV1):
        filters_and_values = (
            ("r.session_id COLLATE BINARY=?", request.session_id),
            ("r.state COLLATE BINARY=?", request.state),
            ("r.service_type COLLATE BINARY=?", request.service_type),
        )
        for condition, value in filters_and_values:
            if value is not None:
                filters.append(condition)
                bindings = (*bindings, value)
    else:
        filters.append(_RUN_ACTIVE_FILTER)
        if isinstance(request, HostStoreRunListActiveForOwnerRequestV1):
            start = _run_start_value(request.owner_start, "INVALID_REQUEST")
            owner = OwnerIdentity(pid=request.owner_pid, process_start_time=start, boot_id=request.owner_boot)
            filters.append(_RUN_OWNER_FILTER)
            bindings = (request.owner_pid, start, start, request.owner_boot, request.owner_boot)
    return _pack_run_read_snapshot(connection, " AND ".join(filters), bindings, maximum=_OBSERVATION_LIST_CAP, owner=owner)


_CUTOVER_SOCKET_INVALID = "HOST_STORE_CUTOVER_PRIVATE_SOCKET_PLATFORM_INVALID"
_CUTOVER_SOCKET_MIN_FD = 3


class _CutoverPrivateSocketPlatformError(RuntimeError):
    """表示当前父端无法建立合规的唯一私有 socketpair。"""

    def __init__(self) -> None:
        """建立不包含底层路径或 FD 的固定错误。

        Args:
            无。
        Returns:
            无。
        Raises:
            无。
        """
        super().__init__(_CUTOVER_SOCKET_INVALID)


def _close_cutover_endpoint(endpoint: socket.socket) -> None:
    """关闭父端尚持有的描述符并使系统错误保持固定分类。

    Args:
        endpoint: 仅属于本次 pair 的端点。
    Returns:
        无。
    Raises:
        _CutoverPrivateSocketPlatformError: 底层关闭失败。
    """
    try:
        if endpoint.fileno() >= 0:
            endpoint.close()
    except OSError:
        raise _CutoverPrivateSocketPlatformError() from None


@contextmanager
def _open_cutover_private_socket_pair_v1() -> Iterator[tuple[socket.socket, socket.socket]]:
    """创建并核对父进程持有的私有顺序包通道。

    Args:
        无。
    Yields:
        依次为归属本次上下文的 server 和待子进程继承的端点。
    Raises:
        _CutoverPrivateSocketPlatformError: 平台、创建、核查或清理不成立。
    """
    platform_name = sys.platform
    if platform_name not in ("linux", "darwin"):
        raise _CutoverPrivateSocketPlatformError()
    with ExitStack() as owned:
        try:
            # 在实际选定 POSIX 平台后加载，缺少原生能力时直接拒绝。
            import fcntl

            kind = socket.SOCK_SEQPACKET
            create_kind: int = kind
            if platform_name == "linux":
                # 该原生常量在 Darwin 的 socket 模块中不存在。
                atomic_cloexec = getattr(socket, "SOCK_CLOEXEC", None)
                if not isinstance(atomic_cloexec, int) or atomic_cloexec <= 0:
                    raise _CutoverPrivateSocketPlatformError()
                create_kind |= atomic_cloexec
            server, child = socket.socketpair(socket.AF_UNIX, create_kind, 0)
            owned.callback(_close_cutover_endpoint, server)
            owned.callback(_close_cutover_endpoint, child)

            if server.fileno() == child.fileno():
                raise _CutoverPrivateSocketPlatformError()
            for endpoint in (server, child):
                fd = endpoint.fileno()
                if fd < _CUTOVER_SOCKET_MIN_FD:
                    raise _CutoverPrivateSocketPlatformError()
                if platform_name == "darwin":
                    original = fcntl.fcntl(fd, fcntl.F_GETFD)
                    fcntl.fcntl(fd, fcntl.F_SETFD, original | fcntl.FD_CLOEXEC)
                flags = fcntl.fcntl(fd, fcntl.F_GETFD)
                # getsockname 根据内核原 sockaddr family 生成 Python 值。
                name = endpoint.getsockname()
                if (
                    not ((type(name) is str and name == "") or (type(name) is bytes and name == b""))
                    or endpoint.getsockopt(socket.SOL_SOCKET, socket.SO_TYPE) != kind
                    or not flags & fcntl.FD_CLOEXEC
                ):
                    raise _CutoverPrivateSocketPlatformError()
        except (AttributeError, ImportError, OSError):
            raise _CutoverPrivateSocketPlatformError() from None
        yield server, child


@dataclass(frozen=True, slots=True)
class _MatchedRunCancelReceiptV1:
    """只包含已比对的字节材料，实际 live/SEALED 来源须由 owner 验证。"""

    result: HostStoreRunCancelFirstResultV1
    expected_operation_member: bytes
    receipt_ordinal: int
    receipt_sha256: str


def _match_run_cancel_original_receipt_v1(
    original: _RunCancelOriginalRequiredV1, raw: bytes, build_sha256: bytes,
) -> _MatchedRunCancelReceiptV1:
    """比对原回执结构与完整首办语义，不接触实际 SQLite 或归档来源。

    Args:
        original: 同 key 的当前普通原行和原申请。
        raw: 从待独立验证来源取得的 exact 原 wrapper bytes。
        build_sha256: 原请求附录待比对的 build 字节，不授予权限。
    Returns:
        原前后像及预期 kind3 成员，供 owner 比对实际索引。
    Raises:
        HostStoreRunCancelIdentityError: 结构、原行、业务或请求身份不合。
    """
    failure = "RUN_CANCEL_FIRST_REQUEST_IDENTITY_INVALID"
    if type(original) is not _RunCancelOriginalRequiredV1:
        raise HostStoreRunCancelIdentityError(failure)
    request, current = original.request, original.current
    serializer = HostStoreReceiptArchiveSerializerV1
    try:
        if _classify_sessionless_run_cancel_v1(request, current, original.visibility) != original:
            raise HostStoreRunCancelIdentityError(failure)
        receipt = serializer.decode_receipt(raw)
        fields = receipt.body.fields
        result_bytes = fields[_ReceiptKey.CANONICAL_RESULT_BYTES]
        clock = fields[_ReceiptKey.COMMITTED_AT_UTC_US]
        ordinal = fields[_ReceiptKey.RECEIPT_ORDINAL]
        if type(result_bytes) is not bytes or type(clock) is not int or type(ordinal) is not int:
            raise HostStoreRunCancelIdentityError(failure)
        result = decode_host_store_run_cancel_first_result_v1(result_bytes)
        origin = _classify_sessionless_run_cancel_v1(request, result.before, "ORDINARY")
        if not isinstance(origin, _RunCancelFirstCandidateV1):
            raise HostStoreRunCancelIdentityError(failure)
        plan = _plan_run_cancel_first_v1(origin, clock, build_sha256)
        post = result.after
        expected = {
            _ReceiptKey.OPERATION_ID: _RUN_CANCEL_OPERATION,
            _ReceiptKey.OPERATION_VERSION: 1,
            _ReceiptKey.OPERATION_CLASS: "MUTATION",
            _ReceiptKey.RESULT_CODE: "APPLIED",
            _ReceiptKey.CANONICAL_REQUEST_BYTES: plan.canonical_request_bytes,
            _ReceiptKey.REQUEST_SHA256: plan.request_sha256,
            _ReceiptKey.SEMANTIC_KEY_SHA256: plan.semantic_key_sha256,
            _ReceiptKey.RESULT_SHA256: plan.result_sha256,
            _ReceiptKey.PRE_BUSINESS_ROOT_SHA256: plan.pre_business_root_sha256,
            _ReceiptKey.POST_BUSINESS_ROOT_SHA256: plan.post_business_root_sha256,
            _ReceiptKey.RUN_CANCEL_RUN_ID: request.run_id,
            _ReceiptKey.RUN_CANCEL_REQUEST_ID: request.request_id,
            _ReceiptKey.RUN_CANCEL_FIRST_REQUEST_ID: request.request_id,
            _ReceiptKey.RUN_CANCEL_ROW_VERSION_AFTER: post.row_version,
        }
        if (
            any(fields[key] != value for key, value in expected.items())
            or result_bytes != plan.canonical_result_bytes
            or current.first_cancel_request_id != post.first_cancel_request_id
            or current.cancel_requested_reason != post.cancel_requested_reason
            or current.cancel_requested_at != post.cancel_requested_at
            or current.row_version < post.row_version
            or (current.row_version == post.row_version and current != post)
        ):
            raise HostStoreRunCancelIdentityError(failure)
        member = serializer.index_members(receipt).operation
        if member is None:
            raise HostStoreRunCancelIdentityError(failure)
        return _MatchedRunCancelReceiptV1(result, member, ordinal, receipt.receipt_sha256)
    except (HostStoreOperationReadError, HostStoreOperationReceiptSchemaError, HostStoreRunCancelIdentityError):
        raise HostStoreRunCancelIdentityError(failure) from None


_ZERO_WRITER_BOOT = bytes(16)
_NS_PER_US = 1000
_CLOCK_UNPROVEN = "HOST_STORE_WRITER_CLOCK_UNPROVEN"
_CLOCK_CONTINUITY_INVALID = "HOST_STORE_WRITER_CLOCK_CONTINUITY_INVALID"
_WriterClockCode = Literal["HOST_STORE_WRITER_CLOCK_UNPROVEN", "HOST_STORE_WRITER_CLOCK_CONTINUITY_INVALID"]


class HostStoreWriterClockError(RuntimeError):
    """只公开时钟样本或连续性失效的固定分类。"""

    def __init__(self, code: _WriterClockCode) -> None:
        """保存无原值的固定诊断。

        Args:
            code: 当前时钟边界的闭合失败值。
        Returns:
            无。
        Raises:
            无。
        """
        self.code = code
        super().__init__(code)


def _valid_writer_boot_id(boot: bytes) -> bool:
    """校验非零内核启动 UUID 的原字节形状。

    Args:
        boot: 当前或历史启动 UUID。
    Returns:
        精确 bytes、16字节且非零时为真。
    Raises:
        无。
    """
    return type(boot) is bytes and len(boot) == len(_ZERO_WRITER_BOOT) and boot != _ZERO_WRITER_BOOT


@dataclass(frozen=True, slots=True)
class HostStoreClockSampleV1:
    """同一内核坐标中的只读时钟事实。"""

    boot_id: bytes
    utc_us: int
    monotonic_us: int

    def __post_init__(self) -> None:
        """确保有效的样本类型与原 UTC/单调范围。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreWriterClockError: boot、UTC 或单调值无法表示。
        """
        if (
            not _valid_writer_boot_id(self.boot_id) or not _in_range(self.utc_us, 0, _MAX_UTC_US)
            or not _in_range(self.monotonic_us, 0, _I64_MAX)
        ):
            raise HostStoreWriterClockError(_CLOCK_UNPROVEN)


class HostStoreClockV1:
    """使用固有 Linux 来源的中央 owner 内部时钟。"""

    def sample(self) -> HostStoreClockSampleV1:
        """读取一对 native 时间并按整数转换到微秒。

        Args:
            无。
        Returns:
            严格 UUID16 及两种时间。本样本不提供业务权限。
        Raises:
            HostStoreWriterClockError: 原生来源、类型或时间范围无法证明。
        """
        try:
            boot, utc_ns, mono_ns = process_liveness._sample_linux_host_store_clock_v1()
        except process_liveness._LinuxHostStoreClockSourceError:
            raise HostStoreWriterClockError(_CLOCK_UNPROVEN) from None
        if type(utc_ns) is not int or type(mono_ns) is not int or utc_ns < 0 or mono_ns < 0:
            raise HostStoreWriterClockError(_CLOCK_UNPROVEN)
        return HostStoreClockSampleV1(boot, utc_ns // _NS_PER_US, mono_ns // _NS_PER_US)


def _check_host_store_writer_clock_v1(
    previous: WriterRecordV1, sample: HostStoreClockSampleV1, *, chain_boot_ids: frozenset[bytes],
) -> None:
    """纯校验给定 writer、合法样本与完整已见 boot 的连续性。

    Args:
        previous: 已从同一事务观察的原 writer projection。
        sample: 此次首办的已核源样本。
        chain_boot_ids: 已证健康完整链中出现过的 boot；当前层只校验值。
    Returns:
        无。此判断不提供后续写权限或来源证明。
    Raises:
        HostStoreWriterClockError: 样本无提交资格、时间回退或历史 boot 重用。
    """
    if (
        type(previous) is not WriterRecordV1 or type(sample) is not HostStoreClockSampleV1
        or type(chain_boot_ids) is not frozenset or any(not _valid_writer_boot_id(boot) for boot in chain_boot_ids)
    ):
        raise HostStoreWriterClockError(_CLOCK_CONTINUITY_INVALID)
    try:
        previous.__post_init__()
        sample.__post_init__()
    except (HostStoreOperationReadError, HostStoreWriterClockError):
        raise HostStoreWriterClockError(_CLOCK_CONTINUITY_INVALID) from None
    if sample.utc_us == 0 or sample.utc_us < previous.last_committed_utc_us:
        raise HostStoreWriterClockError(_CLOCK_CONTINUITY_INVALID)
    if previous.writer_epoch == 0:
        if chain_boot_ids:
            raise HostStoreWriterClockError(_CLOCK_CONTINUITY_INVALID)
        return
    if previous.boot_id not in chain_boot_ids:
        raise HostStoreWriterClockError(_CLOCK_CONTINUITY_INVALID)
    if sample.boot_id == previous.boot_id:
        if sample.monotonic_us < previous.last_clock_monotonic_us:
            raise HostStoreWriterClockError(_CLOCK_CONTINUITY_INVALID)
    elif sample.boot_id in chain_boot_ids:
        raise HostStoreWriterClockError(_CLOCK_CONTINUITY_INVALID)


_ADMIN_OPERATION = "ADMIN_INITIALIZE_OR_VERIFY_V3"
_ADMIN_PEER = "CUTOVER_ADMIN"
_ADMIN_UNIT = "CUTOVER_ADMIN_CLIENT"
_ADMIN_PURPOSE = "HOST_STORE_INITIALIZE"
_ADMIN_CAPABILITY = "ADMIN_INITIALIZE"
_ADMIN_BODY_DOMAIN = b"DAYU_HOST_STORE_ADMIN_CAPABILITY_BODY_V2\0"
_ADMIN_RECORD_DOMAIN = b"DAYU_HOST_STORE_ADMIN_CAPABILITY_RECORD_V2\0"
_ADMIN_SEMANTIC_DOMAIN = b"HOST_STORE_ADMIN_ONE_SHOT_V2\0"
_ADMIN_WINDOW_CAP_US = 300_000_000
_ADMIN_SCHEMA = 2
_ADMIN_ORDINAL = 1
_ADMIN_FIRST = 1
_ADMIN_VERIFY = 2
_ADMIN_HASH_KEY = 21
_ADMIN_REQUEST_WIDTH = 130
_ADMIN_READBACK = "ALREADY_APPLIED_READBACK"
_ADMIN_INVALID = "HOST_STORE_ADMIN_CONNECTION_CAPABILITY_INVALID"
_ADMIN_SEQUENCE = "HOST_STORE_CUTOVER_EXECUTION_SEQUENCE_INVALID"
_ADMIN_ZERO_SHA = bytes(32)
_ADMIN_ZERO_ID = bytes(16)
_AdminCode = Literal[
    "HOST_STORE_ADMIN_CONNECTION_CAPABILITY_INVALID", "HOST_STORE_CUTOVER_EXECUTION_SEQUENCE_INVALID",
]
_AdminPhase = Literal["AWAITING", "ISSUED", "IN_FLIGHT", "COMMIT_ASSOCIATED", "SETTLED", "UNKNOWN", "INVALIDATED"]
_AdminScalar = int | bytes | str | bool


class _CutoverAdminGuardError(RuntimeError):
    """父端能力和顺序边界的固定错误，不包含原值。"""

    def __init__(self, code: _AdminCode) -> None:
        """保存固定诊断。

        Args:
            code: 本边界允许的两个错误之一。
        Returns:
            无。
        Raises:
            无。
        """
        super().__init__(code)


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class HostStoreAdminOneShotCapabilityV2:
    """三段原签发记录共用的完整不可变字节前像。"""

    schema: Literal[2]
    cutover_execution_id: bytes
    broker_boot_id: bytes
    endpoint_generation: int
    connection_id: bytes
    authenticated_peer_class: Literal["CUTOVER_ADMIN"]
    unit_label: Literal["CUTOVER_ADMIN_CLIENT"]
    unit_build_sha256: bytes
    admin_sequence_ordinal: Literal[1, 2, 3]
    operation_id: Literal["ADMIN_INITIALIZE_OR_VERIFY_V3"] | _AdminTransformOperation
    purpose_code: Literal["HOST_STORE_INITIALIZE"] | _AdminTransformPurpose
    capability_code: Literal["ADMIN_INITIALIZE", "ADMIN_TRANSFORM"]
    prior_stage_result_sha256: bytes
    prior_receipt_ordinal: int
    prior_receipt_sha256: bytes
    prior_transform_bitmap: int
    expected_post_transform_bitmap: int
    pre_static_activation_sha256: bytes
    post_static_activation_sha256: bytes
    canonical_request_sha256: bytes
    capability_id: bytes
    capability_sha256: bytes
    nonce_sha256: bytes
    issued_monotonic_us: int
    expires_monotonic_us: int
    consumed: Literal[False]


def _admin_require(condition: bool, code: _AdminCode = _ADMIN_INVALID) -> None:
    """执行固定失败映射。

    Args:
        condition: 需要成立的内部不变量。
        code: 固定无原值错误。
    Returns:
        无。
    Raises:
        _CutoverAdminGuardError: 内部不变量不成立。
    """
    if not condition:
        raise _CutoverAdminGuardError(code)


def _admin_nonzero_sha(value: bytes) -> bool:
    """校验摘要宽度、精确类型和非哨兵状态。

    Args:
        value: 候选规范摘要。
    Returns:
        类型、宽度和非零检查结果。
    Raises:
        无。
    """
    return _is_bytes(value, 32) and value != _ADMIN_ZERO_SHA


def _admin_record_context(record: HostStoreAdminOneShotCapabilityV2) -> tuple[_AdminScalar, ...]:
    """给规范记录和父端独立比对使用相同 keys 1..19。

    Args:
        record: 当前待验证能力记录。
    Returns:
        原字段顺序的业务和连接属性。
    Raises:
        无。
    """
    return (
        record.cutover_execution_id, record.broker_boot_id, record.endpoint_generation, record.connection_id,
        record.authenticated_peer_class, record.unit_label, record.unit_build_sha256, record.admin_sequence_ordinal,
        record.operation_id, record.purpose_code, record.capability_code, record.prior_stage_result_sha256,
        record.prior_receipt_ordinal, record.prior_receipt_sha256, record.prior_transform_bitmap,
        record.expected_post_transform_bitmap, record.pre_static_activation_sha256, record.post_static_activation_sha256,
        record.canonical_request_sha256,
    )


def _admin_record_values(record: HostStoreAdminOneShotCapabilityV2) -> tuple[_AdminScalar, ...]:
    """检查完整标量形状和首办/重启组，并给出规范次序。

    Args:
        record: 当前待验证的 immutable record。
    Returns:
        26个闭合 CBOR 标量。
    Raises:
        _CutoverAdminGuardError: 类型、范围或相邻阶段属性失配。
    """
    _admin_require(type(record) is HostStoreAdminOneShotCapabilityV2)
    _admin_require(
        _in_range(record.schema, _ADMIN_SCHEMA, _ADMIN_SCHEMA)
        and _in_range(record.admin_sequence_ordinal, _ADMIN_ORDINAL, 3)
        and all(
            type(value) is str and value == expected
            for value, expected in (
                (record.authenticated_peer_class, _ADMIN_PEER), (record.unit_label, _ADMIN_UNIT),
            )
        )
        and record.consumed is False
        and all(_is_bytes(value, 16) and value != _ADMIN_ZERO_ID for value in (
            record.cutover_execution_id, record.broker_boot_id, record.connection_id, record.capability_id,
        ))
        and _in_range(record.endpoint_generation, 1, _I64_MAX)
        and _in_range(record.prior_receipt_ordinal, 0, _I64_MAX)
        and _in_range(record.prior_transform_bitmap, 0, 3)
        and _in_range(record.expected_post_transform_bitmap, 0, 3)
        and all(_admin_nonzero_sha(value) for value in (
            record.unit_build_sha256, record.pre_static_activation_sha256, record.post_static_activation_sha256,
            record.canonical_request_sha256, record.nonce_sha256,
        ))
        and _is_bytes(record.capability_sha256, 32)
        and _in_range(record.issued_monotonic_us, 0, _I64_MAX)
        and _in_range(record.expires_monotonic_us, record.issued_monotonic_us + 1, _I64_MAX)
        and record.expires_monotonic_us - record.issued_monotonic_us <= _ADMIN_WINDOW_CAP_US
    )
    if record.admin_sequence_ordinal != _ADMIN_ORDINAL:
        operation, purpose, before, after = admin_transform_spec_v1(record.admin_sequence_ordinal)
        _admin_require(
            all(type(value) is str for value in (record.operation_id, record.purpose_code, record.capability_code))
            and (record.operation_id, record.purpose_code, record.capability_code) == (operation, purpose, _ADMIN_TRANSFORM_CAPABILITY)
            and record.prior_receipt_ordinal > 0
            and _admin_nonzero_sha(record.prior_stage_result_sha256) and _admin_nonzero_sha(record.prior_receipt_sha256)
            and (
                (record.prior_transform_bitmap, record.expected_post_transform_bitmap) == (before, after)
                or (record.prior_transform_bitmap == record.expected_post_transform_bitmap
                    and record.prior_transform_bitmap & after == after
                    and record.pre_static_activation_sha256 == record.post_static_activation_sha256)
            )
        )
    else:
        _admin_require(all(
            type(actual) is str and actual == expected
            for actual, expected in (
                (record.operation_id, _ADMIN_OPERATION), (record.purpose_code, _ADMIN_PURPOSE),
                (record.capability_code, _ADMIN_CAPABILITY),
            )
        ))
    if record.admin_sequence_ordinal == _ADMIN_ORDINAL and record.prior_receipt_ordinal == 0:
        _admin_require(
            _is_bytes(record.prior_stage_result_sha256, 32) and record.prior_stage_result_sha256 == _ADMIN_ZERO_SHA
            and _is_bytes(record.prior_receipt_sha256, 32) and record.prior_receipt_sha256 == _ADMIN_ZERO_SHA
            and record.prior_transform_bitmap == 0
            and (record.expected_post_transform_bitmap != 0
                 or record.pre_static_activation_sha256 == record.post_static_activation_sha256)
        )
    elif record.admin_sequence_ordinal == _ADMIN_ORDINAL:
        _admin_require(
            _admin_nonzero_sha(record.prior_stage_result_sha256) and _admin_nonzero_sha(record.prior_receipt_sha256)
            and record.prior_transform_bitmap == record.expected_post_transform_bitmap
            and record.pre_static_activation_sha256 == record.post_static_activation_sha256
        )
    return (
        record.schema, *_admin_record_context(record), record.capability_id, record.capability_sha256, record.nonce_sha256,
        record.issued_monotonic_us, record.expires_monotonic_us, record.consumed,
    )


def _admin_digest(domain: bytes, raw: bytes) -> bytes:
    """散列受限规范字节和其长度。

    Args:
        domain: 已包含末尾 NUL 的固定域。
        raw: 对应规范前像。
    Returns:
        32字节摘要。
    Raises:
        无。
    """
    return sha256(domain + pack(">Q", len(raw)) + raw).digest()


def _admin_record_map(values: tuple[_AdminScalar, ...], *, omit_hash: bool) -> bytes:
    """按原键序编码完整记录或自排除的 Body。

    Args:
        values: 已验的26个原值。
        omit_hash: Body 编码仅移除原 key21，不重新编号。
    Returns:
        25或26对的规范 CBOR map。
    Raises:
        无。
    """
    return _header(5, len(values) - int(omit_hash)) + b"".join(
        _header(0, key) + (_encode_scalar(value) if isinstance(value, bytes) else _obs_scalar(value))
        for key, value in enumerate(values) if not omit_hash or key != _ADMIN_HASH_KEY
    )


def _encode_host_store_admin_capability_body_v2(record: HostStoreAdminOneShotCapabilityV2) -> bytes:
    """验证原标量，把自含摘要的值仅作为占位宽度检查。

    Args:
        record: 原完整记录。
    Returns:
        排除原 key21 的 Body。
    Raises:
        _CutoverAdminGuardError: 原字段类型或阶段不成立。
    """
    return _admin_record_map(_admin_record_values(record), omit_hash=True)


def _encode_host_store_admin_capability_record_v2(record: HostStoreAdminOneShotCapabilityV2) -> bytes:
    """重算 self-excluding SHA 后编码完整原记录。

    Args:
        record: 含原 key21 的完整待核记录。
    Returns:
        26个键按顺序的规范 CBOR。
    Raises:
        _CutoverAdminGuardError: 标量或摘要不成立。
    """
    values = _admin_record_values(record)
    body = _admin_record_map(values, omit_hash=True)
    _admin_require(record.capability_sha256 == _admin_digest(_ADMIN_BODY_DOMAIN, body))
    return _admin_record_map(values, omit_hash=False)


def _host_store_admin_capability_record_sha256_v2(record: HostStoreAdminOneShotCapabilityV2) -> bytes:
    """散列通过原摘要校验后的完整规范 record。

    Args:
        record: 待验证的全部签发属性。
    Returns:
        完整记录的域分隔 SHA。
    Raises:
        _CutoverAdminGuardError: record 形状或原 key21 摘要不成立。
    """
    return _admin_digest(_ADMIN_RECORD_DOMAIN, _encode_host_store_admin_capability_record_v2(record))


def _admin_semantic_key(record: HostStoreAdminOneShotCapabilityV2, record_sha256: bytes) -> bytes:
    """用已经核过的记录摘要编码原语义键。

    Args:
        record: 已验证的记录。
        record_sha256: 由原完整记录刚核出的独立摘要。
    Returns:
        六输入的原语义键。
    Raises:
        无。
    """
    return _admin_semantic_values_v2(
        record.cutover_execution_id, record.admin_sequence_ordinal, record_sha256,
        record.nonce_sha256, record.operation_id, record.canonical_request_sha256,
    )


def _admin_semantic_values_v2(
    execution: bytes, ordinal: int, record_sha: bytes, nonce_sha: bytes, operation: str, request_sha: bytes,
) -> bytes:
    """按原域从当前签发或已读回历史关联复算语义键。

    Args:
        execution: 原 cutover 身份。
        ordinal: 原阶段序号。
        record_sha: 原完整能力记录摘要。
        nonce_sha: 原现场 nonce 摘要。
        operation: 精确阶段操作。
        request_sha: 原规范请求摘要。
    Returns:
        与原 A0 一致的语义键。
    Raises:
        无。调用方核过全部序号及摘要。
    """
    return _admin_digest(_ADMIN_SEMANTIC_DOMAIN, _run_map((1, execution, ordinal, record_sha, nonce_sha, operation, request_sha)))


def _host_store_admin_one_shot_semantic_key_v2(record: HostStoreAdminOneShotCapabilityV2) -> bytes:
    """从受检原能力恢复 ordinal 1 的六输入语义键。

    Args:
        record: 待验证的完整能力记录。
    Returns:
        操作 ID 与其原请求的语义键。
    Raises:
        _CutoverAdminGuardError: 能力形状或摘要失配。
    """
    return _admin_semantic_key(record, _host_store_admin_capability_record_sha256_v2(record))


class _CutoverAdminConnectionIdentityV2:
    """仅供同一父端状态按实例比较的私有连接标识。"""

    __slots__ = ()


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class _CutoverAdminOrdinal1ExpectedV2:
    """由将来的已准入父端独立提供的原连接、请求和历史期待。"""

    cutover_execution_id: bytes
    broker_boot_id: bytes
    endpoint_generation: int
    connection_id: bytes
    unit_build_sha256: bytes
    prior_stage_result_sha256: bytes
    prior_receipt_ordinal: int
    prior_receipt_sha256: bytes
    prior_transform_bitmap: int
    expected_post_transform_bitmap: int
    pre_static_activation_sha256: bytes
    post_static_activation_sha256: bytes
    canonical_request_sha256: bytes
    defining_receipt_segment_id: int
    connection: _CutoverAdminConnectionIdentityV2
    established_scope_sha256: bytes
    accepted_prepared_record_sha256: bytes
    original_predecessor_root: bytes
    original_receipt_sha256: bytes | None
    original_result_sha256: bytes | None


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class _CutoverAdminOrdinal1CommitAssociationV2:
    """首次真实 COMMIT 前必须冻结的 typed 结果和收据关联。"""

    capability_record_sha256: bytes
    semantic_key_sha256: bytes
    canonical_request_sha256: bytes
    canonical_result_sha256: bytes
    post_transform_bitmap: int
    post_static_activation_sha256: bytes
    defining_receipt_segment_id: int
    defining_receipt_ordinal: int
    defining_receipt_sha256: bytes


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class _CutoverAdminOrdinal1AlreadyAppliedReadbackV2:
    """重启只读证明，分别保留当前定义收据和历史初始化收据。"""

    code: Literal["ALREADY_APPLIED_READBACK"]
    current_capability_record_sha256: bytes
    current_request_sha256: bytes
    current_defining_segment_id: int
    current_defining_ordinal: int
    current_defining_receipt_sha256: bytes
    current_defining_result_sha256: bytes
    current_transform_bitmap: int
    current_static_activation_sha256: bytes
    original_receipt_segment_id: int
    original_receipt_ordinal: int
    original_receipt_sha256: bytes
    original_result_sha256: bytes


_AdminSettlement = _CutoverAdminOrdinal1CommitAssociationV2 | _CutoverAdminOrdinal1AlreadyAppliedReadbackV2


@dataclass(frozen=True, slots=True, repr=False)
class _CutoverAdminOrdinal1BindingV2:
    """完成本地检查后为当前一次 reserve 保留的输入。"""

    record: HostStoreAdminOneShotCapabilityV2
    expected: _CutoverAdminOrdinal1ExpectedV2
    connection: _CutoverAdminConnectionIdentityV2
    request_bytes: bytes
    record_sha256: bytes
    semantic_key_sha256: bytes


def _admin_live_window(record: HostStoreAdminOneShotCapabilityV2, now_us: int) -> None:
    """要求当前父端单调读数位于原含首不含尾的窗口。

    Args:
        record: 已验证的签发窗口。
        now_us: 当前父端的独立单调读数。
    Returns:
        无。
    Raises:
        _CutoverAdminGuardError: 未到签发、已过期或类型错误。
    """
    _admin_require(_in_range(now_us, record.issued_monotonic_us, record.expires_monotonic_us - 1))


def _admin_expected_context(
    record: HostStoreAdminOneShotCapabilityV2, expected: _CutoverAdminOrdinal1ExpectedV2,
) -> Literal[1, 2]:
    """将全部可变 record 字段同父端的独立期待匹配。

    Args:
        record: 已验证字节合同的原能力记录。
        expected: 未来父端从独立可信事实得到的期待投影。
    Returns:
        原状态确定的唯一 INITIALIZE 或 VERIFY action。
    Raises:
        _CutoverAdminGuardError: 类型、当前 defining 或原历史期待不匹配。
    """
    parent_projection = (
        expected.cutover_execution_id, expected.broker_boot_id, expected.endpoint_generation, expected.connection_id,
        _ADMIN_PEER, _ADMIN_UNIT, expected.unit_build_sha256, _ADMIN_ORDINAL,
        _ADMIN_OPERATION, _ADMIN_PURPOSE, _ADMIN_CAPABILITY, expected.prior_stage_result_sha256,
        expected.prior_receipt_ordinal, expected.prior_receipt_sha256, expected.prior_transform_bitmap,
        expected.expected_post_transform_bitmap, expected.pre_static_activation_sha256, expected.post_static_activation_sha256,
        expected.canonical_request_sha256,
    )
    _admin_require(all(
        type(actual) is type(parent) and actual == parent
        for actual, parent in zip(_admin_record_context(record), parent_projection, strict=True)
    ))
    historical_sha = expected.original_receipt_sha256
    historical_result = expected.original_result_sha256
    if record.prior_receipt_ordinal == 0:
        _admin_require(
            _in_range(expected.defining_receipt_segment_id, 0, 0)
            and expected.expected_post_transform_bitmap == 0 and historical_sha is None and historical_result is None,
        )
        return _ADMIN_FIRST
    _admin_require(
        _in_range(expected.defining_receipt_segment_id, 1, _I64_MAX)
        and historical_sha is not None and _admin_nonzero_sha(historical_sha)
        and historical_result is not None and _admin_nonzero_sha(historical_result),
    )
    # 当前 defining 仍为原初始化时，物理位置及两个摘要应一起相等。
    if record.prior_receipt_ordinal == _ADMIN_ORDINAL:
        _admin_require(
            expected.defining_receipt_segment_id == _ADMIN_ORDINAL
            and record.prior_transform_bitmap == 0
            and record.prior_receipt_sha256 == historical_sha
            and record.prior_stage_result_sha256 == historical_result,
        )
    else:
        _admin_require(record.prior_receipt_sha256 != historical_sha and record.prior_stage_result_sha256 != historical_result)
    return _ADMIN_VERIFY


def _admin_match_requests(
    record: HostStoreAdminOneShotCapabilityV2, expected: _CutoverAdminOrdinal1ExpectedV2,
    expected_request_bytes: bytes, received_request_bytes: bytes, action: Literal[1, 2],
) -> None:
    """用唯一 B1a codec 核验两个独立来源的 130B 请求。

    Args:
        record: 当前已验证的原能力记录。
        expected: 父端独立冻结的原请求和现况。
        expected_request_bytes: 父端已从独立投影生成的原请求。
        received_request_bytes: 同一实际连接上接收的原业务字节。
        action: 由原收据分支而定的 INITIALIZE 或 VERIFY。
    Returns:
        无。
    Raises:
        _CutoverAdminGuardError: 任一来源的字节、字段、动作或哈希不符。
    """
    _admin_require(all(
        _is_bytes(value, _ADMIN_REQUEST_WIDTH) for value in (expected_request_bytes, received_request_bytes)
    ))
    try:
        parent = decode_host_store_admin_initialize_request_v1(expected_request_bytes)
        received = decode_host_store_admin_initialize_request_v1(received_request_bytes)
        independent = HostStoreAdminInitializeRequestV1(
            expected.cutover_execution_id, action, expected.established_scope_sha256,
            expected.accepted_prepared_record_sha256, expected.original_predecessor_root,
        )
        canonical = encode_host_store_admin_initialize_request_v1(independent)
    except HostStoreOperationReadError:
        raise _CutoverAdminGuardError(_ADMIN_INVALID) from None
    _admin_require(
        parent == independent and received == independent and expected_request_bytes == canonical == received_request_bytes
        and sha256(canonical).digest() == record.canonical_request_sha256
    )


def _admin_match_commit_association(
    association: _CutoverAdminOrdinal1CommitAssociationV2, binding: _CutoverAdminOrdinal1BindingV2,
) -> None:
    """检查首次分支的 exact 预提交关联。

    Args:
        association: 未来同一真实写事务在 COMMIT 前构造的收据事实。
        binding: 当前保留的一次性请求。
    Returns:
        无。
    Raises:
        _CutoverAdminGuardError: 阶段、语义键或结果身份不符。
    """
    record = binding.record
    _admin_require(
        type(association) is _CutoverAdminOrdinal1CommitAssociationV2 and record.prior_receipt_ordinal == 0
        and _in_range(association.post_transform_bitmap, 0, 0)
        and _in_range(association.defining_receipt_segment_id, _ADMIN_ORDINAL, _ADMIN_ORDINAL)
        and _in_range(association.defining_receipt_ordinal, _ADMIN_ORDINAL, _ADMIN_ORDINAL)
        and all(_admin_nonzero_sha(value) for value in (
            association.capability_record_sha256, association.semantic_key_sha256, association.canonical_request_sha256,
            association.canonical_result_sha256, association.post_static_activation_sha256, association.defining_receipt_sha256,
        ))
        and association.capability_record_sha256 == binding.record_sha256
        and association.semantic_key_sha256 == binding.semantic_key_sha256
        and association.canonical_request_sha256 == record.canonical_request_sha256
        and association.post_static_activation_sha256 == record.post_static_activation_sha256,
        _ADMIN_SEQUENCE,
    )


def _admin_match_readback(
    readback: _CutoverAdminOrdinal1AlreadyAppliedReadbackV2, binding: _CutoverAdminOrdinal1BindingV2,
) -> None:
    """检查重启只读结算的两个不同时间位置的回执。

    Args:
        readback: 未来只读验证者返回的 typed 当前和历史事实。
        binding: 当前保留的一次性 VERIFY 请求。
    Returns:
        无。
    Raises:
        _CutoverAdminGuardError: 当前或原历史证据不符。
    """
    record, expected = binding.record, binding.expected
    _admin_require(
        type(readback) is _CutoverAdminOrdinal1AlreadyAppliedReadbackV2 and record.prior_receipt_ordinal > 0
        and type(readback.code) is str and readback.code == _ADMIN_READBACK
        and _in_range(readback.current_defining_segment_id, expected.defining_receipt_segment_id, expected.defining_receipt_segment_id)
        and _in_range(readback.current_defining_ordinal, record.prior_receipt_ordinal, record.prior_receipt_ordinal)
        and _in_range(readback.current_transform_bitmap, record.prior_transform_bitmap, record.prior_transform_bitmap)
        and _in_range(readback.original_receipt_segment_id, _ADMIN_ORDINAL, _ADMIN_ORDINAL)
        and _in_range(readback.original_receipt_ordinal, _ADMIN_ORDINAL, _ADMIN_ORDINAL)
        and all(_admin_nonzero_sha(value) and value == expected_value for value, expected_value in (
            (readback.current_capability_record_sha256, binding.record_sha256),
            (readback.current_request_sha256, record.canonical_request_sha256),
            (readback.current_defining_receipt_sha256, record.prior_receipt_sha256),
            (readback.current_defining_result_sha256, record.prior_stage_result_sha256),
            (readback.current_static_activation_sha256, record.post_static_activation_sha256),
            (readback.original_receipt_sha256, expected.original_receipt_sha256),
            (readback.original_result_sha256, expected.original_result_sha256),
        )),
        _ADMIN_SEQUENCE,
    )


def _admin_match_initialized_result(
    raw: bytes, digest: bytes, binding: _CutoverAdminOrdinal1BindingV2,
) -> HostStoreAdminInitializedResultV1:
    """读取 exact INITIALIZED 内容，仅返回本地结算校验材料。

    Args:
        raw: 来自原持久记录的完整业务结果字节。
        digest: 从已选原收据核过的裸 SHA。
        binding: 此次同连接保留的原 execution、P 与 PREPARED。
    Returns:
        由单一 B1a codec 严格验证后的原结果。
    Raises:
        _CutoverAdminGuardError: 原业务记录或摘要失配。
    """
    try:
        result = decode_host_store_admin_initialized_result_v1(raw)
    except HostStoreOperationReadError:
        raise _CutoverAdminGuardError(_ADMIN_SEQUENCE) from None
    expected = binding.expected
    _admin_require(
        sha256(raw).digest() == digest and result.cutover_execution_id == expected.cutover_execution_id
        and result.original_predecessor_root == expected.original_predecessor_root
        and result.prepared_record_sha256 == expected.accepted_prepared_record_sha256,
        _ADMIN_SEQUENCE,
    )
    return result


class _CutoverAdminOrdinal1ConnectionStateV2:
    """一份父端本地能力状态。没有安装、认证、业务派发或帧发送入口。"""

    __slots__ = ("_phase", "_binding", "_commit", "_settlement")

    def __init__(self) -> None:
        """建立未绑定的本地守卫。

        Args:
            无。
        Returns:
            无。
        Raises:
            无。
        """
        self._phase: _AdminPhase = "AWAITING"
        self._binding: _CutoverAdminOrdinal1BindingV2 | None = None
        self._commit: _CutoverAdminOrdinal1CommitAssociationV2 | None = None
        self._settlement: _AdminSettlement | None = None

    def __reduce_ex__(self, protocol: SupportsIndex) -> NoReturn:
        """禁止复制、持久化和跨进程恢复这份连接内存状态。

        Args:
            protocol: Python 复制协议版本。本对象不支持任何版本。
        Returns:
            无。
        Raises:
            _CutoverAdminGuardError: 请求导出本地状态。
        """
        raise _CutoverAdminGuardError(_ADMIN_SEQUENCE)

    @property
    def phase(self) -> _AdminPhase:
        """读取父端本地的固定状态。

        Args:
            无。
        Returns:
            当前状态标签。
        Raises:
            无。
        """
        return self._phase

    @property
    def settlement(self) -> _AdminSettlement | None:
        """读取本地结算事实，留给未来独立的帧所有者。

        Args:
            无。
        Returns:
            已核对的 typed 事实，不包含业务结果原字节。
        Raises:
            无。
        """
        return self._settlement

    def admit_record(
        self, record: HostStoreAdminOneShotCapabilityV2, expected: _CutoverAdminOrdinal1ExpectedV2,
        connection: _CutoverAdminConnectionIdentityV2, expected_request_bytes: bytes, received_request_bytes: bytes,
        now_us: int,
    ) -> None:
        """绑定一份已准备好的候选，不签发现场能力。

        Args:
            record: 父端选中的待核 immutable record。
            expected: 从独立原事实得到的严格期待。
            connection: 同一父进程私有连接身份实例。
            expected_request_bytes: 父端独立构造的字节。
            received_request_bytes: 从该连接收到的另外一份原字节。
            now_us: 父端当前单调读数。
        Returns:
            无。
        Raises:
            _CutoverAdminGuardError: 顺序、记录、时间、身份或字节不成立。
        """
        _admin_require(self._phase == "AWAITING", _ADMIN_SEQUENCE)
        _admin_require(
            type(expected) is _CutoverAdminOrdinal1ExpectedV2
            and type(connection) is _CutoverAdminConnectionIdentityV2 and connection is expected.connection,
        )
        record_sha256 = _host_store_admin_capability_record_sha256_v2(record)
        action = _admin_expected_context(record, expected)
        _admin_live_window(record, now_us)
        _admin_match_requests(record, expected, expected_request_bytes, received_request_bytes, action)
        self._binding = _CutoverAdminOrdinal1BindingV2(
            record, expected, connection, expected_request_bytes, record_sha256, _admin_semantic_key(record, record_sha256),
        )
        self._phase = "ISSUED"

    def _binding_for(self, connection: _CutoverAdminConnectionIdentityV2) -> _CutoverAdminOrdinal1BindingV2:
        """给现有合法步骤取得同一连接上保留的原事实。

        Args:
            connection: 当前调用的原连接实例。
        Returns:
            仅本次的原绑定。
        Raises:
            _CutoverAdminGuardError: 尚未绑定或连接实例不符。
        """
        binding = self._binding
        if binding is None:
            raise _CutoverAdminGuardError(_ADMIN_SEQUENCE)
        _admin_require(connection is binding.connection)
        return binding

    def reserve(
        self, record: HostStoreAdminOneShotCapabilityV2, connection: _CutoverAdminConnectionIdentityV2,
        request_bytes: bytes, now_us: int,
    ) -> Literal["DISPATCH_ONCE", "IN_FLIGHT"]:
        """至多产生一次可派发指示，完全匹配的在途重复仅返回在途。

        Args:
            record: 当前调用方持有的同一记录实例。
            connection: 原连接实例。
            request_bytes: 同一请求原字节。
            now_us: 当前父端单调读数。
        Returns:
            一次派发或已在途的内部标签。
        Raises:
            _CutoverAdminGuardError: 顺序、身份、窗口或请求不符。
        """
        _admin_require(self._phase in ("ISSUED", "IN_FLIGHT", "COMMIT_ASSOCIATED"), _ADMIN_SEQUENCE)
        binding = self._binding_for(connection)
        _admin_require(record is binding.record and type(request_bytes) is bytes and request_bytes == binding.request_bytes)
        _admin_live_window(record, now_us)
        if self._phase == "ISSUED":
            self._phase = "IN_FLIGHT"
            return "DISPATCH_ONCE"
        return "IN_FLIGHT"

    def associate_commit(
        self, association: _CutoverAdminOrdinal1CommitAssociationV2, connection: _CutoverAdminConnectionIdentityV2, now_us: int,
    ) -> None:
        """在真实 COMMIT 前固定首次分支的 typed 关联。

        Args:
            association: 同事务候选结果、回执和身份锚点。
            connection: 处于可用窗口内的原连接。
            now_us: 父端当前单调读数。
        Returns:
            无。
        Raises:
            _CutoverAdminGuardError: 不可关联，或绑定已经不再有效。
        """
        _admin_require(self._phase == "IN_FLIGHT", _ADMIN_SEQUENCE)
        binding = self._binding_for(connection)
        _admin_live_window(binding.record, now_us)
        _admin_match_commit_association(association, binding)
        self._commit, self._phase = association, "COMMIT_ASSOCIATED"

    def _settle(self, settlement: _AdminSettlement) -> None:
        """消费原记录并仅保留已核对的本地证据。

        Args:
            settlement: 通过当前分支完全核验的 typed 结算。
        Returns:
            无。
        Raises:
            无。
        """
        self._binding = None
        self._commit = None
        self._settlement, self._phase = settlement, "SETTLED"

    def complete_committed(
        self, association: _CutoverAdminOrdinal1CommitAssociationV2, persisted_result_bytes: bytes,
        connection: _CutoverAdminConnectionIdentityV2,
    ) -> None:
        """绑定已提交的原 INITIALIZED 事实，有持久证据的父端才能调用。

        Args:
            association: 原 COMMIT association 的精确读回。
            persisted_result_bytes: 原持久 Body 的完整业务结果。
            connection: 保留的原连接实例。
        Returns:
            无。
        Raises:
            _CutoverAdminGuardError: 提交顺序、身份或读回不符。
        """
        _admin_require(self._phase == "COMMIT_ASSOCIATED", _ADMIN_SEQUENCE)
        binding = self._binding_for(connection)
        _admin_match_commit_association(association, binding)
        _admin_require(association == self._commit, _ADMIN_SEQUENCE)
        result = _admin_match_initialized_result(persisted_result_bytes, association.canonical_result_sha256, binding)
        _admin_require(
            result.post_activation_manifest_sha256 == association.post_static_activation_sha256
            and result.original_capability_record_sha256 == binding.record_sha256
            and result.original_nonce_sha256 == binding.record.nonce_sha256,
            _ADMIN_SEQUENCE,
        )
        self._settle(association)

    def complete_verified_readback(
        self, readback: _CutoverAdminOrdinal1AlreadyAppliedReadbackV2, original_persisted_result_bytes: bytes,
        connection: _CutoverAdminConnectionIdentityV2, now_us: int,
    ) -> None:
        """结算真实先前记录的只读证据，消费当前 VERIFY 能力。

        Args:
            readback: 已独立验证的当前 defining 和当初 INITIALIZED。
            original_persisted_result_bytes: 当初原持久结果，供本地比对。
            connection: 今次原连接实例。
            now_us: 当前父端的独立单调读数。
        Returns:
            无。
        Raises:
            _CutoverAdminGuardError: 类型、历史、阶段或原业务结果不符。
        """
        _admin_require(self._phase == "IN_FLIGHT", _ADMIN_SEQUENCE)
        binding = self._binding_for(connection)
        _admin_live_window(binding.record, now_us)
        _admin_match_readback(readback, binding)
        result = _admin_match_initialized_result(
            original_persisted_result_bytes, readback.original_result_sha256, binding,
        )
        if binding.record.prior_receipt_ordinal == _ADMIN_ORDINAL:
            _admin_require(
                result.post_activation_manifest_sha256 == binding.record.post_static_activation_sha256, _ADMIN_SEQUENCE,
            )
        self._settle(readback)

    def mark_commit_unknown(self, connection: _CutoverAdminConnectionIdentityV2) -> None:
        """确切结算未知时停止本次阶段，保留待判关联。

        Args:
            connection: 已有关联的原连接实例。
        Returns:
            无。
        Raises:
            _CutoverAdminGuardError: 尚无原关联或连接不符。
        """
        _admin_require(self._phase == "COMMIT_ASSOCIATED", _ADMIN_SEQUENCE)
        self._binding_for(connection)
        self._binding, self._phase = None, "UNKNOWN"

    def invalidate(self) -> None:
        """撤销本地连接状态并释放所有本地输入引用。

        Args:
            无。
        Returns:
            无。
        Raises:
            无。
        """
        self._binding = self._commit = self._settlement = None
        self._phase = "INVALIDATED"


_CUTOVER_POLL_CAP_MS = 25
_CUTOVER_NS_PER_MS = 1_000_000
_CUTOVER_U32_MAX = (1 << 32) - 1
_CUTOVER_I31_MAX = (1 << 31) - 1
_CUTOVER_U64_MAX = (1 << 64) - 1
_CUTOVER_UCRED = Struct("=iII")
_CUTOVER_RIGHT = Struct("=i")
_CUTOVER_PASSCRED = 16
_CUTOVER_CREDENTIALS = 2
_CUTOVER_RECEIVE_CLOEXEC = 0x40000000
_CutoverFdIdentity = tuple[int, int, int]


@dataclass(frozen=True, slots=True, repr=False)
class _CutoverFirstStdioV1:
    """父独占的 /dev/null 事实，供实际 stdio 三槽投影比对。"""

    fd: int
    identity: _CutoverFdIdentity


def _cutover_fd_identity(info: os.stat_result) -> _CutoverFdIdentity:
    """只投影受证 vnode 的设备、inode 及 mode。

    Args:
        info: 真实本地 FD 的 stat。
    Returns:
        与已接受的 Linux F0 三项等值的原值。
    Raises:
        无。
    """
    return info.st_dev, info.st_ino, info.st_mode


def _cutover_stdio_identity(fd: int) -> _CutoverFdIdentity:
    """校验仍独占的父 stdio 设备和打开模式。

    Args:
        fd: 原持有 /dev/null 的句柄。
    Returns:
        合法原设备的同代身份。
    Raises:
        _CutoverPrivateSocketPlatformError: 路径、类型、真实 rdev 或 flags 不成立。
        OSError: 本次系统读回失败。
    """
    import fcntl

    info = os.fstat(fd)
    if (
        fd < _CUTOVER_SOCKET_MIN_FD or not stat.S_ISCHR(info.st_mode)
        or (os.major(info.st_rdev), os.minor(info.st_rdev)) != (1, 3)
        or os.get_inheritable(fd)
        or fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE != os.O_RDWR
    ):
        raise _CutoverPrivateSocketPlatformError()
    return _cutover_fd_identity(info)


@contextmanager
def _open_cutover_first_stdio_v1() -> Iterator[_CutoverFirstStdioV1]:
    """持有一次 Linux 正确的 /dev/null，供原父真实 Popen 映射三槽。

    Args:
        无。
    Yields:
        保留的父句柄及在 spawn 之前取得的独立 vnode。
    Raises:
        _CutoverPrivateSocketPlatformError: 平台、设备、读取或关闭异常。
    """
    if sys.platform != "linux":
        raise _CutoverPrivateSocketPlatformError()
    try:
        fd = os.open("/dev/null", os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC)
    except (AttributeError, OSError):
        raise _CutoverPrivateSocketPlatformError() from None
    try:
        try:
            before = _cutover_stdio_identity(fd)
        except (AttributeError, ImportError, OSError, ValueError):
            raise _CutoverPrivateSocketPlatformError() from None
        yield _CutoverFirstStdioV1(fd, before)
    finally:
        try:
            os.close(fd)
        except OSError:
            raise _CutoverPrivateSocketPlatformError() from None


@dataclass(slots=True, repr=False)
class _CutoverFirstFrameControlsV1:
    """父两阶段及内部所有 F0 读共用的截止、取消和单调高水位。"""

    deadline_monotonic_ns: int
    epoch_sha256: str
    clock: HostStoreQuiescenceMonotonicClockV1
    cancellation: HostStoreQuiescenceCancellationV1
    last_ns: int = 0

    def monotonic_epoch_identity_sha256(self) -> str:
        """返回仍与原同代期待相等的完整时钟身份。

        Args:
            无。
        Returns:
            同一个已验代 SHA。
        Raises:
            _CutoverPrivateSocketPlatformError: 当前单调代发生变化。
        """
        epoch = self.clock.monotonic_epoch_identity_sha256()
        if type(epoch) is not str or epoch != self.epoch_sha256:
            raise _CutoverPrivateSocketPlatformError()
        return epoch

    def now_monotonic_ns(self) -> int:
        """为父协议和原 F0 检查防止本次时钟回退。

        Args:
            无。
        Returns:
            仍在期限内的本次严格单调纳秒。
        Raises:
            _CutoverPrivateSocketPlatformError: 当前读值回退、越界或到期。
        """
        now = self.clock.now_monotonic_ns()
        if not _in_range(now, self.last_ns, self.deadline_monotonic_ns - 1):
            raise _CutoverPrivateSocketPlatformError()
        self.last_ns = now
        return now

    def wait_until_monotonic_ns(
        self, *, target_monotonic_ns: int, cancellation: HostStoreQuiescenceCancellationV1,
    ) -> None:
        """拒绝通过 F0 时钟协议另起等待，父端使用同限 poll。

        Args:
            target_monotonic_ns: 接口的目标时钟值。
            cancellation: 接口的取消源。
        Returns:
            无。
        Raises:
            _CutoverPrivateSocketPlatformError: 此切片没有额外等待入口。
        """
        raise _CutoverPrivateSocketPlatformError()

    def remaining_ns(self) -> int:
        """检查当前取消和时钟代，返回当前连接的剩余时间。

        Args:
            无。
        Returns:
            当前严格为正的剩余纳秒。
        Raises:
            _CutoverPrivateSocketPlatformError: 取消、期限或时钟接缝失证。
        """
        try:
            self.cancellation.raise_if_cancelled()
            self.monotonic_epoch_identity_sha256()
            now = self.now_monotonic_ns()
            self.monotonic_epoch_identity_sha256()
        except Exception:
            raise _CutoverPrivateSocketPlatformError() from None
        return self.deadline_monotonic_ns - now


@dataclass(frozen=True, slots=True, repr=False)
class _CutoverFirstChallengeFactsV1:
    """只读保存已实际排队的原连接和挑战事实。"""

    server: socket.socket
    child: socket.socket
    server_identity: _CutoverFdIdentity
    child_identity: _CutoverFdIdentity
    child_fd: int
    controls: _CutoverFirstFrameControlsV1
    challenge: HostStoreCutoverChallengeV1
    owner_pid: int


class _CutoverFirstChallengeMintV1:
    """本模块内真实排队路径的签发标记。"""

    __slots__ = ()


_CUTOVER_FIRST_CHALLENGE_MINT = _CutoverFirstChallengeMintV1()


class _CutoverFirstChallengePendingV1:
    """同一父持有 pair 的一次性非终态，不可复制、重建或线传。"""

    __slots__ = ("__facts", "__owner_pid", "__lock")

    def __init__(self, mint: _CutoverFirstChallengeMintV1, facts: _CutoverFirstChallengeFactsV1) -> None:
        """仅由本模块验证后的真实排队路径建立一次会话。

        Args:
            mint: 原排队位置持有的唯一签发标记。
            facts: 已排队后冻结的同连接事实。
        Returns:
            无。
        Raises:
            _CutoverPrivateSocketPlatformError: 调用不是原排队签发路径。
        """
        if mint is not _CUTOVER_FIRST_CHALLENGE_MINT:
            raise _CutoverPrivateSocketPlatformError()
        self.__facts: _CutoverFirstChallengeFactsV1 | None = facts
        self.__owner_pid = facts.owner_pid
        self.__lock = Lock()

    def _consume(self) -> _CutoverFirstChallengeFactsV1:
        """仅允许原父取得一次真实事实，交出后立即失效。

        Args:
            无。
        Returns:
            本连接的只读事实，后续全部核验由同一父继续。
        Raises:
            _CutoverPrivateSocketPlatformError: 此状态已消费或不归当前父。
        """
        if os.getpid() != self.__owner_pid:
            raise _CutoverPrivateSocketPlatformError()
        with self.__lock:
            facts, self.__facts = self.__facts, None
        if facts is None:
            raise _CutoverPrivateSocketPlatformError()
        return facts

    def __reduce_ex__(self, protocol: SupportsIndex) -> NoReturn:
        """防止同一排队 challenge 被同进程复制或跨执行恢复。

        Args:
            protocol: Python 序列化协议版本。
        Returns:
            无。
        Raises:
            _CutoverPrivateSocketPlatformError: 此持有态不可导出。
        """
        raise _CutoverPrivateSocketPlatformError()


def _cutover_check_endpoint(endpoint: socket.socket, passcred: int) -> _CutoverFdIdentity:
    """用真实 fd/readback 证明原匿名顺序包端及选定 credentials 状态。

    Args:
        endpoint: 本地原 pair 的一个端点。
        passcred: 要求的内核 SO_PASSCRED 布尔投影。
    Returns:
        原端点的受证 vnode。
    Raises:
        _CutoverPrivateSocketPlatformError: 任一真实属性不成立。
        OSError: 系统读回失败。
    """
    fd = endpoint.fileno()
    if fd < _CUTOVER_SOCKET_MIN_FD:
        raise _CutoverPrivateSocketPlatformError()
    info = os.fstat(fd)
    name = endpoint.getsockname()
    peer = endpoint.getpeername()
    if (
        not stat.S_ISSOCK(info.st_mode) or os.get_inheritable(fd)
        or not ((type(name) is str and name == "") or (type(name) is bytes and name == b""))
        or not ((type(peer) is str and peer == "") or (type(peer) is bytes and peer == b""))
        or endpoint.getsockopt(socket.SOL_SOCKET, socket.SO_TYPE) != socket.SOCK_SEQPACKET
        or endpoint.getsockopt(socket.SOL_SOCKET, _CUTOVER_PASSCRED) != passcred
    ):
        raise _CutoverPrivateSocketPlatformError()
    return _cutover_fd_identity(info)


def _queue_cutover_first_challenge_v1(
    server: socket.socket, child: socket.socket, *, cutover_execution_id: bytes,
    deadline_monotonic_ns: int, expected_monotonic_epoch_identity_sha256: str,
    clock: HostStoreQuiescenceMonotonicClockV1, cancellation: HostStoreQuiescenceCancellationV1,
) -> _CutoverFirstChallengePendingV1:
    """在同一实际匿名 pair 上先排队，后开启逐包 credentials。

    Args:
        server: 已由实际父端 private pair owner 创建的保留端。
        child: 仅允许被实际直系子继承的原端。
        cutover_execution_id: 父端独立确认的本次执行 ID。
        deadline_monotonic_ns: 同阶段共享的绝对截止纳秒。
        expected_monotonic_epoch_identity_sha256: 本次原单调代。
        clock: 当前父同代单调源。
        cancellation: 同一个父端取消源。
    Returns:
        只能用一次的本地父态。
    Raises:
        _CutoverPrivateSocketPlatformError: 平台、窗口、端点或实际发包不成立。
    """
    controls = _CutoverFirstFrameControlsV1(deadline_monotonic_ns, expected_monotonic_epoch_identity_sha256, clock, cancellation)
    ready = False
    try:
        process_liveness.verify_linux_cutover_first_frame_profile_v1(
            deadline_monotonic_ns=deadline_monotonic_ns,
            expected_monotonic_epoch_identity_sha256=expected_monotonic_epoch_identity_sha256,
            clock=controls, cancellation=cancellation,
        )
        if (
            getattr(socket, "SO_PASSCRED", None) != _CUTOVER_PASSCRED
            or getattr(socket, "SCM_CREDENTIALS", None) != _CUTOVER_CREDENTIALS
            or getattr(socket, "MSG_CMSG_CLOEXEC", None) != _CUTOVER_RECEIVE_CLOEXEC
            or not callable(getattr(os, "waitid", None))
            or not _is_bytes(cutover_execution_id, 16) or cutover_execution_id == bytes(16)
        ):
            raise _CutoverPrivateSocketPlatformError()
        server_identity = _cutover_check_endpoint(server, 0)
        child_identity = _cutover_check_endpoint(child, 0)
        if server_identity == child_identity:
            raise _CutoverPrivateSocketPlatformError()
        child_fd = child.fileno()
        controls.remaining_ns()
        challenge = HostStoreCutoverChallengeV1(cutover_execution_id, os.urandom(32))
        raw = encode_host_store_cutover_challenge_v1(challenge)
        if server.send(raw, socket.MSG_DONTWAIT) != HOST_STORE_CUTOVER_CHALLENGE_BYTES_V1:
            raise _CutoverPrivateSocketPlatformError()
        controls.remaining_ns()
        if _cutover_check_endpoint(server, 0) != server_identity or _cutover_check_endpoint(child, 0) != child_identity:
            raise _CutoverPrivateSocketPlatformError()
        server.setsockopt(socket.SOL_SOCKET, _CUTOVER_PASSCRED, 1)
        if _cutover_check_endpoint(server, 1) != server_identity:
            raise _CutoverPrivateSocketPlatformError()
        controls.remaining_ns()
        facts = _CutoverFirstChallengeFactsV1(
            server, child, server_identity, child_identity, child_fd, controls, challenge, os.getpid(),
        )
        result = _CutoverFirstChallengePendingV1(_CUTOVER_FIRST_CHALLENGE_MINT, facts)
        ready = True
        return result
    except (AttributeError, OSError, ValueError, process_liveness.StrictProcessObservationErrorV1):
        raise _CutoverPrivateSocketPlatformError() from None
    finally:
        if not ready:
            with ExitStack() as owned:
                owned.callback(_close_cutover_endpoint, server)
                owned.callback(_close_cutover_endpoint, child)


def _cutover_live_unreaped_child(process: subprocess.Popen[bytes]) -> None:
    """只证明此实际子仍活，保留由同一 owner 之后回收的权利。

    Args:
        process: 本次父实际启动的唯一 Popen。
    Returns:
        无。
    Raises:
        _CutoverPrivateSocketPlatformError: 无可保留的原 child。
        OSError: 原 waitid 失败。
    """
    wait_only = cast(Callable[[int, int, int], tuple[int, ...] | None], getattr(os, "waitid", None))
    if (
        type(process) is not subprocess.Popen or process.returncode is not None
        or not _in_range(process.pid, 1, _CUTOVER_I31_MAX)
        or wait_only(os.P_PID, process.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None
    ):
        raise _CutoverPrivateSocketPlatformError()


def _cutover_wait_packet(poller: select.poll, fd: int, controls: _CutoverFirstFrameControlsV1) -> None:
    """等原首包已到，保持未 consume，等待只受同一绝对期限限制。

    Args:
        poller: 只登记原父端。
        fd: 原父端数字槽。
        controls: 该连接唯一绝对期限和取消。
    Returns:
        已确认原首包可读。
    Raises:
        _CutoverPrivateSocketPlatformError: 错端点、死亡、控制或错误就绪。
        OSError: poll 系统故障。
    """
    while True:
        remaining = controls.remaining_ns()
        timeout = min(_CUTOVER_POLL_CAP_MS, (remaining + _CUTOVER_NS_PER_MS - 1) // _CUTOVER_NS_PER_MS)
        events = poller.poll(timeout)
        controls.remaining_ns()
        if events:
            if len(events) != 1 or events[0][0] != fd:
                raise _CutoverPrivateSocketPlatformError()
            flags = events[0][1]
            if flags != select.POLLIN:
                raise _CutoverPrivateSocketPlatformError()
            return


def _cutover_close_received_rights(ancillary: list[tuple[int, int, bytes]]) -> None:
    """归责本包所有实际由内核交给 CPython 的可完整 native int。

    Args:
        ancillary: CPython 实际返回的受 cap 控制项，可能同时被截断。
    Returns:
        无。实际收到的原 FD 都已尝试关闭。
    Raises:
        _CutoverPrivateSocketPlatformError: 至少一个应回收的 FD 关闭失败。
    """
    failed = False
    for level, kind, payload in ancillary:
        if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
            for offset in range(0, len(payload) - _CUTOVER_RIGHT.size + 1, _CUTOVER_RIGHT.size):
                fd = _CUTOVER_RIGHT.unpack_from(payload, offset)[0]
                try:
                    os.close(fd)
                except OSError:
                    failed = True
    if failed:
        raise _CutoverPrivateSocketPlatformError()


def _cutover_receive_first_frame(server: socket.socket) -> tuple[HostStoreCutoverFirstFrameV1, tuple[int, int, int]]:
    """只读一包并立即归责实际 FD，然后核鉴别信息与原 wire。

    Args:
        server: 本次父拥有的已就绪原端点，SO_PASSCRED=1。
    Returns:
        经共享解码的 FIRST 和本包真实 (PID,UID,GID)。
    Raises:
        _CutoverPrivateSocketPlatformError: 包形态、附带凭据或归责失败。
        OSError: 当前真实 recvmsg 失败。
    """
    cap = socket.CMSG_SPACE(_CUTOVER_UCRED.size) + socket.CMSG_SPACE(_CUTOVER_RIGHT.size)
    packet = server.recvmsg(
        HOST_STORE_CUTOVER_FIRST_FRAME_BYTES_V1, cap, socket.MSG_DONTWAIT | _CUTOVER_RECEIVE_CLOEXEC,
    )
    # 默认 CPython 回收构造返回值失败时的 rights。已返回的项不跨时钟或取消检查。
    try:
        raw, ancillary, flags, address = packet
    finally:
        _cutover_close_received_rights(packet[1])
    if flags not in (0, _CUTOVER_RECEIVE_CLOEXEC) or address not in (None, "", b"") or len(ancillary) != 1:
        raise _CutoverPrivateSocketPlatformError()
    level, kind, payload = ancillary[0]
    if (level, kind) != (socket.SOL_SOCKET, _CUTOVER_CREDENTIALS) or len(payload) != _CUTOVER_UCRED.size:
        raise _CutoverPrivateSocketPlatformError()
    try:
        frame = decode_host_store_cutover_first_frame_v1(raw)
    except HostStoreCutoverFirstFrameError:
        raise _CutoverPrivateSocketPlatformError() from None
    pid, uid, gid = _CUTOVER_UCRED.unpack(payload)
    return frame, (pid, uid, gid)


def _cutover_matching_observation(
    observed: process_liveness.StrictLinuxCutoverDirectChildObservationV1, facts: _CutoverFirstChallengeFactsV1,
    stdio: _CutoverFirstStdioV1, executable_sha256: bytes, executable_vnode: tuple[int, int], uid: int, gid: int,
) -> None:
    """核原生父进程证据和四槽的独立预计，保留严格同默认凭据。

    Args:
        observed: 同一 raw critical section 取的真实 F0 投影。
        facts: 父排队时留存的原 pair。
        stdio: 父排队前持有的独立标准设备。
        executable_sha256: 独立可信解释器的原生 bytes SHA。
        executable_vnode: 独立解释器的 dev/ino。
        uid: 已明确选择的 workspace owner uid。
        gid: 已明确选择的 workspace owner gid。
    Returns:
        无。该轮完全比对。
    Raises:
        _CutoverPrivateSocketPlatformError: 进程或数字槽证据不一。
    """
    creds = observed.credentials
    descriptor_set = tuple((entry.device, entry.inode, entry.mode) for entry in observed.descriptors)
    if (
        observed.parent.start.pid != facts.owner_pid
        or observed.executable_sha256 != executable_sha256 or observed.executable_vnode[:2] != executable_vnode
        or (creds.real_uid, creds.effective_uid, creds.saved_uid, creds.fs_uid) != (uid, uid, uid, uid)
        or (creds.real_gid, creds.effective_gid, creds.saved_gid, creds.fs_gid) != (gid, gid, gid, gid)
        or descriptor_set != (stdio.identity, stdio.identity, stdio.identity, facts.child_identity)
    ):
        raise _CutoverPrivateSocketPlatformError()


def _observe_cutover_first_frame_v1(
    pending: _CutoverFirstChallengePendingV1, process: subprocess.Popen[bytes], *,
    stdio: _CutoverFirstStdioV1, expected_child_file_sha256: bytes, expected_executable_sha256: bytes,
    expected_executable_dev_inode: tuple[int, int], expected_uid: int, expected_gid: int,
) -> process_liveness.StrictLinuxCutoverDirectChildObservationV1:
    """同一父进程先核源、收原包、再核源，成功保持原匿名 channel。

    Args:
        pending: 只可消费一次、实际在本父发送的待确认状态。
        process: 本父已经 exec 的原 direct Popen；生命周期仍由父独占。
        stdio: 在 spawn 前实际持有的独立 /dev/null。
        expected_child_file_sha256: 父另证的实际安装 #7 原文件摘要。
        expected_executable_sha256: 父另证的实际安装解释器原字节摘要。
        expected_executable_dev_inode: 已核解释器的 dev/ino。
        expected_uid: 真实 workspace owner uid。
        expected_gid: 真实 workspace owner gid。
    Returns:
        父持真实匿名端点并得到完全相同的双轮局部事实。
    Raises:
        _CutoverPrivateSocketPlatformError: 任一实际来源或期限不成立。
    """
    if type(pending) is not _CutoverFirstChallengePendingV1:
        raise _CutoverPrivateSocketPlatformError()
    facts = pending._consume()
    ready = False
    server, controls = facts.server, facts.controls
    try:
        controls.remaining_ns()
        if (
            facts.child.fileno() != -1 or _cutover_check_endpoint(server, 1) != facts.server_identity
            or type(stdio) is not _CutoverFirstStdioV1 or _cutover_stdio_identity(stdio.fd) != stdio.identity
            or not _admin_nonzero_sha(expected_child_file_sha256) or not _admin_nonzero_sha(expected_executable_sha256)
            or type(expected_executable_dev_inode) is not tuple or len(expected_executable_dev_inode) != 2
            or not _in_range(expected_executable_dev_inode[0], 0, _CUTOVER_U64_MAX)
            or not _in_range(expected_executable_dev_inode[1], 1, _CUTOVER_U64_MAX)
            or not _in_range(expected_uid, 1, _CUTOVER_U32_MAX) or not _in_range(expected_gid, 0, _CUTOVER_U32_MAX)
            or (expected_uid, expected_gid) != (os.geteuid(), os.getegid())
        ):
            raise _CutoverPrivateSocketPlatformError()
        _cutover_live_unreaped_child(process)
        fd = server.fileno()
        poller = select.poll()
        poller.register(fd, select.POLLIN)
        _cutover_wait_packet(poller, fd, controls)
        observer = process_liveness.prepare_linux_cutover_direct_child_observer_v1(
            process.pid, facts.child_fd, controls.deadline_monotonic_ns, controls.epoch_sha256, controls, controls.cancellation,
        )
        first = observer.observe()
        _cutover_matching_observation(
            first, facts, stdio, expected_executable_sha256, expected_executable_dev_inode, expected_uid, expected_gid,
        )
        controls.remaining_ns()
        frame, credentials = _cutover_receive_first_frame(server)
        controls.remaining_ns()
        challenge = facts.challenge
        if (
            credentials != (process.pid, expected_uid, expected_gid) or frame.pid != process.pid
            or frame.cutover_execution_id != challenge.cutover_execution_id or frame.nonce != challenge.nonce
            or frame.client_file_sha256 != expected_child_file_sha256 or frame.bootstrap_fd != facts.child_fd
            or (frame.fd_device, frame.fd_inode) != facts.child_identity[:2]
        ):
            raise _CutoverPrivateSocketPlatformError()
        second = observer.observe()
        if (
            second != first or _cutover_check_endpoint(server, 1) != facts.server_identity
            or _cutover_stdio_identity(stdio.fd) != stdio.identity
        ):
            raise _CutoverPrivateSocketPlatformError()
        _cutover_live_unreaped_child(process)
        controls.remaining_ns()
        if poller.poll(0):
            raise _CutoverPrivateSocketPlatformError()
        server.setsockopt(socket.SOL_SOCKET, _CUTOVER_PASSCRED, 0)
        if _cutover_check_endpoint(server, 0) != facts.server_identity:
            raise _CutoverPrivateSocketPlatformError()
        controls.remaining_ns()
        ready = True
        return second
    except (AttributeError, OSError, ValueError, process_liveness.StrictProcessObservationErrorV1):
        raise _CutoverPrivateSocketPlatformError() from None
    finally:
        if not ready:
            with ExitStack() as owned:
                owned.callback(_close_cutover_endpoint, server)
                owned.callback(_close_cutover_endpoint, facts.child)


_FIRST_ADMIN_TRANSACTION_DOMAIN = b"DAYU_HOST_STORE_FIRST_ADMIN_TRANSACTION_V1\0"
_OPEN_APPEND_SAVEPOINT = "dayu_host_store_open_receipt_append_v1"
_OPEN_APPEND_INVALID = "HOST_STORE_OPEN_RECEIPT_APPEND_INVALID"
_OPEN_APPEND_UNUSABLE = "HOST_STORE_OPEN_RECEIPT_APPEND_CONNECTION_UNUSABLE"
_OPEN_APPEND_INITIALIZED = "INITIALIZED"
_OPEN_APPEND_CLASS = "ADMIN"
_OPEN_APPEND_OPEN = "OPEN"
_RECEIPT_COLUMNS = HOST_STORE_OPERATION_RECEIPT_COLUMNS_V1
_OPEN_APPEND_RECEIPT_INSERT = (
    "INSERT INTO main.host_store_operation_receipts (" + ", ".join(_RECEIPT_COLUMNS)
    + ") VALUES (" + ", ".join("?" for _ in _RECEIPT_COLUMNS) + ")"
)
_OPEN_APPEND_WRITER_CAS = (
    "UPDATE main.host_store_writer_state SET "
    + ", ".join(f"{column} = ?" for column in HOST_STORE_WRITER_STATE_COLUMNS_V1)
    + " WHERE " + " AND ".join(f"{column} IS ?" for column in HOST_STORE_WRITER_STATE_COLUMNS_V1)
)
_OPEN_APPEND_RECEIPT_SELECT = (
    "SELECT " + ", ".join(_RECEIPT_COLUMNS) + " FROM main.host_store_operation_receipts"
    + " WHERE receipt_ordinal = ? AND segment_id = ? AND segment_receipt_ordinal = ? LIMIT 2"
)
_OPEN_APPEND_WRAPPER_COLUMN = _RECEIPT_COLUMNS.index("canonical_receipt_byte_count")
_OPEN_APPEND_INDEX_COLUMN = _RECEIPT_COLUMNS.index("canonical_archive_index_byte_count")


class _HostStoreOpenAppendError(RuntimeError):
    """首个 SQLite 物理 append 的固定失败，不携带原行或路径。"""

    def __init__(self) -> None:
        """建立不可写入或未通过原读回的固定诊断。

        Args:
            无。
        Returns:
            无。
        Raises:
            无。
        """
        super().__init__(_OPEN_APPEND_INVALID)


class _HostStoreOpenAppendConnectionUnusableError(_HostStoreOpenAppendError):
    """不能确认根事务或局部回滚，原唯一 owner 必须丢弃该连接。"""

    def __init__(self) -> None:
        """返回必须由根 owner 处理的不可继续诊断。

        Args:
            无。
        Returns:
            无。
        Raises:
            无。
        """
        RuntimeError.__init__(self, _OPEN_APPEND_UNUSABLE)


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class _HostStoreOpenAppendProjectionV1:
    """同一真实写事务的候选实物投影，不承载运行授权。"""

    before: WriterRecordV1
    after: WriterRecordV1
    receipt: HostStoreOperationReceiptV1
    begin: HostStoreOperationReceiptV1 | None = field(default=None)


def _host_store_first_admin_transaction_sha256_v1(receipt_sha256: bytes, monotonic_us: int) -> bytes:
    """按独立首办域绑定原回执摘要和同次 writer 单调微秒。

    Args:
        receipt_sha256: 已完整封存的原 A0 Body SHA，恰 32 字节。
        monotonic_us: 同次真实事务的非负 signed-int64 单调微秒。
    Returns:
        writer last_transaction_sha256 的原 32 字节摘要。
    Raises:
        _HostStoreOpenAppendError: 前像的类型或边界错误。
    """
    if not _is_bytes(receipt_sha256, 32) or not _in_range(monotonic_us, 0, _I64_MAX):
        raise _HostStoreOpenAppendError()
    return _admin_digest(_FIRST_ADMIN_TRANSACTION_DOMAIN, _run_map((1, receipt_sha256, monotonic_us)))


def _open_append_writer_values(writer: WriterRecordV1) -> tuple[HostStoreReadScalarV1, ...]:
    """按原冻结十九列为 SQLite 转回 lowerhex TEXT，保留 boot BLOB。

    Args:
        writer: 已严格核对的 writer 投影。
    Returns:
        完整 SQLite 绑定值，包括 NULL。
    Raises:
        无。
    """
    return tuple(
        cast(bytes, value).hex() if value is not None and index in _WRITER_HASH_KEYS else value
        for index, value in enumerate(writer._values())
    )


def _open_append_seed_cursor(connection: sqlite3.Connection) -> sqlite3.Cursor:
    """在原真实写事务核实际连接、full seed 及完整性。

    Args:
        connection: 已由唯一父端进入根事务的同一主库。
    Returns:
        供此函数继续使用的原生元组游标。
    Raises:
        _HostStoreOpenAppendError: 连接不在当前受持写事务或物理条件不符。
        HostStoreSchemaError: 目录、全 seed、外键或物理完整性不符。
        sqlite3.Error: 无法读取实际 SQLite。
    """
    if type(connection) is not sqlite3.Connection or not connection.in_transaction:
        raise _HostStoreOpenAppendError()
    cursor = _tuple_cursor(connection)
    for statement, expected in (
        ("PRAGMA query_only", (0,)), ("PRAGMA main.journal_mode", ("wal",)),
        ("PRAGMA main.synchronous", (2,)), ("PRAGMA foreign_keys", (1,)),
    ):
        if cursor.execute(statement).fetchone() != expected:
            raise _HostStoreOpenAppendError()
    databases = tuple(name for _, name, _ in cursor.execute("PRAGMA database_list"))
    if databases not in (("main",), ("main", "temp")) or cursor.execute(
        "SELECT 1 FROM temp.sqlite_schema LIMIT 1"
    ).fetchone() is not None:
        raise _HostStoreOpenAppendError()
    _verify_host_store_v3_seed_integrity(connection)
    return cursor


def _open_append_read_writer(cursor: sqlite3.Cursor) -> WriterRecordV1:
    """严格读回当前事务基于同一主游标的全部原列。

    Args:
        cursor: 此函数已建立的原 native tuple cursor。
    Returns:
        恰一实际行的经接受 typed writer。
    Raises:
        _HostStoreOpenAppendError: 原 singleton 数量异常。
        HostStoreOperationReadError: 原投影无效。
        sqlite3.Error: 原读回失败。
    """
    rows = cast(list[tuple[HostStoreReadScalarV1, ...]], cursor.execute(_WRITER_SQL).fetchall())
    if len(rows) != 1:
        raise _HostStoreOpenAppendError()
    return _writer_record_from_sqlite(rows[0])


def _open_append_first_admin_result(receipt: HostStoreOperationReceiptV1) -> HostStoreAdminInitializedResultV1:
    """读取原 B1a 业务 payload，并核首次原请求、结果及语义的实际摘要。

    Args:
        receipt: 现有 A0 已封原回执。
    Returns:
        通过接合验证的原 INITIALIZED 结果。
    Raises:
        _HostStoreOpenAppendError: 业务类型或 SHA/业务前驱不符。
        HostStoreOperationReadError: 原严格编解码拒绝。
    """
    fields = receipt.body.fields
    request_raw = fields[_ReceiptKey.CANONICAL_REQUEST_BYTES]
    result_raw = fields[_ReceiptKey.CANONICAL_RESULT_BYTES]
    if (
        (fields[_ReceiptKey.OPERATION_ID], fields[_ReceiptKey.OPERATION_VERSION],
         fields[_ReceiptKey.OPERATION_CLASS], fields[_ReceiptKey.RESULT_CODE])
        != (_ADMIN_OPERATION, _ADMIN_ORDINAL, _OPEN_APPEND_CLASS, _OPEN_APPEND_INITIALIZED)
        or type(request_raw) is not bytes or type(result_raw) is not bytes
    ):
        raise _HostStoreOpenAppendError()
    request = decode_host_store_admin_initialize_request_v1(request_raw)
    result = decode_host_store_admin_initialized_result_v1(result_raw)
    if (
        request.action != _ADMIN_FIRST
        or request.cutover_execution_id != result.cutover_execution_id
        or request.original_predecessor_root != result.original_predecessor_root
        or request.accepted_prepared_record_sha256 != result.prepared_record_sha256
        or fields[_ReceiptKey.REQUEST_SHA256] != sha256(request_raw).digest()
        or fields[_ReceiptKey.RESULT_SHA256] != sha256(result_raw).digest()
        or fields[_ReceiptKey.SEMANTIC_KEY_SHA256] != _host_store_admin_initialize_semantic_key_v1(
            request, result.original_capability_record_sha256, result.original_nonce_sha256,
        )
        or fields[_ReceiptKey.PRE_BUSINESS_ROOT_SHA256] != result.original_predecessor_root
        or fields[_ReceiptKey.POST_BUSINESS_ROOT_SHA256] != result.post_business_root
        or fields[_ReceiptKey.POST_ACTIVATION_MANIFEST_SHA256] != result.post_activation_manifest_sha256
    ):
        raise _HostStoreOpenAppendError()
    return result


def _open_append_prepare_projection(
    projection: _HostStoreOpenAppendProjectionV1,
) -> tuple[HostStoreReceiptScalarV1, ...]:
    """纯校验 exact seed 到一次 INIT 的物理投影。

    Args:
        projection: 本次现有 canonical 回执及 before/after 事实。
    Returns:
        已核的 106 物理绑定列。
    Raises:
        _HostStoreOpenAppendError: 当前没有受审的 epoch 迁移或相邻事实不符。
        HostStoreOperationReadError: 原 writer 或业务 wire 不符。
        HostStoreOperationReceiptSchemaError: 原 A0 无法物理投影。
    """
    if (
        type(projection) is not _HostStoreOpenAppendProjectionV1
        or type(projection.before) is not WriterRecordV1 or type(projection.after) is not WriterRecordV1
        or type(projection.receipt) is not HostStoreOperationReceiptV1
    ):
        raise _HostStoreOpenAppendError()
    before, after, receipt = projection.before, projection.after, projection.receipt
    before.__post_init__()
    after.__post_init__()
    if before._values() != _SEED or projection.begin is not None:
        raise _HostStoreOpenAppendError()
    _open_append_first_admin_result(receipt)
    fields = receipt.body.fields
    next_epoch = before.writer_epoch + 1
    next_count = before.active_segment_receipt_count + 1
    if (
        before.receipt_rotation_state != _OPEN_APPEND_OPEN
        or fields[_ReceiptKey.RECEIPT_ORDINAL] != next_epoch
        or fields[_ReceiptKey.SEGMENT_ID] != before.active_segment_id
        or fields[_ReceiptKey.SEGMENT_RECEIPT_ORDINAL] != next_count
        or fields[_ReceiptKey.PRE_WRITER_EPOCH] != before.writer_epoch
        or fields[_ReceiptKey.POST_WRITER_EPOCH] != next_epoch
        or fields[_ReceiptKey.PRIOR_RECEIPT_SHA256] != before.receipt_chain_head_sha256
        or fields[_ReceiptKey.PRIOR_BOOT_ID] != before.boot_id
        or fields[_ReceiptKey.POST_BOOT_ID] != after.boot_id
        or fields[_ReceiptKey.COMMITTED_AT_UTC_US] != after.last_committed_utc_us
    ):
        raise _HostStoreOpenAppendError()

    if _first_admin_writer_after_v1(receipt, after.last_clock_monotonic_us) != after:
        raise _HostStoreOpenAppendError()
    return HostStoreReceiptArchiveSerializerV1.project_physical_row(receipt)


def _open_append_execute_one(
    cursor: sqlite3.Cursor, statement: str, bindings: tuple[HostStoreReceiptScalarV1 | float, ...],
) -> None:
    """执行原固定写语句并核对实际影响一行。

    Args:
        cursor: 本次私有事务中的实际游标。
        statement: 本模块中唯一固定的 INSERT 或 CAS。
        bindings: 规范原列绑定值。
    Returns:
        无。
    Raises:
        _HostStoreOpenAppendError: 当前语句未精确写一行。
        sqlite3.Error: 真 SQL 执行失败。
    """
    cursor.execute(statement, bindings)
    # SQLite 在 count_changes 开启时返回实际行数，CPython 的 rowcount 此时可能仍为零。
    reported = cursor.fetchall()
    if not (reported == [(1,)] if reported else cursor.rowcount == 1):
        raise _HostStoreOpenAppendError()


def _open_append_read_receipt(
    cursor: sqlite3.Cursor, projection: _HostStoreOpenAppendProjectionV1, physical: tuple[HostStoreReceiptScalarV1, ...],
) -> None:
    """按完整 ordinal/segment/local 键复核所有实际存储列和原 A0。

    Args:
        cursor: 本地保存点内的同一 SQLite 游标。
        projection: 已经完全核验的预期写入。
        physical: 预期的原 106 列绑定值。
    Returns:
        无。
    Raises:
        _HostStoreOpenAppendError: 原物理行或 A0 不同。
        HostStoreOperationReceiptSchemaError: A0 原派生或类型失配。
        sqlite3.Error: 无法读取实际原行。
    """
    fields = projection.receipt.body.fields
    key = (fields[_ReceiptKey.RECEIPT_ORDINAL], fields[_ReceiptKey.SEGMENT_ID], fields[_ReceiptKey.SEGMENT_RECEIPT_ORDINAL])
    rows = cast(list[tuple[HostStoreReceiptScalarV1, ...]], cursor.execute(_OPEN_APPEND_RECEIPT_SELECT, key).fetchall())
    if rows != [physical]:
        raise _HostStoreOpenAppendError()
    actual = HostStoreReceiptArchiveSerializerV1.read_physical_row(
        dict(zip(_RECEIPT_COLUMNS, rows[0], strict=True)), expected_post_activation_sha256=projection.after.activation_manifest_sha256.hex(),
    )
    if actual != projection.receipt:
        raise _HostStoreOpenAppendError()


def _open_append_unwind(connection: sqlite3.Connection, cursor: sqlite3.Cursor) -> None:
    """撤销已建立的局部保存点，失败则原 owner 必须废弃此连接。

    Args:
        connection: 当前实际根事务连接。
        cursor: 本次 INSERT/CAS 使用的唯一写游标。
    Returns:
        无。原根事务仍活动，局部两条写入均撤销。
    Raises:
        _HostStoreOpenAppendConnectionUnusableError: 无法证明本地撤销。
    """
    if not connection.in_transaction:
        raise _HostStoreOpenAppendConnectionUnusableError()

    try:
        cursor.execute(f"ROLLBACK TO {_OPEN_APPEND_SAVEPOINT}")
        cursor.execute(f"RELEASE {_OPEN_APPEND_SAVEPOINT}")
    except BaseException:
        raise _HostStoreOpenAppendConnectionUnusableError() from None
    if not connection.in_transaction:
        raise _HostStoreOpenAppendConnectionUnusableError()


_ROTATION_PREPARE_VERSION = 1
_ROTATION_OPEN = 1
_ROTATION_ROTATING = 2
_ROTATION_PREPARED = "ROTATION_PREPARED"
_ROTATION_PREPARE_REQUEST_CAP = 176
_ROTATION_PREPARED_RESULT_CAP = 76
_ROTATION_PREPARE_KEY_DOMAIN = b"DAYU_HOST_STORE_RECEIPT_ROTATION_PREPARE_KEY_V1\0"
_ROTATION_PREPARE_STATE_DOMAIN = b"DAYU_HOST_STORE_RECEIPT_ROTATION_PREPARE_STATE_V1\0"
_ROTATION_ZERO_HASH = bytes(32)


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class _HostStoreReceiptRotationPrepareRequestV1:
    """按同一 writer 前置事实编排的私有 PREPARE 请求。"""

    segment_id: int
    first_receipt_ordinal: int
    pre_writer_epoch: int
    prior_receipt_sha256: bytes
    prior_canonical_receipt_byte_count: int
    prior_canonical_archive_index_byte_count: int
    prior_operation_member_count: int
    prior_status_member_count: int
    prior_archive_root_sha256: bytes
    current_activation_manifest_sha256: bytes
    prior_boot_id: bytes


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class _HostStoreReceiptRotationPreparedResultV1:
    """原有段加入 PREPARE 后的逻辑 ROTATING 结果。"""

    request_sha256: bytes
    segment_id: int
    first_receipt_ordinal: int
    last_receipt_ordinal: int
    receipt_count: int


def _rotation_prepare_require(condition: bool) -> None:
    """使用原 A0 的固定错误拒绝无效私有前像。

    Args:
        condition: 待校验的闭合关系。
    Returns:
        无。
    Raises:
        HostStoreOperationReceiptSchemaError: 关系不成立。
    """
    if not condition:
        raise HostStoreOperationReceiptSchemaError()


def _encode_host_store_receipt_rotation_prepare_request_v1(
    request: _HostStoreReceiptRotationPrepareRequestV1,
) -> bytes:
    """编码 exact PREPARE 请求，并核对当前段的规范范围。

    Args:
        request: 原前置段、计数和摘要值。
    Returns:
        至多 176 字节的 canonical CBOR。
    Raises:
        HostStoreOperationReceiptSchemaError: 类型、字节或段几何失配。
    """
    _rotation_prepare_require(type(request) is _HostStoreReceiptRotationPrepareRequestV1)
    segment, first, epoch = request.segment_id, request.first_receipt_ordinal, request.pre_writer_epoch
    receipts, indexes = request.prior_canonical_receipt_byte_count, request.prior_canonical_archive_index_byte_count
    operations, statuses = request.prior_operation_member_count, request.prior_status_member_count
    head = request.prior_receipt_sha256
    archive = request.prior_archive_root_sha256
    manifest = request.current_activation_manifest_sha256
    boot = request.prior_boot_id
    _rotation_prepare_require(
        _in_range(segment, 1, _I64_MAX) and _in_range(first, 1, _I64_MAX)
        and _in_range(epoch, 0, _I64_MAX - 1)
        and _in_range(receipts, 0, _MAX_INDEX_BYTES) and _in_range(indexes, 0, _MAX_INDEX_BYTES)
        and _in_range(operations, 0, _MAX_ARCHIVE_RECEIPTS - 1)
        and _in_range(statuses, 0, _MAX_ARCHIVE_RECEIPTS - 1)
        and _is_bytes(head, 32) and _is_bytes(archive, 32) and _is_bytes(manifest, 32) and _is_bytes(boot, 16)
    )
    count = epoch - first + 1
    _rotation_prepare_require(
        segment <= first and (segment == 1) == (first == 1)
        and 0 <= statuses <= operations <= count < _MAX_ARCHIVE_RECEIPTS
        and receipts + indexes + HostStoreReceiptArchiveSerializerV1.outer_byte_count(count, operations, statuses)
        <= _MAX_INDEX_BYTES
    )
    if count == 0:
        _rotation_prepare_require(
            segment == first == 1 and epoch == receipts == indexes == 0
            and head == archive == manifest == _ROTATION_ZERO_HASH and boot == _ZERO_WRITER_BOOT
        )
    else:
        _rotation_prepare_require(
            receipts >= _MIN_RECEIPT_BYTES * count and indexes >= count
            and head != _ROTATION_ZERO_HASH and manifest != _ROTATION_ZERO_HASH and boot != _ZERO_WRITER_BOOT
            and (archive == _ROTATION_ZERO_HASH) == (segment == 1)
        )
    return _run_map((
        _ROTATION_PREPARE_VERSION, segment, first, epoch, head, receipts, indexes, operations, statuses,
        archive, manifest, boot,
    ))


def _rotation_prepare_read_uint(reader: _RunReader, key: int) -> int:
    """读取指定键的真整数，供共享的编码约束检查其值域。

    Args:
        reader: 已限制输入长度的 CBOR 读器。
        key: 当前唯一的整数键。
    Returns:
        原 uint。
    Raises:
        HostStoreOperationReceiptSchemaError: 标量并非精确整数。
        HostStoreOperationReadError: CBOR 键或整数不规范。
    """
    value = reader.scalar(key)
    if type(value) is not int:
        raise HostStoreOperationReceiptSchemaError()
    return value


def _decode_host_store_receipt_rotation_prepare_request_v1(
    raw: bytes,
) -> _HostStoreReceiptRotationPrepareRequestV1:
    """从有界字节读取唯一的 PREPARE 请求。

    Args:
        raw: 完整 canonical CBOR。
    Returns:
        校验过的原请求字段。
    Raises:
        HostStoreOperationReceiptSchemaError: 请求形状、值域或原字节失配。
    """
    _rotation_prepare_require(type(raw) is bytes and len(raw) <= _ROTATION_PREPARE_REQUEST_CAP)
    try:
        reader = _RunReader(raw)
        _rotation_prepare_require(reader.count(5, 12) == 12)
        _rotation_prepare_require(_rotation_prepare_read_uint(reader, 0) == _ROTATION_PREPARE_VERSION)
        request = _HostStoreReceiptRotationPrepareRequestV1(
            segment_id=_rotation_prepare_read_uint(reader, 1),
            first_receipt_ordinal=_rotation_prepare_read_uint(reader, 2),
            pre_writer_epoch=_rotation_prepare_read_uint(reader, 3),
            prior_receipt_sha256=cast(bytes, reader.fixed_bytes(4, 32)),
            prior_canonical_receipt_byte_count=_rotation_prepare_read_uint(reader, 5),
            prior_canonical_archive_index_byte_count=_rotation_prepare_read_uint(reader, 6),
            prior_operation_member_count=_rotation_prepare_read_uint(reader, 7),
            prior_status_member_count=_rotation_prepare_read_uint(reader, 8),
            prior_archive_root_sha256=cast(bytes, reader.fixed_bytes(9, 32)),
            current_activation_manifest_sha256=cast(bytes, reader.fixed_bytes(10, 32)),
            prior_boot_id=cast(bytes, reader.fixed_bytes(11, 16)),
        )
        reader.finish()
    except HostStoreOperationReadError:
        raise HostStoreOperationReceiptSchemaError() from None
    _rotation_prepare_require(_encode_host_store_receipt_rotation_prepare_request_v1(request) == raw)
    return request


def _encode_host_store_receipt_rotation_prepared_result_v1(
    result: _HostStoreReceiptRotationPreparedResultV1,
) -> bytes:
    """编码精确的逻辑 ROTATING 结果。

    Args:
        result: 当前段写入 PREPARE 后的区间和原请求摘要。
    Returns:
        至多 76 字节的 canonical CBOR。
    Raises:
        HostStoreOperationReceiptSchemaError: 类型、区间或结果关联非法。
    """
    _rotation_prepare_require(type(result) is _HostStoreReceiptRotationPreparedResultV1)
    segment, first, last, count = (
        result.segment_id, result.first_receipt_ordinal, result.last_receipt_ordinal, result.receipt_count,
    )
    _rotation_prepare_require(
        _is_bytes(result.request_sha256, 32)
        and _in_range(segment, 1, _I64_MAX) and _in_range(first, 1, _I64_MAX)
        and _in_range(last, 1, _I64_MAX) and _in_range(count, 1, _MAX_ARCHIVE_RECEIPTS)
        and segment <= first and (segment == 1) == (first == 1) and last == first + count - 1
    )
    return _run_map((_ROTATION_PREPARE_VERSION, result.request_sha256, segment, first, last, count, _ROTATION_ROTATING))


def _decode_host_store_receipt_rotation_prepared_result_v1(
    raw: bytes,
) -> _HostStoreReceiptRotationPreparedResultV1:
    """读取并复核规范的 ROTATING 结果。

    Args:
        raw: 完整 canonical CBOR。
    Returns:
        校验过的原结果字段。
    Raises:
        HostStoreOperationReceiptSchemaError: 结果形状、值域或原字节失配。
    """
    _rotation_prepare_require(type(raw) is bytes and len(raw) <= _ROTATION_PREPARED_RESULT_CAP)
    try:
        reader = _RunReader(raw)
        _rotation_prepare_require(reader.count(5, 7) == 7)
        _rotation_prepare_require(_rotation_prepare_read_uint(reader, 0) == _ROTATION_PREPARE_VERSION)
        result = _HostStoreReceiptRotationPreparedResultV1(
            request_sha256=cast(bytes, reader.fixed_bytes(1, 32)),
            segment_id=_rotation_prepare_read_uint(reader, 2),
            first_receipt_ordinal=_rotation_prepare_read_uint(reader, 3),
            last_receipt_ordinal=_rotation_prepare_read_uint(reader, 4),
            receipt_count=_rotation_prepare_read_uint(reader, 5),
        )
        _rotation_prepare_require(_rotation_prepare_read_uint(reader, 6) == _ROTATION_ROTATING)
        reader.finish()
    except HostStoreOperationReadError:
        raise HostStoreOperationReceiptSchemaError() from None
    _rotation_prepare_require(_encode_host_store_receipt_rotation_prepared_result_v1(result) == raw)
    return result


def _rotation_prepare_body_v1(
    request: _HostStoreReceiptRotationPrepareRequestV1, post_boot: bytes, utc_us: int,
) -> HostStoreOperationReceiptBodyV1:
    """由规范请求和给定时钟事实派生完整的原 A0 Body。

    Args:
        request: 段的完整 PREPARE 前置投影。
        post_boot: 本次样本的真实形状 UUID16。
        utc_us: 本次样本的提交 UTC 微秒。
    Returns:
        依照原 A0 校验的 103 项 Body。
    Raises:
        HostStoreOperationReceiptSchemaError: 前置几何、时钟形状或原 A0 字段不符。
    """
    _rotation_prepare_require(_valid_writer_boot_id(post_boot) and _in_range(utc_us, 1, _MAX_UTC_US))
    request_raw = _encode_host_store_receipt_rotation_prepare_request_v1(request)
    request_sha = sha256(request_raw).digest()
    next_epoch = request.pre_writer_epoch + 1
    next_count = next_epoch - request.first_receipt_ordinal + 1
    result = _HostStoreReceiptRotationPreparedResultV1(
        request_sha256=request_sha, segment_id=request.segment_id, first_receipt_ordinal=request.first_receipt_ordinal,
        last_receipt_ordinal=next_epoch, receipt_count=next_count,
    )
    result_raw = _encode_host_store_receipt_rotation_prepared_result_v1(result)
    semantic = _admin_digest(_ROTATION_PREPARE_KEY_DOMAIN, _run_map((_ROTATION_PREPARE_VERSION, request.segment_id)))
    pre_root = _admin_digest(_ROTATION_PREPARE_STATE_DOMAIN, _run_map((
        _ROTATION_PREPARE_VERSION, request_sha, _ROTATION_OPEN, request.pre_writer_epoch, next_count - 1,
    )))
    post_root = _admin_digest(_ROTATION_PREPARE_STATE_DOMAIN, _run_map((
        _ROTATION_PREPARE_VERSION, request_sha, _ROTATION_ROTATING, next_epoch, next_count,
    )))
    return HostStoreOperationReceiptBodyV1((
        next_epoch, request.segment_id, next_count, _PREPARE_ROTATION, _ROTATION_PREPARE_VERSION, "INTERNAL",
        request_sha, request_raw, semantic, request.pre_writer_epoch, next_epoch, pre_root, post_root,
        _ROTATION_PREPARED, sha256(result_raw).digest(), result_raw, request.current_activation_manifest_sha256,
        *(None,) * (_ReceiptKey.PRIOR_BOOT_ID - _ReceiptKey.POST_ACTIVATION_MANIFEST_SHA256 - 1),
        request.prior_boot_id, post_boot, utc_us, request.prior_receipt_sha256,
    ))


def _validate_rotation_prepare_receipt_v1(
    receipt: HostStoreOperationReceiptV1,
) -> tuple[_HostStoreReceiptRotationPrepareRequestV1, _HostStoreReceiptRotationPreparedResultV1]:
    """比对 PREPARE 封存字节及其前后逻辑关联。

    Args:
        receipt: 原 A0 结构下的预报或持久回执。
    Returns:
        与整个 Body 精确关联的请求、结果。该结论只涉及字节和关联。
    Raises:
        HostStoreOperationReceiptSchemaError: 摘要、业务 bytes 或任一 A0 关联漂移。
    """
    _rotation_prepare_require(type(receipt) is HostStoreOperationReceiptV1)
    fields = receipt.body.fields
    request = _decode_host_store_receipt_rotation_prepare_request_v1(cast(bytes, fields[_ReceiptKey.CANONICAL_REQUEST_BYTES]))
    result = _decode_host_store_receipt_rotation_prepared_result_v1(cast(bytes, fields[_ReceiptKey.CANONICAL_RESULT_BYTES]))
    expected = HostStoreReceiptArchiveSerializerV1.seal(_rotation_prepare_body_v1(
        request, cast(bytes, fields[_ReceiptKey.POST_BOOT_ID]), cast(int, fields[_ReceiptKey.COMMITTED_AT_UTC_US]),
    ))
    _rotation_prepare_require(receipt == expected)
    return request, result


def _seal_rotation_prepare_from_writer_v1(
    before: WriterRecordV1, operation_member_count: int, status_member_count: int, sample: HostStoreClockSampleV1,
) -> HostStoreOperationReceiptV1:
    """从已核 writer 与样本产生一条规范 PREPARE 草案。

    Args:
        before: 本次 OPEN 的原十九列。
        operation_member_count: 同一活段实测的业务索引成员数。
        status_member_count: 同一活段实测的状态索引成员数。
        sample: 前置核验通过的时钟样本。
    Returns:
        原 A0 serializer 封存的 PREPARE 预测。
    Raises:
        HostStoreOperationReceiptSchemaError: 请求、结果或原 Body 不合。
    """
    request = _HostStoreReceiptRotationPrepareRequestV1(
        segment_id=before.active_segment_id, first_receipt_ordinal=before.active_segment_first_receipt_ordinal,
        pre_writer_epoch=before.writer_epoch, prior_receipt_sha256=before.receipt_chain_head_sha256,
        prior_canonical_receipt_byte_count=before.active_segment_canonical_byte_count,
        prior_canonical_archive_index_byte_count=before.active_segment_archive_index_byte_count,
        prior_operation_member_count=operation_member_count, prior_status_member_count=status_member_count,
        prior_archive_root_sha256=before.receipt_archive_root_sha256,
        current_activation_manifest_sha256=before.activation_manifest_sha256, prior_boot_id=before.boot_id,
    )
    return HostStoreReceiptArchiveSerializerV1.seal(_rotation_prepare_body_v1(request, sample.boot_id, sample.utc_us))


def _seal_active_rotation_prepare_v1(
    before: WriterRecordV1, *, operation_member_count: int, status_member_count: int,
    sample: HostStoreClockSampleV1, chain_boot_ids: frozenset[bytes],
) -> HostStoreOperationReceiptV1:
    """按已给的 active OPEN 状态和同次时钟，产生精确 PREPARE 字节。

    Args:
        before: 来自同一 writer 作用域的 active OPEN 原状态。
        operation_member_count: 实测的当前活段业务索引成员数。
        status_member_count: 实测的当前活段状态索引成员数。
        sample: 本次给定的时钟样本。
        chain_boot_ids: 已核持久历史中的全部 boot。
    Returns:
        原 A0 的规范 PREPARE 候选，供实际 owner 核验。
    Raises:
        HostStoreOperationReceiptSchemaError: PREPARE 前置 writer 或投影不合法。
        HostStoreWriterClockError: 当前样本不满足时钟连续性。
    """
    _rotation_prepare_require(
        type(before) is WriterRecordV1 and before.writer_epoch > 0
        and before.receipt_rotation_state == _OPEN_APPEND_OPEN
    )
    _check_host_store_writer_clock_v1(before, sample, chain_boot_ids=chain_boot_ids)
    return _seal_rotation_prepare_from_writer_v1(before, operation_member_count, status_member_count, sample)


def _measure_checked_first_admin_open_capacity_v1(
    projection: _HostStoreOpenAppendProjectionV1, sample: HostStoreClockSampleV1, *,
    prior: tuple[HostStoreReceiptArchiveSegmentV1, ...], open_receipts: Iterable[HostStoreOperationReceiptV1],
) -> HostStoreReceiptArchiveVerifiedWriterOpenV1:
    """在已核 exact INIT 投影上运行同一个严格容量与 lineage 扫描。

    Args:
        projection: 已经完成首办 B1a/106 列校验的提案。
        sample: 与拟提交 INIT 完全一致的原时钟值。
        prior: 同一作用域已核原封档。
        open_receipts: 同一作用域的完整原 OPEN 流。
    Returns:
        原联合 scanner 的持久 seed lineage 和 k0/k1 两个精确总量。
    Raises:
        _HostStoreOpenAppendError: 正常业务前缀未能容纳 INIT 和精确 PREPARE。
        HostStoreWriterClockError: 样本与提案不符或无法通过 seed 时钟规则。
        HostStoreOperationReceiptSchemaError: PREPARE 不能形成规范字节。
        HostStoreReceiptArchiveError: 已持久流、归档前驱或候选关联不成立。
    """
    before, after = projection.before, projection.after
    if type(sample) is not HostStoreClockSampleV1 or (
        sample.boot_id, sample.utc_us, sample.monotonic_us,
    ) != (after.boot_id, after.last_committed_utc_us, after.last_clock_monotonic_us):
        raise HostStoreWriterClockError(_CLOCK_CONTINUITY_INVALID)
    _check_host_store_writer_clock_v1(before, sample, chain_boot_ids=frozenset())
    seed_prepare = _seal_rotation_prepare_from_writer_v1(before, 0, 0, sample)
    active_prepare = _seal_active_rotation_prepare_v1(
        after, operation_member_count=0, status_member_count=0, sample=sample, chain_boot_ids=frozenset({sample.boot_id}),
    )
    state = HostStoreReceiptArchiveOpenStateV1(
        segment_id=before.active_segment_id, first_receipt_ordinal=before.active_segment_first_receipt_ordinal,
        receipt_count=before.active_segment_receipt_count,
        canonical_receipt_byte_count=before.active_segment_canonical_byte_count,
        canonical_archive_index_byte_count=before.active_segment_archive_index_byte_count,
        operation_member_count=0, status_member_count=0,
        prior_receipt_sha256=before.receipt_chain_head_sha256.hex(), prior_boot_id=before.boot_id,
    )
    measured = HostStoreReceiptArchiveSerializerV1.project_verified_writer_open_capacity(
        state, (HostStoreReceiptArchiveCandidateV1(receipt=projection.receipt),), (seed_prepare, active_prepare),
        prior=prior, open_receipts=open_receipts, writer_last_committed_utc_us=before.last_committed_utc_us,
    )
    if measured.capacity.actual_max_fit != 1:
        raise _HostStoreOpenAppendError()
    return measured


def _project_first_admin_open_capacity_v1(
    projection: _HostStoreOpenAppendProjectionV1, sample: HostStoreClockSampleV1, *,
    prior: tuple[HostStoreReceiptArchiveSegmentV1, ...], open_receipts: Iterable[HostStoreOperationReceiptV1],
) -> HostStoreReceiptArchiveVerifiedWriterOpenV1:
    """供唯一首办 owner 在目标 DDL 前完成精确容量预检。

    Args:
        projection: 已计划的 exact seed、INIT A0 及后置十九列。
        sample: owner 为这次计划取得的原时钟样本。
        prior: 同一个原作用域的已核封档。
        open_receipts: 同一次原作用域的完整活跃回执流。
    Returns:
        k0/k1 实测值及仅含持久 seed 的 lineage。
    Raises:
        _HostStoreOpenAppendError: seed/INIT 投影或可容纳前缀不合。
        HostStoreOperationReadError: 原 writer/B1a 失败。
        HostStoreOperationReceiptSchemaError: 原 A0 或 PREPARE 字节不合。
        HostStoreWriterClockError: 样本无法对应这次原提案。
        HostStoreReceiptArchiveError: 原持久历史或容量校验失败。
    """
    _open_append_prepare_projection(projection)
    return _measure_checked_first_admin_open_capacity_v1(projection, sample, prior=prior, open_receipts=open_receipts)


def _persist_host_store_open_append_v1(connection: sqlite3.Connection, projection: _HostStoreOpenAppendProjectionV1) -> None:
    """在已持真实根事务内一次写入回执和 seed CAS，成功前完整读回。

    Args:
        connection: 已获实际事务权限的唯一 broker 持有的主 sqlite 连接。
        projection: 只承载预期原行和 canonical bytes 的固定投影。
    Returns:
        无。本地保存点成功释放。原根事务仍由调用方结算。
    Raises:
        _HostStoreOpenAppendError: 启动种子、计划、写/读不合，原 owner 必须回滚根事务。
        _HostStoreOpenAppendConnectionUnusableError: 无法证明局部撤销，原 owner 必须丢弃连接。
    """
    if (
        type(projection) is not _HostStoreOpenAppendProjectionV1
        or type(projection.before) is not WriterRecordV1 or type(projection.after) is not WriterRecordV1
        or type(projection.receipt) is not HostStoreOperationReceiptV1
    ):
        raise _HostStoreOpenAppendError()
    try:
        cursor = _open_append_seed_cursor(connection)
        if _open_append_read_writer(cursor) != projection.before:
            raise _HostStoreOpenAppendError()
        physical = _open_append_prepare_projection(projection)
        sample = HostStoreClockSampleV1(
            projection.after.boot_id, projection.after.last_committed_utc_us, projection.after.last_clock_monotonic_us,
        )
        _measure_checked_first_admin_open_capacity_v1(projection, sample, prior=(), open_receipts=())
    except (
        sqlite3.Error, HostStoreSchemaError, HostStoreOperationReadError,
        HostStoreOperationReceiptSchemaError, HostStoreReceiptArchiveError, HostStoreWriterClockError,
    ):
        raise _HostStoreOpenAppendError() from None

    _write_host_store_open_append_v1(connection, cursor, projection, physical)


def _write_host_store_open_append_v1(
    connection: sqlite3.Connection, cursor: sqlite3.Cursor, projection: _HostStoreOpenAppendProjectionV1,
    physical: tuple[HostStoreReceiptScalarV1, ...],
) -> None:
    """用同一保存点写入已分别核验的一个回执和十九列 CAS。

    Args:
        connection: 唯一 owner 已持原写事务的连接。
        cursor: 同一根事务已用于核验实际前置的游标。
        projection: 已经按当前操作和容量核验的前像、后像与回执。
        physical: 原 A0 实测的全部 106 项写绑定。
    Returns:
        无，根事务仍由原 owner 结算。
    Raises:
        _HostStoreOpenAppendError: 固定写入或读回失配。
        _HostStoreOpenAppendConnectionUnusableError: 保存点或根事务状态无法确认。
    """
    before = _open_append_writer_values(projection.before)
    after = _open_append_writer_values(projection.after)
    entered = False
    try:
        cursor.execute(f"SAVEPOINT {_OPEN_APPEND_SAVEPOINT}")
        entered = True
        _open_append_execute_one(cursor, _OPEN_APPEND_RECEIPT_INSERT, physical)
        _open_append_execute_one(cursor, _OPEN_APPEND_WRITER_CAS, after + before)
        if _open_append_read_writer(cursor) != projection.after:
            raise _HostStoreOpenAppendError()
        _open_append_read_receipt(cursor, projection, physical)
        cursor.execute(f"RELEASE {_OPEN_APPEND_SAVEPOINT}")
    except BaseException as error:
        if entered:
            _open_append_unwind(connection, cursor)
        elif not isinstance(error, sqlite3.Error) or not connection.in_transaction:
            raise _HostStoreOpenAppendConnectionUnusableError() from None
        if isinstance(error, (sqlite3.Error, HostStoreOperationReadError, HostStoreOperationReceiptSchemaError)):
            raise _HostStoreOpenAppendError() from None
        raise
    if not connection.in_transaction:
        raise _HostStoreOpenAppendConnectionUnusableError()

_NO_IO_ROOT_DOMAIN = b"DAYU_HOST_RUNTIME_SLOT_BUSINESS_ROOT_V1\0"
_NO_IO_TX_DOMAIN = b"DAYU_HOST_RUNTIME_SLOT_TRANSACTION_V1\0"
_NO_IO_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_NO_IO_RUN_COLUMNS = (
    "run_id", "session_id", "service_type", "scene_name", "state", "created_at", "started_at", "completed_at",
    "error_summary", "cancel_requested_at", "cancel_requested_reason", "first_cancel_request_id",
    "cancel_request_lineage", "cancel_reason", "owner_pid", "owner_process_start_time", "owner_boot_id",
    "metadata_json", "row_version", "run_visibility",
)
_NO_IO_OWNER_START_INDEX = _NO_IO_RUN_COLUMNS.index("owner_process_start_time")
_NO_IO_ESCROW_COLUMNS = (
    "run_id", "tenant_id", "job_run_id", "correlation_id", "original_invocation_attempt_id", "send_authority_id",
    "send_authority_fence", "send_authority_expires_at_utc_us", "start_dispatch_version", "sink_key_sha256",
    "binding_fingerprint", "authority_fingerprint", "provider_receipt_manifest_root_sha256", "state", "envelope_bytes",
    "envelope_sha256", "sink_receipt_bytes", "sink_receipt_sha256", "recovery_owner_id", "recovery_fence",
    "recovery_lease_until_utc_us", "version", "created_at_utc_us", "updated_at_utc_us",
)
_NO_IO_RUN_INSERT = (
    "INSERT INTO main.runs (" + ", ".join(_NO_IO_RUN_COLUMNS)
    + ") VALUES (" + ", ".join("?" for _ in _NO_IO_RUN_COLUMNS) + ")"
)
_NO_IO_ESCROW_INSERT = (
    "INSERT INTO main.run_outcome_escrows (" + ", ".join(_NO_IO_ESCROW_COLUMNS)
    + ") VALUES (" + ", ".join("?" for _ in _NO_IO_ESCROW_COLUMNS) + ")"
)
_NO_IO_RUN_READ = "SELECT " + ", ".join(_NO_IO_RUN_COLUMNS) + " FROM main.runs WHERE run_id=? LIMIT 2"
_NO_IO_ESCROW_READ = (
    "SELECT " + ", ".join(_NO_IO_ESCROW_COLUMNS) + " FROM main.run_outcome_escrows WHERE run_id=? LIMIT 2"
)
_NO_IO_OCCUPIED = (
    "SELECT 1 FROM main.runs WHERE run_id=? UNION ALL "
    "SELECT 1 FROM main.run_outcome_escrows WHERE run_id=? OR sink_key_sha256=? LIMIT 1"
)


_NO_IO_RECEIPT_SELECT = "SELECT " + ", ".join(_RECEIPT_COLUMNS) + " FROM main.host_store_operation_receipts"
_NO_IO_RECEIPT_MATCH = (
    _NO_IO_RECEIPT_SELECT + " WHERE operation_id=? AND operation_version=? AND semantic_key_sha256=? LIMIT 2"
)
_NO_IO_OPEN_HEAD = (
    "SELECT receipt_ordinal,segment_receipt_ordinal,pre_writer_epoch,prior_receipt_sha256,prior_boot_id"
    " FROM main.host_store_operation_receipts WHERE segment_id=? AND receipt_ordinal=? LIMIT 2"
)
_NO_IO_RECEIPT_SUFFIX = (
    _NO_IO_RECEIPT_SELECT + " WHERE segment_id=? AND receipt_ordinal>? ORDER BY receipt_ordinal LIMIT ?"
)
_NO_IO_RECEIPT_BEGIN = (
    _NO_IO_RECEIPT_SELECT + " WHERE segment_id=? AND receipt_ordinal<? AND cleanup_status_token_id=?"
    " AND operation_id='SESSION_CLEAR_INTENT_BEGIN_V1' AND cleanup_stage='BEGIN' LIMIT 2"
)


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class _HostStoreRuntimeSlotProjectionV1:
    """中央 owner 已准备的 NO_IO 物理前像和后像。"""

    request: HostStoreRuntimeSlotReserveRequestV1
    owner: OwnerIdentity
    before: WriterRecordV1
    after: WriterRecordV1
    receipt: HostStoreOperationReceiptV1


_NoIoRow = tuple[HostStoreReceiptScalarV1 | float, ...]
_NoIoRows = tuple[_NoIoRow, _NoIoRow]


@dataclass(frozen=True, slots=True, repr=False)
class _HostStoreRuntimeSlotAppliedV1:
    """供根 owner 保留的原 NO_IO 结果及其收据定位。"""

    result_bytes: bytes
    receipt_ordinal: int
    receipt_sha256: str


def _runtime_slot_no_io_rows_v1(
    request: HostStoreRuntimeSlotReserveRequestV1, owner: OwnerIdentity, now: int,
) -> _NoIoRows:
    """以原中立字段和同次 UTC 构造两个固定业务物理行。

    Args:
        request: 本次已校验的完整中立请求。
        owner: 原 owner 观测或原已提交业务行中的进程身份。
        now: 此操作实际创建 UTC 微秒。
    Returns:
        全列 runs 和 run_outcome_escrows，按原 SQL 列序。
    Raises:
        _HostStoreOpenAppendError: 原身份、时间或物理形状失配。
        ValueError: 原文本格式或时间范围失配。
    """
    tenant, job, correlation, run_id, original, send, fence, issued, expiry, dispatch, sink, binding, fingerprint = (
        request.authority
    )
    if (
        not _in_range(now, 1, _MAX_UTC_US) or not issued <= now < expiry
        or type(owner) is not OwnerIdentity or not _in_range(owner.pid, 1, _I64_MAX)
        or type(owner.process_start_time) is not float or not isfinite(owner.process_start_time)
        or owner.process_start_time <= 0
        or _bounded_text(owner.boot_id, _OBSERVATION_ID_CAP, identifier=True) is None
    ):
        raise _HostStoreOpenAppendError()
    created_at = (_NO_IO_EPOCH + timedelta(microseconds=now)).isoformat()
    run = (
        run_id, None, request.service_type, request.scene_name, "created", created_at,
        None, None, None, None, None, None, "NONE", None,
        owner.pid, owner.process_start_time, owner.boot_id, "{}", 0, "PREPARATION",
    )
    # 发行时钟完整保留在 A0 原请求。物理 escrow 按原列保留到期时钟。
    escrow = (
        run_id, tenant.bytes, job.bytes, correlation.bytes, original.bytes, send.bytes, fence, expiry, dispatch,
        sink, binding, fingerprint, None, _RUNTIME_SLOT_STATE, None, None, None, None, None, None, None, 0, now, now,
    )
    return run, escrow


def _runtime_slot_physical_scalar_v1(value: HostStoreReceiptScalarV1 | float, *, owner_start: bool) -> bytes:
    """按固定物理位置编码一个 NO_IO 标量。

    Args:
        value: SQLite 原列值。
        owner_start: 此列是否为 runs 的原 owner REAL。
    Returns:
        该标量唯一 CBOR 字节。
    Raises:
        _HostStoreOpenAppendError: 类型、REAL 位置或数值失配。
    """
    if owner_start:
        if type(value) is float and isfinite(value) and value > 0:
            return _encode_scalar(pack(">d", value))
    elif type(value) is bytes:
        return _encode_scalar(value)
    elif type(value) is int and value < 0:
        return _header(1, -1 - value)
    elif type(value) is str or type(value) is int or value is None:
        return _obs_scalar(value)
    raise _HostStoreOpenAppendError()


def _runtime_slot_business_root_v1(rows: _NoIoRows | None) -> bytes:
    """核算仅 NO_IO 的原物理业务组根。

    Args:
        rows: 两个全列业务行。None 表示确切空前像。
    Returns:
        固定顺序、原物理标量及精确长度绑定的 32 字节根。
    Raises:
        _HostStoreOpenAppendError: 业务行形状、主键或标量失配。
    """
    if rows is None:
        count, raw = 0, b"\x80"
    else:
        run, escrow = rows
        if (
            len(run) != len(_NO_IO_RUN_COLUMNS) or len(escrow) != len(_NO_IO_ESCROW_COLUMNS)
            or type(run[0]) is not str or type(escrow[0]) is not str or run[0] != escrow[0]
        ):
            raise _HostStoreOpenAppendError()
        key = b"\x81" + _obs_scalar(run[0])
        count = 2
        raw = b"\x82" + b"".join(
            b"\x83" + bytes((table,)) + key + _header(4, len(row))
            + b"".join(
                _runtime_slot_physical_scalar_v1(value, owner_start=table == 1 and index == _NO_IO_OWNER_START_INDEX)
                for index, value in enumerate(row)
            )
            for table, row in enumerate(rows, 1)
        )
    return sha256(_NO_IO_ROOT_DOMAIN + count.to_bytes(8, "big") + len(raw).to_bytes(8, "big") + raw).digest()


def _runtime_slot_payload_v1(
    request: HostStoreRuntimeSlotReserveRequestV1, now: int, rows: _NoIoRows,
) -> tuple[tuple[bytes, bytes, bytes], tuple[bytes, bytes, str, bytes, bytes]]:
    """派生 A0 的请求域和结果域共同字段。

    Args:
        request: 完整原 NO_IO 请求。
        now: 实际创建 UTC 微秒。
        rows: 该时钟下的原全列业务后像。
    Returns:
        A0 keys6..8 和 keys11..15 的原序字段。
    Raises:
        ValueError: 请求或结果失配。
        _HostStoreOpenAppendError: 业务物理前像失配。
    """
    raw, request_sha, semantic = runtime_slot_request_wire_v1(request)
    result, result_sha = runtime_slot_result_wire_v1(request, now)
    return (
        (request_sha, raw, semantic),
        (_runtime_slot_business_root_v1(None), _runtime_slot_business_root_v1(rows), "APPLIED", result_sha, result),
    )


def _build_runtime_slot_projection_v1(
    request: HostStoreRuntimeSlotReserveRequestV1, owner: OwnerIdentity, before: WriterRecordV1,
    sample: HostStoreClockSampleV1,
) -> _HostStoreRuntimeSlotProjectionV1:
    """从原明细重建唯一候选 A0 和完整相邻 writer。

    Args:
        request: 原中立请求。
        owner: 原 owner 的进程观测。
        before: 同一作用域原 writer。
        sample: 此次物理操作共用的时钟。
    Returns:
        唯一完整候选。
    Raises:
        _HostStoreOpenAppendError: OPEN 前像、业务行或 epoch 失配。
        ValueError: 请求、writer 或 A0 形状失配。
    """
    if (
        type(request) is not HostStoreRuntimeSlotReserveRequestV1 or type(before) is not WriterRecordV1
        or type(sample) is not HostStoreClockSampleV1
    ):
        raise _HostStoreOpenAppendError()
    request.__post_init__()
    before.__post_init__()
    sample.__post_init__()
    if (
        not 0 < before.writer_epoch < _I64_MAX or before.receipt_rotation_state != _OPEN_APPEND_OPEN
        or sample.utc_us < before.last_committed_utc_us
        or (sample.boot_id == before.boot_id and sample.monotonic_us < before.last_clock_monotonic_us)
    ):
        raise _HostStoreOpenAppendError()
    rows = _runtime_slot_no_io_rows_v1(request, owner, sample.utc_us)
    wire, result = _runtime_slot_payload_v1(request, sample.utc_us, rows)
    epoch = before.writer_epoch + 1
    count = before.active_segment_receipt_count + 1
    receipt = HostStoreReceiptArchiveSerializerV1.seal(HostStoreOperationReceiptBodyV1((
        epoch, before.active_segment_id, count, _RUNTIME_SLOT_OPERATION, 1, "MUTATION",
        *wire, before.writer_epoch, epoch, *result, before.activation_manifest_sha256,
        *((None,) * (_ReceiptKey.PRIOR_BOOT_ID - _ReceiptKey.TRANSFORM_ID)),
        before.boot_id, sample.boot_id, sample.utc_us, before.receipt_chain_head_sha256,
    )))
    digest = bytes.fromhex(receipt.receipt_sha256)
    tx = _run_map((1, digest, sample.monotonic_us))
    after = replace(
        before, writer_epoch=epoch, boot_id=sample.boot_id, last_committed_utc_us=sample.utc_us,
        last_clock_monotonic_us=sample.monotonic_us, last_transaction_sha256=_admin_digest(_NO_IO_TX_DOMAIN, tx),
        active_segment_receipt_count=count,
        active_segment_canonical_byte_count=(
            before.active_segment_canonical_byte_count + len(HostStoreReceiptArchiveSerializerV1.encode_receipt(receipt))
        ),
        active_segment_archive_index_byte_count=(
            before.active_segment_archive_index_byte_count + HostStoreReceiptArchiveSerializerV1.measure_index_bytes(receipt)
        ),
        receipt_chain_head_sha256=digest,
    )
    return _HostStoreRuntimeSlotProjectionV1(request=request, owner=owner, before=before, after=after, receipt=receipt)


def _prepare_host_store_runtime_slot_reserve_v1(
    request: HostStoreRuntimeSlotReserveRequestV1, owner: OwnerIdentity, before: WriterRecordV1,
    sample: HostStoreClockSampleV1, *, chain_boot_ids: frozenset[bytes],
) -> _HostStoreRuntimeSlotProjectionV1:
    """沿已核 writer 启动链准备 NO_IO 业务、收据和 CAS 后像。

    Args:
        request: 原 owner 已准入的原中立请求。
        owner: 原 owner 进程观察。
        before: 当前事务的完整原 writer。
        sample: 本次原时钟样本。
        chain_boot_ids: 原 owner 已核持久链的全部 boot。
    Returns:
        可供原持久内核再次重核的唯一候选。
    Raises:
        HostStoreWriterClockError: 原链与当前时钟不一致。
        _HostStoreOpenAppendError: 原物理前像不合。
        ValueError: 原业务、writer 或 A0 失配。
    """
    _check_host_store_writer_clock_v1(before, sample, chain_boot_ids=chain_boot_ids)
    return _build_runtime_slot_projection_v1(request, owner, before, sample)


def _runtime_slot_cursor_v1(connection: sqlite3.Connection) -> sqlite3.Cursor:
    """确认调用方持有真实主库写事务。

    Args:
        connection: 原 owner 已开启根写事务的 SQLite 连接。
    Returns:
        该事务的物理 tuple 游标。
    Raises:
        _HostStoreOpenAppendError: 根事务或当前主库设置失配。
        sqlite3.Error: 原生查询失败。
    """
    if type(connection) is not sqlite3.Connection or not connection.in_transaction:
        raise _HostStoreOpenAppendError()
    cursor = _tuple_cursor(connection)
    for statement, expected in (
        ("PRAGMA query_only", (0,)), ("PRAGMA main.journal_mode", ("wal",)),
        ("PRAGMA main.synchronous", (2,)), ("PRAGMA foreign_keys", (1,)),
    ):
        if cursor.execute(statement).fetchone() != expected:
            raise _HostStoreOpenAppendError()
    databases = tuple(name for _, name, _ in cursor.execute("PRAGMA database_list"))
    if databases not in (("main",), ("main", "temp")) or cursor.execute(
        "SELECT 1 FROM temp.sqlite_schema LIMIT 1"
    ).fetchone() is not None:
        raise _HostStoreOpenAppendError()
    return cursor


def _runtime_slot_read_rows_v1(cursor: sqlite3.Cursor, run_id: str) -> _NoIoRows:
    """从同一 scope 读取配对的两张完整物理行。

    Args:
        cursor: 当前主 SQLite scope。
        run_id: 原中立请求中的同一 run。
    Returns:
        各表唯一的一条原物理行。
    Raises:
        _HostStoreOpenAppendError: 配对缺失或不唯一。
        sqlite3.Error: 原生查询失败。
    """
    runs = cast(list[_NoIoRow], cursor.execute(_NO_IO_RUN_READ, (run_id,)).fetchall())
    escrows = cast(list[_NoIoRow], cursor.execute(_NO_IO_ESCROW_READ, (run_id,)).fetchall())
    if len(runs) != 1 or len(escrows) != 1:
        raise _HostStoreOpenAppendError()
    return runs[0], escrows[0]


def _persist_host_store_runtime_slot_reserve_v1(
    connection: sqlite3.Connection, projection: _HostStoreRuntimeSlotProjectionV1,
) -> None:
    """在唯一中央 owner 的 BEGIN IMMEDIATE 内持久化一个 NO_IO 物理投影。

    Args:
        connection: 原 owner 已准入、持围栏并开启根写事务的 SQLite 连接。
        projection: 已准备的物理投影，授权和请求业务字节由原 owner 验证。
    Returns:
        无。四次 DML 在同一已释放保存点内，根事务仍由原 owner 处理。
    Raises:
        _HostStoreOpenAppendError: 当前物理前像、写入或完整读回不符。
        _HostStoreOpenAppendConnectionUnusableError: 保存点撤销或根事务无法证明。
    """
    if (
        type(projection) is not _HostStoreRuntimeSlotProjectionV1
        or type(projection.after) is not WriterRecordV1 or type(projection.receipt) is not HostStoreOperationReceiptV1
    ):
        raise _HostStoreOpenAppendError()
    try:
        cursor = _runtime_slot_cursor_v1(connection)
        next_writer = projection.after
        sample = HostStoreClockSampleV1(
            next_writer.boot_id, next_writer.last_committed_utc_us, next_writer.last_clock_monotonic_us,
        )
        expected = _build_runtime_slot_projection_v1(projection.request, projection.owner, projection.before, sample)
        if projection != expected:
            raise _HostStoreOpenAppendError()
        physical = HostStoreReceiptArchiveSerializerV1.project_physical_row(expected.receipt)
        run, escrow = _runtime_slot_no_io_rows_v1(expected.request, expected.owner, sample.utc_us)
    except (sqlite3.Error, ValueError, HostStoreWriterClockError, HostStoreOperationReceiptSchemaError):
        raise _HostStoreOpenAppendError() from None

    before = _open_append_writer_values(projection.before)
    after = _open_append_writer_values(projection.after)
    entered = False
    try:
        cursor.execute(f"SAVEPOINT {_OPEN_APPEND_SAVEPOINT}")
        entered = True
        if _open_append_read_writer(cursor) != projection.before or cursor.execute(
            _NO_IO_OCCUPIED, (run[0], run[0], projection.request.authority[10]),
        ).fetchone() is not None:
            raise _HostStoreOpenAppendError()
        _open_append_execute_one(cursor, _NO_IO_RUN_INSERT, run)
        _open_append_execute_one(cursor, _NO_IO_ESCROW_INSERT, escrow)
        _open_append_execute_one(cursor, _OPEN_APPEND_RECEIPT_INSERT, physical)
        _open_append_execute_one(cursor, _OPEN_APPEND_WRITER_CAS, after + before)
        rows = _runtime_slot_read_rows_v1(cursor, expected.request.authority[3])
        if (
            rows != (run, escrow)
            or _runtime_slot_business_root_v1(rows) != expected.receipt.body.fields[_ReceiptKey.POST_BUSINESS_ROOT_SHA256]
            or _open_append_read_writer(cursor) != projection.after
        ):
            raise _HostStoreOpenAppendError()
        _open_append_read_receipt(
            cursor, _HostStoreOpenAppendProjectionV1(
                before=projection.before, after=projection.after, receipt=projection.receipt,
            ), physical,
        )
        cursor.execute(f"RELEASE {_OPEN_APPEND_SAVEPOINT}")
    except BaseException as error:
        if entered:
            _open_append_unwind(connection, cursor)
        elif not isinstance(error, sqlite3.Error) or not connection.in_transaction:
            raise _HostStoreOpenAppendConnectionUnusableError() from None
        if isinstance(error, (sqlite3.Error, HostStoreOperationReadError, HostStoreOperationReceiptSchemaError)):
            raise _HostStoreOpenAppendError() from None
        raise
    if not connection.in_transaction:
        raise _HostStoreOpenAppendConnectionUnusableError()


def _runtime_slot_read_receipt_v1(
    cursor: sqlite3.Cursor, raw: tuple[HostStoreReceiptScalarV1, ...], archive: _SegmentScan,
) -> HostStoreOperationReceiptV1:
    """重建原 106 列 A0 和适用的活段或封档状态前驱。

    Args:
        cursor: 同一 SQLite 快照的查询游标。
        raw: 当前实际的 106 项物理值。
        archive: 已绑定同一 writer archive root 的原验证链。
    Returns:
        原 A0 原字节及其派生计数均已核验的回执。
    Raises:
        _HostStoreOpenAppendError: 活段缺少原状态前驱或其基数失配。
        HostStoreOperationReceiptSchemaError: 原 A0 字节/物理列不合。
        sqlite3.Error: 实际读回失败。
    """
    row = dict(zip(_RECEIPT_COLUMNS, raw, strict=True))
    operation, stage = row["operation_id"], row["cleanup_stage"]
    kind = _TOKEN_KINDS.get((operation, stage)) if type(operation) is str and type(stage) is str else None
    begin = None
    if kind is not None and kind != 1:
        token = row["cleanup_status_token_id"]
        if type(token) is not bytes:
            raise _HostStoreOpenAppendError()
        matches = cursor.execute(_NO_IO_RECEIPT_BEGIN, (row["segment_id"], row["receipt_ordinal"], token)).fetchall()
        archived = archive.begins.get(token)
        if len(matches) + (archived is not None) != 1:
            raise _HostStoreOpenAppendError()
        if archived is not None:
            retained = archived[1]
            begin = retained if isinstance(retained, HostStoreOperationReceiptV1) else retained.read()
        else:
            begin = HostStoreReceiptArchiveSerializerV1.read_physical_row(
                dict(zip(_RECEIPT_COLUMNS, matches[0], strict=True)),
            )
    return HostStoreReceiptArchiveSerializerV1.read_physical_row(row, begin=begin)


def _runtime_slot_verify_suffix_v1(
    connection: sqlite3.Connection, cursor: sqlite3.Cursor, first: HostStoreOperationReceiptV1, writer: WriterRecordV1,
    archive: _SegmentScan, *, required: HostStoreOperationReceiptV1 | None = None,
) -> None:
    """从匹配回执连续重读至实际 OPEN writer 链头。

    Args:
        connection: 根 owner 已持同一 SQLite 快照。
        cursor: 用于拆读 A0 前驱的同实体游标。
        first: 精确已验证的原匹配回执。
        writer: 当前读取到的真实完整 writer。
        archive: 已绑定同一 writer root 的原验证链。
        required: 指定时，原连续后缀必须经过的精确后续回执。
    Returns:
        无，匹配收据和实际活段链头同属一个连续后缀。
    Raises:
        _HostStoreOpenAppendError: 段、序位、前驱、时钟或实际链头失配。
        HostStoreOperationReceiptSchemaError: 未通过原 A0 字节或计数校验。
    """
    fields = first.body.fields
    ordinal = fields[_ReceiptKey.RECEIPT_ORDINAL]
    start = writer.active_segment_first_receipt_ordinal
    if (
        writer.receipt_rotation_state != _OPEN_APPEND_OPEN
        or type(ordinal) is not int or not start <= ordinal <= writer.writer_epoch
        or fields[_ReceiptKey.SEGMENT_ID] != writer.active_segment_id
        or fields[_ReceiptKey.SEGMENT_RECEIPT_ORDINAL] != ordinal - start + 1
    ):
        raise _HostStoreOpenAppendError()
    remaining = writer.writer_epoch - ordinal
    previous = first
    seen_required = required is None
    with closing(_tuple_cursor(connection)) as tail:
        for index, raw in enumerate(tail.execute(_NO_IO_RECEIPT_SUFFIX, (writer.active_segment_id, ordinal, remaining + 1)), 1):
            following = _runtime_slot_read_receipt_v1(cursor, raw, archive)
            prior, current = previous.body.fields, following.body.fields
            next_ordinal = ordinal + index
            prior_utc = cast(int, prior[_ReceiptKey.COMMITTED_AT_UTC_US])
            current_utc = cast(int, current[_ReceiptKey.COMMITTED_AT_UTC_US])
            if (
                index > remaining
                or current[_ReceiptKey.RECEIPT_ORDINAL] != next_ordinal
                or current[_ReceiptKey.SEGMENT_RECEIPT_ORDINAL] != next_ordinal - start + 1
                or current[_ReceiptKey.PRE_WRITER_EPOCH] != next_ordinal - 1
                or current[_ReceiptKey.POST_WRITER_EPOCH] != next_ordinal
                or current[_ReceiptKey.PRIOR_RECEIPT_SHA256] != bytes.fromhex(previous.receipt_sha256)
                or current[_ReceiptKey.PRIOR_BOOT_ID] != prior[_ReceiptKey.POST_BOOT_ID]
                or current_utc < prior_utc
            ):
                raise _HostStoreOpenAppendError()
            if following == required:
                if current[_ReceiptKey.POST_ACTIVATION_MANIFEST_SHA256] != prior[_ReceiptKey.POST_ACTIVATION_MANIFEST_SHA256]:
                    raise _HostStoreOpenAppendError()
                seen_required = True
            previous = following
    last = previous.body.fields
    if (
        not seen_required or last[_ReceiptKey.RECEIPT_ORDINAL] != writer.writer_epoch
        or bytes.fromhex(previous.receipt_sha256) != writer.receipt_chain_head_sha256
        or last[_ReceiptKey.POST_BOOT_ID] != writer.boot_id
        or last[_ReceiptKey.COMMITTED_AT_UTC_US] != writer.last_committed_utc_us
        or last[_ReceiptKey.POST_ACTIVATION_MANIFEST_SHA256] != writer.activation_manifest_sha256
    ):
        raise _HostStoreOpenAppendError()


def _runtime_slot_applied_v1(receipt: HostStoreOperationReceiptV1) -> _HostStoreRuntimeSlotAppliedV1:
    """从核验后的原 A0 读取稳定结果与完整定位。

    Args:
        receipt: 已逐字段核对的 NO_IO 原回执。
    Returns:
        原结果 Body 字节及其 ordinal 和 SHA。
    Raises:
        无。调用方已验证固定 Body 字段。
    """
    fields = receipt.body.fields
    return _HostStoreRuntimeSlotAppliedV1(
        cast(bytes, fields[_ReceiptKey.CANONICAL_RESULT_BYTES]),
        cast(int, fields[_ReceiptKey.RECEIPT_ORDINAL]), receipt.receipt_sha256,
    )


def _open_append_live_archive_v1(
    cursor: sqlite3.Cursor, writer: WriterRecordV1, prior: tuple[HostStoreReceiptArchiveSegmentV1, ...],
) -> _SegmentScan:
    """在同一快照将已验证封档前缀锚定到活段第一条实际回执。

    Args:
        cursor: 已核验的事务游标。
        writer: 当前同一快照中的正式 writer 读回。
        prior: 由原 owner 核验的完整连续封档。
    Returns:
        供活段物理解析使用的同源前缀。
    Raises:
        _HostStoreOpenAppendError: 活段或其封档前缀失配。
        HostStoreOperationReceiptSchemaError: 原封档字节未通过现有验证器。
        sqlite3.Error: 实际读取失败。
    """
    if writer.receipt_rotation_state != _OPEN_APPEND_OPEN or writer.writer_epoch == 0:
        raise _HostStoreOpenAppendError()
    archive = _scan_from_prior(prior)
    if (
        archive.prior_root != writer.receipt_archive_root_sha256
        or archive.segment_id != writer.active_segment_id
        or archive.head.ordinal + 1 != writer.active_segment_first_receipt_ordinal
        or cursor.execute(_NO_IO_OPEN_HEAD, (writer.active_segment_id, writer.active_segment_first_receipt_ordinal)).fetchall()
        != [(writer.active_segment_first_receipt_ordinal, 1, archive.head.ordinal, archive.head.receipt_hash.hex(), archive.head.boot_id)]
    ):
        raise _HostStoreOpenAppendError()
    return archive


def _runtime_slot_replay_v1(
    connection: sqlite3.Connection, cursor: sqlite3.Cursor, request: HostStoreRuntimeSlotReserveRequestV1,
    writer: WriterRecordV1, prior: tuple[HostStoreReceiptArchiveSegmentV1, ...],
) -> _HostStoreRuntimeSlotAppliedV1 | None:
    """在同一快照查证原精确 NO_IO 操作或真实首次空前像。

    Args:
        connection: 当前物理事务连接。
        cursor: 已核验的事务游标。
        request: 实际候选原请求。
        writer: 当前同一快照中的正式 writer 读回。
        prior: 由原 owner 核验的完整连续封档。
    Returns:
        原稳定结果，或确认该 run 和 sink 尚未使用时返回 None。
    Raises:
        _HostStoreOpenAppendError: 原记录缺证、租约前像、请求或物理链失配。
        ValueError: 原请求与 A0 合同失配。
        sqlite3.Error: 实际读取失败。
    """
    archive = _open_append_live_archive_v1(cursor, writer, prior)
    wire, _, semantic = runtime_slot_request_wire_v1(request)
    if ("identity", _RUNTIME_SLOT_OPERATION, 1, semantic) in archive.keys:
        raise _HostStoreOpenAppendError()
    matches = cursor.execute(_NO_IO_RECEIPT_MATCH, (_RUNTIME_SLOT_OPERATION, 1, semantic.hex())).fetchall()
    run_id, sink = request.authority[3], request.authority[10]
    if not matches:
        if cursor.execute(_NO_IO_OCCUPIED, (run_id, run_id, sink)).fetchone() is not None:
            raise _HostStoreOpenAppendError()
        return None
    if len(matches) != 1:
        raise _HostStoreOpenAppendError()
    actual = _runtime_slot_read_receipt_v1(cursor, matches[0], archive)
    fields = actual.body.fields
    if fields[_ReceiptKey.CANONICAL_REQUEST_BYTES] != wire or (
        fields[_ReceiptKey.OPERATION_ID], fields[_ReceiptKey.OPERATION_VERSION], fields[_ReceiptKey.OPERATION_CLASS],
    ) != (_RUNTIME_SLOT_OPERATION, 1, "MUTATION") or any(
        value is not None for value in fields[_ReceiptKey.TRANSFORM_ID:_ReceiptKey.PRIOR_BOOT_ID]
    ):
        raise _HostStoreOpenAppendError()

    rows = _runtime_slot_read_rows_v1(cursor, run_id)
    run = rows[0]
    owner = OwnerIdentity(cast(int, run[14]), cast(float, run[15]), cast(str, run[16]))
    now = cast(int, fields[_ReceiptKey.COMMITTED_AT_UTC_US])
    original_rows = _runtime_slot_no_io_rows_v1(request, owner, now)
    expected_wire, expected_result = _runtime_slot_payload_v1(request, now, rows)
    if (
        rows != original_rows
        or fields[_ReceiptKey.REQUEST_SHA256:_ReceiptKey.PRE_WRITER_EPOCH] != expected_wire
        or fields[_ReceiptKey.PRE_BUSINESS_ROOT_SHA256:_ReceiptKey.POST_ACTIVATION_MANIFEST_SHA256] != expected_result
    ):
        raise _HostStoreOpenAppendError()
    _runtime_slot_verify_suffix_v1(connection, cursor, actual, writer, archive)
    return _runtime_slot_applied_v1(actual)


def _read_host_store_runtime_slot_reserve_v1(
    connection: sqlite3.Connection, request: HostStoreRuntimeSlotReserveRequestV1, *,
    prior: tuple[HostStoreReceiptArchiveSegmentV1, ...] = (),
) -> _HostStoreRuntimeSlotAppliedV1 | None:
    """由原 owner 在实际只读快照中查证原 NO_IO 保留结果。

    Args:
        connection: 实际 query_only SQLite 快照。
        request: 待读回的原类型请求。
        prior: 实际开启的同一作用域中已核验的连续封档。
    Returns:
        原结果/收据定位或已验证的空前像。
    Raises:
        _HostStoreOpenAppendError: 原只读快照或已提交内容失配。
    """
    if type(connection) is not sqlite3.Connection:
        raise _HostStoreOpenAppendError()
    try:
        _ensure_read_snapshot(connection)
        cursor = _tuple_cursor(connection)
        return _runtime_slot_replay_v1(connection, cursor, request, _open_append_read_writer(cursor), prior)
    except (sqlite3.Error, ValueError, HostStoreOperationReceiptSchemaError):
        raise _HostStoreOpenAppendError() from None


def _execute_host_store_runtime_slot_reserve_v1(
    connection: sqlite3.Connection, request: HostStoreRuntimeSlotReserveRequestV1, owner: OwnerIdentity,
    sample: HostStoreClockSampleV1, *, chain_boot_ids: frozenset[bytes],
    prior: tuple[HostStoreReceiptArchiveSegmentV1, ...] = (),
) -> _HostStoreRuntimeSlotAppliedV1:
    """在原 owner 写事务内查证重放，首次则直接持久化唯一 NO_IO 投影。

    Args:
        connection: 根 owner 已持实际围栏及 BEGIN IMMEDIATE 的 SQLite 连接。
        request: 通过原 owner 准入的原类型请求。
        owner: 本次实际的原 owner 观测。
        sample: 本次 owner 的真实时钟。
        chain_boot_ids: 同一作用域实际持久链的已核 boot 集。
        prior: 同一作用域原 owner 已核验的连续封档。
    Returns:
        持久化候选结果或精确历史结果与其收据定位，根提交由原 owner 完成。
    Raises:
        _HostStoreOpenAppendError: 当前原事务的前驱、候选或写入失配。
        _HostStoreOpenAppendConnectionUnusableError: 原事务内清理失败。
    """
    try:
        cursor = _runtime_slot_cursor_v1(connection)
        writer = _open_append_read_writer(cursor)
        replay = _runtime_slot_replay_v1(connection, cursor, request, writer, prior)
        if replay is not None:
            return replay
        projection = _prepare_host_store_runtime_slot_reserve_v1(
            request, owner, writer, sample, chain_boot_ids=chain_boot_ids,
        )
    except (sqlite3.Error, ValueError, HostStoreWriterClockError, HostStoreOperationReceiptSchemaError):
        raise _HostStoreOpenAppendError() from None
    _persist_host_store_runtime_slot_reserve_v1(connection, projection)
    return _runtime_slot_applied_v1(projection.receipt)


_FIRST_SEND_STATE = "SEND_INTENT_COMMITTED"
_FIRST_SEND_LEAF_LIMIT = 8192
_FIRST_SEND_ROOT_DOMAIN = b"DAYU_HOST_SEND_INTENT_BUSINESS_ROOT_V1\0"
_FIRST_SEND_TX_DOMAIN = b"DAYU_HOST_SEND_INTENT_TRANSACTION_V1\0"
_FIRST_SEND_ESCROW_STATE = _NO_IO_ESCROW_COLUMNS.index("state")
_FIRST_SEND_ESCROW_VERSION = _NO_IO_ESCROW_COLUMNS.index("version")
_FIRST_SEND_ESCROW_UPDATED = _NO_IO_ESCROW_COLUMNS.index("updated_at_utc_us")
_FIRST_SEND_LEAF_COLUMNS = _NO_IO_ESCROW_COLUMNS[:12] + (
    "request_ordinal", "lifecycle_ordinal", "lifecycle_state", "provider_operation_identity_state",
    "provider_operation_id", "provider_operation_identity_sha256", "receipt_bytes", "receipt_sha256", "occurred_at_utc_us",
)
_FIRST_SEND_LEAF_READ = (
    "SELECT " + ", ".join(_FIRST_SEND_LEAF_COLUMNS) + " FROM main.run_provider_receipts WHERE run_id=? LIMIT 2"
)
_FIRST_SEND_LEAF_INSERT = (
    "INSERT INTO main.run_provider_receipts (" + ", ".join(_FIRST_SEND_LEAF_COLUMNS)
    + ") VALUES (" + ", ".join("?" for _ in _FIRST_SEND_LEAF_COLUMNS) + ")"
)
_FIRST_SEND_ESCROW_CAS = (
    "UPDATE main.run_outcome_escrows SET state=?, version=?, updated_at_utc_us=? WHERE "
    + " AND ".join(column + " IS ?" for column in _NO_IO_ESCROW_COLUMNS)
)
_FIRST_SEND_BOUNDARY_ERRORS = (
    OSError, sqlite3.Error, ValueError, HostStoreOperationReceiptSchemaError,
    HostStoreCutoverOuterErrorV2, HostStoreSchemaFenceError, HostStoreMaintenancePersistenceError,
)


@dataclass(frozen=True, slots=True, repr=False)
class _FirstSendIntentSourceV1:
    """原 NO_IO A0 和同源完整物理前像。"""

    rows: _NoIoRows
    live: _NoIoRows
    request: HostStoreRuntimeSlotReserveRequestV1
    receipt: HostStoreOperationReceiptV1


def _first_send_provider_entry_v1(request: HostStoreFirstSendIntentRequestV1, now: int) -> ReceiptEntryV1:
    """使用原 provider 编解码构造首条未观察叶和完整 Entry。

    Args:
        request: 原逻辑请求及 client 指纹。
        now: owner 实际采样的 UTC 微秒。
    Returns:
        可由原 C1 读取的完整类型 Entry。
    Raises:
        ValueError: 原 provider 类型、时钟或摘要不符合合同。
    """
    usage = UsageObservationV1(1, UsageKindV1.NOT_OBSERVED, None, None, None, None, None, None, None, None)
    state = ProviderOperationIdentityStateV1.NOT_OBSERVED
    leaf = RunProviderReceiptV1(
        request.authority[3], 0, ProviderLifecycleStateV1.SEND_INTENT,
        None if request.route_sha256 is None else request.route_sha256.hex(),
        None if request.model_sha256 is None else request.model_sha256.hex(),
        None if request.account_sha256 is None else request.account_sha256.hex(),
        None, encode_usage_observation_v1(usage), hash_usage_observation_v1(usage), now,
    )
    return ReceiptEntryV1(
        0, request.provider_request_fingerprint.hex(), state, provider_operation_identity_sha256_v1(state, None),
        leaf, hash_run_provider_receipt_v1(leaf),
    )


def _first_send_physical_leaf_v1(escrow: _NoIoRow, entry: ReceiptEntryV1) -> _NoIoRow:
    """投影原 12 列完整外键及首叶 9 列事实。

    Args:
        escrow: 真实 NO_IO 完整物理前像。
        entry: 同一次 owner 时间生成的原完整 Entry。
    Returns:
        严格按现有 schema 列顺的 21 项。
    Raises:
        _HostStoreOpenAppendError: 原叶超出物理长度。
    """
    leaf = entry.receipt
    raw = encode_run_provider_receipt_v1(leaf)
    if not 1 <= len(raw) <= _FIRST_SEND_LEAF_LIMIT:
        raise _HostStoreOpenAppendError()
    return escrow[:12] + (
        leaf.request_ordinal, entry.lifecycle_ordinal, leaf.lifecycle_state.value,
        entry.provider_operation_identity_state.value, leaf.provider_request_id,
        entry.provider_operation_identity_sha256, raw, entry.receipt_sha256, leaf.occurred_at_utc_us,
    )


def _first_send_escrow_after_v1(escrow: _NoIoRow, now: int) -> _NoIoRow:
    """保留原 escrow 前像，仅投影 SEND 的三处赋值。

    Args:
        escrow: 完整原 NO_IO 物理前像。
        now: 与首叶一致的 owner UTC。
    Returns:
        完整 escrow v1 后像。
    Raises:
        无。调用方核查原行和值。
    """
    fields = list(escrow)
    fields[_FIRST_SEND_ESCROW_STATE] = _FIRST_SEND_STATE
    fields[_FIRST_SEND_ESCROW_VERSION] = 1
    fields[_FIRST_SEND_ESCROW_UPDATED] = now
    return tuple(fields)


def _first_send_business_root_v1(rows: _NoIoRows, leaf: _NoIoRow | None) -> bytes:
    """按 20/24/21 全列物理投影派生首叶业务根。

    Args:
        rows: 同 run 的 runs 和 escrow 原行。
        leaf: 首条 0/0 的完整读回或首次空前像。
    Returns:
        固定首叶业务域的 32 字节根。
    Raises:
        _HostStoreOpenAppendError: 行序、主键、列数或物理类型失配。
    """
    run, escrow = rows
    if (
        len(run) != len(_NO_IO_RUN_COLUMNS) or len(escrow) != len(_NO_IO_ESCROW_COLUMNS)
        or type(run[0]) is not str or run[0] != escrow[0]
        or (leaf is not None and (
            len(leaf) != len(_FIRST_SEND_LEAF_COLUMNS) or leaf[0] != run[0] or leaf[12:14] != (0, 0)
        ))
    ):
        raise _HostStoreOpenAppendError()
    run_key = _obs_scalar(run[0])
    groups = rows if leaf is None else (*rows, leaf)
    keys = (b"\x81" + run_key, b"\x81" + run_key, b"\x83" + run_key + b"\x00\x00")
    raw = _header(4, len(groups)) + b"".join(
        b"\x83" + _header(0, group) + key + _header(4, len(row))
        + b"".join(
            _runtime_slot_physical_scalar_v1(value, owner_start=group == 1 and index == _NO_IO_OWNER_START_INDEX)
            for index, value in enumerate(row)
        )
        for group, (row, key) in enumerate(zip(groups, keys), 1)
    )
    return sha256(_FIRST_SEND_ROOT_DOMAIN + len(groups).to_bytes(8, "big") + len(raw).to_bytes(8, "big") + raw).digest()


def _first_send_payload_v1(
    request: HostStoreFirstSendIntentRequestV1, before: _NoIoRows, after: _NoIoRows, leaf: _NoIoRow, entry: ReceiptEntryV1,
) -> tuple[tuple[bytes, bytes, bytes], tuple[bytes, bytes, str, bytes, bytes]]:
    """生成首叶 A0 其业务请求和结果共同字段。

    Args:
        request: 完整原逻辑请求。
        before: 原 NO_IO 完整物理前像。
        after: 完整 SEND_INTENT 后像。
        leaf: 完整首叶物理后像。
        entry: 原逻辑结果对象。
    Returns:
        A0 keys 6..8 与 11..15。
    Raises:
        ValueError: 原编码类型或长度失配。
        _HostStoreOpenAppendError: 业务物理行形状失配。
    """
    raw, digest, semantic = first_send_request_wire_v1(request)
    result = encode_receipt_entry_v1(entry)
    operation = _FIRST_SEND_OPERATION.encode("ascii")
    result_hash = sha256(
        _RUNTIME_SLOT_RESULT_DOMAIN + len(operation).to_bytes(4, "big") + operation + (1).to_bytes(4, "big")
        + len(result).to_bytes(4, "big") + result
    ).digest()
    return (
        (digest, raw, semantic),
        (_first_send_business_root_v1(before, None), _first_send_business_root_v1(after, leaf),
         "APPLIED", result_hash, result),
    )


def _first_send_build_append_v1(
    writer: WriterRecordV1, sample: HostStoreClockSampleV1,
    wire: tuple[bytes, bytes, bytes], result: tuple[bytes, bytes, str, bytes, bytes],
) -> _HostStoreOpenAppendProjectionV1:
    """用原 A0 和 W19 过渡封装实际首叶。

    Args:
        writer: 同物理写根的已核持久前像。
        sample: owner 已核当前启动与时钟。
        wire: 经原逻辑请求生成的 A0 keys 6..8。
        result: 经完整物理前后像生成的 A0 keys 11..15。
    Returns:
        规范 A0 及唯一相邻 writer 后像。
    Raises:
        _HostStoreOpenAppendError: 原 W19 无法推进。
        HostStoreOperationReceiptSchemaError: 原 A0 封装失配。
    """
    if not 0 < writer.writer_epoch < _I64_MAX or writer.receipt_rotation_state != _OPEN_APPEND_OPEN:
        raise _HostStoreOpenAppendError()
    epoch = writer.writer_epoch + 1
    count = writer.active_segment_receipt_count + 1
    receipt = HostStoreReceiptArchiveSerializerV1.seal(HostStoreOperationReceiptBodyV1((
        epoch, writer.active_segment_id, count, _FIRST_SEND_OPERATION, 1, "MUTATION",
        *wire, writer.writer_epoch, epoch, *result, writer.activation_manifest_sha256,
        *((None,) * (_ReceiptKey.PRIOR_BOOT_ID - _ReceiptKey.TRANSFORM_ID)),
        writer.boot_id, sample.boot_id, sample.utc_us, writer.receipt_chain_head_sha256,
    )))
    receipt_digest = bytes.fromhex(receipt.receipt_sha256)
    after = replace(
        writer, writer_epoch=epoch, boot_id=sample.boot_id, last_committed_utc_us=sample.utc_us,
        last_clock_monotonic_us=sample.monotonic_us,
        last_transaction_sha256=_admin_digest(_FIRST_SEND_TX_DOMAIN, _run_map((1, receipt_digest, sample.monotonic_us))),
        active_segment_receipt_count=count,
        active_segment_canonical_byte_count=(
            writer.active_segment_canonical_byte_count + len(HostStoreReceiptArchiveSerializerV1.encode_receipt(receipt))
        ),
        active_segment_archive_index_byte_count=(
            writer.active_segment_archive_index_byte_count + HostStoreReceiptArchiveSerializerV1.measure_index_bytes(receipt)
        ),
        receipt_chain_head_sha256=receipt_digest,
    )
    return _HostStoreOpenAppendProjectionV1(before=writer, after=after, receipt=receipt)


def _first_send_source_v1(
    cursor: sqlite3.Cursor, request: HostStoreFirstSendIntentRequestV1, archive: _SegmentScan,
) -> _FirstSendIntentSourceV1:
    """读回实际前驱 A0、原服务和首批业务全列。

    Args:
        cursor: 同一 SQLite 快照。
        request: 原逻辑请求的 13 项和前驱定位。
        archive: 已物理锚定的原 OPEN 链前缀。
    Returns:
        与原 A0 完全一致的 NO_IO 前像，以及当前业务行。
    Raises:
        _HostStoreOpenAppendError: 前驱或物理业务形状失配。
        ValueError: 原文本、时钟或中立作用域失配。
    """
    rows = _runtime_slot_read_rows_v1(cursor, request.authority[3])
    run = rows[0]
    no_io = HostStoreRuntimeSlotReserveRequestV1(
        authority=request.authority, service_type=cast(str, run[2]), scene_name=cast(str | None, run[3]),
    )
    _, _, semantic = runtime_slot_request_wire_v1(no_io)
    if ("identity", _RUNTIME_SLOT_OPERATION, 1, semantic) in archive.keys:
        raise _HostStoreOpenAppendError()
    matches = cursor.execute(_NO_IO_RECEIPT_MATCH, (_RUNTIME_SLOT_OPERATION, 1, semantic.hex())).fetchall()
    if len(matches) != 1:
        raise _HostStoreOpenAppendError()
    original = _runtime_slot_read_receipt_v1(cursor, matches[0], archive)
    fields = original.body.fields
    if (
        bytes.fromhex(original.receipt_sha256) != request.no_io_receipt_sha256
        or fields[_ReceiptKey.RECEIPT_ORDINAL] != request.no_io_receipt_ordinal
        or fields[_ReceiptKey.SEGMENT_ID] != archive.segment_id
    ):
        raise _HostStoreOpenAppendError()
    owner = OwnerIdentity(cast(int, run[14]), cast(float, run[15]), cast(str, run[16]))
    created = cast(int, fields[_ReceiptKey.COMMITTED_AT_UTC_US])
    before = _runtime_slot_no_io_rows_v1(no_io, owner, created)
    _first_send_verify_no_io_v1(no_io, before, run, original)
    return _FirstSendIntentSourceV1(rows=before, live=rows, request=no_io, receipt=original)


def _first_send_verify_no_io_v1(
    request: HostStoreRuntimeSlotReserveRequestV1, before: _NoIoRows, run: _NoIoRow,
    receipt: HostStoreOperationReceiptV1,
) -> None:
    """按原请求、重建前像、真实 run 和回执核对 NO_IO 字节；失配抛 _HostStoreOpenAppendError。"""
    fields = receipt.body.fields
    created = cast(int, fields[_ReceiptKey.COMMITTED_AT_UTC_US])
    wire, result = _runtime_slot_payload_v1(request, created, before)
    if (
        run != before[0]
        or (fields[_ReceiptKey.OPERATION_ID], fields[_ReceiptKey.OPERATION_VERSION],
            fields[_ReceiptKey.OPERATION_CLASS]) != (_RUNTIME_SLOT_OPERATION, 1, "MUTATION")
        or any(value is not None for value in fields[_ReceiptKey.TRANSFORM_ID:_ReceiptKey.PRIOR_BOOT_ID])
        or fields[_ReceiptKey.REQUEST_SHA256:_ReceiptKey.PRE_WRITER_EPOCH] != wire
        or fields[_ReceiptKey.PRE_BUSINESS_ROOT_SHA256:_ReceiptKey.POST_ACTIVATION_MANIFEST_SHA256] != result
    ):
        raise _HostStoreOpenAppendError()


def _first_send_read_leaf_v1(cursor: sqlite3.Cursor, run_id: str) -> _NoIoRow | None:
    """读取同 run 唯一原物理首叶，拒绝不完整的后继状态。

    Args:
        cursor: 同 SQLite 快照中的读游标。
        run_id: 精确中立 Host run。
    Returns:
        全 21 列或原无叶。
    Raises:
        _HostStoreOpenAppendError: 存在多个生命周期叶。
    """
    leaves = cursor.execute(_FIRST_SEND_LEAF_READ, (run_id,)).fetchall()
    if len(leaves) > 1:
        raise _HostStoreOpenAppendError()
    return cast(_NoIoRow, leaves[0]) if leaves else None


def _first_send_verify_applied_v1(
    request: HostStoreFirstSendIntentRequestV1, original: _FirstSendIntentSourceV1,
    leaf: _NoIoRow | None, receipt: HostStoreOperationReceiptV1,
) -> _HostStoreRuntimeSlotAppliedV1:
    """逐字节验证实际首叶、A0、业务根和两个有序操作。

    Args:
        request: 原精确逻辑请求。
        original: 已核原 NO_IO A0 与当前全列业务行。
        leaf: SQLite 实际首叶。
        receipt: 当前快照中已校验的 SEND A0。
    Returns:
        原结果字节和 A0 定位。
    Raises:
        _HostStoreOpenAppendError: 原前后像、首叶、定位或任一 A0 字节不合。
        ValueError: 原首叶或 Entry 编解码失配。
    """
    fields = receipt.body.fields
    now = cast(int, fields[_ReceiptKey.COMMITTED_AT_UTC_US])
    ordinal = cast(int, fields[_ReceiptKey.RECEIPT_ORDINAL])
    original_utc = cast(int, original.receipt.body.fields[_ReceiptKey.COMMITTED_AT_UTC_US])
    if (
        leaf is None or not request.no_io_receipt_ordinal < ordinal or not original_utc <= now < request.authority[8]
        or (fields[_ReceiptKey.OPERATION_ID], fields[_ReceiptKey.OPERATION_VERSION],
            fields[_ReceiptKey.OPERATION_CLASS]) != (_FIRST_SEND_OPERATION, 1, "MUTATION")
        or any(value is not None for value in fields[_ReceiptKey.TRANSFORM_ID:_ReceiptKey.PRIOR_BOOT_ID])
    ):
        raise _HostStoreOpenAppendError()
    entry = _first_send_provider_entry_v1(request, now)
    expected = _first_send_physical_leaf_v1(original.rows[1], entry)
    after = (original.rows[0], _first_send_escrow_after_v1(original.rows[1], now))
    wire, result = _first_send_payload_v1(request, original.rows, original.live, leaf, entry)
    if (
        original.live != after or leaf != expected
        or parse_run_provider_receipt_v1(cast(bytes, leaf[18])) != entry.receipt
        or parse_receipt_entry_v1(cast(bytes, fields[_ReceiptKey.CANONICAL_RESULT_BYTES])) != entry
        or fields[_ReceiptKey.REQUEST_SHA256:_ReceiptKey.PRE_WRITER_EPOCH] != wire
        or fields[_ReceiptKey.PRE_BUSINESS_ROOT_SHA256:_ReceiptKey.POST_ACTIVATION_MANIFEST_SHA256] != result
    ):
        raise _HostStoreOpenAppendError()
    return _runtime_slot_applied_v1(receipt)


def _first_send_lookup_v1(
    connection: sqlite3.Connection, cursor: sqlite3.Cursor, request: HostStoreFirstSendIntentRequestV1,
    writer: WriterRecordV1, prior: tuple[HostStoreReceiptArchiveSegmentV1, ...],
) -> tuple[_FirstSendIntentSourceV1, _HostStoreRuntimeSlotAppliedV1 | None]:
    """从同一快照判定完整已提交重放或无首叶的精确 NO_IO 前像。

    Args:
        connection: 当前 broker SQLite 快照。
        cursor: 同连接读游标。
        request: 原首叶逻辑请求。
        writer: 当前快照的原 W19。
        prior: 同库已核验连续封档。
    Returns:
        原前驱和稳定结果。完整物理 NO_IO 且首叶空时结果为 None。
    Raises:
        _HostStoreOpenAppendError: 重复、归档目标、部分状态、前驱或同链证据不合。
        ValueError: 原请求或原 provider 字节失配。
    """
    archive = _open_append_live_archive_v1(cursor, writer, prior)
    _, _, semantic = first_send_request_wire_v1(request)
    if ("identity", _FIRST_SEND_OPERATION, 1, semantic) in archive.keys:
        raise _HostStoreOpenAppendError()
    matches = cursor.execute(_NO_IO_RECEIPT_MATCH, (_FIRST_SEND_OPERATION, 1, semantic.hex())).fetchall()
    original = _first_send_source_v1(cursor, request, archive)
    leaf = _first_send_read_leaf_v1(cursor, request.authority[3])
    if not matches:
        if leaf is not None or original.live != original.rows:
            raise _HostStoreOpenAppendError()
        _runtime_slot_verify_suffix_v1(connection, cursor, original.receipt, writer, archive)
        return original, None
    if len(matches) != 1:
        raise _HostStoreOpenAppendError()
    receipt = _runtime_slot_read_receipt_v1(cursor, matches[0], archive)
    output = _first_send_verify_applied_v1(request, original, leaf, receipt)
    _runtime_slot_verify_suffix_v1(connection, cursor, original.receipt, writer, archive, required=receipt)
    _first_send_verify_head_v1(receipt, writer)
    return original, output


def _first_send_verify_head_v1(receipt: HostStoreOperationReceiptV1, writer: WriterRecordV1) -> None:
    """在目标仍是实际 W19 头时核其原 SEND 事务摘要；失配抛 _HostStoreOpenAppendError。"""
    if receipt.body.fields[_ReceiptKey.RECEIPT_ORDINAL] == writer.writer_epoch and (
        writer.last_transaction_sha256 != _admin_digest(
            _FIRST_SEND_TX_DOMAIN,
            _run_map((1, bytes.fromhex(receipt.receipt_sha256), writer.last_clock_monotonic_us)),
        )
    ):
        raise _HostStoreOpenAppendError()


@dataclass(slots=True, repr=False)
class _FirstSendIntentFilesV1:
    """持有首叶操作所用同一实际主库、围栏与 WAL 侧文件。"""

    db: _HeldMaintenanceScope
    fence: HostStoreSchemaGenerationFence
    main: _Binding
    sidecars: dict[str, _Binding] = field(default_factory=dict)
    connections: dict[Literal["ro", "rw"], sqlite3.Connection] = field(default_factory=dict)

    def recheck(self, *, bind_sidecars: bool = False) -> None:
        """查证原目录、物理文件和活 generation。

        Args:
            bind_sidecars: 在 owner 建立 SQLite WAL 快照边界登记新侧文件。
        Returns:
            无。
        Raises:
            _HostStoreOpenAppendError: 作用域、日志模式或命名关系失配。
            OSError: 已实持文件无法核对。
        """
        if self.fence._scope != self.db.scope:
            raise _HostStoreOpenAppendError()
        self.fence.recheck()
        self.db.revalidate()
        self.main.verify()
        scope, parent = self.db.scope, self.db.parent_fd
        try:
            os.stat(scope.leaf_name + "-journal", dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise _HostStoreOpenAppendError()
        for suffix in ("-wal", "-shm"):
            name = scope.leaf_name + suffix
            binding = self.sidecars.get(name)
            if binding is not None:
                binding.verify()
            elif bind_sidecars:
                try:
                    self.sidecars[name] = _child_binding(
                        parent, name, scope.expected_uid, scope.expected_gid,
                        directory=False, private=True, create=False,
                    )
                except FileNotFoundError:
                    pass
            else:
                try:
                    os.stat(name, dir_fd=parent, follow_symlinks=False)
                except FileNotFoundError:
                    continue
                raise _HostStoreOpenAppendError()

    def verify_connection(self, connection: sqlite3.Connection, mode: Literal["ro", "rw"]) -> None:
        """将 SQLite 实际 main canonical filename 绑定至实持主文件。

        Args:
            connection: 由同一 holder 创建的真实 SQLite 连接。
            mode: 此次连接唯一的 owner 用途。
        Returns:
            无。
        Raises:
            _HostStoreOpenAppendError: 连接非 owner 原连接、出现附库或物理路径漂移。
        """
        self.recheck()
        if self.connections.get(mode) is not connection:
            raise _HostStoreOpenAppendError()
        cursor = _tuple_cursor(connection)
        main = (0, "main", str(self.db.scope.canonical_db_path))
        databases = cursor.execute("PRAGMA database_list").fetchall()
        if (
            len(self.sidecars) != 2 or databases not in ([main], [main, (1, "temp", "")])
            or (len(databases) == 2 and cursor.execute("SELECT 1 FROM temp.sqlite_schema LIMIT 1").fetchone() is not None)
            or cursor.execute("PRAGMA main.journal_mode").fetchone() != ("wal",)
        ):
            raise _HostStoreOpenAppendError()


@contextmanager
def _hold_host_store_first_send_intent_files_v1(
    db: _HeldMaintenanceScope, fence: HostStoreSchemaGenerationFence,
) -> Iterator[_FirstSendIntentFilesV1]:
    """在原 owner 已开启的范围内持有同一主库和实际文件身份。

    Args:
        db: 实际已持父目录链及主库作用域。
        fence: 同 scope 的原已持 schema generation 围栏。
    Yields:
        当前私有 holder。关闭前所有本次 SQLite 连接须已关闭。
    Raises:
        _HostStoreOpenAppendError: 原主文件或已持围栏失配。
        OSError: 原库核对失败。
    """
    if type(db) is not _HeldMaintenanceScope or type(fence) is not HostStoreSchemaGenerationFence or db.leaf is None:
        raise _HostStoreOpenAppendError()
    fence.recheck()
    db.revalidate()
    scope = db.scope
    main = _child_binding(
        db.parent_fd, scope.leaf_name, scope.expected_uid, scope.expected_gid,
        directory=False, private=True, create=False,
    )
    held = _FirstSendIntentFilesV1(db, fence, main)
    try:
        held.recheck(bind_sidecars=True)
        yield held
    finally:
        _close_bindings([main, *held.sidecars.values()])


@contextmanager
def _open_host_store_first_send_intent_database_v1(
    held: _FirstSendIntentFilesV1, *, mode: Literal["ro", "rw"],
) -> Iterator[sqlite3.Connection]:
    """由原 owner 新建物理读快照或首叶写根。

    Args:
        held: 同一已持真实主文件和 generation。
        mode: 只读历史查证或独立写根。
    Yields:
        已开始物理 SQLite 事务的连接。根 COMMIT 由原 owner 完成。
    Raises:
        _HostStoreOpenAppendError: 连接重复、主库物理身份或运行模式不合。
        sqlite3.Error: 打开或开始原生 SQLite 事务失败。
    """
    if type(held) is not _FirstSendIntentFilesV1 or mode not in ("ro", "rw") or mode in held.connections:
        raise _HostStoreOpenAppendError()
    held.recheck()
    uri = f"{held.db.scope.canonical_db_path.as_uri()}?mode={mode}"
    with closing(sqlite3.connect(uri, uri=True, timeout=0, isolation_level=None)) as connection:
        if mode == "ro":
            connection.execute("PRAGMA query_only=ON")
            connection.execute("BEGIN")
        else:
            connection.execute("PRAGMA synchronous=FULL")
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("BEGIN IMMEDIATE")
        # 取第一条实际 SQLite 读，固定本连接此后的 snapshot 和 WAL/SHM。
        _open_append_read_writer(_tuple_cursor(connection))
        held.recheck(bind_sidecars=True)
        held.connections[mode] = connection
        try:
            held.verify_connection(connection, mode)
            yield connection
        finally:
            del held.connections[mode]


def _persist_host_store_first_send_intent_v1(
    held: _FirstSendIntentFilesV1, connection: sqlite3.Connection, request: HostStoreFirstSendIntentRequestV1,
    writer: WriterRecordV1, original: _FirstSendIntentSourceV1, sample: HostStoreClockSampleV1,
) -> _HostStoreRuntimeSlotAppliedV1:
    """在一原保存点原子写首叶、escrow、A0 与 W19 并完整读回。

    Args:
        held: 原 owner 持有的同库与 generation。
        connection: 原 owner 打开的已核 BEGIN IMMEDIATE。
        request: 完整首叶逻辑输入。
        writer: 此次真实已核 W19 前像。
        original: 通过同库独立 COMMIT 快照核验的原 NO_IO 前像。
        sample: 原 owner 当前已核验时钟。
    Returns:
        原 result bytes 和 A0 定位。根事务仍归 owner。
    Raises:
        _HostStoreOpenAppendError: 前像、DML、完整后像或物理文件失配。
        _HostStoreOpenAppendConnectionUnusableError: 不能证明失败原子撤销。
    """
    now = sample.utc_us
    if not cast(int, original.rows[1][_FIRST_SEND_ESCROW_UPDATED]) <= now < request.authority[8]:
        raise _HostStoreOpenAppendError()
    cursor = _runtime_slot_cursor_v1(connection)
    entry = _first_send_provider_entry_v1(request, now)
    rows = (original.rows[0], _first_send_escrow_after_v1(original.rows[1], now))
    leaf = _first_send_physical_leaf_v1(original.rows[1], entry)
    wire, result = _first_send_payload_v1(request, original.rows, rows, leaf, entry)
    append = _first_send_build_append_v1(writer, sample, wire, result)
    physical = HostStoreReceiptArchiveSerializerV1.project_physical_row(append.receipt)
    before, after = _open_append_writer_values(writer), _open_append_writer_values(append.after)
    run_id = request.authority[3]
    entered = False
    try:
        cursor.execute(f"SAVEPOINT {_OPEN_APPEND_SAVEPOINT}")
        entered = True
        if (
            _open_append_read_writer(cursor) != writer or _runtime_slot_read_rows_v1(cursor, run_id) != original.rows
            or _first_send_read_leaf_v1(cursor, run_id) is not None
        ):
            raise _HostStoreOpenAppendError()
        _open_append_execute_one(cursor, _FIRST_SEND_LEAF_INSERT, leaf)
        _open_append_execute_one(cursor, _FIRST_SEND_ESCROW_CAS, (_FIRST_SEND_STATE, 1, now) + original.rows[1])
        _open_append_execute_one(cursor, _OPEN_APPEND_RECEIPT_INSERT, physical)
        _open_append_execute_one(cursor, _OPEN_APPEND_WRITER_CAS, after + before)
        actual = replace(original, live=_runtime_slot_read_rows_v1(cursor, run_id))
        applied = _first_send_verify_applied_v1(request, actual, _first_send_read_leaf_v1(cursor, run_id), append.receipt)
        if _open_append_read_writer(cursor) != append.after:
            raise _HostStoreOpenAppendError()
        _open_append_read_receipt(cursor, append, physical)
        held.verify_connection(connection, "rw")
        cursor.execute(f"RELEASE {_OPEN_APPEND_SAVEPOINT}")
    except BaseException as error:
        if entered:
            _open_append_unwind(connection, cursor)
        elif not isinstance(error, sqlite3.Error) or not connection.in_transaction:
            raise _HostStoreOpenAppendConnectionUnusableError() from None
        if isinstance(error, (sqlite3.Error, HostStoreOperationReadError, HostStoreOperationReceiptSchemaError, ValueError)):
            raise _HostStoreOpenAppendError() from None
        raise
    if not connection.in_transaction:
        raise _HostStoreOpenAppendConnectionUnusableError()
    return applied


def _read_host_store_first_send_intent_v1(
    held: _FirstSendIntentFilesV1, connection: sqlite3.Connection, request: HostStoreFirstSendIntentRequestV1, *,
    prior: tuple[HostStoreReceiptArchiveSegmentV1, ...] = (),
) -> _HostStoreRuntimeSlotAppliedV1 | None:
    """在独立实际冷快照中读取稳定首叶结果，时钟过期仍可重放历史。

    Args:
        held: 此次同一真正持有的文件范围。
        connection: 此 scope 实际开启的 mode=ro 快照。
        request: 待读回的原精确首叶请求。
        prior: 原 owner 已核同库连续归档。
    Returns:
        原 Entry 及 A0 定位。精确 NO_IO 尚无首叶时返回 None。
    Raises:
        _HostStoreOpenAppendError: 文件、快照、前像或已提交结果失配。
    """
    try:
        held.verify_connection(connection, "ro")
        _ensure_read_snapshot(connection)
        cursor = _tuple_cursor(connection)
        _, result = _first_send_lookup_v1(connection, cursor, request, _open_append_read_writer(cursor), prior)
        held.verify_connection(connection, "ro")
        return result
    except _FIRST_SEND_BOUNDARY_ERRORS:
        raise _HostStoreOpenAppendError() from None


def _execute_host_store_first_send_intent_v1(
    held: _FirstSendIntentFilesV1, connection: sqlite3.Connection, request: HostStoreFirstSendIntentRequestV1,
    sample: HostStoreClockSampleV1, *, chain_boot_ids: frozenset[bytes],
    prior: tuple[HostStoreReceiptArchiveSegmentV1, ...] = (),
) -> _HostStoreRuntimeSlotAppliedV1:
    """先读取独立真实提交记录，再原子完成首次 SEND_INTENT。

    Args:
        held: 当前原 owner 持有的同源 scope。
        connection: 该原 owner 创建的同库唯一写根。
        request: 原完整首叶逻辑申请。
        sample: 首次写所用的原 owner 时钟。
        chain_boot_ids: 同 scope 的原已验证 boot 链集合。
        prior: 同 scope 的原已验证连续封档。
    Returns:
        可由原 owner 提交的结果或已验证的无写历史结果。
    Raises:
        _HostStoreOpenAppendError: 根、同库独立快照、前像或后像失配。
        _HostStoreOpenAppendConnectionUnusableError: 原保存点无法安全撤销。
    """
    try:
        held.verify_connection(connection, "rw")
        cursor = _runtime_slot_cursor_v1(connection)
        writer = _open_append_read_writer(cursor)
        original, replay = _first_send_lookup_v1(connection, cursor, request, writer, prior)
        with _open_host_store_first_send_intent_database_v1(held, mode="ro") as reader:
            held.verify_connection(reader, "ro")
            _ensure_read_snapshot(reader)
            read_cursor = _tuple_cursor(reader)
            read_writer = _open_append_read_writer(read_cursor)
            if read_writer != writer:
                raise _HostStoreOpenAppendError()
            cold_original, cold_replay = _first_send_lookup_v1(reader, read_cursor, request, read_writer, prior)
            if (cold_original, cold_replay) != (original, replay):
                raise _HostStoreOpenAppendError()
            if cold_replay is None:
                no_io = _read_host_store_runtime_slot_reserve_v1(reader, cold_original.request, prior=prior)
                if no_io is None or (
                    no_io.receipt_ordinal, bytes.fromhex(no_io.receipt_sha256),
                ) != (request.no_io_receipt_ordinal, request.no_io_receipt_sha256):
                    raise _HostStoreOpenAppendError()
            held.verify_connection(reader, "ro")
        held.verify_connection(connection, "rw")
        if replay is not None:
            return replay
        _check_host_store_writer_clock_v1(writer, sample, chain_boot_ids=chain_boot_ids)
        return _persist_host_store_first_send_intent_v1(held, connection, request, writer, original, sample)
    except (*_FIRST_SEND_BOUNDARY_ERRORS, HostStoreWriterClockError):
        raise _HostStoreOpenAppendError() from None


_FIRST_ADMIN_INIT_LOCK = ".dayu_init.lock"
_FIRST_ADMIN_COMMIT_UNKNOWN = "HOST_STORE_FIRST_ADMIN_COMMIT_UNKNOWN"
_FIRST_ADMIN_WAL_SIDECARS = ("-wal", "-shm")
_FIRST_ADMIN_ROLLBACK_JOURNAL = "-journal"


class _FirstAdminCommitUnknownError(RuntimeError):
    """SQLite COMMIT 没有可确认的返回，旧能力不得结算。"""


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class _FirstAdminOwnerInputsV1:
    """原父提供的维护及 PREPARED 事实，部署准入和源交接另由原父完成。"""

    workspace: Path
    maintenance: HostStoreMaintenanceScopeV1
    migration: LegacyMigrationReceiptScope
    backup_directory: Path
    ready: HostStoreCutoverOuterReadyV2


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class _FirstAdminHeldFilesV1:
    """原独占 init、代际围栏与数据库路径身份，仅供本次私有调用使用。"""

    inputs: _FirstAdminOwnerInputsV1
    db: _HeldMaintenanceScope
    fence: HostStoreSchemaGenerationFence
    workspace_fd: int
    init_fd: int
    backup_identity: tuple[int, int, int, int, int, int]
    backup_fd: int
    main: _Binding

    def recheck(self) -> None:
        """核对当前持锁 FD、原数据库和 C 目录仍对应相同物理对象。

        Returns:
            无。
        Raises:
            _CutoverAdminGuardError: 原锁或 C 目录身份漂移。
            OSError: 实际目录项或 FD 读回失败。
        """
        self.fence.recheck()
        self.db.revalidate()
        self.main.verify()
        _first_admin_check_init_lock_v1(self.inputs, self.workspace_fd, self.init_fd)
        _admin_require(
            self.backup_identity == _stat_identity(os.fstat(self.backup_fd))
            == _stat_identity(self.inputs.backup_directory.lstat())
        )


@dataclass(frozen=True, slots=True, repr=False)
class _AdminHeldExpectationV1:
    """原 owner 从固定 cutover 和阶段期限投影的文件检查事实。"""

    execution_id: bytes
    established_scope_sha256: bytes
    accepted_prepared_record_sha256: bytes
    post_bitmap: int
    post_manifest_sha256: bytes
    expires_monotonic_us: int


def _first_admin_check_init_lock_v1(inputs: _FirstAdminOwnerInputsV1, workspace_fd: int, fd: int) -> None:
    """核对已持有的原 workspace init 锁 FD 与迁移证据指向同一文件。

    Args:
        inputs: 当前父已保留的原维护范围。
        workspace_fd: 规范数据库祖先链中的 workspace 句柄。
        fd: 本协调器实际取得排他 flock 的原锁句柄。
    Returns:
        无。
    Raises:
        _CutoverAdminGuardError: 锁 inode、可写模式或所有者不符。
        OSError: 无法查验实际描述符或文件。
    """
    info = os.fstat(fd)
    _admin_require(
        stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and not info.st_mode & 0o022
        and (info.st_uid, info.st_gid) == (inputs.maintenance.expected_uid, inputs.maintenance.expected_gid)
        and (info.st_dev, info.st_ino) == (inputs.migration.lock_device, inputs.migration.lock_inode)
        and _stat_identity(info) == _stat_identity(os.stat(_FIRST_ADMIN_INIT_LOCK, dir_fd=workspace_fd, follow_symlinks=False))
    )


def _first_admin_match_outer_target_v1(
    inputs: _FirstAdminOwnerInputsV1, expected: _AdminHeldExpectationV1, workspace_fd: int,
) -> None:
    """将已有外层 request/PREPARED 谱系、静态 M 和实际文件身份逐值对应。

    Args:
        inputs: 同一父从原 outer reader 保留的上下文。
        expected: 此次已被冻结的外层和阶段事实。
        workspace_fd: 已持有实际 workspace。
    Returns:
        无。核验本地固定字段，不构成安装或启动准入。
    Raises:
        _CutoverAdminGuardError: 目标、执行身份、M 或持久准备失配。
    """
    request, scope = inputs.ready.request, inputs.maintenance
    target, accepted = request.target, request.accepted
    uid, gid = scope.expected_uid, scope.expected_gid
    manifest = StaticActivationRegistryV1(
        bytes.fromhex(accepted.static_schema_identity_sha256), bytes.fromhex(accepted.static_handler_identity_sha256),
        bytes.fromhex(accepted.static_deployment_identity_sha256), expected.post_bitmap,
    ).manifest_sha256
    _admin_require(
        request.outer_attempt_id == expected.execution_id
        and (sys.platform, target.os_family) in (("darwin", "MACOS"), ("linux", "LINUX"))
        and target.workspace_root == inputs.workspace
        and target.workspace_identity_sha256 == _directory_hash(inputs.workspace, os.fstat(workspace_fd), uid, gid)
        and target.db_path == scope.canonical_db_path
        and target.database_identity_sha256 == scope.database_observation_identity_sha256
        and target.parent_path == scope.canonical_parent_path
        and target.parent_identity_sha256 == scope.parent_identity_sha256
        and target.scope_sha256 == scope.scope_sha256
        and manifest == expected.post_manifest_sha256
    )


@contextmanager
def _hold_first_admin_files_v1(
    inputs: _FirstAdminOwnerInputsV1, binding: _CutoverAdminOrdinal1BindingV2 | _AdminHeldExpectationV1,
) -> Iterator[_FirstAdminHeldFilesV1]:
    """持有实际同源文件、原 init flock 和独占代际围栏，按逆序关闭。

    Args:
        inputs: 唯一父从已接受 PREPARED 范围取得的原事实。
        binding: 既有连接对原能力、请求和期待的确切本地绑定。
    Yields:
        受本函数生命周期控制的实际文件证据。
    Raises:
        _CutoverAdminGuardError: 范围、锁或来源漂移。
        OSError: 无法打开、加锁或读取相应文件。
    """
    _admin_require(
        type(inputs) is _FirstAdminOwnerInputsV1 and type(inputs.maintenance) is HostStoreMaintenanceScopeV1
        and type(inputs.ready) is HostStoreCutoverOuterReadyV2
        and type(inputs.migration) is LegacyMigrationReceiptScope
    )
    inputs.ready.__post_init__()
    expected = binding if isinstance(binding, _AdminHeldExpectationV1) else _AdminHeldExpectationV1(
        binding.record.cutover_execution_id, binding.expected.established_scope_sha256,
        binding.expected.accepted_prepared_record_sha256, binding.record.expected_post_transform_bitmap,
        binding.record.post_static_activation_sha256, binding.record.expires_monotonic_us,
    )
    scope = inputs.maintenance
    _admin_require(
        scope.canonical_db_path == build_host_store_default_path(inputs.workspace)
        and scope.scope_sha256 == expected.established_scope_sha256.hex()
        and inputs.ready.preparation.preparation_sha256 == expected.accepted_prepared_record_sha256.hex()
        and inputs.backup_directory.is_relative_to(inputs.workspace)
        and inputs.backup_directory != inputs.workspace
        and inputs.backup_directory.resolve(strict=True) == inputs.backup_directory
    )
    backup = inputs.backup_directory.lstat()
    _admin_require(
        stat.S_ISDIR(backup.st_mode) and not backup.st_mode & 0o022
        and (backup.st_uid, backup.st_gid, backup.st_dev) == (scope.expected_uid, scope.expected_gid, scope.parent_st_dev)
    )
    with _hold_maintenance_scope(str(scope.canonical_db_path), filesystem_limits=HOST_STORE_FILESYSTEM_LIMITS_V1) as db:
        _admin_require(db.scope == scope and db.leaf is not None)
        # 规范路径的末两级目录恒为 workspace 下的 .dayu/host。
        workspace_fd = db.parent_bindings[-2][0]
        _first_admin_match_outer_target_v1(inputs, expected, workspace_fd)
        fd = os.open(_FIRST_ADMIN_INIT_LOCK, os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=workspace_fd)
        try:
            _first_admin_check_init_lock_v1(inputs, workspace_fd, fd)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            deadline = expected.expires_monotonic_us * _NS_PER_US
            with acquire_host_store_schema_generation_fence(
                str(inputs.workspace), scope=scope, mode=HostStoreSchemaFenceMode.EXCLUSIVE, deadline_monotonic_ns=deadline,
            ) as fence:
                with ExitStack() as files:
                    main = _child_binding(
                        db.parent_fd, scope.leaf_name, scope.expected_uid, scope.expected_gid,
                        directory=False, private=True, create=False,
                    )
                    files.callback(os.close, main.fd)
                    backup_fd = os.open(inputs.backup_directory, os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY | os.O_CLOEXEC)
                    files.callback(os.close, backup_fd)
                    held = _FirstAdminHeldFilesV1(
                        inputs=inputs, db=db, fence=fence, workspace_fd=workspace_fd, init_fd=fd,
                        backup_identity=_stat_identity(backup), backup_fd=backup_fd, main=main,
                    )
                    held.recheck()
                    yield held
        finally:
            os.close(fd)


@dataclass(slots=True, repr=False)
class _FirstAdminSqliteSidecarsV1:
    """一条真实 SQLite 连接期间绑定的原 WAL/SHM 物理身份。"""

    held: _FirstAdminHeldFilesV1
    entries: dict[str, _Binding] = field(default_factory=dict)

    def recheck(self, *, observe_created: bool = False) -> None:
        """拒绝 rollback journal，只允许 owner 已开启 SQLite 后出现正常 sidecar。

        Args:
            observe_created: 原 SQLite 已建立首次快照，可绑定本事务由缺席变成的新文件。
        Returns:
            无。已存在文件仍持有其原 FD，后续不能替换或消失。
        Raises:
            _CutoverAdminGuardError: 出现未知 journal、sidecar 或 scope 漂移。
            HostStoreCutoverOuterErrorV2: 非私有单链接的 sidecar 或其身份发生变化。
        """
        self.held.recheck()
        db = self.held.db
        leaf = db.scope.leaf_name
        try:
            os.stat(leaf + _FIRST_ADMIN_ROLLBACK_JOURNAL, dir_fd=db.parent_fd, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise _CutoverAdminGuardError(_ADMIN_INVALID)
        for suffix in _FIRST_ADMIN_WAL_SIDECARS:
            name = leaf + suffix
            bound = self.entries.get(name)
            if bound is not None:
                bound.verify()
            elif observe_created:
                self.bind_if_present(name)
            else:
                try:
                    os.stat(name, dir_fd=db.parent_fd, follow_symlinks=False)
                except FileNotFoundError:
                    continue
                raise _CutoverAdminGuardError(_ADMIN_INVALID)

    def bind_if_present(self, name: str) -> None:
        """复用 L0 的严格 no-follow 定位并持有一个实际 sidecar。

        Args:
            name: 当前主 SQLite 文件的固定 WAL 或 SHM 名。
        Returns:
            无。缺席仍由后续 recheck 独立核实。
        Raises:
            HostStoreCutoverOuterErrorV2: 实际 FD/路径或文件安全形状不合。
        """
        db = self.held.db
        try:
            binding = _child_binding(
                db.parent_fd, name, db.scope.expected_uid, db.scope.expected_gid,
                directory=False, private=True, create=False,
            )
        except FileNotFoundError:
            return
        self.entries[name] = binding


@contextmanager
def _hold_first_admin_sidecars_v1(held: _FirstAdminHeldFilesV1) -> Iterator[_FirstAdminSqliteSidecarsV1]:
    """先验证实际 sidecar 再允许 SQLite 打开，且在 SQL 连接关闭后释放原 FD。

    Args:
        held: 本次真实维护文件与两个原锁。
    Yields:
        待纳入后续同根事务的 WAL/SHM 观察。
    Raises:
        _CutoverAdminGuardError: 未知日志或实际维护文件失配。
        HostStoreCutoverOuterErrorV2: sidecar 检查或关闭失败。
    """
    sidecars = _FirstAdminSqliteSidecarsV1(held)
    try:
        for suffix in _FIRST_ADMIN_WAL_SIDECARS:
            sidecars.bind_if_present(held.db.scope.leaf_name + suffix)
        sidecars.recheck()
        yield sidecars
    finally:
        _close_bindings(list(sidecars.entries.values()))


def _first_admin_business_roots_v1(roots: LegacyHostStoreContentRoots) -> tuple[bytes, bytes]:
    """按 B1a 唯一编解码从原 CURRENT_FIVE 计算 P 和 V3 逻辑投影 Q。

    Args:
        roots: 同一原写事务或真实 C 冷读得到的五表内容。
    Returns:
        原前驱 P 和重建后的 Q。
    Raises:
        _HostStoreOpenAppendError: 旧库不属于本切片支持的发源目录。
        HostStoreOperationReadError: 规范根形状有误。
    """
    if roots.catalog is not LegacyHostStoreCatalog.CURRENT_FIVE:
        raise _HostStoreOpenAppendError()
    tables = tuple(HostStoreFirstAdminTableFactV1(row.table, row.row_count, row.sha256) for row in roots.tables)
    return (
        host_store_first_admin_source_root_v1(HostStoreFirstAdminSourceFactsV1(roots.catalog_sha256, tables)),
        host_store_first_admin_post_business_root_v1(HostStoreFirstAdminPostBusinessFactsV1(bytes.fromhex(_V3_CATALOG_SHA256), tables)),
    )


def _first_admin_build_projection_v1(
    binding: _CutoverAdminOrdinal1BindingV2, roots: tuple[bytes, bytes], backup: LegacyHostStoreBackup,
    sample: HostStoreClockSampleV1,
) -> _HostStoreOpenAppendProjectionV1:
    """用已核的原事实构建 320 字节 B1a、103 字段 A0 和邻接 writer。

    Args:
        binding: 原连接持有的一次首办能力及规范请求。
        roots: 同一次五表原 P 与预期 Q。
        backup: 先于任何目标 DDL 持久化的已核 C。
        sample: 本次 owner 的实际时钟读数。
    Returns:
        供已有容量、物理写和回读共同使用的固定投影。
    Raises:
        _CutoverAdminGuardError: 能力与实际原前驱不符。
        HostStoreOperationReceiptSchemaError: 规范 A0 无法封存。
    """
    record, expected = binding.record, binding.expected
    pre, post = roots
    _admin_require(record.prior_receipt_ordinal == 0 and expected.original_predecessor_root == pre)
    before = WriterRecordV1(*_SEED)
    result = HostStoreAdminInitializedResultV1(
        record.cutover_execution_id, pre, post, record.post_static_activation_sha256,
        bytes.fromhex(backup.database_sha256), bytes.fromhex(backup.manifest_sha256),
        binding.record_sha256, record.nonce_sha256, expected.accepted_prepared_record_sha256,
    )
    result_raw = encode_host_store_admin_initialized_result_v1(result)
    epoch, segment, local = before.writer_epoch + 1, before.active_segment_id, before.active_segment_receipt_count + 1
    receipt = HostStoreReceiptArchiveSerializerV1.seal(HostStoreOperationReceiptBodyV1((
        epoch, segment, local, record.operation_id, _ADMIN_ORDINAL, _OPEN_APPEND_CLASS,
        record.canonical_request_sha256, binding.request_bytes, binding.semantic_key_sha256,
        before.writer_epoch, epoch, pre, post, _OPEN_APPEND_INITIALIZED, sha256(result_raw).digest(), result_raw,
        result.post_activation_manifest_sha256,
        *(None,) * (_ReceiptKey.PRIOR_BOOT_ID - _ReceiptKey.POST_ACTIVATION_MANIFEST_SHA256 - 1),
        before.boot_id, sample.boot_id, sample.utc_us, before.receipt_chain_head_sha256,
    )))
    return _HostStoreOpenAppendProjectionV1(
        before=before, after=_first_admin_writer_after_v1(receipt, sample.monotonic_us), receipt=receipt,
    )


def _first_admin_writer_after_v1(receipt: HostStoreOperationReceiptV1, monotonic_us: int) -> WriterRecordV1:
    """从原 A0 和已观测单调时钟复算首办后完整 writer。

    Args:
        receipt: 已经验证的首办 A0。
        monotonic_us: 原首办 writer 事务的单调时钟读数。
    Returns:
        完整十九列的预期状态。
    Raises:
        _HostStoreOpenAppendError: 事务摘要前像非法。
        HostStoreOperationReadError: writer 原合同失配。
    """
    body = receipt.body.fields
    digest = bytes.fromhex(receipt.receipt_sha256)
    return replace(
        WriterRecordV1(*_SEED), writer_epoch=cast(int, body[_ReceiptKey.POST_WRITER_EPOCH]),
        boot_id=cast(bytes, body[_ReceiptKey.POST_BOOT_ID]), last_committed_utc_us=cast(int, body[_ReceiptKey.COMMITTED_AT_UTC_US]),
        last_clock_monotonic_us=monotonic_us,
        last_transaction_sha256=_host_store_first_admin_transaction_sha256_v1(digest, monotonic_us),
        activation_manifest_sha256=cast(bytes, body[_ReceiptKey.POST_ACTIVATION_MANIFEST_SHA256]),
        defining_receipt_segment_id=cast(int, body[_ReceiptKey.SEGMENT_ID]), defining_receipt_ordinal=_ADMIN_ORDINAL,
        defining_receipt_sha256=digest, active_segment_receipt_count=_ADMIN_ORDINAL,
        active_segment_canonical_byte_count=len(HostStoreReceiptArchiveSerializerV1.encode_receipt(receipt)),
        active_segment_archive_index_byte_count=HostStoreReceiptArchiveSerializerV1.measure_index_bytes(receipt),
        receipt_chain_head_sha256=digest,
    )


def _first_admin_read_receipt_v1(cursor: sqlite3.Cursor, manifest: bytes) -> HostStoreOperationReceiptV1:
    """用唯一 A0 decoder 读取原固定 首办 ordinal/segment/local 的实际 106 列。

    Args:
        cursor: 同一实际物理根或独立冷快照的主游标。
        manifest: 当前父独立已核 M(0)。
    Returns:
        从物理列重新核对的原 A0。
    Raises:
        _HostStoreOpenAppendError: 首记录缺失或不唯一。
        HostStoreOperationReceiptSchemaError: 原 A0 或 M 失配。
    """
    key = (_ADMIN_ORDINAL,) * 3
    rows = cast(list[tuple[HostStoreReceiptScalarV1, ...]], cursor.execute(_OPEN_APPEND_RECEIPT_SELECT, key).fetchall())
    if len(rows) != 1:
        raise _HostStoreOpenAppendError()
    return HostStoreReceiptArchiveSerializerV1.read_physical_row(
        dict(zip(_RECEIPT_COLUMNS, rows[0], strict=True)), expected_post_activation_sha256=manifest.hex(),
    )


def _first_admin_physical_association_v1(
    cursor: sqlite3.Cursor, receipt: HostStoreOperationReceiptV1,
) -> tuple[_CutoverAdminOrdinal1CommitAssociationV2, bytes, HostStoreAdminInitializedResultV1]:
    """只从实际 writer/A0 和复算结果恢复首办关联，而不接受提案代替读回。

    Args:
        cursor: 当前已受 owner 控制的主库读快照。
        receipt: 已从同一个游标的 SQLite 快照核验的原 A0。
    Returns:
        实际提交关联、原结果字节和已验证的 B1a 结果。
    Raises:
        _HostStoreOpenAppendError: writer 或回执的物理身份不吻合。
    """
    writer = _open_append_read_writer(cursor)
    result = _open_append_first_admin_result(receipt)
    _open_append_prepare_projection(_HostStoreOpenAppendProjectionV1(
        before=WriterRecordV1(*_SEED), after=writer, receipt=receipt,
    ))
    fields = receipt.body.fields
    return _CutoverAdminOrdinal1CommitAssociationV2(
        capability_record_sha256=result.original_capability_record_sha256,
        semantic_key_sha256=cast(bytes, fields[_ReceiptKey.SEMANTIC_KEY_SHA256]),
        canonical_request_sha256=cast(bytes, fields[_ReceiptKey.REQUEST_SHA256]),
        canonical_result_sha256=cast(bytes, fields[_ReceiptKey.RESULT_SHA256]),
        post_transform_bitmap=writer.transform_bitmap, post_static_activation_sha256=writer.activation_manifest_sha256,
        defining_receipt_segment_id=cast(int, writer.defining_receipt_segment_id),
        defining_receipt_ordinal=cast(int, writer.defining_receipt_ordinal),
        defining_receipt_sha256=cast(bytes, writer.defining_receipt_sha256),
    ), cast(bytes, fields[_ReceiptKey.CANONICAL_RESULT_BYTES]), result


def _open_first_admin_database_v1(held: _FirstAdminHeldFilesV1, *, mode: Literal["ro", "rw"]) -> sqlite3.Connection:
    """为本次持锁物理读或写打开已存在的规范主库。

    Args:
        held: 当前实持同源 init 和 generation 锁。
        mode: 写根仅 rw，独立回读仅 ro。
    Returns:
        由直接调用者关闭、没有隐式 BEGIN 的实际连接。
    Raises:
        sqlite3.Error: 实际 SQLite 不能打开。
    """
    return sqlite3.connect(f"{held.db.scope.canonical_db_path.as_uri()}?mode={mode}", uri=True, timeout=0, isolation_level=None)


def _first_admin_commit_root_v1(
    held: _FirstAdminHeldFilesV1, state: _CutoverAdminOrdinal1ConnectionStateV2,
    binding: _CutoverAdminOrdinal1BindingV2, clock: HostStoreClockV1,
) -> None:
    """拥有唯一 SQLite 根，从原库预检到一次真实 COMMIT。

    Args:
        held: 原维护锁和数据库及 C 目录身份。
        state: 此次已 reserve 的父端私有能力状态。
        binding: 当前被 state 自身确认的同一能力。
        clock: owner 原时钟来源。
    Returns:
        无。实际 COMMIT 已返回，后置业务回读由新连接完成。
    Raises:
        _HostStoreOpenAppendError: 源、C、容量、收据或 CAS 不成立。
        _HostStoreOpenAppendConnectionUnusableError: 无法确认回滚，连接立即丢弃。
        _FirstAdminCommitUnknownError: COMMIT 未能确认，当前能力进入 UNKNOWN。
    """
    with _hold_first_admin_sidecars_v1(held) as sidecars:
        _admin_live_window(binding.record, clock.sample().monotonic_us)
        with closing(_open_first_admin_database_v1(held, mode="rw")) as connection:
            _first_admin_write_transaction_v1(connection, sidecars, state, binding, clock)


def _first_admin_write_transaction_v1(
    connection: sqlite3.Connection, sidecars: _FirstAdminSqliteSidecarsV1, state: _CutoverAdminOrdinal1ConnectionStateV2,
    binding: _CutoverAdminOrdinal1BindingV2, clock: HostStoreClockV1,
) -> None:
    """执行现有私有调用刚打开的真实连接，由外层确认丢弃或关闭。

    Args:
        connection: 同一原锁、原生 WAL/SHM 检查已包住的唯一 rw 连接。
        sidecars: 本次主库及原 sidecar 生命周期。
        state: 当前 reserve 成功的已准入本地状态。
        binding: 当前连接的原能力及规范请求。
        clock: 合法父端持有的实际时钟。
    Returns:
        无。原 COMMIT 已知成功才返回。
    Raises:
        _HostStoreOpenAppendError: 源或持久写入失配。
        _FirstAdminCommitUnknownError: 当前 COMMIT 无法确认。
    """
    held = sidecars.held
    if type(connection) is not sqlite3.Connection or connection.in_transaction:
        raise _HostStoreOpenAppendError()
    cursor = _tuple_cursor(connection)
    if _legacy_database_path(connection) != held.db.scope.canonical_db_path:
        raise _HostStoreOpenAppendError()
    cursor.execute("PRAGMA main.synchronous=FULL")
    cursor.execute("PRAGMA foreign_keys=ON")
    for statement, expected in (
        ("PRAGMA query_only", (0,)), ("PRAGMA main.journal_mode", ("wal",)),
        ("PRAGMA main.synchronous", (2,)), ("PRAGMA foreign_keys", (1,)),
    ):
        if cursor.execute(statement).fetchone() != expected:
            raise _HostStoreOpenAppendError()
    sidecars.recheck(observe_created=True)
    cursor.execute("BEGIN IMMEDIATE")
    try:
        sidecars.recheck(observe_created=True)
        roots = _first_admin_business_roots_v1(preflight_legacy_host_store(connection))
        _admin_require(roots[0] == binding.expected.original_predecessor_root)
        directory, migration = held.inputs.backup_directory, held.inputs.migration
        sidecars.recheck()
        _admin_live_window(binding.record, clock.sample().monotonic_us)
        backup = write_or_verify_legacy_host_store_backup(connection, directory, migration)
        sample = clock.sample()
        _admin_live_window(binding.record, sample.monotonic_us)
        projection = _first_admin_build_projection_v1(binding, roots, backup, sample)
        _project_first_admin_open_capacity_v1(projection, sample, prior=(), open_receipts=())
        sidecars.recheck()
        _admin_live_window(binding.record, clock.sample().monotonic_us)
        rebuilt = prepare_legacy_host_store_v3_upgrade(connection, directory, migration)
        verified, _ = _load_verified_preimage(connection, directory, migration)
        if rebuilt != backup or verified != backup:
            raise _HostStoreOpenAppendError()
        _persist_host_store_open_append_v1(connection, projection)
        receipt = _first_admin_read_receipt_v1(cursor, binding.record.post_static_activation_sha256)
        association, _, _ = _first_admin_physical_association_v1(cursor, receipt)
        sidecars.recheck()
        state.associate_commit(association, binding.connection, clock.sample().monotonic_us)
    except _HostStoreOpenAppendConnectionUnusableError:
        # 丢弃此连接，禁止再用其 SQL 或把不可确认的局部状态当成可提交。
        raise
    except BaseException:
        try:
            connection.rollback()
        except BaseException:
            raise _HostStoreOpenAppendConnectionUnusableError() from None
        raise

    try:
        connection.commit()
    except BaseException:
        state.mark_commit_unknown(binding.connection)
        raise _FirstAdminCommitUnknownError(_FIRST_ADMIN_COMMIT_UNKNOWN) from None
    sidecars.recheck()


def _first_admin_observe_committed_v1(
    held: _FirstAdminHeldFilesV1, binding: _CutoverAdminOrdinal1BindingV2,
) -> tuple[_CutoverAdminOrdinal1CommitAssociationV2, bytes]:
    """独立 query_only reopen 核对真实 C、原五表和原 SQLite writer/A0。

    Args:
        held: 当前实持原文件身份和两个排他锁。
        binding: 当前同一 cutover 的原父能力状态。
    Returns:
        原持久关联及 320 字节结果。
    Raises:
        _CutoverAdminGuardError: 持久结果与原 P/Q/C 或准备证据不符。
    """
    with _hold_first_admin_sidecars_v1(held) as sidecars:
        with closing(_open_first_admin_database_v1(held, mode="ro")) as connection:
            cursor = _tuple_cursor(connection)
            if _legacy_database_path(connection) != held.db.scope.canonical_db_path:
                raise _HostStoreOpenAppendError()
            cursor.execute("PRAGMA query_only=ON")
            cursor.execute("BEGIN")
            cursor.execute("PRAGMA main.user_version").fetchone()
            sidecars.recheck(observe_created=True)
            backup, facts = _observe_first_admin_legacy_projection_v1(
                connection, held.inputs.backup_directory, held.inputs.migration,
            )
            receipt = _first_admin_read_receipt_v1(cursor, binding.record.post_static_activation_sha256)
            association, raw, result = _first_admin_physical_association_v1(cursor, receipt)
            original_request = decode_host_store_admin_initialize_request_v1(
                cast(bytes, receipt.body.fields[_ReceiptKey.CANONICAL_REQUEST_BYTES]),
            )
            pre, post = _first_admin_business_roots_v1(facts)
            _admin_require(
                original_request.established_scope_sha256 == binding.expected.established_scope_sha256
                and result.original_predecessor_root == pre == binding.expected.original_predecessor_root
                and result.post_business_root == post
                and result.backup_database_sha256.hex() == backup.database_sha256
                and result.backup_manifest_sha256.hex() == backup.manifest_sha256,
                _ADMIN_SEQUENCE,
            )
            os.fsync(held.db.parent_fd)
            sidecars.recheck()
            return association, raw


def _execute_cutover_admin_ordinal1_initialize_v1(
    state: _CutoverAdminOrdinal1ConnectionStateV2, record: HostStoreAdminOneShotCapabilityV2,
    identity: _CutoverAdminConnectionIdentityV2, request_bytes: bytes, inputs: _FirstAdminOwnerInputsV1,
) -> bytes | Literal["IN_FLIGHT"]:
    """执行原父已准入的首次 ADMIN，只有独立物理回读后才能完成。

    Args:
        state: 原父从私有连接独立准入的本地状态。
        record: 同一状态原已接受的不可变首次能力。
        identity: 同一个已接受的私有连接实例。
        request_bytes: 从此连接收到的实际 130 字节正文。
        inputs: 现有父侧独立原维护与持久备份范围。
    Returns:
        已回读的原 B1a 结果，或同一在途请求的内部标签。
    Raises:
        _CutoverAdminGuardError: 顺序或同一原已接受业务能力失配。
        _HostStoreOpenAppendError: SQLite 写根或读回失败。
    """
    clock = HostStoreClockV1()
    binding = state._binding_for(identity)
    _admin_require(binding.record is record and record.prior_receipt_ordinal == 0)
    if state.reserve(record, identity, request_bytes, clock.sample().monotonic_us) == "IN_FLIGHT":
        return "IN_FLIGHT"
    try:
        with _hold_first_admin_files_v1(inputs, binding) as held:
            _first_admin_commit_root_v1(held, state, binding, clock)
            association, raw = _first_admin_observe_committed_v1(held, binding)
        state.complete_committed(association, raw, identity)
        return raw
    except BaseException as error:
        if state.phase == "UNKNOWN" and type(error) is not _FirstAdminCommitUnknownError:
            raise _FirstAdminCommitUnknownError(_FIRST_ADMIN_COMMIT_UNKNOWN) from None
        if state.phase == "IN_FLIGHT":
            state.invalidate()
        raise


def _read_cutover_admin_ordinal1_committed_v1(
    state: _CutoverAdminOrdinal1ConnectionStateV2, record: HostStoreAdminOneShotCapabilityV2,
    identity: _CutoverAdminConnectionIdentityV2, request_bytes: bytes, inputs: _FirstAdminOwnerInputsV1,
) -> bytes | Literal["IN_FLIGHT"]:
    """只读结算已知首办或鲜活 VERIFY 的 epoch1/bitmap0 原持久结果。

    Args:
        state: 原已知 COMMIT 的同一状态或新准入的 VERIFY 状态。
        record: 当前连接已接受的同一能力。
        identity: 当前已接受的连接实例。
        request_bytes: 从该私有连接接收的原 130 字节。
        inputs: 来自独立父的原持久 C、PREPARED 与维护范围。
    Returns:
        已读回原业务结果，或同一在途 VERIFY 的内部标签。
    Raises:
        _CutoverAdminGuardError: 未知旧能力、错身份或非 epoch1 的状态拒绝。
    """
    clock = HostStoreClockV1()
    binding = state._binding_for(identity)
    _admin_require(binding.record is record and type(request_bytes) is bytes and request_bytes == binding.request_bytes)
    known = record.prior_receipt_ordinal == 0
    if known:
        _admin_require(state.phase == "COMMIT_ASSOCIATED", _ADMIN_SEQUENCE)
    else:
        _admin_require(record.prior_receipt_ordinal == _ADMIN_ORDINAL and record.prior_transform_bitmap == 0)
        if state.reserve(record, identity, request_bytes, clock.sample().monotonic_us) == "IN_FLIGHT":
            return "IN_FLIGHT"
    try:
        with _hold_first_admin_files_v1(inputs, binding) as held:
            association, raw = _first_admin_observe_committed_v1(held, binding)
        if known:
            state.complete_committed(association, raw, identity)
        else:
            state.complete_verified_readback(_CutoverAdminOrdinal1AlreadyAppliedReadbackV2(
                code=_ADMIN_READBACK, current_capability_record_sha256=binding.record_sha256,
                current_request_sha256=record.canonical_request_sha256,
                current_defining_segment_id=association.defining_receipt_segment_id,
                current_defining_ordinal=association.defining_receipt_ordinal,
                current_defining_receipt_sha256=association.defining_receipt_sha256,
                current_defining_result_sha256=association.canonical_result_sha256,
                current_transform_bitmap=association.post_transform_bitmap,
                current_static_activation_sha256=association.post_static_activation_sha256,
                original_receipt_segment_id=association.defining_receipt_segment_id,
                original_receipt_ordinal=association.defining_receipt_ordinal,
                original_receipt_sha256=association.defining_receipt_sha256,
                original_result_sha256=association.canonical_result_sha256,
            ), raw, identity, clock.sample().monotonic_us)
        return raw
    except BaseException:
        if state.phase == "IN_FLIGHT":
            state.invalidate()
        raise


_ADMIN_PENDING_TABLE = "pending_conversation_turns"
_ADMIN_PENDING_COLUMNS = (
    "pending_turn_id", "session_id", "scene_name", "user_text", "source_run_id", "created_at", "updated_at",
    "resumable", "state", "resume_source_json", "resume_attempt_count", "last_resume_error_message",
    "pre_resume_state", "resume_lease_id", "metadata_json",
)
_ADMIN_PENDING_TEXT_INDEX = _ADMIN_PENDING_COLUMNS.index("resume_source_json")
_ADMIN_PENDING_SQL = (
    "SELECT " + ", ".join(_ADMIN_PENDING_COLUMNS) + " FROM main.pending_conversation_turns ORDER BY pending_turn_id COLLATE BINARY"
)
_ADMIN_PENDING_CAS_SQL = (
    "UPDATE main.pending_conversation_turns SET resume_source_json=? WHERE pending_turn_id COLLATE BINARY = ?"
    " AND resume_source_json COLLATE BINARY = ?"
)
_ADMIN_PENDING_ROOT_DOMAIN = b"DAYU_HOST_ADMIN_PENDING_ROWS_V1\0"
_ADMIN_PENDING_TX_DOMAIN = b"DAYU_HOST_ADMIN_PENDING_TRANSFORM_TRANSACTION_V1\0"
_ADMIN_LANE_OLD = "concurrency_lane"
_ADMIN_LANE_NEW = "business_concurrency_lane"
_ADMIN_OUTPUT_OLD = "max_output_tokens"
_ADMIN_COMMIT_UNKNOWN = "HOST_STORE_ADMIN_PENDING_COMMIT_UNKNOWN"
_AdminPendingRow = tuple[str | int | None, ...]
_AdminPendingRows = tuple[_AdminPendingRow, ...]


class _AdminPendingCommitUnknownError(RuntimeError):
    """原生 COMMIT 已尝试且当前连接不能独立结算。"""


def _admin_pending_json_v1(raw: str) -> dict[str, PendingTurnSnapshotValue]:
    """按原 preflight 模型读回完整非空 JSON 字典。

    Args:
        raw: 原 SQLite TEXT，不经过裁剪或重编码。
    Returns:
        重键、非有限数和无效 Unicode 均已被拒绝的字典。
    Raises:
        ValueError: 原文、限额或实际 JSON 不合。
        RecursionError: 输入不能通过严格解析。
    """
    if type(raw) is not str or not 0 < len(raw.encode("utf-8")) <= _DOCUMENT_BYTES:
        raise ValueError(_ADMIN_SEQUENCE)
    node: PendingTurnSnapshotValue = json.loads(raw, object_pairs_hook=_unique_json_object)
    if not isinstance(node, dict):
        raise ValueError(_ADMIN_SEQUENCE)
    # 检查转义还原后 Unicode 和有限数，包含未选中行。
    json.dumps(node, ensure_ascii=False, allow_nan=False).encode("utf-8")
    return node


def _admin_pending_mutate_v1(value: PendingTurnSnapshotValue, ordinal: _AdminTransformOrdinal) -> bool:
    """递归执行唯一已选的原业务转换，保留新键原值。

    Args:
        value: 已通过严格 JSON 检查的原树副本。
        ordinal: 固定 rewrite 或 strip 阶段。
    Returns:
        至少一个字典键改变时为真。
    Raises:
        RecursionError: 输入导致的不能完成的递归。
    """
    changed = False
    if isinstance(value, dict):
        if ordinal == 2 and _ADMIN_LANE_OLD in value:
            old = value.pop(_ADMIN_LANE_OLD)
            value.setdefault(_ADMIN_LANE_NEW, old)
            changed = True
        elif ordinal == 3 and _ADMIN_OUTPUT_OLD in value:
            del value[_ADMIN_OUTPUT_OLD]
            changed = True
        for member in value.values():
            if _admin_pending_mutate_v1(member, ordinal):
                changed = True
    elif isinstance(value, list):
        for member in value:
            if _admin_pending_mutate_v1(member, ordinal):
                changed = True
    return changed


def _admin_pending_matches_v1(
    source: PendingTurnSnapshotValue, actual: PendingTurnSnapshotValue, ordinal: _AdminTransformOrdinal,
) -> bool:
    """按原键关系独立验证输出，从不调用变换过程。

    Args:
        source: 独立解析的原输入树。
        actual: 待接受的严格输出树。
        ordinal: 已知且固定的业务转换。
    Returns:
        源与目标的每个递归映射均满足唯一规则时为真。
    Raises:
        RecursionError: 任一对象深度高于可无损验证范围。
    """
    if isinstance(source, dict):
        if not isinstance(actual, dict):
            return False
        old = _ADMIN_LANE_OLD if ordinal == 2 else _ADMIN_OUTPUT_OLD
        expected = source.keys() - {old}
        needs_new = ordinal == 2 and old in source and _ADMIN_LANE_NEW not in source
        if needs_new:
            expected.add(_ADMIN_LANE_NEW)
        if actual.keys() != expected:
            return False
        return all(
            _admin_pending_matches_v1(source[old if needs_new and key == _ADMIN_LANE_NEW else key], member, ordinal)
            for key, member in actual.items()
        )
    if isinstance(source, list):
        return isinstance(actual, list) and len(source) == len(actual) and all(
            _admin_pending_matches_v1(left, right, ordinal) for left, right in zip(source, actual, strict=True)
        )
    if type(source) is float and type(actual) is float:
        return pack(">d", source) == pack(">d", actual)
    return type(source) is type(actual) and source == actual


def _admin_pending_transform_json_v1(raw: str, ordinal: _AdminTransformOrdinal) -> str:
    """严格读回并在需要时输出原固定 JSON 规范文本。

    Args:
        raw: 原确切 SQLite TEXT。
        ordinal: 只允许第2或第3段。
    Returns:
        原未改 bytes 或经过独立确认的唯一新文本。
    Raises:
        _CutoverAdminGuardError: 输入或输出不能无损完成。
    """
    try:
        admin_transform_spec_v1(ordinal)
        if raw == "" and type(raw) is str:
            return raw
        candidate = _admin_pending_json_v1(raw)
        if not _admin_pending_mutate_v1(candidate, ordinal):
            return raw
        output = json.dumps(candidate, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        _admin_require(
            _admin_pending_matches_v1(_admin_pending_json_v1(raw), _admin_pending_json_v1(output), ordinal),
            _ADMIN_SEQUENCE,
        )
        return output
    except (ValueError, TypeError, RecursionError, OverflowError):
        raise _CutoverAdminGuardError(_ADMIN_SEQUENCE) from None


def _admin_pending_rows_v1(cursor: sqlite3.Cursor) -> _AdminPendingRows:
    """按实际 BINARY PK 读回 15 个原列及验证 SQLite 存储类型。

    Args:
        cursor: 当前主库或已核 C 的实际 SQLite 游标。
    Returns:
        完整原值；未改变成员也保留。
    Raises:
        _CutoverAdminGuardError: 行数、原列类型或实际次序不合。
        sqlite3.Error: 原表缺失或读取失败。
    """
    rows: list[_AdminPendingRow] = []
    previous: bytes | None = None
    for raw in cursor.execute(_ADMIN_PENDING_SQL):
        row = cast(_AdminPendingRow, raw)
        _admin_require(
            len(row) == len(_ADMIN_PENDING_COLUMNS)
            and all(type(row[key]) is str for key in (0, 1, 2, 3, 4, 5, 6, 8, 9, 14))
            and all(type(row[key]) is int for key in (7, 10))
            and all(row[key] is None or type(row[key]) is str for key in (11, 12, 13)),
            _ADMIN_SEQUENCE,
        )
        key = cast(str, row[0]).encode("utf-8")
        _admin_require(previous is None or previous < key, _ADMIN_SEQUENCE)
        rows.append(row)
        previous = key
    return tuple(rows)


def _admin_pending_rows_root_v1(rows: _AdminPendingRows) -> bytes:
    """散列完整原 pending 行流，保留成员长度与 BINARY 次序。

    Args:
        rows: 由实际列序与原存储类型组成的行。
    Returns:
        确定性业务根。
    Raises:
        ValueError: 原值不能表示为已定 CBOR。
    """
    digest = sha256(_ADMIN_PENDING_ROOT_DOMAIN + len(rows).to_bytes(8, "big"))
    for row in rows:
        fields = b"".join(
            _header(1, -1 - value) if type(value) is int and value < 0 else _obs_scalar(value) for value in row
        )
        member = b"\x82\x81" + _obs_scalar(row[0]) + _header(4, len(row)) + fields
        digest.update(len(member).to_bytes(8, "big"))
        digest.update(member)
    return digest.digest()


def _admin_pending_after_rows_v1(rows: _AdminPendingRows, ordinal: _AdminTransformOrdinal) -> _AdminPendingRows:
    """从同一现存原快照派生完整业务后像。

    Args:
        rows: 已严格读取原物理全列。
        ordinal: 此次原固定阶段。
    Returns:
        所有行的完整新像，只有 JSON 目标列可变。
    Raises:
        _CutoverAdminGuardError: 任一原 JSON 行或输出不成立。
    """
    target = _ADMIN_PENDING_TEXT_INDEX
    return tuple(
        (*row[:target], _admin_pending_transform_json_v1(cast(str, row[target]), ordinal), *row[target + 1:])
        for row in rows
    )


@dataclass(frozen=True, slots=True, repr=False)
class _AdminPendingPrefixV1:
    """同一物理快照的有限原阶段前缀及当前业务投影。"""

    writer: WriterRecordV1
    receipts: tuple[HostStoreOperationReceiptV1, ...]
    rows: _AdminPendingRows
    operation_count: int
    status_count: int

    @property
    def boot_ids(self) -> frozenset[bytes]:
        """读取从实际已核链得到的原启动身份。

        Returns:
            所有已提交阶段的 boot ID。
        Raises:
            无。
        """
        return frozenset(cast(bytes, item.body.fields[_ReceiptKey.POST_BOOT_ID]) for item in self.receipts)


def _admin_pending_manifest_v1(held: _FirstAdminHeldFilesV1, bitmap: int) -> bytes:
    """以原固定同 scope 静态三元组计算对应状态的 M。

    Args:
        held: 原 outer/PREPARED 持有范围。
        bitmap: 当前已验证或此阶段预期位图。
    Returns:
        原静态公式的结果。
    Raises:
        ValueError: 原静态材料或位图不合。
    """
    accepted = held.inputs.ready.request.accepted
    return StaticActivationRegistryV1(
        bytes.fromhex(accepted.static_schema_identity_sha256), bytes.fromhex(accepted.static_handler_identity_sha256),
        bytes.fromhex(accepted.static_deployment_identity_sha256), bitmap,
    ).manifest_sha256


def _admin_pending_backup_rows_v1(
    held: _FirstAdminHeldFilesV1, connection: sqlite3.Connection, cursor: sqlite3.Cursor,
) -> tuple[LegacyHostStoreBackup, LegacyHostStoreContentRoots, _AdminPendingRows]:
    """验证实际 C 文件和原其它四表，再读初始 15 列 pending 行。

    Args:
        held: 同 owner 原合法主库与 C 目录身份。
        connection: 当前实际目标 SQLite。
        cursor: 同一目标快照。
    Returns:
        原 C/清单、原五表根、原 pending 原始行。
    Raises:
        _CutoverAdminGuardError: 原 C 身份或不改写的原关系失配。
        sqlite3.Error: 实际 SQLite 读取失败。
        OSError: 原文件无法无跟随查验。
    """
    held.recheck()
    backup, legacy = _load_verified_preimage(connection, held.inputs.backup_directory, held.inputs.migration)
    scope = held.db.scope
    bindings: list[_Binding] = []
    try:
        for path, digest in (
            (backup.database_path, backup.database_sha256), (backup.manifest_path, backup.manifest_sha256),
        ):
            _admin_require(path.parent == held.inputs.backup_directory, _ADMIN_SEQUENCE)
            bound = _child_binding(
                held.backup_fd, path.name, scope.expected_uid, scope.expected_gid, directory=False, private=True, create=False,
            )
            bindings.append(bound)
            with os.fdopen(os.dup(bound.fd), "rb") as stream:
                _admin_require(file_digest(stream, "sha256").hexdigest() == digest, _ADMIN_SEQUENCE)
            bound.verify()
        with closing(sqlite3.connect(backup.database_path.as_uri() + "?mode=ro&immutable=1", uri=True)) as source:
            source.execute("PRAGMA query_only=ON")
            source.execute("BEGIN")
            _admin_require(_legacy_database_path(source) == backup.database_path, _ADMIN_SEQUENCE)
            old = _tuple_cursor(source)
            digest = bytes.fromhex(legacy.catalog_sha256)
            for (table, pk), expected in zip(_LEGACY_TABLES, legacy.table_roots, strict=True):
                columns = _table_columns(old, table)
                rebuilt = {column.name: column for column in _table_columns(cursor, table)}
                _admin_require(all(rebuilt.get(column.name) == column for column in columns), _ADMIN_SEQUENCE)
                if table != _ADMIN_PENDING_TABLE:
                    _admin_require(_table_content_root(
                        cursor, table, pk, digest, None, source_columns=columns,
                    ) == expected, _ADMIN_SEQUENCE)
                _verify_new_fields(cursor, table, table, columns)
            rows = _admin_pending_rows_v1(old)
        for bound, digest in zip(bindings, (backup.database_sha256, backup.manifest_sha256), strict=True):
            bound.verify()
            with os.fdopen(os.dup(bound.fd), "rb") as stream:
                # 重用的原 fd 经首次散列已前进。
                stream.seek(0)
                _admin_require(file_digest(stream, "sha256").hexdigest() == digest, _ADMIN_SEQUENCE)
            bound.verify()
        held.recheck()
    finally:
        _close_bindings(bindings)
    return backup, LegacyHostStoreContentRoots(LegacyHostStoreCatalog.CURRENT_FIVE, bytes.fromhex(legacy.catalog_sha256), legacy.table_roots), rows


def _admin_pending_receipt_result_v1(receipt: HostStoreOperationReceiptV1) -> bytes:
    """取得已验证 A0 保存的原本阶段结果。

    Args:
        receipt: 实际原 A0。
    Returns:
        持久结果原 bytes。
    Raises:
        无。A0 的固定类型已核。
    """
    return cast(bytes, receipt.body.fields[_ReceiptKey.CANONICAL_RESULT_BYTES])


def _admin_pending_request_v1(
    held: _FirstAdminHeldFilesV1, ordinal: _AdminTransformOrdinal, action: Literal[1, 2],
    defining: HostStoreOperationReceiptV1, pre_bitmap: int, prior_stage: bytes,
) -> _HostStoreAdminTransformRequestV1:
    """从原阶段顺序派生独立规范请求，不以线路请求为输入。

    Args:
        held: 此次原 scope/PREPARED。
        ordinal: 当前准确阶段。
        action: 实际待写或仅历史查证。
        defining: 此阶段验证的实际定义收据。
        pre_bitmap: 与定义收据相符的已核位图。
        prior_stage: 实际上一阶段提交或此连接只读结果。
    Returns:
        唯一精确阶段请求。
    Raises:
        ValueError: 作用域、阶段或位图不合。
    """
    post_bitmap = admin_transform_spec_v1(ordinal)[3] if action == _ADMIN_FIRST else pre_bitmap
    fields = defining.body.fields
    return _HostStoreAdminTransformRequestV1(
        held.inputs.ready.request.outer_attempt_id, ordinal, action, bytes.fromhex(held.db.scope.scope_sha256),
        bytes.fromhex(held.inputs.ready.preparation.preparation_sha256), sha256(prior_stage).digest(),
        cast(int, fields[_ReceiptKey.SEGMENT_ID]), cast(int, fields[_ReceiptKey.RECEIPT_ORDINAL]),
        bytes.fromhex(defining.receipt_sha256), pre_bitmap, post_bitmap,
        _admin_pending_manifest_v1(held, pre_bitmap), _admin_pending_manifest_v1(held, post_bitmap), prior_stage,
    )


def _admin_pending_readback_v1(
    request: _HostStoreAdminTransformRequestV1, capability_record_sha: bytes,
    original: HostStoreOperationReceiptV1,
) -> bytes:
    """独立编码此次 VERIFY 和真实旧 durable A0 的关联。

    Args:
        request: 此连接已批准的严格 VERIFY 请求。
        capability_record_sha: 本次而非历史原能力记录摘要。
        original: 实际验真的该阶段原物理提交。
    Returns:
        本连接的新 16 键历史查证报告。
    Raises:
        ValueError: 确切关联字段失配。
    """
    fields = original.body.fields
    return _encode_host_store_admin_transform_readback_v1(_HostStoreAdminTransformReadbackV1(
        request.execution_id, request.ordinal, capability_record_sha,
        sha256(_encode_host_store_admin_transform_request_v1(request)).digest(), request.prior_stage_result_sha256,
        cast(int, fields[_ReceiptKey.SEGMENT_ID]), cast(int, fields[_ReceiptKey.RECEIPT_ORDINAL]),
        bytes.fromhex(original.receipt_sha256), cast(bytes, fields[_ReceiptKey.RESULT_SHA256]),
        request.prior_defining_segment, request.prior_defining_ordinal, request.prior_defining_sha256,
        request.pre_bitmap, request.pre_manifest_sha256,
    ))


def _admin_pending_historical_prior_v1(
    held: _FirstAdminHeldFilesV1, ordinal: _AdminTransformOrdinal, prior: bytes,
    previous: tuple[HostStoreOperationReceiptV1, ...],
) -> None:
    """查证原 A0 中的历史 prior bytes，无新连接报告替代。

    Args:
        held: 当前原范围与已核静态材料。
        ordinal: 被查证的当前历史阶段。
        prior: 从该历史 A0 请求读出的旧连接结果。
        previous: 此阶段以前实际已核验 A0。
    Returns:
        无。
    Raises:
        _CutoverAdminGuardError: 字节、链或历史证明不符。
        ValueError: 深度历史报告格式不符。
    """
    original = previous[-1]
    if prior == _admin_pending_receipt_result_v1(original):
        return
    _admin_require(ordinal == 3 and len(previous) == 2, _ADMIN_SEQUENCE)
    history = _decode_host_store_admin_transform_readback_v1(prior)
    request = _admin_pending_request_v1(
        held, 2, _ADMIN_VERIFY, original, 1, _admin_pending_receipt_result_v1(previous[0]),
    )
    _admin_require(
        prior == _admin_pending_readback_v1(request, history.current_capability_record_sha256, original), _ADMIN_SEQUENCE,
    )


def _admin_pending_result_v1(
    request: _HostStoreAdminTransformRequestV1, before: _AdminPendingRows, after: _AdminPendingRows,
    capability_record_sha: bytes, nonce_sha: bytes, monotonic: int,
) -> _HostStoreAdminTransformResultV1:
    """按原前后像重建唯一持久业务结果。

    Args:
        request: 实际阶段请求。
        before: 真实完整原行。
        after: 单一业务规则后的全列。
        capability_record_sha: 原现场完整签发记录摘要。
        nonce_sha: 该原记录的 nonce 摘要。
        monotonic: 原 owner 实际单调微秒。
    Returns:
        唯一完整 durable result。
    Raises:
        ValueError: 全列成员数或字节无法规范化。
    """
    changed = sum(left != right for left, right in zip(before, after, strict=True))
    return _HostStoreAdminTransformResultV1(
        _ADMIN_TRANSFORM_APPLIED if changed else _ADMIN_TRANSFORM_NOOP, request.execution_id, request.ordinal,
        admin_transform_spec_v1(request.ordinal)[0], request.prior_stage_result_sha256, request.prior_defining_segment,
        request.prior_defining_ordinal, request.prior_defining_sha256, request.pre_bitmap, request.post_bitmap,
        request.pre_manifest_sha256, request.post_manifest_sha256, _admin_pending_rows_root_v1(before),
        _admin_pending_rows_root_v1(after), changed, capability_record_sha, nonce_sha,
        sha256(_encode_host_store_admin_transform_request_v1(request)).digest(), monotonic, request.prepared_sha256,
    )


def _admin_pending_body_v1(
    request: _HostStoreAdminTransformRequestV1, result: _HostStoreAdminTransformResultV1,
    previous: HostStoreOperationReceiptV1, sample: HostStoreClockSampleV1,
) -> HostStoreOperationReceiptBodyV1:
    """生成原普通 ADMIN transform A0 的唯一确切 Body。

    Args:
        request: 已核业务逻辑请求。
        result: 已核物理前后像和原能力结果。
        previous: 实际确定前驱 A0。
        sample: 此次原 owner UTC/boot/monotonic。
    Returns:
        原 A0 serializer 可封存的业务 Body。
    Raises:
        ValueError: 原结果字节无法规范化。
    """
    prior = previous.body.fields
    ordinal = request.ordinal
    result_bytes = _encode_host_store_admin_transform_result_v1(result)
    return HostStoreOperationReceiptBodyV1((
        ordinal, 1, ordinal, result.transform_id, 1, "ADMIN",
        result.request_sha256, _encode_host_store_admin_transform_request_v1(request),
        _admin_semantic_values_v2(
            request.execution_id, ordinal, result.capability_record_sha256, result.nonce_sha256,
            result.transform_id, result.request_sha256,
        ),
        ordinal - 1, ordinal, result.pre_root_sha256, result.post_root_sha256,
        result.result_code, sha256(result_bytes).digest(), result_bytes, request.post_manifest_sha256,
        result.transform_id, 1, request.pre_bitmap, request.post_bitmap,
        *(None,) * (_ReceiptKey.PRIOR_BOOT_ID - _ReceiptKey.TRANSFORM_BITMAP_AFTER - 1),
        prior[_ReceiptKey.POST_BOOT_ID], sample.boot_id, sample.utc_us, bytes.fromhex(previous.receipt_sha256),
    ))


def _admin_pending_after_writer_v1(
    before: WriterRecordV1, receipt: HostStoreOperationReceiptV1, result: _HostStoreAdminTransformResultV1,
) -> WriterRecordV1:
    """派生唯一相邻 W19 后像，对应实际封存 A0 和位图 M。

    Args:
        before: 原 W19 或历史已核前段 W19。
        receipt: 原 serializer 封存的此次 A0。
        result: 此次实际原持久结果和单调时钟。
    Returns:
        完整后像。
    Raises:
        HostStoreOperationReadError: 原 W19 形状不合。
    """
    fields = receipt.body.fields
    digest = bytes.fromhex(receipt.receipt_sha256)
    ordinal = result.ordinal
    return replace(
        before, writer_epoch=ordinal, boot_id=cast(bytes, fields[_ReceiptKey.POST_BOOT_ID]),
        last_committed_utc_us=cast(int, fields[_ReceiptKey.COMMITTED_AT_UTC_US]),
        last_clock_monotonic_us=result.owner_monotonic_us,
        last_transaction_sha256=_admin_digest(
            _ADMIN_PENDING_TX_DOMAIN, _run_map((1, ordinal, digest, result.owner_monotonic_us)),
        ),
        activation_manifest_sha256=result.post_manifest_sha256, transform_bitmap=result.post_bitmap,
        defining_receipt_segment_id=1, defining_receipt_ordinal=ordinal, defining_receipt_sha256=digest,
        active_segment_receipt_count=ordinal,
        active_segment_canonical_byte_count=(
            before.active_segment_canonical_byte_count + len(HostStoreReceiptArchiveSerializerV1.encode_receipt(receipt))
        ),
        active_segment_archive_index_byte_count=(
            before.active_segment_archive_index_byte_count + HostStoreReceiptArchiveSerializerV1.measure_index_bytes(receipt)
        ),
        receipt_chain_head_sha256=digest,
    )


def _admin_pending_verify_transform_v1(
    held: _FirstAdminHeldFilesV1, ordinal: _AdminTransformOrdinal, receipt: HostStoreOperationReceiptV1,
    previous: tuple[HostStoreOperationReceiptV1, ...], rows: _AdminPendingRows,
) -> tuple[_HostStoreAdminTransformResultV1, _AdminPendingRows]:
    """从实物 C 逐段重放原确定性业务并匹配完整原 A0。

    Args:
        held: 同一实际原 scope。
        ordinal: 当前应见的历史提交序号。
        receipt: 此序号的实际物理 A0。
        previous: 此前从同一库读回并已核的 A0。
        rows: 原 C 经过此前阶段后的完整期望行。
    Returns:
        精确历史持久结果及此阶段后的全列。
    Raises:
        _CutoverAdminGuardError: 历史 A0、语义键、原 C 或后像不合。
        ValueError: 原请求、报告或实际结果字节不合。
    """
    fields = receipt.body.fields
    request = _decode_host_store_admin_transform_request_v1(cast(bytes, fields[_ReceiptKey.CANONICAL_REQUEST_BYTES]))
    _admin_pending_historical_prior_v1(held, ordinal, request.prior_stage_bytes, previous)
    expected = _admin_pending_request_v1(
        held, ordinal, _ADMIN_FIRST, previous[-1], admin_transform_spec_v1(ordinal)[2], request.prior_stage_bytes,
    )
    _admin_require(request == expected, _ADMIN_SEQUENCE)
    current = _decode_host_store_admin_transform_result_v1(_admin_pending_receipt_result_v1(receipt))
    after = _admin_pending_after_rows_v1(rows, ordinal)
    expected_result = _admin_pending_result_v1(
        expected, rows, after, current.capability_record_sha256, current.nonce_sha256, current.owner_monotonic_us,
    )
    sample = HostStoreClockSampleV1(
        cast(bytes, fields[_ReceiptKey.POST_BOOT_ID]), cast(int, fields[_ReceiptKey.COMMITTED_AT_UTC_US]),
        current.owner_monotonic_us,
    )
    _admin_require(
        current == expected_result and receipt == HostStoreReceiptArchiveSerializerV1.seal(
            _admin_pending_body_v1(expected, expected_result, previous[-1], sample),
        ),
        _ADMIN_SEQUENCE,
    )
    return current, after


def _admin_pending_prefix_v1(
    held: _FirstAdminHeldFilesV1, connection: sqlite3.Connection, source_root: bytes,
) -> _AdminPendingPrefixV1:
    """在原物理主库快照独立验证只含三段 ADMIN 的 OPEN 前缀。

    Args:
        held: 同源 owner 持有的原主库、围栏及 C 目录。
        connection: 当前实际读或写事务。
        source_root: 原正式准备绑定的 P。
    Returns:
        已核 W19、完整实际 A0、真实当前业务与实际档索引计数。
    Raises:
        _CutoverAdminGuardError: 真实六类锚、前缀、当前行或静态 M 不符。
        sqlite3.Error: 实际读取发生失败。
    """
    cursor = _tuple_cursor(connection)
    verify_host_store_v3_catalog(connection)
    _admin_require(
        connection.in_transaction and _legacy_database_path(connection) == held.db.scope.canonical_db_path
        and cursor.execute("PRAGMA main.encoding").fetchone() == ("UTF-8",)
        and cursor.execute("PRAGMA main.foreign_key_check").fetchone() is None
        and cursor.execute("PRAGMA main.integrity_check").fetchall() == [("ok",)]
        and cursor.execute(_FIRST_ADMIN_NONEMPTY_SQL).fetchone() is None,
        _ADMIN_SEQUENCE,
    )
    writer = _open_append_read_writer(cursor)
    _admin_require(
        _in_range(writer.writer_epoch, 1, 3) and writer.active_segment_receipt_count == writer.writer_epoch
        and writer.active_segment_id == writer.active_segment_first_receipt_ordinal == 1
        and writer.receipt_archive_root_sha256 == _ADMIN_ZERO_SHA and writer.receipt_rotation_state == _OPEN_APPEND_OPEN,
        _ADMIN_SEQUENCE,
    )
    archive = _open_append_live_archive_v1(cursor, writer, ())
    raw = cursor.execute(_ROTATION_LIVE_SQL, (4,)).fetchall()
    _admin_require(len(raw) == writer.writer_epoch, _ADMIN_SEQUENCE)
    receipts = tuple(_runtime_slot_read_receipt_v1(cursor, member, archive) for member in raw)
    for local, receipt in enumerate(receipts, 1):
        archive.append(receipt, local=local, wrapper_size=len(HostStoreReceiptArchiveSerializerV1.encode_receipt(receipt)))
    _admin_require(
        archive.wrapper_bytes == writer.active_segment_canonical_byte_count
        and archive.index_bytes == writer.active_segment_archive_index_byte_count
        and archive.head.receipt_hash == writer.receipt_chain_head_sha256,
        _ADMIN_SEQUENCE,
    )
    HostStoreReceiptArchiveSerializerV1.verify_writer_boot_lineage(
        replace(
            _first_segment_archive_state(writer), operation_member_count=len(archive.groups[1]),
            status_member_count=len(archive.groups[2]),
        ),
        prior=(), open_receipts=receipts, writer_last_committed_utc_us=writer.last_committed_utc_us,
    )
    backup, roots, rows = _admin_pending_backup_rows_v1(held, connection, cursor)
    init = receipts[0]
    initial = _open_append_first_admin_result(init)
    initial_request = decode_host_store_admin_initialize_request_v1(
        cast(bytes, init.body.fields[_ReceiptKey.CANONICAL_REQUEST_BYTES]),
    )
    pre, post = _first_admin_business_roots_v1(roots)
    _admin_require(
        initial.original_predecessor_root == source_root == pre and initial.post_business_root == post
        and initial.cutover_execution_id == held.inputs.ready.request.outer_attempt_id
        and initial_request.established_scope_sha256.hex() == held.db.scope.scope_sha256
        and initial.prepared_record_sha256.hex() == held.inputs.ready.preparation.preparation_sha256
        and initial.backup_database_sha256.hex() == backup.database_sha256
        and initial.backup_manifest_sha256.hex() == backup.manifest_sha256
        and initial.post_activation_manifest_sha256 == _admin_pending_manifest_v1(held, 0),
        _ADMIN_SEQUENCE,
    )
    # INIT 的单调坐标只在原持久 W19 中出现，后续阶段自己的坐标保存在原 durable body。
    expected = _first_admin_writer_after_v1(init, writer.last_clock_monotonic_us if len(receipts) == 1 else 0)
    for index, receipt in enumerate(receipts[1:], 1):
        result, rows = _admin_pending_verify_transform_v1(held, cast(_AdminTransformOrdinal, index + 1), receipt, receipts[:index], rows)
        if index > 1 and expected.boot_id == receipt.body.fields[_ReceiptKey.POST_BOOT_ID]:
            _admin_require(result.owner_monotonic_us >= expected.last_clock_monotonic_us, _ADMIN_SEQUENCE)
        expected = _admin_pending_after_writer_v1(expected, receipt, result)
    _admin_require(
        writer == expected and _admin_pending_rows_v1(cursor) == rows,
        _ADMIN_SEQUENCE,
    )
    held.recheck()
    return _AdminPendingPrefixV1(writer, receipts, rows, len(archive.groups[1]), len(archive.groups[2]))


def _admin_pending_measure_append_v1(
    prefix: _AdminPendingPrefixV1, projection: _HostStoreOpenAppendProjectionV1, sample: HostStoreClockSampleV1,
) -> None:
    """按实际原 index members 验证候选及真实下一 PREPARE 保留。

    Args:
        prefix: 此快照已核真实首段及实测索引计数。
        projection: 正在准备同一物理 append。
        sample: 本阶段原 owner 时钟。
    Returns:
        无。追加一条及后续保留均可容纳时返回。
    Raises:
        HostStoreReceiptArchiveError: 原活段或容量不合。
        _CutoverAdminGuardError: 实际容纳不足。
    """
    before, after = prefix.writer, projection.after
    members = HostStoreReceiptArchiveSerializerV1.index_members(projection.receipt)
    state = replace(
        _first_segment_archive_state(before), operation_member_count=prefix.operation_count, status_member_count=prefix.status_count,
    )
    prepare_before = _seal_active_rotation_prepare_v1(
        before, operation_member_count=prefix.operation_count, status_member_count=prefix.status_count,
        sample=sample, chain_boot_ids=prefix.boot_ids,
    )
    prepare_after = _seal_active_rotation_prepare_v1(
        after, operation_member_count=prefix.operation_count + int(members.operation is not None),
        status_member_count=prefix.status_count + int(members.status is not None),
        sample=sample, chain_boot_ids=prefix.boot_ids | {sample.boot_id},
    )
    measured = HostStoreReceiptArchiveSerializerV1.project_verified_writer_open_capacity(
        state, (HostStoreReceiptArchiveCandidateV1(receipt=projection.receipt),), (prepare_before, prepare_after),
        prior=(), open_receipts=prefix.receipts, writer_last_committed_utc_us=before.last_committed_utc_us,
    )
    _admin_require(measured.capacity.actual_max_fit == 1, _ADMIN_SEQUENCE)


def _admin_pending_observe_v1(
    held: _FirstAdminHeldFilesV1, source_root: bytes, *, allow_legacy: bool = False,
) -> _AdminPendingPrefixV1 | None:
    """从独立的只读物理连接核真实 C、链和持久业务。

    Args:
        held: 同原父持证范围。
        source_root: 原冻结源 P。
        allow_legacy: 唯一阶段1读取许可，可核尚未初始化的完整原五表。
    Returns:
        已持久前缀，或只在获准时已核 pristine 源 None。
    Raises:
        _CutoverAdminGuardError: 原物理状态、源或链与阶段不符。
        sqlite3.Error: 实际只读操作失败。
    """
    with _hold_first_admin_sidecars_v1(held) as sidecars:
        with closing(_open_first_admin_database_v1(held, mode="ro")) as connection:
            cursor = _tuple_cursor(connection)
            cursor.execute("PRAGMA query_only=ON")
            cursor.execute("BEGIN")
            version = cursor.execute("PRAGMA main.user_version").fetchone()
            sidecars.recheck(observe_created=True)
            _ensure_read_snapshot(connection)
            _admin_require(_legacy_database_path(connection) == held.db.scope.canonical_db_path, _ADMIN_SEQUENCE)
            if version != (HOST_STORE_USER_VERSION,) and allow_legacy:
                _admin_require(
                    _first_admin_business_roots_v1(preflight_legacy_host_store(connection))[0] == source_root,
                    _ADMIN_SEQUENCE,
                )
                result = None
            else:
                result = _admin_pending_prefix_v1(held, connection, source_root)
                os.fsync(held.db.parent_fd)
            sidecars.recheck()
            return result


@dataclass(frozen=True, slots=True, repr=False)
class _AdminPendingIssuedV1:
    """同 private connection 唯一尚未结算的父端签发。"""

    record: HostStoreAdminOneShotCapabilityV2
    request_bytes: bytes
    before: _AdminPendingPrefixV1 | None


@dataclass(frozen=True, slots=True, repr=False)
class _AdminPendingSettledV1:
    """同连接已核原字节与早先精确请求关联。"""

    record: HostStoreAdminOneShotCapabilityV2
    request_bytes: bytes
    result_bytes: bytes


class _CutoverAdminPendingExecutionV2:
    """持有原已准入私有连接与单一现场阶段状态的父端组件。"""

    __slots__ = (
        "_inputs", "_source_root", "_identity", "_connection_id", "_unit_build", "_generation",
        "_first", "_clock", "_boot", "_issued", "_done", "_phase", "_association", "_owner_thread",
    )

    def __init__(
        self, inputs: _FirstAdminOwnerInputsV1, source_root: bytes, identity: _CutoverAdminConnectionIdentityV2, *,
        connection_id: bytes, endpoint_generation: int, unit_build_sha256: bytes,
    ) -> None:
        """绑定同一原父提供的已接受 cutover 和连接事实。

        Args:
            inputs: 已接受原 scope、PREPARED 和原持久备份范围。
            source_root: 原可信根已冻结的 legacy P。
            identity: 原私有连接被接受后保持的身份对象。
            connection_id: 该连接的原 server ID。
            endpoint_generation: 实际原 endpoint generation。
            unit_build_sha256: 已审核的原 peer build 摘要。
        Returns:
            无。组件本身没有外部准入或派发能力。
        Raises:
            _CutoverAdminGuardError: 原绑定形状不正确。
            HostStoreWriterClockError: 原 owner 时钟不能取得。
        """
        _admin_require(
            type(inputs) is _FirstAdminOwnerInputsV1 and type(identity) is _CutoverAdminConnectionIdentityV2
            and _admin_nonzero_sha(source_root) and _admin_nonzero_sha(unit_build_sha256)
            and _is_bytes(connection_id, 16) and connection_id != _ADMIN_ZERO_ID
            and _in_range(endpoint_generation, 1, _I64_MAX)
        )
        self._inputs = inputs
        self._source_root = source_root
        self._identity = identity
        self._connection_id = connection_id
        self._unit_build = unit_build_sha256
        self._generation = endpoint_generation
        self._owner_thread = get_ident()
        self._first = _CutoverAdminOrdinal1ConnectionStateV2()
        self._clock = HostStoreClockV1()
        self._boot = self._clock.sample().boot_id
        self._issued: _AdminPendingIssuedV1 | None = None
        self._done: list[_AdminPendingSettledV1] = []
        self._phase: _AdminPhase = "AWAITING"
        self._association: _HostStoreOpenAppendProjectionV1 | None = None

    def __reduce_ex__(self, protocol: SupportsIndex) -> NoReturn:
        """禁止连接内存状态复制或持久到其它 owner。

        Args:
            protocol: 不支持的复制协议号。
        Returns:
            无。
        Raises:
            _CutoverAdminGuardError: 请求导出现场状态。
        """
        raise _CutoverAdminGuardError(_ADMIN_SEQUENCE)

    @property
    def phase(self) -> _AdminPhase:
        """读取唯一阶段在当前连接的状态。

        Returns:
            当前阶段或确认未知的固定标签。
        Raises:
            无。
        """
        return self._phase

    def _sample(self) -> HostStoreClockSampleV1:
        """读取同一父内部时钟，拒绝现场 boot 身份变化。

        Returns:
            原配对 UTC 和 monotonic。
        Raises:
            _CutoverAdminGuardError: 同一连接的时钟代不符。
        """
        sample = self._clock.sample()
        _admin_require(sample.boot_id == self._boot, _ADMIN_SEQUENCE)
        return sample

    def _held_expectation(self, bitmap: int, manifest: bytes, expires: int) -> _AdminHeldExpectationV1:
        """形成此父独有的文件核验期待。

        Args:
            bitmap: 本阶段的 M 状态。
            manifest: 从原三份静态摘要导出的 M。
            expires: 当前原单调期限。
        Returns:
            已冻结 scope/prepare 与窗口共同投影。
        Raises:
            ValueError: 原输入摘要无法解释。
        """
        return _AdminHeldExpectationV1(
            self._inputs.ready.request.outer_attempt_id, bytes.fromhex(self._inputs.maintenance.scope_sha256),
            bytes.fromhex(self._inputs.ready.preparation.preparation_sha256), bitmap, manifest, expires,
        )

    def _record(
        self, ordinal: Literal[1, 2, 3], raw: bytes, previous_result_sha: bytes, prior_ordinal: int,
        prior_sha: bytes, before: int, after: int, pre_manifest: bytes, post_manifest: bytes, now: int,
    ) -> HostStoreAdminOneShotCapabilityV2:
        """由唯一原父现场生成随机 capability ID 与 nonce 的不可变记录。

        Args:
            ordinal: 本连接下一阶段号。
            raw: 独立实际请求。
            previous_result_sha: 已核前一阶段结果摘要。
            prior_ordinal: 当前实际 defining 序号。
            prior_sha: 当前实际 defining SHA。
            before: 真实位图前值。
            after: 预期位图后值。
            pre_manifest: 真实 M 前值。
            post_manifest: 预期 M 后值。
            now: 当前 owner 单调微秒。
        Returns:
            完整自排除 SHA 已验证的原记录。
        Raises:
            _CutoverAdminGuardError: 请求、摘要或窗口不合法。
        """
        operation: Literal["ADMIN_INITIALIZE_OR_VERIFY_V3"] | _AdminTransformOperation
        purpose: Literal["HOST_STORE_INITIALIZE"] | _AdminTransformPurpose
        capability: Literal["ADMIN_INITIALIZE", "ADMIN_TRANSFORM"]
        if ordinal == 1:
            operation, purpose, capability = _ADMIN_OPERATION, _ADMIN_PURPOSE, _ADMIN_CAPABILITY
        else:
            operation, purpose, _, _ = admin_transform_spec_v1(ordinal)
            capability = _ADMIN_TRANSFORM_CAPABILITY
        record = HostStoreAdminOneShotCapabilityV2(
            schema=_ADMIN_SCHEMA, cutover_execution_id=self._inputs.ready.request.outer_attempt_id,
            broker_boot_id=self._boot, endpoint_generation=self._generation, connection_id=self._connection_id,
            authenticated_peer_class=_ADMIN_PEER, unit_label=_ADMIN_UNIT, unit_build_sha256=self._unit_build,
            admin_sequence_ordinal=ordinal, operation_id=operation, purpose_code=purpose, capability_code=capability,
            prior_stage_result_sha256=previous_result_sha, prior_receipt_ordinal=prior_ordinal,
            prior_receipt_sha256=prior_sha, prior_transform_bitmap=before, expected_post_transform_bitmap=after,
            pre_static_activation_sha256=pre_manifest, post_static_activation_sha256=post_manifest,
            canonical_request_sha256=sha256(raw).digest(), capability_id=os.urandom(16), capability_sha256=_ADMIN_ZERO_SHA,
            nonce_sha256=sha256(os.urandom(32)).digest(), issued_monotonic_us=now,
            expires_monotonic_us=now + _ADMIN_WINDOW_CAP_US, consumed=False,
        )
        return replace(record, capability_sha256=_admin_digest(_ADMIN_BODY_DOMAIN, _encode_host_store_admin_capability_body_v2(record)))

    def issue(
        self, ordinal: Literal[1, 2, 3], identity: _CutoverAdminConnectionIdentityV2,
    ) -> tuple[HostStoreAdminOneShotCapabilityV2, bytes]:
        """核同一阵营的实际文件，然后独立制备唯一下一阶段能力和期待 wire。

        Args:
            ordinal: 已完成前缀之后的唯一下一阶段。
            identity: 原父实际持有的同一连接对象。
        Returns:
            本地 capability 和独立规范期待请求。
        Raises:
            _CutoverAdminGuardError: 窗口、顺序、作用域或同源证据不符。
        """
        _admin_require(
            get_ident() == self._owner_thread and identity is self._identity
            and self._phase in ("AWAITING", "SETTLED") and self._issued is None
            and _in_range(ordinal, 1, 3) and ordinal == len(self._done) + 1,
            _ADMIN_SEQUENCE,
        )
        accepted = self._inputs.ready.request.accepted
        manifest0 = StaticActivationRegistryV1(
            bytes.fromhex(accepted.static_schema_identity_sha256), bytes.fromhex(accepted.static_handler_identity_sha256),
            bytes.fromhex(accepted.static_deployment_identity_sha256), 0,
        ).manifest_sha256
        expiry = self._sample().monotonic_us + _ADMIN_WINDOW_CAP_US
        with _hold_first_admin_files_v1(self._inputs, self._held_expectation(0, manifest0, expiry)) as held:
            prefix = _admin_pending_observe_v1(held, self._source_root, allow_legacy=ordinal == 1)
            if ordinal == 1:
                raw = encode_host_store_admin_initialize_request_v1(HostStoreAdminInitializeRequestV1(
                    self._inputs.ready.request.outer_attempt_id, _ADMIN_FIRST if prefix is None else _ADMIN_VERIFY,
                    bytes.fromhex(held.db.scope.scope_sha256),
                    bytes.fromhex(held.inputs.ready.preparation.preparation_sha256), self._source_root,
                ))
                previous_result_sha = _ADMIN_ZERO_SHA if prefix is None else sha256(
                    _admin_pending_receipt_result_v1(prefix.receipts[-1]),
                ).digest()
                bitmap = 0 if prefix is None else prefix.writer.transform_bitmap
                manifest = _admin_pending_manifest_v1(held, bitmap)
                index = 0 if prefix is None else prefix.writer.writer_epoch
                prior_sha = _ADMIN_ZERO_SHA if prefix is None else prefix.writer.receipt_chain_head_sha256
                record = self._record(
                    ordinal, raw, previous_result_sha, index, prior_sha, bitmap, bitmap,
                    manifest, manifest, self._sample().monotonic_us,
                )
            else:
                if prefix is None or prefix.writer.writer_epoch < ordinal - 1:
                    raise _CutoverAdminGuardError(_ADMIN_SEQUENCE)
                request = _admin_pending_request_v1(
                    held, ordinal, _ADMIN_VERIFY if prefix.writer.writer_epoch >= ordinal else _ADMIN_FIRST,
                    prefix.receipts[-1], prefix.writer.transform_bitmap, self._done[-1].result_bytes,
                )
                raw = _encode_host_store_admin_transform_request_v1(request)
                record = self._record(
                    ordinal, raw, request.prior_stage_result_sha256, request.prior_defining_ordinal,
                    request.prior_defining_sha256, request.pre_bitmap, request.post_bitmap,
                    request.pre_manifest_sha256, request.post_manifest_sha256, self._sample().monotonic_us,
                )
        self._issued, self._phase = _AdminPendingIssuedV1(record, raw, prefix), "ISSUED"
        return record, raw

    def _initialize(
        self, held: _FirstAdminHeldFilesV1, stage: _AdminPendingIssuedV1, received: bytes,
    ) -> bytes:
        """沿原 ordinal1 字节和状态结算首次写入或当前 verified prefix。

        Args:
            held: 原物理范围和实际维护锁。
            stage: 从真实持久前像独立制备的原第一阶段。
            received: 此同一连接实际收到的原 130 字节请求。
        Returns:
            原持久 B1a 320 bytes。
        Raises:
            _CutoverAdminGuardError: 原能力、当前 defining 或原历史 INIT 不符。
        """
        record, prefix, raw = stage.record, stage.before, stage.request_bytes
        original = None if prefix is None else prefix.receipts[0]
        expected = _CutoverAdminOrdinal1ExpectedV2(
            cutover_execution_id=record.cutover_execution_id, broker_boot_id=record.broker_boot_id,
            endpoint_generation=record.endpoint_generation, connection_id=record.connection_id,
            unit_build_sha256=record.unit_build_sha256, prior_stage_result_sha256=record.prior_stage_result_sha256,
            prior_receipt_ordinal=record.prior_receipt_ordinal, prior_receipt_sha256=record.prior_receipt_sha256,
            prior_transform_bitmap=record.prior_transform_bitmap, expected_post_transform_bitmap=record.expected_post_transform_bitmap,
            pre_static_activation_sha256=record.pre_static_activation_sha256,
            post_static_activation_sha256=record.post_static_activation_sha256,
            canonical_request_sha256=record.canonical_request_sha256, defining_receipt_segment_id=0 if prefix is None else 1,
            connection=self._identity, established_scope_sha256=bytes.fromhex(held.db.scope.scope_sha256),
            accepted_prepared_record_sha256=bytes.fromhex(held.inputs.ready.preparation.preparation_sha256),
            original_predecessor_root=self._source_root,
            original_receipt_sha256=None if original is None else bytes.fromhex(original.receipt_sha256),
            original_result_sha256=None if original is None else sha256(_admin_pending_receipt_result_v1(original)).digest(),
        )
        self._first.admit_record(record, expected, self._identity, raw, received, self._sample().monotonic_us)
        action = self._first.reserve(record, self._identity, received, self._sample().monotonic_us)
        _admin_require(action == "DISPATCH_ONCE", _ADMIN_SEQUENCE)
        binding = self._first._binding_for(self._identity)
        if prefix is None or original is None:
            _first_admin_commit_root_v1(held, self._first, binding, self._clock)
            self._phase = "COMMIT_ASSOCIATED"
            association, original_result = _first_admin_observe_committed_v1(held, binding)
            self._first.complete_committed(association, original_result, self._identity)
            return original_result
        original_result = _admin_pending_receipt_result_v1(original)
        self._first.complete_verified_readback(_CutoverAdminOrdinal1AlreadyAppliedReadbackV2(
            code=_ADMIN_READBACK, current_capability_record_sha256=binding.record_sha256,
            current_request_sha256=record.canonical_request_sha256, current_defining_segment_id=1,
            current_defining_ordinal=record.prior_receipt_ordinal, current_defining_receipt_sha256=record.prior_receipt_sha256,
            current_defining_result_sha256=record.prior_stage_result_sha256, current_transform_bitmap=record.prior_transform_bitmap,
            current_static_activation_sha256=record.pre_static_activation_sha256, original_receipt_segment_id=1,
            original_receipt_ordinal=1, original_receipt_sha256=bytes.fromhex(original.receipt_sha256),
            original_result_sha256=sha256(original_result).digest(),
        ), original_result, self._identity, self._sample().monotonic_us)
        return original_result

    def _apply(
        self, held: _FirstAdminHeldFilesV1, stage: _AdminPendingIssuedV1,
        request: _HostStoreAdminTransformRequestV1, before: _AdminPendingPrefixV1,
    ) -> bytes:
        """在真实写根执行单列 CAS、A0 和 writer，再用新连接结算。

        Args:
            held: 当前实际合法锁和文件范围。
            stage: 本连接实际已签发的原能力。
            request: 向同一连接收取并精确匹配的原请求。
            before: 已核的当前实物前缀。
        Returns:
            经独立冷读的原本阶段 durable result。
        Raises:
            _CutoverAdminGuardError: 原前驱、行、A0 或阶段签发失配。
            _AdminPendingCommitUnknownError: 上层在确实进入 COMMIT 阶段时映射未知。
        """
        record = stage.record
        with _hold_first_admin_sidecars_v1(held) as sidecars:
            with closing(_open_first_admin_database_v1(held, mode="rw")) as connection:
                connection.execute("PRAGMA main.synchronous=FULL")
                connection.execute("PRAGMA foreign_keys=ON")
                connection.execute("BEGIN IMMEDIATE")
                try:
                    sidecars.recheck(observe_created=True)
                    cursor = _runtime_slot_cursor_v1(connection)
                    prefix = _admin_pending_prefix_v1(held, connection, self._source_root)
                    _admin_require(prefix == before, _ADMIN_SEQUENCE)
                    sample = self._sample()
                    _admin_live_window(record, sample.monotonic_us)
                    _check_host_store_writer_clock_v1(before.writer, sample, chain_boot_ids=before.boot_ids)
                    rows = _admin_pending_after_rows_v1(before.rows, request.ordinal)
                    result = _admin_pending_result_v1(
                        request, before.rows, rows, _host_store_admin_capability_record_sha256_v2(record),
                        record.nonce_sha256, sample.monotonic_us,
                    )
                    receipt = HostStoreReceiptArchiveSerializerV1.seal(_admin_pending_body_v1(request, result, before.receipts[-1], sample))
                    after = _admin_pending_after_writer_v1(before.writer, receipt, result)
                    projection = _HostStoreOpenAppendProjectionV1(before=before.writer, after=after, receipt=receipt)
                    _admin_pending_measure_append_v1(before, projection, sample)
                    physical = HostStoreReceiptArchiveSerializerV1.project_physical_row(receipt)
                    for old, new in zip(before.rows, rows, strict=True):
                        if new != old:
                            index = _ADMIN_PENDING_TEXT_INDEX
                            _open_append_execute_one(cursor, _ADMIN_PENDING_CAS_SQL, (new[index], old[0], old[index]))
                    _open_append_execute_one(cursor, _OPEN_APPEND_RECEIPT_INSERT, physical)
                    _open_append_execute_one(
                        cursor, _OPEN_APPEND_WRITER_CAS, _open_append_writer_values(after) + _open_append_writer_values(before.writer),
                    )
                    _open_append_read_receipt(cursor, projection, physical)
                    written = _admin_pending_prefix_v1(held, connection, self._source_root)
                    _admin_require(
                        written.rows == rows and written.writer == after and written.receipts == (*before.receipts, receipt),
                        _ADMIN_SEQUENCE,
                    )
                    sidecars.recheck()
                    _admin_live_window(record, self._sample().monotonic_us)
                except BaseException:
                    try:
                        connection.rollback()
                    except BaseException:
                        raise _HostStoreOpenAppendConnectionUnusableError() from None
                    raise
                self._association, self._phase = projection, "COMMIT_ASSOCIATED"
                connection.commit()
                sidecars.recheck()
        check = _admin_pending_observe_v1(held, self._source_root)
        _admin_require(check == written and self._association == projection, _ADMIN_SEQUENCE)
        return _admin_pending_receipt_result_v1(receipt)

    def execute(
        self, record: HostStoreAdminOneShotCapabilityV2, identity: _CutoverAdminConnectionIdentityV2, raw: bytes,
    ) -> bytes:
        """执行同一私有连接 exact 阶段请求，或只返回原结算缓存。

        Args:
            record: 该父端刚发或已结算的同一个不可变记录实例。
            identity: 接收原线体的同一个 actual 私有连接。
            raw: 此连接收到的完整规范申请。
        Returns:
            已通过独立读回的真实原阶段结果。
        Raises:
            _CutoverAdminGuardError: 未准入、签发失效、错序或字节漂移。
            _AdminPendingCommitUnknownError: 真实尝试 COMMIT 后不可结算。
        """
        _admin_require(
            get_ident() == self._owner_thread and self._phase not in ("UNKNOWN", "INVALIDATED")
            and identity is self._identity, _ADMIN_SEQUENCE,
        )
        _admin_require(type(record) is HostStoreAdminOneShotCapabilityV2 and type(raw) is bytes)
        for prior in self._done:
            if record is prior.record:
                _admin_require(raw == prior.request_bytes)
                return prior.result_bytes
        stage = self._issued
        if stage is None or self._phase != "ISSUED":
            raise _CutoverAdminGuardError(_ADMIN_SEQUENCE)
        _admin_require(record is stage.record and raw == stage.request_bytes)
        _admin_live_window(record, self._sample().monotonic_us)
        self._phase = "IN_FLIGHT"
        expectation = self._held_expectation(
            record.expected_post_transform_bitmap, record.post_static_activation_sha256, record.expires_monotonic_us,
        )
        try:
            with _hold_first_admin_files_v1(self._inputs, expectation) as held:
                ordinal = record.admin_sequence_ordinal
                observed = _admin_pending_observe_v1(held, self._source_root, allow_legacy=ordinal == 1)
                _admin_require(observed == stage.before, _ADMIN_SEQUENCE)
                if ordinal == 1:
                    result = self._initialize(held, stage, raw)
                else:
                    if observed is None:
                        raise _CutoverAdminGuardError(_ADMIN_SEQUENCE)
                    request = _decode_host_store_admin_transform_request_v1(raw)
                    if request.action == _ADMIN_VERIFY:
                        result = _admin_pending_readback_v1(
                            request, _host_store_admin_capability_record_sha256_v2(record), observed.receipts[ordinal - 1],
                        )
                        _admin_live_window(record, self._sample().monotonic_us)
                    else:
                        result = self._apply(held, stage, request, observed)
            self._done.append(_AdminPendingSettledV1(record, stage.request_bytes, result))
            self._association, self._issued, self._phase = None, None, "SETTLED"
            return result
        except BaseException:
            if self._phase == "COMMIT_ASSOCIATED" or self._first.phase in ("COMMIT_ASSOCIATED", "UNKNOWN"):
                self._phase = "UNKNOWN"
                raise _AdminPendingCommitUnknownError(_ADMIN_COMMIT_UNKNOWN) from None
            self._phase = "INVALIDATED"
            raise


_ROTATION_WRITER_ROTATING = "ROTATING"
_ROTATION_TRANSACTION_DOMAIN = b"DAYU_HOST_STORE_RECEIPT_ROTATION_PREPARE_TRANSACTION_V1\0"
_ROTATION_SCAN_BYTE_CAP = 2 * _MAX_RECEIPT_BYTES + 4096
_ROTATION_LIVE_SQL = (
    "SELECT " + ", ".join(_RECEIPT_COLUMNS)
    + " FROM main.host_store_operation_receipts ORDER BY receipt_ordinal LIMIT ?"
)
_ROTATION_MUTATION_IDS = frozenset(HOST_STORE_V3_REQUIRED_OPERATION_IDS_V1[
    HOST_STORE_V3_REQUIRED_OPERATION_IDS_V1.index("RUN_CREATE_V1"):
    HOST_STORE_V3_REQUIRED_OPERATION_IDS_V1.index("OUTCOME_RETENTION_PURGE_V1") + 1
])
_ROTATION_PERSIST_ERRORS = (
    sqlite3.Error, HostStoreSchemaError, HostStoreOperationReadError,
    HostStoreOperationReceiptSchemaError, HostStoreReceiptArchiveError, HostStoreWriterClockError,
)


@dataclass(slots=True, repr=False)
class _FirstSegmentReceiptScanV1:
    """保留末条、实际前驱以及前缀的两个实测计数。"""

    terminal: HostStoreOperationReceiptV1 | None = None
    predecessor: HostStoreOperationReceiptV1 | None = None
    preceding_receipt_bytes: int = 0
    preceding_index_bytes: int = 0


def _host_store_rotation_prepare_transaction_sha256_v1(receipt_sha256: bytes, monotonic_us: int) -> bytes:
    """绑定此次持久 PREPARE 的 A0 摘要和原单调微秒。

    Args:
        receipt_sha256: 已封 PREPARE Body 摘要的 32 个字节。
        monotonic_us: 原事务同次时钟的非负单调微秒。
    Returns:
        writer 事务摘要的 32 字节。
    Raises:
        _HostStoreOpenAppendError: 摘要或单调微秒不符合范围。
    """
    if not _is_bytes(receipt_sha256, 32) or not _in_range(monotonic_us, 0, _I64_MAX):
        raise _HostStoreOpenAppendError()
    return _admin_digest(_ROTATION_TRANSACTION_DOMAIN, _run_map((1, receipt_sha256, monotonic_us)))


@contextmanager
def _first_segment_receipt_cursor(connection: sqlite3.Connection) -> Iterator[sqlite3.Cursor]:
    """在读取 106 列活段行前临时收紧原生 SQLite 行大小。

    Args:
        connection: 已持有该次唯一根事务或冷读快照的实际连接。
    Yields:
        尚未执行物理读取的原 SQLite tuple cursor。
    Raises:
        sqlite3.Error: 原生 SELECT 或连接观测失败。
        _HostStoreOpenAppendConnectionUnusableError: 无法证明游标关闭或原限值恢复。
    """
    limit = sqlite3.SQLITE_LIMIT_LENGTH
    initial = connection.getlimit(limit)
    bounded = min(initial, _ROTATION_SCAN_BYTE_CAP)
    try:
        if initial > bounded:
            connection.setlimit(limit, bounded)
        if connection.getlimit(limit) != bounded:
            raise _HostStoreOpenAppendConnectionUnusableError()
        cursor = _tuple_cursor(connection)
        try:
            yield cursor
        finally:
            try:
                cursor.close()
            except sqlite3.Error:
                raise _HostStoreOpenAppendConnectionUnusableError() from None
    finally:
        try:
            if initial > bounded:
                connection.setlimit(limit, initial)
            if connection.getlimit(limit) != initial:
                raise _HostStoreOpenAppendConnectionUnusableError()
        except sqlite3.Error:
            raise _HostStoreOpenAppendConnectionUnusableError() from None


def _first_segment_check_mutation(receipt: HostStoreOperationReceiptV1) -> None:
    """核对首段历史普通条目的封闭 ID、版本、类别与原负载摘要。

    Args:
        receipt: 从实际行解码且已检查物理派生值的原 A0。
    Returns:
        无。
    Raises:
        _HostStoreOpenAppendError: 任何身份或原字节摘要不符。
    """
    fields = receipt.body.fields
    operation = fields[_ReceiptKey.OPERATION_ID]
    if (
        type(operation) is not str or operation not in _ROTATION_MUTATION_IDS
        or fields[_ReceiptKey.OPERATION_VERSION] != 1 or fields[_ReceiptKey.OPERATION_CLASS] != "MUTATION"
        or fields[_ReceiptKey.REQUEST_SHA256] != sha256(cast(bytes, fields[_ReceiptKey.CANONICAL_REQUEST_BYTES])).digest()
        or fields[_ReceiptKey.RESULT_SHA256] != sha256(cast(bytes, fields[_ReceiptKey.CANONICAL_RESULT_BYTES])).digest()
    ):
        raise _HostStoreOpenAppendError()


def _first_segment_receipts(
    cursor: sqlite3.Cursor, writer: WriterRecordV1, expected_initialization: HostStoreOperationReceiptV1,
    scan: _FirstSegmentReceiptScanV1,
) -> Generator[HostStoreOperationReceiptV1, None, None]:
    """在同一 SQLite 快照逐条读取完整首段物理回执。

    Args:
        cursor: 当前根事务内已限制行长的唯一顺序游标。
        writer: 同一快照核对的原 writer 行。
        expected_initialization: owner 独立核对的首笔 INIT 回执。
        scan: 用于保留实际末条与前缀测量的局部结果。
    Yields:
        从原 106 列逆向验证的 A0 回执。
    Raises:
        _HostStoreOpenAppendError: 物理行数、独立 INIT 或中间操作不合。
        HostStoreOperationReceiptSchemaError: 原 A0 或派生列不合。
        sqlite3.Error: 原生读取失败或行过长。
    """
    count = writer.active_segment_receipt_count
    manifest_sha = writer.activation_manifest_sha256.hex()
    cursor.execute(_ROTATION_LIVE_SQL, (count + 1,))
    position = 0
    for values in cursor:
        position += 1
        if position > count:
            raise _HostStoreOpenAppendError()
        physical = cast(tuple[HostStoreReceiptScalarV1, ...], values)
        receipt = HostStoreReceiptArchiveSerializerV1.read_physical_row(
            dict(zip(_RECEIPT_COLUMNS, physical, strict=True)), expected_post_activation_sha256=manifest_sha,
        )
        members = HostStoreReceiptArchiveSerializerV1.index_members(receipt)
        if members.operation is not None or members.status is not None:
            raise _HostStoreOpenAppendError()
        if position == 1:
            if receipt != expected_initialization:
                raise _HostStoreOpenAppendError()
        elif position != count or writer.receipt_rotation_state != _ROTATION_WRITER_ROTATING:
            _first_segment_check_mutation(receipt)

        if position < count:
            scan.preceding_receipt_bytes += cast(int, physical[_OPEN_APPEND_WRAPPER_COLUMN])
            scan.preceding_index_bytes += cast(int, physical[_OPEN_APPEND_INDEX_COLUMN])
            if position == count - 1:
                scan.predecessor = receipt
        else:
            scan.terminal = receipt
        del physical, values, members
        yield receipt
        del receipt

    if position != count:
        raise _HostStoreOpenAppendError()


def _first_segment_archive_state(writer: WriterRecordV1) -> HostStoreReceiptArchiveOpenStateV1:
    """将首段 writer 的真实汇总投影给原 archive scanner。

    Args:
        writer: 此次原快照已读回的首段 writer。
    Returns:
        与原物理回执一起接受检查的段汇总。
    Raises:
        无。
    """
    return HostStoreReceiptArchiveOpenStateV1(
        segment_id=writer.active_segment_id, first_receipt_ordinal=writer.active_segment_first_receipt_ordinal,
        receipt_count=writer.active_segment_receipt_count,
        canonical_receipt_byte_count=writer.active_segment_canonical_byte_count,
        canonical_archive_index_byte_count=writer.active_segment_archive_index_byte_count,
        operation_member_count=0, status_member_count=0,
        prior_receipt_sha256=writer.receipt_chain_head_sha256.hex(), prior_boot_id=writer.boot_id,
    )


def _first_segment_writer(
    connection: sqlite3.Connection, cursor: sqlite3.Cursor, expected_initialization: HostStoreOperationReceiptV1, *,
    write: bool,
) -> WriterRecordV1:
    """验证同一主库、目录、原独立 INIT 与首段 writer 的固定前置。

    Args:
        connection: 唯一 owner 持有的原连接和根事务。
        cursor: 使用原始 tuple 的当前实际 SQLite 游标。
        expected_initialization: 原 owner 独立重证的精确 INIT。
        write: 当前入口需要 WAL、FULL、FK 和 OPEN 写作用域。
    Returns:
        同一 root 下读回的十九列 writer。
    Raises:
        _HostStoreOpenAppendError: scope、独立 INIT 或 writer 不符。
        HostStoreSchemaError: 原目录不符。
        HostStoreOperationReadError: writer 或 INIT 的精确读取失败。
        HostStoreOperationReceiptSchemaError: INIT 原 A0 失配。
        sqlite3.Error: SQLite 无法检查原状态。
    """
    if cursor.execute("PRAGMA query_only").fetchone() != (int(not write),):
        raise _HostStoreOpenAppendError()
    if write and any(cursor.execute(statement).fetchone() != expected for statement, expected in (
        ("PRAGMA main.journal_mode", ("wal",)), ("PRAGMA main.synchronous", (2,)), ("PRAGMA foreign_keys", (1,)),
    )):
        raise _HostStoreOpenAppendError()
    databases = cursor.execute("PRAGMA database_list").fetchmany(3)
    if (
        tuple(row[1] for row in databases) not in (("main",), ("main", "temp"))
        or type(databases[0][2]) is not str or not databases[0][2]
        or cursor.execute("SELECT 1 FROM temp.sqlite_schema LIMIT 1").fetchone() is not None
    ):
        raise _HostStoreOpenAppendError()

    expected_initialization.__post_init__()
    fields = expected_initialization.body.fields
    if tuple(fields[:3]) != (1, 1, 1):
        raise _HostStoreOpenAppendError()
    initialized = _open_append_first_admin_result(expected_initialization)
    verify_host_store_v3_catalog(connection)
    if cursor.execute("SELECT singleton_id FROM main.host_store_writer_state LIMIT 2").fetchall() != [(1,)]:
        raise _HostStoreOpenAppendError()
    writer = _open_append_read_writer(cursor)
    rotating = writer.receipt_rotation_state == _ROTATION_WRITER_ROTATING
    if (
        writer.active_segment_id != 1 or writer.active_segment_first_receipt_ordinal != 1
        or writer.receipt_archive_root_sha256 != _ROTATION_ZERO_HASH or writer.transform_bitmap != 0
        or writer.activation_manifest_sha256 != initialized.post_activation_manifest_sha256
        or (writer.defining_receipt_segment_id, writer.defining_receipt_ordinal, writer.defining_receipt_sha256)
        != (1, 1, bytes.fromhex(expected_initialization.receipt_sha256))
        or writer.writer_epoch != writer.active_segment_receipt_count
        or not (1 + int(rotating) <= writer.active_segment_receipt_count <= _MAX_ARCHIVE_RECEIPTS - int(not rotating))
        or (write and rotating)
        or cursor.execute("SELECT 1 FROM main.host_store_receipt_segments LIMIT 1").fetchone() is not None
    ):
        raise _HostStoreOpenAppendError()
    return writer


def _verify_first_segment_receipts(
    connection: sqlite3.Connection, writer: WriterRecordV1, expected_initialization: HostStoreOperationReceiptV1,
    scan: _FirstSegmentReceiptScanV1,
) -> frozenset[bytes]:
    """复用原 history-only scanner 核对全部持久首段和 boot。

    Args:
        connection: 此次实际根事务或只读快照。
        writer: 同一个物理快照的十九列。
        expected_initialization: 独立核准的原首笔回执。
        scan: 用于保留实测前缀和末条的局部结果。
    Returns:
        原完整持久首段已出现的 boot 集合。
    Raises:
        _HostStoreOpenAppendError: 原物理前置或 INIT 独立关联失配。
        HostStoreReceiptArchiveError: 原回执链、容量或时钟历史失配。
        HostStoreOperationReceiptSchemaError: 原 106 列不符合 A0。
        HostStoreOperationReadError: 原单条 INIT 关联不合。
        sqlite3.Error: 实际顺序读取失败。
    """
    with (
        _first_segment_receipt_cursor(connection) as cursor,
        closing(_first_segment_receipts(cursor, writer, expected_initialization, scan)) as open_receipts,
    ):
        lineage = HostStoreReceiptArchiveSerializerV1.verify_writer_boot_lineage(
            _first_segment_archive_state(writer), prior=(), open_receipts=open_receipts,
            writer_last_committed_utc_us=writer.last_committed_utc_us,
        )
    if writer.active_segment_receipt_count == 1:
        _open_append_prepare_projection(_HostStoreOpenAppendProjectionV1(
            before=WriterRecordV1(*_SEED), after=writer, receipt=expected_initialization,
        ))
    return lineage.chain_boot_ids


def _match_first_segment_prepared(
    writer: WriterRecordV1, scan: _FirstSegmentReceiptScanV1,
) -> HostStoreOperationReceiptV1:
    """将实际末条 PREPARE 和实测前缀逐项绑定到 ROTATING writer。

    Args:
        writer: 同次冷读完整校验的 ROTATING writer。
        scan: 同次实际回执扫描保留的前驱、末条和前缀计数。
    Returns:
        原持久 PREPARE 回执。
    Raises:
        _HostStoreOpenAppendError: 本次持久前缀、末条和事务摘要不相符。
        HostStoreOperationReceiptSchemaError: PREPARE 业务字节不合法。
    """
    receipt, predecessor = scan.terminal, scan.predecessor
    if receipt is None or predecessor is None:
        raise _HostStoreOpenAppendError()
    request, _ = _validate_rotation_prepare_receipt_v1(receipt)
    fields = predecessor.body.fields
    expected_request = _HostStoreReceiptRotationPrepareRequestV1(
        segment_id=writer.active_segment_id, first_receipt_ordinal=writer.active_segment_first_receipt_ordinal,
        pre_writer_epoch=cast(int, fields[_ReceiptKey.POST_WRITER_EPOCH]),
        prior_receipt_sha256=bytes.fromhex(predecessor.receipt_sha256),
        prior_canonical_receipt_byte_count=scan.preceding_receipt_bytes,
        prior_canonical_archive_index_byte_count=scan.preceding_index_bytes,
        prior_operation_member_count=0, prior_status_member_count=0,
        prior_archive_root_sha256=writer.receipt_archive_root_sha256,
        current_activation_manifest_sha256=writer.activation_manifest_sha256,
        prior_boot_id=cast(bytes, fields[_ReceiptKey.POST_BOOT_ID]),
    )
    if request != expected_request or writer.last_transaction_sha256 != _host_store_rotation_prepare_transaction_sha256_v1(
        bytes.fromhex(receipt.receipt_sha256), writer.last_clock_monotonic_us,
    ):
        raise _HostStoreOpenAppendError()
    return receipt


def _persist_host_store_first_segment_rotation_prepare_v1(
    connection: sqlite3.Connection, sample: HostStoreClockSampleV1, *,
    expected_initialization: HostStoreOperationReceiptV1,
) -> HostStoreOperationReceiptV1:
    """在唯一 owner 的活动写事务中把已核首段从 OPEN 转入 ROTATING。

    Args:
        connection: 已持原作用域并开启 BEGIN IMMEDIATE 的 SQLite 连接。
        sample: owner 在此持有期获得的一个时钟样本。
        expected_initialization: owner 独立核准的原首笔回执。
    Returns:
        从同一活事务完整读回的原 PREPARE。持久提交由 owner 负责。
    Raises:
        _HostStoreOpenAppendError: 原事务、首段、时钟、容量或写后读回失配。
        _HostStoreOpenAppendConnectionUnusableError: 无法确认连接可继续使用。
    """
    if type(connection) is not sqlite3.Connection or type(expected_initialization) is not HostStoreOperationReceiptV1:
        raise _HostStoreOpenAppendError()
    try:
        if not connection.in_transaction:
            raise _HostStoreOpenAppendError()
        with closing(_tuple_cursor(connection)) as cursor:
            before = _first_segment_writer(connection, cursor, expected_initialization, write=True)
            chain_boot_ids = _verify_first_segment_receipts(
                connection, before, expected_initialization, _FirstSegmentReceiptScanV1(),
            )
            receipt = _seal_active_rotation_prepare_v1(
                before, operation_member_count=0, status_member_count=0, sample=sample, chain_boot_ids=chain_boot_ids,
            )
            with (
                _first_segment_receipt_cursor(connection) as live_cursor,
                closing(_first_segment_receipts(
                    live_cursor, before, expected_initialization, _FirstSegmentReceiptScanV1(),
                )) as open_receipts,
            ):
                measured = HostStoreReceiptArchiveSerializerV1.project_verified_writer_open_capacity(
                    _first_segment_archive_state(before), (), (receipt,), prior=(), open_receipts=open_receipts,
                    writer_last_committed_utc_us=before.last_committed_utc_us,
                )
            if measured.capacity.actual_max_fit != 0:
                raise _HostStoreOpenAppendError()
            physical = HostStoreReceiptArchiveSerializerV1.project_physical_row(receipt)
            digest = bytes.fromhex(receipt.receipt_sha256)
            after = replace(
                before, writer_epoch=before.writer_epoch + 1, boot_id=sample.boot_id,
                last_committed_utc_us=sample.utc_us, last_clock_monotonic_us=sample.monotonic_us,
                last_transaction_sha256=_host_store_rotation_prepare_transaction_sha256_v1(digest, sample.monotonic_us),
                active_segment_receipt_count=before.active_segment_receipt_count + 1,
                active_segment_canonical_byte_count=(
                    before.active_segment_canonical_byte_count + cast(int, physical[_OPEN_APPEND_WRAPPER_COLUMN])
                ),
                active_segment_archive_index_byte_count=(
                    before.active_segment_archive_index_byte_count + cast(int, physical[_OPEN_APPEND_INDEX_COLUMN])
                ),
                receipt_chain_head_sha256=digest, receipt_rotation_state=_ROTATION_WRITER_ROTATING,
            )
            projection = _HostStoreOpenAppendProjectionV1(before=before, after=after, receipt=receipt)
            _write_host_store_open_append_v1(connection, cursor, projection, physical)
            return receipt
    except _ROTATION_PERSIST_ERRORS:
        raise _HostStoreOpenAppendError() from None


def _read_host_store_first_segment_rotation_prepare_v1(
    connection: sqlite3.Connection, *, expected_initialization: HostStoreOperationReceiptV1,
) -> HostStoreOperationReceiptV1 | None:
    """在独立只读快照验证可重试的 OPEN 或原来的 ROTATING 回执。

    Args:
        connection: owner 打开的同一主库，已建立只读根快照。
        expected_initialization: owner 独立核准的原首笔回执。
    Returns:
        原持久 PREPARE，或经完整核验的 OPEN 对应的 None。
    Raises:
        _HostStoreOpenAppendError: 原快照、目录、首段或持久前后关系失配。
        _HostStoreOpenAppendConnectionUnusableError: 无法确认连接可继续使用。
    """
    if type(connection) is not sqlite3.Connection or type(expected_initialization) is not HostStoreOperationReceiptV1:
        raise _HostStoreOpenAppendError()
    try:
        if not connection.in_transaction:
            raise _HostStoreOpenAppendError()
        with closing(_tuple_cursor(connection)) as cursor:
            writer = _first_segment_writer(connection, cursor, expected_initialization, write=False)
            scan = _FirstSegmentReceiptScanV1()
            _verify_first_segment_receipts(connection, writer, expected_initialization, scan)
        if writer.receipt_rotation_state == _ROTATION_WRITER_ROTATING:
            return _match_first_segment_prepared(writer, scan)
        return None
    except _ROTATION_PERSIST_ERRORS:
        raise _HostStoreOpenAppendError() from None


_HISTORY_WORKER_SHA = bytes.fromhex("f059f4e24863e2314c28d1841a82b981723066f4fe7bdf42852f724dc8b5219e")
# 在当前解释器实物运行固定字面量，不以任意路径重开工作器。
_HISTORY_WORKER_BOOTSTRAP = f"""
import hashlib, os, stat, sys
host, code = map(int, sys.argv[1:])
original = os.fstat(code)
if not stat.S_ISREG(original.st_mode) or not 0 < original.st_size <= 131072:
    raise SystemExit(1)
data = os.pread(code, original.st_size + 1, 0)
actual = os.fstat(code)
os.close(code)
if (len(data) != original.st_size
    or (original.st_dev, original.st_ino, original.st_size, original.st_mtime_ns, original.st_ctime_ns)
        != (actual.st_dev, actual.st_ino, actual.st_size, actual.st_mtime_ns, actual.st_ctime_ns)
    or hashlib.sha256(data).digest() != {_HISTORY_WORKER_SHA!r}):
    raise SystemExit(1)
exec(compile(data, "_receipt_history_fd_worker.py", "exec"), globals())
_serve(host)
"""
_HISTORY_ORIGIN_PID = os.getpid()
_HISTORY_RESERVATION = Lock()
_HISTORY_ACTIVE_THREAD: int | None = None


class _HistoryScannerV1(Protocol):
    """只用于回收同一私有 owner 已登记迭代器。"""

    def close(self) -> None:
        """结束原扫描及其实际 SQLite 语句。

        Returns:
            无。
        Raises:
            sqlite3.Error: 原语句无法关闭。
        """
        ...


@dataclass(slots=True, repr=False)
class _HeldHostStoreReceiptHistorySnapshotV1:
    """同作用域中的真正 SQLite 读根，私有持有连接、游标和扫描。"""

    _connection: sqlite3.Connection
    _scope: _HeldMaintenanceScope
    _generation: HostStoreSchemaGenerationFence
    _inspector: _ReceiptHistoryInspectorV1
    _deadline: int
    _pid: int
    _thread: int
    _active: bool = True
    _writer: WriterRecordV1 | None = None
    _cursors: set[sqlite3.Cursor] = field(default_factory=set)
    _reserving_cursor: sqlite3.Cursor | None = None
    _scanners: set[_HistoryScannerV1] = field(default_factory=set)

    def _verify_lifetime(self) -> None:
        """确认本次快照只在原进程线程及期限内使用。

        Returns:
            无。
        Raises:
            ValueError: 到期或作用域已经失效。
        """
        if not self._active or self._pid != os.getpid() or self._thread != get_ident():
            raise _HostStoreReceiptHistoryIntegrityError()
        _receipt_history_remaining_v1(self._deadline)

    @property
    def writer(self) -> WriterRecordV1:
        """返回已从本次原读取事务核实的 W19。

        Returns:
            已核不可变 W19。
        Raises:
            ValueError: 不在原生命周期内或 W19 尚未建立。
        """
        self._verify_lifetime()
        if self._writer is None:
            raise _HostStoreReceiptHistoryIntegrityError()
        return self._writer

    def recheck(self) -> None:
        """重核活 SQLite 快照、目录范围、实际 generation 和 inspector。

        Returns:
            无。
        Raises:
            ValueError: 本次原持有范围无法证明。
        """
        self._verify_lifetime()
        if not self._connection.in_transaction:
            raise _HostStoreReceiptHistoryIntegrityError()
        try:
            self._scope.revalidate()
            self._generation.recheck()
            self._inspector.recheck()
            self._scope.revalidate()
        except (HostStoreMaintenancePersistenceError, HostStoreSchemaFenceError, OSError):
            raise _HostStoreReceiptHistoryIntegrityError() from None


@dataclass(frozen=True, slots=True)
class _QuarantinedHistorySnapshotV1:
    """需要真实 OS 进程终止的单一未证明 SQLite 读根。"""

    stack: ExitStack
    held: _HeldHostStoreReceiptHistorySnapshotV1


_HISTORY_POISONED: _QuarantinedHistorySnapshotV1 | None = None


def _history_close_cursor_v1(held: _HeldHostStoreReceiptHistorySnapshotV1, cursor: sqlite3.Cursor) -> None:
    """先关闭实际语句才解除它在原 owner 的登记。

    Args:
        held: 实际拥有游标的原 SQLite 根。
        cursor: 当前词法查询借用的原生游标。
    Returns:
        无。
    Raises:
        sqlite3.Error: 不能证明实际游标已结束。
    """
    if held._pid != os.getpid() or held._thread != get_ident():
        raise _HostStoreReceiptHistoryIntegrityError()
    if cursor is held._reserving_cursor:
        cursor.close()
        held._reserving_cursor = None
    elif cursor in held._cursors:
        cursor.close()
        held._cursors.remove(cursor)


@contextmanager
def _history_cursor_v1(held: _HeldHostStoreReceiptHistorySnapshotV1) -> Iterator[sqlite3.Cursor]:
    """固定 SQL 的词法借用，不在 owner 外交付连接或游标。

    Args:
        held: 活的当前物理读取根。
    Yields:
        已登记的实际原生 tuple 游标。
    Raises:
        ValueError: owner 失效。
        sqlite3.Error: 分配或收尾失败。
    """
    held._verify_lifetime()
    cursor = _tuple_cursor(held._connection)
    # 登记分配出错时仍保留强引用，由 owner 收尾。
    held._reserving_cursor = cursor
    held._cursors.add(cursor)
    held._reserving_cursor = None
    try:
        yield cursor
    finally:
        _history_close_cursor_v1(held, cursor)


_HistoryRowT = TypeVar("_HistoryRowT")


class _HistoryIterationV1(Iterator[_HistoryRowT]):
    """一个可确定结束的已登记同快照原扫描。"""

    def __init__(self, held: _HeldHostStoreReceiptHistorySnapshotV1,
                 source: Generator[_HistoryRowT, None, None]) -> None:
        """为同编译模块的固定扫描登记已拥有的迭代。

        Args:
            held: 当前活读根。
            source: 内部固定 SQL 的原 scanner。
        Returns:
            无。
        Raises:
            ValueError: 原范围不再活动。
        """
        held._verify_lifetime()
        self._held = held
        self._source = source
        self._open = True
        held._scanners.add(self)

    def __next__(self) -> _HistoryRowT:
        """只在当前已核 owner 寿命内推进一项。

        Returns:
            原固定扫描的下一项。
        Raises:
            StopIteration: 已关闭或耗尽。
            ValueError: 物理来源或生命周期已改变。
        """
        if not self._open:
            raise StopIteration
        self._held.recheck()
        try:
            return next(self._source)
        except StopIteration:
            self.close()
            raise

    def close(self) -> None:
        """终止实际 scanner，成功才解除登记。

        Returns:
            无。
        Raises:
            sqlite3.Error: 原活语句不能确认结束。
        """
        if self._open:
            if self._held._pid != os.getpid() or self._held._thread != get_ident():
                raise _HostStoreReceiptHistoryIntegrityError()
            self._source.close()
            self._open = False
            self._held._scanners.remove(self)


def _history_close_sqlite_v1(held: _HeldHostStoreReceiptHistorySnapshotV1) -> bool:
    """冻结查询，按严格次序结束所有登记资源和真实 SQLite 根。

    Args:
        held: 当前实际 SQLite 读取 owner。
    Returns:
        全部分配的原扫描和 SQLite 读根是否均已结束。
    Raises:
        无。无法证明清理时由上层保留完整围栏和读根。
    """
    held._active = False
    failed = False
    for scanner in tuple(held._scanners):
        try:
            scanner.close()
        except Exception:
            failed = True
    if held._reserving_cursor is not None:
        try:
            _history_close_cursor_v1(held, held._reserving_cursor)
        except Exception:
            failed = True
    for cursor in tuple(held._cursors):
        try:
            _history_close_cursor_v1(held, cursor)
        except Exception:
            failed = True
    if failed or held._scanners or held._cursors or held._reserving_cursor is not None:
        return False
    try:
        held._connection.rollback()
        held._connection.close()
    except Exception:
        return False
    return True


@contextmanager
def _reserve_receipt_history_v1(deadline: int) -> Iterator[None]:
    """只允许一个本进程实际历史读取根。

    Args:
        deadline: 原单调截止。
    Yields:
        本次调用唯一保留的进程级进入权。
    Raises:
        ValueError: 重入、进程变化、争用期限或本进程已故障隔离。
    """
    global _HISTORY_ACTIVE_THREAD
    thread = get_ident()
    if os.getpid() != _HISTORY_ORIGIN_PID or _HISTORY_ACTIVE_THREAD == thread or _HISTORY_POISONED is not None:
        raise _HostStoreReceiptHistoryIntegrityError()
    try:
        remaining = _receipt_history_remaining_v1(deadline)
    except _HostStoreReceiptHistoryBusyError:
        if _HISTORY_POISONED is not None:
            raise _HostStoreReceiptHistoryIntegrityError() from None
        raise
    if not _HISTORY_RESERVATION.acquire(timeout=min(TIMEOUT_MAX, remaining)):
        if _HISTORY_POISONED is not None:
            raise _HostStoreReceiptHistoryIntegrityError()
        raise _HostStoreReceiptHistoryBusyError("LOCK_CONTENDED")
    try:
        if _HISTORY_POISONED is not None:
            raise _HostStoreReceiptHistoryIntegrityError()
        _receipt_history_remaining_v1(deadline)
        _HISTORY_ACTIVE_THREAD = thread
        yield
    finally:
        _HISTORY_ACTIVE_THREAD = None
        _HISTORY_RESERVATION.release()


def _begin_receipt_history_v1(held: _HeldHostStoreReceiptHistorySnapshotV1) -> None:
    """用同一登记游标固定真实 SQLite 原快照再验证实际目录。

    Args:
        held: 已绑定全部原物理文件后的独立只读连接。
    Returns:
        W19 成为原物理快照的只读观察。
    Raises:
        ValueError: 原模式、catalog、W19 或路径失配。
        sqlite3.Error: SQLite 无法读取原视图。
    """
    with _history_cursor_v1(held) as cursor:
        cursor.execute("PRAGMA query_only=ON")
        cursor.execute("BEGIN")
        writer = _open_append_read_writer(cursor)
        main = (0, "main", str(held._scope.scope.canonical_db_path))
        if (cursor.execute("PRAGMA query_only").fetchone() != (1,)
                or cursor.execute("PRAGMA main.journal_mode").fetchone() != ("wal",)
                or cursor.execute("PRAGMA database_list").fetchall() != [main]
                or cursor.execute("PRAGMA main.user_version").fetchone() != (HOST_STORE_USER_VERSION,)
                or _catalog_sha256(cursor) != _V3_CATALOG_SHA256):
            raise _HostStoreReceiptHistoryIntegrityError()
        held._writer = writer
    held.recheck()


@contextmanager
def _hold_host_store_receipt_history_snapshot_v1(
    workspace_root: str, *, deadline_monotonic_ns: int,
) -> Iterator[_HeldHostStoreReceiptHistorySnapshotV1]:
    """持有原 generation 下的真实 SQLite 只读物理快照。

    Args:
        workspace_root: 原 broker 规范绝对 workspace。
        deadline_monotonic_ns: 原可信单调截止，覆盖整个物理范围。
    Yields:
        只在同一生命周期生效的实际物理快照。
    Raises:
        ValueError: 原作用域、真实资源或信任来源不能完成。
    """
    global _HISTORY_POISONED
    if (type(workspace_root) is not str or type(deadline_monotonic_ns) is not int
            or not 0 < deadline_monotonic_ns < 1 << 64):
        raise _HostStoreReceiptHistoryIntegrityError()
    deadline = deadline_monotonic_ns
    with _reserve_receipt_history_v1(deadline):
        stack = ExitStack()
        try:
            path = build_host_store_default_path(Path(workspace_root))
            scope = stack.enter_context(_hold_maintenance_directory_scope_v1(
                str(path), filesystem_limits=HOST_STORE_FILESYSTEM_LIMITS_V1,
            ))
            if scope.leaf is None:
                raise _HostStoreReceiptHistoryIntegrityError()
            fence = stack.enter_context(acquire_host_store_schema_generation_fence(
                workspace_root, scope=scope.scope, mode=HostStoreSchemaFenceMode.SHARED,
                deadline_monotonic_ns=deadline,
            ))
            with _hold_receipt_history_inspector_v1(
                scope.parent_fd, (scope.scope.expected_uid, scope.scope.expected_gid),
                digest=_HISTORY_WORKER_SHA, bootstrap=_HISTORY_WORKER_BOOTSTRAP, deadline=deadline,
            ) as inspector:
                scope.revalidate()
                fence.recheck()
                connection = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, isolation_level=None, timeout=0)
                try:
                    held = _HeldHostStoreReceiptHistorySnapshotV1(
                        connection, scope, fence, inspector, deadline, os.getpid(), get_ident(),
                    )
                    quarantine = _QuarantinedHistorySnapshotV1(stack, held)
                except BaseException:
                    connection.close()
                    raise
                try:
                    _begin_receipt_history_v1(held)
                    yield held
                    held.recheck()
                finally:
                    closed = False
                    try:
                        closed = _history_close_sqlite_v1(held)
                    finally:
                        if not closed:
                            # 读根未经证明关闭：保留原 generation，直到 OS 进程退出。
                            _HISTORY_POISONED = quarantine
                            raise _HostStoreReceiptHistoryIntegrityError() from None
                scope.revalidate()
                fence.recheck()
                inspector.finish()
                scope.revalidate()
                fence.recheck()
        except HostStoreSchemaFenceError as error:
            if str(error) == "HOST_STORE_SCHEMA_GENERATION_FENCE_BUSY":
                raise _HostStoreReceiptHistoryBusyError("LOCK_CONTENDED") from None
            raise _HostStoreReceiptHistoryIntegrityError() from None
        except sqlite3.Error as error:
            try:
                code = error.sqlite_errorcode
            except AttributeError:
                code = 0
            if code & 0xff in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise _HostStoreReceiptHistoryBusyError("SQLITE_BUSY") from None
            if code & 0xff in (sqlite3.SQLITE_NOMEM, sqlite3.SQLITE_FULL):
                raise _HostStoreReceiptHistoryResourceError() from None
            raise _HostStoreReceiptHistoryIntegrityError() from None
        except MemoryError:
            raise _HostStoreReceiptHistoryResourceError() from None
        except (HostStoreMaintenancePersistenceError, _HostStoreOpenAppendError, HostStoreOperationReadError, OSError):
            raise _HostStoreReceiptHistoryIntegrityError() from None
        finally:
            if _HISTORY_POISONED is None:
                try:
                    stack.close()
                except (HostStoreSchemaFenceError, HostStoreMaintenancePersistenceError, OSError):
                    raise _HostStoreReceiptHistoryIntegrityError() from None

    # 原完整清理和代际保留均结束后，才允许发布成功。
    _receipt_history_remaining_v1(deadline)


_HISTORY_FINALIZE = "INTERNAL_FINALIZE_RECEIPT_SEGMENT_ROTATION_V1"
_HISTORY_FINALIZED = "ROTATION_FINALIZED"
_HISTORY_P15_SQL = (
    "SELECT segment_id,first_receipt_ordinal,last_receipt_ordinal,receipt_count,"
    "canonical_receipt_byte_count,canonical_archive_index_byte_count,canonical_archive_envelope_byte_count,"
    "receipt_array_root_sha256,prior_segment_sha256,archived_head_receipt_sha256,archive_content_sha256,"
    "archive_byte_count,archive_state,sealed_at_utc_us,segment_sha256 FROM main.host_store_receipt_segments"
    " ORDER BY segment_id LIMIT ?"
)
_HISTORY_ORDINAL_SQL = _NO_IO_RECEIPT_SELECT + " WHERE receipt_ordinal=? LIMIT 2"
# CBOR 字节之外仅有 SQLite record headers 和 BLOB 摘要的物理 hex 文本扩展。
_HISTORY_SQLITE_ROW_LIMIT = _MAX_CANCEL_APPLIED_RECEIPT_BYTES + len(_RECEIPT_COLUMNS) * (64 + 9)
_HISTORY_ADMIN_OPERATIONS = (_ADMIN_OPERATION, admin_transform_spec_v1(2)[0], admin_transform_spec_v1(3)[0])
_HistoryReceiptSource = Literal["LIVE", "SEALED"]
_HistoryIntentKey = tuple[str, int, int]


def _history_require(condition: bool) -> None:
    """约束实际 S2 proof，失败仅暴露固定历史诊断。

    Args:
        condition: 真实同快照证据中必须成立的关系。
    Returns:
        无。
    Raises:
        _HostStoreReceiptHistoryIntegrityError: 证据不合。
    """
    if not condition:
        raise _HostStoreReceiptHistoryIntegrityError()


def _history_lookup_text(value: str, cap: int) -> None:
    """检查查询键原字节上限并返回固定的私有错误分类。

    Args:
        value: 调用方提供的原操作名或会话键。
        cap: 原 A0 的 UTF-8 字节上限。
    Returns:
        无。保留原字符串。
    Raises:
        _HostStoreReceiptHistoryIntegrityError: 键形状不合。
    """
    try:
        _bounded_text(value, cap)
    except HostStoreOperationReadError:
        raise _HostStoreReceiptHistoryIntegrityError() from None


@dataclass(frozen=True, slots=True, repr=False)
class _ScopedHistoryReceiptV1:
    """只在原已核历史生命周期内提供原 wrapper 和其定位。"""

    _owner: _HeldHostStoreReceiptHistorySnapshotV1
    _kind: _HistoryReceiptSource
    _ref: _HistoryReceiptRef
    _raw: bytes
    _receipt: HostStoreOperationReceiptV1

    @property
    def source(self) -> _HistoryReceiptSource:
        """返回实物来源类别；原快照失效时抛完整性错误。"""
        self._owner._verify_lifetime()
        return self._kind

    @property
    def segment_id(self) -> int:
        """返回原段序号；原快照失效时抛完整性错误。"""
        self._owner._verify_lifetime()
        return self._ref.segment_id

    @property
    def ordinal(self) -> int:
        """返回原全局序号；原快照失效时抛完整性错误。"""
        self._owner._verify_lifetime()
        return self._ref.ordinal

    @property
    def receipt_sha256(self) -> bytes:
        """返回已核原回执摘要；原快照失效时抛完整性错误。"""
        self._owner._verify_lifetime()
        return self._ref.receipt_sha256

    @property
    def canonical_bytes(self) -> bytes:
        """返回原规范包装；原快照失效时抛完整性错误。"""
        self._owner._verify_lifetime()
        return self._raw

    @property
    def receipt(self) -> HostStoreOperationReceiptV1:
        """返回由原包装确认的回执；原快照失效时抛完整性错误。"""
        self._owner._verify_lifetime()
        return self._receipt


class _OwnedHistoryIterationV1(_HistoryIterationV1[_ScopedHistoryReceiptV1]):
    """与已核 S2 owner 同寿命的登记迭代。"""

    def __next__(self) -> _ScopedHistoryReceiptV1:
        """撤销优先于正常耗尽，并沿用 S1 登记清理。

        Returns:
            原 scope 中已核下一条。
        Raises:
            StopIteration: 原 scope 仍活动且已正常耗尽。
            ValueError: 原 scope 到期、撤销或跨线程/进程。
        """
        self._held._verify_lifetime()
        return super().__next__()


@dataclass(slots=True, repr=False)
class _HistoryLookupV1:
    """全链扫描派生的短定位，无原大 payload 副本。"""

    ordinals: list[_HistoryReceiptRef] = field(default_factory=list)
    operations: dict[tuple[str, int, bytes], _HistoryReceiptRef] = field(default_factory=dict)
    begins: dict[bytes, _HistoryReceiptRef] = field(default_factory=dict)
    intents: dict[_HistoryIntentKey, list[_HistoryReceiptRef]] = field(default_factory=dict)

    def add(self, ref: _HistoryReceiptRef, *, finalize: bool, prepare: bool) -> None:
        """登记经原索引查证的定位并折叠历史状态。

        Args:
            ref: 已经与原 A0 和原索引核对的定位。
            finalize: 本段开始且实际有上一段时的唯一位置。
            prepare: 实际 SEALED 或 ROTATING 的末尾位置。
        Returns:
            无。
        Raises:
            _HostStoreReceiptHistoryIntegrityError: 键、原角色或当时的 M 不合。
        """
        _history_require(ref.ordinal == len(self.ordinals) + 1 and ref.operation not in self.operations)
        operation, version, _ = ref.operation
        if finalize:
            _history_require((operation, version, ref.operation_class, ref.result_code)
                             == (_HISTORY_FINALIZE, 1, "INTERNAL", _HISTORY_FINALIZED))
        elif prepare:
            _history_require((operation, version, ref.operation_class, ref.result_code)
                             == (_PREPARE_ROTATION, 1, "INTERNAL", _ROTATION_PREPARED))
        else:
            _history_require(operation not in (_HISTORY_FINALIZE, _PREPARE_ROTATION) and ref.operation_class != "INTERNAL")

        if operation in _HISTORY_ADMIN_OPERATIONS:
            expected_ordinal = _HISTORY_ADMIN_OPERATIONS.index(operation) + 1
            _history_require(ref.operation_class == "ADMIN" and ref.segment_id == 1 and ref.ordinal == expected_ordinal and (
                expected_ordinal == 1 or self.ordinals[-1].operation[0] == _HISTORY_ADMIN_OPERATIONS[expected_ordinal - 2]
            ))
        else:
            # 只有原真实定义阶段改变 M；它们在整链验证后另按业务原字节复核。
            _history_require(ref.operation_class != "ADMIN" and bool(self.ordinals)
                             and ref.post_manifest_sha256 == self.ordinals[-1].post_manifest_sha256)
        self.ordinals.append(ref)
        self.operations[ref.operation] = ref
        if ref.begin_token_id is not None:
            _history_require(ref.begin_token_id not in self.begins)
            self.begins[ref.begin_token_id] = ref
        if ref.intent is not None:
            self.intents.setdefault(ref.intent, []).append(ref)


def _history_read_live_a0(
    row: tuple[HostStoreReceiptScalarV1, ...], scan: _SegmentScan,
) -> HostStoreOperationReceiptV1:
    """从本次 106 列和实际祖先 BEGIN 恢复一条原 A0。

    Args:
        row: 固定原字段顺序的同快照物理投影。
        scan: 已查证前档和活段或已完成全链扫描。
    Returns:
        原 A0 与两项实际派生长度均已核的回执。
    Raises:
        ValueError: 实际物理值、BEGIN 或摘要不合。
    """
    physical = dict(zip(_RECEIPT_COLUMNS, row, strict=True))
    operation, stage = physical["operation_id"], physical["cleanup_stage"]
    kind = _TOKEN_KINDS.get((operation, stage)) if type(operation) is str and type(stage) is str else None
    begin = None
    if kind is not None and kind != 1:
        token = physical["cleanup_status_token_id"]
        if type(token) is not bytes or token not in scan.begins:
            raise _HostStoreReceiptHistoryIntegrityError()
        retained = scan.begins[token][1]
        begin = retained if isinstance(retained, HostStoreOperationReceiptV1) else retained.read()
    return HostStoreReceiptArchiveSerializerV1.read_physical_row(physical, begin=begin)


@dataclass(slots=True, repr=False)
class _OwnedHostStoreReceiptHistoryV1:
    """一次真实物理快照中已经完成核验的历史与查找。"""

    _snapshot: _HeldHostStoreReceiptHistorySnapshotV1
    _archives: tuple[HostStoreReceiptArchiveSegmentV1, ...]
    _scan: _SegmentScan
    _lookups: _HistoryLookupV1

    def _discard_evidence(self) -> None:
        """作用域结束时释放原大字节和查找表；无参数、返回或异常。"""
        self._archives = ()
        self._scan.begins.clear()
        self._scan.keys.clear()
        self._scan.own_keys.clear()
        for members in self._scan.groups:
            members.clear()
        self._lookups.ordinals.clear()
        self._lookups.operations.clear()
        self._lookups.begins.clear()
        self._lookups.intents.clear()

    @property
    def writer(self) -> WriterRecordV1:
        """返回原 W19；原快照失效时抛完整性错误。"""
        return self._snapshot.writer

    def _read_ref(self, ref: _HistoryReceiptRef) -> _ScopedHistoryReceiptV1:
        """重读选中跨度或真实活段物理行。

        Args:
            ref: 一条同原快照已验证的短定位。
        Returns:
            实物来源、原编码和精确定位。
        Raises:
            ValueError: 原定位、字节、范围或实际物理身份漂移。
        """
        self._snapshot.recheck()
        if ref.segment_id <= len(self._archives):
            kind: _HistoryReceiptSource = "SEALED"
            archive = self._archives[ref.segment_id - 1]
            proof = archive._proof
            if proof is None or proof.source is not archive.canonical_bytes:
                raise _HostStoreReceiptHistoryIntegrityError()
            member = proof.history[ref.ordinal - archive.first_receipt_ordinal]
            _history_require(member.ref == ref)
            self._snapshot._inspector.recheck_segment(ref.segment_id)
            raw = proof.source[member.span.start:member.span.end]
            receipt = HostStoreReceiptArchiveSerializerV1.decode_receipt(raw)
        else:
            kind = "LIVE"
            with _history_cursor_v1(self._snapshot) as cursor:
                rows = cursor.execute(_HISTORY_ORDINAL_SQL, (ref.ordinal,)).fetchall()
                _history_require(len(rows) == 1)
                receipt = _history_read_live_a0(cast(tuple[HostStoreReceiptScalarV1, ...], rows[0]), self._scan)
            raw = HostStoreReceiptArchiveSerializerV1.encode_receipt(receipt)
        _history_require(_history_receipt_ref(receipt) == ref)
        return _ScopedHistoryReceiptV1(self._snapshot, kind, ref, raw, receipt)

    def read_ordinal(self, ordinal: int, *, expected_sha256: bytes | None = None) -> _ScopedHistoryReceiptV1 | None:
        """按全局序号和可选确切摘要定位原回执。

        Args:
            ordinal: 原正整数序号。
            expected_sha256: 可选的确切 32 字节摘要。
        Returns:
            已核原回执，或无摘要约束时经全链确认的未命中。
        Raises:
            ValueError: 坐标、必需的摘要或 scope 不合。
        """
        self._snapshot.recheck()
        _history_require(_in_range(ordinal, 1, _I64_MAX) and (
            expected_sha256 is None or type(expected_sha256) is bytes and len(expected_sha256) == 32
        ))
        ref = self._lookups.ordinals[ordinal - 1] if ordinal <= len(self._lookups.ordinals) else None
        if expected_sha256 is not None:
            _history_require(ref is not None and ref.receipt_sha256 == expected_sha256)
        return None if ref is None else self._read_ref(ref)

    def find_operation(self, operation_id: str, version: int, semantic_sha256: bytes) -> _ScopedHistoryReceiptV1 | None:
        """按原 key9 操作身份查找唯一已验回执。

        Args:
            operation_id: 原操作名。
            version: 原正整数版本。
            semantic_sha256: 原语义键的确切 32 字节。
        Returns:
            已核原回执或完整链中的未命中。
        Raises:
            ValueError: 键形状或实际作用域不合。
        """
        self._snapshot.recheck()
        _history_lookup_text(operation_id, 96)
        _history_require(_in_range(version, 1, _I64_MAX) and type(semantic_sha256) is bytes
                         and len(semantic_sha256) == 32)
        ref = self._lookups.operations.get((operation_id, version, semantic_sha256))
        return None if ref is None else self._read_ref(ref)

    def find_begin_by_token_id(self, token_id: bytes) -> _ScopedHistoryReceiptV1 | None:
        """用原已持久化 32 字节 token ID 查找唯一实际 BEGIN。

        Args:
            token_id: 原 A0 和 STATUS_TOKEN_INDEX key2 的确切持久 ID。
        Returns:
            同一链的原 BEGIN，或完整链中的未命中。
        Raises:
            ValueError: ID、实际证据或作用域不合。
        """
        self._snapshot.recheck()
        _history_require(type(token_id) is bytes and len(token_id) == 32)
        ref = self._lookups.begins.get(token_id)
        return None if ref is None else self._read_ref(ref)

    def _iter_refs(self, refs: Iterable[_HistoryReceiptRef]) -> Generator[_ScopedHistoryReceiptV1, None, None]:
        """按已知查找顺序逐条恢复原字节。

        Args:
            refs: 同一已证查找中的有序定位。
        Yields:
            同作用域的实物回执。
        Raises:
            ValueError: 任一被选证据失效。
        """
        for ref in refs:
            yield self._read_ref(ref)

    def iter_clear_intent(self, session_id: str, incarnation: int, generation: int) -> Iterator[_ScopedHistoryReceiptV1]:
        """按原 family1 范围顺序枚举所有匹配清理阶段。

        Args:
            session_id: 原持久 session 字符串。
            incarnation: 原正整数实例代。
            generation: 原正整数清理代。
        Returns:
            受原快照登记的 ordinal 顺序迭代。
        Raises:
            ValueError: 键或原物理范围不合。
        """
        self._snapshot.recheck()
        _history_lookup_text(session_id, 256)
        _history_require(_in_range(incarnation, 1, _I64_MAX) and _in_range(generation, 1, _I64_MAX))
        refs = self._lookups.intents.get((session_id, incarnation, generation))
        return _OwnedHistoryIterationV1(self._snapshot, self._iter_refs(refs if refs is not None else ()))

    def iter_verified_range(self, start: int, end: int) -> Iterator[_ScopedHistoryReceiptV1]:
        """按闭区间逐条读取全链中存在的原定位。

        Args:
            start: 包含的原起点。
            end: 包含的原终点。
        Returns:
            受原快照登记的有序迭代。
        Raises:
            ValueError: 原边界或实际证据不合。
        """
        self._snapshot.recheck()
        _history_require(_in_range(start, 1, _I64_MAX) and _in_range(end, start, _I64_MAX))
        positions = range(start - 1, min(end, len(self._lookups.ordinals)))
        return _OwnedHistoryIterationV1(self._snapshot, self._iter_refs(self._lookups.ordinals[index] for index in positions))


def _history_checkpoint(raw: tuple[HostStoreReceiptScalarV1, ...]) -> HostStoreReceiptArchiveCheckpointV1:
    """校验物理 checkpoint 的类型和在打开档案前可核的范围。

    Args:
        raw: 固定查询从同一 SQLite 快照读出的原 15 列。
    Returns:
        与原 P15 字段精确相对的有界投影。
    Raises:
        _HostStoreReceiptHistoryIntegrityError: 物理类型、状态、摘要或计数不合。
    """
    numbers = tuple(raw[index] for index in (0, 1, 2, 3, 4, 5, 6, 11, 13))
    hashes = tuple(raw[index] for index in (7, 8, 9, 10, 14))
    _history_require(all(type(value) is int for value in numbers)
                     and all(type(value) is str and _LOWER_HEX64.fullmatch(value) is not None for value in hashes)
                     and type(raw[12]) is str and raw[12] == "SEALED")
    segment, first, last, count, wrappers, indexes, envelope, size, utc = cast(tuple[int, ...], numbers)
    receipt_root, prior_root, head, content, segment_root = cast(tuple[str, ...], hashes)
    _history_require(1 <= first <= last <= _I64_MAX and 1 <= segment <= _I64_MAX
                     and 1 <= count <= _MAX_ARCHIVE_RECEIPTS and count == last - first + 1
                     and wrappers > 0 and indexes >= count and 182 <= envelope <= 198
                     and size == wrappers + indexes + envelope <= _MAX_INDEX_BYTES
                     and 0 < utc <= _MAX_UTC_US)
    return HostStoreReceiptArchiveCheckpointV1(
        segment_id=segment, first_receipt_ordinal=first, last_receipt_ordinal=last, receipt_count=count,
        canonical_receipt_byte_count=wrappers, canonical_archive_index_byte_count=indexes,
        canonical_archive_envelope_byte_count=envelope, receipt_array_root_sha256=receipt_root,
        prior_segment_sha256=prior_root, archived_head_receipt_sha256=head, archive_content_sha256=content,
        archive_byte_count=size, archive_state="SEALED", sealed_at_utc_us=utc, segment_sha256=segment_root,
    )


def _history_checkpoints(held: _HeldHostStoreReceiptHistorySnapshotV1) -> list[HostStoreReceiptArchiveCheckpointV1]:
    """从同一 SQLite 快照观察真实完整的 SEALED 物理短投影。

    Args:
        held: 此次原 SQLite/FD 读取根。
    Returns:
        与 W19 几何和根一致的连续 P15；原归档字节另行核验。
    Raises:
        ValueError: 原物理链不合或作用域失效。
        sqlite3.Error: 原查询失败。
    """
    writer = held.writer
    checkpoints: list[HostStoreReceiptArchiveCheckpointV1] = []
    next_ordinal, prior_root = 1, _ROTATION_ZERO_HASH.hex()
    with _history_cursor_v1(held) as cursor:
        for row in cursor.execute(_HISTORY_P15_SQL, (writer.active_segment_id,)):
            held._verify_lifetime()
            checkpoint = _history_checkpoint(cast(tuple[HostStoreReceiptScalarV1, ...], row))
            _history_require(
                checkpoint.segment_id == len(checkpoints) + 1 < writer.active_segment_id
                and checkpoint.first_receipt_ordinal == next_ordinal and checkpoint.prior_segment_sha256 == prior_root,
            )
            checkpoints.append(checkpoint)
            next_ordinal, prior_root = checkpoint.last_receipt_ordinal + 1, checkpoint.segment_sha256
    _history_require(len(checkpoints) + 1 == writer.active_segment_id
                     and next_ordinal == writer.active_segment_first_receipt_ordinal
                     and prior_root == writer.receipt_archive_root_sha256.hex())
    return checkpoints


def _history_sealed_segments(
    held: _HeldHostStoreReceiptHistorySnapshotV1, lookups: _HistoryLookupV1, fold: _WriterBootFold,
) -> tuple[tuple[HostStoreReceiptArchiveSegmentV1, ...], _SegmentScan]:
    """从实际 P15、原实物和原四域逐段核验全部 SEALED。

    Args:
        held: 私有实际 SQLite/FD 同作用域。
        lookups: 从已验证段提取的短定位，不暴露部分结果。
        fold: 基于实际 UTC 和 boot 的同一全链折叠。
    Returns:
        所有不可变实物段和与其连接的待验活段 scanner。
    Raises:
        ValueError: 任一物理路径、P15、链、时钟或索引不一致。
    """
    archives: list[HostStoreReceiptArchiveSegmentV1] = []
    scan = _scan_from_prior(())
    writer = held.writer
    checkpoints = _history_checkpoints(held)
    held._inspector.bind_segments(
        ((row.segment_id, bytes.fromhex(row.segment_sha256), row.archive_byte_count) for row in checkpoints),
        len(checkpoints),
    )
    for checkpoint in checkpoints:
        held._verify_lifetime()
        raw = held._inspector.read_segment(
            checkpoint.segment_id, bytes.fromhex(checkpoint.segment_sha256), checkpoint.archive_byte_count,
        )
        verified = _verify_archive_in_scan(raw, checkpoint, scan)
        proof = verified._proof
        if proof is None:
            raise _HostStoreReceiptHistoryIntegrityError()
        fold.extend(proof.clock_facts)
        _history_require(checkpoint.receipt_count >= 2)
        for member in proof.history:
            held._verify_lifetime()
            lookups.add(
                member.ref,
                finalize=checkpoint.segment_id > 1 and member.ref.ordinal == checkpoint.first_receipt_ordinal,
                prepare=member.ref.ordinal == checkpoint.last_receipt_ordinal,
            )
        last = proof.history[-1]
        _history_check_prepare(
            HostStoreReceiptArchiveSerializerV1.decode_receipt(raw[last.span.start:last.span.end]),
            proof.tail_prefix, segment=checkpoint.segment_id, first=checkpoint.first_receipt_ordinal,
            prior_root=scan.prior_root, manifest=last.ref.post_manifest_sha256,
        )
        archives.append(verified)
        # 只转移已核祖先身份及键；逐段大字节仅由实际原缓冲持有。
        scan = _SegmentScan(
            scan.segment_id + 1, bytes.fromhex(verified.segment_sha256), scan.head, scan.begins, scan.keys,
        )
    _history_require(
        scan.segment_id == writer.active_segment_id
        and scan.head.ordinal + 1 == writer.active_segment_first_receipt_ordinal
        and scan.prior_root == writer.receipt_archive_root_sha256,
    )
    return tuple(archives), scan


def _history_check_prepare(
    tail: HostStoreOperationReceiptV1, prefix: _HistoryPrefixMeasure, *,
    segment: int, first: int, prior_root: bytes, manifest: bytes,
) -> None:
    """用实际前缀计量及直接前驱验证原 PREPARE 完整规范字节。

    Args:
        tail: 当前段真实末条，整条 A0 已核。
        prefix: 同一段尾前实测链头与四个计量。
        segment: 已核实际段号。
        first: 已核该段第一条全局序号。
        prior_root: 从实际前一封档或原 seed 取得的归档根。
        manifest: 同次已核 PREPARE 前后必须一致的 M。
    Returns:
        无。历史 sealed 不推导未留存的原 writer T。
    Raises:
        ValueError: PREPARE 请求/结果或证据前缀不合。
    """
    predecessor = prefix.head
    _history_require(predecessor.ordinal >= first)
    request, _ = _validate_rotation_prepare_receipt_v1(tail)
    expected = _HostStoreReceiptRotationPrepareRequestV1(
        segment_id=segment, first_receipt_ordinal=first,
        pre_writer_epoch=predecessor.ordinal, prior_receipt_sha256=predecessor.receipt_hash,
        prior_canonical_receipt_byte_count=prefix.wrapper_bytes,
        prior_canonical_archive_index_byte_count=prefix.index_bytes,
        prior_operation_member_count=prefix.operation_count, prior_status_member_count=prefix.status_count,
        prior_archive_root_sha256=prior_root, current_activation_manifest_sha256=manifest,
        prior_boot_id=predecessor.boot_id,
    )
    _history_require(request == expected)


def _history_live_segment(
    held: _HeldHostStoreReceiptHistorySnapshotV1, scan: _SegmentScan, lookups: _HistoryLookupV1,
    fold: _WriterBootFold,
) -> None:
    """顺序核验真实物理活段且不按 segment 筛掉异常残留。

    Args:
        held: 实际已固定的物理 SQLite 读根。
        scan: 同一历史前缀已核并进入活段的原 scanner。
        lookups: 从全链产生的受证短定位。
        fold: 同一次全链持久时钟折叠。
    Returns:
        全部活段证据与原 W19 相同；ROTATING 同时核最后 PREPARE。
    Raises:
        ValueError: 任一实际物理索引、回执、前驱、计数或时钟失配。
    """
    writer = held.writer
    count = writer.active_segment_receipt_count
    rotating = writer.receipt_rotation_state == _ROTATION_WRITER_ROTATING
    seen = 0
    with _history_cursor_v1(held) as cursor:
        for raw in cursor.execute(_ROTATION_LIVE_SQL, (count + 1,)):
            held._verify_lifetime()
            seen += 1
            _history_require(seen <= count)
            physical = cast(tuple[HostStoreReceiptScalarV1, ...], raw)
            receipt = _history_read_live_a0(physical, scan)
            ref = _history_receipt_ref(receipt)
            prepare = rotating and seen == count
            lookups.add(ref, finalize=seen == 1 and writer.active_segment_id > 1, prepare=prepare)
            if prepare:
                _history_check_prepare(
                    receipt, _history_prefix_measure(scan), segment=writer.active_segment_id,
                    first=writer.active_segment_first_receipt_ordinal,
                    prior_root=writer.receipt_archive_root_sha256, manifest=writer.activation_manifest_sha256,
                )
                _history_require(writer.last_transaction_sha256 == _host_store_rotation_prepare_transaction_sha256_v1(
                    ref.receipt_sha256, writer.last_clock_monotonic_us,
                ))
            scan.append(receipt, local=seen, wrapper_size=cast(int, physical[_OPEN_APPEND_WRAPPER_COLUMN]))
            scan.require_member_budget()
            fold.observe(scan.head.boot_id, cast(int, receipt.body.fields[_ReceiptKey.COMMITTED_AT_UTC_US]))
            del receipt
    _history_require(seen == count and not fold.boot_invalid and (
        scan.head.ordinal, scan.head.receipt_hash, scan.head.boot_id, fold.current_boot, fold.last_utc_us,
        scan.wrapper_bytes, scan.index_bytes,
    ) == (
        writer.writer_epoch, writer.receipt_chain_head_sha256, writer.boot_id, writer.boot_id,
        writer.last_committed_utc_us, writer.active_segment_canonical_byte_count,
        writer.active_segment_archive_index_byte_count,
    ))
    _history_require(scan.wrapper_bytes + scan.index_bytes
                     + _archive_outer_bytes(count, len(scan.groups[1]), len(scan.groups[2])) <= _MAX_INDEX_BYTES)


def _history_admin_transform(
    original: HostStoreOperationReceiptV1, previous: HostStoreOperationReceiptV1,
    init_result: HostStoreAdminInitializedResultV1, init_raw: bytes, scope_sha: bytes, *,
    ordinal: _AdminTransformOrdinal, previous_bitmap: int,
) -> _HostStoreAdminTransformResultV1:
    """从真实历史 A0 核验一笔 defining ADMIN 与原前驱和 prior bytes。

    Args:
        original: 此阶段的实际原 committed A0。
        previous: 同一全链中的原定义前驱。
        init_result: 已核原 INITIALIZED 业务事实。
        init_raw: 原不变 INIT320 持久字节。
        scope_sha: 当前真实持有的维护范围摘要。
        ordinal: 真实原阶段。
        previous_bitmap: 从 prior defining 链独立查得的位图。
    Returns:
        独立核验全部保留字节和摘要关联后的原结果。
    Raises:
        ValueError: 原阶段、请求、报告、结果或 A0 重新封存不一致。
    """
    fields = original.body.fields
    prior = previous.body.fields
    request = _decode_host_store_admin_transform_request_v1(cast(bytes, fields[_ReceiptKey.CANONICAL_REQUEST_BYTES]))
    result = _decode_host_store_admin_transform_result_v1(_admin_pending_receipt_result_v1(original))
    operation, _, before, after = admin_transform_spec_v1(ordinal)
    prior_raw = _admin_pending_receipt_result_v1(previous)
    prior_manifest = cast(bytes, prior[_ReceiptKey.POST_ACTIVATION_MANIFEST_SHA256])
    previous_sha = bytes.fromhex(previous.receipt_sha256)
    if ordinal == 3 and request.prior_stage_bytes != prior_raw:
        historical = _decode_host_store_admin_transform_readback_v1(request.prior_stage_bytes)
        verify = _HostStoreAdminTransformRequestV1(
            init_result.cutover_execution_id, 2, _ADMIN_VERIFY, scope_sha, init_result.prepared_record_sha256,
            sha256(init_raw).digest(), 1, 2, previous_sha, previous_bitmap, previous_bitmap,
            prior_manifest, prior_manifest, init_raw,
        )
        prior_raw = _admin_pending_readback_v1(verify, historical.current_capability_record_sha256, previous)
    expected = _HostStoreAdminTransformRequestV1(
        init_result.cutover_execution_id, ordinal, _ADMIN_FIRST, scope_sha, init_result.prepared_record_sha256,
        sha256(prior_raw).digest(), 1, ordinal - 1, previous_sha, before, after,
        prior_manifest, result.post_manifest_sha256, prior_raw,
    )
    _history_require(previous_bitmap == before and request == expected and (
        result.execution_id, result.ordinal, result.transform_id, result.prior_stage_result_sha256,
        result.prior_defining_segment, result.prior_defining_ordinal, result.prior_defining_sha256,
        result.pre_bitmap, result.post_bitmap, result.pre_manifest_sha256, result.post_manifest_sha256,
        result.request_sha256, result.prepared_sha256,
    ) == (
        expected.execution_id, ordinal, operation, expected.prior_stage_result_sha256, 1, ordinal - 1,
        previous_sha, before, after, prior_manifest, expected.post_manifest_sha256,
        sha256(_encode_host_store_admin_transform_request_v1(expected)).digest(), expected.prepared_sha256,
    ))
    sample = HostStoreClockSampleV1(
        cast(bytes, fields[_ReceiptKey.POST_BOOT_ID]), cast(int, fields[_ReceiptKey.COMMITTED_AT_UTC_US]),
        result.owner_monotonic_us,
    )
    _history_require(original == HostStoreReceiptArchiveSerializerV1.seal(
        _admin_pending_body_v1(expected, result, previous, sample),
    ))
    return result


def _history_verify_defining(owner: _OwnedHostStoreReceiptHistoryV1) -> None:
    """只把真正的最新 ADMIN 定义链绑定到 W19 的 locator、M、位图。

    Args:
        owner: 已完整验证物理链且尚未交给调用方的同作用域 owner。
    Returns:
        原 epoch0 种子或独立查证的最新定义与持久 W19 相同。
    Raises:
        ValueError: 非原 INIT、变换序列、原报告、M 或定义位置漂移。
    """
    writer = owner.writer
    if writer.writer_epoch == 0:
        _history_require(writer._values() == _SEED and not owner._lookups.ordinals)
        return
    root = owner._lookups.ordinals[0]
    init = owner._read_ref(root).receipt
    initial = _open_append_first_admin_result(init)
    request = decode_host_store_admin_initialize_request_v1(
        cast(bytes, init.body.fields[_ReceiptKey.CANONICAL_REQUEST_BYTES]),
    )
    scope_sha = bytes.fromhex(owner._snapshot._scope.scope.scope_sha256)
    _history_require(root.segment_id == 1 and request.established_scope_sha256 == scope_sha)
    expected = _first_admin_writer_after_v1(init, writer.last_clock_monotonic_us if writer.writer_epoch == 1 else 0)
    previous = init
    init_raw = _admin_pending_receipt_result_v1(init)
    previous_result = None
    for ordinal in (2, 3):
        if len(owner._lookups.ordinals) < ordinal:
            break
        ref = owner._lookups.ordinals[ordinal - 1]
        if ref.operation[0] != _HISTORY_ADMIN_OPERATIONS[ordinal - 1]:
            break
        original = owner._read_ref(ref).receipt
        result = _history_admin_transform(
            original, previous, initial, init_raw, scope_sha,
            ordinal=cast(_AdminTransformOrdinal, ordinal), previous_bitmap=expected.transform_bitmap,
        )
        if previous_result is not None:
            _history_require(previous_result.post_root_sha256 == result.pre_root_sha256
                             and (expected.boot_id != original.body.fields[_ReceiptKey.POST_BOOT_ID]
                                  or result.owner_monotonic_us >= expected.last_clock_monotonic_us))
        expected = _admin_pending_after_writer_v1(expected, original, result)
        previous, previous_result = original, result
    _history_require((
        writer.defining_receipt_segment_id, writer.defining_receipt_ordinal, writer.defining_receipt_sha256,
        writer.transform_bitmap, writer.activation_manifest_sha256,
    ) == (
        expected.defining_receipt_segment_id, expected.defining_receipt_ordinal, expected.defining_receipt_sha256,
        expected.transform_bitmap, expected.activation_manifest_sha256,
    ))
    if writer.writer_epoch == expected.writer_epoch:
        _history_require(writer == expected)


@contextmanager
def _hold_host_store_receipt_history_v1(
    workspace_root: str, *, deadline_monotonic_ns: int,
) -> Iterator[_OwnedHostStoreReceiptHistoryV1]:
    """同一实际 generation/SQLite/FD 寿命中验证全历史后交付私有查找。

    Args:
        workspace_root: 原 broker 的规范实际 workspace。
        deadline_monotonic_ns: 覆盖本次原读取和退出重核的绝对单调截止。
    Yields:
        唯一已完全核验的实际历史 owner。
    Raises:
        ValueError: 实际源、原回执、读根、资源或 ROTATING 证据无法交付。
    """
    with _hold_host_store_receipt_history_snapshot_v1(
        workspace_root, deadline_monotonic_ns=deadline_monotonic_ns,
    ) as held:
        limit = sqlite3.SQLITE_LIMIT_LENGTH
        connection = held._connection
        original_limit = connection.getlimit(limit)
        connection.setlimit(limit, min(original_limit, _HISTORY_SQLITE_ROW_LIMIT))
        try:
            lookups, fold = _HistoryLookupV1(), _WriterBootFold()
            archives, scan = _history_sealed_segments(held, lookups, fold)
            _history_live_segment(held, scan, lookups, fold)
            owner = _OwnedHostStoreReceiptHistoryV1(held, archives, scan, lookups)
            try:
                _history_verify_defining(owner)
                if held.writer.receipt_rotation_state != _ROTATION_WRITER_ROTATING:
                    yield owner
                    return
            finally:
                owner._discard_evidence()
        except (HostStoreOperationReadError, _HostStoreOpenAppendError, _CutoverAdminGuardError):
            raise _HostStoreReceiptHistoryIntegrityError() from None
        except OSError as error:
            if error.errno in (ENOMEM, EMFILE, ENFILE):
                raise _HostStoreReceiptHistoryResourceError() from None
            raise
        finally:
            connection.setlimit(limit, original_limit)
    # 对合法 ROTATING 仍执行 S1 正常物理退出与 inspector FINISH 重核。
    raise _HostStoreReceiptHistoryBusyError("ROTATING")


@dataclass(frozen=True, slots=True, repr=False)
class _FirstSendCaptureDefinerV1:
    """原已核定义 A0 的短定位及当时的 M。"""

    segment_id: int
    ordinal: int
    receipt_sha256: bytes
    operation_id: str
    post_M: bytes


@dataclass(frozen=True, slots=True, repr=False)
class _FirstSendCaptureA0V1:
    """一条原 NO_IO 或 SEND A0 的规范包装、定位和业务前像。"""

    source: _HistoryReceiptSource
    segment_id: int
    segment_receipt_ordinal: int
    ordinal: int
    receipt_sha256: bytes
    operation_id: str
    version: int
    raw_wrapper: bytes
    request_bytes: bytes
    request_sha256: bytes
    result_bytes: bytes
    result_sha256: bytes
    post_writer_epoch: int
    post_business_root_sha256: bytes
    post_activation_manifest_sha256: bytes


@dataclass(frozen=True, slots=True, repr=False)
class _FirstSendCommitCaptureV1:
    """从已健康退出的物理只读根提取的本地原提交事实。"""

    scope_observation: HostSendCommitScopeV1
    definition: tuple[_FirstSendCaptureDefinerV1, ...]
    no_io: _FirstSendCaptureA0V1
    send: _FirstSendCaptureA0V1
    authority: ProviderObservationAuthorityV1
    provider_request_fingerprint: bytes
    first_leaf_bytes: bytes
    first_leaf_sha256: str
    observed_writer_epoch: int
    observed_chain_head_sha256: bytes
    observed_archive_root_sha256: bytes


def _first_send_commit_scope_v1(
    scope: _HeldMaintenanceScope, fence: HostStoreSchemaGenerationFence, writer: WriterRecordV1,
) -> HostSendCommitScopeV1:
    """读取实际 scope、锁 inode 和已查证 W19 的定义。无定义抛原业务错误，物理异常向上传递。"""
    defining_segment, ordinal, digest = (
        writer.defining_receipt_segment_id, writer.defining_receipt_ordinal, writer.defining_receipt_sha256,
    )
    if defining_segment is None or ordinal not in (1, 2, 3) or digest is None:
        raise _HostStoreOpenAppendError()
    if fence._scope != scope.scope:
        raise _HostStoreReceiptHistoryIntegrityError()
    scope.revalidate()
    fence.recheck()
    identity = os.fstat(fence._lock.fd)
    fence.recheck()
    scope.revalidate()
    physical = scope.scope
    return HostSendCommitScopeV1(
        bytes.fromhex(physical.scope_sha256), bytes.fromhex(physical.database_slot_identity_sha256),
        bytes.fromhex(physical.database_observation_identity_sha256), identity.st_dev, identity.st_ino,
        HOST_STORE_USER_VERSION, bytes.fromhex(_V3_CATALOG_SHA256), writer.activation_manifest_sha256,
        writer.transform_bitmap, defining_segment, ordinal, digest,
    )


def _observe_host_store_first_send_origin_v1(
    held: _FirstSendIntentFilesV1, connection: sqlite3.Connection,
) -> HostSendCommitScopeV1:
    """从已注册的实际首叶写根取得本地期待，未持原事务或目录漂移抛 _HostStoreOpenAppendError。"""
    try:
        held.verify_connection(connection, "rw")
        with closing(_tuple_cursor(connection)) as cursor:
            if (
                not connection.in_transaction or cursor.execute("PRAGMA query_only").fetchone() != (0,)
                or cursor.execute("PRAGMA main.user_version").fetchone() != (HOST_STORE_USER_VERSION,)
                or _catalog_sha256(cursor) != _V3_CATALOG_SHA256
            ):
                raise _HostStoreOpenAppendError()
            writer = _open_append_read_writer(cursor)
        observed = _first_send_commit_scope_v1(held.db, held.fence, writer)
        held.verify_connection(connection, "rw")
        return observed
    except (*_FIRST_SEND_BOUNDARY_ERRORS, _HostStoreReceiptHistoryIntegrityError):
        raise _HostStoreOpenAppendError() from None


_FirstSendCaptureTable = Literal["runs", "run_outcome_escrows", "run_provider_receipts"]
_FIRST_SEND_CAPTURE_COLUMNS: dict[_FirstSendCaptureTable, tuple[str, ...]] = {
    "runs": _NO_IO_RUN_COLUMNS,
    "run_outcome_escrows": _NO_IO_ESCROW_COLUMNS,
    "run_provider_receipts": _FIRST_SEND_LEAF_COLUMNS,
}
_FirstSendCaptureKey = int | str
_FIRST_SEND_CAPTURE_LEAF = "run_provider_receipts"
_FIRST_SEND_CAPTURE_META_SQL = {
    # 错型 ordinal 只返回 NULL 见证，禁止在核 storage type 前把损坏的大键物化到 Python。
    table: "SELECT " + (
        "CASE WHEN typeof(request_ordinal)='integer' THEN request_ordinal END AS r, "
        "CASE WHEN typeof(lifecycle_ordinal)='integer' THEN lifecycle_ordinal END AS l"
        if table == _FIRST_SEND_CAPTURE_LEAF else "rowid"
    )
    + ", " + ", ".join(f"typeof({col})" for col in columns) + f" FROM main.{table} WHERE run_id=? LIMIT 2"
    for table, columns in _FIRST_SEND_CAPTURE_COLUMNS.items()
}
_FIRST_SEND_CAPTURE_KEY_SQL = {
    "runs": "rowid=?",
    "run_outcome_escrows": "rowid=?",
    _FIRST_SEND_CAPTURE_LEAF: "run_id=? AND request_ordinal=0 AND lifecycle_ordinal=0",
}
# 固定短结果列名，SQLite 在低限额 prepare 时不会先为长表达式名分配文本。
_FIRST_SEND_CAPTURE_VALUE_SQL = {
    (table, col): f"SELECT {col} AS v FROM main.{table} WHERE {_FIRST_SEND_CAPTURE_KEY_SQL[table]}"
    for table, columns in _FIRST_SEND_CAPTURE_COLUMNS.items() for col in columns
}
_FIRST_SEND_CAPTURE_TEXT_SQL = {
    (table, col): f"SELECT CAST({col} AS BLOB) AS v FROM main.{table} WHERE {_FIRST_SEND_CAPTURE_KEY_SQL[table]}"
    for table, columns in _FIRST_SEND_CAPTURE_COLUMNS.items() for col in columns
}
_FIRST_SEND_CAPTURE_NATIVE_MIN = 32
_FIRST_SEND_RUN_OWNER_PID = _NO_IO_RUN_COLUMNS.index("owner_pid")
_FIRST_SEND_RUN_OWNER_BOOT = _NO_IO_RUN_COLUMNS.index("owner_boot_id")
_FIRST_SEND_CAPTURE_STORAGE = {str: "text", bytes: "blob", int: "integer", float: "real", type(None): "null"}


def _first_send_capture_row_meta_v1(
    cursor: sqlite3.Cursor, table: _FirstSendCaptureTable, run_id: str,
) -> tuple[_FirstSendCaptureKey, tuple[str, ...]]:
    """按原 run 读唯一物理键和各列类型，不取正文；形状不合抛原业务错误。"""
    rows: list[_NoIoRow] = cursor.execute(_FIRST_SEND_CAPTURE_META_SQL[table], (run_id,)).fetchall()
    if len(rows) != 1:
        raise _HostStoreOpenAppendError()
    if table == _FIRST_SEND_CAPTURE_LEAF:
        # 不在初选集中过滤 ordinal，否则会藏掉同 run 的合法后继叶。
        request_ordinal, lifecycle_ordinal, *storage = rows[0]
        if type(request_ordinal) is not int or type(lifecycle_ordinal) is not int or (
            request_ordinal, lifecycle_ordinal
        ) != (0, 0):
            raise _HostStoreOpenAppendError()
        key: _FirstSendCaptureKey = run_id
    else:
        rowid, *storage = rows[0]
        if type(rowid) is not int or not _in_range(rowid, -_I64_MAX - 1, _I64_MAX):
            raise _HostStoreOpenAppendError()
        key = rowid
    if len(storage) != len(_FIRST_SEND_CAPTURE_COLUMNS[table]) or any(type(kind) is not str for kind in storage):
        raise _HostStoreOpenAppendError()
    return key, tuple(cast(list[str], storage))


def _first_send_capture_scalar_v1(
    held: _HeldHostStoreReceiptHistorySnapshotV1, cursor: sqlite3.Cursor,
    sql: str, key: _FirstSendCaptureKey, width: int,
) -> HostStoreReceiptScalarV1 | float:
    """由登记游标按固定单列和物理键限长取原值并恢复限额，业务超限与原生错误各自传播。"""
    held._verify_lifetime()
    connection = held._connection
    limit = sqlite3.SQLITE_LIMIT_LENGTH
    previous = connection.getlimit(limit)
    cap = max(_FIRST_SEND_CAPTURE_NATIVE_MIN, width)
    effective = min(previous, cap)
    try:
        connection.setlimit(limit, effective)
        if connection.getlimit(limit) != effective:
            raise _HostStoreReceiptHistoryIntegrityError()
        try:
            row: _NoIoRow | None = cursor.execute(sql, (key,)).fetchone()
        except sqlite3.DataError as error:
            if error.sqlite_errorcode == sqlite3.SQLITE_TOOBIG and effective == cap:
                raise _HostStoreOpenAppendError() from None
            raise
    finally:
        connection.setlimit(limit, previous)
        if connection.getlimit(limit) != previous:
            raise _HostStoreReceiptHistoryIntegrityError()
    if row is None or len(row) != 1:
        raise _HostStoreOpenAppendError()
    return row[0]


def _first_send_capture_column_v1(
    held: _HeldHostStoreReceiptHistorySnapshotV1, cursor: sqlite3.Cursor, table: _FirstSendCaptureTable,
    key: _FirstSendCaptureKey, encoding: _NativeEncoding, column: str, expected: HostStoreReceiptScalarV1 | float,
) -> HostStoreReceiptScalarV1 | float:
    """按已验类型和期望值宽度取一项实际列，值或编码不合抛原业务错误。"""
    if expected is None:
        return None
    text = type(expected) is str
    expected_value = expected.encode(encoding) if text else expected
    sql = _FIRST_SEND_CAPTURE_TEXT_SQL if text else _FIRST_SEND_CAPTURE_VALUE_SQL
    width = len(expected_value) if type(expected_value) is bytes else _FIRST_SEND_CAPTURE_NATIVE_MIN
    # WITHOUT ROWID 首叶的 TEXT 组合键本身也受本次 native 限额，但数据仍须逐值相等。
    if type(key) is str:
        width = max(width, len(key.encode(encoding)))
    actual = _first_send_capture_scalar_v1(held, cursor, sql[table, column], key, width)
    if type(actual) is not type(expected_value) or actual != expected_value:
        raise _HostStoreOpenAppendError()
    # 比较原编码再解码。REAL 还须保持原 IEEE754 字节。
    if text and type(actual) is bytes:
        return actual.decode(encoding)
    if type(actual) is float and type(expected_value) is float and pack(">d", actual) != pack(">d", expected_value):
        raise _HostStoreOpenAppendError()
    return actual


def _first_send_capture_row_v1(
    held: _HeldHostStoreReceiptHistorySnapshotV1, cursor: sqlite3.Cursor, table: _FirstSendCaptureTable,
    physical: tuple[_FirstSendCaptureKey, tuple[str, ...]], encoding: _NativeEncoding, expected: _NoIoRow,
) -> _NoIoRow:
    """用唯一实际物理键与类型见证逐列取证，保持 NULL 不物化；失配抛原业务错误。"""
    key, storage = physical
    if storage != tuple(_FIRST_SEND_CAPTURE_STORAGE[type(item)] for item in expected):
        raise _HostStoreOpenAppendError()
    return tuple(
        _first_send_capture_column_v1(held, cursor, table, key, encoding, column, value)
        for column, value in zip(_FIRST_SEND_CAPTURE_COLUMNS[table], expected, strict=True)
    )


def _first_send_capture_source_v1(
    held: _HeldHostStoreReceiptHistorySnapshotV1, request: HostStoreFirstSendIntentRequestV1,
    no_io: HostStoreRuntimeSlotReserveRequestV1, original: HostStoreOperationReceiptV1,
    send: HostStoreOperationReceiptV1,
) -> tuple[_FirstSendIntentSourceV1, _NoIoRow]:
    """从同读根取当前实物全列，反证两个操作之间的原物理形状；失配抛原业务错误。"""
    try:
        encoding = _reply_outbox_snapshot_encoding(held)
    except HostStoreOperationReadError:
        raise _HostStoreOpenAppendError() from None
    run_id = request.authority[3]
    with _history_cursor_v1(held) as cursor:
        run_meta = _first_send_capture_row_meta_v1(cursor, "runs", run_id)
        escrow_meta = _first_send_capture_row_meta_v1(cursor, "run_outcome_escrows", run_id)
        leaf_meta = _first_send_capture_row_meta_v1(cursor, "run_provider_receipts", run_id)
        rowid, run_storage = run_meta
        pid, start, boot = _FIRST_SEND_RUN_OWNER_PID, _NO_IO_OWNER_START_INDEX, _FIRST_SEND_RUN_OWNER_BOOT
        if (run_storage[pid], run_storage[start], run_storage[boot]) != ("integer", "real", "text"):
            raise _HostStoreOpenAppendError()
        actual_pid = _first_send_capture_scalar_v1(
            held, cursor, _FIRST_SEND_CAPTURE_VALUE_SQL["runs", _NO_IO_RUN_COLUMNS[pid]], rowid, 8,
        )
        actual_start = _first_send_capture_scalar_v1(
            held, cursor, _FIRST_SEND_CAPTURE_VALUE_SQL["runs", _NO_IO_RUN_COLUMNS[start]], rowid, 8,
        )
        boot_column = _NO_IO_RUN_COLUMNS[boot]
        boot_cap = _native_text_cap(boot_column, _OBSERVATION_ID_CAP, encoding, None)
        actual_boot = _first_send_capture_scalar_v1(
            held, cursor, _FIRST_SEND_CAPTURE_TEXT_SQL["runs", boot_column], rowid, boot_cap,
        )
        if type(actual_pid) is not int or type(actual_start) is not float or type(actual_boot) is not bytes:
            raise _HostStoreOpenAppendError()
        process = OwnerIdentity(actual_pid, actual_start, actual_boot.decode(encoding))
        created = cast(int, original.body.fields[_ReceiptKey.COMMITTED_AT_UTC_US])
        now = cast(int, send.body.fields[_ReceiptKey.COMMITTED_AT_UTC_US])
        before = _runtime_slot_no_io_rows_v1(no_io, process, created)
        expected_leaf = _first_send_physical_leaf_v1(before[1], _first_send_provider_entry_v1(request, now))
        run = _first_send_capture_row_v1(held, cursor, "runs", run_meta, encoding, before[0])
        escrow = _first_send_capture_row_v1(
            held, cursor, "run_outcome_escrows", escrow_meta, encoding, _first_send_escrow_after_v1(before[1], now),
        )
        leaf = _first_send_capture_row_v1(held, cursor, "run_provider_receipts", leaf_meta, encoding, expected_leaf)
    _first_send_verify_no_io_v1(no_io, before, run, original)
    return _FirstSendIntentSourceV1(rows=before, live=(run, escrow), request=no_io, receipt=original), leaf


def _first_send_capture_receipt_v1(scoped: _ScopedHistoryReceiptV1, operation: str) -> _FirstSendCaptureA0V1:
    """在同活 scope 提取所选普通 A0 的原字节和坐标；失配抛原业务错误。"""
    raw = scoped.canonical_bytes
    fields = scoped.receipt.body.fields
    request = cast(bytes, fields[_ReceiptKey.CANONICAL_REQUEST_BYTES])
    result = cast(bytes, fields[_ReceiptKey.CANONICAL_RESULT_BYTES])
    local = cast(int, fields[_ReceiptKey.SEGMENT_RECEIPT_ORDINAL])
    epoch = cast(int, fields[_ReceiptKey.POST_WRITER_EPOCH])
    if (
        not 1 <= len(raw) <= 131072 or not 1 <= len(request) <= 32768 or not 1 <= len(result) <= 65536
        or not _in_range(local, 1, 65536) or not _in_range(epoch, 1, _I64_MAX) or scoped.ordinal != epoch
        or (fields[_ReceiptKey.OPERATION_ID], fields[_ReceiptKey.OPERATION_VERSION],
            fields[_ReceiptKey.OPERATION_CLASS], fields[_ReceiptKey.RESULT_CODE])
        != (operation, 1, "MUTATION", "APPLIED")
    ):
        raise _HostStoreOpenAppendError()
    return _FirstSendCaptureA0V1(
        scoped.source, scoped.segment_id, local, scoped.ordinal, scoped.receipt_sha256, operation, 1, raw,
        request, cast(bytes, fields[_ReceiptKey.REQUEST_SHA256]), result, cast(bytes, fields[_ReceiptKey.RESULT_SHA256]),
        epoch, cast(bytes, fields[_ReceiptKey.POST_BUSINESS_ROOT_SHA256]),
        cast(bytes, fields[_ReceiptKey.POST_ACTIVATION_MANIFEST_SHA256]),
    )


def _first_send_capture_body_v1(
    owner: _OwnedHostStoreReceiptHistoryV1, scope: HostSendCommitScopeV1,
    request: HostStoreFirstSendIntentRequestV1, wire: tuple[bytes, bytes, bytes],
) -> _FirstSendCommitCaptureV1:
    """从一个全历史 owner 定位两条原 A0 和真实首叶，校验后复制本地事实；失配抛原业务错误。"""
    # 在已核短索引上区分业务 locator 失配和后续实际 recheck 故障。
    ordinal, digest = request.no_io_receipt_ordinal, request.no_io_receipt_sha256
    if ordinal > len(owner._lookups.ordinals) or owner._lookups.ordinals[ordinal - 1].receipt_sha256 != digest:
        raise _HostStoreOpenAppendError()
    no_io_scoped = owner.read_ordinal(ordinal, expected_sha256=digest)
    send_scoped = owner.find_operation(_FIRST_SEND_OPERATION, 1, wire[2])
    if no_io_scoped is None or send_scoped is None:
        raise _HostStoreOpenAppendError()
    no_io_a0 = _first_send_capture_receipt_v1(no_io_scoped, _RUNTIME_SLOT_OPERATION)
    send_a0 = _first_send_capture_receipt_v1(send_scoped, _FIRST_SEND_OPERATION)
    if (send_a0.request_bytes, send_a0.request_sha256) != wire[:2] or no_io_a0.ordinal >= send_a0.ordinal:
        raise _HostStoreOpenAppendError()
    try:
        decoded_send = decode_host_store_first_send_intent_request_v1(send_a0.request_bytes)
        decoded_no_io = decode_host_store_runtime_slot_reserve_request_v1(no_io_a0.request_bytes)
        _, _, no_io_semantic = runtime_slot_request_wire_v1(decoded_no_io)
    except ValueError:
        raise _HostStoreOpenAppendError() from None
    indexed_no_io = owner.find_operation(_RUNTIME_SLOT_OPERATION, 1, no_io_semantic)
    if (
        decoded_send != request or decoded_no_io.authority != decoded_send.authority or indexed_no_io is None
        or (indexed_no_io.ordinal, indexed_no_io.receipt_sha256) != (ordinal, digest)
    ):
        raise _HostStoreOpenAppendError()
    try:
        original, leaf = _first_send_capture_source_v1(
            owner._snapshot, decoded_send, decoded_no_io, no_io_scoped.receipt, send_scoped.receipt,
        )
        _first_send_verify_applied_v1(decoded_send, original, leaf, send_scoped.receipt)
    except (UnicodeError, HostStoreOperationReceiptSchemaError, ValueError) as error:
        # 不把原物理 owner 失效和临时限制无法恢复当作业务失配。
        if isinstance(error, (_HostStoreReceiptHistoryBusyError, _HostStoreReceiptHistoryIntegrityError,
                              _HostStoreReceiptHistoryResourceError)):
            raise
        raise _HostStoreOpenAppendError() from None
    writer = owner.writer
    _first_send_verify_head_v1(send_scoped.receipt, writer)
    definition: list[_FirstSendCaptureDefinerV1] = []
    for index in range(1, scope.defining_ordinal + 1):
        ref = owner.read_ordinal(index)
        _history_require(ref is not None)
        assert ref is not None
        fields = ref.receipt.body.fields
        definition.append(_FirstSendCaptureDefinerV1(
            ref.segment_id, ref.ordinal, ref.receipt_sha256, cast(str, fields[_ReceiptKey.OPERATION_ID]),
            cast(bytes, fields[_ReceiptKey.POST_ACTIVATION_MANIFEST_SHA256]),
        ))
    return _FirstSendCommitCaptureV1(
        scope, tuple(definition), no_io_a0, send_a0, decoded_send.authority, decoded_send.provider_request_fingerprint,
        cast(bytes, leaf[18]), cast(str, leaf[19]), writer.writer_epoch,
        writer.receipt_chain_head_sha256, writer.receipt_archive_root_sha256,
    )


def _capture_host_store_first_send_commit_v1(
    workspace_root: str, origin: HostSendCommitScopeV1, request: HostStoreFirstSendIntentRequestV1,
    *, deadline_monotonic_ns: int,
) -> _FirstSendCommitCaptureV1:
    """以原写根观察与精确请求冷读同源提交，只在真实退出重核后返回。

    Args:
        workspace_root: 私有原 broker 规范 workspace。
        origin: 首写前在实际原写根取得的本地观察。
        request: 仍持有的原首叶逻辑请求。
        deadline_monotonic_ns: 包括 SQLite、文件与 fence 退出的绝对截止。
    Returns:
        与原 COMMIT 相符的 detached 本地事实，不包含授权。
    Raises:
        _HostStoreOpenAppendError: 原请求、观察或业务证据失配。
        ValueError: 读根、时限、归档或物理清理失效，保留原分类。
    """
    if type(origin) is not HostSendCommitScopeV1 or type(request) is not HostStoreFirstSendIntentRequestV1:
        raise _HostStoreOpenAppendError()
    try:
        wire = first_send_request_wire_v1(request)
    except ValueError:
        raise _HostStoreOpenAppendError() from None
    captured = None
    with _hold_host_store_receipt_history_v1(workspace_root, deadline_monotonic_ns=deadline_monotonic_ns) as owner:
        held = owner._snapshot
        try:
            current = _first_send_commit_scope_v1(held._scope, held._generation, owner.writer)
            if current != origin:
                raise _HostStoreOpenAppendError()
            captured = _first_send_capture_body_v1(owner, current, request, wire)
        except _HostStoreOpenAppendError:
            # 先让同一个 owner 正常验证退出，物理异常始终有优先权。
            pass
    if captured is None:
        raise _HostStoreOpenAppendError()
    return captured


@dataclass(frozen=True, slots=True, repr=False)
class HostStoreFirstSendCommitCaptureReaderV1:
    """Host 持有原 workspace 和写前范围，冷读后只公开稳定提交字段。"""

    workspace_root: str
    origin: HostSendCommitScopeV1

    def capture(
        self, request: HostStoreFirstSendIntentRequestV1, *, deadline_monotonic_ns: int,
    ) -> HostSendCommitCaptureV1:
        """通过原物理历史 owner 健康退出，再投影为公共 DTO。

        Args:
            request: 同一 Host 原首 SEND 请求。
            deadline_monotonic_ns: 覆盖冷读和物理退出重核的绝对截止。
        Returns:
            与已提交 A0、首叶和写前范围一致的公共事实。
        Raises:
            ValueError: 未提交、原请求失配或历史/物理退出不健康。
            OSError: 原根文件读取失败。
        """
        captured = _capture_host_store_first_send_commit_v1(
            self.workspace_root, self.origin, request, deadline_monotonic_ns=deadline_monotonic_ns,
        )
        leaf = parse_run_provider_receipt_v1(captured.first_leaf_bytes)
        entry = parse_receipt_entry_v1(captured.send.result_bytes)
        return HostSendCommitCaptureV1(
            captured.scope_observation, captured.authority, captured.send.ordinal,
            captured.send.receipt_sha256.hex(), captured.send.request_sha256.hex(),
            captured.send.result_sha256.hex(), captured.send.post_writer_epoch,
            captured.send.post_business_root_sha256.hex(), leaf.request_ordinal, entry.lifecycle_ordinal,
            captured.provider_request_fingerprint.hex(), captured.first_leaf_bytes, captured.first_leaf_sha256,
        )


_REPLY_OUTBOX_FROM = " FROM main.reply_outbox"
_REPLY_OUTBOX_ID: _TextColumn = ("delivery_id", _OBSERVATION_ID_CAP)
_REPLY_OUTBOX_CREATED: _TextColumn = ("created_at", _OBSERVATION_SHORT_TEXT_CAP)
_REPLY_OUTBOX_UPDATED: _TextColumn = ("updated_at", _OBSERVATION_SHORT_TEXT_CAP)
_REPLY_OUTBOX_ORDER = (_REPLY_OUTBOX_UPDATED, _REPLY_OUTBOX_CREATED, _REPLY_OUTBOX_ID)
_REPLY_OUTBOX_TEXT: tuple[_TextColumn, ...] = (
    _REPLY_OUTBOX_ID,
    ("delivery_key", _OBSERVATION_ID_CAP),
    ("session_id", _OBSERVATION_ID_CAP),
    ("scene_name", _OBSERVATION_ID_CAP),
    ("source_run_id", _OBSERVATION_ID_CAP),
    ("reply_content", _OBSERVATION_LONG_TEXT_CAP),
    ("state", _OBSERVATION_SHORT_TEXT_CAP),
    _REPLY_OUTBOX_CREATED,
    _REPLY_OUTBOX_UPDATED,
    ("metadata_json", _OBSERVATION_LONG_TEXT_CAP),
    ("last_error_message", _OUTBOX_ERROR_CAP),
)
_REPLY_OUTBOX_TYPE_SQL = (
    "SELECT rowid, " + ", ".join(f"typeof({column})" for column, _ in _REPLY_OUTBOX_TEXT)
    + ", delivery_attempt_count, typeof(lease_id)" + _REPLY_OUTBOX_FROM
)
_REPLY_OUTBOX_FIELD_SQL = {
    column: f"SELECT CAST({column} AS BLOB){_REPLY_OUTBOX_FROM} WHERE rowid=?"
    for column, _ in _REPLY_OUTBOX_TEXT
}
_REPLY_OUTBOX_SORT_TYPES_SQL = (
    "SELECT rowid, " + ", ".join(f"typeof({column})" for column, _ in _REPLY_OUTBOX_ORDER) + _REPLY_OUTBOX_FROM
)
_REPLY_OUTBOX_NATIVE_ORDER = (
    " ORDER BY updated_at COLLATE BINARY DESC, created_at COLLATE BINARY DESC, delivery_id COLLATE BINARY ASC"
)
_REPLY_OUTBOX_ROWID_MIN = -_I64_MAX - 1
_REPLY_OUTBOX_HAS_LEASE = (
    ReplyOutboxState.DELIVERY_IN_PROGRESS.value,
    ReplyOutboxState.DELIVERED.value,
    ReplyOutboxState.FAILED_TERMINAL.value,
)


def _reply_outbox_snapshot_encoding(held: _HeldHostStoreReceiptHistorySnapshotV1) -> _NativeEncoding:
    """用同一读根的登记游标确认真实 SQLite TEXT 编码。

    Args:
        held: 活动的同一物理快照。
    Returns:
        该数据库实际使用的确定编码。
    Raises:
        HostStoreOperationReadError: 已验证目录的编码不能解释。
        sqlite3.Error: 真实 SQLite 查询失败。
    """
    with _history_cursor_v1(held) as cursor:
        row: _PhysicalRow | None = cursor.execute("PRAGMA main.encoding").fetchone()
    if row is not None and len(row) == 1 and type(row[0]) is str:
        encoding = _ENCODING_NAMES.get(row[0])
        if encoding in ("utf-8", "utf-16-le", "utf-16-be"):
            return encoding
    raise HostStoreOperationReadError("SCHEMA_DRIFT")


def _reply_outbox_required_text(text: str | None) -> str:
    """收窄已验物理 TEXT 的类型。

    Args:
        text: SQL 物理投影已按实际库编码读回的文本。
    Returns:
        未改写的原文本。
    Raises:
        HostStoreOperationReadError: 必填 TEXT 没有值。
    """
    if text is None:
        raise HostStoreOperationReadError("SCHEMA_DRIFT")
    return text


def _reply_outbox_rowid(value: HostStoreReadScalarV1 | float) -> int:
    """确认原 SQLite 物理行号，保留 signed 64-bit 原域。

    Args:
        value: 固定查询选择的实际 rowid。
    Returns:
        同一快照下的确切物理行号。
    Raises:
        HostStoreOperationReadError: 真实值类型或大小不合。
    """
    if type(value) is not int or not _in_range(value, _REPLY_OUTBOX_ROWID_MIN, _I64_MAX):
        raise HostStoreOperationReadError("SCHEMA_DRIFT")
    return value


def _reply_outbox_bounded_text(
    held: _HeldHostStoreReceiptHistorySnapshotV1, cursor: sqlite3.Cursor, rowid: int,
    column: _TextColumn, storage: HostStoreReadScalarV1 | float, encoding: _NativeEncoding,
) -> str:
    """在 SQLite 取出原数据之前，给固定单列施加原生 byte 上界。

    Args:
        held: 本次实际 S1 活读根。
        cursor: 同一读根登记的真实字段读取游标。
        rowid: 同快照窄查询已经选中的原物理行。
        column: 代码内冻结的公开列与 UTF-8 宽度。
        storage: 原限额下只取 typeof 得到的真实存储见证。
        encoding: 本次原主库物理编码。
    Returns:
        逐字段译回的原始合法 TEXT。
    Raises:
        HostStoreOperationReadError: 真实类型、原生宽度或 UTF-8 内容失配。
        ValueError: 不能复原本次 SQLite 连接的先前限额。
        sqlite3.Error: 原 SQLite 查询、恢复或较低环境限额故障。
    """
    _schema_require(type(storage) is str and storage == "text")
    held._verify_lifetime()
    con = held._connection
    limit = sqlite3.SQLITE_LIMIT_LENGTH
    previous = con.getlimit(limit)
    cap = _native_text_cap(*column, encoding, None)
    effective = min(previous, cap)
    # 低限额期间只运行这个固定单列语句，避免旧 SQLite 把附带列计入中间记录。
    try:
        con.setlimit(limit, effective)
        if con.getlimit(limit) != effective:
            raise _HostStoreReceiptHistoryIntegrityError()
        try:
            actual: _PhysicalRow | None = cursor.execute(_REPLY_OUTBOX_FIELD_SQL[column[0]], (rowid,)).fetchone()
        except sqlite3.DataError as error:
            if error.sqlite_errorcode == sqlite3.SQLITE_TOOBIG and effective == cap:
                raise HostStoreOperationReadError("SCHEMA_DRIFT") from None
            raise
    finally:
        con.setlimit(limit, previous)
        if con.getlimit(limit) != previous:
            raise _HostStoreReceiptHistoryIntegrityError()

    if actual is None or len(actual) != 1 or type(actual[0]) is not bytes:
        raise HostStoreOperationReadError("SCHEMA_DRIFT")
    raw = actual[0]
    (text,) = _read_physical_texts((storage, len(raw), raw), (column,), encoding, nullable_indexes=frozenset())
    return _reply_outbox_required_text(text)


def _reply_outbox_physical_row(
    held: _HeldHostStoreReceiptHistorySnapshotV1, cursor: sqlite3.Cursor, row: _PhysicalRow, encoding: _NativeEncoding,
) -> ReplyOutboxReadRowV1:
    """按物理类型见证和逐一有界的原字节构造公开行。

    Args:
        held: 已选中同一物理行的实际读根。
        cursor: 同根实际登记游标。
        row: 原 rowid、十一项 TEXT 类型、原计数与租约类型。
        encoding: 同次 SQLite 快照的已核物理编码。
    Returns:
        原业务十二项，包括公开交付上下文。
    Raises:
        HostStoreOperationReadError: 原列类型、宽度、租约类型或 JSON 漂移。
        sqlite3.Error: 原 SQLite 单列查询或恢复限额失败。
    """
    _schema_require(len(row) == 1 + len(_REPLY_OUTBOX_TEXT) + 2)
    rowid = _reply_outbox_rowid(row[0])
    attempts, lease_storage = row[-2:]
    if type(attempts) is not int or type(lease_storage) is not str:
        raise HostStoreOperationReadError("SCHEMA_DRIFT")
    values = tuple(
        _reply_outbox_bounded_text(held, cursor, rowid, column, storage, encoding)
        for column, storage in zip(_REPLY_OUTBOX_TEXT[:-1], row[1:-3], strict=True)
    )
    delivery_id, key, session, scene, run_id, content, state, created, updated, metadata = values
    _schema_require(lease_storage == ("text" if state in _REPLY_OUTBOX_HAS_LEASE else "null"))
    error_type = row[-3]
    error = None if error_type == "null" else _reply_outbox_bounded_text(
        held, cursor, rowid, _REPLY_OUTBOX_TEXT[-1], error_type, encoding,
    )
    return ReplyOutboxReadRowV1(
        delivery_id, key, session, scene, run_id, content, state, attempts, error,
        created, updated, _read_delivery_metadata(metadata),
    )


def _read_reply_outbox_v1(
    held: _HeldHostStoreReceiptHistorySnapshotV1, request: HostStoreReplyOutboxReadRequestV1,
) -> bytes:
    """在已核同一快照中按一个精确选择读取零或一条公开记录。

    Args:
        held: 已拥有目录、代际、读事务与 W19 的原快照。
        request: 经过固定 READ decoder 的原 ID 或原业务 key。
    Returns:
        精确单读编码与同一 W19 观察。
    Raises:
        HostStoreOperationReadError: 选中行或查询匹配不成立，或响应超限。
        sqlite3.Error: 真实 SQLite 查询失败。
    """
    encoding = _reply_outbox_snapshot_encoding(held)
    by_id = isinstance(request, HostStoreReplyOutboxReadByIdRequestV1)
    if by_id:
        lookup, clause = request.delivery_id, " WHERE delivery_id COLLATE BINARY=? LIMIT 2"
    else:
        lookup, clause = request.delivery_key, " WHERE delivery_key COLLATE BINARY=? LIMIT 2"
    records: tuple[ReplyOutboxReadRowV1, ...] = ()
    with _history_cursor_v1(held) as cursor:
        row = _selected_one(cursor.execute(_REPLY_OUTBOX_TYPE_SQL + clause, (lookup,)))
        if row is not None:
            record = _reply_outbox_physical_row(held, cursor, row, encoding)
            _schema_require(lookup == (record.delivery_id if by_id else record.delivery_key))
            records = (record,)
    writer = held.writer
    return _pack_reply_outbox_observation_v1(
        records, len(records), writer.writer_epoch, writer.receipt_chain_head_sha256, maximum=1,
    )


def _reply_outbox_list_filter(request: HostStoreReplyOutboxListRequestV1) -> tuple[str, tuple[str, ...]]:
    """把独立可缺席的三个筛选值绑定给同一原 SQL 选择。

    Args:
        request: 经过固定 LIST decoder 的三项。
    Returns:
        只用固定列名拼成的谓词和严格原值参数。
    Raises:
        无。
    """
    clauses: list[str] = []
    parameters: list[str] = []
    for column, value in (
        ("session_id", request.session_id), ("scene_name", request.scene_name), ("state", request.state),
    ):
        if value is not None:
            clauses.append(f"{column} COLLATE BINARY=?")
            parameters.append(value)
    return (" WHERE " + " AND ".join(clauses) if clauses else ""), tuple(parameters)


def _reply_outbox_precheck_sort(
    held: _HeldHostStoreReceiptHistorySnapshotV1, encoding: _NativeEncoding,
    filters: str, parameters: tuple[str, ...], count: int,
) -> None:
    """在原生排序前，窄读同一已选集合的每项排序键。

    Args:
        held: 原物理读根及固定 SQLite 快照。
        encoding: 同次读到的实际数据库编码。
        filters: 三个封闭条件生成的固定片段。
        parameters: 同次原始筛选实参。
        count: 同一真正已选集合的预期精确数量。
    Returns:
        无。选中集合的三项键均已按字段限额核对。
    Raises:
        HostStoreOperationReadError: 任何排序键缺失、类型、宽度、编码或计数漂移。
        sqlite3.Error: 原 SQLite 读取或收尾失败。
    """
    seen = 0
    with _history_cursor_v1(held) as types, _history_cursor_v1(held) as fields:
        types.execute(_REPLY_OUTBOX_SORT_TYPES_SQL + filters + _LIMIT_LIST, parameters)
        while (actual := types.fetchone()) is not None:
            held._verify_lifetime()
            row: _PhysicalRow = actual
            _schema_require(len(row) == 1 + len(_REPLY_OUTBOX_ORDER) and seen < count)
            rowid = _reply_outbox_rowid(row[0])
            for column, storage in zip(_REPLY_OUTBOX_ORDER, row[1:], strict=True):
                _reply_outbox_bounded_text(held, fields, rowid, column, storage, encoding)
            seen += 1
    _schema_require(seen == count)


def _reply_outbox_list_rows(
    held: _HeldHostStoreReceiptHistorySnapshotV1, encoding: _NativeEncoding,
    filters: str, parameters: tuple[str, ...],
) -> Generator[ReplyOutboxReadRowV1, None, None]:
    """用登记的排序和单行游标流式读取，保持原 SQL 的 BINARY 顺序。

    Args:
        held: 原持有的同一快照及 SQLite 根。
        encoding: 已核实的原生编码。
        filters: 本次已解析 LIST 的封闭筛选片段。
        parameters: 共享给计数、排序、回读查询的原始筛选值。
    Yields:
        逐条读取的公开行。
    Raises:
        HostStoreOperationReadError: 排序 witness 或精确实体选中漂移。
        sqlite3.Error: 原生查询或关闭失败。
    """
    row_sql = _REPLY_OUTBOX_TYPE_SQL + (
        filters + " AND " if filters else " WHERE "
    ) + "rowid=? LIMIT 2"
    # 已在同一快照预核完全相同的选中集合，SQLite 只用原有界 TEXT 键排序。
    order_sql = "SELECT rowid" + _REPLY_OUTBOX_FROM + filters + _REPLY_OUTBOX_NATIVE_ORDER + _LIMIT_LIST
    with _history_cursor_v1(held) as keys, _history_cursor_v1(held) as rows:
        keys.execute(order_sql, parameters)
        while (key_row := keys.fetchone()) is not None:
            key: _PhysicalRow = key_row
            _schema_require(len(key) == 1)
            rowid = _reply_outbox_rowid(key[0])
            row = _selected_one(rows.execute(row_sql, (*parameters, rowid)))
            if row is None or _reply_outbox_rowid(row[0]) != rowid:
                raise HostStoreOperationReadError("SCHEMA_DRIFT")
            yield _reply_outbox_physical_row(held, rows, row, encoding)


def _list_reply_outbox_v1(
    held: _HeldHostStoreReceiptHistorySnapshotV1, request: HostStoreReplyOutboxListRequestV1,
) -> bytes:
    """测有界计数，再从同一快照流式完成整个公开列表。

    Args:
        held: 已拥有目录、代际、读事务与 W19 的原快照。
        request: 已解析的三个独立可缺席筛选项。
    Returns:
        完整列表、精确数组根和同一 W19 观察。
    Raises:
        HostStoreOperationReadError: 物理形状、计数、根或容量不合。
        sqlite3.Error: 原生查询失败。
    """
    encoding = _reply_outbox_snapshot_encoding(held)
    filters, parameters = _reply_outbox_list_filter(request)
    count_sql = "SELECT COUNT(*) FROM (SELECT 1" + _REPLY_OUTBOX_FROM + filters + _LIMIT_LIST + ")"
    with _history_cursor_v1(held) as cursor:
        count = _observed_count(cursor.execute(count_sql, parameters), maximum=_OBSERVATION_LIST_CAP)
    _reply_outbox_precheck_sort(held, encoding, filters, parameters, count)
    writer = held.writer
    with closing(_HistoryIterationV1(held, _reply_outbox_list_rows(held, encoding, filters, parameters))) as records:
        return _pack_reply_outbox_observation_v1(
            records, count, writer.writer_epoch, writer.receipt_chain_head_sha256, maximum=_OBSERVATION_LIST_CAP,
        )


def _observe_reply_outbox_snapshot_v1(
    workspace_root: str, request: HostStoreReplyOutboxReadRequestV1 | HostStoreReplyOutboxListRequestV1,
    *, deadline_monotonic_ns: int,
) -> bytes:
    """仅在原物理读根健康退出后交付完整结果或固定域错误。

    Args:
        workspace_root: 当前 broker 绑定的真实 workspace。
        request: 两个固定入口之一提前解码的闭合请求。
        deadline_monotonic_ns: 覆盖读取及原物理退出的单调截止。
    Returns:
        本次真实快照的完整规范响应。
    Raises:
        HostStoreOperationReadError: 原读根正常结束后确认的固定业务错误。
        ValueError: 原物理读根、锁、进程或收尾故障，优先于业务错误。
    """
    failure: HostStoreOperationReadErrorCode | None = None
    result: bytes | None = None
    with _hold_host_store_receipt_history_snapshot_v1(
        workspace_root, deadline_monotonic_ns=deadline_monotonic_ns,
    ) as held:
        try:
            if isinstance(request, HostStoreReplyOutboxListRequestV1):
                result = _list_reply_outbox_v1(held, request)
            else:
                result = _read_reply_outbox_v1(held, request)
        except HostStoreOperationReadError as error:
            # 只留闭合诊断；原 S1 仍执行退出重核并保留任何物理错误的优先权。
            match error.code:
                case ("INVALID_REQUEST" | "SCHEMA_DRIFT" | "INTERNAL_INTEGRITY") as code:
                    failure = code
                case _:
                    raise _HostStoreReceiptHistoryIntegrityError() from None
    if failure is not None:
        raise HostStoreOperationReadError(failure) from None
    if result is None:
        raise _HostStoreReceiptHistoryIntegrityError()
    return result


def _observe_host_store_reply_outbox_read_v1(
    workspace_root: str, request_bytes: bytes, *, deadline_monotonic_ns: int,
) -> bytes:
    """解析 READ 的完整规范请求，再读取原物理工作区。

    Args:
        workspace_root: 真实的已绑定工作区。
        request_bytes: 固定 READ 字节入口。
        deadline_monotonic_ns: 原单调截止。
    Returns:
        同一快照零或一条安全公开记录的规范响应。
    Raises:
        HostStoreOperationReadError: 请求、业务行或响应错误。
        ValueError: 原物理读根故障。
    """
    request = decode_host_store_reply_outbox_read_request_v1(request_bytes)
    return _observe_reply_outbox_snapshot_v1(workspace_root, request, deadline_monotonic_ns=deadline_monotonic_ns)


def _observe_host_store_reply_outbox_list_v1(
    workspace_root: str, request_bytes: bytes, *, deadline_monotonic_ns: int,
) -> bytes:
    """解析 LIST 的完整规范请求，再读取原物理工作区。

    Args:
        workspace_root: 真实的已绑定工作区。
        request_bytes: 固定 LIST 字节入口。
        deadline_monotonic_ns: 原单调截止。
    Returns:
        同一快照原有序安全公开集合的规范响应。
    Raises:
        HostStoreOperationReadError: 请求、业务行或响应错误。
        ValueError: 原物理读根故障。
    """
    request = decode_host_store_reply_outbox_list_request_v1(request_bytes)
    return _observe_reply_outbox_snapshot_v1(workspace_root, request, deadline_monotonic_ns=deadline_monotonic_ns)
