"""三类文件清单的严格 JSON 格式与显式停机升级。"""

from __future__ import annotations

import json
import math
import unicodedata
from typing import TypeGuard
from uuid import UUID

from dayu.fins.domain.evidence_locator import JsonValue
from dayu.fins.domain.file_history import (
    NativeFileLocationKind,
    NativeFileVersionReference,
    NativeHistoryError,
    NativeHistoryErrorCode,
)

PROCESSED_META_FILENAME = "tool_snapshot_meta.json"
_REFERENCE_KEYS = frozenset({"repository_id", "file_version_id", "record_sha256"})


def _invalid() -> NativeHistoryError:
    """创建安全格式错误。

    Args:
        无。
    Returns:
        固定消息的错误。
    Raises:
        无。
    """
    return NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)


def _is_object(value: JsonValue) -> TypeGuard[dict[str, JsonValue]]:
    """收窄 JSON 对象。

    Args:
        value: JSON 值。
    Returns:
        是否为字符串键字典。
    Raises:
        无。
    """
    return isinstance(value, dict) and all(isinstance(key, str) for key in value)


def _validate_json_value(value: JsonValue) -> None:
    """验证完整 JSON 值域，不转换业务值。

    Args:
        value: 待读取或持久化的闭合 JSON 值。
    Returns:
        无。
    Raises:
        NativeHistoryError: 非有限数、非法 UTF-8 字符串或非 JSON 容器。
    """
    if value is None or isinstance(value, (bool, int)):
        return
    if isinstance(value, str):
        try:
            value.encode("utf-8", errors="strict")
        except UnicodeError as error:
            raise _invalid() from error
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise _invalid()
        return
    if isinstance(value, list):
        for item in value:
            _validate_json_value(item)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise _invalid()
            _validate_json_value(key)
            _validate_json_value(item)
        return
    raise _invalid()


def validate_file_name(name: str, *, processed: bool = False) -> None:
    """验证持久直系文件名，不改变位置身份。

    Args:
        name: 已持久文件名。
        processed: 是否应用 processed 保留名字域。
    Returns:
        无。
    Raises:
        NativeHistoryError: 名称不合法。
    """
    _validate_json_value(name)
    if (
        not name
        or name != name.strip()
        or unicodedata.normalize("NFC", name) != name
        or name in {".", ".."}
        or any(ord(char) < 32 or ord(char) == 127 or char in "/\\" for char in name)
        or (processed and name.casefold() == PROCESSED_META_FILENAME.casefold())
    ):
        raise _invalid()


def encode_native_file_reference(reference: NativeFileVersionReference | None) -> JsonValue:
    """编码无路径历史引用。

    Args:
        reference: 已验证引用或显式空值。
    Returns:
        三个字符串组成的对象或空值。
    Raises:
        NativeHistoryError: 引用类型不合法。
    """
    if reference is None:
        return None
    if not isinstance(reference, NativeFileVersionReference):
        raise _invalid()
    return {
        "repository_id": str(reference.repository_id),
        "file_version_id": str(reference.file_version_id),
        "record_sha256": reference.record_sha256,
    }


def decode_native_file_reference(value: JsonValue) -> NativeFileVersionReference | None:
    """严格解码历史引用。

    Args:
        value: 原始 JSON 值。
    Returns:
        原引用或显式空值。
    Raises:
        NativeHistoryError: 键、UUID 或摘要不合法。
    """
    if value is None:
        return None
    if not _is_object(value) or set(value) != _REFERENCE_KEYS:
        raise _invalid()
    repository = value["repository_id"]
    version = value["file_version_id"]
    digest = value["record_sha256"]
    if not isinstance(repository, str) or not isinstance(version, str) or not isinstance(digest, str):
        raise _invalid()
    try:
        repository_id, version_id = UUID(repository), UUID(version)
    except ValueError as exc:
        raise _invalid() from exc
    if str(repository_id) != repository or str(version_id) != version:
        raise _invalid()
    return NativeFileVersionReference(repository_id, version_id, digest)


