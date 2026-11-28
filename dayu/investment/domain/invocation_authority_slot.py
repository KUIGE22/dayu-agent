"""Invocation authority slot v1 的严格纯值与 canonical codec owner。"""

from __future__ import annotations

import re
from dataclasses import dataclass
from hashlib import sha256
from uuid import UUID

from dayu.contracts.agent_canonical_json import (
    CanonicalInteger,
    CanonicalRecord,
    CanonicalValue,
    encode_canonical_json,
    parse_canonical_json,
    require_bounded_integer,
    require_record_keys,
)

__all__ = (
    "InvocationAuthoritySlotError",
    "InvocationAuthoritySlotV1",
    "encode_invocation_authority_slot_v1",
    "parse_invocation_authority_slot_v1",
    "invocation_authority_slot_fingerprint_v1",
)

_SCHEMA_VERSION = 1
_MIN_FENCE = 1
_MAX_FENCE = 9_223_372_036_854_775_807
_FIXED_CANONICAL_OVERHEAD_BOUND = 1024
_DOMAIN_ASCII = b"dayu.agent.invocation-authority-slot/v1"
_INVALID_MESSAGE = "INVOCATION_AUTHORITY_SLOT_INVALID"
_HEX32_PATTERN = re.compile(r"[0-9a-f]{32}\Z", re.ASCII)
_HEX64_PATTERN = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
_TEXT_HEX_PATTERN = re.compile(r"(?:[0-9a-f]{2})*\Z", re.ASCII)
_RECORD_KEYS = (
    "correlation_id",
    "job_run_id",
    "original_invocation_attempt_fence",
    "original_invocation_attempt_id",
    "original_invocation_attempt_token_sha256",
    "reserved_host_run_id_utf8_hex",
    "schema_version",
    "tenant_id",
)


class InvocationAuthoritySlotError(ValueError):
    """slot v1 输入不符合唯一固定契约时的脱敏错误。"""

    def __init__(self) -> None:
        """创建固定消息错误，不携带输入或可变错误码。

        Args:
            无。
        Returns:
            无。
        Raises:
            无。
        """
        super().__init__(_INVALID_MESSAGE)


@dataclass(frozen=True, slots=True, kw_only=True)
class InvocationAuthoritySlotV1:
    """PG-boundary slot v1 八字段不可变纯值，不证明数据库来源或运行权限。

    构造时必须显式提供 schema_version、tenant_id、job_run_id、
    correlation_id、reserved_host_run_id、original_invocation_attempt_id、
    original_invocation_attempt_fence 与
    original_invocation_attempt_token_sha256，均无默认值。
    """

    schema_version: int
    tenant_id: UUID
    job_run_id: UUID
    correlation_id: UUID
    reserved_host_run_id: str
    original_invocation_attempt_id: UUID
    original_invocation_attempt_fence: int
    original_invocation_attempt_token_sha256: str

    def __post_init__(self) -> None:
        """验证八个字段的精确类型、取值边界及文本可编码性。

        Args:
            无。
        Returns:
            无。
        Raises:
            InvocationAuthoritySlotError: 任一字段类型或值不符合 slot v1。
        """
        try:
            _slot_record(self)
        except (TypeError, ValueError, UnicodeError, OverflowError):
            raise InvocationAuthoritySlotError() from None


def _require_exact_uuid(value: UUID) -> str:
    """校验精确 UUID 类型并返回其 32 位小写十六进制形式。

    Args:
        value: 需要投影的 UUID 字段。
    Returns:
        UUID 原始 16 字节的小写十六进制字符串。
    Raises:
        ValueError: 输入不是精确 UUID 类型。
    """
    if type(value) is not UUID:
        raise ValueError(_INVALID_MESSAGE)
    return value.hex


