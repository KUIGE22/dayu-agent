"""Fins 原生文件历史的纯值模型、严格编码与物理读取预算。"""

from __future__ import annotations

import hashlib
import json
import math
import re
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from types import MappingProxyType
from typing import TypeGuard
from urllib.parse import urlsplit
from uuid import UUID

from dayu.fins.domain.evidence_locator import JsonValue
from dayu.fins.ticker_normalization import try_normalize_ticker

_MAX_I64 = (1 << 63) - 1
_MAX_RECORD_BYTES = 65536
_LOWER_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_BATCH_ID = re.compile(r"^[0-9a-f]{32}$")
_TICKER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.\-]*$")
_DOCUMENT_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-]*$")
_IPV4_SHAPE = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")
_RECORD_SCHEMA = "dayu.fins.native-file-version"
_POLICY_SCHEMA = "dayu.fins.native-history-policy"
_RECORD_DOMAIN = b"dayu.fins.native-file-version.record.v1\0"
_POLICY_DOMAIN = b"dayu.fins.native-file-version.policy.v1\0"
_POLICY_KEYS = frozenset(
    {
        "schema",
        "version",
        "repository_id",
        "store_id",
        "policy_id",
        "endpoint_url",
        "region",
        "bucket",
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
_RECORD_KEYS = frozenset(
    {
        "schema",
        "version",
        "repository_id",
        "store_id",
        "policy_id",
        "policy_sha256",
        "file_version_id",
        "operation_id",
        "final_key",
        "staging_key",
        "staging_version_id",
        "final_version_id",
        "raw_sha256",
        "byte_length",
        "content_type",
        "recorded_at",
        "retain_until",
        "retention_mode",
    }
)
_TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"


class NativeHistoryErrorCode(str, Enum):
    """原生历史接口闭合的稳定错误代码。"""

    MIGRATION_REQUIRED = "MIGRATION_REQUIRED"
    NOT_PUBLISHED = "NOT_PUBLISHED"
    CAPACITY = "CAPACITY"
    NOT_FOUND = "NOT_FOUND"
    INVALID_RECORD = "INVALID_RECORD"
    CONFLICT = "CONFLICT"
    RETENTION_UNAVAILABLE = "RETENTION_UNAVAILABLE"
    OUTCOME_UNKNOWN = "OUTCOME_UNKNOWN"
    CLEANUP_INCOMPLETE = "CLEANUP_INCOMPLETE"


class NativeHistoryError(OSError):
    """携带固定安全消息与闭合代码的原生历史错误。"""

    def __init__(self, code: NativeHistoryErrorCode) -> None:
        """创建原生历史错误。

        Args:
            code: 固定错误枚举。

        Returns:
            无。

        Raises:
            TypeError: ``code`` 不是原生历史错误枚举时抛出。
        """

        if not isinstance(code, NativeHistoryErrorCode):
            raise TypeError("code 必须是 NativeHistoryErrorCode")
        self._code = code
        super().__init__(f"native_history:{code.value}")

    @property
    def code(self) -> NativeHistoryErrorCode:
        """返回稳定错误代码。

        Args:
            无。

        Returns:
            闭合错误枚举。

        Raises:
            无。
        """

        return self._code


class NativeHistoryConflict(NativeHistoryError):
    """表示同一原生历史身份已绑定到不同内容。"""

    def __init__(self) -> None:
        """创建固定 CONFLICT 错误。

        Args:
            无。

        Returns:
            无。

        Raises:
            无。
        """

        super().__init__(NativeHistoryErrorCode.CONFLICT)


def _invalid() -> NativeHistoryError:
    """构造无候选数据回显的记录错误。

    Args:
        无。

    Returns:
        INVALID_RECORD错误。

    Raises:
        无。
    """

    return NativeHistoryError(NativeHistoryErrorCode.INVALID_RECORD)


def _exact_int(value: int) -> bool:
    """判断值是否为非 bool 的精确整数。

    Args:
        value: 待检查值。

    Returns:
        是否是精确int。

    Raises:
        无。
    """

    return type(value) is int


def _positive_i64(value: int) -> bool:
    """判断值是否为正 I64。

    Args:
        value: 待检查值。

    Returns:
        是否在正I64范围内。

    Raises:
        无。
    """

    return _exact_int(value) and 1 <= value <= _MAX_I64


def _valid_uuid(value: UUID) -> bool:
    """判断 UUID 非空且其文本为 canonical 小写形式。

    Args:
        value: UUID值。

    Returns:
        是否为非nil UUID。

    Raises:
        无。
    """

    return isinstance(value, UUID) and value.int != 0 and str(UUID(str(value))) == str(value)


def _valid_sha(value: str) -> bool:
    """判断 SHA-256 为小写 64 位十六进制。

    Args:
        value: 摘要字符串。

    Returns:
        是否匹配小写64位格式。

    Raises:
        无。
    """

    return isinstance(value, str) and _LOWER_SHA256.fullmatch(value) is not None


def _parse_timestamp(value: str) -> datetime:
    """解析唯一允许的 UTC microsecond 时间戳。

    Args:
        value: 固定时间戳字符串。

    Returns:
        UTC时区datetime。

    Raises:
        NativeHistoryError: 时间戳格式非法时抛出。
    """

    try:
        parsed = datetime.strptime(value, _TIMESTAMP_FORMAT).replace(tzinfo=timezone.utc)
    except (TypeError, ValueError) as exc:
        raise _invalid() from exc
    if parsed.strftime(_TIMESTAMP_FORMAT) != value:
        raise _invalid()
    return parsed


def _format_timestamp(value: datetime) -> str:
    """把带时区时间转换为固定 UTC 字符串。

    Args:
        value: 有时区datetime。

    Returns:
        固定六位microsecond的UTC文本。

    Raises:
        NativeHistoryError: 时间无时区或转换越界时抛出。
    """

    if not isinstance(value, datetime) or value.tzinfo is None:
        raise _invalid()
    try:
        return value.astimezone(timezone.utc).strftime(_TIMESTAMP_FORMAT)
    except (OverflowError, ValueError) as exc:
        raise _invalid() from exc


def has_bounded_json_depth(text: str, max_depth: int = 2) -> bool:
    """在JSON解析前词法检查容器嵌套深度。

    Args:
        text: 待扫描的JSON文本。
        max_depth: 允许的最大对象/数组嵌套层数。

    Returns:
        文本字符串有效且容器嵌套未超限时返回True；发现超限或不平衡容器时返回False。

    Raises:
        无。
    """

    depth = 0
    in_string = False
    escaped = False
    for character in text:
        if in_string:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
            continue
        if character == '"':
            in_string = True
        elif character in "[{":
            depth += 1
            if depth > max_depth:
                return False
        elif character in "]}":
            depth -= 1
            if depth < 0:
                return False
    return depth == 0 and not in_string and not escaped


def _check_key(
    final_key: str,
    staging_key: str,
    raw_sha256: str,
    target_id: UUID | None = None,
    operation_id: str | None = None,
) -> None:
    """校验最终键布局和本操作暂存键绑定。

    Args:
        final_key: Fins final对象键。
        staging_key: 原生暂存对象键。
        raw_sha256: 原始字节摘要。
        target_id: 可选的target UUID。
        operation_id: 可选的批次token。

    Returns:
        无。

    Raises:
        NativeHistoryError: final或staging键不符合闭合布局时抛出。
    """

    if not isinstance(final_key, str):
        raise _invalid()
    try:
        if len(final_key.encode("utf-8")) > 1024:
            raise _invalid()
    except UnicodeEncodeError as exc:
        raise _invalid() from exc
    parts = final_key.split("/")
    if len(parts) == 4:
        ticker, category, document_id, filename = parts
        if category not in {"filings", "materials", "processed"}:
            raise _invalid()
    elif len(parts) == 5:
        ticker, category, rejection_dir, document_id, filename = parts
        if (category, rejection_dir) != ("filings", ".rejections"):
            raise _invalid()
    else:
        raise _invalid()
    if _TICKER.fullmatch(ticker) is None or _DOCUMENT_ID.fullmatch(document_id) is None:
        raise _invalid()
    normalized_ticker = try_normalize_ticker(ticker)
    if normalized_ticker is None or normalized_ticker.canonical != ticker:
        raise _invalid()
    if not filename or filename != filename.strip() or filename in {".", ".."} or any(c in filename for c in "/\\"):
        raise _invalid()
    if any(not segment or segment in {".", ".."} for segment in parts):
        raise _invalid()
    staging_parts = staging_key.split("/") if isinstance(staging_key, str) else []
    if len(staging_parts) != 5 or staging_parts[:2] != [".dayu-staging", "native"]:
        raise _invalid()
    if operation_id is None:
        if _BATCH_ID.fullmatch(staging_parts[2]) is None:
            raise _invalid()
    elif staging_parts[2] != operation_id:
        raise _invalid()
    try:
        parsed_target_id = UUID(staging_parts[3])
    except ValueError as exc:
        raise _invalid() from exc
    if parsed_target_id.int == 0 or str(parsed_target_id) != staging_parts[3]:
        raise _invalid()
    if (target_id is not None and parsed_target_id != target_id) or staging_parts[4] != raw_sha256:
        raise _invalid()


@dataclass(frozen=True, slots=True)
class NativeFileVersionReference:
    """无路径的历史文件版本定位值，不构成授权能力。

    Args:
        repository_id: 所属仓储 UUID。
        file_version_id: 文件版本 UUID。
        record_sha256: 规范记录的 SHA-256。
    """

    repository_id: UUID
    file_version_id: UUID
    record_sha256: str

    def __post_init__(self) -> None:
        """验证引用身份字段。

        Args:
            无。

        Returns:
            无。

        Raises:
            NativeHistoryError: UUID 或摘要不合法时抛出。
        """

        if not _valid_uuid(self.repository_id) or not _valid_uuid(self.file_version_id):
            raise _invalid()
        if not _valid_sha(self.record_sha256):
            raise _invalid()


@dataclass(frozen=True, slots=True)
class NativeReadLimits:
    """物理原生读取的必填上限。

    Args:
        max_object_bytes: 单对象字节上限。
        max_native_read_reservation_bytes: 预算总保留字节上限。
        max_backend_attempts: 后端读取次数上限。
        max_read_chunk_bytes: 单次读取块上限。
    """

    max_object_bytes: int
    max_native_read_reservation_bytes: int
    max_backend_attempts: int
    max_read_chunk_bytes: int

    def __post_init__(self) -> None:
        """验证四项正 I64 上限。

        Args:
            无。

        Returns:
            无。

        Raises:
            NativeHistoryError: 任一上限不是正 I64 时抛出。
        """

        if not all(_positive_i64(v) for v in self.as_tuple()):
            raise _invalid()

    def as_tuple(self) -> tuple[int, int, int, int]:
        """返回按schema顺序排列的读取上限。

        Args:
            无。

        Returns:
            四项上限元组。

        Raises:
            无。
        """

        return (
            self.max_object_bytes,
            self.max_native_read_reservation_bytes,
            self.max_backend_attempts,
            self.max_read_chunk_bytes,
        )


@dataclass(frozen=True, slots=True)
class NativeReadReservation:
    """由一个预算实例发行的一次性读取预留。

    Args:
        ordinal: 从一开始连续编号的预留序号。
        reserved_bytes: 按 EOF probe 预留的字节数。
        byte_length: 声明对象长度。
    """

    ordinal: int
    reserved_bytes: int
    byte_length: int


class NativeReadBudget:
    """线程安全、不可退款的单批物理读取预算。"""

    def __init__(self, limits: NativeReadLimits) -> None:
        """创建空预算。

        Args:
            limits: 不可变物理读取上限。

        Returns:
            无。

        Raises:
            TypeError: limits 不是 NativeReadLimits 时抛出。
        """

        if not isinstance(limits, NativeReadLimits):
            raise TypeError("limits 必须是 NativeReadLimits")
        self._limits = limits
        self._lock = threading.Lock()
        self._issued: dict[int, tuple[NativeReadReservation, bool, int]] = {}
        self._reserved_bytes = 0

    @property
    def limits(self) -> NativeReadLimits:
        """返回预算上限。

        Args:
            无。

        Returns:
            不可变上限值。

        Raises:
            无。
        """

        return self._limits

    @property
    def reserved_bytes(self) -> int:
        """返回累计预留字节数。

        Args:
            无。

        Returns:
            已预留总字节数。

        Raises:
            无。
        """

        with self._lock:
            return self._reserved_bytes

    @property
    def attempts(self) -> int:
        """返回已发行预留次数。

        Args:
            无。

        Returns:
            预留次数。

        Raises:
            无。
        """

        with self._lock:
            return len(self._issued)

    def reserve(self, byte_length: int) -> NativeReadReservation:
        """预留声明长度加一字节 EOF probe。

        Args:
            byte_length: 声明对象长度。

        Returns:
            预算发行的一次性预留。

        Raises:
            NativeHistoryError: 长度、总字节或读取次数超限时抛出。
        """

        if not _exact_int(byte_length) or byte_length < 0 or byte_length > self._limits.max_object_bytes:
            raise NativeHistoryError(NativeHistoryErrorCode.CAPACITY)
        if byte_length >= _MAX_I64:
            raise NativeHistoryError(NativeHistoryErrorCode.CAPACITY)
        amount = byte_length + 1
        with self._lock:
            if len(self._issued) >= self._limits.max_backend_attempts:
                raise NativeHistoryError(NativeHistoryErrorCode.CAPACITY)
            if self._reserved_bytes > self._limits.max_native_read_reservation_bytes - amount:
                raise NativeHistoryError(NativeHistoryErrorCode.CAPACITY)
            ordinal = len(self._issued) + 1
            reservation = NativeReadReservation(ordinal, amount, byte_length)
            self._issued[ordinal] = (reservation, False, 0)
            self._reserved_bytes += amount
            return reservation

    def start(self, reservation: NativeReadReservation) -> None:
        """标记本预算发行的预留开始一次后端读取。

        Args:
            reservation: 本预算直接发行的预留对象。

        Returns:
            无。

        Raises:
            NativeHistoryError: 预留不属于本预算或已开始时抛出。
        """

        with self._lock:
            state = self._issued.get(reservation.ordinal)
            if state is None or state[0] is not reservation or state[1]:
                raise _invalid()
            self._issued[reservation.ordinal] = (reservation, True, state[2])

    def observe(self, reservation: NativeReadReservation, byte_count: int) -> None:
        """累计本次读取的实际返回字节数。

        Args:
            reservation: 已由本预算开始的预留。
            byte_count: 本次body读取返回的精确字节数。

        Returns:
            无。

        Raises:
            NativeHistoryError: 预留状态、字节数或预算上限不合法时抛出。
        """

        if not _exact_int(byte_count) or byte_count < 0:
            raise _invalid()
        with self._lock:
            state = self._issued.get(reservation.ordinal)
            if state is None or state[0] is not reservation or not state[1]:
                raise _invalid()
            actual = state[2] + byte_count
            if actual > reservation.reserved_bytes:
                raise NativeHistoryError(NativeHistoryErrorCode.CAPACITY)
            self._issued[reservation.ordinal] = (reservation, True, actual)


@dataclass(frozen=True, slots=True)
class NativeHistoryPolicy:
    """部署级原生历史策略，不含凭据。

    Args:
        repository_id: 仓储身份。
        store_id: 物理存储身份。
        policy_id: 不可变策略版本身份。
        endpoint_url: 已验证的S3兼容端点。
        region: 区域标识。
        bucket: 桶名。
        retention_seconds: COMPLIANCE保留秒数。
        connect_timeout_seconds: 连接超时。
        read_timeout_seconds: 读取超时。
        max_operation_targets: 批次发布与删除目标上限。
        max_metadata_files: manifest文件数上限。
        max_metadata_bytes: manifest总字节上限。
        read_limits: 物理读取上限。
    """

    repository_id: UUID
    store_id: UUID
    policy_id: UUID
    endpoint_url: str
    region: str
    bucket: str
    retention_seconds: int
    connect_timeout_seconds: float
    read_timeout_seconds: float
    max_operation_targets: int
    max_metadata_files: int
    max_metadata_bytes: int
    read_limits: NativeReadLimits

    def __post_init__(self) -> None:
        """校验策略身份、S3定位及有界算术。

        Args:
            无。

        Returns:
            无。

        Raises:
            NativeHistoryError: 策略字段不合法或容量算术溢出时抛出。
        """

        if not all(_valid_uuid(v) for v in (self.repository_id, self.store_id, self.policy_id)):
            raise _invalid()
        if not _valid_s3_identity(self.endpoint_url, self.region, self.bucket):
            raise _invalid()
        if not _positive_i64(self.retention_seconds):
            raise _invalid()
        for value in (self.connect_timeout_seconds, self.read_timeout_seconds):
            if type(value) not in {int, float} or not math.isfinite(value) or value <= 0:
                raise _invalid()
        if not all(
            _positive_i64(v) for v in (self.max_operation_targets, self.max_metadata_files, self.max_metadata_bytes)
        ):
            raise _invalid()
        if not isinstance(self.read_limits, NativeReadLimits):
            raise _invalid()
        if self.max_operation_targets > self.read_limits.max_backend_attempts:
            raise _invalid()
        # 每项逐一检查，避免完整journal上限表达式超出I64。
        terms = (
            65536,
            self.max_operation_targets * 262144,
            self.read_limits.max_backend_attempts * 1024,
            self.max_metadata_files * 32768,
        )
        total = 0
        for term in terms:
            if term > _MAX_I64 or total > _MAX_I64 - term:
                raise NativeHistoryError(NativeHistoryErrorCode.CAPACITY)
            total += term
        if self.retention_seconds > 315537897599:
            raise _invalid()


def _valid_s3_identity(endpoint: str, region: str, bucket: str) -> bool:
    """验证不含用户信息的S3端点和基本区域/桶格式。

    Args:
        endpoint: S3兼容端点。
        region: 区域名称。
        bucket: bucket名称。

    Returns:
        三项是否满足既有S3设置形态。

    Raises:
        无。
    """

    if not all(isinstance(v, str) and v.strip() for v in (endpoint, region, bucket)):
        return False
    try:
        parsed = urlsplit(endpoint)
    except ValueError:
        return False
    if parsed.scheme == "https":
        valid_scheme = True
    elif parsed.scheme == "http":
        valid_scheme = parsed.hostname in {"127.0.0.1", "localhost", "::1"}
    else:
        valid_scheme = False
    return (
        valid_scheme
        and bool(parsed.hostname)
        and parsed.username is None
        and parsed.password is None
        and parsed.query == ""
        and parsed.fragment == ""
        and parsed.path in {"", "/"}
        and re.fullmatch(r"[a-z0-9-]+", region) is not None
        and re.fullmatch(r"[a-z0-9][a-z0-9.\-]{1,61}[a-z0-9]", bucket) is not None
        and ".." not in bucket
        and _IPV4_SHAPE.fullmatch(bucket) is None
    )


@dataclass(frozen=True, slots=True)
class NativeFileVersionRecordV1:
    """绑定原始字节摘要与确切S3对象版本的不可变记录。

    Args:
        repository_id: 仓储 UUID。
        store_id: 存储 UUID。
        policy_id: 策略 UUID。
        policy_sha256: 规范策略摘要。
        file_version_id: 文件版本 UUID。
        operation_id: 现有批次token的32位小写hex。
        final_key: 规范最终对象键。
        staging_key: 本操作暂存键。
        staging_version_id: 暂存对象版本号。
        final_version_id: 最终对象版本号。
        raw_sha256: 原始内容摘要。
        byte_length: 原始内容长度。
        content_type: 内容类型或空值。
        recorded_at: UTC记录时间。
        retain_until: UTC保留截止时间。
    """

    repository_id: UUID
    store_id: UUID
    policy_id: UUID
    policy_sha256: str
    file_version_id: UUID
    operation_id: str
    final_key: str
    staging_key: str
    staging_version_id: str
    final_version_id: str
    raw_sha256: str
    byte_length: int
    content_type: str | None
    recorded_at: datetime
    retain_until: datetime

    def __post_init__(self) -> None:
        """验证记录字段和版本绑定。

        Args:
            无。

        Returns:
            无。

        Raises:
            NativeHistoryError: 任一字段不符合版本记录格式时抛出。
        """

        if not all(_valid_uuid(v) for v in (self.repository_id, self.store_id, self.policy_id, self.file_version_id)):
            raise _invalid()
        if not _valid_sha(self.policy_sha256) or not _valid_sha(self.raw_sha256):
            raise _invalid()
        if not isinstance(self.operation_id, str) or _BATCH_ID.fullmatch(self.operation_id) is None:
            raise _invalid()
        if not _valid_version_id(self.staging_version_id) or not _valid_version_id(self.final_version_id):
            raise _invalid()
        if not _exact_int(self.byte_length) or not 0 <= self.byte_length < _MAX_I64:
            raise _invalid()
        _check_key(self.final_key, self.staging_key, self.raw_sha256, operation_id=self.operation_id)
        if self.content_type is not None:
            if not isinstance(self.content_type, str):
                raise _invalid()
            try:
                if not self.content_type or len(self.content_type.encode("utf-8")) > 1024:
                    raise _invalid()
            except UnicodeEncodeError as exc:
                raise _invalid() from exc
        recorded = _parse_timestamp(_format_timestamp(self.recorded_at))
        retain = _parse_timestamp(_format_timestamp(self.retain_until))
        if retain < recorded or retain.microsecond != 0:
            raise _invalid()


def _valid_version_id(value: str) -> bool:
    """校验不作解释的非空S3版本标识。

    Args:
        value: S3原始版本字符串。

    Returns:
        是否为有效opaque UTF-8版本值。

    Raises:
        无。
    """

    if not isinstance(value, str) or not value or value == "null":
        return False
    try:
        return len(value.encode("utf-8")) <= 1024
    except UnicodeEncodeError:
        return False


class NativeFileLocationKind(str, Enum):
    """Fins 原始文件最终键的三种既有位置。"""

    SOURCE = "SOURCE"
    PROCESSED = "PROCESSED"
    REJECTED = "REJECTED"


@dataclass(frozen=True, slots=True)
class StagedNativeObject:
    """S3 PUT 成功后实际返回的暂存对象身份。"""

    staging_key: str
    version_id: str
    raw_sha256: str
    byte_length: int

    def __post_init__(self) -> None:
        """验证PUT返回值对应有效暂存对象。

        Args:
            无。

        Returns:
            无。

        Raises:
            NativeHistoryError: 键、VersionId、摘要或长度无效时抛出。
        """

        if not isinstance(self.staging_key, str) or not _valid_version_id(self.version_id):
            raise _invalid()
        if not _valid_sha(self.raw_sha256) or not _exact_int(self.byte_length) or not 0 <= self.byte_length < _MAX_I64:
            raise _invalid()


@dataclass(frozen=True, slots=True)
class CopiedNativeObject:
    """S3 COPY 成功后实际返回的最终对象身份。"""

    final_key: str
    version_id: str
    copy_source_version_id: str

    def __post_init__(self) -> None:
        """验证COPY返回版本身份。

        Args:
            无。

        Returns:
            无。

        Raises:
            NativeHistoryError: 键或源/目标VersionId无效时抛出。
        """

        if not isinstance(self.final_key, str):
            raise _invalid()
        if not _valid_version_id(self.version_id) or not _valid_version_id(self.copy_source_version_id):
            raise _invalid()


@dataclass(frozen=True, slots=True)
class NativeVersionReadSpec:
    """精确原生版本读取请求，不包含路径解析或授权能力。

    Args:
        final_key: 最终对象键。
        final_version_id: 精确S3版本号。
        raw_sha256: 预期原始字节SHA-256。
        byte_length: 预期原始长度。
        retain_until: 记录的COMPLIANCE保留截止时刻。
    """

    final_key: str
    final_version_id: str
    raw_sha256: str
    byte_length: int
    retain_until: datetime

    def __post_init__(self) -> None:
        """验证精确版本读取spec的无歧义字段。

        Args:
            无。

        Returns:
            无。

        Raises:
            NativeHistoryError: key、version、摘要、长度或时间非法时抛出。
        """

        _validate_final_key(self.final_key)
        if not _valid_version_id(self.final_version_id) or not _valid_sha(self.raw_sha256):
            raise _invalid()
        if not _exact_int(self.byte_length) or not 0 <= self.byte_length < _MAX_I64:
            raise _invalid()
        _format_timestamp(self.retain_until)


class NativeTargetState(str, Enum):
    """单个发布目标的闭合持久状态。"""

    PREPARED = "PREPARED"
    PUT_DISPATCHED = "PUT_DISPATCHED"
    STAGED = "STAGED"
    COPY_DISPATCHED = "COPY_DISPATCHED"
    COPIED = "COPIED"
    READ_VERIFIED = "READ_VERIFIED"
    RECORD_DURABLE = "RECORD_DURABLE"


class NativeOperationState(str, Enum):
    """原生批次journal的闭合终态/活动态。"""

    OPEN = "OPEN"
    ABORTED = "ABORTED"
    METADATA_COMMITTED = "METADATA_COMMITTED"
    CLEANUP_PENDING = "CLEANUP_PENDING"
    DONE = "DONE"
    HALTED = "HALTED"


class NativeReadOutcome(str, Enum):
    """已持久读取预留的闭合结果状态。"""

    RESERVED = "RESERVED"
    COMPLETE = "COMPLETE"
    FAILED = "FAILED"


@dataclass(frozen=True, slots=True)
class NativePublishIntent:
    """单个S3发布目标的完整、不可变意图快照。"""

    target_id: UUID
    file_version_id: UUID
    final_key: str
    staging_key: str
    raw_sha256: str
    byte_length: int
    content_type: str | None
    metadata: Mapping[str, str]
    recorded_at: datetime
    retain_until: datetime
    location_kind: NativeFileLocationKind
    target_state: NativeTargetState = NativeTargetState.PREPARED
    staging_version_id: str | None = None
    final_version_id: str | None = None
    record_candidate: NativeFileVersionRecordV1 | None = None
    failure_code: NativeHistoryErrorCode | None = None

    def __post_init__(self) -> None:
        """验证意图快照的本地字段与reserved metadata界限。

        Args:
            无。

        Returns:
            无。

        Raises:
            NativeHistoryError: 意图字段或扩展metadata非法时抛出。
        """

        if not _valid_uuid(self.target_id) or not _valid_uuid(self.file_version_id) or not _valid_sha(self.raw_sha256):
            raise _invalid()
        if not _exact_int(self.byte_length) or not 0 <= self.byte_length < _MAX_I64:
            raise _invalid()
        if not isinstance(self.location_kind, NativeFileLocationKind) or not isinstance(
            self.target_state, NativeTargetState
        ):
            raise _invalid()
        _validate_key_kind(self.final_key, self.location_kind)
        if self.failure_code is not None and not isinstance(self.failure_code, NativeHistoryErrorCode):
            raise _invalid()
        if not isinstance(self.metadata, Mapping):
            raise _invalid()
        if len(self.metadata) > 256:
            raise _invalid()
        if any(not isinstance(k, str) or not k or not isinstance(v, str) for k, v in self.metadata.items()):
            raise _invalid()
        try:
            metadata_bytes = sum(
                len(key.encode("utf-8")) + len(value.encode("utf-8")) for key, value in self.metadata.items()
            )
        except UnicodeEncodeError as exc:
            raise _invalid() from exc
        if metadata_bytes > 2048:
            raise _invalid()
        if any(key.lower() == "dayu-sha256" or key.lower().startswith("dayu-native-") for key in self.metadata):
            raise _invalid()
        if not _valid_utc_timestamp(self.recorded_at) or not _valid_utc_timestamp(self.retain_until):
            raise _invalid()
        if self.retain_until < self.recorded_at or self.retain_until.microsecond != 0:
            raise _invalid()
        if self.content_type is not None:
            if not isinstance(self.content_type, str):
                raise _invalid()
            try:
                if not self.content_type or len(self.content_type.encode("utf-8")) > 1024:
                    raise _invalid()
            except UnicodeEncodeError as exc:
                raise _invalid() from exc
        _check_key(self.final_key, self.staging_key, self.raw_sha256, self.target_id)
        for version in (self.staging_version_id, self.final_version_id):
            if version is not None and not _valid_version_id(version):
                raise _invalid()
        _validate_target_progress(self)
        object.__setattr__(self, "metadata", MappingProxyType(dict(self.metadata)))


def _validate_target_progress(intent: NativePublishIntent) -> None:
    """验证target状态要求的VersionId与candidate闭合关系。

    Args:
        intent: 发布目标意图。

    Returns:
        无。

    Raises:
        NativeHistoryError: target状态和已捕获结果不一致时抛出。
    """

    has_stage = intent.staging_version_id is not None
    has_final = intent.final_version_id is not None
    has_candidate = intent.record_candidate is not None
    valid = {
        NativeTargetState.PREPARED: (False, False, False),
        NativeTargetState.PUT_DISPATCHED: (False, False, False),
        NativeTargetState.STAGED: (True, False, False),
        NativeTargetState.COPY_DISPATCHED: (True, False, False),
        NativeTargetState.COPIED: (True, True, False),
        NativeTargetState.READ_VERIFIED: (True, True, True),
        NativeTargetState.RECORD_DURABLE: (True, True, True),
    }
    if (has_stage, has_final, has_candidate) != valid[intent.target_state]:
        raise _invalid()
    if intent.record_candidate is not None:
        record = intent.record_candidate
        if (
            record.file_version_id != intent.file_version_id
            or record.final_key != intent.final_key
            or record.staging_key != intent.staging_key
            or record.raw_sha256 != intent.raw_sha256
            or record.byte_length != intent.byte_length
            or record.content_type != intent.content_type
            or record.staging_version_id != intent.staging_version_id
            or record.final_version_id != intent.final_version_id
            or _format_timestamp(record.recorded_at) != _format_timestamp(intent.recorded_at)
            or _format_timestamp(record.retain_until) != _format_timestamp(intent.retain_until)
        ):
            raise _invalid()


def _valid_utc_timestamp(value: datetime) -> bool:
    """判断时间戳是否带零UTC偏移且可规范化。

    Args:
        value: 待验证时间。

    Returns:
        是否为有效UTC时刻。

    Raises:
        无。
    """

    if not isinstance(value, datetime) or value.tzinfo is None:
        return False
    try:
        return value.utcoffset() == datetime.min.replace(tzinfo=timezone.utc).utcoffset() and bool(
            _format_timestamp(value)
        )
    except (OverflowError, ValueError):
        return False


@dataclass(frozen=True, slots=True)
class NativeDeleteIntent:
    """仅用于冻结metadata删除意图，不执行远端版本删除。"""

    final_key: str
    prior_reference: NativeFileVersionReference | None

    def __post_init__(self) -> None:
        """验证删除意图只包含合法final key与可选原ref。

        Args:
            无。

        Returns:
            无。

        Raises:
            NativeHistoryError: final key或原ref非法时抛出。
        """

        _validate_final_key(self.final_key)
        if self.prior_reference is not None and not isinstance(self.prior_reference, NativeFileVersionReference):
            raise _invalid()


@dataclass(frozen=True, slots=True)
class NativeReadAttempt:
    """持久读取预算记录的纯值结构。"""

    ordinal: int
    read_id: UUID
    target_id: UUID | None
    file_reference: NativeFileVersionReference | None
    reserved_bytes: int
    outcome: NativeReadOutcome
    actual_received_bytes: int | None

    def __post_init__(self) -> None:
        """验证读取预留的ordinal、对象选择及结果状态。

        Args:
            无。

        Returns:
            无。

        Raises:
            NativeHistoryError: reservation identity或结果字段不匹配时抛出。
        """

        if not _positive_i64(self.ordinal) or not _valid_uuid(self.read_id):
            raise _invalid()
        if (self.target_id is None) == (self.file_reference is None):
            raise _invalid()
        if self.target_id is not None and not _valid_uuid(self.target_id):
            raise _invalid()
        if self.file_reference is not None and not isinstance(self.file_reference, NativeFileVersionReference):
            raise _invalid()
        if not _positive_i64(self.reserved_bytes) or not isinstance(self.outcome, NativeReadOutcome):
            raise _invalid()
        if self.outcome is NativeReadOutcome.RESERVED:
            if self.actual_received_bytes is not None:
                raise _invalid()
        else:
            actual = self.actual_received_bytes
            if type(actual) is not int or actual < 0 or actual > self.reserved_bytes:
                raise _invalid()


@dataclass(frozen=True, slots=True)
class NativeMetadataManifestEntry:
    """完整metadata树中一个文件的相对路径、长度与原字节摘要。"""

    relative_path: str
    byte_length: int
    raw_sha256: str

    def __post_init__(self) -> None:
        """验证POSIX相对路径与文件摘要。

        Args:
            无。

        Returns:
            无。

        Raises:
            NativeHistoryError: 路径、长度或摘要非法时抛出。
        """

        _validate_manifest_entry(self)


def _validate_manifest_entry(entry: NativeMetadataManifestEntry) -> None:
    """验证manifest entry的无路径穿越字节身份。

    Args:
        entry: 文件相对路径、长度与摘要。

    Returns:
        无。

    Raises:
        NativeHistoryError: 路径或字节身份无效时抛出。
    """

    path = entry.relative_path
    if not isinstance(path, str) or not path:
        raise _invalid()
    try:
        if len(path.encode("utf-8")) > 4096:
            raise _invalid()
    except UnicodeEncodeError as exc:
        raise _invalid() from exc
    if path.startswith("/") or "\\" in path or any(ord(c) < 32 or ord(c) == 127 for c in path):
        raise _invalid()
    segments = path.split("/")
    if any(not part or part in {".", ".."} for part in segments):
        raise _invalid()
    if not _exact_int(entry.byte_length) or not 0 <= entry.byte_length <= _MAX_I64 or not _valid_sha(entry.raw_sha256):
        raise _invalid()


@dataclass(frozen=True, slots=True)
class NativeMetadataAssignment:
    """把一个发布target绑定到确切metadata文件条目。"""

    target_id: UUID
    metadata_relative_path: str
    filename: str
    reference: NativeFileVersionReference

    def __post_init__(self) -> None:
        """验证assignment的目标、相对路径与文件名。

        Args:
            无。

        Returns:
            无。

        Raises:
            NativeHistoryError: target、reference或相对路径非法时抛出。
        """

        if not _valid_uuid(self.target_id) or not isinstance(self.reference, NativeFileVersionReference):
            raise _invalid()
        _validate_relative_path(self.metadata_relative_path)
        if not isinstance(self.filename, str) or not self.filename or self.filename in {".", ".."}:
            raise _invalid()
        if "/" in self.filename or "\\" in self.filename:
            raise _invalid()
        try:
            self.filename.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise _invalid() from exc


@dataclass(frozen=True, slots=True)
class NativeHistoryOperationV1:
    """有限、强类型的原生operation纯数据模型，不负责持久I/O。"""

    operation_id: str
    ticker: str
    repository_id: UUID
    store_id: UUID
    policy_id: UUID
    policy_sha256: str
    created_at: datetime
    state: NativeOperationState
    targets_frozen: bool
    targets: tuple[NativePublishIntent, ...]
    delete_targets: tuple[NativeDeleteIntent, ...]
    read_attempts: tuple[NativeReadAttempt, ...]
    before_target_exists: bool
    before_manifest: tuple[NativeMetadataManifestEntry, ...]
    prepared_manifest: tuple[NativeMetadataManifestEntry, ...] | None
    after_manifest: tuple[NativeMetadataManifestEntry, ...] | None
    assignments: tuple[NativeMetadataAssignment, ...]

    def __post_init__(self) -> None:
        """验证operation身份、连续attempt与冻结manifest关系。

        Args:
            无。

        Returns:
            无。

        Raises:
            NativeHistoryError: 身份、target顺序、attempt或manifest状态不一致时抛出。
        """

        if not isinstance(self.operation_id, str) or _BATCH_ID.fullmatch(self.operation_id) is None:
            raise _invalid()
        if not isinstance(self.ticker, str) or _TICKER.fullmatch(self.ticker) is None:
            raise _invalid()
        if not all(_valid_uuid(value) for value in (self.repository_id, self.store_id, self.policy_id)):
            raise _invalid()
        if not _valid_sha(self.policy_sha256) or not isinstance(self.state, NativeOperationState):
            raise _invalid()
        if type(self.targets_frozen) is not bool or type(self.before_target_exists) is not bool:
            raise _invalid()
        if not _valid_utc_timestamp(self.created_at):
            raise _invalid()
        for values in (self.targets, self.delete_targets, self.read_attempts, self.before_manifest, self.assignments):
            if not isinstance(values, tuple):
                raise _invalid()
        if self.prepared_manifest is not None and not isinstance(self.prepared_manifest, tuple):
            raise _invalid()
        if self.after_manifest is not None and not isinstance(self.after_manifest, tuple):
            raise _invalid()
        if self.targets_frozen != (self.prepared_manifest is not None):
            raise _invalid()
        for manifest in (self.before_manifest, self.prepared_manifest, self.after_manifest):
            if manifest is not None:
                _validate_manifest(manifest)
        if any(not isinstance(target, NativePublishIntent) for target in self.targets):
            raise _invalid()
        if any(not isinstance(target, NativeDeleteIntent) for target in self.delete_targets):
            raise _invalid()
        if any(not isinstance(attempt, NativeReadAttempt) for attempt in self.read_attempts):
            raise _invalid()
        if any(not isinstance(assignment, NativeMetadataAssignment) for assignment in self.assignments):
            raise _invalid()
        if tuple(sorted(self.targets, key=lambda target: target.final_key.encode("utf-8"))) != self.targets:
            raise _invalid()
        if len({target.target_id for target in self.targets}) != len(self.targets):
            raise _invalid()
        if len({target.file_version_id for target in self.targets}) != len(self.targets):
            raise _invalid()
        if len({target.final_key for target in self.targets}) != len(self.targets):
            raise _invalid()
        if len({target.final_key for target in self.delete_targets}) != len(self.delete_targets):
            raise _invalid()
        if not self.before_target_exists and self.before_manifest:
            raise _invalid()
        if any(intent.staging_key.split("/")[2] != self.operation_id for intent in self.targets):
            raise _invalid()
        if any(target.final_key.split("/", maxsplit=1)[0] != self.ticker for target in self.targets):
            raise _invalid()
        for target in self.targets:
            candidate = target.record_candidate
            if candidate is not None and (
                candidate.operation_id != self.operation_id
                or candidate.repository_id != self.repository_id
                or candidate.store_id != self.store_id
                or candidate.policy_id != self.policy_id
                or candidate.policy_sha256 != self.policy_sha256
            ):
                raise _invalid()
            if not self.targets_frozen and target.target_state in {
                NativeTargetState.COPY_DISPATCHED,
                NativeTargetState.COPIED,
                NativeTargetState.READ_VERIFIED,
                NativeTargetState.RECORD_DURABLE,
            }:
                raise _invalid()
            if self.targets_frozen and target.target_state in {
                NativeTargetState.PREPARED,
                NativeTargetState.PUT_DISPATCHED,
            }:
                raise _invalid()
        if self.state is NativeOperationState.ABORTED and (
            self.targets_frozen
            or self.after_manifest is not None
            or any(
                target.target_state not in {NativeTargetState.PREPARED, NativeTargetState.STAGED}
                for target in self.targets
            )
        ):
            raise _invalid()
        if self.state in {
            NativeOperationState.METADATA_COMMITTED,
            NativeOperationState.CLEANUP_PENDING,
            NativeOperationState.DONE,
        } and (not self.targets_frozen or self.after_manifest is None):
            raise _invalid()
        if tuple(attempt.ordinal for attempt in self.read_attempts) != tuple(range(1, len(self.read_attempts) + 1)):
            raise _invalid()
        if self.after_manifest is not None:
            if not self.targets_frozen or any(
                target.target_state is not NativeTargetState.RECORD_DURABLE for target in self.targets
            ):
                raise _invalid()
            if len(self.assignments) != len(self.targets):
                raise _invalid()
            if {assignment.target_id for assignment in self.assignments} != {
                target.target_id for target in self.targets
            }:
                raise _invalid()
            locations = {(assignment.metadata_relative_path, assignment.filename) for assignment in self.assignments}
            if len(locations) != len(self.assignments):
                raise _invalid()
            targets_by_id = {target.target_id: target for target in self.targets}
            for assignment in self.assignments:
                target = targets_by_id[assignment.target_id]
                candidate = target.record_candidate
                if candidate is None:
                    raise _invalid()
                expected_reference = NativeFileVersionReference(
                    repository_id=candidate.repository_id,
                    file_version_id=candidate.file_version_id,
                    record_sha256=native_record_sha256(candidate),
                )
                if assignment.reference != expected_reference:
                    raise _invalid()


def _validate_relative_path(path: str) -> None:
    """验证UTF-8 POSIX相对路径。

    Args:
        path: manifest或assignment相对路径。

    Returns:
        无。

    Raises:
        NativeHistoryError: 路径绝对、穿越或编码越界时抛出。
    """

    if not isinstance(path, str) or not path or path.startswith("/") or "\\" in path:
        raise _invalid()
    try:
        if len(path.encode("utf-8")) > 4096:
            raise _invalid()
    except UnicodeEncodeError as exc:
        raise _invalid() from exc
    if any(not part or part in {".", ".."} for part in path.split("/")):
        raise _invalid()
    if any(ord(character) < 32 or ord(character) == 127 for character in path):
        raise _invalid()


def _validate_final_key(key: str) -> None:
    """验证source/processed/rejected final key的固定布局。

    Args:
        key: final S3 key。

    Returns:
        无。

    Raises:
        NativeHistoryError: key不符合允许路径形态时抛出。
    """

    if not isinstance(key, str):
        raise _invalid()
    try:
        if len(key.encode("utf-8")) > 1024:
            raise _invalid()
    except UnicodeEncodeError as exc:
        raise _invalid() from exc
    parts = key.split("/")
    if len(parts) == 4:
        ticker, category, document_id, filename = parts
        if category not in {"filings", "materials", "processed"}:
            raise _invalid()
    elif len(parts) == 5:
        ticker, category, rejection_dir, document_id, filename = parts
        if (category, rejection_dir) != ("filings", ".rejections"):
            raise _invalid()
    else:
        raise _invalid()
    if (
        _TICKER.fullmatch(ticker) is None
        or _DOCUMENT_ID.fullmatch(document_id) is None
        or not filename
        or filename != filename.strip()
        or filename in {".", ".."}
        or "/" in filename
        or "\\" in filename
    ):
        raise _invalid()
    normalized_ticker = try_normalize_ticker(ticker)
    if normalized_ticker is None or normalized_ticker.canonical != ticker:
        raise _invalid()


def _validate_key_kind(key: str, kind: NativeFileLocationKind) -> None:
    """确认显式位置枚举与final key布局一致。

    Args:
        key: final S3 key。
        kind: 调用者明确指定的位置类型。

    Returns:
        无。

    Raises:
        NativeHistoryError: kind与路径布局不匹配时抛出。
    """

    segments = key.split("/")
    if kind is NativeFileLocationKind.SOURCE:
        if len(segments) != 4 or segments[1] not in {"filings", "materials"}:
            raise _invalid()
    elif kind is NativeFileLocationKind.PROCESSED:
        if len(segments) != 4 or segments[1] != "processed":
            raise _invalid()
    elif kind is NativeFileLocationKind.REJECTED:
        if len(segments) != 5 or segments[1:3] != ["filings", ".rejections"]:
            raise _invalid()
    else:
        raise _invalid()


def _validate_manifest(manifest: tuple[NativeMetadataManifestEntry, ...]) -> None:
    """验证manifest entry按UTF-8路径排序且不重复。

    Args:
        manifest: 完整metadata文件摘要元组。

    Returns:
        无。

    Raises:
        NativeHistoryError: entry未排序或有重复路径时抛出。
    """

    if any(not isinstance(entry, NativeMetadataManifestEntry) for entry in manifest):
        raise _invalid()
    paths = tuple(entry.relative_path for entry in manifest)
    if paths != tuple(sorted(paths, key=lambda value: value.encode("utf-8"))):
        raise _invalid()
    if len(set(paths)) != len(paths):
        raise _invalid()


def _json_object(value: JsonValue) -> TypeGuard[dict[str, JsonValue]]:
    """判断JSON值为键值严格受限的对象。

    Args:
        value: 已解析的JSON值。

    Returns:
        是否为字符串键dict。

    Raises:
        无。
    """

    return isinstance(value, dict) and all(isinstance(k, str) for k in value)


def _parse_constant(value: str) -> None:
    """拒绝JSON扩展常量。

    Args:
        value: JSON解析器发现的NaN或Infinity文本。

    Returns:
        不返回。

    Raises:
        ValueError: 始终抛出以拒绝扩展常量。
    """

    raise ValueError(value)


def _unique_pairs(pairs: list[tuple[str, JsonValue]]) -> dict[str, JsonValue]:
    """构造拒绝重复键的JSON对象。

    Args:
        pairs: JSON object pairs hook收到的有序键值对。

    Returns:
        唯一键的dict。

    Raises:
        ValueError: 出现重复键时抛出。
    """

    result: dict[str, JsonValue] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _parse_strict_object(raw: bytes) -> dict[str, JsonValue]:
    """解析有界UTF-8 JSON单对象并拒绝重复键与扩展常量。

    Args:
        raw: 持久JSON字节。

    Returns:
        字符串键JSON对象。

    Raises:
        NativeHistoryError: 体积、UTF-8、JSON对象或词法结构非法时抛出。
    """

    if not isinstance(raw, bytes) or len(raw) > _MAX_RECORD_BYTES:
        raise NativeHistoryError(NativeHistoryErrorCode.CAPACITY)
    try:
        text = raw.decode("utf-8", errors="strict")
        if not has_bounded_json_depth(text):
            raise _invalid()
        value = json.loads(text, object_pairs_hook=_unique_pairs, parse_constant=_parse_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise _invalid() from exc
    if not _json_object(value):
        raise _invalid()
    return value


def _canonical_json(payload: dict[str, JsonValue]) -> bytes:
    """生成固定UTF-8紧凑canonical JSON。

    Args:
        payload: 已按schema构造的JSON对象。

    Returns:
        UTF-8编码canonical bytes。

    Raises:
        NativeHistoryError: 序列化失败或超过持久记录上限时抛出。
    """

    try:
        encoded = json.dumps(
            payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise _invalid() from exc
    if len(encoded) > _MAX_RECORD_BYTES:
        raise NativeHistoryError(NativeHistoryErrorCode.CAPACITY)
    return encoded


def _require_exact_keys(payload: dict[str, JsonValue], expected: frozenset[str]) -> None:
    """拒绝缺失或额外字段。

    Args:
        payload: 待验证对象。
        expected: 唯一允许的字段集合。

    Returns:
        无。

    Raises:
        NativeHistoryError: 键集合不完全一致时抛出。
    """

    if frozenset(payload) != expected:
        raise _invalid()


def _require_string(payload: dict[str, JsonValue], key: str) -> str:
    """读取非空字符串字段。

    Args:
        payload: JSON对象。
        key: 字段名。

    Returns:
        字符串字段值。

    Raises:
        NativeHistoryError: 字段不是字符串时抛出。
    """

    value = payload.get(key)
    if not isinstance(value, str):
        raise _invalid()
    return value


def _require_int(payload: dict[str, JsonValue], key: str) -> int:
    """读取精确整数、拒绝bool与浮点。

    Args:
        payload: JSON对象。
        key: 字段名。

    Returns:
        精确int字段值。

    Raises:
        NativeHistoryError: 字段不是精确int时抛出。
    """

    value = payload.get(key)
    if type(value) is not int:
        raise _invalid()
    return value


def _require_float(payload: dict[str, JsonValue], key: str) -> float:
    """读取规范浮点字段，拒绝整数与bool。

    Args:
        payload: JSON对象。
        key: 字段名。

    Returns:
        finite float字段值。

    Raises:
        NativeHistoryError: 字段类型或有限性错误时抛出。
    """

    value = payload.get(key)
    if type(value) is not float or not math.isfinite(value):
        raise _invalid()
    return value


def _require_uuid(payload: dict[str, JsonValue], key: str) -> UUID:
    """读取canonical非nil UUID。

    Args:
        payload: JSON对象。
        key: UUID字段名。

    Returns:
        canonical非nil UUID。

    Raises:
        NativeHistoryError: 字符串不构成canonical UUID时抛出。
    """

    value = _require_string(payload, key)
    try:
        parsed = UUID(value)
    except ValueError as exc:
        raise _invalid() from exc
    if str(parsed) != value or parsed.int == 0:
        raise _invalid()
    return parsed


def _policy_payload(policy: NativeHistoryPolicy) -> dict[str, JsonValue]:
    """构造策略exact-key JSON对象。

    Args:
        policy: 已验证策略。

    Returns:
        schema指定的exact-key JSON对象。

    Raises:
        无。
    """

    return {
        "schema": _POLICY_SCHEMA,
        "version": 1,
        "repository_id": str(policy.repository_id),
        "store_id": str(policy.store_id),
        "policy_id": str(policy.policy_id),
        "endpoint_url": policy.endpoint_url,
        "region": policy.region,
        "bucket": policy.bucket,
        "retention_seconds": policy.retention_seconds,
        "connect_timeout_seconds": float(policy.connect_timeout_seconds),
        "read_timeout_seconds": float(policy.read_timeout_seconds),
        "max_operation_targets": policy.max_operation_targets,
        "max_metadata_files": policy.max_metadata_files,
        "max_metadata_bytes": policy.max_metadata_bytes,
        "read_limits": {
            "max_object_bytes": policy.read_limits.max_object_bytes,
            "max_native_read_reservation_bytes": policy.read_limits.max_native_read_reservation_bytes,
            "max_backend_attempts": policy.read_limits.max_backend_attempts,
            "max_read_chunk_bytes": policy.read_limits.max_read_chunk_bytes,
        },
    }


def encode_native_policy(policy: NativeHistoryPolicy) -> bytes:
    """编码canonical策略JSON。

    Args:
        policy: 已验证策略。

    Returns:
        无换行的canonical UTF-8 JSON。

    Raises:
        NativeHistoryError: 策略无效或编码超限时抛出。
    """

    if not isinstance(policy, NativeHistoryPolicy):
        raise _invalid()
    return _canonical_json(_policy_payload(policy))


def decode_native_policy(raw: bytes) -> NativeHistoryPolicy:
    """严格解码canonical策略JSON。

    Args:
        raw: 持久策略JSON字节。

    Returns:
        已验证策略值。

    Raises:
        NativeHistoryError: JSON、schema、类型或canonical编码无效时抛出。
    """

    payload = _parse_strict_object(raw)
    _require_exact_keys(payload, _POLICY_KEYS)
    if (
        payload.get("schema") != _POLICY_SCHEMA
        or type(payload.get("version")) is not int
        or payload.get("version") != 1
    ):
        raise _invalid()
    limits_value = payload.get("read_limits")
    if not _json_object(limits_value):
        raise _invalid()
    _require_exact_keys(limits_value, _LIMIT_KEYS)
    limits = NativeReadLimits(
        max_object_bytes=_require_int(limits_value, "max_object_bytes"),
        max_native_read_reservation_bytes=_require_int(limits_value, "max_native_read_reservation_bytes"),
        max_backend_attempts=_require_int(limits_value, "max_backend_attempts"),
        max_read_chunk_bytes=_require_int(limits_value, "max_read_chunk_bytes"),
    )
    policy = NativeHistoryPolicy(
        repository_id=_require_uuid(payload, "repository_id"),
        store_id=_require_uuid(payload, "store_id"),
        policy_id=_require_uuid(payload, "policy_id"),
        endpoint_url=_require_string(payload, "endpoint_url"),
        region=_require_string(payload, "region"),
        bucket=_require_string(payload, "bucket"),
        retention_seconds=_require_int(payload, "retention_seconds"),
        connect_timeout_seconds=_require_float(payload, "connect_timeout_seconds"),
        read_timeout_seconds=_require_float(payload, "read_timeout_seconds"),
        max_operation_targets=_require_int(payload, "max_operation_targets"),
        max_metadata_files=_require_int(payload, "max_metadata_files"),
        max_metadata_bytes=_require_int(payload, "max_metadata_bytes"),
        read_limits=limits,
    )
    if encode_native_policy(policy) != raw:
        raise _invalid()
    return policy


def native_policy_sha256(policy: NativeHistoryPolicy) -> str:
    """计算带独立域分隔的策略canonical SHA-256。

    Args:
        policy: 已验证策略。

    Returns:
        小写64位SHA-256。

    Raises:
        NativeHistoryError: 策略无效或编码超限时抛出。
    """

    return hashlib.sha256(_POLICY_DOMAIN + encode_native_policy(policy)).hexdigest()


def _record_payload(record: NativeFileVersionRecordV1) -> dict[str, JsonValue]:
    """构造版本记录exact-key JSON对象。

    Args:
        record: 已验证版本记录。

    Returns:
        schema指定的exact-key JSON对象。

    Raises:
        NativeHistoryError: 时间戳不能编码时抛出。
    """

    return {
        "schema": _RECORD_SCHEMA,
        "version": 1,
        "repository_id": str(record.repository_id),
        "store_id": str(record.store_id),
        "policy_id": str(record.policy_id),
        "policy_sha256": record.policy_sha256,
        "file_version_id": str(record.file_version_id),
        "operation_id": record.operation_id,
        "final_key": record.final_key,
        "staging_key": record.staging_key,
        "staging_version_id": record.staging_version_id,
        "final_version_id": record.final_version_id,
        "raw_sha256": record.raw_sha256,
        "byte_length": record.byte_length,
        "content_type": record.content_type,
        "recorded_at": _format_timestamp(record.recorded_at),
        "retain_until": _format_timestamp(record.retain_until),
        "retention_mode": "COMPLIANCE",
    }


def encode_native_record(record: NativeFileVersionRecordV1) -> bytes:
    """编码canonical版本记录。

    Args:
        record: 已验证版本记录。

    Returns:
        无换行的canonical UTF-8 JSON。

    Raises:
        NativeHistoryError: 记录无效或编码超限时抛出。
    """

    if not isinstance(record, NativeFileVersionRecordV1):
        raise _invalid()
    return _canonical_json(_record_payload(record))


def decode_native_record(raw: bytes) -> NativeFileVersionRecordV1:
    """严格解码canonical版本记录。

    Args:
        raw: 持久记录JSON字节。

    Returns:
        已验证版本记录。

    Raises:
        NativeHistoryError: JSON、schema、字段或canonical编码无效时抛出。
    """

    payload = _parse_strict_object(raw)
    _require_exact_keys(payload, _RECORD_KEYS)
    if (
        payload.get("schema") != _RECORD_SCHEMA
        or type(payload.get("version")) is not int
        or payload.get("version") != 1
    ):
        raise _invalid()
    if payload.get("retention_mode") != "COMPLIANCE":
        raise _invalid()
    content_value = payload.get("content_type")
    if content_value is not None and not isinstance(content_value, str):
        raise _invalid()
    record = NativeFileVersionRecordV1(
        repository_id=_require_uuid(payload, "repository_id"),
        store_id=_require_uuid(payload, "store_id"),
        policy_id=_require_uuid(payload, "policy_id"),
        policy_sha256=_require_string(payload, "policy_sha256"),
        file_version_id=_require_uuid(payload, "file_version_id"),
        operation_id=_require_string(payload, "operation_id"),
        final_key=_require_string(payload, "final_key"),
        staging_key=_require_string(payload, "staging_key"),
        staging_version_id=_require_string(payload, "staging_version_id"),
        final_version_id=_require_string(payload, "final_version_id"),
        raw_sha256=_require_string(payload, "raw_sha256"),
        byte_length=_require_int(payload, "byte_length"),
        content_type=content_value,
        recorded_at=_parse_timestamp(_require_string(payload, "recorded_at")),
        retain_until=_parse_timestamp(_require_string(payload, "retain_until")),
    )
    if encode_native_record(record) != raw:
        raise _invalid()
    return record


def native_record_sha256(record: NativeFileVersionRecordV1) -> str:
    """计算带独立域分隔的记录canonical SHA-256。

    Args:
        record: 已验证版本记录。

    Returns:
        小写64位SHA-256。

    Raises:
        NativeHistoryError: 记录无效或编码超限时抛出。
    """

    return hashlib.sha256(_RECORD_DOMAIN + encode_native_record(record)).hexdigest()
