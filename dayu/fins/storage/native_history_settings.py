"""Fins 原生历史部署策略的严格环境变量解析。"""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from typing import TypeGuard
from uuid import UUID

from dayu.fins.domain.evidence_locator import JsonValue
from dayu.fins.domain.file_history import NativeHistoryPolicy, NativeReadLimits, has_bounded_json_depth
from dayu.fins.storage.s3_settings import S3SettingsError, S3StorageSettings

_ENV_NAME = "DAYU_FINS_NATIVE_HISTORY"
_MAX_SETTING_BYTES = 65536
_EXPECTED_KEYS = frozenset(
    {
        "repository_id",
        "store_id",
        "policy_id",
        "retention_seconds",
        "connect_timeout_seconds",
        "read_timeout_seconds",
        "max_operation_targets",
        "max_metadata_files",
        "max_metadata_bytes",
        "read_limits",
    }
)
_LIMIT_KEYS = frozenset(
    {
        "max_object_bytes",
        "max_native_read_reservation_bytes",
        "max_backend_attempts",
        "max_read_chunk_bytes",
    }
)


def _object(value: JsonValue) -> TypeGuard[dict[str, JsonValue]]:
    """判定JSON值为字符串键对象。

    Args:
        value: JSON解析结果。

    Returns:
        值是否为字符串键dict。

    Raises:
        无。
    """

    return isinstance(value, dict) and all(isinstance(key, str) for key in value)


def _unique_pairs(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    """构造拒绝重复键的JSON对象。

    Args:
        pairs: JSON parser提供的对象键值序列。

    Returns:
        唯一键的JSON对象。

    Raises:
        ValueError: 发现重复键时抛出。
    """

    result: dict[str, JsonValue] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    """拒绝NaN与Infinity扩展常量。

    Args:
        value: JSON扩展常量文本。

    Returns:
        不返回。

    Raises:
        ValueError: 始终抛出以拒绝扩展常量。
    """

    raise ValueError(value)


def _fixed_error() -> S3SettingsError:
    """创建不回显环境变量内容的固定设置错误。

    Args:
        无。

    Returns:
        固定消息S3SettingsError。

    Raises:
        无。
    """

    return S3SettingsError("native history settings invalid")


def _require_string(payload: dict[str, JsonValue], key: str) -> str:
    """读取非空字符串字段。

    Args:
        payload: 环境JSON对象。
        key: 字段名称。

    Returns:
        字段字符串值。

    Raises:
        S3SettingsError: 字段缺失或不为非空字符串时抛出。
    """

    value = payload.get(key)
    if not isinstance(value, str) or not value:
        raise _fixed_error()
    return value


def _require_int(payload: dict[str, JsonValue], key: str) -> int:
    """读取精确整数，拒绝布尔与浮点。

    Args:
        payload: 环境JSON对象。
        key: 字段名称。

    Returns:
        精确int字段值。

    Raises:
        S3SettingsError: 字段不是精确int时抛出。
    """

    value = payload.get(key)
    if type(value) is not int:
        raise _fixed_error()
    return value


def _require_timeout(payload: dict[str, JsonValue], key: str) -> float:
    """读取有限正数超时并转换为typed float。

    Args:
        payload: 环境JSON对象。
        key: 超时字段名称。

    Returns:
        规范float超时值。

    Raises:
        S3SettingsError: 字段非正数、非有限数或不是数字时抛出。
    """

    value = payload.get(key)
    if type(value) is int:
        if value <= 0:
            raise _fixed_error()
        try:
            return float(value)
        except OverflowError as exc:
            raise _fixed_error() from exc
    if type(value) is not float or not math.isfinite(value) or value <= 0:
        raise _fixed_error()
    return float(value)


def _parse_payload(raw: str) -> dict[str, JsonValue]:
    """按单对象、唯一键、标准JSON规则解析环境值。

    Args:
        raw: 原生历史环境变量文本。

    Returns:
        有界JSON对象。

    Raises:
        S3SettingsError: UTF-8字节数、JSON词法或根类型不合法时抛出。
    """

    try:
        encoded = raw.encode("utf-8", errors="strict")
        if len(encoded) > _MAX_SETTING_BYTES:
            raise _fixed_error()
        if not has_bounded_json_depth(raw):
            raise _fixed_error()
        value = json.loads(
            raw,
            object_pairs_hook=_unique_pairs,
            parse_constant=_reject_constant,
        )
    except (UnicodeEncodeError, json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise _fixed_error() from exc
    if not _object(value):
        raise _fixed_error()
    return value


def load_native_history_policy(
    env: Mapping[str, str],
    s3: S3StorageSettings,
) -> NativeHistoryPolicy | None:
    """解析原生历史环境策略并绑定同一S3设置的物理位置。

    Args:
        env: 环境变量映射，只读取 ``DAYU_FINS_NATIVE_HISTORY``。
        s3: 已验证的S3存储设置，提供endpoint、region和bucket。

    Returns:
        策略缺失或为空时返回 ``None``，否则返回完整typed策略。

    Raises:
        S3SettingsError: JSON、字段、策略值或S3绑定无效时抛出固定消息错误。
    """

    if not isinstance(s3, S3StorageSettings) or s3.backend != "s3":
        raise _fixed_error()
    raw = env.get(_ENV_NAME, "")
    if not raw or not raw.strip():
        return None
    payload = _parse_payload(raw)
    if frozenset(payload) != _EXPECTED_KEYS:
        raise _fixed_error()
    limits_value = payload.get("read_limits")
    if not _object(limits_value) or frozenset(limits_value) != _LIMIT_KEYS:
        raise _fixed_error()
    try:
        limits = NativeReadLimits(
            max_object_bytes=_require_int(limits_value, "max_object_bytes"),
            max_native_read_reservation_bytes=_require_int(limits_value, "max_native_read_reservation_bytes"),
            max_backend_attempts=_require_int(limits_value, "max_backend_attempts"),
            max_read_chunk_bytes=_require_int(limits_value, "max_read_chunk_bytes"),
        )
        return NativeHistoryPolicy(
            repository_id=_parse_uuid(_require_string(payload, "repository_id")),
            store_id=_parse_uuid(_require_string(payload, "store_id")),
            policy_id=_parse_uuid(_require_string(payload, "policy_id")),
            endpoint_url=s3.endpoint_url,
            region=s3.region,
            bucket=s3.bucket,
            retention_seconds=_require_int(payload, "retention_seconds"),
            connect_timeout_seconds=_require_timeout(payload, "connect_timeout_seconds"),
            read_timeout_seconds=_require_timeout(payload, "read_timeout_seconds"),
            max_operation_targets=_require_int(payload, "max_operation_targets"),
            max_metadata_files=_require_int(payload, "max_metadata_files"),
            max_metadata_bytes=_require_int(payload, "max_metadata_bytes"),
            read_limits=limits,
        )
    except (ValueError, TypeError, OverflowError, OSError) as exc:
        raise _fixed_error() from exc


def _parse_uuid(value: str) -> UUID:
    """解析canonical非nil UUID。

    Args:
        value: UUID字符串。

    Returns:
        canonical非nil UUID。

    Raises:
        S3SettingsError: 格式非法或nil UUID时抛出。
    """

    try:
        parsed = UUID(value)
    except ValueError as exc:
        raise _fixed_error() from exc
    if parsed.int == 0 or str(parsed) != value:
        raise _fixed_error()
    return parsed