def _native_integer(value: int, *, minimum: int, maximum: int) -> CanonicalInteger:
    """校验精确整数边界并构造 C0 canonical integer 节点。

    Args:
        value: 原生整数。
        minimum: 最小允许值。
        maximum: 最大允许值。
    Returns:
        已规范化的 C0 整数节点。
    Raises:
        ValueError: 类型或闭区间不符合要求。
    """
    if type(value) is not int or value < minimum or value > maximum:
        raise ValueError(_INVALID_MESSAGE)
    return CanonicalInteger(str(value))


def _require_digest(value: str) -> str:
    """校验已持久化 digest 的精确 lowerhex64 形状。

    Args:
        value: digest 字符串。
    Returns:
        原字符串。
    Raises:
        ValueError: 输入不是精确字符串或形状不匹配。
    """
    if type(value) is not str or _HEX64_PATTERN.fullmatch(value) is None:
        raise ValueError(_INVALID_MESSAGE)
    return value


def _text_to_hex(value: str) -> str:
    """将 reserved run 原样严格 UTF-8 编码为小写十六进制。

    Args:
        value: 原始 reserved host run 文本。
    Returns:
        原始 UTF-8 字节的小写十六进制。
    Raises:
        ValueError: 类型错误或文本包含 NUL。
        UnicodeError: 文本含不可编码的代理码位。
    """
    if type(value) is not str or "\x00" in value:
        raise ValueError(_INVALID_MESSAGE)
    return value.encode("utf-8", errors="strict").hex()


def _read_string(value: CanonicalValue) -> str:
    """从 C0 节点读取精确字符串。

    Args:
        value: 待读取节点。
    Returns:
        节点字符串值。
    Raises:
        ValueError: 节点不是精确字符串。
    """
    if type(value) is not str:
        raise ValueError(_INVALID_MESSAGE)
    return value


def _read_uuid(value: CanonicalValue) -> UUID:
    """读取严格 lowerhex32 UUID 字段，不施加版本或 variant 限制。

    Args:
        value: canonical JSON 字段节点。
    Returns:
        从原始 16 字节创建的 UUID。
    Raises:
        ValueError: 字段类型或 lowerhex32 形状不合法。
    """
    text = _read_string(value)
    if _HEX32_PATTERN.fullmatch(text) is None:
        raise ValueError(_INVALID_MESSAGE)
    return UUID(hex=text)


def _read_text(value: CanonicalValue) -> str:
    """将严格 lowerhex UTF-8 TEXT 字段无损还原为原文本。

    Args:
        value: canonical JSON 字段节点。
    Returns:
        保持原 Unicode 码点序列的文本。
    Raises:
        ValueError: 十六进制形状错误或解码结果含 NUL。
        UnicodeError: 字节不是严格 UTF-8。
    """
    text = _read_string(value)
    if _TEXT_HEX_PATTERN.fullmatch(text) is None:
        raise ValueError(_INVALID_MESSAGE)
    decoded = bytes.fromhex(text).decode("utf-8", errors="strict")
    if "\x00" in decoded:
        raise ValueError(_INVALID_MESSAGE)
    return decoded


def _slot_record(value: InvocationAuthoritySlotV1) -> CanonicalRecord:
    """验证 slot 值并投影为固定八键、UTF-8 排序的 C0 record。

    Args:
        value: slot v1 原生值。
    Returns:
        八键闭合 canonical record。
    Raises:
        TypeError: 顶层输入不是精确 slot v1 类型。
        ValueError: 字段类型、范围或表示不符合契约。
        UnicodeError: reserved run 不能严格 UTF-8 编码。
    """
    if type(value) is not InvocationAuthoritySlotV1:
        raise TypeError(_INVALID_MESSAGE)
    schema_version = _native_integer(value.schema_version, minimum=_SCHEMA_VERSION, maximum=_SCHEMA_VERSION)
    fence = _native_integer(value.original_invocation_attempt_fence, minimum=_MIN_FENCE, maximum=_MAX_FENCE)
    entries: tuple[tuple[str, CanonicalValue], ...] = (
        ("correlation_id", _require_exact_uuid(value.correlation_id)),
        ("job_run_id", _require_exact_uuid(value.job_run_id)),
        ("original_invocation_attempt_fence", fence),
        ("original_invocation_attempt_id", _require_exact_uuid(value.original_invocation_attempt_id)),
        ("original_invocation_attempt_token_sha256", _require_digest(value.original_invocation_attempt_token_sha256)),
        ("reserved_host_run_id_utf8_hex", _text_to_hex(value.reserved_host_run_id)),
        ("schema_version", schema_version),
        ("tenant_id", _require_exact_uuid(value.tenant_id)),
    )
    return CanonicalRecord(entries)


