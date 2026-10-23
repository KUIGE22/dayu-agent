"""原生文件历史 operation 的严格 JSON codec 与固定目录持久 owner。

此模块只处理已冻结的本地证据；物理 S3 成功和 FS 提交由后续专用入口证明。
"""

from __future__ import annotations

import asyncio
import errno
import hashlib
import json
import os
import re
import stat
import threading
from datetime import datetime, timedelta, timezone
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO, TypeGuard
from enum import Enum
from uuid import UUID, uuid4

from dayu.fins.domain.evidence_locator import JsonValue
from dayu.fins.domain.file_metadata import decode_file_metadata, validate_file_name
from dayu.fins.domain.file_metadata import decode_native_file_reference, encode_native_file_reference
from dayu.fins.domain.file_history import (
    NativeDeleteIntent,
    NativeFileLocationKind,
    NativeFileVersionRecordV1,
    NativeFileVersionReference,
    NativeHistoryConflict,
    NativeHistoryError,
    NativeHistoryErrorCode,
    NativeHistoryOperationV1,
    NativeHistoryPolicy,
    NativeMetadataAssignment,
    NativeMetadataManifestEntry,
    NativeOperationState,
    NativePublishIntent,
    NativeReadAttempt,
    NativeReadBudget,
    NativeReadOutcome,
    NativeReadLimits,
    NativeReadReservation,
    NativeVersionReadSpec,
    NativeTargetState,
    decode_native_record,
    encode_native_policy,
    encode_native_record,
    has_bounded_json_depth,
    native_policy_sha256,
    native_record_sha256,
)
from dayu.fins.storage.native_history_records import NativeHistoryRecordStore
from dayu.fins.ticker_normalization import try_normalize_ticker

if TYPE_CHECKING:
    from ._fs_storage_infra import _FsStorageInfra
    from ._native_history_recovery import _NativeReadRecoveryState

from .s3_native_versions import _NativeReadExecution
from dayu.fins.domain.file_history import StagedNativeObject, CopiedNativeObject
from dayu.fins.domain.document_models import BatchToken

_SCHEMA = "dayu.fins.native-history-operation"
_MAX_I64 = (1 << 63) - 1
_MAX_POLICY_ENTRIES = 4096
_POLICY_BYTES = 65_536
_OPERATION_ID = re.compile(r"[0-9a-f]{32}\Z")
_DOCUMENT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*\Z")
_STRUCTURAL_ROOTS = frozenset({"filings", "materials", "processed"})
_POLICY_FINAL = re.compile(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.json\Z")
_POLICY_TEMP = re.compile(
    r"\.([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\.json\.[A-Za-z0-9_-]{8}\.tmp\Z"
)
_TOP_KEYS = frozenset(
    {
        "schema",
        "version",
        "operation_id",
        "ticker",
        "repository_id",
        "store_id",
        "policy_id",
        "policy_sha256",
        "created_at",
        "state",
        "targets_frozen",
        "targets",
        "delete_targets",
        "read_attempts",
        "before_target_exists",
        "before_manifest",
        "prepared_manifest",
        "after_manifest",
        "assignments",
    }
)
_TARGET_KEYS = frozenset(
    {
        "target_id",
        "file_version_id",
        "final_key",
        "staging_key",
        "raw_sha256",
        "byte_length",
        "content_type",
        "metadata",
        "recorded_at",
        "retain_until",
        "location_kind",
        "target_state",
        "staging_version_id",
        "final_version_id",
        "record_candidate",
        "failure_code",
    }
)
_DELETE_KEYS = frozenset({"final_key", "prior_reference"})
_ATTEMPT_KEYS = frozenset(
    {"ordinal", "read_id", "target_id", "file_reference", "reserved_bytes", "outcome", "actual_received_bytes"}
)
_MANIFEST_KEYS = frozenset({"relative_path", "byte_length", "raw_sha256"})
_ASSIGNMENT_KEYS = frozenset({"target_id", "metadata_relative_path", "filename", "reference"})
_REFERENCE_KEYS = frozenset({"repository_id", "file_version_id", "record_sha256"})
_CLEANUP_UNCERTAIN_NOTE = "native history owned resource cleanup was not confirmed"


def _is_control_flow_error(error: BaseException) -> bool:
    """判定必须保留身份的取消或进程控制流。

    Args:
        error: 主操作或清理错误。
    Returns:
        是否为取消、中断、退出或生成器关闭。
    Raises:
        无。
    """

    return isinstance(error, (asyncio.CancelledError, KeyboardInterrupt, SystemExit, GeneratorExit))


def _merge_cleanup_error(primary: BaseException | None, cleanup: BaseException) -> BaseException:
    """遵循 S1 控制流优先级合并清理错误，并标记资源关闭不确定。

    Args:
        primary: 已有主错误或空值。
        cleanup: 本次资源清理错误。
    Returns:
        应继续传播的原始异常对象。
    Raises:
        无。
    """

    if primary is None:
        selected = cleanup
    elif not _is_control_flow_error(primary) and _is_control_flow_error(cleanup):
        cleanup.add_note("native history operation failed before cleanup control flow")
        selected = cleanup
    else:
        primary.add_note("native history cleanup also failed")
        selected = primary
    selected.add_note(_CLEANUP_UNCERTAIN_NOTE)
    return selected


def _begin_failure_is_uncertain(error: BaseException) -> bool:
    """区分纯结构拒绝与 begin 的资源/控制流不确定。

    Args:
        error: begin 准备阶段原样传播的错误。
    Returns:
        当前 owner 是否必须不可逆 poison。
    Raises:
        无。
    """

    if not isinstance(error, NativeHistoryError):
        return True
    try:
        # BaseException 的 notes 仅在 add_note 后出生；这里不改变异常身份。
        return _CLEANUP_UNCERTAIN_NOTE in error.__notes__
    except AttributeError:
        return False


def _invalid() -> NativeHistoryError:
    """建立无数据回显的无效记录错误。

    Args:
        无。
    Returns:
        固定错误。
    Raises:
        无。
    """

    return NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)


def _capacity() -> NativeHistoryError:
    """建立无数据回显的容量错误。

    Args:
        无。
    Returns:
        固定错误。
    Raises:
        无。
    """

    return NativeHistoryError(NativeHistoryErrorCode.CAPACITY)


def _is_object(value: JsonValue) -> TypeGuard[dict[str, JsonValue]]:
    """判定 JSON 对象的具体容器类型。

    Args:
        value: JSON 值。
    Returns:
        是否为字符串键字典。
    Raises:
        无。
    """

    return isinstance(value, dict) and all(isinstance(key, str) for key in value)


def _is_array(value: JsonValue) -> TypeGuard[list[JsonValue]]:
    """判定 JSON 数组的具体容器类型。

    Args:
        value: JSON 值。
    Returns:
        是否为列表。
    Raises:
        无。
    """

    return isinstance(value, list)


def _object(value: JsonValue, keys: frozenset[str]) -> dict[str, JsonValue]:
    """要求 exact-key JSON 对象。

    Args:
        value: JSON 值。
        keys: 允许键全集。
    Returns:
        已校验对象。
    Raises:
        NativeHistoryError: 类型或键集合不符。
    """

    if not _is_object(value) or frozenset(value) != keys:
        raise _invalid()
    return value


def _array(value: JsonValue) -> list[JsonValue]:
    """要求 JSON 数组。

    Args:
        value: JSON 值。
    Returns:
        已校验列表。
    Raises:
        NativeHistoryError: 值不是数组。
    """

    if not _is_array(value):
        raise _invalid()
    return value


def _string(value: JsonValue) -> str:
    """要求精确字符串。

    Args:
        value: JSON 值。
    Returns:
        字符串。
    Raises:
        NativeHistoryError: 类型不符。
    """

    if type(value) is not str:
        raise _invalid()
    return value


def _nullable_string(value: JsonValue) -> str | None:
    """要求字符串或 null。

    Args:
        value: JSON 值。
    Returns:
        字符串或空值。
    Raises:
        NativeHistoryError: 类型不符。
    """

    return None if value is None else _string(value)


def _integer(value: JsonValue) -> int:
    """要求非 bool 的精确 JSON 整数。

    Args:
        value: JSON 值。
    Returns:
        整数。
    Raises:
        NativeHistoryError: 类型不符。
    """

    if type(value) is not int:
        raise _invalid()
    return value


def _nullable_integer(value: JsonValue) -> int | None:
    """要求精确整数或 null。

    Args:
        value: JSON 值。
    Returns:
        整数或空值。
    Raises:
        NativeHistoryError: 类型不符。
    """

    return None if value is None else _integer(value)


def _boolean(value: JsonValue) -> bool:
    """要求精确 JSON 布尔值。

    Args:
        value: JSON 值。
    Returns:
        布尔值。
    Raises:
        NativeHistoryError: 类型不符。
    """

    if type(value) is not bool:
        raise _invalid()
    return value


def _uuid(value: JsonValue) -> UUID:
    """解析 canonical 非 nil UUID。

    Args:
        value: JSON 值。
    Returns:
        UUID。
    Raises:
        NativeHistoryError: UUID 不规范。
    """

    raw = _string(value)
    try:
        parsed = UUID(raw)
    except ValueError as exc:
        raise _invalid() from exc
    if parsed.int == 0 or str(parsed) != raw:
        raise _invalid()
    return parsed


def _nullable_uuid(value: JsonValue) -> UUID | None:
    """解析 UUID 或 null。

    Args:
        value: JSON 值。
    Returns:
        UUID 或空值。
    Raises:
        NativeHistoryError: UUID 不规范。
    """

    return None if value is None else _uuid(value)