def _unique_pairs(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    """解析对象并拒绝任何深度的重复键。

    Args:
        pairs: 解析器键值对。
    Returns:
        唯一键字典。
    Raises:
        ValueError: 键重复。
    """
    result: dict[str, JsonValue] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    """拒绝非 JSON 数字常量。

    Args:
        value: 解析器常量。
    Returns:
        不返回。
    Raises:
        ValueError: 始终拒绝。
    """
    raise ValueError("invalid number")


def _finite_float(value: str) -> float:
    """拒绝溢出的 JSON 浮点数。

    Args:
        value: 数字文本。
    Returns:
        有限浮点数。
    Raises:
        ValueError: 数字非有限。
    """
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("invalid number")
    return number


def _parse(raw: bytes) -> dict[str, JsonValue]:
    """严格解析 UTF-8 JSON 对象。

    Args:
        raw: 业务 metadata 原字节。
    Returns:
        闭合 JSON 对象。
    Raises:
        NativeHistoryError: JSON 结构或编码非法。
    """
    try:
        value = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_unique_pairs,
            parse_constant=_reject_constant,
            parse_float=_finite_float,
        )
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise _invalid() from exc
    if not _is_object(value):
        raise _invalid()
    return value


def validate_file_metadata(payload: dict[str, JsonValue], *, location_kind: NativeFileLocationKind) -> None:
    """验证完整清单与显式历史字段。

    Args:
        payload: 已构造或解析的 metadata。
        location_kind: 清单所属位置。
    Returns:
        无。
    Raises:
        NativeHistoryError: 需要迁移或格式不合法。
    """
    try:
        _validate_json_value(payload)
    except RecursionError as error:
        raise _invalid() from error
    files = payload.get("files")
    if not isinstance(files, list):
        raise _invalid()
    processed = location_kind == NativeFileLocationKind.PROCESSED
    names: list[str] = []
    for item in files:
        if processed:
            if not isinstance(item, str):
                raise _invalid()
            name = item
        else:
            if not _is_object(item):
                raise _invalid()
            name = item.get("name")
            uri = item.get("uri")
            if not isinstance(name, str) or not isinstance(uri, str) or not uri.strip():
                raise _invalid()
            validate_file_name(name)
            if "native_history" not in item:
                raise NativeHistoryError(NativeHistoryErrorCode.MIGRATION_REQUIRED)
            decode_native_file_reference(item["native_history"])
        validate_file_name(name, processed=processed)
        if name.casefold() in {existing.casefold() for existing in names}:
            raise _invalid()
        names.append(name)
    if processed:
        if "file_history" not in payload:
            raise NativeHistoryError(NativeHistoryErrorCode.MIGRATION_REQUIRED)
        history = payload["file_history"]
        if not _is_object(history) or set(history) != set(names):
            raise _invalid()
        for value in history.values():
            decode_native_file_reference(value)


def decode_file_metadata(raw: bytes, *, location_kind: NativeFileLocationKind) -> dict[str, JsonValue]:
    """严格读取新格式，禁止读取时自动升级。

    Args:
        raw: metadata 原字节。
        location_kind: 明确位置。
    Returns:
        验证后的原对象。
    Raises:
        NativeHistoryError: 格式非法或必须先迁移。
    """
    payload = _parse(raw)
    validate_file_metadata(payload, location_kind=location_kind)
    return payload


def upgrade_file_metadata(raw: bytes, *, location_kind: NativeFileLocationKind) -> tuple[bytes, bool]:
    """仅在停机迁移中补充缺失的空历史字段。

    Args:
        raw: 原始 metadata 字节。
        location_kind: 明确位置。
    Returns:
        输出字节和是否发生变更。
    Raises:
        NativeHistoryError: 原数据损坏，不允许补空。
    """
    payload = _parse(raw)
    files = payload.get("files")
    if not isinstance(files, list):
        raise _invalid()
    changed = False
    if location_kind == NativeFileLocationKind.PROCESSED:
        if "file_history" not in payload:
            history: dict[str, JsonValue] = {}
            for item in files:
                if not isinstance(item, str):
                    raise _invalid()
                history[item] = None
            payload["file_history"] = history
            changed = True
    else:
        for item in files:
            if not _is_object(item):
                raise _invalid()
            if "native_history" not in item:
                item["native_history"] = None
                changed = True
    validate_file_metadata(payload, location_kind=location_kind)
    if not changed:
        return raw, False
    return json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8"), True