def encode_invocation_authority_slot_v1(value: InvocationAuthoritySlotV1) -> bytes:
    """编码 slot v1 为唯一规范 C0 JSON UTF-8 字节。

    Args:
        value: 需要编码的 slot v1 值。
    Returns:
        固定八键 canonical JSON 字节。
    Raises:
        InvocationAuthoritySlotError: 输入类型或任一字段无效。
    """
    try:
        record = _slot_record(value)
        max_bytes = _FIXED_CANONICAL_OVERHEAD_BOUND + len(value.reserved_host_run_id.encode("utf-8")) * 2
        return encode_canonical_json(record, max_bytes=max_bytes)
    except (TypeError, ValueError, UnicodeError, OverflowError):
        raise InvocationAuthoritySlotError() from None


def parse_invocation_authority_slot_v1(raw: bytes) -> InvocationAuthoritySlotV1:
    """解析 canonical slot v1 字节并验证闭合字段与逐字节规范性。

    Args:
        raw: 待解析的完整 canonical UTF-8 wire bytes。
    Returns:
        经过八字段验证的不可变 slot v1 值。
    Raises:
        InvocationAuthoritySlotError: 输入类型、JSON 语法、字段或规范性无效。
    """
    try:
        if type(raw) is not bytes or not raw:
            raise ValueError(_INVALID_MESSAGE)
        parsed = parse_canonical_json(raw, max_bytes=len(raw))
        record = require_record_keys(parsed, _RECORD_KEYS)
        fields = {key: item for key, item in record.entries}
        schema_version = require_bounded_integer(
            fields["schema_version"], minimum=_SCHEMA_VERSION, maximum=_SCHEMA_VERSION
        )
        fence = require_bounded_integer(
            fields["original_invocation_attempt_fence"], minimum=_MIN_FENCE, maximum=_MAX_FENCE
        )
        value = InvocationAuthoritySlotV1(
            schema_version=schema_version,
            tenant_id=_read_uuid(fields["tenant_id"]),
            job_run_id=_read_uuid(fields["job_run_id"]),
            correlation_id=_read_uuid(fields["correlation_id"]),
            reserved_host_run_id=_read_text(fields["reserved_host_run_id_utf8_hex"]),
            original_invocation_attempt_id=_read_uuid(fields["original_invocation_attempt_id"]),
            original_invocation_attempt_fence=fence,
            original_invocation_attempt_token_sha256=_require_digest(
                _read_string(fields["original_invocation_attempt_token_sha256"])
            ),
        )
        if encode_invocation_authority_slot_v1(value) != raw:
            raise ValueError(_INVALID_MESSAGE)
        return value
    except (TypeError, ValueError, UnicodeError, OverflowError, KeyError):
        raise InvocationAuthoritySlotError() from None


def invocation_authority_slot_fingerprint_v1(value: InvocationAuthoritySlotV1) -> str:
    """计算 slot v1 的 domain-separated SHA-256 lowerhex64 指纹。

    Args:
        value: 需要计算指纹的 slot v1 值。
    Returns:
        对 domain、单个 NUL 与 canonical bytes 计算的 SHA-256。
    Raises:
        InvocationAuthoritySlotError: 输入类型或任一字段无效。
    """
    canonical = encode_invocation_authority_slot_v1(value)
    return sha256(_DOMAIN_ASCII + b"\x00" + canonical).hexdigest()