def _timestamp(value: JsonValue) -> datetime:
    """解析固定六位微秒 UTC 时间戳。

    Args:
        value: JSON 值。
    Returns:
        UTC 时间。
    Raises:
        NativeHistoryError: 时间戳不规范。
    """

    raw = _string(value)
    try:
        parsed = datetime.strptime(raw, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise _invalid() from exc
    if parsed.strftime("%Y-%m-%dT%H:%M:%S.%fZ") != raw:
        raise _invalid()
    return parsed


def _timestamp_text(value: datetime) -> str:
    """写出固定六位微秒 UTC 时间戳。

    Args:
        value: 带时区时间。
    Returns:
        规范文本。
    Raises:
        NativeHistoryError: 时间不可编码。
    """

    if not isinstance(value, datetime) or value.tzinfo is None:
        raise _invalid()
    try:
        return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    except (OverflowError, ValueError) as exc:
        raise _invalid() from exc


def _unique_pairs(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    """构造拒绝重复键的 JSON 对象。

    Args:
        pairs: 解析器返回的键值对。
    Returns:
        唯一键字典。
    Raises:
        ValueError: 发现重复键。
    """

    result: dict[str, JsonValue] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    """拒绝 NaN 与 Infinity 扩展常量。

    Args:
        value: 扩展常量文本。
    Returns:
        不返回。
    Raises:
        ValueError: 始终拒绝。
    """

    raise ValueError(value)


def _nodes(value: JsonValue) -> int:
    """计算 JSON 容器、键及叶节点数量。

    Args:
        value: 已有深度界限的 JSON 值。
    Returns:
        节点数量。
    Raises:
        无。
    """

    if _is_object(value):
        return 1 + sum(1 + _nodes(child) for child in value.values())
    if _is_array(value):
        return 1 + sum(_nodes(child) for child in value)
    return 1


def _parse(raw: bytes, byte_cap: int, node_cap: int) -> dict[str, JsonValue]:
    """以大小、深度、节点上限解析唯一 JSON 对象。

    Args:
        raw: 原始字节。
        byte_cap: 字节上限。
        node_cap: 节点上限。
    Returns:
        未信任的顶层对象。
    Raises:
        NativeHistoryError: 编码、结构或容量非法。
    """

    if not isinstance(raw, bytes) or len(raw) > byte_cap:
        raise _capacity()
    try:
        source = raw.decode("utf-8", errors="strict")
        if not has_bounded_json_depth(source, 10):
            raise _invalid()
        value: JsonValue = json.loads(source, object_pairs_hook=_unique_pairs, parse_constant=_reject_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise _invalid() from exc
    if not _is_object(value) or _nodes(value) > node_cap:
        raise _capacity()
    return value


def _dump(value: JsonValue) -> bytes:
    """生成无尾换行的 canonical UTF-8 JSON。

    Args:
        value: 已受 schema 限制的 JSON 值。
    Returns:
        规范字节。
    Raises:
        NativeHistoryError: 编码失败。
    """

    try:
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode(
            "utf-8"
        )
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise _invalid() from exc


def _reference_json(reference: NativeFileVersionReference) -> dict[str, JsonValue]:
    """编码无路径版本引用。

    Args:
        reference: 强类型引用。
    Returns:
        exact-key JSON 对象。
    Raises:
        无。
    """

    return {
        "repository_id": str(reference.repository_id),
        "file_version_id": str(reference.file_version_id),
        "record_sha256": reference.record_sha256,
    }


def _reference(value: JsonValue) -> NativeFileVersionReference:
    """解码 exact-key 版本引用。

    Args:
        value: JSON 值。
    Returns:
        强类型引用。
    Raises:
        NativeHistoryError: 字段非法。
    """

    data = _object(value, _REFERENCE_KEYS)
    return NativeFileVersionReference(
        repository_id=_uuid(data["repository_id"]),
        file_version_id=_uuid(data["file_version_id"]),
        record_sha256=_string(data["record_sha256"]),
    )


def _record_json(record: NativeFileVersionRecordV1) -> JsonValue:
    """复用 S1 exact record 编码构造嵌套候选。

    Args:
        record: S1 记录值。
    Returns:
        嵌套 JSON 值。
    Raises:
        NativeHistoryError: S1 编码失败。
    """

    value: JsonValue = json.loads(encode_native_record(record).decode("utf-8"))
    return value


def _record(value: JsonValue) -> NativeFileVersionRecordV1:
    """按 S1 exact record 规则解码嵌套候选。

    Args:
        value: JSON 值。
    Returns:
        强类型记录。
    Raises:
        NativeHistoryError: 字段非法。
    """

    if not _is_object(value):
        raise _invalid()
    return decode_native_record(_dump(value))


def _target_json(target: NativePublishIntent) -> dict[str, JsonValue]:
    """编码完整发布 target。

    Args:
        target: 强类型意图。
    Returns:
        exact-key JSON 对象。
    Raises:
        NativeHistoryError: 嵌套 record 无效。
    """

    return {
        "target_id": str(target.target_id),
        "file_version_id": str(target.file_version_id),
        "final_key": target.final_key,
        "staging_key": target.staging_key,
        "raw_sha256": target.raw_sha256,
        "byte_length": target.byte_length,
        "content_type": target.content_type,
        "metadata": dict(target.metadata),
        "recorded_at": _timestamp_text(target.recorded_at),
        "retain_until": _timestamp_text(target.retain_until),
        "location_kind": target.location_kind.value,
        "target_state": target.target_state.value,
        "staging_version_id": target.staging_version_id,
        "final_version_id": target.final_version_id,
        "record_candidate": None if target.record_candidate is None else _record_json(target.record_candidate),
        "failure_code": None if target.failure_code is None else target.failure_code.value,
    }


def _target(value: JsonValue) -> NativePublishIntent:
    """解码完整发布 target。

    Args:
        value: JSON 值。
    Returns:
        强类型意图。
    Raises:
        NativeHistoryError: 字段或状态非法。
    """

    data = _object(value, _TARGET_KEYS)
    metadata_raw = data["metadata"]
    if not _is_object(metadata_raw):
        raise _invalid()
    metadata: dict[str, str] = {key: _string(item) for key, item in metadata_raw.items()}
    try:
        location_kind = NativeFileLocationKind(_string(data["location_kind"]))
        target_state = NativeTargetState(_string(data["target_state"]))
        failure_raw = _nullable_string(data["failure_code"])
        failure_code = None if failure_raw is None else NativeHistoryErrorCode(failure_raw)
    except ValueError as exc:
        raise _invalid() from exc
    candidate_raw = data["record_candidate"]
    return NativePublishIntent(
        target_id=_uuid(data["target_id"]),
        file_version_id=_uuid(data["file_version_id"]),
        final_key=_string(data["final_key"]),
        staging_key=_string(data["staging_key"]),
        raw_sha256=_string(data["raw_sha256"]),
        byte_length=_integer(data["byte_length"]),
        content_type=_nullable_string(data["content_type"]),
        metadata=metadata,
        recorded_at=_timestamp(data["recorded_at"]),
        retain_until=_timestamp(data["retain_until"]),
        location_kind=location_kind,
        target_state=target_state,
        staging_version_id=_nullable_string(data["staging_version_id"]),
        final_version_id=_nullable_string(data["final_version_id"]),
        record_candidate=None if candidate_raw is None else _record(candidate_raw),
        failure_code=failure_code,
    )


def _delete_json(value: NativeDeleteIntent) -> dict[str, JsonValue]:
    """编码删除意图。

    Args:
        value: 强类型删除意图。
    Returns:
        exact-key JSON 对象。
    Raises:
        无。
    """

    return {
        "final_key": value.final_key,
        "prior_reference": None if value.prior_reference is None else _reference_json(value.prior_reference),
    }


def _delete(value: JsonValue) -> NativeDeleteIntent:
    """解码删除意图。

    Args:
        value: JSON 值。
    Returns:
        强类型删除意图。
    Raises:
        NativeHistoryError: 字段非法。
    """

    data = _object(value, _DELETE_KEYS)
    prior = data["prior_reference"]
    return NativeDeleteIntent(
        final_key=_string(data["final_key"]),
        prior_reference=None if prior is None else _reference(prior),
    )


def _attempt_json(value: NativeReadAttempt) -> dict[str, JsonValue]:
    """编码读取预留与结果。

    Args:
        value: 强类型 attempt。
    Returns:
        exact-key JSON 对象。
    Raises:
        无。
    """

    return {
        "ordinal": value.ordinal,
        "read_id": str(value.read_id),
        "target_id": None if value.target_id is None else str(value.target_id),
        "file_reference": None if value.file_reference is None else _reference_json(value.file_reference),
        "reserved_bytes": value.reserved_bytes,
        "outcome": value.outcome.value,
        "actual_received_bytes": value.actual_received_bytes,
    }


def _attempt(value: JsonValue) -> NativeReadAttempt:
    """解码读取预留与结果。

    Args:
        value: JSON 值。
    Returns:
        强类型 attempt。
    Raises:
        NativeHistoryError: 字段非法。
    """

    data = _object(value, _ATTEMPT_KEYS)
    try:
        outcome = NativeReadOutcome(_string(data["outcome"]))
    except ValueError as exc:
        raise _invalid() from exc
    reference = data["file_reference"]
    return NativeReadAttempt(
        ordinal=_integer(data["ordinal"]),
        read_id=_uuid(data["read_id"]),
        target_id=_nullable_uuid(data["target_id"]),
        file_reference=None if reference is None else _reference(reference),
        reserved_bytes=_integer(data["reserved_bytes"]),
        outcome=outcome,
        actual_received_bytes=_nullable_integer(data["actual_received_bytes"]),
    )


def _manifest_json(value: NativeMetadataManifestEntry) -> dict[str, JsonValue]:
    """编码一个 metadata 文件字节身份。

    Args:
        value: manifest entry。
    Returns:
        exact-key JSON 对象。
    Raises:
        无。
    """

    return {"relative_path": value.relative_path, "byte_length": value.byte_length, "raw_sha256": value.raw_sha256}


def _manifest(value: JsonValue) -> NativeMetadataManifestEntry:
    """解码一个 metadata 文件字节身份。

    Args:
        value: JSON 值。
    Returns:
        强类型 entry。
    Raises:
        NativeHistoryError: 字段非法。
    """

    data = _object(value, _MANIFEST_KEYS)
    return NativeMetadataManifestEntry(
        relative_path=_string(data["relative_path"]),
        byte_length=_integer(data["byte_length"]),
        raw_sha256=_string(data["raw_sha256"]),
    )


def _assignment_json(value: NativeMetadataAssignment) -> dict[str, JsonValue]:
    """编码 target 至 metadata 条目的 assignment。

    Args:
        value: 强类型 assignment。
    Returns:
        exact-key JSON 对象。
    Raises:
        无。
    """

    return {
        "target_id": str(value.target_id),
        "metadata_relative_path": value.metadata_relative_path,
        "filename": value.filename,
        "reference": _reference_json(value.reference),
    }


def _assignment(value: JsonValue) -> NativeMetadataAssignment:
    """解码 target 至 metadata 条目的 assignment。

    Args:
        value: JSON 值。
    Returns:
        强类型 assignment。
    Raises:
        NativeHistoryError: 字段非法。
    """

    data = _object(value, _ASSIGNMENT_KEYS)
    return NativeMetadataAssignment(
        target_id=_uuid(data["target_id"]),
        metadata_relative_path=_string(data["metadata_relative_path"]),
        filename=_string(data["filename"]),
        reference=_reference(data["reference"]),
    )


def _operation_json(value: NativeHistoryOperationV1) -> dict[str, JsonValue]:
    """编码全部 operation 字段和嵌套值。

    Args:
        value: 强类型 operation。
    Returns:
        exact-key JSON 对象。
    Raises:
        NativeHistoryError: 嵌套 record 无效。
    """

    return {
        "schema": _SCHEMA,
        "version": 1,
        "operation_id": value.operation_id,
        "ticker": value.ticker,
        "repository_id": str(value.repository_id),
        "store_id": str(value.store_id),
        "policy_id": str(value.policy_id),
        "policy_sha256": value.policy_sha256,
        "created_at": _timestamp_text(value.created_at),
        "state": value.state.value,
        "targets_frozen": value.targets_frozen,
        "targets": [_target_json(target) for target in value.targets],
        "delete_targets": [_delete_json(target) for target in value.delete_targets],
        "read_attempts": [_attempt_json(attempt) for attempt in value.read_attempts],
        "before_target_exists": value.before_target_exists,
        "before_manifest": [_manifest_json(entry) for entry in value.before_manifest],
        "prepared_manifest": (
            None if value.prepared_manifest is None else [_manifest_json(entry) for entry in value.prepared_manifest]
        ),
        "after_manifest": (
            None if value.after_manifest is None else [_manifest_json(entry) for entry in value.after_manifest]
        ),
        "assignments": [_assignment_json(assignment) for assignment in value.assignments],
    }


def _operation(value: JsonValue) -> NativeHistoryOperationV1:
    """解码全部 operation 字段和嵌套值。

    Args:
        value: JSON 值。
    Returns:
        强类型 operation。
    Raises:
        NativeHistoryError: schema、类型或状态非法。
    """

    data = _object(value, _TOP_KEYS)
    if data["schema"] != _SCHEMA or type(data["version"]) is not int or data["version"] != 1:
        raise _invalid()
    try:
        state = NativeOperationState(_string(data["state"]))
    except ValueError as exc:
        raise _invalid() from exc
    prepared = data["prepared_manifest"]
    after = data["after_manifest"]
    return NativeHistoryOperationV1(
        operation_id=_string(data["operation_id"]),
        ticker=_string(data["ticker"]),
        repository_id=_uuid(data["repository_id"]),
        store_id=_uuid(data["store_id"]),
        policy_id=_uuid(data["policy_id"]),
        policy_sha256=_string(data["policy_sha256"]),
        created_at=_timestamp(data["created_at"]),
        state=state,
        targets_frozen=_boolean(data["targets_frozen"]),
        targets=tuple(_target(item) for item in _array(data["targets"])),
        delete_targets=tuple(_delete(item) for item in _array(data["delete_targets"])),
        read_attempts=tuple(_attempt(item) for item in _array(data["read_attempts"])),
        before_target_exists=_boolean(data["before_target_exists"]),
        before_manifest=tuple(_manifest(item) for item in _array(data["before_manifest"])),
        prepared_manifest=None if prepared is None else tuple(_manifest(item) for item in _array(prepared)),
        after_manifest=None if after is None else tuple(_manifest(item) for item in _array(after)),
        assignments=tuple(_assignment(item) for item in _array(data["assignments"])),
    )


def _operation_byte_cap(policy: NativeHistoryPolicy) -> int:
    """求单个历史策略允许的 operation 字节上限。

    Args:
        policy: 可信 S1 策略。
    Returns:
        I64 范围内字节上限。
    Raises:
        NativeHistoryError: 容量算术溢出。
    """

    total = 65_536
    for count, multiplier in (
        (policy.max_operation_targets, 262_144),
        (policy.read_limits.max_backend_attempts, 1_024),
        (policy.max_metadata_files, 32_768),
    ):
        if count > (_MAX_I64 - total) // multiplier:
            raise _capacity()
        total += count * multiplier
    return total


def _operation_node_cap(targets: int, attempts: int, metadata_files: int) -> int:
    """求实际 operation 的 JSON 节点上限。

    Args:
        targets: 当前 publish target 数。
        attempts: 当前读取尝试数。
        metadata_files: 三份 manifest 条目总数。
    Returns:
        I64 范围内节点上限。
    Raises:
        NativeHistoryError: 算术溢出。
    """

    total = 4096
    for count, multiplier in ((targets, 8192), (attempts, 32), (metadata_files, 128)):
        if count > (_MAX_I64 - total) // multiplier:
            raise _capacity()
        total += count * multiplier
    return total


def _validate_operation(value: NativeHistoryOperationV1, policy: NativeHistoryPolicy) -> None:
    """验证策略容量、读取预算和双向 publication 配对。

    Args:
        value: 强类型 operation。
        policy: 该 operation 原始策略。
    Returns:
        无。
    Raises:
        NativeHistoryError: 身份、容量或配对不合法。
    """

    if (
        value.repository_id != policy.repository_id
        or value.store_id != policy.store_id
        or value.policy_id != policy.policy_id
        or value.policy_sha256 != native_policy_sha256(policy)
    ):
        raise _invalid()
    if len(value.targets) + len(value.delete_targets) > policy.max_operation_targets:
        raise _capacity()
    if any(target.byte_length > policy.read_limits.max_object_bytes for target in value.targets):
        raise _capacity()
    if len(value.read_attempts) > policy.read_limits.max_backend_attempts:
        raise _capacity()
    for manifest in (value.before_manifest, value.prepared_manifest, value.after_manifest):
        if manifest is None:
            continue
        if len(manifest) > policy.max_metadata_files:
            raise _capacity()
        total = 0
        for entry in manifest:
            if entry.byte_length > policy.max_metadata_bytes - total:
                raise _capacity()
            total += entry.byte_length
    if len({attempt.read_id for attempt in value.read_attempts}) != len(value.read_attempts):
        raise _invalid()
    budget = NativeReadBudget(policy.read_limits)
    by_target = {target.target_id: target for target in value.targets}
    complete_counts: dict[UUID, int] = {}
    for attempt in value.read_attempts:
        reservation = budget.reserve(attempt.reserved_bytes - 1)
        if reservation.ordinal != attempt.ordinal or reservation.reserved_bytes != attempt.reserved_bytes:
            raise _invalid()
        if (
            attempt.outcome is NativeReadOutcome.COMPLETE
            and attempt.actual_received_bytes != attempt.reserved_bytes - 1
        ):
            raise _invalid()
        if attempt.target_id is None:
            if attempt.file_reference is None or attempt.file_reference.repository_id != value.repository_id:
                raise _invalid()
            continue
        target = by_target.get(attempt.target_id)
        if target is None or attempt.reserved_bytes != target.byte_length + 1:
            raise _invalid()
        if attempt.outcome is NativeReadOutcome.COMPLETE:
            if attempt.actual_received_bytes != target.byte_length:
                raise _invalid()
            complete_counts[target.target_id] = complete_counts.get(target.target_id, 0) + 1
    for target in value.targets:
        count = complete_counts.get(target.target_id, 0)
        if target.target_state in {NativeTargetState.READ_VERIFIED, NativeTargetState.RECORD_DURABLE}:
            if count != 1:
                raise _invalid()
        elif count != 0:
            raise _invalid()


def encode_native_operation(value: NativeHistoryOperationV1, policy: NativeHistoryPolicy) -> bytes:
    """把强类型 operation 编为 exact canonical JSON。

    Args:
        value: 强类型 operation。
        policy: operation 原始策略。
    Returns:
        无尾换行 UTF-8 字节。
    Raises:
        NativeHistoryError: 类型、关系或容量非法。
    """

    if not isinstance(value, NativeHistoryOperationV1) or not isinstance(policy, NativeHistoryPolicy):
        raise _invalid()
    _validate_operation(value, policy)
    payload = _operation_json(value)
    if _nodes(payload) > _operation_node_cap(
        len(value.targets),
        len(value.read_attempts),
        sum(
            len(manifest)
            for manifest in (value.before_manifest, value.prepared_manifest, value.after_manifest)
            if manifest is not None
        ),
    ):
        raise _capacity()
    raw = _dump(payload)
    if len(raw) > _operation_byte_cap(policy):
        raise _capacity()
    return raw


def decode_native_operation(raw: bytes, policy: NativeHistoryPolicy) -> NativeHistoryOperationV1:
    """按原始策略严格读取 canonical operation。

    Args:
        raw: 持久文件原字节。
        policy: 已从 S1 exact readback 的原始策略。
    Returns:
        已验证 operation。
    Raises:
        NativeHistoryError: 字节、schema、类型或交叉关系非法。
    """

    if not isinstance(policy, NativeHistoryPolicy):
        raise _invalid()
    initial_nodes = _operation_node_cap(
        policy.max_operation_targets,
        policy.read_limits.max_backend_attempts,
        policy.max_metadata_files * 3,
    )
    payload = _parse(raw, _operation_byte_cap(policy), initial_nodes)
    value = _operation(payload)
    _validate_operation(value, policy)
    if _nodes(payload) > _operation_node_cap(
        len(value.targets),
        len(value.read_attempts),
        sum(
            len(manifest)
            for manifest in (value.before_manifest, value.prepared_manifest, value.after_manifest)
            if manifest is not None
        ),
    ):
        raise _capacity()
    if _dump(_operation_json(value)) != raw:
        raise _invalid()
    return value


def _private_stat(path: Path, directory_fd: int, *, links: int = 1) -> os.stat_result:
    """核验固定 owner 文件的 UID、类型、0600 与 link count。

    Args:
        path: 由 owner 生成的固定路径。
        directory_fd: 已逐级 nofollow 打开的父目录句柄。
        links: 被允许的精确硬链接数。
    Returns:
        不跟随链接的 stat。
    Raises:
        NativeHistoryError: 文件不安全。
        OSError: lstat 失败。
    """

    result = os.stat(path.name, dir_fd=directory_fd, follow_symlinks=False)
    if (
        not stat.S_ISREG(result.st_mode)
        or result.st_uid != os.getuid()
        or stat.S_IMODE(result.st_mode) != 0o600
        or result.st_nlink != links
    ):
        raise _invalid()
    return result


def _private_read(path: Path, cap: int, directory_fd: int, *, links: int = 1) -> bytes:
    """以 nofollow fd 有界读完整 owner 文件及 EOF，确认成功关闭。

    Args:
        path: 固定 owner 路径。
        cap: 完整文件字节上限。
        directory_fd: 已逐级 nofollow 打开的父目录句柄。
        links: 允许的精确硬链接数。
    Returns:
        文件原字节。
    Raises:
        NativeHistoryError: 文件不安全、缺失或超限。
        OSError: open/read/close 失败。
    """

    try:
        before = _private_stat(path, directory_fd, links=links)
    except FileNotFoundError as exc:
        raise NativeHistoryError(NativeHistoryErrorCode.NOT_FOUND) from exc
    descriptor: int | None = None
    primary: BaseException | None = None
    result: bytes | None = None
    try:
        descriptor = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
        opened = os.fstat(descriptor)
        if (opened.st_dev, opened.st_ino, opened.st_mode, opened.st_uid, opened.st_nlink) != (
            before.st_dev,
            before.st_ino,
            before.st_mode,
            before.st_uid,
            before.st_nlink,
        ):
            raise _invalid()
        chunks: list[bytes] = []
        total = 0
        while total <= cap:
            chunk = os.read(descriptor, min(8192, cap + 1 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        if total > cap:
            raise _capacity()
        after = _private_stat(path, directory_fd, links=links)
        if (after.st_dev, after.st_ino, after.st_size) != (opened.st_dev, opened.st_ino, opened.st_size):
            raise _invalid()
        result = b"".join(chunks)
    except BaseException as exc:
        primary = exc
    finally:
        if descriptor is not None:
            try:
                os.close(descriptor)
            except BaseException as exc:
                primary = _merge_cleanup_error(primary, exc)
    if primary is not None:
        raise primary
    if result is None:
        raise _invalid()
    return result


def _directory_fd_stat(descriptor: int, *, private: bool) -> None:
    """核验已 nofollow 打开的目录句柄的 UID、类型与权限。

    Args:
        descriptor: 目录句柄。
        private: 是否要求精确 0700。
    Returns:
        无。
    Raises:
        NativeHistoryError: 目录不安全。
        OSError: fstat 失败。
    """

    result = os.fstat(descriptor)
    if (
        not stat.S_ISDIR(result.st_mode)
        or result.st_uid != os.getuid()
        or (private and stat.S_IMODE(result.st_mode) != 0o700)
    ):
        raise _invalid()


def _verify_created_file_binding(
    path: Path, raw: bytes, created: os.stat_result, directory_fd: int, *, links: int
) -> None:
    """把源/目标名字绑定到本次已 fsync temp 的 inode 与完整 canonical bytes。

    Args:
        path: 固定 owner 内的源或目标路径。
        raw: 本次已验证的预期字节。
        created: 创建 temp 后从原 fd 取得的身份。
        directory_fd: 已打开父目录。
        links: 当前路径允许的精确链接数。
    Returns:
        无。
    Raises:
        NativeHistoryError: 身份、权限、链接数或字节不符。
        OSError: 文件读取失败。
    """

    expected_identity = (created.st_dev, created.st_ino)
    before = _private_stat(path, directory_fd, links=links)
    if (before.st_dev, before.st_ino) != expected_identity:
        raise _invalid()
    if _private_read(path, len(raw), directory_fd, links=links) != raw:
        raise _invalid()
    after = _private_stat(path, directory_fd, links=links)
    if (after.st_dev, after.st_ino) != expected_identity:
        raise _invalid()


def _close_fd_checked(descriptor: int, primary: BaseException | None) -> None:
    """关闭目录句柄并保留主错误优先级。

    Args:
        descriptor: 已打开句柄。
        primary: 此前操作错误。
    Returns:
        无。
    Raises:
        BaseException: 主错误或独立 close 错误。
    """

    try:
        os.close(descriptor)
    except BaseException as exc:
        primary = _merge_cleanup_error(primary, exc)
    if primary is not None:
        raise primary


def _fsync_directory(descriptor: int) -> None:
    """对已核验的固定 owner 目录句柄 fsync。

    Args:
        descriptor: 已打开目录句柄。
    Returns:
        无。
    Raises:
        OSError: fsync 失败。
    """

    os.fsync(descriptor)


def _open_metadata_directory(parent_fd: int, name: str) -> int:
    """在已打开的 owner 目录下 nofollow 打开一个真实子目录。

    Args:
        parent_fd: 已打开的父目录句柄。
        name: 单级目录名。
    Returns:
        调用方须关闭的子目录句柄。
    Raises:
        NativeHistoryError: 子目录是链接、类型错误或打开时被替换。
        OSError: stat/open/close 失败。
    """

    before = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    if not stat.S_ISDIR(before.st_mode):
        raise _invalid()
    try:
        descriptor = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent_fd)
    except FileNotFoundError as exc:
        # stat 已证明名字出生；此时消失是并发替换，不能降格为原本不存在。
        raise _invalid() from exc
    try:
        opened = os.fstat(descriptor)
        if (opened.st_dev, opened.st_ino) != (before.st_dev, before.st_ino):
            raise _invalid()
    except BaseException as exc:
        _close_fd_checked(descriptor, exc)
        raise
    return descriptor


def _read_metadata_file(parent_fd: int, name: str, cap: int) -> bytes:
    """完整读取一个 portfolio 普通文件并核 EOF、UID 与硬链接隔离。

    Args:
        parent_fd: 已打开的目录句柄。
        name: 单级文件名。
        cap: 此文件可用的剩余 manifest 字节额度。
    Returns:
        不改写的原文件字节。
    Raises:
        NativeHistoryError: 文件类型、UID、外部 alias 或容量非法。
        OSError: 打开、读取或关闭失败。
    """

    before = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    # 对 portfolio 文件统一拒绝多链接是比“仅拒外部 alias”更保守的安全推断。
    if not stat.S_ISREG(before.st_mode) or before.st_uid != os.getuid() or before.st_nlink != 1:
        raise _invalid()
    if before.st_size > cap:
        raise _capacity()
    descriptor: int | None = None
    primary: BaseException | None = None
    result: bytes | None = None
    try:
        descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent_fd)
        opened = os.fstat(descriptor)
        if (
            opened.st_dev,
            opened.st_ino,
            opened.st_uid,
            opened.st_nlink,
            opened.st_size,
            opened.st_mtime_ns,
        ) != (
            before.st_dev,
            before.st_ino,
            before.st_uid,
            before.st_nlink,
            before.st_size,
            before.st_mtime_ns,
        ):
            raise _invalid()
        chunks: list[bytes] = []
        total = 0
        while total <= cap:
            chunk = os.read(descriptor, min(8192, cap + 1 - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        if total > cap or total != opened.st_size:
            raise _capacity()
        after = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        if (
            after.st_dev,
            after.st_ino,
            after.st_uid,
            after.st_nlink,
            after.st_size,
            after.st_mtime_ns,
        ) != (
            opened.st_dev,
            opened.st_ino,
            opened.st_uid,
            opened.st_nlink,
            opened.st_size,
            opened.st_mtime_ns,
        ):
            raise _invalid()
        result = b"".join(chunks)
    except BaseException as exc:
        primary = exc
    if descriptor is not None:
        _close_fd_checked(descriptor, primary)
    if primary is not None:
        raise primary
    if result is None:
        raise _invalid()
    return result


def _metadata_location(relative_path: str) -> NativeFileLocationKind | None:
    """只把四种确切业务文档 metadata 路径送入 S3b codec。

    Args:
        relative_path: ticker 内 POSIX 相对路径。
    Returns:
        文件位置类型；普通 registry/body 返回空值。
    Raises:
        无。
    """

    parts = relative_path.split("/")
    if len(parts) == 3 and _DOCUMENT_ID.fullmatch(parts[1]) is not None:
        if parts[0] in {"filings", "materials"} and parts[2] == "meta.json":
            return NativeFileLocationKind.SOURCE
        if parts[0] == "processed" and parts[2] == "tool_snapshot_meta.json":
            return NativeFileLocationKind.PROCESSED
    if (
        len(parts) == 4
        and parts[:2] == ["filings", ".rejections"]
        and _DOCUMENT_ID.fullmatch(parts[2]) is not None
        and parts[3] == "meta.json"
    ):
        return NativeFileLocationKind.REJECTED
    return None


def _allowed_metadata_directory(relative_path: str) -> bool:
    """限定 ticker metadata 树的结构根与业务文档目录布局。

    Args:
        relative_path: ticker 内 POSIX 相对目录路径。
    Returns:
        是否属于四类固定文档目录或结构根。
    Raises:
        无。
    """

    if relative_path in _STRUCTURAL_ROOTS or relative_path == "filings/.rejections":
        return True
    parts = relative_path.split("/")
    if len(parts) == 2 and parts[0] in _STRUCTURAL_ROOTS:
        return _DOCUMENT_ID.fullmatch(parts[1]) is not None
    return len(parts) == 3 and parts[:2] == ["filings", ".rejections"] and _DOCUMENT_ID.fullmatch(parts[2]) is not None


def _scan_metadata_directory(
    directory_fd: int,
    relative_prefix: str,
    policy: NativeHistoryPolicy,
    files: list[NativeMetadataManifestEntry],
    directories: set[str],
    total_bytes: int,
) -> int:
    """按原字节递归扫描一个已打开的 ticker metadata 子树。

    Args:
        directory_fd: 已 nofollow 打开的目录句柄。
        relative_prefix: 当前 ticker 内相对路径；根为空字符串。
        policy: 本次新 operation 的当前策略。
        files: 累积完整文件清单。
        directories: 累积目录路径集合。
        total_bytes: 已计入的原字节数。
    Returns:
        扫描后的总原字节数。
    Raises:
        NativeHistoryError: 容量、路径、strict metadata 或文件证据非法。
        OSError: 枚举、读取或关闭失败。
    """

    max_entries = 5 * policy.max_metadata_files + 4
    names: list[str] = []
    entries = None
    scan_error: BaseException | None = None
    try:
        entries = os.scandir(directory_fd)
        for entry in entries:
            if len(names) >= max_entries:
                raise _capacity()
            names.append(entry.name)
    except BaseException as exc:
        scan_error = exc
    if entries is not None:
        # close 尝试前转移 iterator 所有权，失败不重试；外层 fd 仍继续清理。
        closing_entries, entries = entries, None
        try:
            closing_entries.close()
        except BaseException as exc:
            scan_error = _merge_cleanup_error(scan_error, exc)
    if scan_error is not None:
        raise scan_error
    try:
        names.sort(key=lambda name: name.encode("utf-8", errors="strict"))
    except UnicodeError as exc:
        raise _invalid() from exc
    for name in names:
        validate_file_name(name)
        relative_path = f"{relative_prefix}/{name}" if relative_prefix else name
        try:
            if len(relative_path.encode("utf-8", errors="strict")) > 4096:
                raise _invalid()
        except UnicodeError as exc:
            raise _invalid() from exc
        entry_stat = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
        if stat.S_ISDIR(entry_stat.st_mode):
            if not _allowed_metadata_directory(relative_path) or len(directories) >= max_entries:
                raise _invalid()
            child_fd = _open_metadata_directory(directory_fd, name)
            directories.add(relative_path)
            try:
                total_bytes = _scan_metadata_directory(child_fd, relative_path, policy, files, directories, total_bytes)
            except BaseException as exc:
                _close_fd_checked(child_fd, exc)
                raise
            _close_fd_checked(child_fd, None)
            after = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
            if (entry_stat.st_dev, entry_stat.st_ino, entry_stat.st_mtime_ns) != (
                after.st_dev,
                after.st_ino,
                after.st_mtime_ns,
            ):
                raise _invalid()
        elif stat.S_ISREG(entry_stat.st_mode):
            if len(files) >= policy.max_metadata_files:
                raise _capacity()
            raw = _read_metadata_file(directory_fd, name, policy.max_metadata_bytes - total_bytes)
            location = _metadata_location(relative_path)
            if location is not None:
                decode_file_metadata(raw, location_kind=location)
            total_bytes += len(raw)
            files.append(NativeMetadataManifestEntry(relative_path, len(raw), hashlib.sha256(raw).hexdigest()))
        else:
            raise _invalid()
    return total_bytes


def _validate_metadata_directory_closure(files: tuple[NativeMetadataManifestEntry, ...], directories: set[str]) -> None:
    """拒绝无 strict metadata 的文档目录和可见空业务目录。

    Args:
        files: 完整原字节文件清单。
        directories: 扫描发现的全部相对目录。
    Returns:
        无。
    Raises:
        NativeHistoryError: 空目录或文档 metadata 缺失。
    """

    paths = {entry.relative_path for entry in files}
    for directory in directories:
        if directory in _STRUCTURAL_ROOTS:
            continue
        if directory == "filings/.rejections":
            if not any(_metadata_location(path) is NativeFileLocationKind.REJECTED for path in paths):
                raise _invalid()
            continue
        parts = directory.split("/")
        expected = f"{directory}/tool_snapshot_meta.json" if parts[0] == "processed" else f"{directory}/meta.json"
        if expected not in paths:
            raise _invalid()


_SHA256_HEX = re.compile(r"[0-9a-f]{64}\Z")


@dataclass(frozen=True, slots=True)
class _FreezeRoute:
    """freeze_candidate 准入通过后携带执行所需的最小只读上下文。"""

    operation_id: str
    target_id: UUID
    policy: NativeHistoryPolicy
    create_allowed: bool
    memo_identity: tuple[int, int] | None


@dataclass(frozen=True, slots=True)
class _VerifyRoute:
    """verify_candidate 准入通过后携带执行所需的最小只读上下文。"""

    operation_id: str
    target_id: UUID
    policy: NativeHistoryPolicy


def _validate_candidate_identity(target_id: UUID, expected_length: int, expected_sha256: str, object_cap: int) -> None:
    """校验候选调用的 target 身份、长度与摘要的纯参数边界。

    Args:
        target_id: 候选 target 身份。
        expected_length: 调用方声明的精确原始长度。
        expected_sha256: 调用方声明的精确原始摘要。
        object_cap: 原始 policy 的单对象字节上限。
    Returns:
        无。
    Raises:
        NativeHistoryError: 参数类型、范围、摘要格式或容量非法。
    """

    if not isinstance(target_id, UUID) or target_id.int == 0:
        raise _invalid()
    if type(expected_length) is not int or not 0 <= expected_length <= _MAX_I64 - 1:
        raise _invalid()
    if not isinstance(expected_sha256, str) or _SHA256_HEX.fullmatch(expected_sha256) is None:
        raise _invalid()
    if expected_length > object_cap:
        raise _capacity()


def _drain_owned_source_to_temp(
    owned_source: BinaryIO, temp_fd: int, length: int, chunk_cap: int, expected_sha256: str
) -> None:
    """按 P1 chunk cap 把 source 完整原字节写入已打开 temp 并核 exact L/H/EOF。

    Args:
        owned_source: 调用方已打开、尚未关闭的原始字节源。
        temp_fd: 已创建、待写入的私有 temp 文件句柄。
        length: target 声明的精确原始长度。
        chunk_cap: 原策略的单次读取块上限。
        expected_sha256: target 声明的精确原始摘要。
    Returns:
        无。
    Raises:
        NativeHistoryError: 短读、超长或摘要不符。
        OSError: 源读取或写入失败。
    """

    hasher = hashlib.sha256()
    total = 0
    while total < length:
        requested = min(chunk_cap, length - total)
        chunk = owned_source.read(requested)
        if type(chunk) is not bytes or len(chunk) > requested or not chunk:
            raise _invalid()
        hasher.update(chunk)
        written = 0
        while written < len(chunk):
            amount = os.write(temp_fd, chunk[written:])
            if amount <= 0:
                raise OSError("native history body temp write was incomplete")
            written += amount
        total += len(chunk)
    probe = owned_source.read(1)
    if type(probe) is not bytes or len(probe) > 1 or probe:
        raise _invalid()
    if hasher.hexdigest() != expected_sha256:
        raise _invalid()


def _compare_owned_source_with_final(
    owned_source: BinaryIO, final_fd: int, length: int, chunk_cap: int, expected_sha256: str
) -> None:
    """逐字节比较 source 与已核验 final，容忍两流不同短读块边界。

    Args:
        owned_source: 调用方已打开、尚未关闭的原始字节源。
        final_fd: 已核验既有 final body 的只读句柄。
        length: target 声明的精确原始长度。
        chunk_cap: 原策略的单次读取块上限。
        expected_sha256: target 声明的精确原始摘要。
    Returns:
        无。
    Raises:
        NativeHistoryError: 短读、超长、摘要或字节不符。
        OSError: 源或 final 读取失败。
    """

    hasher_source = hashlib.sha256()
    hasher_final = hashlib.sha256()
    buffer_source = b""
    buffer_final = b""
    consumed = 0
    while consumed < length:
        remaining = length - consumed
        if not buffer_source:
            requested = min(chunk_cap, remaining)
            chunk = owned_source.read(requested)
            if type(chunk) is not bytes or len(chunk) > requested or not chunk:
                raise _invalid()
            hasher_source.update(chunk)
            buffer_source = chunk
        if not buffer_final:
            chunk = os.read(final_fd, min(chunk_cap, remaining))
            if not chunk:
                raise _invalid()
            hasher_final.update(chunk)
            buffer_final = chunk
        overlap = min(len(buffer_source), len(buffer_final))
        if buffer_source[:overlap] != buffer_final[:overlap]:
            raise NativeHistoryConflict()
        consumed += overlap
        buffer_source = buffer_source[overlap:]
        buffer_final = buffer_final[overlap:]
    source_probe = owned_source.read(1)
    if type(source_probe) is not bytes or len(source_probe) > 1 or source_probe:
        raise _invalid()
    if os.read(final_fd, 1):
        raise _invalid()
    if hasher_source.hexdigest() != expected_sha256 or hasher_final.hexdigest() != expected_sha256:
        raise _invalid()


def _hash_final_exact(final_fd: int, length: int, chunk_cap: int, expected_sha256: str) -> None:
    """只读核验既有 final 的 exact L/H/EOF，不缓存全量字节。

    Args:
        final_fd: 已核验 final body 的只读句柄。
        length: target 声明的精确原始长度。
        chunk_cap: 原策略的单次读取块上限。
        expected_sha256: target 声明的精确原始摘要。
    Returns:
        无。
    Raises:
        NativeHistoryError: 短读、超长或摘要不符。
        OSError: final 读取失败。
    """

    hasher = hashlib.sha256()
    total = 0
    while total < length:
        chunk = os.read(final_fd, min(chunk_cap, length - total))
        if not chunk:
            raise _invalid()
        hasher.update(chunk)
        total += len(chunk)
    if os.read(final_fd, 1):
        raise _invalid()
    if hasher.hexdigest() != expected_sha256:
        raise _invalid()


def _verify_body_identity(path: Path, expected: os.stat_result, directory_fd: int, *, links: int) -> os.stat_result:
    """核验 body 路径仍绑定本次已验证身份，只核 dev/ino/size 不重读全量字节。

    Args:
        path: temp 或 final 路径。
        expected: 创建/写入阶段已获得的身份。
        directory_fd: 已核验的子目录句柄。
        links: 允许的精确硬链接数。
    Returns:
        当前核验通过的 stat。
    Raises:
        NativeHistoryError: 身份、权限或大小不符。
        OSError: stat 失败。
    """

    current = _private_stat(path, directory_fd, links=links)
    if (current.st_dev, current.st_ino, current.st_size) != (expected.st_dev, expected.st_ino, expected.st_size):
        raise _invalid()
    return current


def _open_verified_body_fd(path: Path, directory_fd: int, *, links: int) -> int:
    """nofollow 打开并核验既有 body 文件的 UID/mode/链接数绑定。

    Args:
        path: 固定 owner 内的 body 路径。
        directory_fd: 已核验的 operation 子目录句柄。
        links: 允许的精确硬链接数。
    Returns:
        调用方须成功关闭的只读句柄。
    Raises:
        NativeHistoryError: body 缺失或不安全。
        OSError: open/fstat 失败。
    """

    try:
        before = _private_stat(path, directory_fd, links=links)
    except FileNotFoundError as exc:
        raise NativeHistoryError(NativeHistoryErrorCode.NOT_FOUND) from exc
    descriptor = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)
    try:
        opened = os.fstat(descriptor)
        if (opened.st_dev, opened.st_ino, opened.st_mode, opened.st_uid, opened.st_nlink, opened.st_size) != (
            before.st_dev,
            before.st_ino,
            before.st_mode,
            before.st_uid,
            before.st_nlink,
            before.st_size,
        ):
            raise _invalid()
    except BaseException as exc:
        _close_fd_checked(descriptor, exc)
        raise
    return descriptor


def _body_stat_signature(value: os.stat_result) -> tuple[int, int, int, int, int, int, int, int]:
    """提取单次读取期间不得变化的 body 身份与安全属性。

    Args:
        value: 已核验 stat。
    Returns:
        身份、权限、链接、长度与内容修改时间签名。
    Raises:
        无。
    """

    return (
        value.st_dev,
        value.st_ino,
        value.st_mode,
        value.st_uid,
        value.st_nlink,
        value.st_size,
        value.st_mtime_ns,
        value.st_ctime_ns,
    )


def _assert_body_unchanged(path: Path, expected: os.stat_result, directory_fd: int, *, links: int) -> None:
    """重核读后及关闭后的固定名字，拒绝等长原 inode 改写。

    Args:
        path: 固定 body 或当前 temp 名字。
        expected: 本次打开的已核验身份。
        directory_fd: 仍持有的父目录。
        links: 本调用允许的精确链接数。
    Returns:
        无。
    Raises:
        NativeHistoryError: 名字、安全属性或内容修改证据变化。
        OSError: stat 失败。
    """

    current = _private_stat(path, directory_fd, links=links)
    if _body_stat_signature(current) != _body_stat_signature(expected):
        raise _invalid()


def _read_verified_body(
    path: Path,
    directory_fd: int,
    expected: os.stat_result,
    length: int,
    chunk_cap: int,
    expected_sha256: str,
    *,
    links: int,
) -> os.stat_result:
    """有界读取真实磁盘内容，成功关闭后再确认名字绑定。

    Args:
        path: 固定 body 或本调用 temp。
        directory_fd: 已核验父目录。
        expected: 要求绑定的原 inode 与长度。
        length: 精确字节数。
        chunk_cap: 原策略读取上限。
        expected_sha256: 预期摘要。
        links: 当前调用许可的链接数。
    Returns:
        已证明 L/H/EOF、关闭与读后身份的 stat。
    Raises:
        NativeHistoryError: 内容或身份不符。
        BaseException: I/O 或控制流故障，清理后原样交给入口选择。
    """

    descriptor: int | None = None
    primary: BaseException | None = None
    opened: os.stat_result | None = None
    try:
        descriptor = _open_verified_body_fd(path, directory_fd, links=links)
        opened = os.fstat(descriptor)
        _verify_body_identity(path, expected, directory_fd, links=links)
        _hash_final_exact(descriptor, length, chunk_cap, expected_sha256)
        if _body_stat_signature(os.fstat(descriptor)) != _body_stat_signature(opened):
            raise _invalid()
        _assert_body_unchanged(path, opened, directory_fd, links=links)
        # 尝试前转移所有权；失败后不能重试可能已被复用的 fd。
        closing, descriptor = descriptor, None
        os.close(closing)
        _assert_body_unchanged(path, opened, directory_fd, links=links)
    except BaseException as exc:
        primary = exc
    if descriptor is not None:
        closing, descriptor = descriptor, None
        try:
            os.close(closing)
        except BaseException as exc:
            primary = _merge_cleanup_error(primary, exc)
    if primary is not None:
        raise primary
    if opened is None:
        raise _invalid()
    return opened


def _cas_retention(target: NativePublishIntent, policy: NativeHistoryPolicy) -> None:
    """仅核本次新增 PREPARED 的原 P1 精确向上整秒截止。

    Args:
        target: 本次新增意图。
        policy: operation 持久绑定的原 P1。
    Returns:
        无。
    Raises:
        NativeHistoryError: 截止不等或精确 datetime 算术溢出。
    """

    try:
        due = target.recorded_at.astimezone(timezone.utc) + timedelta(seconds=policy.retention_seconds)
        if due.microsecond:
            due = due.replace(microsecond=0) + timedelta(seconds=1)
    except (OverflowError, ValueError) as exc:
        raise _invalid() from exc
    if target.retain_until != due:
        raise _invalid()


def _cas_action(
    expected: NativeHistoryOperationV1, updated: NativeHistoryOperationV1, policy: NativeHistoryPolicy
) -> tuple[NativePublishIntent, bool] | None:
    """只许可一个追加、dispatch marker 或停止动作，逐字段保留其它证据。

    Args:
        expected: 从冻结 caller bytes 解码的旧快照。
        updated: 从冻结 caller bytes 解码的新快照。
        policy: 原 P1。
    Returns:
        需 body 门的意图与是否新增；停止动作返回空。
    Raises:
        NativeHistoryConflict: 恒定字段、状态边或动作数量越界。
        NativeHistoryError: 新 retention 不符。
    """

    before = _operation_json(expected)
    after = _operation_json(updated)
    for key in ("state", "targets"):
        before.pop(key)
        after.pop(key)
    if before != after or expected.state is not NativeOperationState.OPEN:
        raise NativeHistoryConflict()
    if updated.state is not NativeOperationState.OPEN:
        if updated.targets != expected.targets:
            raise NativeHistoryConflict()
        if updated.state is NativeOperationState.HALTED:
            return None
        if (
            updated.state is NativeOperationState.ABORTED
            and not expected.targets_frozen
            and expected.after_manifest is None
            and all(t.target_state in {NativeTargetState.PREPARED, NativeTargetState.STAGED} for t in expected.targets)
            and all(a.outcome is not NativeReadOutcome.RESERVED for a in expected.read_attempts)
        ):
            return None
        raise NativeHistoryConflict()
    if any(
        t.target_state in {NativeTargetState.PUT_DISPATCHED, NativeTargetState.COPY_DISPATCHED}
        for t in expected.targets
    ):
        raise NativeHistoryConflict()
    old = {t.target_id: t for t in expected.targets}
    new = {t.target_id: t for t in updated.targets}
    added = new.keys() - old.keys()
    if not old.keys() <= new.keys():
        raise NativeHistoryConflict()
    if added:
        if expected.targets_frozen or len(added) != 1 or any(new[k] != t for k, t in old.items()):
            raise NativeHistoryConflict()
        target = new[next(iter(added))]
        if (
            target.target_state is not NativeTargetState.PREPARED
            or target.failure_code is not None
            or any(deleted.final_key == target.final_key for deleted in expected.delete_targets)
        ):
            raise NativeHistoryConflict()
        _cas_retention(target, policy)
        return target, True
    changed = [new[k] for k, t in old.items() if new[k] != t]
    if len(changed) != 1:
        raise NativeHistoryConflict()
    target = changed[0]
    previous = old[target.target_id]
    previous_payload = _target_json(previous)
    target_payload = _target_json(target)
    previous_payload.pop("target_state")
    target_payload.pop("target_state")
    if previous_payload != target_payload:
        raise NativeHistoryConflict()
    allowed = (
        not expected.targets_frozen
        and previous.target_state is NativeTargetState.PREPARED
        and target.target_state is NativeTargetState.PUT_DISPATCHED
    ) or (
        expected.targets_frozen
        and previous.target_state is NativeTargetState.STAGED
        and target.target_state is NativeTargetState.COPY_DISPATCHED
    )
    if not allowed:
        raise NativeHistoryConflict()
    return target, False


def _read_cas_bound_file(path: Path, raw: bytes, expected: os.stat_result, directory_fd: int) -> os.stat_result:
    """有界实际读回 canonical 字节，并在文件成功 close 后重核名字及内容修改证据。

    Args:
        path: 固定 final 或本调用 temp。
        raw: 已冻结的精确 bytes。
        expected: 要绑定的原 inode 与长度。
        directory_fd: 已验证 operations 目录。
    Returns:
        本次成功读回身份。
    Raises:
        NativeHistoryError: 身份、安全属性或字节不符。
        BaseException: 原 I/O 或控制流故障。
    """

    before = _verify_body_identity(path, expected, directory_fd, links=1)
    if _private_read(path, len(raw), directory_fd) != raw:
        raise _invalid()
    _assert_body_unchanged(path, before, directory_fd, links=1)
    return before


_BeforeFileSignature = tuple[int, int, int, int, int, int, int, int]
_BeforeDirectorySignature = tuple[int, int, int, int, int, int, int]


@dataclass(slots=True)
class _BeforeTreeObservation:
    """仅本次调用使用的有界 stat/名字/manifest 观察，不是持久 authority 或缓存。"""

    files: dict[str, _BeforeFileSignature] = field(default_factory=dict)
    directories: dict[str, _BeforeDirectorySignature] = field(default_factory=dict)
    names: dict[str, tuple[str, ...]] = field(default_factory=dict)
    manifest: list[NativeMetadataManifestEntry] = field(default_factory=list)
    total: int = 0
    match: NativeFileVersionRecordV1 | None = None


def _before_directory_signature(value: os.stat_result) -> _BeforeDirectorySignature:
    """核普通目录类型/UID并提取包含权限和 ctime 的完整签名。

    Args:
        value: nofollow stat 或 fd stat。
    Returns:
        不包含 atime 的目录签名。
    Raises:
        NativeHistoryError: 类型或 UID 不安全。
    """
    if not stat.S_ISDIR(value.st_mode) or value.st_uid != os.getuid():
        raise _invalid()
    return (
        value.st_dev,
        value.st_ino,
        value.st_mode,
        value.st_uid,
        value.st_nlink,
        value.st_mtime_ns,
        value.st_ctime_ns,
    )


def _before_named_stat(parent_fd: int, name: str) -> os.stat_result:
    """重核已出生名字；途中消失属于身份漂移。

    Args:
        parent_fd: 仍持有的父目录。
        name: 已验证单级名字。
    Returns:
        不跟随链接的 stat。
    Raises:
        NativeHistoryError: 已出生名字消失。
        OSError: 其它 stat 故障。
    """
    try:
        return os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError as exc:
        raise _invalid() from exc


def _before_open_directory(parent_fd: int | None, name: str | Path) -> int | None:
    """nofollow 打开普通目录，不施加 history 私有权限；只允许首 stat 的真实 absence。

    Args:
        parent_fd: 已锚定父目录；仅 workspace 根为 None。
        name: 固定根或 owner 推导的单级名字。
    Returns:
        caller 负责恰一次 close 的 fd，或首次 stat 不存在。
    Raises:
        BaseException: 身份、打开或关闭失败，原控制流保留。
    """
    try:
        before = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    signature = _before_directory_signature(before)
    descriptor: int | None = None
    primary: BaseException | None = None
    try:
        try:
            descriptor = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent_fd)
        except OSError as exc:
            if isinstance(exc, FileNotFoundError) or exc.errno in {errno.ELOOP, errno.ENOTDIR}:
                raise _invalid() from exc
            raise
        if _before_directory_signature(os.fstat(descriptor)) != signature:
            raise _invalid()
    except BaseException as exc:
        primary = exc
    if primary is not None and descriptor is not None:
        closing, descriptor = descriptor, None
        try:
            os.close(closing)
        except BaseException as exc:
            primary = _merge_cleanup_error(primary, exc)
    if primary is not None:
        raise primary
    return descriptor


def _before_entry_limit(policy: NativeHistoryPolicy) -> int:
    """用 I64 检查既有目录/枚举上限的乘加。

    Args:
        policy: 原 P1。
    Returns:
        有界条目数。
    Raises:
        NativeHistoryError: 乘加超出 I64。
    """
    if policy.max_metadata_files > (_MAX_I64 - 4) // 5:
        raise _capacity()
    return 5 * policy.max_metadata_files + 4


def _before_names(directory_fd: int, limit: int) -> tuple[str, ...]:
    """显式接管有界 scandir，保持 BP2，按 UTF-8 排序名字。

    Args:
        directory_fd: 借用的普通目录 fd。
        limit: 原 P1 条目上限。
    Returns:
        有界名字元组。
    Raises:
        BaseException: 原枚举/关闭/非法名字错误。
    """
    entries = None
    primary: BaseException | None = None
    names: list[str] = []
    try:
        entries = os.scandir(directory_fd)
        for entry in entries:
            if len(names) >= limit:
                raise _capacity()
            validate_file_name(entry.name)
            names.append(entry.name)
    except BaseException as exc:
        primary = exc
    if entries is not None:
        closing, entries = entries, None
        try:
            closing.close()
        except BaseException as exc:
            primary = _merge_cleanup_error(primary, exc)
    if primary is not None:
        raise primary
    try:
        return tuple(sorted(names, key=lambda value: value.encode("utf-8", errors="strict")))
    except UnicodeError as exc:
        raise _invalid() from exc


def _before_assert_file(parent_fd: int, name: str, expected: _BeforeFileSignature) -> None:
    """核已出生普通文件的全部稳定签名。

    Args:
        parent_fd: 父目录。
        name: 单级名字。
        expected: 首轮完整签名。
    Returns:
        无。
    Raises:
        NativeHistoryError: 名字/类型/权限/链接/内容修改证据漂移。
        OSError: stat 失败。
    """
    current = _before_named_stat(parent_fd, name)
    if (
        not stat.S_ISREG(current.st_mode)
        or current.st_uid != os.getuid()
        or current.st_nlink != 1
        or _body_stat_signature(current) != expected
    ):
        raise _invalid()


def _before_read_file(
    parent_fd: int,
    name: str,
    before: os.stat_result,
    entry: NativeMetadataManifestEntry,
    remaining: int,
    *,
    retain_raw: bool,
) -> bytes | None:
    """同一次有界内容序列核 L/H/真实 EOF；仅 metadata 保留 raw，关闭后再确认名字。

    Args:
        parent_fd: 父目录。
        name: 单级名字。
        before: 首次 nofollow stat。
        entry: 冻结 before 项。
        remaining: P1 总剩余额度。
        retain_raw: 仅四类 metadata 为 True。
    Returns:
        metadata 原 bytes，或未知普通文件的 None。
    Raises:
        NativeHistoryConflict: 稳定 L/H 与 before 不等。
        BaseException: 原身份、读取、关闭或控制流错误。
    """
    if not stat.S_ISREG(before.st_mode) or before.st_uid != os.getuid() or before.st_nlink != 1:
        raise _invalid()
    if entry.byte_length > remaining:
        raise _capacity()
    if before.st_size != entry.byte_length:
        raise NativeHistoryConflict()
    signature = _body_stat_signature(before)
    descriptor: int | None = None
    primary: BaseException | None = None
    raw: bytes | None = None
    try:
        try:
            descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent_fd)
        except OSError as exc:
            if isinstance(exc, FileNotFoundError) or exc.errno in {errno.ELOOP, errno.ENOTDIR}:
                raise _invalid() from exc
            raise
        if _body_stat_signature(os.fstat(descriptor)) != signature:
            raise _invalid()
        hasher = hashlib.sha256()
        chunks: list[bytes] = []
        total = 0
        while total < entry.byte_length:
            requested = min(8192, entry.byte_length - total)
            chunk = os.read(descriptor, requested)
            if type(chunk) is not bytes or not chunk or len(chunk) > requested:
                raise _invalid()
            hasher.update(chunk)
            if retain_raw:
                chunks.append(chunk)
            total += len(chunk)
        probe = os.read(descriptor, 1)
        if type(probe) is not bytes or probe:
            raise _invalid()
        if _body_stat_signature(os.fstat(descriptor)) != signature:
            raise _invalid()
        _before_assert_file(parent_fd, name, signature)
        if hasher.hexdigest() != entry.raw_sha256:
            raise NativeHistoryConflict()
        if retain_raw:
            raw = b"".join(chunks)
    except BaseException as exc:
        primary = exc
    if descriptor is not None:
        closing, descriptor = descriptor, None
        try:
            os.close(closing)
        except BaseException as exc:
            primary = _merge_cleanup_error(primary, exc)
    if primary is not None:
        raise primary
    _before_assert_file(parent_fd, name, signature)
    return raw


def _before_record_at(
    records: NativeHistoryRecordStore,
    policy: NativeHistoryPolicy,
    ticker: str,
    relative: str,
    name: str,
    reference: NativeFileVersionReference,
) -> tuple[NativeFileVersionRecordV1, NativeHistoryPolicy]:
    """每次非空引用均真实读取 S1 record 和其原 policy，并核完整位置。

    Args:
        records: 实际 S1 owner。
        policy: operation 原 P1。
        ticker: 固定 ticker。
        relative: owner 内四类 metadata 路径。
        name: 严格 codec 验证的文件名。
        reference: 本次出现的引用。
    Returns:
        已绑定完整 final_key 的真实 record 与本次重读原 policy。
    Raises:
        NativeHistoryError: S1 错误或完整位置/原 policy 错绑。
    """
    record = records.read_record(reference)
    historical = records.read_policy(record.policy_id)
    if (
        historical.policy_id != record.policy_id
        or native_policy_sha256(historical) != record.policy_sha256
        or record.repository_id != policy.repository_id
        or record.store_id != policy.store_id
        or historical.repository_id != policy.repository_id
        or historical.store_id != policy.store_id
        or (historical.endpoint_url, historical.region, historical.bucket)
        != (policy.endpoint_url, policy.region, policy.bucket)
        or record.final_key != f"{ticker}/{relative.rsplit('/', 1)[0]}/{name}"
    ):
        raise _invalid()
    return record, historical


def _before_project(
    payload: dict[str, JsonValue],
    relative: str,
    ticker: str,
    records: NativeHistoryRecordStore,
    policy: NativeHistoryPolicy,
    query: NativeFileVersionReference,
) -> NativeFileVersionRecordV1 | None:
    """从同次严格解码 raw 投影全部非空出现，不因查询命中提前返回。

    Args:
        payload: 既有 strict codec 返回的同 raw 对象。
        relative: 固定相对 metadata 路径。
        ticker: operation ticker。
        records: S1 owner。
        policy: 原 P1。
        query: 要查找的非空领域引用。
    Returns:
        该文件的匹配真实 record 或 None；所有其它出现也已核验。
    Raises:
        NativeHistoryError: 布局、位置、URI 或可选字段错绑。
    """
    positions = _checked_metadata_positions(payload, relative, ticker, records, policy)
    match: NativeFileVersionRecordV1 | None = None
    for position in positions.values():
        if position.reference == query:
            match = position.record
    return match


def _before_contents(
    directory_fd: int,
    relative: str,
    policy: NativeHistoryPolicy,
    before: dict[str, NativeMetadataManifestEntry],
    observation: _BeforeTreeObservation,
    records: NativeHistoryRecordStore,
    ticker: str,
    query: NativeFileVersionReference,
) -> None:
    """首遍完整内容与逐 ref 核验，fd 只按目录深度持有。

    Args:
        directory_fd: 当前普通目录。
        relative: 当前相对目录。
        policy: 原 P1。
        before: 冻结 before 路径映射。
        observation: 本次有界观察。
        records: S1 owner。
        ticker: 固定 ticker。
        query: 查询引用。
    Returns:
        无；观察只存签名/名字/manifest/匹配 record。
    Raises:
        BaseException: 原扫描、位置或清理故障。
    """
    limit = _before_entry_limit(policy)
    signature = _before_directory_signature(os.fstat(directory_fd))
    observation.directories[relative] = signature
    names = _before_names(directory_fd, limit)
    observation.names[relative] = names
    for name in names:
        path = f"{relative}/{name}" if relative else name
        if len(path.encode("utf-8", errors="strict")) > 4096:
            raise _invalid()
        current = _before_named_stat(directory_fd, name)
        if stat.S_ISDIR(current.st_mode):
            if not _allowed_metadata_directory(path) or len(observation.directories) - 1 >= limit:
                raise _invalid()
            expected_dir = _before_directory_signature(current)
            child: int | None = None
            primary: BaseException | None = None
            try:
                child = _before_open_directory(directory_fd, name)
                if child is None or _before_directory_signature(os.fstat(child)) != expected_dir:
                    raise _invalid()
                _before_contents(child, path, policy, before, observation, records, ticker, query)
            except BaseException as exc:
                primary = exc
            if child is not None:
                closing, child = child, None
                try:
                    os.close(closing)
                except BaseException as exc:
                    primary = _merge_cleanup_error(primary, exc)
            if primary is not None:
                raise primary
            if _before_directory_signature(_before_named_stat(directory_fd, name)) != expected_dir:
                raise _invalid()
        elif stat.S_ISREG(current.st_mode):
            if current.st_uid != os.getuid() or current.st_nlink != 1:
                raise _invalid()
            if len(observation.files) >= policy.max_metadata_files:
                raise _capacity()
            entry = before.get(path)
            if entry is None:
                raise NativeHistoryConflict()
            location = _metadata_location(path)
            raw = _before_read_file(
                directory_fd,
                name,
                current,
                entry,
                policy.max_metadata_bytes - observation.total,
                retain_raw=location is not None,
            )
            observation.files[path] = _body_stat_signature(current)
            observation.manifest.append(entry)
            observation.total += entry.byte_length
            if raw is not None and location is not None:
                payload = decode_file_metadata(raw, location_kind=location)
                match = _before_project(payload, path, ticker, records, policy, query)
                if match is not None:
                    observation.match = match
                del payload
            del raw
        else:
            raise _invalid()
    if _before_directory_signature(os.fstat(directory_fd)) != signature:
        raise _invalid()


def _before_stat_walk(
    directory_fd: int, relative: str, policy: NativeHistoryPolicy, observation: _BeforeTreeObservation
) -> None:
    """第二遍只枚举/stat，逐文件/目录/名字重核，不再读取或解析内容。

    Args:
        directory_fd: 同固定树的当前目录。
        relative: 相对目录。
        policy: 原 P1。
        observation: 首遍有界观察。
    Returns:
        无。
    Raises:
        BaseException: 原身份、枚举或清理故障。
    """
    signature = observation.directories[relative]
    if _before_directory_signature(os.fstat(directory_fd)) != signature:
        raise _invalid()
    names = _before_names(directory_fd, _before_entry_limit(policy))
    if names != observation.names[relative]:
        raise _invalid()
    for name in names:
        path = f"{relative}/{name}" if relative else name
        if path in observation.files:
            _before_assert_file(directory_fd, name, observation.files[path])
        else:
            expected = observation.directories[path]
            if _before_directory_signature(_before_named_stat(directory_fd, name)) != expected:
                raise _invalid()
            child: int | None = None
            primary: BaseException | None = None
            try:
                child = _before_open_directory(directory_fd, name)
                if child is None:
                    raise _invalid()
                _before_stat_walk(child, path, policy, observation)
            except BaseException as exc:
                primary = exc
            if child is not None:
                closing, child = child, None
                try:
                    os.close(closing)
                except BaseException as exc:
                    primary = _merge_cleanup_error(primary, exc)
            if primary is not None:
                raise primary
            if _before_directory_signature(_before_named_stat(directory_fd, name)) != expected:
                raise _invalid()
    if _before_directory_signature(os.fstat(directory_fd)) != signature:
        raise _invalid()


class _ReadIssuanceKind(Enum):
    """内存发行种类由实际入口决定，不能从 caller budget 反推。"""

    STANDARD = "STANDARD"
    HISTORICAL_BOUND = "HISTORICAL_BOUND"


@dataclass(frozen=True, slots=True)
class _ReadIssuance:
    """同 store 私有原对象绑定；不代表物理读取或外层 guard 证据。"""

    budget: NativeReadBudget
    reservation: NativeReadReservation
    attempt: NativeReadAttempt
    spec: NativeVersionReadSpec
    kind: _ReadIssuanceKind = _ReadIssuanceKind.STANDARD
    operation_policy_sha256: str | None = None
    current_policy_sha256: str | None = None
    history_policy_sha256: str | None = None
    bound: NativeReadLimits | None = None


def _replay_read_budget(operation: NativeHistoryOperationV1, limits: NativeReadLimits) -> NativeReadBudget:
    """按持久顺序完整重放全部 outcome，使用原预留额且永不退款。

    Args:
        operation: 已通过完整 P1 codec 的快照。
        limits: 原 P1 或逐字段 min 的四项上限。
    Returns:
        全部旧预留已收费的新预算；旧 token 只存在于局部。
    Raises:
        NativeHistoryError: 序号、selector、nullable、结果或容量不合法。
    """
    budget = NativeReadBudget(limits)
    seen: set[UUID] = set()
    for index, attempt in enumerate(operation.read_attempts, 1):
        if (
            attempt.ordinal != index
            or not isinstance(attempt.read_id, UUID)
            or attempt.read_id.int == 0
            or attempt.read_id in seen
            or (attempt.target_id is None) == (attempt.file_reference is None)
            or type(attempt.reserved_bytes) is not int
            or not 1 <= attempt.reserved_bytes <= _MAX_I64
        ):
            raise _invalid()
        seen.add(attempt.read_id)
        if attempt.outcome is NativeReadOutcome.RESERVED:
            if attempt.actual_received_bytes is not None:
                raise _invalid()
        elif attempt.outcome in {NativeReadOutcome.FAILED, NativeReadOutcome.COMPLETE}:
            actual = attempt.actual_received_bytes
            if type(actual) is not int or not 0 <= actual <= attempt.reserved_bytes:
                raise _invalid()
            if attempt.outcome is NativeReadOutcome.COMPLETE and actual != attempt.reserved_bytes - 1:
                raise _invalid()
        else:
            raise _invalid()
        token = budget.reserve(attempt.reserved_bytes - 1)
        if (token.ordinal, token.reserved_bytes) != (attempt.ordinal, attempt.reserved_bytes):
            raise _invalid()
    return budget


def _min_read_limits(first: NativeReadLimits, current: NativeReadLimits) -> NativeReadLimits:
    """四项独立取更紧上限，不改历史 P1 或其它 policy 字段。

    Args:
        first: 原策略上限。
        current: 当前部署上限。
    Returns:
        新的四项 min 上限。
    Raises:
        NativeHistoryError: 上限不合法。
    """
    return NativeReadLimits(*(min(a, b) for a, b in zip(first.as_tuple(), current.as_tuple(), strict=True)))


def _read_spec_from_record(record: NativeFileVersionRecordV1) -> NativeVersionReadSpec:
    """只从真实 record 的既有字段派生读取 spec，不重新解释位置。

    Args:
        record: 本次真实 oracle 返回的 S1 record。
    Returns:
        精确版本内容值；不是 GET 或 close 证明。
    Raises:
        NativeHistoryError: spec 字段非法。
    """
    return NativeVersionReadSpec(
        record.final_key, record.final_version_id, record.raw_sha256, record.byte_length, record.retain_until
    )


def _read_budget_transition(before: NativeHistoryOperationV1, after: NativeHistoryOperationV1) -> None:
    """只准单 append RESERVED 或一个旧 ref RESERVED->COMPLETE，恒定其它字段。

    Args:
        before: 已冻结完整旧快照。
        after: 已冻结完整新快照。
    Returns:
        无。
    Raises:
        NativeHistoryConflict: 多动作、其它字段、publication 或非法结果变化。
    """
    if before.state is not NativeOperationState.OPEN or replace(before, read_attempts=after.read_attempts) != after:
        raise NativeHistoryConflict()
    old, new = before.read_attempts, after.read_attempts
    if len(new) == len(old) + 1 and new[:-1] == old:
        last = new[-1]
        if (
            last.outcome is NativeReadOutcome.RESERVED
            and last.actual_received_bytes is None
            and last.ordinal == len(new)
        ):
            return
    elif len(new) == len(old):
        changed = [(a, b) for a, b in zip(old, new, strict=True) if a != b]
        if len(changed) == 1:
            a, b = changed[0]
            if (
                a.target_id is None
                and a.file_reference is not None
                and a.outcome is NativeReadOutcome.RESERVED
                and a.actual_received_bytes is None
                and b == replace(a, outcome=NativeReadOutcome.COMPLETE, actual_received_bytes=a.reserved_bytes - 1)
            ):
                return
    raise NativeHistoryConflict()


@dataclass(slots=True)
class _JsonSpanFrame:
    """有界 JSON 结构扫描栈帧，位置成员只允许 str/int。"""

    path: tuple[str | int, ...]
    start: int
    mapping: bool
    state: int = 0
    key: str = ""
    index: int = 0


def _json_string_end(raw: bytes, start: int) -> int:
    """跳过先经 strict codec 验证的完整 JSON string token。

    Args:
        raw: 同一原 bytes。
        start: 开引号位置。
    Returns:
        闭引号后 offset。
    Raises:
        NativeHistoryError: 结构与严格解码不一致。
    """
    index = start + 1
    while index < len(raw):
        if raw[index] == 34:
            return index + 1
        index += 2 if raw[index] == 92 else 1
    raise _invalid()


def _json_value_spans(raw: bytes, wanted: set[tuple[str | int, ...]]) -> dict[tuple[str | int, ...], tuple[int, int]]:
    """迭代扫描所有结构，只保存所需完整值 token 的原始 offset，不解析数字。

    Args:
        raw: 已经 strict codec 验证的原始 JSON。
        wanted: 精确对象 key/数组 ordinal 路径。
    Returns:
        每个目标的非空原值 span。
    Raises:
        NativeHistoryError: 结构分歧、遗漏或重复 span。
    """
    stack: list[_JsonSpanFrame] = []
    spans: dict[tuple[str | int, ...], tuple[int, int]] = {}
    pending: tuple[str | int, ...] | None = ()
    index = 0
    whitespace = b" \t\r\n"
    while pending is not None or stack:
        while index < len(raw) and raw[index] in whitespace:
            index += 1
        if index >= len(raw):
            raise _invalid()
        if pending is not None:
            path, pending = pending, None
            start = index
            char = raw[index]
            if char in (123, 91):
                stack.append(_JsonSpanFrame(path, start, char == 123))
                index += 1
                continue
            if char == 34:
                index = _json_string_end(raw, index)
            else:
                while index < len(raw) and raw[index] not in b" \t\r\n,]}":
                    index += 1
                if index == start:
                    raise _invalid()
            if path in wanted:
                if path in spans:
                    raise _invalid()
                spans[path] = (start, index)
            continue
        frame = stack[-1]
        char = raw[index]
        closing = False
        if frame.mapping:
            if frame.state == 0:
                if char == 125:
                    closing = True
                elif char == 34:
                    end = _json_string_end(raw, index)
                    value: JsonValue = json.loads(raw[index:end])
                    frame.key = _string(value)
                    frame.state = 1
                    index = end
                else:
                    raise _invalid()
            elif frame.state == 1:
                if char != 58:
                    raise _invalid()
                index += 1
                frame.state = 2
            elif frame.state == 2:
                pending = frame.path + (frame.key,)
                frame.state = 3
            elif char == 44:
                frame.state = 0
                index += 1
            elif char == 125:
                closing = True
            else:
                raise _invalid()
        elif frame.state == 0:
            if char == 93:
                closing = True
            else:
                pending = frame.path + (frame.index,)
                frame.index += 1
                frame.state = 1
        elif char == 44:
            frame.state = 0
            index += 1
        elif char == 93:
            closing = True
        else:
            raise _invalid()
        if closing:
            index += 1
            stack.pop()
            if frame.path in wanted:
                if frame.path in spans:
                    raise _invalid()
                spans[frame.path] = (frame.start, index)
    if raw[index:].strip(whitespace) or spans.keys() != wanted:
        raise _invalid()
    return spans


def _patch_metadata_reference_values(
    raw: bytes,
    location_kind: NativeFileLocationKind,
    assignments: tuple[NativeMetadataAssignment, ...],
    *,
    byte_cap: int,
) -> bytes:
    """按 G2 只替换完整 ref 值 token，保留 token 外全部原字节及数字词法。

    Args:
        raw: 同次固定 staging 文件读取的 raw。
        location_kind: 四类 strict metadata 之一。
        assignments: 仅此文件的完整 assignment。
        byte_cap: owner 派生的本文件剩余输出额度。
    Returns:
        唯一确定性输出 bytes；不写盘、不发行来源证明。
    Raises:
        NativeHistoryError: 布局/slot/结构不合法或输出容量不足。
    """
    if (
        type(raw) is not bytes
        or type(byte_cap) is not int
        or not 0 <= byte_cap <= _MAX_I64
        or len(raw) > _MAX_I64
        or not isinstance(assignments, tuple)
    ):
        raise _invalid()
    payload = decode_file_metadata(raw, location_kind=location_kind)
    files = payload.get("files")
    if not _is_array(files):
        raise _invalid()
    locations: dict[str, tuple[str | int, ...]] = {}
    for index, item in enumerate(files):
        if location_kind is NativeFileLocationKind.PROCESSED:
            if not isinstance(item, str):
                raise _invalid()
            locations[item] = ("file_history", item)
        else:
            if not _is_object(item) or not isinstance(item.get("name"), str):
                raise _invalid()
            name = _string(item["name"])
            locations[name] = ("files", index, "native_history")
    replacements: dict[tuple[str | int, ...], bytes] = {}
    targets: set[UUID] = set()
    relative: str | None = None
    for assignment in assignments:
        if not isinstance(assignment, NativeMetadataAssignment) or assignment.target_id in targets:
            raise _invalid()
        if relative is not None and relative != assignment.metadata_relative_path:
            raise _invalid()
        relative = assignment.metadata_relative_path
        if _metadata_location(relative) is not location_kind:
            raise _invalid()
        targets.add(assignment.target_id)
        path = locations.get(assignment.filename)
        if path is None or path in replacements:
            raise _invalid()
        replacements[path] = _dump(encode_native_file_reference(assignment.reference))
    spans = _json_value_spans(raw, set(replacements))
    patches = sorted((start, end, replacements[path]) for path, (start, end) in spans.items())
    removed = 0
    previous = 0
    for start, end, _ in patches:
        if not previous <= start < end <= len(raw):
            raise _invalid()
        removed += end - start
        previous = end
    total = len(raw) - removed
    if total > byte_cap:
        raise _capacity()
    for _, _, replacement in patches:
        if len(replacement) > byte_cap - total:
            raise _capacity()
        total += len(replacement)
    parts: list[bytes] = []
    cursor = 0
    for start, end, replacement in patches:
        parts.extend((raw[cursor:start], replacement))
        cursor = end
    parts.append(raw[cursor:])
    result = b"".join(parts) if patches else raw
    output = decode_file_metadata(result, location_kind=location_kind)
    output_files = output.get("files")
    if not _is_array(output_files):
        raise _invalid()
    history = output.get("file_history")
    actual: dict[str, NativeFileVersionReference | None] = {}
    for item in output_files:
        if location_kind is NativeFileLocationKind.PROCESSED:
            if not isinstance(item, str) or not _is_object(history):
                raise _invalid()
            actual[item] = decode_native_file_reference(history[item])
        else:
            if not _is_object(item):
                raise _invalid()
            actual[_string(item["name"])] = decode_native_file_reference(item["native_history"])
    if any(actual.get(assignment.filename) != assignment.reference for assignment in assignments):
        raise _invalid()
    return result


@dataclass(frozen=True, slots=True)
class _MetadataPosition:
    """单次树观察中的有界位置值，不缓存来源许可。"""

    reference: NativeFileVersionReference | None
    record: NativeFileVersionRecordV1 | None
    kind: NativeFileLocationKind
    uri: JsonValue = None
    length: JsonValue = None
    digest: JsonValue = None
    mime: JsonValue = None


@dataclass(slots=True)
class _DirectoryAnchor:
    """本调用已出生目录及其父名字绑定。"""

    fd: int
    parent: int | None
    name: str | Path
    signature: _BeforeDirectorySignature
    private: bool


@dataclass(slots=True)
class _MetadataSourceOwner:
    """入口持有的唯一 source 关闭尝试状态；callee 调用不转移外层清理责任。"""

    source: BinaryIO
    attempted: bool = False

    def close(self) -> None:
        """只尝试一次真实源关闭，失败标记不确定且不推断资源已经释放。

        Args:
            无；源由入口提供。
        Returns:
            无；成功只表示真实 close 已返回。
        Raises:
            BaseException: 源 close 的原错误对象，携带固定不确定性 note。
        """
        if self.attempted:
            return
        self.attempted = True
        try:
            self.source.close()
        except BaseException as exc:
            exc.add_note(_CLEANUP_UNCERTAIN_NOTE)
            raise


@dataclass(slots=True)
class _TreeHandle:
    """仅本次调用持有的深度 fd 链及首个单级 absence。"""

    anchors: list[_DirectoryAnchor] = field(default_factory=list)
    absent: tuple[int, str] | None = None


@dataclass(slots=True)
class _TreeEvidence:
    """有界单次树观察，只保留签名/manifest/位置，不保留整树正文。"""

    observation: _BeforeTreeObservation = field(default_factory=_BeforeTreeObservation)
    positions: dict[tuple[str, str], _MetadataPosition] = field(default_factory=dict)
    chain: tuple[_BeforeDirectorySignature, ...] = ()
    final_paths: frozenset[str] = frozenset()


def _tree_unsafe() -> NativeHistoryError:
    """标记实际路径身份不确定，沿用固定 INVALID_RECORD 和安全 uncertainty note。

    Args:
        无。
    Returns:
        必须 poison 的固定异常。
    Raises:
        无。
    """
    error = _invalid()
    error.add_note(_CLEANUP_UNCERTAIN_NOTE)
    return error


def _checked_metadata_positions(
    payload: dict[str, JsonValue],
    relative: str,
    ticker: str,
    records: NativeHistoryRecordStore,
    policy: NativeHistoryPolicy,
) -> dict[tuple[str, str], _MetadataPosition]:
    """同 raw 解码对象逐次核全部位置和真实 S1，供查询与无 query 扫描共享。

    Args:
        payload: 实际 strict codec 结果。
        relative: 实际 metadata 相对路径。
        ticker: 固定 ticker。
        records: 真实 S1 owner。
        policy: 原 P1/backend。
    Returns:
        每个真实 inventory 位置及可空 ref/record。
    Raises:
        NativeHistoryError: 布局或完整 key/URI/L/H/MIME 不符。
    """
    files = payload.get("files")
    kind = _metadata_location(relative)
    if not _is_array(files) or kind is None:
        raise _invalid()
    history = payload.get("file_history")
    result: dict[tuple[str, str], _MetadataPosition] = {}
    for item in files:
        uri: JsonValue = None
        length: JsonValue = None
        digest: JsonValue = None
        mime: JsonValue = None
        if kind is NativeFileLocationKind.PROCESSED:
            if not isinstance(item, str) or not _is_object(history):
                raise _invalid()
            name = item
            reference = decode_native_file_reference(history[name])
        else:
            if not _is_object(item):
                raise _invalid()
            name = _string(item["name"])
            reference = decode_native_file_reference(item["native_history"])
            uri, length, digest, mime = item["uri"], item.get("size"), item.get("sha256"), item.get("content_type")
        record: NativeFileVersionRecordV1 | None = None
        if reference is not None:
            record, historical = _before_record_at(records, policy, ticker, relative, name, reference)
            if kind is not NativeFileLocationKind.PROCESSED and (
                uri != f"s3://{historical.bucket}/{record.final_key}"
                or (length is not None and (type(length) is not int or length != record.byte_length))
                or (digest is not None and (not isinstance(digest, str) or digest != record.raw_sha256))
                or (mime is not None and (not isinstance(mime, str) or mime != record.content_type))
            ):
                raise _invalid()
        result[(relative, name)] = _MetadataPosition(reference, record, kind, uri, length, digest, mime)
    return result


def _tree_named_stat(parent: int | None, name: str | Path) -> os.stat_result:
    """复核已经枚举或绑定的名字，消失保留格式 ABI 并标记身份不确定。

    Args:
        parent: 已锚定父 fd；固定 workspace 为 None。
        name: 已经观察过的单级名或固定根。
    Returns:
        不跟随链接的真实 stat。
    Raises:
        NativeHistoryError: 已观察名字消失。
        OSError: 其它真实 stat 错误。
    """
    try:
        return os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError as exc:
        raise _tree_unsafe() from exc


def _tree_directory_signature(value: os.stat_result) -> _BeforeDirectorySignature:
    """提取新扫描链已观察目录签名，类型或 UID 漂移标记不确定。

    Args:
        value: 真实 nofollow 或 fd stat。
    Returns:
        完整目录签名。
    Raises:
        NativeHistoryError: 已观察目录身份不安全。
    """
    try:
        return _before_directory_signature(value)
    except NativeHistoryError as exc:
        raise _tree_unsafe() from exc


def _tree_open_observed_directory(parent: int, name: str) -> int:
    """打开已枚举或绑定的目录，不能将途中消失降为初始 absence。

    Args:
        parent: 已锚定父 fd。
        name: 已观察的目录名。
    Returns:
        由调用方关闭的真实 fd。
    Raises:
        BaseException: 身份漂移、I/O 或控制异常。
    """
    try:
        descriptor = _before_open_directory(parent, name)
    except NativeHistoryError as exc:
        if exc.code is NativeHistoryErrorCode.INVALID_RECORD:
            exc.add_note(_CLEANUP_UNCERTAIN_NOTE)
        raise
    if descriptor is None:
        raise _tree_unsafe()
    return descriptor


def _check_tree_handle(handle: _TreeHandle) -> None:
    """核全部已生祖先及首个单级 absence，禁止吞掉缺父或身份变更。

    Args:
        handle: 本调用 fd 链。
    Returns:
        无。
    Raises:
        NativeHistoryError: 目录签名、父名字或 absence 漂移。
        OSError: 真实 stat 失败。
    """
    for anchor in handle.anchors:
        current = os.fstat(anchor.fd)
        named = _tree_named_stat(anchor.parent, anchor.name)
        if (
            _tree_directory_signature(current) != anchor.signature
            or _tree_directory_signature(named) != anchor.signature
            or (anchor.private and stat.S_IMODE(current.st_mode) != 0o700)
        ):
            raise _tree_unsafe()
    if handle.absent is not None:
        parent, name = handle.absent
        try:
            os.stat(name, dir_fd=parent, follow_symlinks=False)
        except FileNotFoundError:
            return
        raise _tree_unsafe()


def _close_tree_handle(handle: _TreeHandle, primary: BaseException | None) -> BaseException | None:
    """逆序转移并关闭所有祖先，BP2 合并且失败资源绝不重试。

    Args:
        handle: 本调用 fd 链。
        primary: 已选主错。
    Returns:
        原主错或按 BP2 合并的错误。
    Raises:
        无；关闭错误转为返回值。
    """
    while handle.anchors:
        anchor = handle.anchors.pop()
        try:
            os.close(anchor.fd)
            if primary is None:
                named = _tree_named_stat(anchor.parent, anchor.name)
                if _tree_directory_signature(named) != anchor.signature:
                    raise _tree_unsafe()
        except BaseException as exc:
            primary = _merge_cleanup_error(primary, exc)
    return primary


def _open_tree_handle(
    workspace: Path,
    parts: tuple[str, ...],
    *,
    private_from: int | None = None,
    allow_absent: bool = False,
    create_from: int | None = None,
) -> _TreeHandle:
    """从固定 workspace 逐级 nofollow 打开，建立所有权后才出生资源。

    Args:
        workspace: store 固定根。
        parts: 仅 owner 派生的固定路径段。
        private_from: 开始要求0700的段序号。
        allow_absent: 允许首个单级 ENOENT，并保存其父绑定。
        create_from: 仅允许 owner 在该段起创建私有目录。
    Returns:
        仍持有深度 fd 的 handle，caller 必须关闭。
    Raises:
        BaseException: 依赖、身份或出生/关闭错误，保留控制流。
    """
    handle = _TreeHandle()
    primary: BaseException | None = None
    pending: int | None = None
    try:
        root = _before_open_directory(None, workspace)
        if root is None:
            raise NativeHistoryError(NativeHistoryErrorCode.NOT_FOUND)
        pending = root
        handle.anchors.append(_DirectoryAnchor(root, None, workspace, _tree_directory_signature(os.fstat(root)), False))
        pending = None
        for index, part in enumerate(parts):
            parent = handle.anchors[-1]
            descriptor = _before_open_directory(parent.fd, part)
            if descriptor is None and create_from is not None and index >= create_from:
                try:
                    os.mkdir(part, 0o700, dir_fd=parent.fd)
                except FileExistsError:
                    pass
                os.fsync(parent.fd)
                parent.signature = _tree_directory_signature(os.fstat(parent.fd))
                descriptor = _before_open_directory(parent.fd, part)
            if descriptor is None:
                if allow_absent:
                    handle.absent = (parent.fd, part)
                    return handle
                raise NativeHistoryError(NativeHistoryErrorCode.NOT_FOUND)
            private = private_from is not None and index >= private_from
            # fd 一经返回立即入 owner 槽，后续 mode/stat 错误也会关闭。
            pending = descriptor
            anchor = _DirectoryAnchor(
                descriptor, parent.fd, part, _tree_directory_signature(os.fstat(descriptor)), private
            )
            handle.anchors.append(anchor)
            pending = None
            if private and stat.S_IMODE(os.fstat(descriptor).st_mode) != 0o700:
                raise _tree_unsafe()
        return handle
    except BaseException as exc:
        if isinstance(exc, NativeHistoryError) and exc.code is NativeHistoryErrorCode.INVALID_RECORD:
            exc.add_note(_CLEANUP_UNCERTAIN_NOTE)
        primary = exc
    if pending is not None:
        closing, pending = pending, None
        try:
            os.close(closing)
        except BaseException as exc:
            primary = _merge_cleanup_error(primary, exc)
    primary = _close_tree_handle(handle, primary)
    if primary is not None:
        raise primary
    raise _tree_unsafe()


def _tree_file(
    parent: int,
    name: str,
    relative: str,
    initial: os.stat_result,
    remaining: int,
    *,
    private: bool,
    links: int,
    retain: bool,
    expected: NativeMetadataManifestEntry | None = None,
) -> tuple[NativeMetadataManifestEntry, bytes | None]:
    """同次真实内容读生成 manifest/raw，核完整签名、请求/EOF和成功 close。

    Args:
        parent: 已锚定父 fd。
        name: 实际单级名。
        relative: manifest 相对名。
        initial: 首次 nofollow stat。
        remaining: 本树有效剩余 byte cap。
        private: 是否要求0600。
        links: 已证明的1或精确 owner 双名2。
        retain: 只为 strict 文件或当前配对文件保留一个 raw。
        expected: 可选持久 manifest。
    Returns:
        实际 entry 与可空单文件 raw。
    Raises:
        BaseException: 实际身份/内容/容量/关闭错误。
    """
    if (
        not stat.S_ISREG(initial.st_mode)
        or initial.st_uid != os.getuid()
        or initial.st_nlink != links
        or (private and stat.S_IMODE(initial.st_mode) != 0o600)
    ):
        raise _tree_unsafe()
    length = initial.st_size
    if not 0 <= length <= remaining:
        raise _capacity()
    if expected is not None and length != expected.byte_length:
        raise NativeHistoryConflict()
    signature = _body_stat_signature(initial)
    descriptor: int | None = None
    chunks: list[bytes] = []
    digest = hashlib.sha256()
    primary: BaseException | None = None
    try:
        try:
            descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        except OSError as exc:
            if exc.errno in {errno.ENOENT, errno.ELOOP, errno.ENOTDIR}:
                raise _tree_unsafe() from exc
            raise
        if _body_stat_signature(os.fstat(descriptor)) != signature:
            raise _tree_unsafe()
        total = 0
        while total < length:
            requested = min(8192, length - total)
            raw = os.read(descriptor, requested)
            if type(raw) is not bytes or not raw or len(raw) > requested:
                raise _tree_unsafe()
            digest.update(raw)
            total += len(raw)
            if retain:
                chunks.append(raw)
        probe = os.read(descriptor, 1)
        if (
            type(probe) is not bytes
            or probe
            or _body_stat_signature(os.fstat(descriptor)) != signature
            or _body_stat_signature(_tree_named_stat(parent, name)) != signature
        ):
            raise _tree_unsafe()
    except BaseException as exc:
        primary = exc
    if descriptor is not None:
        closing, descriptor = descriptor, None
        try:
            os.close(closing)
        except BaseException as exc:
            primary = _merge_cleanup_error(primary, exc)
    if primary is not None:
        raise primary
    if _body_stat_signature(_tree_named_stat(parent, name)) != signature:
        raise _tree_unsafe()
    entry = NativeMetadataManifestEntry(relative, length, digest.hexdigest())
    if expected is not None and entry != expected:
        raise NativeHistoryConflict()
    return entry, b"".join(chunks) if retain else None


def _tree_directory_finals(paths: frozenset[str], relative: str) -> frozenset[str]:
    """从已声明完整 final 路径提取当前目录的单级 final 名。

    Args:
        paths: 来自当前 entry 或已声明 prepared/after 的有界路径集。
        relative: 当前实际相对目录。
    Returns:
        当前目录内允许作为业务 final 的名字；不提供内容或来源证明。
    Raises:
        无。
    """
    return frozenset(path.rsplit("/", 1)[-1] for path in paths if path.rpartition("/")[0] == relative)


def _tree_aliases(directory: int, names: tuple[str, ...], finals: frozenset[str]) -> dict[str, str]:
    """只识别精确本 owner final/temp 同 inode 双名；未知 temp 不清理或跳过。

    Args:
        directory: candidate 私有目录。
        names: 有界完整名字集。
        finals: 当前目录已声明业务 final 名；形似 temp 也不改变其身份。
    Returns:
        合法 alias 名到 final 名映射。
    Raises:
        NativeHistoryError: 未知temp、外部alias或链接数量不符。
    """
    aliases: dict[str, str] = {}
    for name in names:
        if name in finals:
            continue
        matched = re.fullmatch(r"\.(.+)\.[A-Za-z0-9_-]{8}\.tmp", name)
        if matched is None:
            continue
        final = matched.group(1)
        if final not in finals or final not in names or final in aliases.values():
            raise _tree_unsafe()
        first, second = _tree_named_stat(directory, name), _tree_named_stat(directory, final)
        if (
            not stat.S_ISREG(first.st_mode)
            or not stat.S_ISREG(second.st_mode)
            or first.st_nlink != 2
            or second.st_nlink != 2
            or (first.st_dev, first.st_ino) != (second.st_dev, second.st_ino)
            or first.st_uid != os.getuid()
            or stat.S_IMODE(first.st_mode) != 0o600
        ):
            raise _tree_unsafe()
        aliases[name] = final
    return aliases


def _scan_tree_contents(
    directory: int,
    relative: str,
    policy: NativeHistoryPolicy,
    records: NativeHistoryRecordStore,
    ticker: str,
    evidence: _TreeEvidence,
    *,
    private: bool,
    expected: dict[str, NativeMetadataManifestEntry] | None = None,
    pair: _AfterTreePair | None = None,
) -> None:
    """单遍完整内容与逐位置检查，只按目录深度持有 fd，不保留整树 raw。

    Args:
        directory: 根或子目录 fd。
        relative: 实际相对目录。
        policy: 实际原 P1或有效较紧 scan caps。
        records: 真实 S1 owner。
        ticker: 固定 ticker。
        evidence: 本次有界签名/manifest/positions。
        private: candidate0700/0600规则。
        expected: 可选完整持久 manifest。
    Returns:
        无；所有内容/位置进入有界 evidence。
    Raises:
        BaseException: 内容、布局、S1、容量或清理失败。
    """
    obs = evidence.observation
    limit = _before_entry_limit(policy)
    signature = _tree_directory_signature(os.fstat(directory))
    if private and stat.S_IMODE(os.fstat(directory).st_mode) != 0o700:
        raise _tree_unsafe()
    obs.directories[relative] = signature
    names = _before_names(directory, limit)
    obs.names[relative] = names
    finals = _tree_directory_finals(evidence.final_paths, relative)
    aliases = _tree_aliases(directory, names, finals) if private else {}
    for name in names:
        path = f"{relative}/{name}" if relative else name
        if len(path.encode("utf-8")) > 4096:
            raise _invalid()
        current = _tree_named_stat(directory, name)
        if _tree_directory_signature(os.fstat(directory)) != signature:
            raise _tree_unsafe()
        if name in aliases:
            obs.files[path] = _body_stat_signature(current)
            continue
        if stat.S_ISDIR(current.st_mode):
            if not _allowed_metadata_directory(path) or len(obs.directories) - 1 >= limit:
                raise _invalid()
            child: int | None = None
            primary: BaseException | None = None
            try:
                child = _tree_open_observed_directory(directory, name)
                if child is None or _tree_directory_signature(os.fstat(child)) != _tree_directory_signature(current):
                    raise _tree_unsafe()
                _scan_tree_contents(
                    child, path, policy, records, ticker, evidence, private=private, expected=expected, pair=pair
                )
            except BaseException as exc:
                primary = exc
            if child is not None:
                closing, child = child, None
                try:
                    os.close(closing)
                except BaseException as exc:
                    primary = _merge_cleanup_error(primary, exc)
            if primary is not None:
                raise primary
            if _tree_directory_signature(_tree_named_stat(directory, name)) != obs.directories[path]:
                raise _tree_unsafe()
        else:
            if len(obs.manifest) >= policy.max_metadata_files:
                raise _capacity()
            entry = expected.get(path) if expected is not None else None
            if expected is not None and entry is None:
                raise NativeHistoryConflict()
            kind = _metadata_location(path)
            if pair is not None and (not pair.partial or path in pair.expected):
                if entry is None:
                    raise NativeHistoryConflict()
                actual, raw = _read_after_pair_file(
                    directory, name, path, current, entry, policy.max_metadata_bytes - obs.total, records, ticker, pair
                )
            else:
                actual, raw = _tree_file(
                    directory,
                    name,
                    path,
                    current,
                    policy.max_metadata_bytes - obs.total,
                    private=private,
                    links=2 if name in aliases.values() else 1,
                    retain=kind is not None,
                    expected=entry,
                )
            obs.manifest.append(actual)
            obs.files[path] = _body_stat_signature(current)
            obs.total += actual.byte_length
            if raw is not None and kind is not None:
                positions = _checked_metadata_positions(
                    decode_file_metadata(raw, location_kind=kind), path, ticker, records, policy
                )
                evidence.positions.update(positions)
                del raw
    if _tree_directory_signature(os.fstat(directory)) != signature:
        raise _tree_unsafe()


def _tree_stat_only(directory: int, relative: str, policy: NativeHistoryPolicy, evidence: _TreeEvidence) -> None:
    """完整第二遍 stat/enumeration-only，不重读文件或 metadata。

    Args:
        directory: 仍锚定根 fd。
        relative: 当前相对目录。
        policy: 原扫描 cap。
        evidence: 首遍全部签名与名字。
    Returns:
        无。
    Raises:
        BaseException: 任何名字、签名或关闭漂移。
    """
    obs = evidence.observation
    if (
        _tree_directory_signature(os.fstat(directory)) != obs.directories[relative]
        or _before_names(directory, _before_entry_limit(policy)) != obs.names[relative]
    ):
        raise _tree_unsafe()
    for name in obs.names[relative]:
        path = f"{relative}/{name}" if relative else name
        current = _tree_named_stat(directory, name)
        if path in obs.files:
            if not stat.S_ISREG(current.st_mode) or _body_stat_signature(current) != obs.files[path]:
                raise _tree_unsafe()
        else:
            if _tree_directory_signature(current) != obs.directories[path]:
                raise _tree_unsafe()
            child: int | None = None
            primary: BaseException | None = None
            try:
                child = _tree_open_observed_directory(directory, name)
                if child is None:
                    raise _tree_unsafe()
                _tree_stat_only(child, path, policy, evidence)
            except BaseException as exc:
                primary = exc
            if child is not None:
                closing, child = child, None
                try:
                    os.close(closing)
                except BaseException as exc:
                    primary = _merge_cleanup_error(primary, exc)
            if primary is not None:
                raise primary
            if _tree_directory_signature(_tree_named_stat(directory, name)) != obs.directories[path]:
                raise _tree_unsafe()
    if _tree_directory_signature(os.fstat(directory)) != obs.directories[relative]:
        raise _tree_unsafe()


def _target_metadata_position(target: NativePublishIntent) -> tuple[str, str]:
    """由真实完整 final_key 和 location_kind 唯一推导 metadata path/name。

    Args:
        target: 原持久 publish intent。
    Returns:
        严格四类 metadata 相对路径与 filename。
    Raises:
        NativeHistoryError: key 深度、类别或位置不合法。
    """
    parts = target.final_key.split("/")
    filename = parts[-1]
    relative = "/".join(parts[1:-1]) + (
        "/tool_snapshot_meta.json" if target.location_kind is NativeFileLocationKind.PROCESSED else "/meta.json"
    )
    if _metadata_location(relative) is not target.location_kind:
        raise _invalid()
    return relative, filename


def _inventory_key(ticker: str, position: tuple[str, str]) -> str:
    """把已验证 metadata 位置还原完整对象键。

    Args:
        ticker: 冻结 ticker。
        position: metadata 相对路径和 filename。
    Returns:
        完整 key。
    Raises:
        无。
    """
    relative, name = position
    return f"{ticker}/{relative.rsplit('/', 1)[0]}/{name}"


def _metadata_manifest_map(
    entries: tuple[NativeMetadataManifestEntry, ...], policy: NativeHistoryPolicy
) -> dict[str, NativeMetadataManifestEntry]:
    """验证完整 tuple、排序、唯一、exact entry 及有界计数/总字节。

    Args:
        entries: 声明的完整 manifest。
        policy: 有效扫描容量。
    Returns:
        唯一路径表。
    Raises:
        NativeHistoryError: 格式、排序、重复或容量不合法。
    """
    if not isinstance(entries, tuple):
        raise _invalid()
    if len(entries) > policy.max_metadata_files:
        raise _capacity()
    result: dict[str, NativeMetadataManifestEntry] = {}
    total = 0
    previous: bytes | None = None
    for entry in entries:
        if not isinstance(entry, NativeMetadataManifestEntry) or _manifest(_manifest_json(entry)) != entry:
            raise _invalid()
        key = entry.relative_path.encode("utf-8")
        if previous is not None and key <= previous:
            raise _invalid()
        previous = key
        if entry.byte_length > policy.max_metadata_bytes - total:
            raise _capacity()
        total += entry.byte_length
        result[entry.relative_path] = entry
    return result


def _capture_tree_stat(
    directory: int, relative: str, policy: NativeHistoryPolicy, evidence: _TreeEvidence, *, private: bool
) -> None:
    """有界实际名字/stat 前置观察，不打开内容；后续单内容 pass 与末尾复核使用。

    Args:
        directory: 已锚定目录。
        relative: 实际相对路径。
        policy: 有效容量。
        evidence: 本调用观察。
        private: 是否 candidate 权限/alias规则。
    Returns:
        无。
    Raises:
        BaseException: 名字、类型、链接、容量或关闭错误。
    """
    obs = evidence.observation
    initial = os.fstat(directory)
    if private and stat.S_IMODE(initial.st_mode) != 0o700:
        raise _tree_unsafe()
    obs.directories[relative] = _tree_directory_signature(initial)
    names = _before_names(directory, _before_entry_limit(policy))
    obs.names[relative] = names
    aliases = _tree_aliases(directory, names, _tree_directory_finals(evidence.final_paths, relative)) if private else {}
    for name in names:
        path = f"{relative}/{name}" if relative else name
        if len(path.encode("utf-8")) > 4096:
            raise _invalid()
        info = _tree_named_stat(directory, name)
        if _tree_directory_signature(os.fstat(directory)) != obs.directories[relative]:
            raise _tree_unsafe()
        if stat.S_ISDIR(info.st_mode):
            if not _allowed_metadata_directory(path) or len(obs.directories) - 1 >= _before_entry_limit(policy):
                raise _invalid()
            child: int | None = None
            primary: BaseException | None = None
            try:
                child = _tree_open_observed_directory(directory, name)
                if child is None or _tree_directory_signature(os.fstat(child)) != _tree_directory_signature(info):
                    raise _tree_unsafe()
                _capture_tree_stat(child, path, policy, evidence, private=private)
            except BaseException as exc:
                primary = exc
            if child is not None:
                closing, child = child, None
                try:
                    os.close(closing)
                except BaseException as exc:
                    primary = _merge_cleanup_error(primary, exc)
            if primary is not None:
                raise primary
        else:
            links = 2 if name in aliases or name in aliases.values() else 1
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_nlink != links
                or (private and stat.S_IMODE(info.st_mode) != 0o600)
            ):
                raise _tree_unsafe()
            obs.files[path] = _body_stat_signature(info)
            if name not in aliases:
                if (
                    len(obs.manifest) >= policy.max_metadata_files
                    or info.st_size < 0
                    or info.st_size > policy.max_metadata_bytes - obs.total
                ):
                    raise _capacity()
                obs.total += info.st_size
                # 此处 hash 不是来源证明，正式内容 pass 必须替换全部占位 entry。
                obs.manifest.append(NativeMetadataManifestEntry(path, info.st_size, "0" * 64))
    if _tree_directory_signature(os.fstat(directory)) != obs.directories[relative]:
        raise _tree_unsafe()


def _refresh_written_parent(handle: _TreeHandle, expected_names: tuple[str, ...], entry_delta: int) -> None:
    """只更新本调用文件创建/链接改变的直接父目录时间，身份/权限/nlink 仍精确。

    Args:
        handle: 写入所持有的完整目录链。
        expected_names: 本次新增最终名后应精确保留的全体名字。
        entry_delta: 本次新增正式目录项数。
    Returns:
        无。
    Raises:
        NativeHistoryError: 目录身份或权限被外部更改。
    """
    anchor = handle.anchors[-1]
    signature = _tree_directory_signature(os.fstat(anchor.fd))
    if (
        signature[:4] != anchor.signature[:4]
        or signature[4] not in {anchor.signature[4], anchor.signature[4] + entry_delta}
        or _before_names(anchor.fd, len(expected_names) + 1) != expected_names
    ):
        raise _tree_unsafe()
    anchor.signature = signature


@dataclass(slots=True)
class _AfterTreePair:
    """首次 after 同调用双树读取状态；只保存签名与完整位置，不缓存 raw。"""

    root: int
    evidence: _TreeEvidence
    expected: dict[str, NativeMetadataManifestEntry]
    by_file: dict[str, tuple[NativeMetadataAssignment, ...]]
    policy: NativeHistoryPolicy
    partial: bool = False


def _relative_tree_parent(root: int, relative: str, evidence: _TreeEvidence) -> _TreeHandle:
    """从仍持有 candidate 根逐级打开本文件父目录，只拥有新出生子 fd。

    Args:
        root: 外层持有根。
        relative: 既有 manifest 的实际路径。
        evidence: 同调用首次 stat 捕获。
    Returns:
        必须成功关闭的子目录链；空链表示借用 root。
    Raises:
        BaseException: 身份、出生或清理故障。
    """
    handle = _TreeHandle()
    parent = root
    pending: int | None = None
    primary: BaseException | None = None
    relative_dir = ""
    try:
        for part in relative.split("/")[:-1]:
            relative_dir = f"{relative_dir}/{part}" if relative_dir else part
            pending = _tree_open_observed_directory(parent, part)
            if pending is None:
                raise _tree_unsafe()
            signature = _tree_directory_signature(os.fstat(pending))
            if signature != evidence.observation.directories[relative_dir]:
                raise _tree_unsafe()
            handle.anchors.append(_DirectoryAnchor(pending, parent, part, signature, True))
            parent, pending = pending, None
        return handle
    except BaseException as exc:
        primary = exc
    if pending is not None:
        closing, pending = pending, None
        try:
            os.close(closing)
        except BaseException as exc:
            primary = _merge_cleanup_error(primary, exc)
    primary = _close_tree_handle(handle, primary)
    if primary is not None:
        raise primary
    raise _tree_unsafe()


def _compare_unknown_tree_file(
    first_parent: int,
    second_parent: int,
    name: str,
    relative: str,
    first_stat: os.stat_result,
    second_stat: os.stat_result,
    first_expected: NativeMetadataManifestEntry,
    second_expected: NativeMetadataManifestEntry,
    remaining: int,
) -> tuple[NativeMetadataManifestEntry, NativeMetadataManifestEntry]:
    """未知文件只做双 fd 流式实际字节比较/哈希/EOF，不保留完整正文。

    Args:
        first_parent: prepared 父 fd。
        second_parent: candidate 父 fd。
        name: 相同单级名。
        relative: 冻结相对路径。
        first_stat: prepared 首 stat。
        second_stat: candidate 同调用首 stat。
        first_expected: 持久 prepared entry。
        second_expected: 声明 after entry。
        remaining: candidate 剩余有效容量。
    Returns:
        两边实际完整 entry。
    Raises:
        BaseException: 实际字节不等、身份/EOF/资源故障。
    """
    descriptors: list[tuple[int, int, os.stat_result]] = []
    primary: BaseException | None = None
    first_digest, second_digest = hashlib.sha256(), hashlib.sha256()
    try:
        if (
            first_expected != second_expected
            or first_stat.st_size != first_expected.byte_length
            or second_stat.st_size != second_expected.byte_length
        ):
            raise NativeHistoryConflict()
        if second_stat.st_size > remaining:
            raise _capacity()
        for parent, info, private in ((first_parent, first_stat, False), (second_parent, second_stat, True)):
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_nlink not in ({1, 2} if private else {1})
                or (private and stat.S_IMODE(info.st_mode) != 0o600)
            ):
                raise _tree_unsafe()
            try:
                descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
            except OSError as exc:
                if exc.errno in {errno.ENOENT, errno.ELOOP, errno.ENOTDIR}:
                    raise _tree_unsafe() from exc
                raise
            descriptors.append((descriptor, parent, info))
            if _body_stat_signature(os.fstat(descriptor)) != _body_stat_signature(info):
                raise _tree_unsafe()
        first_fd, second_fd = descriptors[0][0], descriptors[1][0]
        first_buffer = second_buffer = b""
        first_total = second_total = consumed = 0
        length = first_expected.byte_length
        while consumed < length:
            if not first_buffer:
                requested = min(8192, length - first_total)
                first_buffer = os.read(first_fd, requested)
                if type(first_buffer) is not bytes or not first_buffer or len(first_buffer) > requested:
                    raise _tree_unsafe()
                first_total += len(first_buffer)
                first_digest.update(first_buffer)
            if not second_buffer:
                requested = min(8192, length - second_total)
                second_buffer = os.read(second_fd, requested)
                if type(second_buffer) is not bytes or not second_buffer or len(second_buffer) > requested:
                    raise _tree_unsafe()
                second_total += len(second_buffer)
                second_digest.update(second_buffer)
            overlap = min(len(first_buffer), len(second_buffer))
            if first_buffer[:overlap] != second_buffer[:overlap]:
                raise NativeHistoryConflict()
            consumed += overlap
            first_buffer, second_buffer = first_buffer[overlap:], second_buffer[overlap:]
        for descriptor, parent, info in descriptors:
            probe = os.read(descriptor, 1)
            if (
                type(probe) is not bytes
                or probe
                or _body_stat_signature(os.fstat(descriptor)) != _body_stat_signature(info)
                or _body_stat_signature(_tree_named_stat(parent, name)) != _body_stat_signature(info)
            ):
                raise _tree_unsafe()
    except BaseException as exc:
        primary = exc
    while descriptors:
        descriptor, parent, info = descriptors.pop()
        try:
            os.close(descriptor)
            if primary is None and _body_stat_signature(_tree_named_stat(parent, name)) != _body_stat_signature(info):
                raise _tree_unsafe()
        except BaseException as exc:
            primary = _merge_cleanup_error(primary, exc)
    if primary is not None:
        raise primary
    first = NativeMetadataManifestEntry(relative, first_expected.byte_length, first_digest.hexdigest())
    second = NativeMetadataManifestEntry(relative, second_expected.byte_length, second_digest.hexdigest())
    if first != first_expected or second != second_expected:
        raise NativeHistoryConflict()
    return first, second


def _read_after_pair_file(
    first_parent: int,
    name: str,
    relative: str,
    first_stat: os.stat_result,
    first_expected: NativeMetadataManifestEntry,
    first_remaining: int,
    records: NativeHistoryRecordStore,
    ticker: str,
    pair: _AfterTreePair,
) -> tuple[NativeMetadataManifestEntry, bytes | None]:
    """双树每文件只读一次；strict raw G2 派生，unknown 双 fd 流式逐字节比较。

    Args:
        first_parent: prepared 父。
        name: 实际文件名。
        relative: 相同路径。
        first_stat: prepared 首身份。
        first_expected: 持久 prepared entry。
        first_remaining: prepared 剩余容量。
        records: 真实 S1。
        ticker: 固定 ticker。
        pair: candidate 首 stat 与 after 条目、assignment。
    Returns:
        prepared 实际 entry 与 strict raw；unknown raw 为 None。
    Raises:
        BaseException: 来源、G2字节、S1或资源不符。
    """
    handle = _TreeHandle()
    primary: BaseException | None = None
    actual: NativeMetadataManifestEntry | None = None
    prepared_raw: bytes | None = None
    try:
        handle = _relative_tree_parent(pair.root, relative, pair.evidence)
        parent = handle.anchors[-1].fd if handle.anchors else pair.root
        current = _tree_named_stat(parent, name)
        if _body_stat_signature(current) != pair.evidence.observation.files.get(relative):
            raise _tree_unsafe()
        expected_after = pair.expected.get(relative)
        if expected_after is None:
            raise NativeHistoryConflict()
        kind = _metadata_location(relative)
        remaining = pair.policy.max_metadata_bytes - pair.evidence.observation.total
        if kind is None:
            if pair.by_file.get(relative):
                raise _invalid()
            if first_expected.byte_length > first_remaining:
                raise _capacity()
            if pair.partial:
                expected_after = first_expected
            actual, candidate = _compare_unknown_tree_file(
                first_parent, parent, name, relative, first_stat, current, first_expected, expected_after, remaining
            )
        else:
            actual, prepared_raw = _tree_file(
                first_parent,
                name,
                relative,
                first_stat,
                first_remaining,
                private=False,
                links=1,
                retain=True,
                expected=first_expected,
            )
            if prepared_raw is None:
                raise _invalid()
            patched = _patch_metadata_reference_values(
                prepared_raw, kind, pair.by_file.get(relative, ()), byte_cap=remaining
            )
            if pair.partial:
                expected_after = NativeMetadataManifestEntry(
                    relative, len(patched), hashlib.sha256(patched).hexdigest()
                )
            candidate, candidate_raw = _tree_file(
                parent,
                name,
                relative,
                current,
                remaining,
                private=True,
                links=current.st_nlink,
                retain=True,
                expected=expected_after,
            )
            if prepared_raw is None or candidate_raw is None:
                raise _invalid()
            if candidate_raw != patched:
                raise NativeHistoryConflict()
            pair.evidence.positions.update(
                _checked_metadata_positions(
                    decode_file_metadata(candidate_raw, location_kind=kind), relative, ticker, records, pair.policy
                )
            )
        pair.evidence.observation.manifest.append(candidate)
        pair.evidence.observation.total += candidate.byte_length
        _check_tree_handle(handle)
    except BaseException as exc:
        primary = exc
    primary = _close_tree_handle(handle, primary)
    if primary is not None:
        raise primary
    if actual is None:
        raise _invalid()
    return actual, prepared_raw


class NativeHistoryJournalStore:
    """绑定固定 workspace、repository 和 backend 的 operation owner。"""

    def __init__(
        self,
        workspace_root: Path,
        current_policy: NativeHistoryPolicy,
        *,
        create_directories: bool,
    ) -> None:
        """建立或只读绑定固定 owner 根。

        Args:
            workspace_root: workspace 根目录。
            current_policy: 当前部署策略。
            create_directories: 是否允许建立固定目录。
        Returns:
            无。
        Raises:
            NativeHistoryError: owner 目录或策略不安全。
            OSError: 目录 I/O 失败。
        """

        if not isinstance(workspace_root, Path) or not isinstance(current_policy, NativeHistoryPolicy):
            raise _invalid()
        self._workspace_root = workspace_root.resolve()
        self._current_policy = current_policy
        self._create_directories = create_directories
        self._records = NativeHistoryRecordStore(
            self._workspace_root, current_policy, create_directories=create_directories
        )
        self._root = self._workspace_root / ".dayu" / "fins_history" / "v1" / str(current_policy.repository_id)
        self._operations = self._root / "operations"
        self._policies = self._root / "policies"
        self._lock = threading.RLock()
        self._poisoned = False
        self._frozen_candidates: dict[tuple[str, UUID], tuple[UUID, str, int, str, int, int]] = {}
        self._read_issuance: dict[tuple[str, UUID], _ReadIssuance] = {}
        self._native_core: _FsStorageInfra | None = None
        self._native_recovery_context: _NativeReadRecoveryState | None = None

    def _open_chain_fd(self, end: Path) -> int:
        """从 workspace 句柄逐级 nofollow 打开固定 owner 目录。

        Args:
            end: 固定根下的目标目录。
        Returns:
            调用方必须成功关闭的目标目录句柄。
        Raises:
            NativeHistoryError: 路径不安全或缺失。
            OSError: open/fstat/close 失败。
        """

        descriptor = os.open(self._workspace_root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            _directory_fd_stat(descriptor, private=False)
            for part in end.relative_to(self._workspace_root).parts:
                try:
                    child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=descriptor)
                except FileNotFoundError as exc:
                    raise NativeHistoryError(NativeHistoryErrorCode.NOT_FOUND) from exc
                try:
                    _directory_fd_stat(child, private=part != ".dayu")
                except BaseException as exc:
                    _close_fd_checked(child, exc)
                    raise
                parent = descriptor
                descriptor = child
                _close_fd_checked(parent, None)
            return descriptor
        except BaseException as exc:
            _close_fd_checked(descriptor, exc)
            raise

    def _assert_chain_matches_fd(self, end: Path, original_fd: int) -> None:
        """确认固定路径仍指向已打开的同一个 owner 目录。

        Args:
            end: 固定 owner 目录路径。
            original_fd: 本次读写使用的目录句柄。
        Returns:
            无。
        Raises:
            NativeHistoryError: 路径身份已替换。
            OSError: 重开或关闭失败。
        """

        reopened = self._open_chain_fd(end)
        primary: BaseException | None = None
        try:
            original_stat = os.fstat(original_fd)
            reopened_stat = os.fstat(reopened)
            if (original_stat.st_dev, original_stat.st_ino) != (reopened_stat.st_dev, reopened_stat.st_ino):
                raise _invalid()
        except BaseException as exc:
            primary = exc
        _close_fd_checked(reopened, primary)

    def _open_ticker_fd(self, ticker: str) -> int | None:
        """仅从固定 workspace/portfolio 和 canonical ticker 派生读取根。

        Args:
            ticker: operation 自身的规范 ticker。
        Returns:
            已打开 ticker 目录句柄；不存在时为空。
        Raises:
            NativeHistoryError: 路径、目录类型或身份非法。
            OSError: 打开或关闭失败。
        """

        normalized = try_normalize_ticker(ticker)
        if normalized is None or normalized.canonical != ticker:
            raise _invalid()
        workspace_fd = os.open(self._workspace_root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        portfolio_fd: int | None = None
        ticker_fd: int | None = None
        primary: BaseException | None = None
        try:
            _directory_fd_stat(workspace_fd, private=False)
            try:
                portfolio_fd = _open_metadata_directory(workspace_fd, "portfolio")
            except FileNotFoundError:
                pass
            if portfolio_fd is not None:
                try:
                    ticker_fd = _open_metadata_directory(portfolio_fd, ticker)
                except FileNotFoundError:
                    pass
        except BaseException as exc:
            primary = exc
        for descriptor in (portfolio_fd, workspace_fd):
            if descriptor is None:
                continue
            try:
                os.close(descriptor)
            except BaseException as exc:
                primary = _merge_cleanup_error(primary, exc)
        if primary is not None:
            if ticker_fd is not None:
                try:
                    os.close(ticker_fd)
                except BaseException as exc:
                    primary = _merge_cleanup_error(primary, exc)
            raise primary
        return ticker_fd

    def _scan_initial_before(self, ticker: str) -> tuple[bool, tuple[NativeMetadataManifestEntry, ...]]:
        """从固定 ticker 根重扫完整 before 树并验证目录闭包。

        Args:
            ticker: operation 的规范 ticker。
        Returns:
            真实目录存在性与按 UTF-8 路径排序的原字节清单。
        Raises:
            NativeHistoryError: 文件、strict metadata 或闭包非法。
            OSError: 枚举、读或关闭失败。
        """

        ticker_fd = self._open_ticker_fd(ticker)
        if ticker_fd is None:
            rechecked = self._open_ticker_fd(ticker)
            if rechecked is not None:
                _close_fd_checked(rechecked, None)
                raise _invalid()
            return False, ()
        primary: BaseException | None = None
        result: tuple[NativeMetadataManifestEntry, ...] | None = None
        try:
            original_stat = os.fstat(ticker_fd)
            files: list[NativeMetadataManifestEntry] = []
            directories: set[str] = set()
            _scan_metadata_directory(ticker_fd, "", self._current_policy, files, directories, 0)
            result = tuple(sorted(files, key=lambda entry: entry.relative_path.encode("utf-8")))
            _validate_metadata_directory_closure(result, directories)
            scanned_stat = os.fstat(ticker_fd)
            original_identity = (
                original_stat.st_dev,
                original_stat.st_ino,
                original_stat.st_mtime_ns,
                original_stat.st_ctime_ns,
            )
            if (
                scanned_stat.st_dev,
                scanned_stat.st_ino,
                scanned_stat.st_mtime_ns,
                scanned_stat.st_ctime_ns,
            ) != original_identity:
                raise _invalid()
            reopened = self._open_ticker_fd(ticker)
            if reopened is None:
                raise _invalid()
            reopened_primary: BaseException | None = None
            try:
                reopened_stat = os.fstat(reopened)
                if (
                    reopened_stat.st_dev,
                    reopened_stat.st_ino,
                    reopened_stat.st_mtime_ns,
                    reopened_stat.st_ctime_ns,
                ) != original_identity:
                    raise _invalid()
            except BaseException as exc:
                reopened_primary = exc
            _close_fd_checked(reopened, reopened_primary)
        except BaseException as exc:
            primary = exc
        _close_fd_checked(ticker_fd, primary)
        if result is None:
            raise _invalid()
        return True, result

    def _preexisting_initial(self, path: Path, raw: bytes) -> bool:
        """在新建前识别 exact 已有 journal 并完成目录持久证据。

        Args:
            path: 固定 operation final 路径。
            raw: 期望初始 canonical 字节。
        Returns:
            final 是否已精确存在。
        Raises:
            NativeHistoryConflict: 同 id 字节不同。
            NativeHistoryError: 文件不安全。
            OSError: 读取、fsync 或 close 失败。
        """

        directory_fd = self._open_chain_fd(self._operations)
        found = False
        primary: BaseException | None = None
        try:
            try:
                existing = _private_read(
                    path,
                    _operation_byte_cap(self._current_policy),
                    directory_fd,
                    links=self._journal_link_count(path, directory_fd),
                )
            except NativeHistoryError as exc:
                if exc.code is not NativeHistoryErrorCode.NOT_FOUND:
                    raise
            else:
                if existing != raw:
                    raise NativeHistoryConflict()
                found = True
                _fsync_directory(directory_fd)
                self._assert_chain_matches_fd(self._operations, directory_fd)
        except BaseException as exc:
            primary = exc
        try:
            _close_fd_checked(directory_fd, primary)
        except BaseException:
            if found:
                self._poisoned = True
            raise
        return found

    def _policies_by_id(self) -> dict[UUID, NativeHistoryPolicy]:
        """安全枚举正式 policy 和合法未决 S1 temp。

        Args:
            无。
        Returns:
            同 backend 的可信正式历史策略。
        Raises:
            NativeHistoryError: 未知目录项、文件或容量非法。
            OSError: 枚举和读取失败。
        """

        directory_fd = self._open_chain_fd(self._policies)
        try:
            names: list[str] = []
            entries = None
            scan_error: BaseException | None = None
            try:
                entries = os.scandir(directory_fd)
                for entry in entries:
                    if len(names) >= _MAX_POLICY_ENTRIES:
                        raise _capacity()
                    names.append(entry.name)
            except BaseException as exc:
                scan_error = exc
            if entries is not None:
                # close 尝试前转移 iterator 所有权，失败不重试；外层 fd 仍继续清理。
                closing_entries, entries = entries, None
                try:
                    closing_entries.close()
                except BaseException as exc:
                    scan_error = _merge_cleanup_error(scan_error, exc)
            if scan_error is not None:
                raise scan_error
            finals: dict[UUID, Path] = {}
            temps: dict[UUID, list[Path]] = {}
            for name in names:
                final_match = _POLICY_FINAL.fullmatch(name)
                temp_match = _POLICY_TEMP.fullmatch(name)
                if final_match is not None:
                    policy_id = _uuid(final_match.group(1))
                    finals[policy_id] = self._policies / name
                elif temp_match is not None:
                    policy_id = _uuid(temp_match.group(1))
                    temps.setdefault(policy_id, []).append(self._policies / name)
                else:
                    raise _invalid()
            policies: dict[UUID, NativeHistoryPolicy] = {}
            for policy_id, path in finals.items():
                file_stat = os.stat(path.name, dir_fd=directory_fd, follow_symlinks=False)
                linked_temps = [
                    temp
                    for temp in temps.get(policy_id, [])
                    if (temp_stat := os.stat(temp.name, dir_fd=directory_fd, follow_symlinks=False)).st_dev
                    == file_stat.st_dev
                    and temp_stat.st_ino == file_stat.st_ino
                ]
                if file_stat.st_nlink not in {1, 2} or (file_stat.st_nlink == 2) != (len(linked_temps) == 1):
                    raise _invalid()
                anchored_raw = _private_read(path, _POLICY_BYTES, directory_fd, links=file_stat.st_nlink)
                policy = self._records.read_policy(policy_id)
                if anchored_raw != encode_native_policy(policy):
                    raise _invalid()
                policies[policy_id] = policy
            for policy_id, paths in temps.items():
                final = finals.get(policy_id)
                final_stat = None if final is None else os.stat(final.name, dir_fd=directory_fd, follow_symlinks=False)
                for path in paths:
                    file_stat = os.stat(path.name, dir_fd=directory_fd, follow_symlinks=False)
                    if file_stat.st_nlink not in {1, 2}:
                        raise _invalid()
                    if file_stat.st_nlink == 2 and (
                        final_stat is None
                        or (file_stat.st_dev, file_stat.st_ino) != (final_stat.st_dev, final_stat.st_ino)
                    ):
                        raise _invalid()
                    _private_read(path, _POLICY_BYTES, directory_fd, links=file_stat.st_nlink)
            self._assert_chain_matches_fd(self._policies, directory_fd)
        except BaseException as exc:
            _close_fd_checked(directory_fd, exc)
            raise
        _close_fd_checked(directory_fd, None)
        return policies

    def _operation_path(self, operation_id: str) -> Path:
        """从 canonical operation id 派生固定 journal 路径。

        Args:
            operation_id: 32 位小写 hex。
        Returns:
            owner 内固定路径。
        Raises:
            NativeHistoryError: id 非法。
        """

        if not isinstance(operation_id, str) or _OPERATION_ID.fullmatch(operation_id) is None:
            raise _invalid()
        return self._operations / f"{operation_id}.json"

    def _journal_link_count(self, path: Path, directory_fd: int) -> int:
        """仅认可与固定 owner temp 同 inode 的短暂双链接。

        Args:
            path: 已由 operation id 派生的 journal final。
            directory_fd: 已逐级 nofollow 打开的 operations 句柄。
        Returns:
            final 的安全硬链接数。
        Raises:
            NativeHistoryError: 外部 alias 或不安全 temp。
            OSError: 文件系统检查失败。
        """

        try:
            final_stat = os.stat(path.name, dir_fd=directory_fd, follow_symlinks=False)
        except FileNotFoundError as exc:
            raise NativeHistoryError(NativeHistoryErrorCode.NOT_FOUND) from exc
        if final_stat.st_nlink == 1:
            _private_stat(path, directory_fd)
            return 1
        if final_stat.st_nlink != 2:
            raise _invalid()
        _private_stat(path, directory_fd, links=2)
        prefix = f".{path.name}."
        matches: list[Path] = []
        entries = None
        scan_error: BaseException | None = None
        try:
            entries = os.scandir(directory_fd)
            for entry in entries:
                name = entry.name
                if not name.startswith(prefix) or not name.endswith(".tmp"):
                    continue
                suffix = name[len(prefix) : -4]
                if re.fullmatch(r"[A-Za-z0-9_-]{8}", suffix) is None:
                    continue
                temp = self._operations / name
                temp_stat = _private_stat(temp, directory_fd, links=2)
                if (temp_stat.st_dev, temp_stat.st_ino) == (final_stat.st_dev, final_stat.st_ino):
                    matches.append(temp)
        except BaseException as exc:
            scan_error = exc
        if entries is not None:
            # close 尝试前转移 iterator 所有权，失败不重试；外层 fd 仍继续清理。
            closing_entries, entries = entries, None
            try:
                closing_entries.close()
            except BaseException as exc:
                scan_error = _merge_cleanup_error(scan_error, exc)
        if scan_error is not None:
            raise scan_error
        if len(matches) != 1:
            raise _invalid()
        return 2

    def read_operation(self, operation_id: str) -> NativeHistoryOperationV1:
        """按可信历史 policy 上限读取并严格解码原 journal。

        Args:
            operation_id: canonical 批次 id。
        Returns:
            原始 policy 绑定的 operation。
        Raises:
            NativeHistoryError: 缺失、身份冲突或不规范。
            OSError: 读取或关闭失败。
        """

        with self._lock:
            path = self._operation_path(operation_id)
            policies = self._policies_by_id()
            if not policies:
                raise NativeHistoryError(NativeHistoryErrorCode.NOT_FOUND)
            max_bytes = max(_operation_byte_cap(policy) for policy in policies.values())
            max_nodes = max(
                _operation_node_cap(
                    policy.max_operation_targets,
                    policy.read_limits.max_backend_attempts,
                    policy.max_metadata_files * 3,
                )
                for policy in policies.values()
            )
            directory_fd = self._open_chain_fd(self._operations)
            try:
                raw = _private_read(
                    path,
                    max_bytes,
                    directory_fd,
                    links=self._journal_link_count(path, directory_fd),
                )
                self._assert_chain_matches_fd(self._operations, directory_fd)
            except BaseException as exc:
                _close_fd_checked(directory_fd, exc)
                raise
            _close_fd_checked(directory_fd, None)
            untrusted = _parse(raw, max_bytes, max_nodes)
            policy_id = _uuid(untrusted.get("policy_id"))
            policy = policies.get(policy_id)
            if policy is None:
                raise NativeHistoryError(NativeHistoryErrorCode.NOT_FOUND)
            if untrusted.get("policy_sha256") != native_policy_sha256(policy):
                raise _invalid()
            result = decode_native_operation(raw, policy)
            if result.operation_id != operation_id:
                raise _invalid()
            return result

    def create_operation_once(self, initial: NativeHistoryOperationV1) -> None:
        """把初始 OPEN 以同目录 temp 和 no-replace 首次持久绑定。

        Args:
            initial: 当前 policy 的空目标、空 attempt 初始快照。
        Returns:
            无；重复完全相同字节时幂等。
        Raises:
            NativeHistoryError: 初态、policy 或 owner 不可发布。
            NativeHistoryConflict: 同 id 已绑定不同字节。
            OSError: temp、fsync、link 或 close 失败。
        """

        with self._lock:
            if self._poisoned or not self._create_directories:
                raise NativeHistoryError(NativeHistoryErrorCode.MIGRATION_REQUIRED)
            if (
                not isinstance(initial, NativeHistoryOperationV1)
                or initial.state is not NativeOperationState.OPEN
                or initial.targets_frozen
                or initial.targets
                or initial.delete_targets
                or initial.read_attempts
                or initial.prepared_manifest is not None
                or initial.after_manifest is not None
                or initial.assignments
                or initial.policy_id != self._current_policy.policy_id
            ):
                raise _invalid()
            try:
                policies = self._policies_by_id()
                if policies.get(initial.policy_id) != self._current_policy:
                    raise _invalid()
                raw = encode_native_operation(initial, self._current_policy)
                if decode_native_operation(raw, self._current_policy) != initial:
                    raise _invalid()
                target = self._operation_path(initial.operation_id)
                if self._preexisting_initial(target, raw):
                    return
                before_exists, before_manifest = self._scan_initial_before(initial.ticker)
                if before_exists != initial.before_target_exists or before_manifest != initial.before_manifest:
                    raise _invalid()
            except BaseException as exc:
                if _begin_failure_is_uncertain(exc):
                    self._poisoned = True
                raise
            directory_fd: int | None = None
            temp_name: str | None = None
            descriptor: int | None = None
            primary: BaseException | None = None
            try:
                directory_fd = self._open_chain_fd(self._operations)
                temp_name = f".{target.name}.{uuid4().hex[:8]}.tmp"
                descriptor = os.open(
                    temp_name,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                    0o600,
                    dir_fd=directory_fd,
                )
                temp_stat = os.fstat(descriptor)
                if (
                    not stat.S_ISREG(temp_stat.st_mode)
                    or temp_stat.st_uid != os.getuid()
                    or stat.S_IMODE(temp_stat.st_mode) != 0o600
                    or temp_stat.st_nlink != 1
                ):
                    raise _invalid()
                written = 0
                while written < len(raw):
                    amount = os.write(descriptor, raw[written:])
                    if amount <= 0:
                        raise OSError("native history journal temp write was incomplete")
                    written += amount
                os.fsync(descriptor)
                os.close(descriptor)
                descriptor = None
                temp_path = self._operations / temp_name
                _verify_created_file_binding(temp_path, raw, temp_stat, directory_fd, links=1)
                linked = False
                try:
                    os.link(
                        temp_name,
                        target.name,
                        src_dir_fd=directory_fd,
                        dst_dir_fd=directory_fd,
                        follow_symlinks=False,
                    )
                    linked = True
                except FileExistsError:
                    existing = _private_read(
                        target,
                        _operation_byte_cap(self._current_policy),
                        directory_fd,
                        links=self._journal_link_count(target, directory_fd),
                    )
                    if existing != raw:
                        raise NativeHistoryConflict()
                if linked:
                    # link 的成功返回不证明名字仍绑定本次已 fsync 的原 inode。
                    _verify_created_file_binding(target, raw, temp_stat, directory_fd, links=2)
                temp_links = 2 if linked else 1
                _verify_created_file_binding(temp_path, raw, temp_stat, directory_fd, links=temp_links)
                _fsync_directory(directory_fd)
                # 删除前再次核源身份；替换名或未知 alias 留作证据，不能盲删。
                _verify_created_file_binding(temp_path, raw, temp_stat, directory_fd, links=temp_links)
                os.unlink(temp_name, dir_fd=directory_fd)
                _fsync_directory(directory_fd)
                if linked:
                    _verify_created_file_binding(target, raw, temp_stat, directory_fd, links=1)
                self._assert_chain_matches_fd(self._operations, directory_fd)
            except BaseException as exc:
                self._poisoned = True
                primary = exc
                if descriptor is not None:
                    try:
                        os.close(descriptor)
                    except BaseException as close_exc:
                        primary = _merge_cleanup_error(primary, close_exc)
            try:
                if directory_fd is not None:
                    _close_fd_checked(directory_fd, primary)
                elif primary is not None:
                    raise primary
            except BaseException:
                self._poisoned = True
                raise

    def _operation_with_original_policy(
        self, operation_id: str
    ) -> tuple[NativeHistoryOperationV1, NativeHistoryPolicy]:
        """重读 canonical journal 并取得其绑定的原始 P1 策略对象。

        Args:
            operation_id: canonical 批次 id。
        Returns:
            已验证 operation 与其原始 P1 策略。
        Raises:
            NativeHistoryError: operation 或其原始策略缺失、不规范。
            OSError: 读取或关闭失败。
        """

        operation = self.read_operation(operation_id)
        try:
            policy = self._policies_by_id().get(operation.policy_id)
            if policy is None:
                raise NativeHistoryError(NativeHistoryErrorCode.NOT_FOUND)
            if native_policy_sha256(policy) != operation.policy_sha256:
                raise _invalid()
        except BaseException:
            # 首次读取已证明原 P1 存在且绑定；二次错绑或读取失败不能当纯预检拒绝。
            self._poisoned = True
            raise
        return operation, policy

    def _admit_freeze(
        self, operation_id: str, target_id: UUID, expected_length: int, expected_sha256: str
    ) -> _FreezeRoute:
        """按准入矩阵判定 freeze_candidate 的执行路径，不触及 body I/O。

        Args:
            operation_id: canonical 批次 id。
            target_id: 候选 target 身份。
            expected_length: 调用方声明的精确原始长度。
            expected_sha256: 调用方声明的精确原始摘要。
        Returns:
            已核准的执行路径。
        Raises:
            NativeHistoryError: poisoned、只读配置、缺 operation/policy 或状态/身份冲突。
            OSError: journal 读取失败。
        """

        if self._poisoned:
            raise NativeHistoryError(NativeHistoryErrorCode.MIGRATION_REQUIRED)
        if not self._create_directories:
            raise NativeHistoryError(NativeHistoryErrorCode.MIGRATION_REQUIRED)
        operation, policy = self._operation_with_original_policy(operation_id)
        _validate_candidate_identity(target_id, expected_length, expected_sha256, policy.read_limits.max_object_bytes)
        if operation.state is not NativeOperationState.OPEN:
            raise NativeHistoryConflict()
        if any(
            other.target_state in {NativeTargetState.PUT_DISPATCHED, NativeTargetState.COPY_DISPATCHED}
            for other in operation.targets
        ):
            raise NativeHistoryConflict()
        target = next((item for item in operation.targets if item.target_id == target_id), None)
        if target is not None:
            if operation.targets_frozen or target.target_state is not NativeTargetState.PREPARED:
                raise NativeHistoryConflict()
            if expected_length != target.byte_length or expected_sha256 != target.raw_sha256:
                raise NativeHistoryConflict()
            return _FreezeRoute(operation.operation_id, target_id, policy, create_allowed=False, memo_identity=None)
        if operation.targets_frozen:
            raise NativeHistoryConflict()
        memo = self._frozen_candidates.get((operation.operation_id, target_id))
        if memo is not None:
            memo_policy_id, memo_policy_sha, memo_length, memo_sha, memo_dev, memo_ino = memo
            if (
                memo_policy_id == policy.policy_id
                and memo_policy_sha == native_policy_sha256(policy)
                and memo_length == expected_length
                and memo_sha == expected_sha256
            ):
                return _FreezeRoute(
                    operation.operation_id,
                    target_id,
                    policy,
                    create_allowed=False,
                    memo_identity=(memo_dev, memo_ino),
                )
        return _FreezeRoute(operation.operation_id, target_id, policy, create_allowed=True, memo_identity=None)

    def _admit_verify(
        self, operation_id: str, target_id: UUID, expected_length: int, expected_sha256: str
    ) -> _VerifyRoute:
        """按准入矩阵判定 verify_candidate 的执行路径，不触及 body I/O。

        Args:
            operation_id: canonical 批次 id。
            target_id: 候选 target 身份。
            expected_length: 调用方声明的精确原始长度。
            expected_sha256: 调用方声明的精确原始摘要。
        Returns:
            已核准的执行路径。
        Raises:
            NativeHistoryError: poisoned、缺 operation/policy 或状态/身份冲突。
            OSError: journal 读取失败。
        """

        if self._poisoned:
            raise NativeHistoryError(NativeHistoryErrorCode.MIGRATION_REQUIRED)
        operation, policy = self._operation_with_original_policy(operation_id)
        _validate_candidate_identity(target_id, expected_length, expected_sha256, policy.read_limits.max_object_bytes)
        if operation.state is not NativeOperationState.OPEN:
            raise NativeHistoryConflict()
        target = next((item for item in operation.targets if item.target_id == target_id), None)
        if target is None:
            if operation.targets_frozen:
                raise NativeHistoryConflict()
            return _VerifyRoute(operation.operation_id, target_id, policy)
        if operation.targets_frozen and target.target_state in {
            NativeTargetState.COPIED,
            NativeTargetState.READ_VERIFIED,
            NativeTargetState.RECORD_DURABLE,
        }:
            raise NativeHistoryConflict()
        if expected_length != target.byte_length or expected_sha256 != target.raw_sha256:
            raise NativeHistoryConflict()
        return _VerifyRoute(operation.operation_id, target_id, policy)

    def freeze_candidate(
        self,
        operation_id: str,
        target_id: UUID,
        owned_source: BinaryIO,
        expected_length: int,
        expected_sha256: str,
    ) -> None:
        """按准入矩阵创建或幂等核验一个有界 body candidate。

        Args:
            operation_id: canonical 批次 id。
            target_id: 候选 target 身份。
            owned_source: 调用方已打开、本方法独占关闭责任的原始字节源。
            expected_length: 调用方声明的精确原始长度。
            expected_sha256: 调用方声明的精确原始摘要。
        Returns:
            无；成功仅代表本地字节已耐久，不返回 Path、token 或发布许可。
        Raises:
            NativeHistoryError: 准入、身份、容量或耐久门不满足。
            BaseException: 原控制流取消或退出。
        """

        primary: BaseException | None = None
        handed_off = False
        try:
            with self._lock:
                route = self._admit_freeze(operation_id, target_id, expected_length, expected_sha256)
                handed_off = True
                self._freeze_execute(route, owned_source, expected_length, expected_sha256)
        except BaseException as exc:
            primary = exc
            if not handed_off and _begin_failure_is_uncertain(exc):
                self._poisoned = True
        if not handed_off:
            try:
                owned_source.close()
            except BaseException as exc:
                self._poisoned = True
                primary = _merge_cleanup_error(primary, exc)
        if primary is not None:
            if not isinstance(primary, NativeHistoryError) and not _is_control_flow_error(primary):
                raise NativeHistoryError(NativeHistoryErrorCode.OUTCOME_UNKNOWN) from primary
            raise primary

    def verify_candidate(self, operation_id: str, target_id: UUID, expected_length: int, expected_sha256: str) -> None:
        """按准入矩阵只读核验一个已耐久 body candidate 的 exact L/H/EOF。

        Args:
            operation_id: canonical 批次 id。
            target_id: 候选 target 身份。
            expected_length: 调用方声明的精确原始长度。
            expected_sha256: 调用方声明的精确原始摘要。
        Returns:
            无；成功仅证明本地字节，不改状态、不登记 owner、不授权 stage/RPC。
        Raises:
            NativeHistoryError: 准入、身份或内容不满足。
            BaseException: 原控制流取消或退出。
        """

        with self._lock:
            try:
                route = self._admit_verify(operation_id, target_id, expected_length, expected_sha256)
            except BaseException as exc:
                if _begin_failure_is_uncertain(exc):
                    self._poisoned = True
                if not isinstance(exc, NativeHistoryError) and not _is_control_flow_error(exc):
                    raise NativeHistoryError(NativeHistoryErrorCode.OUTCOME_UNKNOWN) from exc
                raise
            self._verify_execute(route, expected_length, expected_sha256)

    def _freeze_execute(
        self, route: _FreezeRoute, owned_source: BinaryIO, expected_length: int, expected_sha256: str
    ) -> None:
        """执行已核准的 freeze 路径并在候选 I/O 失败时 poison 本实例。

        Args:
            route: 已核准的执行路径。
            owned_source: 调用方已打开、本方法独占关闭责任的原始字节源。
            expected_length: 调用方声明的精确原始长度。
            expected_sha256: 调用方声明的精确原始摘要。
        Returns:
            无。
        Raises:
            NativeHistoryError: 候选 I/O、内容或路径身份失败。
            BaseException: 原控制流取消或退出。
        """

        identity: tuple[int, int] | None = None
        try:
            if route.create_allowed:
                identity = self._freeze_create(route, owned_source, expected_length, expected_sha256)
            else:
                self._freeze_compare_existing(route, owned_source, expected_length, expected_sha256)
        except BaseException as exc:
            self._poisoned = True
            if not isinstance(exc, NativeHistoryError) and not _is_control_flow_error(exc):
                raise NativeHistoryError(NativeHistoryErrorCode.OUTCOME_UNKNOWN) from exc
            raise
        if route.create_allowed:
            if identity is None:
                raise _invalid()
            self._frozen_candidates[(route.operation_id, route.target_id)] = (
                route.policy.policy_id,
                native_policy_sha256(route.policy),
                expected_length,
                expected_sha256,
                identity[0],
                identity[1],
            )

    def _freeze_create(
        self, route: _FreezeRoute, owned_source: BinaryIO, expected_length: int, expected_sha256: str
    ) -> tuple[int, int]:
        """首次把 source 原字节落为新 body candidate 并耐久两层目录证据。

        Args:
            route: 已核准为可创建的执行路径。
            owned_source: 调用方已打开、本方法独占关闭责任的原始字节源。
            expected_length: 调用方声明的精确原始长度。
            expected_sha256: 调用方声明的精确原始摘要。
        Returns:
            新建 final body 的 (dev, ino)。
        Raises:
            NativeHistoryConflict: final 已存在。
            NativeHistoryError: 身份、权限或耐久校验失败。
            BaseException: 原控制流取消或退出。
        """

        chunk_cap = route.policy.read_limits.max_read_chunk_bytes
        final_name = f"{route.target_id}.body"
        operations_fd: int | None = None
        sub_fd: int | None = None
        temp_name: str | None = None
        temp_fd: int | None = None
        source_closed = False
        primary: BaseException | None = None
        result: tuple[int, int] | None = None
        try:
            operations_fd = self._open_chain_fd(self._operations)
            try:
                os.mkdir(route.operation_id, 0o700, dir_fd=operations_fd)
            except FileExistsError:
                pass
            sub_fd = _open_metadata_directory(operations_fd, route.operation_id)
            _directory_fd_stat(sub_fd, private=True)
            _fsync_directory(operations_fd)
            self._assert_chain_matches_fd(self._operations, operations_fd)
            closing, operations_fd = operations_fd, None
            _close_fd_checked(closing, None)

            temp_name = f".{final_name}.{uuid4().hex[:8]}.tmp"
            temp_fd = os.open(temp_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=sub_fd)
            created_stat = os.fstat(temp_fd)
            if (
                not stat.S_ISREG(created_stat.st_mode)
                or created_stat.st_uid != os.getuid()
                or stat.S_IMODE(created_stat.st_mode) != 0o600
                or created_stat.st_nlink != 1
            ):
                raise _invalid()
            _drain_owned_source_to_temp(owned_source, temp_fd, expected_length, chunk_cap, expected_sha256)
            os.fsync(temp_fd)
            temp_stat = os.fstat(temp_fd)
            closing, temp_fd = temp_fd, None
            os.close(closing)
            source_closed = True
            owned_source.close()

            temp_path = self._operations / route.operation_id / temp_name
            final_path = self._operations / route.operation_id / final_name
            _read_verified_body(temp_path, sub_fd, temp_stat, expected_length, chunk_cap, expected_sha256, links=1)
            self._assert_chain_matches_fd(self._operations / route.operation_id, sub_fd)
            try:
                os.link(temp_name, final_name, src_dir_fd=sub_fd, dst_dir_fd=sub_fd, follow_symlinks=False)
            except FileExistsError as exc:
                raise NativeHistoryConflict() from exc
            _read_verified_body(final_path, sub_fd, temp_stat, expected_length, chunk_cap, expected_sha256, links=2)
            _verify_body_identity(temp_path, temp_stat, sub_fd, links=2)
            _fsync_directory(sub_fd)
            # 删除前再次核 temp 身份；替换名或未知 alias 留作证据，不能盲删。
            _verify_body_identity(temp_path, temp_stat, sub_fd, links=2)
            os.unlink(temp_name, dir_fd=sub_fd)
            _fsync_directory(sub_fd)
            final_identity = _read_verified_body(
                final_path, sub_fd, temp_stat, expected_length, chunk_cap, expected_sha256, links=1
            )
            self._assert_chain_matches_fd(self._operations / route.operation_id, sub_fd)
            _assert_body_unchanged(final_path, final_identity, sub_fd, links=1)
            result = (final_identity.st_dev, final_identity.st_ino)
        except BaseException as exc:
            primary = exc
        if temp_fd is not None:
            closing, temp_fd = temp_fd, None
            try:
                os.close(closing)
            except BaseException as exc:
                primary = _merge_cleanup_error(primary, exc)
        if not source_closed:
            source_closed = True
            try:
                owned_source.close()
            except BaseException as exc:
                primary = _merge_cleanup_error(primary, exc)
        if operations_fd is not None:
            closing, operations_fd = operations_fd, None
            try:
                os.close(closing)
            except BaseException as exc:
                primary = _merge_cleanup_error(primary, exc)
        if sub_fd is not None:
            closing, sub_fd = sub_fd, None
            try:
                os.close(closing)
            except BaseException as exc:
                primary = _merge_cleanup_error(primary, exc)
        if primary is not None:
            raise primary
        if result is None:
            raise _invalid()
        return result

    def _freeze_compare_existing(
        self, route: _FreezeRoute, owned_source: BinaryIO, expected_length: int, expected_sha256: str
    ) -> None:
        """对已登记 PREPARED 或同实例记账的未登记 target 做幂等逐字节比较。

        Args:
            route: 已核准为幂等比较的执行路径。
            owned_source: 调用方已打开、本方法独占关闭责任的原始字节源。
            expected_length: 调用方声明的精确原始长度。
            expected_sha256: 调用方声明的精确原始摘要。
        Returns:
            无。
        Raises:
            NativeHistoryError: body 缺失、身份或内容不符。
            BaseException: 原控制流取消或退出。
        """

        chunk_cap = route.policy.read_limits.max_read_chunk_bytes
        final_name = f"{route.target_id}.body"
        operations_fd: int | None = None
        sub_fd: int | None = None
        final_fd: int | None = None
        source_closed = False
        primary: BaseException | None = None
        try:
            operations_fd = self._open_chain_fd(self._operations)
            try:
                sub_fd = _open_metadata_directory(operations_fd, route.operation_id)
            except FileNotFoundError as exc:
                raise NativeHistoryError(NativeHistoryErrorCode.NOT_FOUND) from exc
            _directory_fd_stat(sub_fd, private=True)
            _fsync_directory(operations_fd)
            self._assert_chain_matches_fd(self._operations, operations_fd)
            closing, operations_fd = operations_fd, None
            _close_fd_checked(closing, None)

            final_path = self._operations / route.operation_id / final_name
            final_fd = _open_verified_body_fd(final_path, sub_fd, links=1)
            opened = os.fstat(final_fd)
            if route.memo_identity is not None:
                current = os.fstat(final_fd)
                if (current.st_dev, current.st_ino) != route.memo_identity:
                    raise _invalid()
            _compare_owned_source_with_final(owned_source, final_fd, expected_length, chunk_cap, expected_sha256)
            source_closed = True
            owned_source.close()
            if _body_stat_signature(os.fstat(final_fd)) != _body_stat_signature(opened):
                raise _invalid()
            _assert_body_unchanged(final_path, opened, sub_fd, links=1)
            closing, final_fd = final_fd, None
            os.close(closing)
            _assert_body_unchanged(final_path, opened, sub_fd, links=1)
            verified = _read_verified_body(
                final_path, sub_fd, opened, expected_length, chunk_cap, expected_sha256, links=1
            )
            _fsync_directory(sub_fd)
            self._assert_chain_matches_fd(self._operations / route.operation_id, sub_fd)
            _assert_body_unchanged(final_path, verified, sub_fd, links=1)
            closing, sub_fd = sub_fd, None
            os.close(closing)
        except BaseException as exc:
            primary = exc
        if final_fd is not None:
            closing, final_fd = final_fd, None
            try:
                os.close(closing)
            except BaseException as exc:
                primary = _merge_cleanup_error(primary, exc)
        if not source_closed:
            source_closed = True
            try:
                owned_source.close()
            except BaseException as exc:
                primary = _merge_cleanup_error(primary, exc)
        if operations_fd is not None:
            closing, operations_fd = operations_fd, None
            try:
                os.close(closing)
            except BaseException as exc:
                primary = _merge_cleanup_error(primary, exc)
        if sub_fd is not None:
            closing, sub_fd = sub_fd, None
            try:
                os.close(closing)
            except BaseException as exc:
                primary = _merge_cleanup_error(primary, exc)
        if primary is not None:
            raise primary

    def _verify_execute(self, route: _VerifyRoute, expected_length: int, expected_sha256: str) -> None:
        """执行已核准的 verify 路径并在候选 I/O 失败时 poison 本实例。

        Args:
            route: 已核准的执行路径。
            expected_length: 调用方声明的精确原始长度。
            expected_sha256: 调用方声明的精确原始摘要。
        Returns:
            无。
        Raises:
            NativeHistoryError: body 缺失、身份或内容不符。
            BaseException: 原控制流取消或退出。
        """

        try:
            self._verify_read(route, expected_length, expected_sha256)
        except BaseException as exc:
            self._poisoned = True
            if not isinstance(exc, NativeHistoryError) and not _is_control_flow_error(exc):
                raise NativeHistoryError(NativeHistoryErrorCode.OUTCOME_UNKNOWN) from exc
            raise

    def _verify_read(self, route: _VerifyRoute, expected_length: int, expected_sha256: str) -> None:
        """只读打开既有 body 并核验 exact L/H/EOF，零 mkdir/写/fsync。

        Args:
            route: 已核准的执行路径。
            expected_length: 调用方声明的精确原始长度。
            expected_sha256: 调用方声明的精确原始摘要。
        Returns:
            无。
        Raises:
            NativeHistoryError: body 缺失、身份或内容不符。
            BaseException: 原控制流取消或退出。
        """

        chunk_cap = route.policy.read_limits.max_read_chunk_bytes
        final_name = f"{route.target_id}.body"
        sub_fd: int | None = None
        primary: BaseException | None = None
        try:
            sub_fd = self._open_chain_fd(self._operations / route.operation_id)
            final_path = self._operations / route.operation_id / final_name
            try:
                expected = _private_stat(final_path, sub_fd, links=1)
            except FileNotFoundError as exc:
                raise NativeHistoryError(NativeHistoryErrorCode.NOT_FOUND) from exc
            verified = _read_verified_body(
                final_path, sub_fd, expected, expected_length, chunk_cap, expected_sha256, links=1
            )
            self._assert_chain_matches_fd(self._operations / route.operation_id, sub_fd)
            _assert_body_unchanged(final_path, verified, sub_fd, links=1)
            closing, sub_fd = sub_fd, None
            os.close(closing)
        except BaseException as exc:
            primary = exc
        if sub_fd is not None:
            closing, sub_fd = sub_fd, None
            try:
                os.close(closing)
            except BaseException as exc:
                primary = _merge_cleanup_error(primary, exc)
        if primary is not None:
            raise primary

    def replace_operation(self, expected: NativeHistoryOperationV1, updated: NativeHistoryOperationV1) -> None:
        """在真实外层单 writer 前提下执行受限、精确字节条件替换。

        Args:
            expected: 必须等于磁盘 canonical bytes 的完整旧快照。
            updated: 仅含本切片一个许可动作的新快照。
        Returns:
            无；成功只证明本地 journal 替换耐久，不许可或证明 RPC。
        Raises:
            NativeHistoryError: 参数、磁盘、body 或耐久门不符；普通 I/O 为 OUTCOME_UNKNOWN。
            NativeHistoryConflict: stale、no-op、恒定字段或状态动作冲突。
            BaseException: 保留原对象的控制流取消或退出。
        """

        with self._lock:
            if self._poisoned or not self._create_directories:
                raise NativeHistoryError(NativeHistoryErrorCode.MIGRATION_REQUIRED)
            if not isinstance(expected, NativeHistoryOperationV1) or not isinstance(updated, NativeHistoryOperationV1):
                raise _invalid()
            if expected.operation_id != updated.operation_id:
                raise NativeHistoryConflict()
            try:
                _, policy = self._operation_with_original_policy(expected.operation_id)
            except BaseException as exc:
                if (
                    not isinstance(exc, NativeHistoryError)
                    or exc.code is not NativeHistoryErrorCode.NOT_FOUND
                    or _begin_failure_is_uncertain(exc)
                ):
                    self._poisoned = True
                if not isinstance(exc, NativeHistoryError) and not _is_control_flow_error(exc):
                    raise NativeHistoryError(NativeHistoryErrorCode.OUTCOME_UNKNOWN) from exc
                raise
            # 只读取 caller Mapping 一次；后续校验和写入均使用脱离 caller 的解码副本与 bytes。
            expected_raw = encode_native_operation(expected, policy)
            updated_raw = encode_native_operation(updated, policy)
            before = decode_native_operation(expected_raw, policy)
            after = decode_native_operation(updated_raw, policy)
            path = self._operation_path(before.operation_id)
            directory_fd: int | None = None
            primary: BaseException | None = None
            reading_disk = True
            writing = False
            try:
                directory_fd = self._open_chain_fd(self._operations)
                if self._journal_link_count(path, directory_fd) != 1:
                    # 合法 journal 历史双名可读，但本次不清理或覆盖其未知发布现场。
                    raise NativeHistoryConflict()
                current_stat = _private_stat(path, directory_fd)
                current_raw = _private_read(path, _operation_byte_cap(policy), directory_fd)
                _assert_body_unchanged(path, current_stat, directory_fd, links=1)
                current = decode_native_operation(current_raw, policy)
                if current.operation_id != before.operation_id:
                    raise _invalid()
                self._assert_chain_matches_fd(self._operations, directory_fd)
                reading_disk = False
                if current_raw != expected_raw or expected_raw == updated_raw:
                    raise NativeHistoryConflict()
                try:
                    remaining = self._remaining_action(before, after, policy)
                except BaseException as exc:
                    self._read_budget_failure(exc)
                    raise
                if not remaining:
                    action = _cas_action(before, after, policy)
                    if action is not None:
                        target, created = action
                        self._cas_body_gate(before.operation_id, target, policy, created=created)
                writing = True
                self._replace_cas_bytes(path, expected_raw, updated_raw, current_stat, directory_fd)
            except BaseException as exc:
                if writing or (reading_disk and not isinstance(exc, NativeHistoryConflict)):
                    self._poisoned = True
                primary = exc
            if directory_fd is not None:
                closing, directory_fd = directory_fd, None
                try:
                    os.close(closing)
                except BaseException as exc:
                    self._poisoned = True
                    primary = _merge_cleanup_error(primary, exc)
            if primary is not None:
                if not isinstance(primary, NativeHistoryError) and not _is_control_flow_error(primary):
                    raise NativeHistoryError(NativeHistoryErrorCode.OUTCOME_UNKNOWN) from primary
                raise primary

    def _cas_body_gate(
        self, operation_id: str, target: NativePublishIntent, policy: NativeHistoryPolicy, *, created: bool
    ) -> None:
        """新增要求本实例 C 项，marker 仅以已登记 intent 只读重核 body。

        Args:
            operation_id: 固定批次。
            target: 冻结解码后的意图。
            policy: 原 P1。
            created: 是否为新增 PREPARED。
        Returns:
            无。
        Raises:
            NativeHistoryConflict: 新增缺本实例精确 C 项。
            BaseException: body 内容、身份、关闭或控制流故障，实例已 poison。
        """

        memo = self._frozen_candidates.get((operation_id, target.target_id)) if created else None
        if created and (
            memo is None
            or memo[:4] != (policy.policy_id, native_policy_sha256(policy), target.byte_length, target.raw_sha256)
        ):
            raise NativeHistoryConflict()
        directory_fd: int | None = None
        primary: BaseException | None = None
        try:
            directory_fd = self._open_chain_fd(self._operations / operation_id)
            path = self._operations / operation_id / f"{target.target_id}.body"
            try:
                opened = _private_stat(path, directory_fd)
            except FileNotFoundError as exc:
                raise NativeHistoryError(NativeHistoryErrorCode.NOT_FOUND) from exc
            if memo is not None and (opened.st_dev, opened.st_ino) != memo[4:]:
                raise _invalid()
            verified = _read_verified_body(
                path,
                directory_fd,
                opened,
                target.byte_length,
                policy.read_limits.max_read_chunk_bytes,
                target.raw_sha256,
                links=1,
            )
            self._assert_chain_matches_fd(self._operations / operation_id, directory_fd)
            _assert_body_unchanged(path, verified, directory_fd, links=1)
        except BaseException as exc:
            self._poisoned = True
            primary = exc
        if directory_fd is not None:
            closing, directory_fd = directory_fd, None
            try:
                os.close(closing)
            except BaseException as exc:
                self._poisoned = True
                primary = _merge_cleanup_error(primary, exc)
        if primary is not None:
            raise primary

    def _replace_cas_bytes(
        self, path: Path, expected_raw: bytes, updated_raw: bytes, current_stat: os.stat_result, directory_fd: int
    ) -> None:
        """写安全同目录 temp，末次字节 CAS 后 replace 并实际读回及目录耐久。

        Args:
            path: 固定 operation final。
            expected_raw: 已冻结旧 canonical bytes。
            updated_raw: 已冻结新 canonical bytes。
            current_stat: 第一次读取已证明的原 final 身份。
            directory_fd: 外层独占关闭责任的 operations 目录 fd。
        Returns:
            无；外层目录成功 close 后方可公开成功。
        Raises:
            BaseException: 原验证、I/O 或控制流错误，所有本方法出生资源继续清理。
        """

        descriptor: int | None = None
        primary: BaseException | None = None
        temp_name = f".{path.name}.{uuid4().hex[:8]}.tmp"
        temp_path = self._operations / temp_name
        try:
            descriptor = os.open(
                temp_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory_fd
            )
            created = os.fstat(descriptor)
            if (
                not stat.S_ISREG(created.st_mode)
                or created.st_uid != os.getuid()
                or stat.S_IMODE(created.st_mode) != 0o600
                or created.st_nlink != 1
            ):
                raise _invalid()
            written = 0
            while written < len(updated_raw):
                amount = os.write(descriptor, updated_raw[written:])
                if amount <= 0 or amount > len(updated_raw) - written:
                    raise OSError("native history journal temp write was incomplete")
                written += amount
            os.fsync(descriptor)
            written_stat = os.fstat(descriptor)
            closing, descriptor = descriptor, None
            os.close(closing)
            _read_cas_bound_file(temp_path, updated_raw, written_stat, directory_fd)
            # 从第二次精确 CAS 到 replace 仍需 S4b 外层真实 writer guard。
            _assert_body_unchanged(path, current_stat, directory_fd, links=1)
            if _private_read(path, len(expected_raw), directory_fd) != expected_raw:
                raise NativeHistoryConflict()
            _assert_body_unchanged(path, current_stat, directory_fd, links=1)
            self._assert_chain_matches_fd(self._operations, directory_fd)
            _assert_body_unchanged(path, current_stat, directory_fd, links=1)
            if _private_read(path, len(expected_raw), directory_fd) != expected_raw:
                raise NativeHistoryConflict()
            _assert_body_unchanged(path, current_stat, directory_fd, links=1)
            os.replace(temp_name, path.name, src_dir_fd=directory_fd, dst_dir_fd=directory_fd)
            _read_cas_bound_file(path, updated_raw, written_stat, directory_fd)
            _fsync_directory(directory_fd)
            final_stat = _read_cas_bound_file(path, updated_raw, written_stat, directory_fd)
            self._assert_chain_matches_fd(self._operations, directory_fd)
            _assert_body_unchanged(path, final_stat, directory_fd, links=1)
        except BaseException as exc:
            primary = exc
        if descriptor is not None:
            closing, descriptor = descriptor, None
            try:
                os.close(closing)
            except BaseException as exc:
                primary = _merge_cleanup_error(primary, exc)
        if primary is not None:
            raise primary

    def _read_before_reference(
        self, expected: NativeHistoryOperationV1, reference: NativeFileVersionReference
    ) -> NativeFileVersionRecordV1:
        """只在固定 current 全树精确重现 before 时返回真实位置 record。

        Args:
            expected: 必须等于完整 canonical journal 的快照。
            reference: 同 repository 的非空无路径引用。
        Returns:
            全部检查和 close 成功后的真实 S1 record；非远端或 owner 许可。
        Raises:
            NativeHistoryError: 固定 ABI 的参数、容量、依赖、位置或 I/O 错误。
            NativeHistoryConflict: 稳定 before/expected 不一致或无查询出现。
            BaseException: 保留原 identity 的控制流。
        """
        with self._lock:
            if self._poisoned:
                raise NativeHistoryError(NativeHistoryErrorCode.MIGRATION_REQUIRED)
            if (
                not isinstance(expected, NativeHistoryOperationV1)
                or not isinstance(reference, NativeFileVersionReference)
                or reference.repository_id != self._current_policy.repository_id
                or expected.repository_id != self._current_policy.repository_id
            ):
                raise _invalid()
            self._operation_path(expected.operation_id)
            validating_expected = False
            ticker_name = expected.ticker
            workspace_fd: int | None = None
            portfolio_fd: int | None = None
            ticker_fd: int | None = None
            primary: BaseException | None = None
            result: NativeFileVersionRecordV1 | None = None
            workspace_signature: _BeforeDirectorySignature | None = None
            portfolio_signature: _BeforeDirectorySignature | None = None
            ticker_signature: _BeforeDirectorySignature | None = None
            try:
                operation = self.read_operation(expected.operation_id)
                policy = self._records.read_policy(operation.policy_id)
                if native_policy_sha256(policy) != operation.policy_sha256 or (
                    policy.repository_id,
                    policy.store_id,
                    policy.endpoint_url,
                    policy.region,
                    policy.bucket,
                ) != (
                    self._current_policy.repository_id,
                    self._current_policy.store_id,
                    self._current_policy.endpoint_url,
                    self._current_policy.region,
                    self._current_policy.bucket,
                ):
                    raise _invalid()
                validating_expected = True
                expected_raw = encode_native_operation(expected, policy)
                frozen = decode_native_operation(expected_raw, policy)
                validating_expected = False
                ticker_name = frozen.ticker
                if encode_native_operation(operation, policy) != expected_raw:
                    raise NativeHistoryConflict()
                _before_entry_limit(policy)
                workspace_fd = _before_open_directory(None, self._workspace_root)
                if workspace_fd is None:
                    raise _invalid()
                workspace_signature = _before_directory_signature(os.fstat(workspace_fd))
                portfolio_fd = _before_open_directory(workspace_fd, "portfolio")
                if portfolio_fd is not None:
                    portfolio_signature = _before_directory_signature(os.fstat(portfolio_fd))
                    ticker_fd = _before_open_directory(portfolio_fd, frozen.ticker)
                if ticker_fd is not None:
                    ticker_signature = _before_directory_signature(os.fstat(ticker_fd))
                exists = ticker_fd is not None
                if exists and frozen.before_target_exists and ticker_fd is not None:
                    observation = _BeforeTreeObservation()
                    _before_contents(
                        ticker_fd,
                        "",
                        policy,
                        {entry.relative_path: entry for entry in frozen.before_manifest},
                        observation,
                        self._records,
                        frozen.ticker,
                        reference,
                    )
                    _validate_metadata_directory_closure(
                        tuple(observation.manifest), set(observation.directories) - {""}
                    )
                    if (
                        tuple(sorted(observation.manifest, key=lambda entry: entry.relative_path.encode("utf-8")))
                        != frozen.before_manifest
                    ):
                        raise NativeHistoryConflict()
                    _before_stat_walk(ticker_fd, "", policy, observation)
                    result = observation.match
                current = self.read_operation(frozen.operation_id)
                if (current.policy_id, current.policy_sha256) != (
                    policy.policy_id,
                    native_policy_sha256(policy),
                ) or encode_native_operation(current, policy) != expected_raw:
                    raise NativeHistoryConflict()
                self._before_root_check(
                    workspace_fd,
                    portfolio_fd,
                    ticker_fd,
                    frozen.ticker,
                    workspace_signature,
                    portfolio_signature,
                    ticker_signature,
                )
                if exists != frozen.before_target_exists:
                    raise NativeHistoryConflict()
            except BaseException as exc:
                primary = exc
            if ticker_fd is not None:
                closing, ticker_fd = ticker_fd, None
                try:
                    os.close(closing)
                    if primary is None and portfolio_fd is not None and ticker_signature is not None:
                        if (
                            _before_directory_signature(_before_named_stat(portfolio_fd, ticker_name))
                            != ticker_signature
                        ):
                            raise _invalid()
                except BaseException as exc:
                    primary = _merge_cleanup_error(primary, exc)
            if portfolio_fd is not None:
                closing, portfolio_fd = portfolio_fd, None
                try:
                    os.close(closing)
                    if primary is None and workspace_fd is not None and portfolio_signature is not None:
                        if (
                            _before_directory_signature(_before_named_stat(workspace_fd, "portfolio"))
                            != portfolio_signature
                        ):
                            raise _invalid()
                except BaseException as exc:
                    primary = _merge_cleanup_error(primary, exc)
            if workspace_fd is not None:
                closing, workspace_fd = workspace_fd, None
                try:
                    os.close(closing)
                    if primary is None and workspace_signature is not None:
                        if (
                            _before_directory_signature(os.stat(self._workspace_root, follow_symlinks=False))
                            != workspace_signature
                        ):
                            raise _invalid()
                except BaseException as exc:
                    primary = _merge_cleanup_error(primary, exc)
            if primary is not None:
                pure_parameter = (
                    validating_expected
                    and isinstance(primary, NativeHistoryError)
                    and not _begin_failure_is_uncertain(primary)
                )
                if not pure_parameter and (
                    not isinstance(primary, NativeHistoryError)
                    or primary.code
                    not in {
                        NativeHistoryErrorCode.CONFLICT,
                        NativeHistoryErrorCode.NOT_FOUND,
                        NativeHistoryErrorCode.CAPACITY,
                    }
                    or _begin_failure_is_uncertain(primary)
                ):
                    self._poisoned = True
                if not isinstance(primary, NativeHistoryError) and not _is_control_flow_error(primary):
                    raise NativeHistoryError(NativeHistoryErrorCode.OUTCOME_UNKNOWN) from primary
                raise primary
            if result is None:
                raise NativeHistoryConflict()
            return result

    def _before_root_check(
        self,
        workspace_fd: int,
        portfolio_fd: int | None,
        ticker_fd: int | None,
        ticker: str,
        workspace: _BeforeDirectorySignature,
        portfolio: _BeforeDirectorySignature | None,
        target: _BeforeDirectorySignature | None,
    ) -> None:
        """末尾重核已持有根、父名字和原本不存在的目录，不借用私有 history 权限。

        Args:
            workspace_fd: workspace 锚。
            portfolio_fd: 可空 portfolio fd。
            ticker_fd: 可空 ticker fd。
            ticker: 冻结 ticker。
            workspace: workspace 首签名。
            portfolio: portfolio 首签名或 absence。
            target: ticker 首签名或 absence。
        Returns:
            无。
        Raises:
            NativeHistoryError: 根/父绑定或 absence 漂移。
            OSError: stat 失败。
        """
        if (
            _before_directory_signature(os.fstat(workspace_fd)) != workspace
            or _before_directory_signature(os.stat(self._workspace_root, follow_symlinks=False)) != workspace
        ):
            raise _invalid()
        if portfolio_fd is None:
            try:
                os.stat("portfolio", dir_fd=workspace_fd, follow_symlinks=False)
            except FileNotFoundError:
                return
            raise _invalid()
        if (
            portfolio is None
            or _before_directory_signature(os.fstat(portfolio_fd)) != portfolio
            or _before_directory_signature(_before_named_stat(workspace_fd, "portfolio")) != portfolio
        ):
            raise _invalid()
        if ticker_fd is None:
            try:
                os.stat(ticker, dir_fd=portfolio_fd, follow_symlinks=False)
            except FileNotFoundError:
                return
            raise _invalid()
        if (
            target is None
            or _before_directory_signature(os.fstat(ticker_fd)) != target
            or _before_directory_signature(_before_named_stat(portfolio_fd, ticker)) != target
        ):
            raise _invalid()

    def _read_budget_failure(self, error: BaseException, *, uncertain: bool = False) -> None:
        """统一预算入口失败 ABI；不确定时不可逆 poison 并废弃私有发行身份。

        Args:
            error: 已选定的原主错/控制对象。
            uncertain: 磁盘损坏、写入或清理已发生不确定性。
        Returns:
            无；总是抛出。
        Raises:
            BaseException: 保留 NativeHistoryError/控制对象，普通故障映为 OUTCOME_UNKNOWN。
        """
        if uncertain or not isinstance(error, NativeHistoryError) or _begin_failure_is_uncertain(error):
            self._poisoned = True
        if self._poisoned:
            self._read_issuance.clear()
        if not isinstance(error, NativeHistoryError) and not _is_control_flow_error(error):
            raise NativeHistoryError(NativeHistoryErrorCode.OUTCOME_UNKNOWN) from error
        raise error

    def _read_budget_context(
        self, expected: NativeHistoryOperationV1
    ) -> tuple[NativeHistoryOperationV1, NativeHistoryPolicy, bytes]:
        """先从实际 journal 取得原 P1，再冻结并比较完整 caller expected。

        Args:
            expected: 调用方完整快照。
        Returns:
            解码冻结旧快照、实际原 P1 与 canonical bytes。
        Raises:
            NativeHistoryError: 磁盘、参数、backend 或 canonical 不合法。
            NativeHistoryConflict: stale expected。
        """
        try:
            operation, policy = self._operation_with_original_policy(expected.operation_id)
            if (policy.repository_id, policy.store_id, policy.endpoint_url, policy.region, policy.bucket) != (
                self._current_policy.repository_id,
                self._current_policy.store_id,
                self._current_policy.endpoint_url,
                self._current_policy.region,
                self._current_policy.bucket,
            ):
                raise _invalid()
        except BaseException as exc:
            self._read_budget_failure(
                exc,
                uncertain=not isinstance(exc, NativeHistoryError) or exc.code is not NativeHistoryErrorCode.NOT_FOUND,
            )
            raise
        raw = encode_native_operation(expected, policy)
        frozen = decode_native_operation(raw, policy)
        if encode_native_operation(operation, policy) != raw:
            raise NativeHistoryConflict()
        return frozen, policy, raw

    def _read_budget_replays(
        self, operation: NativeHistoryOperationV1, policy: NativeHistoryPolicy
    ) -> NativeReadBudget:
        """独立重放 P1 和四项 min，每一项失败/保留预留也全额收费。

        Args:
            operation: 原 P1 完整解码的快照。
            policy: 实际原 P1。
        Returns:
            已重放全部历史的 min 预算。
        Raises:
            NativeHistoryError: 原重放非法或 min 当前容量不足。
        """
        _replay_read_budget(operation, policy.read_limits)
        return _replay_read_budget(operation, _min_read_limits(policy.read_limits, self._current_policy.read_limits))

    def _persist_read_budget(
        self,
        before: NativeHistoryOperationV1,
        after: NativeHistoryOperationV1,
        policy: NativeHistoryPolicy,
        expected_raw: bytes,
    ) -> None:
        """专用只改 attempt 的字节 CAS，复用实际 kernel，目录 close 后才成功。

        Args:
            before: 冻结旧值。
            after: 仅许可单 attempt 动作。
            policy: 原 P1。
            expected_raw: 已冻结完整旧 bytes。
        Returns:
            无；所有耐久和关闭已完成。
        Raises:
            BaseException: 原错误和 BP2 控制身份；不确定则 poison。
        """
        updated_raw = encode_native_operation(after, policy)
        updated = decode_native_operation(updated_raw, policy)
        _read_budget_transition(before, updated)
        path = self._operation_path(before.operation_id)
        directory_fd: int | None = None
        primary: BaseException | None = None
        writing = False
        reading = True
        try:
            directory_fd = self._open_chain_fd(self._operations)
            if self._journal_link_count(path, directory_fd) != 1:
                raise NativeHistoryConflict()
            current_stat = _private_stat(path, directory_fd)
            current_raw = _private_read(path, _operation_byte_cap(policy), directory_fd)
            _assert_body_unchanged(path, current_stat, directory_fd, links=1)
            current = decode_native_operation(current_raw, policy)
            if current.operation_id != before.operation_id:
                raise _invalid()
            self._assert_chain_matches_fd(self._operations, directory_fd)
            reading = False
            if current_raw != expected_raw:
                raise NativeHistoryConflict()
            writing = True
            self._replace_cas_bytes(path, expected_raw, updated_raw, current_stat, directory_fd)
        except BaseException as exc:
            if writing or (reading and not isinstance(exc, NativeHistoryConflict)):
                self._poisoned = True
            primary = exc
        if directory_fd is not None:
            closing, directory_fd = directory_fd, None
            try:
                os.close(closing)
            except BaseException as exc:
                self._poisoned = True
                primary = _merge_cleanup_error(primary, exc)
        if primary is not None:
            self._read_budget_failure(primary)

    def _register_read_issuance(self, operation_id: str, read_id: UUID, issuance: _ReadIssuance) -> None:
        """仅在本地耐久及全部 close 后登记本实例原 budget/token。

        Args:
            operation_id: 批次身份。
            read_id: 新读取身份。
            issuance: 原对象与冻结 selector/spec。
        Returns:
            无。
        Raises:
            NativeHistoryConflict: 已有同名私有发行。
        """
        key = (operation_id, read_id)
        if key in self._read_issuance:
            raise NativeHistoryConflict()
        self._read_issuance[key] = issuance

    def reserve_read(
        self,
        expected: NativeHistoryOperationV1,
        read_id: UUID,
        target_id: UUID | None,
        file_reference: NativeFileVersionReference | None,
        byte_length: int,
    ) -> tuple[NativeHistoryOperationV1, NativeReadBudget, NativeReadReservation]:
        """同一 RLock 内双重全重放、真实 selector 准入、耐久追加并发行原对象。

        Args:
            expected: 必须等于磁盘 canonical 全值。
            read_id: 本 operation 新非 nil UUID。
            target_id: 原已冻 COPIED publication selector 或 None。
            file_reference: 真实 before-ref selector 或 None，二者恰一。
            byte_length: exact 非负 L；预留额为 L+1。
        Returns:
            耐久新快照、四项 min 原预算及唯一新 token。
        Raises:
            NativeHistoryError: 固定参数、容量、依赖、状态或耐久错误。
            BaseException: 原控制对象；不发 tuple 并 poison。
        """
        with self._lock:
            if self._poisoned or not self._create_directories:
                raise NativeHistoryError(NativeHistoryErrorCode.MIGRATION_REQUIRED)
            if (
                not isinstance(expected, NativeHistoryOperationV1)
                or not isinstance(read_id, UUID)
                or read_id.int == 0
                or (target_id is None) == (file_reference is None)
                or (target_id is not None and (not isinstance(target_id, UUID) or target_id.int == 0))
                or (file_reference is not None and not isinstance(file_reference, NativeFileVersionReference))
                or type(byte_length) is not int
                or byte_length < 0
            ):
                raise _invalid()
            registered = False
            try:
                before, policy, raw = self._read_budget_context(expected)
                budget = self._read_budget_replays(before, policy)
                if before.state is not NativeOperationState.OPEN or any(
                    target.target_state in {NativeTargetState.PUT_DISPATCHED, NativeTargetState.COPY_DISPATCHED}
                    for target in before.targets
                ):
                    raise NativeHistoryConflict()
                if any(
                    attempt.read_id == read_id
                    or attempt.outcome in {NativeReadOutcome.RESERVED, NativeReadOutcome.FAILED}
                    for attempt in before.read_attempts
                ):
                    raise NativeHistoryConflict()
                if byte_length >= _MAX_I64:
                    raise _capacity()
                if file_reference is not None:
                    spec = _read_spec_from_record(self._read_before_reference(before, file_reference))
                else:
                    target = next((target for target in before.targets if target.target_id == target_id), None)
                    if (
                        not before.targets_frozen
                        or target is None
                        or target.target_state is not NativeTargetState.COPIED
                    ):
                        raise NativeHistoryConflict()
                    if target.final_version_id is None or target.retain_until is None:
                        raise _invalid()
                    spec = NativeVersionReadSpec(
                        target.final_key,
                        target.final_version_id,
                        target.raw_sha256,
                        target.byte_length,
                        target.retain_until,
                    )
                if byte_length != spec.byte_length:
                    raise _invalid()
                token = budget.reserve(byte_length)
                attempt = NativeReadAttempt(
                    token.ordinal,
                    read_id,
                    target_id,
                    file_reference,
                    token.reserved_bytes,
                    NativeReadOutcome.RESERVED,
                    None,
                )
                after = decode_native_operation(
                    encode_native_operation(replace(before, read_attempts=before.read_attempts + (attempt,)), policy),
                    policy,
                )
                self._persist_read_budget(before, after, policy, raw)
                registered = True
                self._register_read_issuance(
                    before.operation_id,
                    read_id,
                    _ReadIssuance(
                        budget,
                        token,
                        attempt,
                        spec,
                        _ReadIssuanceKind.STANDARD,
                        native_policy_sha256(policy),
                        native_policy_sha256(self._current_policy),
                        None,
                        budget.limits,
                    ),
                )
                return after, budget, token
            except BaseException as exc:
                self._read_budget_failure(exc, uncertain=registered)
                raise

    def complete_read_after_success(
        self,
        expected: NativeHistoryOperationV1,
        read_id: UUID,
        budget: NativeReadBudget,
        reservation: NativeReadReservation,
        content: bytes,
    ) -> NativeHistoryOperationV1:
        """仅同 store 原对象旧 ref 可在 fresh oracle 与 exact L/H 后耐久终结一次。

        Args:
            expected: 完整当前 canonical 快照。
            read_id: 原读取身份。
            budget: 本 store 返回的同一个 min budget 对象。
            reservation: 本 store 返回的同一个 token 对象。
            content: S4b 必须传 S2 正常返回的原 bytes；局部门不证明物理来源。
        Returns:
            仅该旧 ref attempt 改 COMPLETE/actual=L 的耐久快照。
        Raises:
            NativeHistoryError: 参数、内容、容量或耐久错误。
            NativeHistoryConflict: 过期状态、selector 或原对象身份不符。
            BaseException: 原控制对象；不返回成功且 poison。
        """
        with self._lock:
            if self._poisoned or not self._create_directories:
                raise NativeHistoryError(NativeHistoryErrorCode.MIGRATION_REQUIRED)
            if (
                not isinstance(expected, NativeHistoryOperationV1)
                or not isinstance(read_id, UUID)
                or read_id.int == 0
                or not isinstance(budget, NativeReadBudget)
                or not isinstance(reservation, NativeReadReservation)
                or type(content) is not bytes
            ):
                raise _invalid()
            terminal = False
            try:
                before, policy, raw = self._read_budget_context(expected)
                self._read_budget_replays(before, policy)
                if before.state is not NativeOperationState.OPEN:
                    raise NativeHistoryConflict()
                attempt = next((item for item in before.read_attempts if item.read_id == read_id), None)
                issued = self._read_issuance.get((before.operation_id, read_id))
                if (
                    attempt is None
                    or attempt.target_id is not None
                    or attempt.file_reference is None
                    or attempt.outcome is not NativeReadOutcome.RESERVED
                    or attempt.actual_received_bytes is not None
                    or issued is None
                    or issued.budget is not budget
                    or issued.reservation is not reservation
                    or issued.attempt != attempt
                    or (reservation.ordinal, reservation.reserved_bytes, reservation.byte_length)
                    != (attempt.ordinal, attempt.reserved_bytes, attempt.reserved_bytes - 1)
                    or budget.attempts != len(before.read_attempts)
                    or budget.reserved_bytes != sum(item.reserved_bytes for item in before.read_attempts)
                ):
                    raise NativeHistoryConflict()
                spec = self._validate_read_issuance_bound(before, read_id, budget, reservation)
                if spec != issued.spec:
                    raise _invalid()
                if len(content) != spec.byte_length or hashlib.sha256(content).hexdigest() != spec.raw_sha256:
                    raise _invalid()
                completed = replace(attempt, outcome=NativeReadOutcome.COMPLETE, actual_received_bytes=spec.byte_length)
                after = replace(
                    before,
                    read_attempts=tuple(
                        completed if item.read_id == read_id else item for item in before.read_attempts
                    ),
                )
                after = decode_native_operation(encode_native_operation(after, policy), policy)
                self._persist_read_budget(before, after, policy, raw)
                terminal = True
                self._retire_read_issuance(before.operation_id, read_id)
                return after
            except BaseException as exc:
                self._read_budget_failure(exc, uncertain=terminal)
                raise

    def _retire_read_issuance(self, operation_id: str, read_id: UUID) -> None:
        """仅在 COMPLETE 全部耐久/close 后终结原私有身份。

        Args:
            operation_id: 原批次。
            read_id: 原读取身份。
        Returns:
            无。
        Raises:
            KeyError: 私有身份异常丢失；caller 将 poison。
        """
        del self._read_issuance[(operation_id, read_id)]

    def _bind_native_core(self, core: _FsStorageInfra) -> None:
        """仅 bootstrap 把固定 journal 绑定实际 core，不能替换已发行 owner。

        Args:
            core: 已交付 set 的真实 core。
        Returns:
            无。
        Raises:
            NativeHistoryConflict: 已被其它 core 绑定。
        """
        if self._native_core is not None and self._native_core is not core:
            raise NativeHistoryConflict()
        self._native_core = core

    def _require_native_owner(self) -> _FsStorageInfra:
        """重核当前连续 guard 与固定 bundle 身份。

        Args:
            无。
        Returns:
            原绑定 core。
        Raises:
            NativeHistoryConflict: 尚未绑定或当前执行不拥有 journal。
        """
        if self._native_core is None:
            raise NativeHistoryConflict()
        self._native_core._require_native_journal_owner(self)
        return self._native_core

    def _native_spec_for_attempt(
        self, operation: NativeHistoryOperationV1, attempt: NativeReadAttempt
    ) -> NativeVersionReadSpec:
        """从完整before/S1或固定target重算旧项精确spec。参数为原op/attempt；返回spec；上下文错误拒绝。"""
        self._require_native_owner()
        if attempt not in operation.read_attempts:
            raise NativeHistoryConflict()
        if attempt.file_reference is not None:
            return _read_spec_from_record(self._read_before_reference(operation, attempt.file_reference))
        target = next((target for target in operation.targets if target.target_id == attempt.target_id), None)
        if (
            target is None
            or target.final_version_id is None
            or target.target_state
            not in {NativeTargetState.COPIED, NativeTargetState.READ_VERIFIED, NativeTargetState.RECORD_DURABLE}
        ):
            raise NativeHistoryConflict()
        if target.target_state is NativeTargetState.RECORD_DURABLE:
            self._validate_persisted_references(operation, self._records.read_policy(operation.policy_id))
        return NativeVersionReadSpec(
            target.final_key, target.final_version_id, target.raw_sha256, target.byte_length, target.retain_until
        )

    def _validate_read_issuance_bound(
        self,
        expected: NativeHistoryOperationV1,
        read_id: UUID,
        budget: NativeReadBudget,
        reservation: NativeReadReservation,
    ) -> NativeVersionReadSpec:
        """按受信发行种类精确重算两项或三项 min，核原对象与全列表收费。

        Args:
            expected: fresh canonical operation。
            read_id: 原发行身份。
            budget: 原 budget 对象。
            reservation: 原 token 对象。
        Returns:
            原发行精确版本 spec。
        Raises:
            NativeHistoryError: 身份、bound 或真实 S1 依赖不符。
        """
        before, policy, _ = self._read_budget_context(expected)
        issued = self._read_issuance.get((before.operation_id, read_id))
        attempt = next((v for v in before.read_attempts if v.read_id == read_id), None)
        if (
            issued is None
            or attempt is None
            or issued.budget is not budget
            or issued.reservation is not reservation
            or issued.attempt != attempt
            or attempt.outcome is not NativeReadOutcome.RESERVED
            or attempt.actual_received_bytes is not None
            or budget.attempts != len(before.read_attempts)
            or budget.reserved_bytes != sum(v.reserved_bytes for v in before.read_attempts)
            or (reservation.ordinal, reservation.reserved_bytes, reservation.byte_length)
            != (attempt.ordinal, attempt.reserved_bytes, attempt.reserved_bytes - 1)
        ):
            raise NativeHistoryConflict()
        bound = _min_read_limits(policy.read_limits, self._current_policy.read_limits)
        history_sha: str | None = None
        if attempt.file_reference is not None:
            record = self._read_before_reference(before, attempt.file_reference)
            spec = _read_spec_from_record(record)
            if issued.kind is _ReadIssuanceKind.HISTORICAL_BOUND:
                historical = self._records.read_policy(record.policy_id)
                history_sha = native_policy_sha256(historical)
                if record.policy_sha256 != history_sha:
                    raise _invalid()
                bound = _min_read_limits(bound, historical.read_limits)
        else:
            target = next((v for v in before.targets if v.target_id == attempt.target_id), None)
            if (
                issued.kind is not _ReadIssuanceKind.STANDARD
                or target is None
                or target.target_state is not NativeTargetState.COPIED
                or target.final_version_id is None
            ):
                raise NativeHistoryConflict()
            spec = NativeVersionReadSpec(
                target.final_key, target.final_version_id, target.raw_sha256, target.byte_length, target.retain_until
            )
        _replay_read_budget(before, policy.read_limits)
        _replay_read_budget(before, bound)
        if (
            issued.operation_policy_sha256 != native_policy_sha256(policy)
            or issued.current_policy_sha256 != native_policy_sha256(self._current_policy)
            or issued.history_policy_sha256 != history_sha
            or issued.bound != bound
            or budget.limits != bound
            or issued.spec != spec
        ):
            raise NativeHistoryConflict()
        return spec

    def _reserve_bound_history_read(
        self,
        expected: NativeHistoryOperationV1,
        read_id: UUID,
        reference: NativeFileVersionReference,
    ) -> tuple[NativeHistoryOperationV1, NativeReadBudget, NativeReadReservation]:
        """从 exact-before 与真实历史 S1 发行三项 min 原预算。

        Args:
            expected: 完整当前快照。
            read_id: 新读取身份。
            reference: before 中实际完整引用。
        Returns:
            已耐久 operation、原 budget 和原 token。
        Raises:
            BaseException: 依赖、状态、容量或耐久失败。
        """
        return self._reserve_private_read(expected, read_id, None, reference, recovering=False)

    def _reserve_recovery_read(
        self,
        expected: NativeHistoryOperationV1,
        read_id: UUID,
    ) -> tuple[NativeHistoryOperationV1, NativeReadBudget, NativeReadReservation]:
        """只消费实际 whole-group 上下文的新 ordinal，旧项不退款。

        Args:
            expected: 原 pending fresh 全快照。
            read_id: 新读取身份。
        Returns:
            新耐久 operation、budget 和 token。
        Raises:
            NativeHistoryConflict: 没有实际恢复组或来源不完整。
        """
        context = self._native_recovery_context
        if context is None or context.group is None or not context.group.members:
            raise NativeHistoryConflict()
        attempt = context.group.members[0].attempt
        return self._reserve_private_read(expected, read_id, attempt.target_id, attempt.file_reference, recovering=True)

    def _reserve_after_retired_reads(
        self,
        expected: NativeHistoryOperationV1,
        read_id: UUID,
        target_id: UUID | None,
        file_reference: NativeFileVersionReference | None,
    ) -> tuple[NativeHistoryOperationV1, NativeReadBudget, NativeReadReservation]:
        """逐项实际 continuation 准入后的后续新读取；公开 B3 不变。

        Args:
            expected: 全部旧 charged 项的完整快照。
            read_id: 新读取身份。
            target_id: 合法 COPIED 目标或 None。
            file_reference: exact-before 旧引用或 None。
        Returns:
            新耐久 operation 与原预算对象。
        Raises:
            BaseException: 任一旧项、selector、容量或耐久失败。
        """
        if self._native_recovery_context is None:
            raise NativeHistoryConflict()
        return self._reserve_private_read(expected, read_id, target_id, file_reference, recovering=False)

    def _reserve_private_read(
        self,
        expected: NativeHistoryOperationV1,
        read_id: UUID,
        target_id: UUID | None,
        reference: NativeFileVersionReference | None,
        *,
        recovering: bool,
    ) -> tuple[NativeHistoryOperationV1, NativeReadBudget, NativeReadReservation]:
        """私有发行共核：入口决定 selector 种类，实际恢复 owner 决定退役许可。

        Args:
            expected: 全快照。
            read_id: 新 UUID。
            target_id: 目标 selector。
            reference: 历史 selector。
            recovering: 仅当前专用恢复入口的内部阶段。
        Returns:
            新耐久 operation 与原 budget/token。
        Raises:
            BaseException: 身份、上下文、容量或耐久错误。
        """
        with self._lock:
            self._require_native_owner()
            before, policy, raw = self._s4a_context(expected)
            if (
                before.state is not NativeOperationState.OPEN
                or not isinstance(read_id, UUID)
                or read_id.int == 0
                or (target_id is None) == (reference is None)
                or any(v.read_id == read_id for v in before.read_attempts)
                or any(
                    v.target_state in {NativeTargetState.PUT_DISPATCHED, NativeTargetState.COPY_DISPATCHED}
                    for v in before.targets
                )
            ):
                raise NativeHistoryConflict()
            context = self._native_recovery_context
            if context is None:
                if recovering or any(
                    v.outcome in {NativeReadOutcome.RESERVED, NativeReadOutcome.FAILED} for v in before.read_attempts
                ):
                    raise NativeHistoryConflict()
            else:
                context.validate_reserved(before, resuming=recovering)
            bound = _min_read_limits(policy.read_limits, self._current_policy.read_limits)
            history_sha: str | None = None
            kind = _ReadIssuanceKind.STANDARD
            if reference is not None:
                record = self._read_before_reference(before, reference)
                historical = self._records.read_policy(record.policy_id)
                history_sha = native_policy_sha256(historical)
                if history_sha != record.policy_sha256:
                    raise _invalid()
                bound = _min_read_limits(bound, historical.read_limits)
                spec = _read_spec_from_record(record)
                kind = _ReadIssuanceKind.HISTORICAL_BOUND
            else:
                target = next((v for v in before.targets if v.target_id == target_id), None)
                if (
                    not before.targets_frozen
                    or target is None
                    or target.target_state is not NativeTargetState.COPIED
                    or target.final_version_id is None
                ):
                    raise NativeHistoryConflict()
                spec = NativeVersionReadSpec(
                    target.final_key,
                    target.final_version_id,
                    target.raw_sha256,
                    target.byte_length,
                    target.retain_until,
                )
            _replay_read_budget(before, policy.read_limits)
            budget = _replay_read_budget(before, bound)
            token = budget.reserve(spec.byte_length)
            attempt = NativeReadAttempt(
                token.ordinal, read_id, target_id, reference, token.reserved_bytes, NativeReadOutcome.RESERVED, None
            )
            after = replace(before, read_attempts=before.read_attempts + (attempt,))
            self._persist_read_budget(before, after, policy, raw)
            self._register_read_issuance(
                before.operation_id,
                read_id,
                _ReadIssuance(
                    budget,
                    token,
                    attempt,
                    spec,
                    kind,
                    native_policy_sha256(policy),
                    native_policy_sha256(self._current_policy),
                    history_sha,
                    bound,
                ),
            )
            return after, budget, token

    def _record_native_staged(
        self,
        expected: NativeHistoryOperationV1,
        target_id: UUID,
        result: StagedNativeObject,
    ) -> NativeHistoryOperationV1:
        """实际 PUT 正常返回后唯一登记 STAGED，公开 CAS 仍无此权限。

        Args:
            expected: 原 durable PUT_DISPATCHED。
            target_id: 唯一执行目标。
            result: 同 owner 当前唯一实际结果。
        Returns:
            耐久 STAGED 快照。
        Raises:
            BaseException: 实际 owner、字段或耐久不符。
        """
        with self._lock:
            core = self._require_native_owner()
            core._require_native_publication_result(expected, target_id, result)
            before, policy, raw = self._s4a_context(expected)
            target = next((v for v in before.targets if v.target_id == target_id), None)
            if (
                target is None
                or target.target_state is not NativeTargetState.PUT_DISPATCHED
                or (result.staging_key, result.raw_sha256, result.byte_length)
                != (target.staging_key, target.raw_sha256, target.byte_length)
            ):
                raise NativeHistoryConflict()
            after = replace(
                before,
                targets=tuple(
                    (
                        replace(v, target_state=NativeTargetState.STAGED, staging_version_id=result.version_id)
                        if v.target_id == target_id
                        else v
                    )
                    for v in before.targets
                ),
            )
            self._persist_s4a_change(before, after, policy, raw)
            return after

    def _record_native_copied(
        self,
        expected: NativeHistoryOperationV1,
        target_id: UUID,
        result: CopiedNativeObject,
    ) -> NativeHistoryOperationV1:
        """实际 COPY 正常返回后唯一登记 COPIED。

        Args:
            expected: 原 durable COPY_DISPATCHED。
            target_id: 唯一目标。
            result: 当前实际 COPY 结果。
        Returns:
            耐久 COPIED 快照。
        Raises:
            BaseException: owner、版本字段或耐久不符。
        """
        with self._lock:
            core = self._require_native_owner()
            core._require_native_publication_result(expected, target_id, result)
            before, policy, raw = self._s4a_context(expected)
            target = next((v for v in before.targets if v.target_id == target_id), None)
            if (
                target is None
                or target.target_state is not NativeTargetState.COPY_DISPATCHED
                or result.final_key != target.final_key
                or result.copy_source_version_id != target.staging_version_id
            ):
                raise NativeHistoryConflict()
            after = replace(
                before,
                targets=tuple(
                    (
                        replace(v, target_state=NativeTargetState.COPIED, final_version_id=result.version_id)
                        if v.target_id == target_id
                        else v
                    )
                    for v in before.targets
                ),
            )
            self._persist_s4a_change(before, after, policy, raw)
            return after

    def _complete_publication_read(
        self,
        expected: NativeHistoryOperationV1,
        read_id: UUID,
        budget: NativeReadBudget,
        reservation: NativeReadReservation,
        content: bytes,
    ) -> NativeHistoryOperationV1:
        """同实际执行链原子写 COMPLETE 与 READ_VERIFIED/candidate。

        Args:
            expected: reserve 后全快照。
            read_id: 当前实际读取。
            budget: 原发行预算。
            reservation: 原 token。
            content: 实际 owner 返回的同一 bytes 对象。
        Returns:
            单次 CAS 后完整快照。
        Raises:
            BaseException: 绑定、配对、内容、截止或耐久错误。
        """
        with self._lock:
            core = self._require_native_owner()
            core._require_native_read_result(expected, read_id, content)
            before, policy, raw = self._s4a_context(expected)
            spec = self._validate_read_issuance_bound(before, read_id, budget, reservation)
            attempt = next(v for v in before.read_attempts if v.read_id == read_id)
            target = next((v for v in before.targets if v.target_id == attempt.target_id), None)
            if (
                target is None
                or attempt.file_reference is not None
                or target.staging_version_id is None
                or target.final_version_id is None
                or type(content) is not bytes
                or len(content) != spec.byte_length
                or hashlib.sha256(content).hexdigest() != spec.raw_sha256
            ):
                raise NativeHistoryConflict()
            self._issuance_deadline((target,))
            record = NativeFileVersionRecordV1(
                before.repository_id,
                before.store_id,
                before.policy_id,
                before.policy_sha256,
                target.file_version_id,
                before.operation_id,
                target.final_key,
                target.staging_key,
                target.staging_version_id,
                target.final_version_id,
                target.raw_sha256,
                target.byte_length,
                target.content_type,
                target.recorded_at,
                target.retain_until,
            )
            completed = replace(attempt, outcome=NativeReadOutcome.COMPLETE, actual_received_bytes=spec.byte_length)
            after = replace(
                before,
                read_attempts=tuple(completed if v.read_id == read_id else v for v in before.read_attempts),
                targets=tuple(
                    (
                        replace(v, target_state=NativeTargetState.READ_VERIFIED, record_candidate=record)
                        if v.target_id == target.target_id
                        else v
                    )
                    for v in before.targets
                ),
            )
            self._persist_s4a_change(before, after, policy, raw)
            self._retire_read_issuance(before.operation_id, read_id)
            return after

    def _finish_failed_read(
        self,
        expected: NativeHistoryOperationV1,
        read_id: UUID,
        execution: _NativeReadExecution,
    ) -> NativeHistoryOperationV1:
        """实际退出、精确计量与全关闭时唯一原子 FAILED+HALTED。

        Args:
            expected: 本次 reserve 全快照。
            read_id: 原实际读取。
            execution: 同 core 当前实际 owner。
        Returns:
            FAILED+HALTED；计量未知时只 HALTED/RESERVED。
        Raises:
            BaseException: owner 不符、窄 pending 或耐久失败。
        """
        with self._lock:
            core = self._require_native_owner()
            core._require_native_failed_execution(expected, read_id, execution)
            before, policy, raw = self._s4a_context(expected)
            self._validate_read_issuance_bound(before, read_id, execution.budget, execution.reservation)
            if execution.recoverable_no_response or not execution.exited or not execution.failed:
                raise NativeHistoryConflict()
            actual = execution.failed_actual
            after = replace(
                before,
                state=NativeOperationState.HALTED,
                read_attempts=tuple(
                    (
                        replace(v, outcome=NativeReadOutcome.FAILED, actual_received_bytes=actual)
                        if v.read_id == read_id and actual is not None
                        else v
                    )
                    for v in before.read_attempts
                ),
            )
            self._persist_s4a_change(before, after, policy, raw)
            self._retire_read_issuance(before.operation_id, read_id)
            return after

    def _mark_metadata_committed(
        self,
        expected: NativeHistoryOperationV1,
        token: BatchToken,
    ) -> NativeHistoryOperationV1:
        """仅原 active token 的实际 FSswap 可进入 MC。

        Args:
            expected: OPEN after 已冻结全值。
            token: 原真实 active token。
        Returns:
            耐久 MC。
        Raises:
            BaseException: 实际 token/FSswap 或耐久失败。
        """
        core = self._require_native_owner()
        if core._active_batches.get(token.ticker) is not token or token.token_id != expected.operation_id:
            raise NativeHistoryConflict()
        return self._mark_native_metadata_committed(expected)

    def _mark_recovered_metadata_committed(self, expected: NativeHistoryOperationV1) -> NativeHistoryOperationV1:
        """仅受锁 scheduler 实际恢复 owner 可进入 MC。

        Args:
            expected: 原 OPEN after 全值。
        Returns:
            耐久 MC。
        Raises:
            BaseException: 恢复上下文或物理状态不符。
        """
        context = self._native_recovery_context
        if context is None or context.token is not None or context.operation_id != expected.operation_id:
            raise NativeHistoryConflict()
        return self._mark_native_metadata_committed(expected)

    def _mark_native_metadata_committed(self, expected: NativeHistoryOperationV1) -> NativeHistoryOperationV1:
        """同时核实际固定 FSjournal、完整 after 与全部记录，再写唯一 MC。

        Args:
            expected: 旧全值。
        Returns:
            MC 全值。
        Raises:
            BaseException: 物理证据、终态或耐久不符。
        """
        with self._lock:
            core = self._require_native_owner()
            before, policy, raw = self._s4a_context(expected)
            self._metadata_state(before)
            if before.after_manifest is None:
                raise NativeHistoryConflict()
            core._verify_native_swap(before)
            self._validate_persisted_references(before, policy)
            self._observe_fixed_tree(
                replace(before, before_target_exists=True), policy, "before", before.after_manifest
            )
            after = replace(before, state=NativeOperationState.METADATA_COMMITTED)
            self._persist_s4a_change(before, after, policy, raw)
            return after

    def _s4a_parts(self, operation: NativeHistoryOperationV1, source: str) -> tuple[tuple[str, ...], int | None]:
        """只从 owner 与冻结 operation 推导三树路径，拒绝任意 callerPath。

        Args:
            operation: 冻结 operation。
            source: 内部 before/prepared/candidate 闭合选择。
        Returns:
            固定路径段及私有权限起点。
        Raises:
            NativeHistoryError: 内部来源选择非法。
        """
        if source == "before":
            return ("portfolio", operation.ticker), None
        if source == "prepared":
            return (".dayu", "repo_batches", operation.operation_id, operation.ticker), None
        if source == "candidate":
            return (
                ".dayu",
                "fins_history",
                "v1",
                str(operation.repository_id),
                "operations",
                operation.operation_id,
                "metadata",
            ), 1
        raise _invalid()

    def _effective_metadata_policy(self, policy: NativeHistoryPolicy) -> NativeHistoryPolicy:
        """新动作容量逐项 min；该临时值不用于改 journal 的原 P1 身份。

        Args:
            policy: 实际原 P1。
        Returns:
            仅扫描/新对象准入用的较紧上限。
        Raises:
            NativeHistoryError: 策略不合法。
        """
        current = self._current_policy
        return replace(
            policy,
            max_metadata_files=min(policy.max_metadata_files, current.max_metadata_files),
            max_metadata_bytes=min(policy.max_metadata_bytes, current.max_metadata_bytes),
            max_operation_targets=min(policy.max_operation_targets, current.max_operation_targets),
            read_limits=_min_read_limits(policy.read_limits, current.read_limits),
        )

    def _observe_fixed_tree(
        self,
        operation: NativeHistoryOperationV1,
        policy: NativeHistoryPolicy,
        source: str,
        expected: tuple[NativeMetadataManifestEntry, ...] | None,
        *,
        partial: bool = False,
    ) -> _TreeEvidence:
        """完整固定树单内容扫描+stat-only复核+全部close，不保留 raw 供下次充权。

        Args:
            operation: 实际冻结 operation。
            policy: 本次扫描上限。
            source: 固定三树选择。
            expected: 可选持久完整 manifest。
            partial: 仅恢复中未冻 after 的部分 candidate 允许未闭合业务目录。
        Returns:
            本调用有界 manifest/位置观察；非后续许可。
        Raises:
            BaseException: 实际来源、位置、容量或清理错误。
        """
        parts, private_from = self._s4a_parts(operation, source)
        handle = _TreeHandle()
        evidence = _TreeEvidence(
            final_paths=frozenset(
                entry.relative_path for entry in (operation.after_manifest or operation.prepared_manifest or ())
            )
        )
        primary: BaseException | None = None
        try:
            handle = _open_tree_handle(
                self._workspace_root, parts, private_from=private_from, allow_absent=source == "before"
            )
            if handle.absent is not None:
                if source != "before" or operation.before_target_exists:
                    raise NativeHistoryConflict()
                if expected:
                    raise NativeHistoryConflict()
            else:
                if source == "before" and not operation.before_target_exists:
                    raise NativeHistoryConflict()
                root = handle.anchors[-1].fd
                _scan_tree_contents(
                    root,
                    "",
                    policy,
                    self._records,
                    operation.ticker,
                    evidence,
                    private=source == "candidate",
                    expected={entry.relative_path: entry for entry in expected} if expected is not None else None,
                )
                manifest = tuple(
                    sorted(evidence.observation.manifest, key=lambda entry: entry.relative_path.encode("utf-8"))
                )
                if not partial:
                    _validate_metadata_directory_closure(manifest, set(evidence.observation.directories) - {""})
                if expected is not None and manifest != expected:
                    raise NativeHistoryConflict()
                _tree_stat_only(root, "", policy, evidence)
            _check_tree_handle(handle)
            evidence.chain = tuple(anchor.signature for anchor in handle.anchors)
        except BaseException as exc:
            primary = exc
        primary = _close_tree_handle(handle, primary)
        if primary is not None:
            self._read_budget_failure(primary)
        return evidence

    def _freeze_observed_s4a_context(
        self, operation: NativeHistoryOperationV1, policy: NativeHistoryPolicy
    ) -> tuple[NativeHistoryOperationV1, NativeHistoryPolicy, bytes]:
        """零 I/O 冻结本调用刚实际取得的 pair，保留原 P1/backend 准入。

        Args:
            operation: 同一 writer 首次真实读取返回的完整 operation。
            policy: 该次实际取得并绑定的原 P1。
        Returns:
            脱离原对象的 canonical 快照、原 P1 和完整 bytes。
        Raises:
            NativeHistoryError: readonly/poison 准入拒绝或实际 pair 绑定/冻结失败。
            BaseException: 控制原对象经既有 failure owner 处理。
        """
        if self._poisoned or not self._create_directories:
            raise NativeHistoryError(NativeHistoryErrorCode.MIGRATION_REQUIRED)
        if not isinstance(operation, NativeHistoryOperationV1):
            raise _invalid()
        try:
            if (policy.repository_id, policy.store_id, policy.endpoint_url, policy.region, policy.bucket) != (
                self._current_policy.repository_id,
                self._current_policy.store_id,
                self._current_policy.endpoint_url,
                self._current_policy.region,
                self._current_policy.bucket,
            ):
                raise _invalid()
            raw = encode_native_operation(operation, policy)
            return decode_native_operation(raw, policy), policy, raw
        except BaseException as exc:
            self._read_budget_failure(exc, uncertain=True)
            raise

    def _s4a_context(
        self, expected: NativeHistoryOperationV1
    ) -> tuple[NativeHistoryOperationV1, NativeHistoryPolicy, bytes]:
        """共用 write 准入及完整 canonical/P1，保持旧 read_operation 的历史职责。

        Args:
            expected: caller 完整快照。
        Returns:
            脱离 caller 的冻结快照、P1、原 bytes。
        Raises:
            NativeHistoryError: readonly/poison/参数/依赖错误。
            NativeHistoryConflict: stale expected。
        """
        if self._poisoned or not self._create_directories:
            raise NativeHistoryError(NativeHistoryErrorCode.MIGRATION_REQUIRED)
        if not isinstance(expected, NativeHistoryOperationV1):
            raise _invalid()
        return self._read_budget_context(expected)

    def _persist_s4a_change(
        self,
        before: NativeHistoryOperationV1,
        after: NativeHistoryOperationV1,
        policy: NativeHistoryPolicy,
        expected_raw: bytes,
    ) -> None:
        """语义门内部共享真实精确 byte CAS，外层持锁且拥有所有目录关闭责任。

        Args:
            before: 已完整冻结的旧值。
            after: 由唯一专用语义门构造的新值。
            policy: 实际原 P1。
            expected_raw: 实际完整旧 canonical bytes。
        Returns:
            无；写入和全部 close 耐久后返回。
        Raises:
            BaseException: 主错/控制原对象；写入和清理不确定 poison。
        """
        updated_raw = encode_native_operation(after, policy)
        decode_native_operation(updated_raw, policy)
        path = self._operation_path(before.operation_id)
        descriptor: int | None = None
        primary: BaseException | None = None
        writing = False
        reading = True
        try:
            descriptor = self._open_chain_fd(self._operations)
            if self._journal_link_count(path, descriptor) != 1:
                raise NativeHistoryConflict()
            info = _private_stat(path, descriptor)
            actual = _private_read(path, _operation_byte_cap(policy), descriptor)
            decode_native_operation(actual, policy)
            _assert_body_unchanged(path, info, descriptor, links=1)
            self._assert_chain_matches_fd(self._operations, descriptor)
            if actual != expected_raw or actual == updated_raw:
                raise NativeHistoryConflict()
            reading = False
            writing = True
            self._replace_cas_bytes(path, expected_raw, updated_raw, info, descriptor)
        except BaseException as exc:
            primary = exc
        if descriptor is not None:
            closing, descriptor = descriptor, None
            try:
                os.close(closing)
            except BaseException as exc:
                self._poisoned = True
                primary = _merge_cleanup_error(primary, exc)
        if primary is not None:
            self._read_budget_failure(
                primary, uncertain=writing or (reading and not isinstance(primary, NativeHistoryConflict))
            )

    def _reread_observed_journal(
        self, operation: NativeHistoryOperationV1
    ) -> tuple[NativeHistoryOperationV1, NativeHistoryPolicy]:
        """复验本调用已观察的 journal，读取失败即清退实例写权和 issuance。

        Args:
            operation: 本调用已成功读取的完整快照。
        Returns:
            实际重读的完整 operation 及其原 P1，供调用者作 canonical 比较。
        Raises:
            NativeHistoryError: 原 typed 读取错误保留并 poison。
            BaseException: 实际 I/O 或控制异常经既有 failure owner 处理。
        """
        try:
            return self._operation_with_original_policy(operation.operation_id)
        except BaseException as exc:
            self._read_budget_failure(exc, uncertain=True)
            raise

    def _s4a_same_journal(self, operation: NativeHistoryOperationV1, policy: NativeHistoryPolicy) -> None:
        """只重读完整 canonical 原快照，不以单个字段/状态代替末次一致性。

        Args:
            operation: 本调用冻结值。
            policy: 原 P1。
        Returns:
            无。
        Raises:
            NativeHistoryConflict: 完整旧值已改变。
            NativeHistoryError: 已观察 journal 重读失败，原 typed ABI 保留并 poison。
            BaseException: 实际 I/O 或控制异常原样经既有 failure owner 处理。
        """
        current, actual_policy = self._reread_observed_journal(operation)
        if actual_policy != policy or encode_native_operation(current, policy) != encode_native_operation(
            operation, policy
        ):
            raise NativeHistoryConflict()

    def _issuance_deadline(self, targets: tuple[NativePublishIntent, ...]) -> None:
        """新发行只按当前真实 UTC 重核原截止，不重算历史时间。

        Args:
            targets: 本次发行的原意图。
        Returns:
            无。
        Raises:
            NativeHistoryError: 缺截止或已到期；阻断本实例继续发行。
        """
        now = datetime.now(timezone.utc)
        if any(target.retain_until is None or now >= target.retain_until for target in targets):
            self._poisoned = True
            self._read_issuance.clear()
            raise NativeHistoryError(NativeHistoryErrorCode.RETENTION_UNAVAILABLE)

    def publish_record_and_advance(
        self, expected: NativeHistoryOperationV1, target_id: UUID
    ) -> NativeHistoryOperationV1:
        """真实原 P1 S1 create-once/读回、双 deadline 后唯一推进 RECORD_DURABLE。

        Args:
            expected: 必须等于当前 canonical journal。
            target_id: 原 READ_VERIFIED target 身份。
        Returns:
            只改变一个 target 状态的耐久 operation。
        Raises:
            BaseException: 固定 ABI、真实 S1/耐久或控制流错误。
        """
        with self._lock:
            writing = False
            try:
                before, policy, raw = self._s4a_context(expected)
                if not isinstance(target_id, UUID) or target_id.int == 0:
                    raise _invalid()
                target = next((item for item in before.targets if item.target_id == target_id), None)
                if (
                    before.state is not NativeOperationState.OPEN
                    or not before.targets_frozen
                    or target is None
                    or target.target_state is not NativeTargetState.READ_VERIFIED
                    or target.record_candidate is None
                    or any(
                        item.target_state in {NativeTargetState.PUT_DISPATCHED, NativeTargetState.COPY_DISPATCHED}
                        for item in before.targets
                    )
                ):
                    raise NativeHistoryConflict()
                effective = self._effective_metadata_policy(policy)
                if (
                    len(before.targets) + len(before.delete_targets) > effective.max_operation_targets
                    or target.byte_length > effective.read_limits.max_object_bytes
                ):
                    raise _capacity()
                self._issuance_deadline((target,))
                writing = True
                owner = NativeHistoryRecordStore(self._workspace_root, policy, create_directories=True)
                if owner.publish_policy_once(policy) != before.policy_sha256:
                    raise _invalid()
                reference = owner.publish_record_once(target.record_candidate)
                if (
                    owner.read_policy(policy.policy_id) != policy
                    or native_record_sha256(target.record_candidate) != reference.record_sha256
                    or encode_native_record(owner.read_record(reference))
                    != encode_native_record(target.record_candidate)
                ):
                    raise _invalid()
                self._issuance_deadline((target,))
                after = replace(
                    before,
                    targets=tuple(
                        (
                            replace(item, target_state=NativeTargetState.RECORD_DURABLE)
                            if item.target_id == target_id
                            else item
                        )
                        for item in before.targets
                    ),
                )
                after = decode_native_operation(encode_native_operation(after, policy), policy)
                self._persist_s4a_change(before, after, policy, raw)
                return after
            except BaseException as exc:
                self._read_budget_failure(exc, uncertain=writing)
                raise

    def _read_persisted_record(
        self, reference: NativeFileVersionReference, policy: NativeHistoryPolicy
    ) -> NativeFileVersionRecordV1:
        """每次真实 S1 readback 及原 record policy hash/backend，不依赖当前树。

        Args:
            reference: journal 可枚举引用。
            policy: operation 原 P1/backend。
        Returns:
            真实历史 record。
        Raises:
            NativeHistoryError: 缺失、错绑或损坏。
        """
        record = self._records.read_record(reference)
        historical = self._records.read_policy(record.policy_id)
        if (
            historical.policy_id != record.policy_id
            or native_policy_sha256(historical) != record.policy_sha256
            or (
                historical.repository_id,
                historical.store_id,
                historical.endpoint_url,
                historical.region,
                historical.bucket,
            )
            != (policy.repository_id, policy.store_id, policy.endpoint_url, policy.region, policy.bucket)
        ):
            raise _tree_unsafe()
        return record

    def _validate_persisted_references(self, operation: NativeHistoryOperationV1, policy: NativeHistoryPolicy) -> None:
        """G1 终态只重核持久可枚举 bindings；从不访问 current 或重造已删除 raw。

        Args:
            operation: 完整原 P1 codec 已验证的快照。
            policy: 实际原 P1。
        Returns:
            无。
        Raises:
            NativeHistoryError: 任一真实 S1/internal binding 不符。
        """
        _replay_read_budget(operation, policy.read_limits)
        by_target = {target.target_id: target for target in operation.targets}
        for target in operation.targets:
            if target.target_state is NativeTargetState.RECORD_DURABLE:
                if target.record_candidate is None:
                    raise _invalid()
                reference = NativeFileVersionReference(
                    policy.repository_id, target.file_version_id, native_record_sha256(target.record_candidate)
                )
                if encode_native_record(self._read_persisted_record(reference, policy)) != encode_native_record(
                    target.record_candidate
                ):
                    raise _tree_unsafe()
        for assignment in operation.assignments:
            target = by_target.get(assignment.target_id)
            record = self._read_persisted_record(assignment.reference, policy)
            if (
                target is None
                or target.record_candidate is None
                or assignment.reference
                != NativeFileVersionReference(
                    policy.repository_id, target.file_version_id, native_record_sha256(target.record_candidate)
                )
                or _target_metadata_position(target) != (assignment.metadata_relative_path, assignment.filename)
                or record.final_key != target.final_key
            ):
                raise _invalid()
        for deleted in operation.delete_targets:
            if (
                deleted.prior_reference is not None
                and self._read_persisted_record(deleted.prior_reference, policy).final_key != deleted.final_key
            ):
                raise _invalid()
        for attempt in operation.read_attempts:
            if attempt.file_reference is not None:
                record = self._read_persisted_record(attempt.file_reference, policy)
                if record.byte_length != attempt.reserved_bytes - 1:
                    raise _invalid()

    def _local_cleanup_absent(self, operation: NativeHistoryOperationV1) -> bool:
        """G3 同栈检查三个完整固定根与目录耐久，不读取或删除任何 residual 内容。

        Args:
            operation: 当前持久 MC/CP operation。
        Returns:
            三根真实 absence；不是 FS commit/token/guard 证明。
        Raises:
            BaseException: 固定依赖、身份、竞态、fsync/close 或控制流错误。
        """
        handles: list[_TreeHandle] = []
        observations: list[tuple[int, str, _BeforeDirectorySignature | None]] = []
        primary: BaseException | None = None
        absent = True
        try:
            native = _open_tree_handle(
                self._workspace_root,
                (".dayu", "fins_history", "v1", str(operation.repository_id), "operations"),
                private_from=1,
            )
            handles.append(native)
            observations.append((native.anchors[-1].fd, operation.operation_id, None))
            for parent_name, leaf in (
                ("repo_batches", operation.operation_id),
                ("repo_backups", f"{operation.ticker}.bak.{operation.operation_id}"),
            ):
                handle = _open_tree_handle(self._workspace_root, (".dayu", parent_name), allow_absent=True)
                handles.append(handle)
                if handle.absent is not None:
                    if len(handle.anchors) != 2 or handle.absent[1] != parent_name:
                        raise NativeHistoryError(NativeHistoryErrorCode.NOT_FOUND)
                else:
                    observations.append((handle.anchors[-1].fd, leaf, None))
            for index, (parent, name, _) in enumerate(observations):
                try:
                    info = os.stat(name, dir_fd=parent, follow_symlinks=False)
                except FileNotFoundError:
                    continue
                if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
                    raise _tree_unsafe()
                signature = _before_directory_signature(info)
                observations[index] = (parent, name, signature)
                absent = False
            if absent:
                for handle in handles:
                    os.fsync(handle.anchors[-1].fd)
            for parent, name, signature in observations:
                try:
                    info = os.stat(name, dir_fd=parent, follow_symlinks=False)
                except FileNotFoundError:
                    if signature is not None:
                        raise _tree_unsafe()
                else:
                    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
                        raise _tree_unsafe()
                    if signature is None or _before_directory_signature(info) != signature:
                        raise _tree_unsafe()
            for handle in handles:
                _check_tree_handle(handle)
            current, policy = self._reread_observed_journal(operation)
            if encode_native_operation(current, policy) != encode_native_operation(operation, policy):
                raise NativeHistoryConflict()
        except BaseException as exc:
            primary = exc
        while handles:
            primary = _close_tree_handle(handles.pop(), primary)
        if primary is not None:
            self._read_budget_failure(primary)
        return absent

    def _metadata_state(self, operation: NativeHistoryOperationV1) -> None:
        """候选只服务已冻 OPEN 且所有本批记录已耐久的局部状态。

        Args:
            operation: 原 P1 完整快照。
        Returns:
            无。
        Raises:
            NativeHistoryConflict: 尚未到 metadata 候选阶段。
        """
        if (
            operation.state is not NativeOperationState.OPEN
            or not operation.targets_frozen
            or any(target.target_state is not NativeTargetState.RECORD_DURABLE for target in operation.targets)
        ):
            raise NativeHistoryConflict()

    def _metadata_current_stat(
        self, operation: NativeHistoryOperationV1, policy: NativeHistoryPolicy, entry: NativeMetadataManifestEntry
    ) -> dict[str, NativeMetadataManifestEntry]:
        """新文件容量前置只做实际 stat，不把旧候选当 prepared 来源。

        Args:
            operation: 当前冻结快照。
            policy: 有效 min cap。
            entry: 本次已声明的 final，参与名字消歧而非来源证明。
        Returns:
            仅供容量计数的实际大小表，hash占位不当内容证明。
        Raises:
            BaseException: 身份、容量或资源错误。
        """
        parts, private_from = self._s4a_parts(operation, "candidate")
        handle = _TreeHandle()
        final_paths = frozenset(
            item.relative_path for item in (operation.after_manifest or operation.prepared_manifest or ())
        ) | {entry.relative_path}
        evidence = _TreeEvidence(final_paths=final_paths)
        primary: BaseException | None = None
        try:
            handle = _open_tree_handle(self._workspace_root, parts, private_from=private_from, allow_absent=True)
            if handle.absent is not None:
                if len(handle.anchors) < 6:
                    raise NativeHistoryError(NativeHistoryErrorCode.NOT_FOUND)
                if operation.after_manifest is not None:
                    raise NativeHistoryError(NativeHistoryErrorCode.NOT_FOUND)
            else:
                _capture_tree_stat(handle.anchors[-1].fd, "", policy, evidence, private=True)
                _tree_stat_only(handle.anchors[-1].fd, "", policy, evidence)
            _check_tree_handle(handle)
        except BaseException as exc:
            primary = exc
        primary = _close_tree_handle(handle, primary)
        if primary is not None:
            raise primary
        return {entry.relative_path: entry for entry in evidence.observation.manifest}

    def write_metadata_candidate_file(
        self, operation_id: str, entry: NativeMetadataManifestEntry, owned_source: BinaryIO
    ) -> None:
        """从入口接管源，固定私有路径 create-once，真实 L/H/EOF/close 后发布。

        Args:
            operation_id: 固定 journal 批次 id。
            entry: 单文件 raw manifest 身份，不提供 prepared 来源证明。
            owned_source: 本入口拥有关闭责任的原始 bytes 源。
        Returns:
            无；本地文件及目录耐久后成功，不冻结 after。
        Raises:
            BaseException: 参数/状态或实际 I/O/资源错误；源始终尝试恰一次 close。
        """
        primary: BaseException | None = None
        source_owner: _MetadataSourceOwner | None = None
        try:
            # 构造失败也由外层 raw source fallback 接续，不能提前宣告 handoff。
            source_owner = _MetadataSourceOwner(owned_source)
            with self._lock:
                self._write_metadata_candidate_file_locked(operation_id, entry, source_owner)
        except BaseException as exc:
            primary = exc
        if source_owner is None or not source_owner.attempted:
            # 外层直接尝试 raw close，不再跨一个尚未开始执行的 owner.close 调用。
            if source_owner is not None:
                source_owner.attempted = True
            try:
                owned_source.close()
            except BaseException as exc:
                self._poisoned = True
                primary = _merge_cleanup_error(primary, exc)
        if primary is not None:
            self._read_budget_failure(primary)

    def _write_metadata_candidate_file_locked(
        self, operation_id: str, entry: NativeMetadataManifestEntry, source_owner: _MetadataSourceOwner
    ) -> None:
        """在真实 RLock 内借用入口 source owner，完成发布前关闭与本地资源清理。

        Args:
            operation_id: 固定批次 id。
            entry: 原字节身份。
            source_owner: 入口持续拥有的真实关闭尝试状态。
        Returns:
            无；全部耐久与关闭成功后返回。
        Raises:
            BaseException: 准入、身份、I/O 或控制异常，遵循 BP2。
        """
        handle = _TreeHandle()
        descriptor: int | None = None
        primary: BaseException | None = None
        writing = False
        checking_existing = False
        observed_final: tuple[Path, int, os.stat_result, int] | None = None
        try:
            if self._poisoned or not self._create_directories:
                raise NativeHistoryError(NativeHistoryErrorCode.MIGRATION_REQUIRED)
            operation, policy = self._operation_with_original_policy(operation_id)
            before, policy, _ = self._freeze_observed_s4a_context(operation, policy)
            self._metadata_state(before)
            self._validate_persisted_references(before, policy)
            effective = self._effective_metadata_policy(policy)
            _metadata_manifest_map((entry,), effective)
            if before.after_manifest is None:
                self._observe_fixed_tree(before, policy, "prepared", before.prepared_manifest)
            else:
                if entry not in before.after_manifest:
                    raise NativeHistoryConflict()
                self._validate_recovery_snapshot(before, policy)
            current = self._metadata_current_stat(before, effective, entry)
            old = current.get(entry.relative_path)
            if before.after_manifest is not None and old is None:
                raise NativeHistoryError(NativeHistoryErrorCode.NOT_FOUND)
            count = len(current) + (old is None)
            total = sum(item.byte_length for item in current.values()) - (old.byte_length if old is not None else 0)
            if count > effective.max_metadata_files or entry.byte_length > effective.max_metadata_bytes - total:
                raise _capacity()
            if before.after_manifest is None:
                self._issuance_deadline(before.targets)
            base, private_from = self._s4a_parts(before, "candidate")
            components = entry.relative_path.split("/")
            for index in range(1, len(components)):
                if not _allowed_metadata_directory("/".join(components[:index])):
                    raise _invalid()
            final_paths = frozenset(
                item.relative_path for item in (before.after_manifest or before.prepared_manifest or ())
            ) | {entry.relative_path}
            name = components[-1]
            temp_name = f".{name}.{uuid4().hex[:8]}.tmp" if old is None else ""
            temp_relative = "/".join((*components[:-1], temp_name))
            if old is None and temp_relative in final_paths:
                # 即使该 final 尚未写入，也不能让本 owner 的 temp 占据它。
                raise NativeHistoryConflict()
            writing = before.after_manifest is None and old is None
            handle = _open_tree_handle(
                self._workspace_root,
                base + tuple(components[:-1]),
                private_from=private_from,
                create_from=5 if before.after_manifest is None else None,
            )
            parent = handle.anchors[-1].fd
            name = components[-1]
            path = self._operations / before.operation_id / "metadata" / entry.relative_path
            names = _before_names(parent, _before_entry_limit(effective))
            aliases = _tree_aliases(parent, names, _tree_directory_finals(final_paths, "/".join(components[:-1])))
            chunk = min(8192, effective.read_limits.max_read_chunk_bytes)
            if name in names:
                links = 2 if name in aliases.values() else 1
                checking_existing = True
                initial = _private_stat(path, parent, links=links)
                descriptor = _open_verified_body_fd(path, parent, links=links)
                observed_final = (path, parent, initial, links)
                checking_existing = False
                _compare_owned_source_with_final(
                    source_owner.source, descriptor, entry.byte_length, chunk, entry.raw_sha256
                )
                checking_existing = True
                closing, descriptor = descriptor, None
                os.close(closing)
                source_owner.close()
                _read_verified_body(path, parent, initial, entry.byte_length, chunk, entry.raw_sha256, links=links)
                os.fsync(parent)
                _assert_body_unchanged(path, initial, parent, links=links)
                checking_existing = False
            else:
                if before.after_manifest is not None:
                    raise NativeHistoryError(NativeHistoryErrorCode.NOT_FOUND)
                temp = path.parent / temp_name
                descriptor = os.open(
                    temp_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=parent
                )
                created = os.fstat(descriptor)
                if (
                    not stat.S_ISREG(created.st_mode)
                    or stat.S_IMODE(created.st_mode) != 0o600
                    or created.st_uid != os.getuid()
                    or created.st_nlink != 1
                ):
                    raise _tree_unsafe()
                _drain_owned_source_to_temp(source_owner.source, descriptor, entry.byte_length, chunk, entry.raw_sha256)
                os.fsync(descriptor)
                written = os.fstat(descriptor)
                closing, descriptor = descriptor, None
                os.close(closing)
                source_owner.close()
                _read_verified_body(temp, parent, written, entry.byte_length, chunk, entry.raw_sha256, links=1)
                os.link(temp_name, name, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
                os.fsync(parent)
                final = _private_stat(path, parent, links=2)
                if (final.st_dev, final.st_ino) != (written.st_dev, written.st_ino):
                    raise _tree_unsafe()
                _read_verified_body(path, parent, final, entry.byte_length, chunk, entry.raw_sha256, links=2)
                _verify_body_identity(temp, written, parent, links=2)
                os.unlink(temp_name, dir_fd=parent)
                os.fsync(parent)
                final = _private_stat(path, parent)
                _read_verified_body(path, parent, final, entry.byte_length, chunk, entry.raw_sha256, links=1)
            _refresh_written_parent(handle, tuple(sorted(set(names) | {name})), int(name not in names))
            _check_tree_handle(handle)
            self._s4a_same_journal(before, policy)
        except BaseException as exc:
            primary = exc
            if observed_final is not None and not checking_existing:
                # 输入冲突只在已观察 final 仍真实稳定时保持非 poison。
                final_path, final_parent, final_stat, final_links = observed_final
                try:
                    _assert_body_unchanged(final_path, final_stat, final_parent, links=final_links)
                    if descriptor is not None and _body_stat_signature(os.fstat(descriptor)) != _body_stat_signature(
                        final_stat
                    ):
                        raise _tree_unsafe()
                except BaseException as identity_error:
                    primary = _merge_cleanup_error(primary, identity_error)
        if descriptor is not None:
            closing, descriptor = descriptor, None
            try:
                os.close(closing)
            except BaseException as exc:
                primary = _merge_cleanup_error(primary, exc)
        if not source_owner.attempted:
            try:
                source_owner.close()
            except BaseException as exc:
                primary = _merge_cleanup_error(primary, exc)
        primary = _close_tree_handle(handle, primary)
        if primary is not None:
            self._read_budget_failure(primary, uncertain=writing or checking_existing)

    def verify_metadata_candidate_tree(
        self, operation_id: str, expected_after: tuple[NativeMetadataManifestEntry, ...]
    ) -> None:
        """只读真实完整 private candidate，exact manifest/逐ref/两遍稳定和全部close。

        Args:
            operation_id: 固定 operation id。
            expected_after: 完整有界 typed manifest，不是来源许可。
        Returns:
            无；本次本地验证不缓存后续权限。
        Raises:
            BaseException: 状态、来源、容量、内容或清理错误。
        """
        with self._lock:
            try:
                if self._poisoned:
                    raise NativeHistoryError(NativeHistoryErrorCode.MIGRATION_REQUIRED)
                operation, policy = self._operation_with_original_policy(operation_id)
                self._metadata_state(operation)
                if operation.after_manifest is not None:
                    if operation.after_manifest != expected_after:
                        raise NativeHistoryConflict()
                    effective = policy
                else:
                    effective = self._effective_metadata_policy(policy)
                _metadata_manifest_map(expected_after, effective)
                self._validate_persisted_references(operation, policy)
                self._observe_fixed_tree(operation, effective, "candidate", expected_after)
                self._s4a_same_journal(operation, policy)
            except BaseException as exc:
                self._read_budget_failure(exc)
                raise

    def _recheck_fixed_evidence(
        self, operation: NativeHistoryOperationV1, policy: NativeHistoryPolicy, source: str, evidence: _TreeEvidence
    ) -> None:
        """同一语义门末尾重开固定锚并 stat-only 核首遍全部证据，不重读或补原 raw。

        Args:
            operation: 冻结 operation。
            policy: 首遍扫描 caps。
            source: 原固定树选择。
            evidence: 本次先前已成功关闭的单遍观察。
        Returns:
            无。
        Raises:
            BaseException: 中途任一祖先、文件、名字、签名或close改变。
        """
        parts, private_from = self._s4a_parts(operation, source)
        handle = _TreeHandle()
        primary: BaseException | None = None
        try:
            handle = _open_tree_handle(
                self._workspace_root, parts, private_from=private_from, allow_absent=source == "before"
            )
            if tuple(anchor.signature for anchor in handle.anchors) != evidence.chain:
                raise _tree_unsafe()
            if handle.absent is None:
                _tree_stat_only(handle.anchors[-1].fd, "", policy, evidence)
            elif evidence.observation.directories:
                raise _tree_unsafe()
            _check_tree_handle(handle)
        except BaseException as exc:
            primary = exc
        primary = _close_tree_handle(handle, primary)
        if primary is not None:
            raise primary

    def _validate_position_evolution(
        self, operation: NativeHistoryOperationV1, before: _TreeEvidence, prepared: _TreeEvidence
    ) -> None:
        """首次来源演化覆盖所有旧出现/整 document 删除和精确新 target 占位。

        Args:
            operation: targets/deletes 已声明的原操作。
            before: 实际完整 before 位置。
            prepared: 实际完整 staging 位置。
        Returns:
            无。
        Raises:
            NativeHistoryConflict: 未声明删除、迁移、遗漏或凭空新 ref。
        """
        old = {_inventory_key(operation.ticker, key): value for key, value in before.positions.items()}
        new = {_inventory_key(operation.ticker, key): value for key, value in prepared.positions.items()}
        targets = {target.final_key: target for target in operation.targets}
        deletes = {item.final_key: item for item in operation.delete_targets}
        if targets.keys() & deletes.keys():
            raise NativeHistoryConflict()
        for key, deleted in deletes.items():
            if key not in old or old[key].reference != deleted.prior_reference or key in new:
                raise NativeHistoryConflict()
        for key, position in old.items():
            if key in deletes:
                continue
            current = new.get(key)
            if current is None:
                raise NativeHistoryConflict()
            if key in targets:
                if current.reference is not None and current.reference != position.reference:
                    raise NativeHistoryConflict()
            elif current.reference != position.reference:
                raise NativeHistoryConflict()
        for key, position in new.items():
            if key not in old and (key not in targets or position.reference is not None):
                raise NativeHistoryConflict()
        for target in operation.targets:
            position = _target_metadata_position(target)
            if position not in prepared.positions or _inventory_key(operation.ticker, position) != target.final_key:
                raise NativeHistoryConflict()

    def _validate_prepared_freeze(
        self, expected: NativeHistoryOperationV1, updated: NativeHistoryOperationV1, policy: NativeHistoryPolicy
    ) -> None:
        """首次 prepared 同锁证明 before/完整 staging/所有 STAGED body，整体冻结。

        Args:
            expected: 未冻原操作。
            updated: 只改 frozen/prepared 的新操作。
            policy: 原 P1。
        Returns:
            无。
        Raises:
            BaseException: 来源、状态、容量、body或资源不符。
        """
        if (
            expected.state is not NativeOperationState.OPEN
            or expected.targets_frozen
            or updated.prepared_manifest is None
            or replace(expected, targets_frozen=True, prepared_manifest=updated.prepared_manifest) != updated
            or any(target.target_state is not NativeTargetState.STAGED for target in expected.targets)
        ):
            raise NativeHistoryConflict()
        effective = self._effective_metadata_policy(policy)
        if len(expected.targets) + len(expected.delete_targets) > effective.max_operation_targets or any(
            target.byte_length > effective.read_limits.max_object_bytes for target in expected.targets
        ):
            raise _capacity()
        _metadata_manifest_map(updated.prepared_manifest, effective)
        before = self._observe_fixed_tree(expected, policy, "before", expected.before_manifest)
        prepared = self._observe_fixed_tree(expected, effective, "prepared", updated.prepared_manifest)
        self._validate_position_evolution(expected, before, prepared)
        for target in expected.targets:
            self._cas_body_gate(expected.operation_id, target, policy, created=False)
        self._recheck_fixed_evidence(expected, policy, "before", before)
        self._recheck_fixed_evidence(expected, effective, "prepared", prepared)

    def _compare_prepared_candidate(
        self,
        operation: NativeHistoryOperationV1,
        policy: NativeHistoryPolicy,
        after: tuple[NativeMetadataManifestEntry, ...],
        assignments: tuple[NativeMetadataAssignment, ...],
        *,
        partial: bool = False,
    ) -> tuple[_TreeEvidence, _TreeEvidence]:
        """首次 after 双根同时锚定，一次文件内容读独立 G2 对比，末尾全树 stat-only。

        Args:
            operation: 已冻原 prepared operation。
            policy: 有效 min 扫描上限。
            after: 完整 after manifest。
            assignments: 全部本批 assignment。
        Returns:
            单次 prepared/candidate 位置证据；所有 fd 已关闭。
        Raises:
            BaseException: 三树/G2/位置/资源不符。
        """
        if operation.prepared_manifest is None:
            raise NativeHistoryConflict()
        expected = _metadata_manifest_map(after, policy)
        original = _metadata_manifest_map(operation.prepared_manifest, policy)
        if not partial and original.keys() != expected.keys():
            raise NativeHistoryConflict()
        handles: list[_TreeHandle] = []
        prepared, candidate = _TreeEvidence(), _TreeEvidence()
        primary: BaseException | None = None
        try:
            for source in ("prepared", "candidate"):
                parts, private_from = self._s4a_parts(operation, source)
                handle = _open_tree_handle(
                    self._workspace_root,
                    parts,
                    private_from=private_from,
                    allow_absent=partial and source == "candidate",
                )
                handles.append(handle)
            first, second = handles
            if second.absent is not None:
                if not partial or len(second.anchors) < 6:
                    raise NativeHistoryError(NativeHistoryErrorCode.NOT_FOUND)
                _scan_tree_contents(
                    first.anchors[-1].fd,
                    "",
                    policy,
                    self._records,
                    operation.ticker,
                    prepared,
                    private=False,
                    expected=original,
                )
                observed = tuple(
                    sorted(prepared.observation.manifest, key=lambda item: item.relative_path.encode("utf-8"))
                )
                if observed != operation.prepared_manifest:
                    raise NativeHistoryConflict()
                _validate_metadata_directory_closure(observed, set(prepared.observation.directories) - {""})
                _tree_stat_only(first.anchors[-1].fd, "", policy, prepared)
                for opened in handles:
                    _check_tree_handle(opened)
                prepared.chain = tuple(anchor.signature for anchor in first.anchors)
            else:
                self._scan_prepared_candidate_pair(
                    operation, policy, after, assignments, partial, first, second, prepared, candidate
                )
        except BaseException as exc:
            primary = exc
        while handles:
            primary = _close_tree_handle(handles.pop(), primary)
        if primary is not None:
            raise primary
        return prepared, candidate

    def _scan_prepared_candidate_pair(
        self,
        operation: NativeHistoryOperationV1,
        policy: NativeHistoryPolicy,
        after: tuple[NativeMetadataManifestEntry, ...],
        assignments: tuple[NativeMetadataAssignment, ...],
        partial: bool,
        first: _TreeHandle,
        second: _TreeHandle,
        prepared: _TreeEvidence,
        candidate: _TreeEvidence,
    ) -> None:
        """持有双根时执行内容和末次 stat，partial 只接受真实 prepared 的 G2 子集。

        Args:
            operation: 已冻 prepared 来源。
            policy: 有效扫描上限。
            after: 首次完整 after；partial 时仅用实际 candidate 路径。
            assignments: 已真实耐久 target 的引用映射。
            partial: 是否只检验已存在候选子集。
            first: 外层持有 prepared 链。
            second: 外层持有 candidate 链。
            prepared: 输出 prepared 证据。
            candidate: 输出 candidate 证据。
        Returns:
            无；不关闭借用 fd。
        Raises:
            BaseException: 来源、G2、容量、稳定性失败。
        """
        if operation.prepared_manifest is None:
            raise NativeHistoryConflict()
        original = _metadata_manifest_map(operation.prepared_manifest, policy)
        expected = _metadata_manifest_map(after, policy)
        candidate.final_paths = frozenset(original if partial else expected)
        _capture_tree_stat(second.anchors[-1].fd, "", policy, candidate, private=True)
        actual_paths = {entry.relative_path for entry in candidate.observation.manifest}
        if partial:
            if not actual_paths <= original.keys():
                raise NativeHistoryConflict()
            expected = {entry.relative_path: entry for entry in candidate.observation.manifest}
        elif actual_paths != expected.keys():
            raise NativeHistoryConflict()
        candidate.observation.manifest.clear()
        candidate.observation.total = 0
        by_file: dict[str, tuple[NativeMetadataAssignment, ...]] = {}
        for assignment in assignments:
            path = assignment.metadata_relative_path
            by_file[path] = by_file.get(path, ()) + (assignment,)
        pair = _AfterTreePair(second.anchors[-1].fd, candidate, expected, by_file, policy, partial)
        _scan_tree_contents(
            first.anchors[-1].fd,
            "",
            policy,
            self._records,
            operation.ticker,
            prepared,
            private=False,
            expected=original,
            pair=pair,
        )
        for evidence, manifest in ((prepared, operation.prepared_manifest), (candidate, after)):
            observed = tuple(sorted(evidence.observation.manifest, key=lambda item: item.relative_path.encode("utf-8")))
            if evidence is prepared or not partial:
                if observed != manifest:
                    raise NativeHistoryConflict()
                _validate_metadata_directory_closure(observed, set(evidence.observation.directories) - {""})
            else:
                # prepared 已经完整闭包验证；partial 只能拥有其真实目录子集。
                allowed = set(prepared.observation.directories) | set(_STRUCTURAL_ROOTS)
                if not set(evidence.observation.directories) <= allowed:
                    raise _invalid()
        for handle, evidence in ((first, prepared), (second, candidate)):
            _tree_stat_only(handle.anchors[-1].fd, "", policy, evidence)
            _check_tree_handle(handle)
            evidence.chain = tuple(anchor.signature for anchor in handle.anchors)

    def _validate_after_freeze(
        self, expected: NativeHistoryOperationV1, updated: NativeHistoryOperationV1, policy: NativeHistoryPolicy
    ) -> None:
        """首次 after/完整 assignments 原子门：actual三树、G2、所有record与截止。

        Args:
            expected: 已冻 prepared、尚无 after 的 OPEN。
            updated: 只追加完整 after/assignments。
            policy: 原 P1。
        Returns:
            无。
        Raises:
            BaseException: 状态、来源、内容、record、截止或耐久不符。
        """
        self._metadata_state(expected)
        if (
            expected.after_manifest is not None
            or expected.assignments
            or updated.after_manifest is None
            or replace(expected, after_manifest=updated.after_manifest, assignments=updated.assignments) != updated
        ):
            raise NativeHistoryConflict()
        if tuple(item.target_id for item in updated.assignments) != tuple(item.target_id for item in expected.targets):
            raise NativeHistoryConflict()
        effective = self._effective_metadata_policy(policy)
        _metadata_manifest_map(updated.after_manifest, effective)
        before = self._observe_fixed_tree(expected, policy, "before", expected.before_manifest)
        self._validate_persisted_references(updated, policy)
        if not expected.prepared_manifest and not updated.after_manifest:
            # 空 after 无 file-write 可建根；只在首次语义门完成上述准入后 owner 建真实空根。
            parts, private_from = self._s4a_parts(expected, "candidate")
            handle = _TreeHandle()
            primary: BaseException | None = None
            try:
                handle = _open_tree_handle(self._workspace_root, parts, private_from=private_from, create_from=5)
                os.fsync(handle.anchors[-1].fd)
                _check_tree_handle(handle)
            except BaseException as exc:
                primary = exc
            primary = _close_tree_handle(handle, primary)
            if primary is not None:
                self._read_budget_failure(primary, uncertain=True)
        prepared, candidate = self._compare_prepared_candidate(
            expected, effective, updated.after_manifest, updated.assignments
        )
        self._validate_position_evolution(expected, before, prepared)
        assignments = {
            (_target_metadata_position(target)): assignment
            for target, assignment in zip(expected.targets, updated.assignments, strict=True)
        }
        if candidate.positions.keys() != prepared.positions.keys():
            raise NativeHistoryConflict()
        for key, position in prepared.positions.items():
            assignment = assignments.get(key)
            desired = assignment.reference if assignment is not None else position.reference
            if candidate.positions[key].reference != desired:
                raise NativeHistoryConflict()
        self._recheck_fixed_evidence(expected, policy, "before", before)
        self._recheck_fixed_evidence(expected, effective, "prepared", prepared)
        self._recheck_fixed_evidence(expected, effective, "candidate", candidate)
        self._issuance_deadline(expected.targets)

    def _remaining_action(
        self, before: NativeHistoryOperationV1, after: NativeHistoryOperationV1, policy: NativeHistoryPolicy
    ) -> bool:
        """公开 CAS 只增加已审结构动作和 MC/CP 终态窄边，不开放任意 updated。

        Args:
            before: 完整冻结旧值。
            after: 完整冻结候选。
            policy: 原 P1。
        Returns:
            本计划新动作已完成全部语义门为 True；其它交旧 CAS gate。
        Raises:
            BaseException: 真正新动作的来源、状态或资源不符。
        """
        if (
            before.state in {NativeOperationState.METADATA_COMMITTED, NativeOperationState.CLEANUP_PENDING}
            and replace(before, state=after.state) == after
        ):
            permitted = (
                before.state is NativeOperationState.METADATA_COMMITTED
                and after.state in {NativeOperationState.CLEANUP_PENDING, NativeOperationState.DONE}
            ) or (before.state is NativeOperationState.CLEANUP_PENDING and after.state is NativeOperationState.DONE)
            if not permitted:
                raise NativeHistoryConflict()
            self._validate_persisted_references(before, policy)
            absent = self._local_cleanup_absent(before)
            if after.state is NativeOperationState.CLEANUP_PENDING:
                if absent:
                    raise NativeHistoryConflict()
            elif not absent:
                raise NativeHistoryError(NativeHistoryErrorCode.CLEANUP_INCOMPLETE)
            return True
        if before.state is not NativeOperationState.OPEN:
            return False
        if (
            not before.targets_frozen
            and len(after.delete_targets) == len(before.delete_targets) + 1
            and replace(before, delete_targets=after.delete_targets) == after
        ):
            if tuple(
                sorted(after.delete_targets, key=lambda item: item.final_key.encode("utf-8"))
            ) != after.delete_targets or not all(item in after.delete_targets for item in before.delete_targets):
                raise NativeHistoryConflict()
            added = [item for item in after.delete_targets if item not in before.delete_targets]
            if len(added) != 1 or any(
                target.target_state in {NativeTargetState.PUT_DISPATCHED, NativeTargetState.COPY_DISPATCHED}
                for target in before.targets
            ):
                raise NativeHistoryConflict()
            effective = self._effective_metadata_policy(policy)
            if len(after.targets) + len(after.delete_targets) > effective.max_operation_targets:
                raise _capacity()
            deleted = added[0]
            if any(target.final_key == deleted.final_key for target in before.targets):
                raise NativeHistoryConflict()
            evidence = self._observe_fixed_tree(before, policy, "before", before.before_manifest)
            inventory = {_inventory_key(before.ticker, key): value for key, value in evidence.positions.items()}
            if deleted.final_key not in inventory or inventory[deleted.final_key].reference != deleted.prior_reference:
                raise NativeHistoryConflict()
            self._recheck_fixed_evidence(before, policy, "before", evidence)
            return True
        if (
            not before.targets_frozen
            and after.targets_frozen
            and replace(before, targets_frozen=True, prepared_manifest=after.prepared_manifest) == after
        ):
            self._validate_prepared_freeze(before, after, policy)
            return True
        if (
            before.targets_frozen
            and before.after_manifest is None
            and after.after_manifest is not None
            and replace(before, after_manifest=after.after_manifest, assignments=after.assignments) == after
        ):
            self._validate_after_freeze(before, after, policy)
            return True
        return False

    def _validate_recovery_evidence(self, operation: NativeHistoryOperationV1, policy: NativeHistoryPolicy) -> None:
        """私有只读恢复诊断入口，统一不确定性和控制原对象 ABI。

        Args:
            operation: 实际持久旧快照。
            policy: 原 P1。
        Returns:
            无；不提供远端/FS继续执行许可。
        Raises:
            BaseException: 固定错误或原控制对象；资源未知 poison。
        """
        with self._lock:
            if self._poisoned:
                raise NativeHistoryError(NativeHistoryErrorCode.MIGRATION_REQUIRED)
            try:
                self._recovery_evidence_core(operation, policy)
            except BaseException as exc:
                self._read_budget_failure(exc)

    def _recovery_evidence_core(self, operation: NativeHistoryOperationV1, policy: NativeHistoryPolicy) -> None:
        """按实际状态有界重核本地证据；终态零 current 访问、不猜 FS commit/不 RPC。

        Args:
            operation: 要诊断的完整原快照。
            policy: 已实际读回的原 P1。
        Returns:
            无；不是 writer/恢复继续许可。
        Raises:
            BaseException: 缺源、损坏、未知 dispatch 或 HALTED。
        """
        with self._lock:
            before, actual_policy, _ = self._read_budget_context(operation)
            if actual_policy != policy:
                raise _invalid()
            self._validate_recovery_snapshot(before, policy)

    def _validate_recovery_snapshot(self, before: NativeHistoryOperationV1, policy: NativeHistoryPolicy) -> None:
        """复用已准入 snapshot 的完整证据正文，保留 FS/S1 与末次已观察重读。

        Args:
            before: caller 在同一 RLock 内实际取得并冻结的完整快照。
            policy: 该快照绑定的原 P1；caller 连续持有同一 RLock。
        Returns:
            无；不是 writer 或恢复继续许可。
        Raises:
            BaseException: 原证据、状态、资源或末次 journal 复验失败。
        """
        self._validate_persisted_references(before, policy)
        if before.state is NativeOperationState.HALTED:
            raise NativeHistoryError(NativeHistoryErrorCode.MIGRATION_REQUIRED)
        if before.state is not NativeOperationState.OPEN:
            return
        if any(
            target.target_state in {NativeTargetState.PUT_DISPATCHED, NativeTargetState.COPY_DISPATCHED}
            for target in before.targets
        ):
            raise NativeHistoryError(NativeHistoryErrorCode.OUTCOME_UNKNOWN)
        if not before.targets_frozen:
            if any(
                target.target_state not in {NativeTargetState.PREPARED, NativeTargetState.STAGED}
                for target in before.targets
            ):
                raise NativeHistoryConflict()
            for target in before.targets:
                self._cas_body_gate(before.operation_id, target, policy, created=False)
            self._observe_fixed_tree(before, policy, "before", before.before_manifest)
            return
        if before.prepared_manifest is None:
            raise _invalid()
        for target in before.targets:
            if target.target_state is NativeTargetState.STAGED:
                self._cas_body_gate(before.operation_id, target, policy, created=False)
        if before.after_manifest is None:
            assignments: list[NativeMetadataAssignment] = []
            for target in before.targets:
                if target.target_state is NativeTargetState.RECORD_DURABLE:
                    if target.record_candidate is None:
                        raise _invalid()
                    relative, filename = _target_metadata_position(target)
                    assignments.append(
                        NativeMetadataAssignment(
                            target.target_id,
                            relative,
                            filename,
                            NativeFileVersionReference(
                                policy.repository_id,
                                target.file_version_id,
                                native_record_sha256(target.record_candidate),
                            ),
                        )
                    )
            self._compare_prepared_candidate(before, policy, (), tuple(assignments), partial=True)
            self._s4a_same_journal(before, policy)
            return
        candidate = self._observe_fixed_tree(before, policy, "candidate", before.after_manifest)
        staging = self._observe_fixed_tree(before, policy, "prepared", None)
        observed = {entry.relative_path: entry for entry in staging.observation.manifest}
        prepared = {entry.relative_path: entry for entry in before.prepared_manifest}
        after = {entry.relative_path: entry for entry in before.after_manifest}
        if (
            observed.keys() != prepared.keys()
            or prepared.keys() != after.keys()
            or any(entry not in (prepared[path], after[path]) for path, entry in observed.items())
        ):
            raise NativeHistoryConflict()
        for assignment in before.assignments:
            position = candidate.positions.get((assignment.metadata_relative_path, assignment.filename))
            if position is None or position.reference != assignment.reference:
                raise NativeHistoryConflict()
        self._recheck_fixed_evidence(before, policy, "candidate", candidate)
        self._recheck_fixed_evidence(before, policy, "prepared", staging)
        self._s4a_same_journal(before, policy)
