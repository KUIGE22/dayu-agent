"""Host V3 固定操作目录、私有读投影与取消计划的字节合同。"""

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
import json
from math import isfinite
import re
from struct import unpack
from typing import Callable, Iterable, Literal, TypeVar, cast
from unicodedata import normalize

from dayu.contracts.agent_execution import (
    ProviderObservationAuthorityV1,
    _F0CborReader,
    _authority_cbor_v1,
    _read_authority_cbor_v1,
    _validate_observation_authority_v1,
)
from dayu.contracts.reply_outbox import ReplyOutboxState

HOST_STORE_V3_REQUIRED_OPERATION_IDS_V1: tuple[str, ...] = (
    "SCHEMA_VERIFY_V3",
    "WRITER_STATE_READ_V1",
    "RUN_READ_V1",
    "RUN_LIST_V1",
    "SESSION_READ_V1",
    "SESSION_LIST_V1",
    "SESSION_CLEAR_INTENT_READ_V1",
    "SESSION_CLEAR_RECOVERY_CANDIDATES_V1",
    "CONCURRENCY_READ_V1",
    "PENDING_TURN_READ_V1",
    "PENDING_TURN_LIST_V1",
    "REPLY_OUTBOX_READ_V1",
    "REPLY_OUTBOX_LIST_V1",
    "OUTCOME_ESCROW_READ_V1",
    "OUTCOME_RECOVERY_CANDIDATES_V1",
    "RUN_CREATE_V1",
    "RUN_TRANSITION_V1",
    "RUN_CANCEL_REQUEST_V1",
    "SESSION_UPSERT_V1",
    "SESSION_DELETE_V1",
    "SESSION_CLEAR_INTENT_BEGIN_V1",
    "SESSION_CLEAR_ORIGINAL_CONNECTION_DEAD_V1",
    "SESSION_CLEAR_INTENT_ADVANCE_V1",
    "SESSION_CLEAR_INTENT_RECOVER_V1",
    "SESSION_CLEAR_FAIL_RECOVERABLE_V1",
    "SESSION_CLEAR_REPAIR_RESUME_V1",
    "SESSION_CLEAR_EXTERNAL_STATE_RECOVERY_PENDING_V1",
    "SESSION_CLEAR_EXTERNAL_STATE_AUTHORITY_V1",
    "CONCURRENCY_ACQUIRE_V1",
    "CONCURRENCY_RELEASE_V1",
    "PENDING_TURN_UPSERT_V1",
    "PENDING_TURN_DELETE_V1",
    "REPLY_OUTBOX_APPEND_V1",
    "REPLY_OUTBOX_TRANSITION_V1",
    "OUTCOME_RUNTIME_SLOT_RESERVE_V1",
    "OUTCOME_PROVIDER_RECEIPT_APPEND_V1",
    "OUTCOME_ESCROW_TRANSITION_V1",
    "OUTCOME_RECOVERY_LEASE_ACQUIRE_V1",
    "OUTCOME_RETENTION_PURGE_V1",
    "ADMIN_INITIALIZE_OR_VERIFY_V3",
    "ADMIN_REWRITE_PENDING_CONCURRENCY_LANE_V1",
    "ADMIN_STRIP_PENDING_MAX_OUTPUT_TOKENS_V1",
    "INTERNAL_PREPARE_RECEIPT_SEGMENT_ROTATION_V1",
    "INTERNAL_FINALIZE_RECEIPT_SEGMENT_ROTATION_V1",
)
_COMPILED_READ_IDS = (
    "SCHEMA_VERIFY_V3", "WRITER_STATE_READ_V1", "RUN_READ_V1", "RUN_LIST_V1",
    "SESSION_READ_V1", "SESSION_LIST_V1", "CONCURRENCY_READ_V1",
    "PENDING_TURN_READ_V1", "PENDING_TURN_LIST_V1",
    "REPLY_OUTBOX_READ_V1", "REPLY_OUTBOX_LIST_V1",
)

HOST_STORE_WRITER_STATE_COLUMNS_V1: tuple[str, ...] = (
    "singleton_id",
    "writer_epoch",
    "boot_id",
    "last_committed_utc_us",
    "last_clock_monotonic_us",
    "last_transaction_sha256",
    "activation_manifest_sha256",
    "transform_bitmap",
    "defining_receipt_segment_id",
    "defining_receipt_ordinal",
    "defining_receipt_sha256",
    "active_segment_id",
    "active_segment_first_receipt_ordinal",
    "active_segment_receipt_count",
    "active_segment_canonical_byte_count",
    "active_segment_archive_index_byte_count",
    "receipt_chain_head_sha256",
    "receipt_archive_root_sha256",
    "receipt_rotation_state",
)
_WriterTuple = tuple[
    int, int, bytes, int, int, bytes, bytes, int, int | None, int | None, bytes | None,
    int, int, int, int, int, bytes, bytes, str,
]
HostStoreReadScalarV1 = int | bytes | str | None
HostStoreOperationReadErrorCode = Literal["INVALID_REQUEST", "SCHEMA_DRIFT", "INTERNAL_INTEGRITY"]
_ARCHIVE_CAP = 1_073_741_824
_SEGMENT_CAP = 65_536
_I64_MAX = (1 << 63) - 1
_MAX_UTC_US = 253_402_300_799_999_999
_RESPONSE_CAP = 512
_ZERO_BOOT = bytes(16)
_ZERO_HASH = bytes(32)
_SEED = (
    1, 0, _ZERO_BOOT, 0, 0, _ZERO_HASH, _ZERO_HASH, 0, None, None, None,
    1, 1, 0, 0, 0, _ZERO_HASH, _ZERO_HASH, "OPEN",
)
_SCHEMA_REQUEST = b"\xa1\x00\x03"
_WRITER_REQUEST = b"\xa1\x00\x01"
_SCHEMA_RESPONSE_PREFIX = b"\xa3\x00\x03\x01\x03\x02\x58\x20"
_WRITER_RESPONSE_PREFIX = b"\xa2\x00\x01\x01\xb3"
_WRITER_HASH_KEYS = (5, 6, 10, 16, 17)


class HostStoreOperationReadError(ValueError):
    """表示已达私有读组件的确定合同错误。"""

    def __init__(self, code: HostStoreOperationReadErrorCode) -> None:
        """绑定不含记录值的固定诊断。

        Args:
            code: 请求或 schema 的固定错误。
        Returns:
            无。
        Raises:
            无。
        """
        self.code = code
        super().__init__(code)


def missing_host_store_v3_operation_ids_v1() -> tuple[str, ...]:
    """按设计顺序列出当前尚未编译的操作。

    Args:
        无。目录和已编译成员均为代码内固定值。
    Returns:
        当前尚未编译的操作 ID，按固定目录的顺序。
    Raises:
        无。
    """
    return tuple(operation_id for operation_id in HOST_STORE_V3_REQUIRED_OPERATION_IDS_V1 if operation_id not in _COMPILED_READ_IDS)


@dataclass(frozen=True, slots=True)
class HostStoreSchemaVerifyRequestV3:
    """只带 V3 固定版本的目录验证请求。"""


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreSchemaVerifyResponseV3:
    """只包含 SQLite 版本和实际验证的目录摘要。"""

    sqlite_user_version: Literal[3]
    catalog_sha256: bytes

    def __post_init__(self) -> None:
        """验证固定版本和精确摘要形状。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreOperationReadError: 目录响应形状错误。
        """
        _schema_require(type(self.sqlite_user_version) is int and self.sqlite_user_version == 3)
        _schema_require(_is_bytes(self.catalog_sha256, 32))


@dataclass(frozen=True, slots=True)
class HostStoreWriterStateReadRequestV1:
    """只带 V1 固定版本的 writer 读取请求。"""


@dataclass(frozen=True, slots=True)
class WriterRecordV1:
    """保留原十九列的只读 writer 状态响应。"""

    singleton_id: int
    writer_epoch: int
    boot_id: bytes
    last_committed_utc_us: int
    last_clock_monotonic_us: int
    last_transaction_sha256: bytes
    activation_manifest_sha256: bytes
    transform_bitmap: int
    defining_receipt_segment_id: int | None
    defining_receipt_ordinal: int | None
    defining_receipt_sha256: bytes | None
    active_segment_id: int
    active_segment_first_receipt_ordinal: int
    active_segment_receipt_count: int
    active_segment_canonical_byte_count: int
    active_segment_archive_index_byte_count: int
    receipt_chain_head_sha256: bytes
    receipt_archive_root_sha256: bytes
    receipt_rotation_state: str

    def __post_init__(self) -> None:
        """校验显式物理界限、种子和相邻 writer 事实。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreOperationReadError: writer 投影缺项或漂移。
        """
        for value, lower, upper in (
            (self.singleton_id, 1, 1), (self.writer_epoch, 0, _I64_MAX),
            (self.last_committed_utc_us, 0, _MAX_UTC_US), (self.last_clock_monotonic_us, 0, _I64_MAX),
            (self.transform_bitmap, 0, 3), (self.active_segment_id, 1, _I64_MAX),
            (self.active_segment_first_receipt_ordinal, 1, _I64_MAX),
            (self.active_segment_receipt_count, 0, _SEGMENT_CAP),
            (self.active_segment_canonical_byte_count, 0, _ARCHIVE_CAP),
            (self.active_segment_archive_index_byte_count, 0, _ARCHIVE_CAP),
        ):
            _schema_require(_in_range(value, lower, upper))
        _schema_require(_is_bytes(self.boot_id, 16))
        for value in (
            self.last_transaction_sha256, self.activation_manifest_sha256,
            self.receipt_chain_head_sha256, self.receipt_archive_root_sha256,
        ):
            _schema_require(_is_bytes(value, 32))
        _schema_require(type(self.receipt_rotation_state) is str and self.receipt_rotation_state in ("OPEN", "ROTATING"))
        if self.writer_epoch == 0:
            _schema_require(
                self.defining_receipt_segment_id is None and self.defining_receipt_ordinal is None
                and self.defining_receipt_sha256 is None and self._values() == _SEED,
            )
            return

        defining_segment = self.defining_receipt_segment_id
        defining_ordinal = self.defining_receipt_ordinal
        _schema_require(
            defining_segment is not None and _in_range(defining_segment, 1, _I64_MAX)
            and defining_ordinal is not None and _in_range(defining_ordinal, 1, self.writer_epoch)
            and self.defining_receipt_sha256 is not None and _is_bytes(self.defining_receipt_sha256, 32)
            and self.boot_id != _ZERO_BOOT and self.last_committed_utc_us > 0
            and self.activation_manifest_sha256 != _ZERO_HASH
            and 0 < self.active_segment_receipt_count <= self.active_segment_archive_index_byte_count
            and self.active_segment_canonical_byte_count > 0
            and self.active_segment_first_receipt_ordinal + self.active_segment_receipt_count - 1 == self.writer_epoch,
        )

    def _values(self) -> _WriterTuple:
        """返回实际 DDL 列顺序的 wire 标量。

        Args:
            无。
        Returns:
            恰十九个值，摘要为规范二进制。
        Raises:
            无。
        """
        return (
            self.singleton_id, self.writer_epoch, self.boot_id, self.last_committed_utc_us, self.last_clock_monotonic_us,
            self.last_transaction_sha256, self.activation_manifest_sha256, self.transform_bitmap,
            self.defining_receipt_segment_id, self.defining_receipt_ordinal, self.defining_receipt_sha256,
            self.active_segment_id, self.active_segment_first_receipt_ordinal, self.active_segment_receipt_count,
            self.active_segment_canonical_byte_count, self.active_segment_archive_index_byte_count,
            self.receipt_chain_head_sha256, self.receipt_archive_root_sha256, self.receipt_rotation_state,
        )


@dataclass(frozen=True, slots=True)
class HostStoreWriterStateReadResponseV1:
    """只携带当前快照观察值的 writer 响应。"""

    writer: WriterRecordV1

    def __post_init__(self) -> None:
        """拒绝其它类型充当已核 writer 投影。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreOperationReadError: 非精确 writer DTO。
        """
        _schema_require(type(self.writer) is WriterRecordV1)


def _schema_require(condition: bool) -> None:
    """将投影、类型或编码失败映射到确定诊断。

    Args:
        condition: 待核验的只读结果条件。
    Returns:
        无。
    Raises:
        HostStoreOperationReadError: 结果定义漂移。
    """
    if not condition:
        raise HostStoreOperationReadError("SCHEMA_DRIFT")


def _request_require(condition: bool) -> None:
    """拒绝未能精确满足请求合同的输入。

    Args:
        condition: 本操作唯一请求形状。
    Returns:
        无。
    Raises:
        HostStoreOperationReadError: 请求无效。
    """
    if not condition:
        raise HostStoreOperationReadError("INVALID_REQUEST")


def _in_range(value: int, lower: int, upper: int) -> bool:
    """比较严格的 SQLite 整数形状及范围。

    Args:
        value: 待读回的整数。
        lower: 含首的下界。
        upper: 含尾的上界。
    Returns:
        类型和范围都成立时为真。
    Raises:
        无。
    """
    return type(value) is int and lower <= value <= upper


def _is_bytes(value: bytes, width: int) -> bool:
    """验证不接受包装类型的精确二进制标量。

    Args:
        value: 实际标量。
        width: 冻结字节宽度。
    Returns:
        类型和大小都成立时为真。
    Raises:
        无。
    """
    return type(value) is bytes and len(value) == width


def _writer_record_from_sqlite(row: tuple[HostStoreReadScalarV1, ...]) -> WriterRecordV1:
    """将原十九列物理值变换成统一 typed writer 投影。

    Args:
        row: 原物理列顺序，摘要列仍为 SQLite lowerhex TEXT。
    Returns:
        已核对范围、种子和相邻字段的投影。
    Raises:
        HostStoreOperationReadError: 物理列或值失配。
    """
    _schema_require(type(row) is tuple and len(row) == len(HOST_STORE_WRITER_STATE_COLUMNS_V1))
    values = list(row)
    for index in _WRITER_HASH_KEYS:
        value = values[index]
        if index == 10 and value is None:
            continue
        if type(value) is not str or len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
            raise HostStoreOperationReadError("SCHEMA_DRIFT")
        values[index] = bytes.fromhex(value)
    return WriterRecordV1(*cast(_WriterTuple, tuple(values)))


def encode_host_store_schema_verify_request_v3(request: HostStoreSchemaVerifyRequestV3) -> bytes:
    """编码唯一合法 V3 目录读取请求。

    Args:
        request: 精确 V3 请求 DTO。
    Returns:
        三字节确定性 CBOR。
    Raises:
        HostStoreOperationReadError: 请求 DTO 失配。
    """
    _request_require(type(request) is HostStoreSchemaVerifyRequestV3)
    return _SCHEMA_REQUEST


def decode_host_store_schema_verify_request_v3(raw: bytes) -> HostStoreSchemaVerifyRequestV3:
    """读取唯一合法 V3 目录请求字节。

    Args:
        raw: 一个完整 request payload。
    Returns:
        精确 V3 请求 DTO。
    Raises:
        HostStoreOperationReadError: 截断、尾随或任何字节差异。
    """
    _request_require(type(raw) is bytes and raw == _SCHEMA_REQUEST)
    return HostStoreSchemaVerifyRequestV3()


def encode_host_store_schema_verify_response_v3(response: HostStoreSchemaVerifyResponseV3) -> bytes:
    """编码原目录验证的三个固定键。

    Args:
        response: 已通过结构校验的结果。
    Returns:
        规范 40 字节响应。
    Raises:
        HostStoreOperationReadError: 结果 DTO 失配。
    """
    _schema_require(type(response) is HostStoreSchemaVerifyResponseV3)
    return _SCHEMA_RESPONSE_PREFIX + response.catalog_sha256


def decode_host_store_schema_verify_response_v3(raw: bytes) -> HostStoreSchemaVerifyResponseV3:
    """读取固定 V3 目录投影响应。

    Args:
        raw: 完整响应 CBOR。
    Returns:
        固定版本和 32 字节目录摘要。
    Raises:
        HostStoreOperationReadError: 响应大小、版本、键或类型失配。
    """
    expected = len(_SCHEMA_RESPONSE_PREFIX) + 32
    _schema_require(type(raw) is bytes and len(raw) == expected and raw.startswith(_SCHEMA_RESPONSE_PREFIX))
    return HostStoreSchemaVerifyResponseV3(sqlite_user_version=3, catalog_sha256=raw[len(_SCHEMA_RESPONSE_PREFIX):])


def encode_host_store_writer_state_read_request_v1(request: HostStoreWriterStateReadRequestV1) -> bytes:
    """编码唯一合法 writer 读取请求。

    Args:
        request: 精确 V1 请求 DTO。
    Returns:
        三字节确定性 CBOR。
    Raises:
        HostStoreOperationReadError: 请求 DTO 失配。
    """
    _request_require(type(request) is HostStoreWriterStateReadRequestV1)
    return _WRITER_REQUEST


def decode_host_store_writer_state_read_request_v1(raw: bytes) -> HostStoreWriterStateReadRequestV1:
    """读取唯一合法 writer 请求字节。

    Args:
        raw: 一个完整 request payload。
    Returns:
        精确 V1 请求 DTO。
    Raises:
        HostStoreOperationReadError: 截断、尾随或任何字节差异。
    """
    _request_require(type(raw) is bytes and raw == _WRITER_REQUEST)
    return HostStoreWriterStateReadRequestV1()


def _header(major: int, value: int) -> bytes:
    """编码已验参数的最短无符号 CBOR 头。

    Args:
        major: uint、bstr 或 tstr 的 CBOR 大类。
        value: 大类参数，最多 int64。
    Returns:
        最短确定性头。
    Raises:
        无。上游限定参数范围。
    """
    first = major << 5
    if value < 24:
        return bytes((first | value,))
    for extra, width in ((24, 1), (25, 2), (26, 4)):
        if value < 1 << (8 * width):
            return bytes((first | extra,)) + value.to_bytes(width, "big")
    return bytes((first | 27,)) + value.to_bytes(8, "big")


def _encode_scalar(value: HostStoreReadScalarV1) -> bytes:
    """编码已经校验的 writer 记录标量。

    Args:
        value: 合法的整数、字节、状态文本或 null。
    Returns:
        规范值原字节。
    Raises:
        无。上游限定参数形状。
    """
    if value is None:
        return b"\xf6"
    if isinstance(value, int):
        return _header(0, value)
    if isinstance(value, str):
        raw = value.encode("ascii")
        return _header(3, len(raw)) + raw
    return _header(2, len(value)) + value


class _CborReader:
    """读取已限定包络的最短 CBOR 参数和原值。"""

    def __init__(
        self, raw: bytes, *, offset: int = 0, error_code: HostStoreOperationReadErrorCode = "SCHEMA_DRIFT",
    ) -> None:
        """绑定已验包络的输入。

        Args:
            raw: 已经核对大小的完整包。
            offset: 需要跳过的固定包头。
            error_code: 当前包络的固定失败分类。
        Returns:
            无。
        Raises:
            无。
        """
        self.raw = raw
        self.offset = offset
        self.error_code: HostStoreOperationReadErrorCode = error_code

    def require(self, condition: bool) -> None:
        """校验包内的结构条件。

        Args:
            condition: 当前包的语法约束。
        Returns:
            无。
        Raises:
            HostStoreOperationReadError: 结构条件不成立。
        """
        if not condition:
            raise HostStoreOperationReadError(self.error_code)

    def _take(self, size: int) -> bytes:
        """读取不超过实际包络的原始切片。

        Args:
            size: 需要读取的字节数。
        Returns:
            原始切片。
        Raises:
            HostStoreOperationReadError: 输入截断或声明长度超界。
        """
        end = self.offset + size
        self.require(end <= len(self.raw))
        value = self.raw[self.offset:end]
        self.offset = end
        return value

    def _argument(self, info: int) -> int:
        """读取最短 CBOR 无符号参数。

        Args:
            info: 大类头的低五位。
        Returns:
            参数的无符号值。
        Raises:
            HostStoreOperationReadError: 非最短、保留或不定长。
        """
        if info < 24:
            return info
        self.require(info < 28)
        width = 1 << (info - 24)
        value = int.from_bytes(self._take(width), "big")
        self.require(value >= (24, 256, 65_536, 4_294_967_296)[info - 24])
        return value

    def field(self, key: int) -> HostStoreReadScalarV1:
        """读取唯一应出现的整数键及其原始标量。

        Args:
            key: 已知物理列对应的位置。
        Returns:
            精确 uint、bstr、tstr 或 null。
        Raises:
            HostStoreOperationReadError: 键、类型、编码或长度不成立。
        """
        self.require(self._take(1) == bytes((key,)))
        initial = self._take(1)[0]
        if initial == 0xF6:
            return None
        major = initial >> 5
        self.require(major in (0, 2, 3))
        value = self._argument(initial & 31)
        if major == 0:
            return value
        raw = self._take(value)
        if major == 2:
            return raw
        try:
            return raw.decode("ascii")
        except UnicodeDecodeError:
            raise HostStoreOperationReadError("SCHEMA_DRIFT") from None


def encode_host_store_writer_state_read_response_v1(response: HostStoreWriterStateReadResponseV1) -> bytes:
    """编码精确十九列 writer 响应。

    Args:
        response: 已验证的不可变 writer DTO。
    Returns:
        确定性 CBOR 嵌套整数键 map。
    Raises:
        HostStoreOperationReadError: DTO 或包络超出合同。
    """
    _schema_require(type(response) is HostStoreWriterStateReadResponseV1)
    raw = _WRITER_RESPONSE_PREFIX + b"".join(
        bytes((key,)) + _encode_scalar(value) for key, value in enumerate(response.writer._values())
    )
    _schema_require(len(raw) <= _RESPONSE_CAP)
    return raw


def decode_host_store_writer_state_read_response_v1(raw: bytes) -> HostStoreWriterStateReadResponseV1:
    """从完整确定性响应重建实际十九个 writer 值。

    Args:
        raw: 一个严格大小有界的完整响应。
    Returns:
        在类型和原 DDL 约束下解释的 writer。
    Raises:
        HostStoreOperationReadError: 响应、类型、顺序、seed 或相邻约束漂移。
    """
    _schema_require(type(raw) is bytes and len(raw) <= _RESPONSE_CAP and raw.startswith(_WRITER_RESPONSE_PREFIX))
    reader = _CborReader(raw, offset=len(_WRITER_RESPONSE_PREFIX))
    values = tuple(reader.field(key) for key in range(len(HOST_STORE_WRITER_STATE_COLUMNS_V1)))
    _schema_require(reader.offset == len(raw))
    return HostStoreWriterStateReadResponseV1(WriterRecordV1(*cast(_WriterTuple, values)))


_OBSERVATION_REQUEST_CAP = 2_048
_OBSERVATION_RESPONSE_CAP = 67_108_864
_OBSERVATION_LIST_CAP = 4_096
_OBSERVATION_ID_CAP = 256
_OBSERVATION_SHORT_TEXT_CAP = 32
_OBSERVATION_LONG_TEXT_CAP = 16_777_216
_SESSION_SOURCES = ("cli", "web", "wechat", "gui", "api", "internal")
_SESSION_STATES = ("active", "clearing", "clearing_failed", "closed", "closing")
_PENDING_STATES = ("accepted_by_host", "prepared_by_host", "sent_to_llm", "resuming")
_PENDING_ID = "EXACT_PENDING_ID"
_PENDING_SESSION_SCENE = "PENDING_SESSION_SCENE"
_LANE_ONE = "ONE_LANE"
_LANE_ALL = "ALL_LANES"
_SessionFilter = tuple[str | None, str | None, str | None]
_ObservationScalar = str | int | bool | None
_ObservationText = str | None
_DeliveryValues = tuple[str | None, str | None, str | None, str | None, str | None, str | None, str | None, bool | None]
_OBSERVATION_TIME_PATTERN = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]{1,6})?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])",
)


@dataclass(frozen=True, slots=True)
class DeliveryContextV1:
    """原执行交付上下文的八个普通观察字段。"""

    delivery_channel: str | None = None
    delivery_target: str | None = None
    delivery_thread_id: str | None = None
    delivery_group_id: str | None = None
    interactive_key: str | None = None
    chat_key: str | None = None
    wechat_runtime_identity: str | None = None
    filtered: bool | None = None


_DELIVERY_FIELDS = (
    "delivery_channel", "delivery_target", "delivery_thread_id", "delivery_group_id", "interactive_key",
    "chat_key", "wechat_runtime_identity", "filtered",
)
_DeliveryMetadata = dict[str, str | bool]


def _single_json_record(raw: str) -> None:
    """识别字符串外的结构，避免深度或数组进入 JSON 解码器。

    Args:
        raw: 已通过严格 UTF-8 上限的物理 metadata。
    Returns:
        无。
    Raises:
        HostStoreOperationReadError: 不可能是单层 JSON 对象的结构。
    """
    in_string = False
    escaped = False
    opened = False
    closed = False
    separators = 0
    for char in raw:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        elif char == '"':
            in_string = True
        elif char == "{":
            _schema_require(not opened)
            opened = True
        elif char == "}":
            _schema_require(opened and not closed)
            closed = True
        elif char == ",":
            # 没有嵌套容器时，引号外的分隔符限制 decoder 的原始成员分配。
            separators += 1
            _schema_require(separators < len(_DELIVERY_FIELDS))
        elif char in "[]":
            raise HostStoreOperationReadError("SCHEMA_DRIFT")
    _schema_require(opened and closed and not in_string)


def _reject_json_number(_source: str) -> None:
    """拒绝数字和 JSON 扩展常量，避免数值解析消耗。

    Args:
        _source: 标准库找到的原 token，不传播其内容。
    Returns:
        无。
    Raises:
        HostStoreOperationReadError: 原 metadata 不接受数值。
    """
    raise HostStoreOperationReadError("SCHEMA_DRIFT")


def _checked_delivery_pairs(values: list[tuple[str, str | bool | None]]) -> _DeliveryMetadata:
    """按原 JSON 成员验键、去重和严格类型。

    Args:
        values: 标准库已完成转义解码的单层成员。
    Returns:
        所有真实存在且已规范的交付上下文字段。
    Raises:
        HostStoreOperationReadError: 未知、重复、错误类型或非规范标量。
    """
    _schema_require(len(values) <= len(_DELIVERY_FIELDS))
    result: _DeliveryMetadata = {}
    for key, value in values:
        _schema_require(key in _DELIVERY_FIELDS and key not in result)
        if key == "filtered":
            _schema_require(type(value) is bool)
        else:
            _bounded_text(value, _OBSERVATION_LONG_TEXT_CAP, trimmed=True)
        result[key] = cast(str | bool, value)
    return result


def _read_delivery_metadata(raw: str) -> DeliveryContextV1:
    """从可信列的有界 JSON 拆出八个原观察字段。

    Args:
        raw: 已验证原物理 TEXT 及严格 UTF-8 cap。
    Returns:
        原规范上下文，无任何推测或变形。
    Raises:
        HostStoreOperationReadError: JSON、嵌套、字段或语义失配。
    """
    _single_json_record(raw)
    try:
        values = cast(_DeliveryMetadata, json.loads(
            raw, object_pairs_hook=_checked_delivery_pairs,
            parse_int=_reject_json_number, parse_float=_reject_json_number, parse_constant=_reject_json_number,
        ))
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise HostStoreOperationReadError("SCHEMA_DRIFT") from None
    return DeliveryContextV1(
        *[cast(str | None, values.get(name)) for name in _DELIVERY_FIELDS[:-1]],
        filtered=cast(bool | None, values.get("filtered")),
    )


@dataclass(frozen=True, slots=True)
class SessionReadRowV1:
    """Session 普通观察行，保留已存时间字节和交付上下文。"""

    session_id: str
    source: str
    state: str
    scene_name: str | None
    created_at: str
    last_activity_at: str
    delivery: DeliveryContextV1


@dataclass(frozen=True, slots=True)
class LaneReadRowV1:
    """配置上限和持久 permit 数量。"""

    lane: str
    max_concurrent: int
    active: int


@dataclass(frozen=True, slots=True)
class PendingTurnReadRowV1:
    """待办摘要的八个普通观察字段。"""

    pending_turn_id: str
    session_id: str
    scene_name: str
    user_text: str
    source_run_id: str
    resumable: bool
    state: str
    delivery: DeliveryContextV1


@dataclass(frozen=True, slots=True)
class HostStoreSessionReadRequestV1:
    """按原 session_id 精确匹配。"""

    session_id: str


@dataclass(frozen=True, slots=True)
class HostStoreSessionListRequestV1:
    """Session 可独立为空的三个筛选项。"""

    state: str | None = None
    source: str | None = None
    scene_name: str | None = None


@dataclass(frozen=True, slots=True)
class HostStoreOneLaneRequestV1:
    """查看一个显式给定的 lane。"""

    lane: str


@dataclass(frozen=True, slots=True)
class HostStoreAllLanesRequestV1:
    """查看已配置的全部 lanes。"""


HostStoreConcurrencyReadRequestV1 = HostStoreOneLaneRequestV1 | HostStoreAllLanesRequestV1


@dataclass(frozen=True, slots=True)
class HostStorePendingTurnIdRequestV1:
    """按已规范化的 pending_turn_id 精确匹配。"""

    pending_turn_id: str


@dataclass(frozen=True, slots=True)
class HostStorePendingSessionSceneRequestV1:
    """按已规范化的 session_id 和 scene_name 唯一键匹配。"""

    session_id: str
    scene_name: str


HostStorePendingTurnReadRequestV1 = HostStorePendingTurnIdRequestV1 | HostStorePendingSessionSceneRequestV1


@dataclass(frozen=True, slots=True)
class HostStorePendingTurnListRequestV1:
    """待办列表的独立筛选项和可恢复开关。"""

    session_id: str | None = None
    scene_name: str | None = None
    state: str | None = None
    resumable_only: bool = False


@dataclass(frozen=True, slots=True)
class HostStoreSessionReadResponseV1:
    """可见的 Session 或真实缺失。"""

    record: SessionReadRowV1 | None


@dataclass(frozen=True, slots=True)
class HostStoreSessionListResponseV1:
    """按原生读取顺序报告完整 Session 记录。"""

    records: tuple[SessionReadRowV1, ...]


@dataclass(frozen=True, slots=True)
class HostStoreConcurrencyReadResponseV1:
    """一个指定 lane 或全部已配置 lanes。"""

    selection: Literal["ONE_LANE", "ALL_LANES"]
    records: tuple[LaneReadRowV1, ...]


@dataclass(frozen=True, slots=True)
class HostStorePendingTurnReadResponseV1:
    """可见的待办摘要或真实缺失。"""

    record: PendingTurnReadRowV1 | None


@dataclass(frozen=True, slots=True)
class HostStorePendingTurnListResponseV1:
    """按原生读取顺序报告完整待办摘要。"""

    records: tuple[PendingTurnReadRowV1, ...]


def _bounded_text(
    value: _ObservationScalar,
    cap: int,
    *,
    nullable: bool = False,
    allow_empty: bool = False,
    identifier: bool = False,
    trimmed: bool = False,
    error_code: HostStoreOperationReadErrorCode = "SCHEMA_DRIFT",
) -> str | None:
    """验证原 str 和严格 UTF-8 字节，不对值做改写。

    Args:
        value: 观察合同中的一个标量。
        cap: 最多 UTF-8 字节。
        nullable: 是否接受原生 null。
        allow_empty: 是否接受空串。
        identifier: 是否禁止标识中含 NUL。
        trimmed: 是否要求等于既有 ingress 的 strip 结果。
        error_code: 值非法时的固定分类。
    Returns:
        通过检查的原文本或合法 null。
    Raises:
        HostStoreOperationReadError: 文本类型、编码、长度或 ingress 约束不符。
    """
    if value is None and nullable:
        return None
    if (
        type(value) is not str or len(value) > cap or (not value and not allow_empty)
        or (identifier and "\x00" in value) or (trimmed and value != value.strip())
    ):
        raise HostStoreOperationReadError(error_code)
    try:
        width = len(value.encode("utf-8"))
    except UnicodeEncodeError:
        raise HostStoreOperationReadError(error_code) from None
    if width > cap:
        raise HostStoreOperationReadError(error_code)
    return value


def _validate_observation_time(value: _ObservationScalar) -> None:
    """核对合法有区 ISO 时间并保留原文本。

    Args:
        value: 原时间标量。
    Returns:
        无。
    Raises:
        HostStoreOperationReadError: 物理时间不满足明确字节或日期约束。
    """
    _schema_require(
        type(value) is str and len(value) <= _OBSERVATION_SHORT_TEXT_CAP and _OBSERVATION_TIME_PATTERN.fullmatch(value) is not None,
    )
    try:
        datetime.fromisoformat(cast(str, value))
    except ValueError:
        raise HostStoreOperationReadError("SCHEMA_DRIFT") from None


def _request_id(value: _ObservationText, *, nullable: bool = False, pending: bool = False) -> None:
    """校验请求中的标识及待办入口的 trim 条件。

    Args:
        value: 请求的标识或 nullable filter。
        nullable: 此域是否允许 null。
        pending: 是否采用现有待办入口精确 trim 契约。
    Returns:
        无。
    Raises:
        HostStoreOperationReadError: 请求值非法。
    """
    _bounded_text(
        value, _OBSERVATION_ID_CAP, nullable=nullable, identifier=True,
        trimmed=pending, error_code="INVALID_REQUEST",
    )


def _obs_scalar(value: _ObservationScalar) -> bytes:
    """编码已验证的最短 CBOR 标量。

    Args:
        value: 文本、uint、真布尔或 null。
    Returns:
        最短确定性字节。
    Raises:
        无。上游验证标量域。
    """
    if type(value) is bool:
        return b"\xf5" if value else b"\xf4"
    if isinstance(value, str):
        raw = value.encode("utf-8")
        return _header(3, len(raw)) + raw
    return _encode_scalar(value)


def _obs_map(values: tuple[_ObservationScalar, ...], *, nested: bytes = b"") -> bytes:
    """构造顺序明确的整数键 map，可追加最后一个嵌套值。

    Args:
        values: 从键0开始排列的已验证标量。
        nested: 非空时附在最后一键的完整 CBOR。
    Returns:
        有确定键顺序的 CBOR。
    Raises:
        无。由固定字段集限定容器大小。
    """
    fields = b"".join(bytes((key,)) + _obs_scalar(value) for key, value in enumerate(values))
    if nested:
        return _header(5, len(values) + 1) + fields + bytes((len(values),)) + nested
    return _header(5, len(values)) + fields


class _ObservationReader(_CborReader):
    """输入有界、语义从固定字段决定的观察读取器。"""

    def count(self, major: int, upper: int) -> int:
        """读出有明确大类和上界的容器大小。

        Args:
            major: 期望 array 或 map 的 CBOR 大类。
            upper: 容器成员数量上限。
        Returns:
            已验容器数量。
        Raises:
            HostStoreOperationReadError: 大类、头或数量非法。
        """
        initial = self._take(1)[0]
        self.require(initial >> 5 == major)
        size = self._argument(initial & 31)
        self.require(size <= upper)
        return size

    def key(self, expected: int) -> None:
        """核对下一个整数键，无重键或隐式排序。

        Args:
            expected: 合同规定的整数键。
        Returns:
            无。
        Raises:
            HostStoreOperationReadError: 键缺失或不符。
        """
        self.require(self._take(1) == bytes((expected,)))

    def scalar(self, key: int, *, text_cap: int = _OBSERVATION_ID_CAP) -> _ObservationScalar:
        """读取固定键及可按类型继续校验的原标量。

        Args:
            key: 下一个合同键。
            text_cap: 本字段交给 UTF-8 解码前的字节上限。
        Returns:
            真布尔、null、uint 或严格文本。
        Raises:
            HostStoreOperationReadError: 坏键、头、UTF-8 或声明过长。
        """
        self.key(key)
        initial = self._take(1)[0]
        if initial == 0xF6:
            return None
        if initial in (0xF4, 0xF5):
            return initial == 0xF5
        major = initial >> 5
        self.require(major in (0, 3))
        value = self._argument(initial & 31)
        if major == 0:
            return value
        self.require(value <= text_cap)
        try:
            return self._take(value).decode("utf-8")
        except UnicodeDecodeError:
            raise HostStoreOperationReadError(self.error_code) from None

    def envelope(self, upper: int) -> tuple[int, str]:
        """读取 V1 观察包头。

        Args:
            upper: 当前操作允许的最大 map 键数。
        Returns:
            map 键数和合法 tstr discriminator。
        Raises:
            HostStoreOperationReadError: 版本、形状或类型不符。
        """
        size = self.count(5, upper)
        version = self.scalar(0)
        tag = self.scalar(1, text_cap=_OBSERVATION_SHORT_TEXT_CAP)
        self.require(type(version) is int and version == 1 and type(tag) is str)
        return size, cast(str, tag)

    def is_null(self) -> bool:
        """检查下一项是否为 null，并在命中时消费。

        Args:
            无。
        Returns:
            下一项恰是 CBOR null 时为真。
        Raises:
            无。后继读取处理包截断。
        """
        if self.raw[self.offset:self.offset + 1] != b"\xf6":
            return False
        self.offset += 1
        return True

    def finish(self) -> None:
        """拒绝任意尾随字节。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreOperationReadError: 输入未被完整消费。
        """
        self.require(self.offset == len(self.raw))


def _request_reader(raw: bytes) -> _ObservationReader:
    """在分配读取器前验证精确请求包络。

    Args:
        raw: 完整观察请求。
    Returns:
        使用 INVALID_REQUEST 的有界读取器。
    Raises:
        HostStoreOperationReadError: 包类型或上界非法。
    """
    _request_require(type(raw) is bytes and len(raw) <= _OBSERVATION_REQUEST_CAP)
    return _ObservationReader(raw, error_code="INVALID_REQUEST")


def _response_reader(raw: bytes) -> _ObservationReader:
    """在分配读取器前验证精确响应包络。

    Args:
        raw: 完整观察响应。
    Returns:
        使用 SCHEMA_DRIFT 的有界读取器。
    Raises:
        HostStoreOperationReadError: 包类型或上界非法。
    """
    _schema_require(type(raw) is bytes and len(raw) <= _OBSERVATION_RESPONSE_CAP)
    return _ObservationReader(raw)


def encode_host_store_session_read_request_v1(request: HostStoreSessionReadRequestV1) -> bytes:
    """编码精确 Session 查询。

    Args:
        request: 已选择原 session_id 的请求。
    Returns:
        规范 V1 请求 CBOR。
    Raises:
        HostStoreOperationReadError: 请求类型或 ID 非法。
    """
    _request_require(type(request) is HostStoreSessionReadRequestV1)
    _request_id(request.session_id)
    return _obs_map((1, "EXACT_SESSION_ID", request.session_id))


def decode_host_store_session_read_request_v1(raw: bytes) -> HostStoreSessionReadRequestV1:
    """读取精确 Session 查询。

    Args:
        raw: 完整的规范请求。
    Returns:
        已验证的精确查询。
    Raises:
        HostStoreOperationReadError: 非规范包、错形状或值非法。
    """
    reader = _request_reader(raw)
    reader.require(reader.envelope(3) == (3, "EXACT_SESSION_ID"))
    request = HostStoreSessionReadRequestV1(cast(str, reader.scalar(2)))
    reader.finish()
    encode_host_store_session_read_request_v1(request)
    return request


def encode_host_store_session_list_request_v1(request: HostStoreSessionListRequestV1) -> bytes:
    """编码独立可空的 Session 筛选条件。

    Args:
        request: 固定的三类筛选条件。
    Returns:
        规范 V1 请求 CBOR。
    Raises:
        HostStoreOperationReadError: DTO、枚举值或 scene 不成立。
    """
    _request_require(type(request) is HostStoreSessionListRequestV1)
    _validate_enum(request.state, _SESSION_STATES, optional=True, error_code="INVALID_REQUEST")
    _validate_enum(request.source, _SESSION_SOURCES, optional=True, error_code="INVALID_REQUEST")
    _bounded_text(
        request.scene_name, _OBSERVATION_ID_CAP, nullable=True, allow_empty=True,
        identifier=True, error_code="INVALID_REQUEST",
    )
    return _obs_map((1, "FILTERED_SESSIONS", request.state, request.source, request.scene_name))


def decode_host_store_session_list_request_v1(raw: bytes) -> HostStoreSessionListRequestV1:
    """读取独立可空的 Session 筛选条件。

    Args:
        raw: 完整的规范请求。
    Returns:
        已验证的筛选条件。
    Raises:
        HostStoreOperationReadError: 非规范包、错形状或取值非法。
    """
    reader = _request_reader(raw)
    reader.require(reader.envelope(5) == (5, "FILTERED_SESSIONS"))
    request = HostStoreSessionListRequestV1(
        cast(_ObservationText, reader.scalar(2, text_cap=_OBSERVATION_SHORT_TEXT_CAP)),
        cast(_ObservationText, reader.scalar(3, text_cap=_OBSERVATION_SHORT_TEXT_CAP)),
        cast(_ObservationText, reader.scalar(4)),
    )
    reader.finish()
    encode_host_store_session_list_request_v1(request)
    return request


def encode_host_store_concurrency_read_request_v1(request: HostStoreConcurrencyReadRequestV1) -> bytes:
    """编码唯一 lane 或全部配置 lane 的明确选择。

    Args:
        request: 精确请求 variant。
    Returns:
        规范 V1 请求 CBOR。
    Raises:
        HostStoreOperationReadError: variant 或 lane 非法。
    """
    if type(request) is HostStoreOneLaneRequestV1:
        _request_id(request.lane)
        return _obs_map((1, _LANE_ONE, request.lane))
    _request_require(type(request) is HostStoreAllLanesRequestV1)
    return _obs_map((1, _LANE_ALL))


def decode_host_store_concurrency_read_request_v1(raw: bytes) -> HostStoreConcurrencyReadRequestV1:
    """读取唯一 lane 或全部配置 lane 的明确选择。

    Args:
        raw: 完整的规范请求。
    Returns:
        已验证的单一或全部查询。
    Raises:
        HostStoreOperationReadError: 非规范包、错 variant 或 lane 非法。
    """
    reader = _request_reader(raw)
    selection = reader.envelope(3)
    request: HostStoreConcurrencyReadRequestV1
    if selection == (3, _LANE_ONE):
        request = HostStoreOneLaneRequestV1(cast(str, reader.scalar(2)))
    else:
        reader.require(selection == (2, _LANE_ALL))
        request = HostStoreAllLanesRequestV1()
    reader.finish()
    encode_host_store_concurrency_read_request_v1(request)
    return request


def encode_host_store_pending_turn_read_request_v1(request: HostStorePendingTurnReadRequestV1) -> bytes:
    """编码精确待办 ID 或 session/scene 唯一键。

    Args:
        request: 已经完成 ingress 规范化的请求 variant。
    Returns:
        规范 V1 请求 CBOR。
    Raises:
        HostStoreOperationReadError: variant 或任何请求标识不成立。
    """
    if type(request) is HostStorePendingTurnIdRequestV1:
        _request_id(request.pending_turn_id, pending=True)
        return _obs_map((1, _PENDING_ID, request.pending_turn_id))
    if type(request) is not HostStorePendingSessionSceneRequestV1:
        raise HostStoreOperationReadError("INVALID_REQUEST")
    _request_id(request.session_id, pending=True)
    _request_id(request.scene_name, pending=True)
    return _obs_map((1, _PENDING_SESSION_SCENE, request.session_id, request.scene_name))


def decode_host_store_pending_turn_read_request_v1(raw: bytes) -> HostStorePendingTurnReadRequestV1:
    """读取精确待办 ID 或 session/scene 唯一键。

    Args:
        raw: 完整的规范请求。
    Returns:
        已验证的待办查询 variant。
    Raises:
        HostStoreOperationReadError: 非规范包、错 variant 或 ingress 值非法。
    """
    reader = _request_reader(raw)
    selection = reader.envelope(4)
    request: HostStorePendingTurnReadRequestV1
    if selection == (3, _PENDING_ID):
        request = HostStorePendingTurnIdRequestV1(cast(str, reader.scalar(2)))
    else:
        reader.require(selection == (4, _PENDING_SESSION_SCENE))
        request = HostStorePendingSessionSceneRequestV1(cast(str, reader.scalar(2)), cast(str, reader.scalar(3)))
    reader.finish()
    encode_host_store_pending_turn_read_request_v1(request)
    return request


def encode_host_store_pending_turn_list_request_v1(request: HostStorePendingTurnListRequestV1) -> bytes:
    """编码待办筛选项和精确布尔开关。

    Args:
        request: 已经完成 ingress 规范化的 filters。
    Returns:
        规范 V1 请求 CBOR。
    Raises:
        HostStoreOperationReadError: DTO、过滤值或开关非法。
    """
    _request_require(type(request) is HostStorePendingTurnListRequestV1)
    _request_id(request.session_id, nullable=True, pending=True)
    _request_id(request.scene_name, nullable=True, pending=True)
    _validate_enum(request.state, _PENDING_STATES, optional=True, error_code="INVALID_REQUEST")
    _request_require(type(request.resumable_only) is bool)
    return _obs_map((1, "FILTERED_PENDING", request.session_id, request.scene_name, request.state, request.resumable_only))


def decode_host_store_pending_turn_list_request_v1(raw: bytes) -> HostStorePendingTurnListRequestV1:
    """读取待办筛选项和精确布尔开关。

    Args:
        raw: 完整的规范请求。
    Returns:
        已验证的待办筛选 DTO。
    Raises:
        HostStoreOperationReadError: 非规范包、错形状或过滤值非法。
    """
    reader = _request_reader(raw)
    reader.require(reader.envelope(6) == (6, "FILTERED_PENDING"))
    request = HostStorePendingTurnListRequestV1(
        cast(_ObservationText, reader.scalar(2)),
        cast(_ObservationText, reader.scalar(3)),
        cast(_ObservationText, reader.scalar(4, text_cap=_OBSERVATION_SHORT_TEXT_CAP)),
        cast(bool, reader.scalar(5)),
    )
    reader.finish()
    encode_host_store_pending_turn_list_request_v1(request)
    return request


def _validate_enum(
    value: _ObservationText,
    options: tuple[str, ...],
    *,
    optional: bool = False,
    error_code: HostStoreOperationReadErrorCode = "SCHEMA_DRIFT",
) -> None:
    """核对普通观察 enum 闭集。

    Args:
        value: SQL 或 wire 的候选值。
        options: 此操作明确允许的文本项。
        optional: 此域是否允许 null。
        error_code: 枚举不符时的固定分类。
    Returns:
        无。
    Raises:
        HostStoreOperationReadError: 类型或值不属于闭集。
    """
    if value is None and optional:
        return
    if type(value) is not str or value not in options:
        raise HostStoreOperationReadError(error_code)


def _delivery_values(delivery: DeliveryContextV1) -> _DeliveryValues:
    """取得经过交付上下文合同检查的固定次序字段。

    Args:
        delivery: 观察上下文 DTO。
    Returns:
        八个在原字段序中的文本、bool 或 null。
    Raises:
        HostStoreOperationReadError: 上下文含错误类型或非规范取值。
    """
    _schema_require(type(delivery) is DeliveryContextV1)
    values = (
        delivery.delivery_channel, delivery.delivery_target, delivery.delivery_thread_id,
        delivery.delivery_group_id, delivery.interactive_key, delivery.chat_key, delivery.wechat_runtime_identity,
    )
    for value in values:
        _bounded_text(value, _OBSERVATION_LONG_TEXT_CAP, nullable=True, trimmed=True)
    _schema_require(delivery.filtered is None or type(delivery.filtered) is bool)
    return (*values, delivery.filtered)


def _read_delivery(reader: _ObservationReader) -> DeliveryContextV1:
    """读取完整交付上下文，未提供字段必须为 null。

    Args:
        reader: 当前响应的受限 CBOR 读取器。
    Returns:
        八个固定字段的上下文。
    Raises:
        HostStoreOperationReadError: 形状、键、取值或类型不准确。
    """
    reader.require(reader.count(5, 8) == 8)
    values = tuple(reader.scalar(key, text_cap=_OBSERVATION_LONG_TEXT_CAP) for key in range(8))
    delivery = DeliveryContextV1(*cast(_DeliveryValues, values))
    _delivery_values(delivery)
    return delivery


def _session_values(row: SessionReadRowV1) -> tuple[str, str, str, str | None, str, str]:
    """按原列次序核验 Session 普通观察值。

    Args:
        row: Session 观察行。
    Returns:
        六个固定标量。
    Raises:
        HostStoreOperationReadError: 观察值不能解释为合法记录。
    """
    _schema_require(type(row) is SessionReadRowV1)
    _bounded_text(row.session_id, _OBSERVATION_ID_CAP, identifier=True)
    _validate_enum(row.source, _SESSION_SOURCES)
    _validate_enum(row.state, _SESSION_STATES)
    _bounded_text(row.scene_name, _OBSERVATION_ID_CAP, nullable=True, allow_empty=True, identifier=True)
    _validate_observation_time(row.created_at)
    _validate_observation_time(row.last_activity_at)
    return row.session_id, row.source, row.state, row.scene_name, row.created_at, row.last_activity_at


def _encode_session_row(row: SessionReadRowV1) -> bytes:
    """编码七键原 Session 观察行。

    Args:
        row: 已取得的观察记录。
    Returns:
        完整规范单行 CBOR。
    Raises:
        HostStoreOperationReadError: 物理、DTO 或上下文字段漂移。
    """
    return _obs_map(_session_values(row), nested=_obs_map(_delivery_values(row.delivery)))


def _read_session_row(reader: _ObservationReader) -> SessionReadRowV1:
    """读取七键原 Session 观察行。

    Args:
        reader: 当前响应的受限 CBOR。
    Returns:
        经过完整类型检查的原行。
    Raises:
        HostStoreOperationReadError: 物理投影类型、字节或语义不符。
    """
    reader.require(reader.count(5, 7) == 7)
    row_values = tuple(reader.scalar(key, text_cap=cap) for key, cap in enumerate(
        (_OBSERVATION_ID_CAP, _OBSERVATION_SHORT_TEXT_CAP, _OBSERVATION_SHORT_TEXT_CAP,
         _OBSERVATION_ID_CAP, _OBSERVATION_SHORT_TEXT_CAP, _OBSERVATION_SHORT_TEXT_CAP),
    ))
    reader.key(6)
    row = SessionReadRowV1(*cast(tuple[str, str, str, str | None, str, str], row_values), _read_delivery(reader))
    _session_values(row)
    return row


def _pending_values(row: PendingTurnReadRowV1) -> tuple[str, str, str, str, str, bool, str]:
    """按原列次序核验待办摘要值和正文保留规则。

    Args:
        row: 实际摘要行。
    Returns:
        七个普通观察标量。
    Raises:
        HostStoreOperationReadError: ID、正文、bool 或状态不符合合同。
    """
    _schema_require(type(row) is PendingTurnReadRowV1)
    for value in (row.pending_turn_id, row.session_id, row.scene_name):
        _bounded_text(value, _OBSERVATION_ID_CAP, identifier=True)
    _bounded_text(row.user_text, _OBSERVATION_LONG_TEXT_CAP, allow_empty=True)
    _bounded_text(row.source_run_id, _OBSERVATION_ID_CAP, identifier=True)
    _schema_require(type(row.resumable) is bool)
    _validate_enum(row.state, _PENDING_STATES)
    return row.pending_turn_id, row.session_id, row.scene_name, row.user_text, row.source_run_id, row.resumable, row.state


def _encode_pending_row(row: PendingTurnReadRowV1) -> bytes:
    """编码八键原待办摘要。

    Args:
        row: 已取得的普通观察行。
    Returns:
        完整规范单行 CBOR。
    Raises:
        HostStoreOperationReadError: 行类型、标量或上下文字段漂移。
    """
    return _obs_map(_pending_values(row), nested=_obs_map(_delivery_values(row.delivery)))


def _read_pending_row(reader: _ObservationReader) -> PendingTurnReadRowV1:
    """读取八键原待办摘要。

    Args:
        reader: 当前响应的受限 CBOR。
    Returns:
        原普通观察行。
    Raises:
        HostStoreOperationReadError: 形状、字段类型或原 UTF-8 值错误。
    """
    reader.require(reader.count(5, 8) == 8)
    row_values = tuple(reader.scalar(key, text_cap=cap) for key, cap in enumerate(
        (_OBSERVATION_ID_CAP, _OBSERVATION_ID_CAP, _OBSERVATION_ID_CAP,
         _OBSERVATION_LONG_TEXT_CAP, _OBSERVATION_ID_CAP, _OBSERVATION_SHORT_TEXT_CAP, _OBSERVATION_SHORT_TEXT_CAP),
    ))
    reader.key(7)
    row = PendingTurnReadRowV1(
        *cast(tuple[str, str, str, str, str, bool, str], row_values),
        _read_delivery(reader),
    )
    _pending_values(row)
    return row


def _lane_values(row: LaneReadRowV1) -> tuple[str, int, int]:
    """验证 lane 及独立的配置上限和持久计数。

    Args:
        row: 一条 lane 观察行。
    Returns:
        标识、max_concurrent 和 active。
    Raises:
        HostStoreOperationReadError: 类型、标识或 uint 范围非法。
    """
    _schema_require(type(row) is LaneReadRowV1)
    _bounded_text(row.lane, _OBSERVATION_ID_CAP, identifier=True)
    _schema_require(_in_range(row.max_concurrent, 0, _I64_MAX) and _in_range(row.active, 0, _I64_MAX))
    return row.lane, row.max_concurrent, row.active


def _encode_lane_row(row: LaneReadRowV1) -> bytes:
    """编码三键 lane 观察行。

    Args:
        row: 普通 lane 观察行。
    Returns:
        完整规范单行 CBOR。
    Raises:
        HostStoreOperationReadError: lane 观察行不合法。
    """
    return _obs_map(_lane_values(row))


def _read_lane_row(reader: _ObservationReader) -> LaneReadRowV1:
    """读取三键 lane 观察行。

    Args:
        reader: 当前响应的受限 CBOR。
    Returns:
        真实配置上限和活动 permit 计数。
    Raises:
        HostStoreOperationReadError: 容器、字段类型或值非法。
    """
    reader.require(reader.count(5, 3) == 3)
    row = LaneReadRowV1(cast(str, reader.scalar(0)), cast(int, reader.scalar(1)), cast(int, reader.scalar(2)))
    _lane_values(row)
    return row


_ObservationRow = TypeVar("_ObservationRow", SessionReadRowV1, PendingTurnReadRowV1, LaneReadRowV1)


def _row_id(row: SessionReadRowV1 | PendingTurnReadRowV1 | LaneReadRowV1) -> str:
    """取经过该行 codec 核对的主 ID。

    Args:
        row: 已验证的原观察行。
    Returns:
        对应操作的精确主 ID。
    Raises:
        无。上游验证类型和值。
    """
    if isinstance(row, SessionReadRowV1):
        return row.session_id
    if isinstance(row, PendingTurnReadRowV1):
        return row.pending_turn_id
    return row.lane


def _accept_list_id(
    seen: set[str], value: str, *,
    previous_lane: bytes | None, ordered_lanes: bool,
) -> bytes | None:
    """观察列表主 ID 唯一，仅检查配置 lanes 的 UTF-8 排序。

    Args:
        seen: 同一列表已经验证的 ID。
        value: 当前经过类型检查的 ID。
        previous_lane: 上一个已验证 lane 的 UTF-8 字节。
        ordered_lanes: 当前顺序是否来自内存 lane 配置。
    Returns:
        当前 lane 字节，或适用于 SQLite 排序列表的 null。
    Raises:
        HostStoreOperationReadError: 重复 ID 或 lane 顺序错。
    """
    _schema_require(value not in seen)
    seen.add(value)
    if not ordered_lanes:
        return None
    encoded = value.encode("utf-8")
    _schema_require(previous_lane is None or previous_lane < encoded)
    return encoded


def _pack_observation_list(
    tag: str,
    records: Iterable[_ObservationRow],
    count: int,
    encode_row: Callable[[_ObservationRow], bytes],
) -> bytes:
    """按已知实际 count 流式生成 bounded canonical 列表。

    Args:
        tag: 该响应的固定 discriminator。
        records: 已经选中的结果，可是单行消费的物理迭代器。
        count: 同快照计数或不可变 DTO 的确切长度。
        encode_row: 对应原行的严格规范 codec。
    Returns:
        完整规范响应。
    Raises:
        HostStoreOperationReadError: 行或数量不自洽，或整体 count/bytes 超限。
    """
    if count > _OBSERVATION_LIST_CAP:
        raise HostStoreOperationReadError("INTERNAL_INTEGRITY")
    _schema_require(_in_range(count, 0, _OBSERVATION_LIST_CAP))
    start = b"\xa4" + _obs_map((1, tag))[1:] + b"\x02" + _header(4, count)
    end = b"\x03" + _header(0, count)
    with BytesIO() as output:
        output.write(start)
        seen: set[str] = set()
        previous_lane: bytes | None = None
        for row in records:
            _schema_require(len(seen) < count)
            encoded = encode_row(row)
            previous_lane = _accept_list_id(seen, _row_id(row), previous_lane=previous_lane, ordered_lanes=tag == _LANE_ALL)
            if output.tell() + len(encoded) + len(end) > _OBSERVATION_RESPONSE_CAP:
                raise HostStoreOperationReadError("INTERNAL_INTEGRITY")
            output.write(encoded)
            del encoded, row
        _schema_require(len(seen) == count)
        output.write(end)
        return output.getvalue()


def _unpack_observation_list(
    reader: _ObservationReader, tag: str, decode_row: Callable[[_ObservationReader], _ObservationRow],
) -> tuple[_ObservationRow, ...]:
    """读列表数组和 count 并检查既有顺序。

    Args:
        reader: 已验外层 map 和 tag 的受限读取器。
        tag: 已验证的 discriminator。
        decode_row: 当前操作的行 codec。
    Returns:
        保留原输入顺序的完整不可变结果。
    Raises:
        HostStoreOperationReadError: 行、元素数量、顺序或包尾不合法。
    """
    reader.key(2)
    count = reader.count(4, _OBSERVATION_LIST_CAP)
    seen: set[str] = set()
    previous_lane: bytes | None = None
    records: list[_ObservationRow] = []
    for _ in range(count):
        row = decode_row(reader)
        previous_lane = _accept_list_id(seen, _row_id(row), previous_lane=previous_lane, ordered_lanes=tag == _LANE_ALL)
        records.append(row)
    counted = reader.scalar(3)
    reader.require(type(counted) is int and counted == count)
    reader.finish()
    return tuple(records)


def _pack_observation_record(tag: str, encoded: bytes) -> bytes:
    """组装单记录响应并核对整包上限。

    Args:
        tag: 固定单记录响应 discriminator。
        encoded: 已验的单记录或 null CBOR。
    Returns:
        完整规范响应。
    Raises:
        HostStoreOperationReadError: 整包超过允许上限。
    """
    prefix = b"\xa3" + _obs_map((1, tag))[1:] + b"\x02"
    if len(prefix) + len(encoded) > _OBSERVATION_RESPONSE_CAP:
        raise HostStoreOperationReadError("INTERNAL_INTEGRITY")
    return prefix + encoded


def _read_record_header(raw: bytes, tag: str) -> _ObservationReader:
    """验证单记录响应包络至具体记录位置。

    Args:
        raw: 完整响应。
        tag: 当前操作的固定响应 discriminator。
    Returns:
        位于 record 或真实 null 之前的读取器。
    Raises:
        HostStoreOperationReadError: 包络、tag 或键错误。
    """
    reader = _response_reader(raw)
    reader.require(reader.envelope(3) == (3, tag))
    reader.key(2)
    return reader


def encode_host_store_session_read_response_v1(response: HostStoreSessionReadResponseV1) -> bytes:
    """编码一条普通观察记录或真实缺失。

    Args:
        response: 对应操作的精确响应 DTO。
    Returns:
        完整规范 V1 响应。
    Raises:
        HostStoreOperationReadError: DTO、记录或包络不合法。
    """
    _schema_require(type(response) is HostStoreSessionReadResponseV1)
    encoded = b"\xf6" if response.record is None else _encode_session_row(response.record)
    return _pack_observation_record("SESSION_RECORD", encoded)


def decode_host_store_session_read_response_v1(raw: bytes) -> HostStoreSessionReadResponseV1:
    """读取一条普通观察记录或真实缺失。

    Args:
        raw: 当前操作的完整响应字节。
    Returns:
        已验证的不可变 DTO。
    Raises:
        HostStoreOperationReadError: 包络、记录或字段不成立。
    """
    reader = _read_record_header(raw, "SESSION_RECORD")
    record = None if reader.is_null() else _read_session_row(reader)
    reader.finish()
    return HostStoreSessionReadResponseV1(record)


def encode_host_store_pending_turn_read_response_v1(response: HostStorePendingTurnReadResponseV1) -> bytes:
    """编码一条普通观察记录或真实缺失。

    Args:
        response: 对应操作的精确响应 DTO。
    Returns:
        完整规范 V1 响应。
    Raises:
        HostStoreOperationReadError: DTO、记录或包络不合法。
    """
    _schema_require(type(response) is HostStorePendingTurnReadResponseV1)
    encoded = b"\xf6" if response.record is None else _encode_pending_row(response.record)
    return _pack_observation_record("PENDING_SUMMARY", encoded)


def decode_host_store_pending_turn_read_response_v1(raw: bytes) -> HostStorePendingTurnReadResponseV1:
    """读取一条普通观察记录或真实缺失。

    Args:
        raw: 当前操作的完整响应字节。
    Returns:
        已验证的不可变 DTO。
    Raises:
        HostStoreOperationReadError: 包络、记录或字段不成立。
    """
    reader = _read_record_header(raw, "PENDING_SUMMARY")
    record = None if reader.is_null() else _read_pending_row(reader)
    reader.finish()
    return HostStorePendingTurnReadResponseV1(record)


def _pack_session_list_v1(records: Iterable[SessionReadRowV1], count: int) -> bytes:
    """以固定 tag 打包流式观察列表。

    Args:
        records: 已选记录。
        count: 同一快照或 DTO 的精确 count。
    Returns:
        完整、保序的规范列表响应。
    Raises:
        HostStoreOperationReadError: 记录、数量或资源边界错误。
    """
    return _pack_observation_list("SESSION_RECORDS", records, count, _encode_session_row)


def encode_host_store_session_list_response_v1(response: HostStoreSessionListResponseV1) -> bytes:
    """编码普通观察列表并保持原有结果顺序。

    Args:
        response: 对应操作的精确不可变列表 DTO。
    Returns:
        完整规范 V1 响应。
    Raises:
        HostStoreOperationReadError: DTO、记录、数量或尺寸错误。
    """
    _schema_require(type(response) is HostStoreSessionListResponseV1 and type(response.records) is tuple)
    return _pack_session_list_v1(response.records, len(response.records))


def decode_host_store_session_list_response_v1(raw: bytes) -> HostStoreSessionListResponseV1:
    """解码普通观察列表并保持原输入顺序。

    Args:
        raw: 当前操作的完整响应字节。
    Returns:
        已验证的不可变列表 DTO。
    Raises:
        HostStoreOperationReadError: 包络、记录、重复 ID 或数量漂移。
    """
    reader = _response_reader(raw)
    reader.require(reader.envelope(4) == (4, "SESSION_RECORDS"))
    return HostStoreSessionListResponseV1(_unpack_observation_list(reader, "SESSION_RECORDS", _read_session_row))


def _pack_pending_turn_list_v1(records: Iterable[PendingTurnReadRowV1], count: int) -> bytes:
    """以固定 tag 打包流式观察列表。

    Args:
        records: 已选记录。
        count: 同一快照或 DTO 的精确 count。
    Returns:
        完整、保序的规范列表响应。
    Raises:
        HostStoreOperationReadError: 记录、数量或资源边界错误。
    """
    return _pack_observation_list("PENDING_SUMMARIES", records, count, _encode_pending_row)


def encode_host_store_pending_turn_list_response_v1(response: HostStorePendingTurnListResponseV1) -> bytes:
    """编码普通观察列表并保持原有结果顺序。

    Args:
        response: 对应操作的精确不可变列表 DTO。
    Returns:
        完整规范 V1 响应。
    Raises:
        HostStoreOperationReadError: DTO、记录、数量或尺寸错误。
    """
    _schema_require(type(response) is HostStorePendingTurnListResponseV1 and type(response.records) is tuple)
    return _pack_pending_turn_list_v1(response.records, len(response.records))


def decode_host_store_pending_turn_list_response_v1(raw: bytes) -> HostStorePendingTurnListResponseV1:
    """解码普通观察列表并保持原输入顺序。

    Args:
        raw: 当前操作的完整响应字节。
    Returns:
        已验证的不可变列表 DTO。
    Raises:
        HostStoreOperationReadError: 包络、记录、重复 ID 或数量漂移。
    """
    reader = _response_reader(raw)
    reader.require(reader.envelope(4) == (4, "PENDING_SUMMARIES"))
    return HostStorePendingTurnListResponseV1(_unpack_observation_list(reader, "PENDING_SUMMARIES", _read_pending_row))


def _validate_lane_selection(selection: str, count: int) -> None:
    """核对 ONE/ALL 的 count 和闭合 discriminator。

    Args:
        selection: 已请求的 lane 选择。
        count: 响应记录数。
    Returns:
        无。
    Raises:
        HostStoreOperationReadError: 选择或 count 形状不一致。
    """
    _schema_require(type(selection) is str and selection in (_LANE_ONE, _LANE_ALL))
    _schema_require(selection != _LANE_ONE or count == 1)


def encode_host_store_concurrency_read_response_v1(response: HostStoreConcurrencyReadResponseV1) -> bytes:
    """编码 option 对应的真实 lane 观察行。

    Args:
        response: 服务于 ONE 或 ALL 的不可变响应 DTO。
    Returns:
        完整规范 V1 响应。
    Raises:
        HostStoreOperationReadError: 选项、顺序、重复 ID 或记录漂移。
    """
    _schema_require(type(response) is HostStoreConcurrencyReadResponseV1 and type(response.records) is tuple)
    count = len(response.records)
    _validate_lane_selection(response.selection, count)
    return _pack_observation_list(response.selection, response.records, count, _encode_lane_row)


def decode_host_store_concurrency_read_response_v1(raw: bytes) -> HostStoreConcurrencyReadResponseV1:
    """读取 ONE 或 ALL 的精确 lane 观察结果。

    Args:
        raw: 当前操作的完整响应字节。
    Returns:
        已验证的不可变响应 DTO。
    Raises:
        HostStoreOperationReadError: 选项、顺序、重复 ID 或记录漂移。
    """
    reader = _response_reader(raw)
    outer_size, selection = reader.envelope(4)
    reader.require(outer_size == 4 and selection in (_LANE_ONE, _LANE_ALL))
    records = _unpack_observation_list(reader, selection, _read_lane_row)
    _validate_lane_selection(selection, len(records))
    return HostStoreConcurrencyReadResponseV1(cast(Literal["ONE_LANE", "ALL_LANES"], selection), records)


_RUN_ID_EXACT = "EXACT_ID"
_RUN_FILTERED = "FILTERED"
_RUN_ACTIVE = "ACTIVE"
_RUN_ACTIVE_FOR_OWNER = "ACTIVE_FOR_OWNER"
_RUN_PENDING = "outcome_pending_commit"
_RUN_ACTIVE_STATES = ("created", "queued", "running")
_RUN_TERMINAL_STATES = ("succeeded", "failed", "cancelled", "unsettled")
_RUN_ORDINARY_STATES = (*_RUN_ACTIVE_STATES, *_RUN_TERMINAL_STATES)
_RUN_STATES = (*_RUN_ORDINARY_STATES, _RUN_PENDING)
_RUN_CANCEL_REASONS = ("user_cancelled", "timeout")
_RUN_CANCEL_LINEAGES = ("NONE", "V1", "LEGACY_TERMINAL")
_RUN_CANCEL_ID_CAP = 128
_RUN_ERROR_CAP = 65_536
_RUN_START_WIDTH = 8
_RUN_ROOT_WIDTH = 32
_RUN_ROWS_DOMAIN = b"DAYU_HOST_STORE_RUN_PUBLIC_ROWS_V1\0"
_RunScalar = str | int | bytes | None
HostStoreRunVisibilityV1 = Literal["ORDINARY", "PREPARATION", "OUTCOME_VISIBLE"]


@dataclass(frozen=True, slots=True)
class HostStoreRunReadRequestV1:
    """按原运行 ID 精确观察普通可见记录。"""

    run_id: str


@dataclass(frozen=True, slots=True)
class HostStoreRunListFilteredRequestV1:
    """各过滤条件独立可空的普通运行列表。"""

    session_id: str | None = None
    state: str | None = None
    service_type: str | None = None


@dataclass(frozen=True, slots=True)
class HostStoreRunListActiveRequestV1:
    """列出普通可见且满足原 ACTIVE 集的运行。"""


@dataclass(frozen=True, slots=True)
class HostStoreRunListActiveForOwnerRequestV1:
    """用实际原启动位型及 boot 字符串过滤指定 owner。"""

    owner_pid: int
    owner_start: bytes | None = None
    owner_boot: str | None = None


HostStoreRunListRequestV1 = (
    HostStoreRunListFilteredRequestV1 | HostStoreRunListActiveRequestV1 | HostStoreRunListActiveForOwnerRequestV1
)


@dataclass(frozen=True, slots=True)
class RunRecordV1:
    """公开精确十九列运行结果，保留已存原文本和 REAL 位型。"""

    run_id: str
    session_id: str | None
    service_type: str
    scene_name: str | None
    state: str
    created_at: str
    started_at: str | None
    completed_at: str | None
    error_summary: str | None
    cancel_requested_at: str | None
    cancel_requested_reason: str | None
    first_cancel_request_id: str | None
    cancel_request_lineage: str
    cancel_reason: str | None
    owner_pid: int
    owner_process_start_time: bytes | None
    owner_boot_id: str | None
    metadata_json: str
    row_version: int


@dataclass(frozen=True, slots=True)
class _RunObservationResponseV1:
    """两种操作共用的六字段无授权观察 body。"""

    rows: tuple[RunRecordV1, ...]
    row_root_sha256: bytes
    observed_writer_epoch: int
    observed_writer_root_sha256: bytes

    @property
    def count(self) -> int:
        """读取与实际 rows 一致的已测条数。

        Returns:
            当前按序结果的非负长度。
        Raises:
            无。
        """
        return len(self.rows)


@dataclass(frozen=True, slots=True)
class HostStoreRunReadResponseV1(_RunObservationResponseV1):
    """按 ID 读回的零或一条公开记录和 writer 观察。"""


@dataclass(frozen=True, slots=True)
class HostStoreRunListResponseV1(_RunObservationResponseV1):
    """在一次快照中按原生顺序读回的完整公开列表。"""


class _RunReader(_ObservationReader):
    """沿用观察键校验，只在 RUN 固定字段支持精确宽度 bstr。"""

    def fixed_bytes(self, key: int, width: int, *, nullable: bool = False) -> bytes | None:
        """读取 RUN 指定位置的有界 bstr。

        Args:
            key: 期望的唯一整数键。
            width: bstr 的字面宽度。
            nullable: 当前字段允许原 CBOR null。
        Returns:
            原 bstr 或 null。
        Raises:
            HostStoreOperationReadError: 键、类型、宽度或最短头不符。
        """
        self.key(key)
        if nullable and self.is_null():
            return None
        self.require(self.count(2, width) == width)
        return self._take(width)


def _run_map(values: tuple[_RunScalar, ...]) -> bytes:
    """编码 RUN 固定顺序的有限纯标量 map。

    Args:
        values: 已验 0 起始的原 RUN wire 字段。
    Returns:
        最短规范 map 字节。
    Raises:
        无。调用方先限定字段。
    """
    return _header(5, len(values)) + b"".join(
        bytes((i,)) + (_encode_scalar(value) if isinstance(value, bytes) else _obs_scalar(value))
        for i, value in enumerate(values)
    )


def _run_start_value(value: bytes | None, error_code: HostStoreOperationReadErrorCode) -> float | None:
    """从 exact big-endian binary64 取得原数值供真实 owner 比较。

    Args:
        value: RUN 所属的原 bstr8 或合法 null。
        error_code: 当前请求或物理响应的固定错误。
    Returns:
        原数值，保留实际符号零。
    Raises:
        HostStoreOperationReadError: 类型、宽度、有限性或非负性不成立。
    """
    if value is None:
        return None
    if not _is_bytes(value, _RUN_START_WIDTH):
        raise HostStoreOperationReadError(error_code)
    result = cast(float, unpack(">d", value)[0])
    if not isfinite(result) or result < 0:
        raise HostStoreOperationReadError(error_code)
    return result


def encode_host_store_run_read_request_v1(request: HostStoreRunReadRequestV1) -> bytes:
    """核对并编码 EXACT_ID 请求。

    Args:
        request: 精确 RUN_READ 请求。
    Returns:
        原规范 CBOR map。
    Raises:
        HostStoreOperationReadError: 请求类型或 ID 漂移。
    """
    _request_require(type(request) is HostStoreRunReadRequestV1)
    _request_id(request.run_id)
    return _run_map((1, _RUN_ID_EXACT, request.run_id))


def decode_host_store_run_read_request_v1(raw: bytes) -> HostStoreRunReadRequestV1:
    """严格解码 EXACT_ID，保留原 ID。

    Args:
        raw: 有界请求字节。
    Returns:
        验过的 EXACT_ID 请求。
    Raises:
        HostStoreOperationReadError: 请求字节或标识不合法。
    """
    reader = _RunReader(raw, error_code="INVALID_REQUEST")
    _request_require(type(raw) is bytes and len(raw) <= _OBSERVATION_REQUEST_CAP)
    _request_require(reader.envelope(3) == (3, _RUN_ID_EXACT))
    result = HostStoreRunReadRequestV1(cast(str, reader.scalar(2)))
    reader.finish()
    encode_host_store_run_read_request_v1(result)
    return result


def encode_host_store_run_list_request_v1(request: HostStoreRunListRequestV1) -> bytes:
    """核对三个 RUN_LIST 请求分支并按原字段编码。

    Args:
        request: 闭合列表请求。
    Returns:
        原序确定性 CBOR map。
    Raises:
        HostStoreOperationReadError: 分支、标识、PID 或 REAL 不合法。
    """
    if type(request) is HostStoreRunListActiveRequestV1:
        return _run_map((1, _RUN_ACTIVE))
    if type(request) is HostStoreRunListFilteredRequestV1:
        _request_id(request.session_id, nullable=True)
        _request_id(request.service_type, nullable=True)
        _request_require(request.state is None or (type(request.state) is str and request.state in _RUN_STATES))
        return _run_map((1, _RUN_FILTERED, request.session_id, request.state, request.service_type))
    if type(request) is not HostStoreRunListActiveForOwnerRequestV1:
        raise HostStoreOperationReadError("INVALID_REQUEST")
    _request_require(_in_range(request.owner_pid, 1, _I64_MAX))
    _run_start_value(request.owner_start, "INVALID_REQUEST")
    _request_id(request.owner_boot, nullable=True)
    return _run_map((1, _RUN_ACTIVE_FOR_OWNER, request.owner_pid, request.owner_start, request.owner_boot))


def decode_host_store_run_list_request_v1(raw: bytes) -> HostStoreRunListRequestV1:
    """严格解码三个闭合列表分支。

    Args:
        raw: 有界请求字节。
    Returns:
        验过的固定请求分支。
    Raises:
        HostStoreOperationReadError: 非规范原字节或字段。
    """
    _request_require(type(raw) is bytes and len(raw) <= _OBSERVATION_REQUEST_CAP)
    reader = _RunReader(raw, error_code="INVALID_REQUEST")
    size, kind = reader.envelope(5)
    result: HostStoreRunListRequestV1
    if (size, kind) == (2, _RUN_ACTIVE):
        result = HostStoreRunListActiveRequestV1()
    elif (size, kind) == (5, _RUN_FILTERED):
        result = HostStoreRunListFilteredRequestV1(
            cast(str | None, reader.scalar(2)),
            cast(str | None, reader.scalar(3, text_cap=_OBSERVATION_SHORT_TEXT_CAP)),
            cast(str | None, reader.scalar(4)),
        )
    elif (size, kind) == (5, _RUN_ACTIVE_FOR_OWNER):
        result = HostStoreRunListActiveForOwnerRequestV1(
            cast(int, reader.scalar(2)), reader.fixed_bytes(3, _RUN_START_WIDTH, nullable=True),
            cast(str | None, reader.scalar(4)),
        )
    else:
        raise HostStoreOperationReadError("INVALID_REQUEST")
    reader.finish()
    encode_host_store_run_list_request_v1(result)
    return result


def _validate_run_times(row: RunRecordV1) -> None:
    """校验原有区时间和实际状态约束，保持字面值不变。

    Args:
        row: 原公开十九列。
    Returns:
        无。
    Raises:
        HostStoreOperationReadError: 状态时间或时序不自洽。
    """
    for value in (row.created_at, row.started_at, row.completed_at, row.cancel_requested_at):
        if value is not None:
            _validate_observation_time(value)
    _schema_require(type(row.created_at) is str)
    _schema_require((row.state in _RUN_TERMINAL_STATES) == (row.completed_at is not None))
    if row.state in ("running", "failed", _RUN_PENDING):
        _schema_require(row.started_at is not None)
    if row.state in ("created", "queued"):
        _schema_require(row.started_at is None)
    try:
        created = datetime.fromisoformat(row.created_at)
        started = datetime.fromisoformat(row.started_at) if row.started_at is not None else None
        completed = datetime.fromisoformat(row.completed_at) if row.completed_at is not None else None
        cancel = datetime.fromisoformat(row.cancel_requested_at) if row.cancel_requested_at is not None else None
        _schema_require(started is None or started >= created)
        _schema_require(completed is None or completed >= (started or created))
        _schema_require(cancel is None or (cancel >= created and (completed is None or cancel <= completed)))
    except (OverflowError, ValueError) as error:
        if isinstance(error, HostStoreOperationReadError):
            raise
        raise HostStoreOperationReadError("SCHEMA_DRIFT") from None


def _validate_run_row(row: RunRecordV1) -> None:
    """验证完整公开记录的字段及其原 V3 关系。

    Args:
        row: 已构造的公开 RUN 原行，无内部可见性。
    Returns:
        无。
    Raises:
        HostStoreOperationReadError: 原类型、状态、取消谱系或 JSON 不成立。
    """
    _schema_require(type(row) is RunRecordV1)
    for value in (row.run_id, row.service_type):
        _bounded_text(value, _OBSERVATION_ID_CAP, identifier=True)
    for value in (row.session_id, row.scene_name, row.owner_boot_id):
        _bounded_text(value, _OBSERVATION_ID_CAP, nullable=True, identifier=True)
    _bounded_text(row.error_summary, _RUN_ERROR_CAP, nullable=True, allow_empty=True)
    _bounded_text(row.first_cancel_request_id, _RUN_CANCEL_ID_CAP, nullable=True, identifier=True)
    _schema_require(type(row.state) is str and row.state in _RUN_STATES)
    _schema_require(type(row.cancel_request_lineage) is str and row.cancel_request_lineage in _RUN_CANCEL_LINEAGES)
    for value in (row.cancel_requested_reason, row.cancel_reason):
        _schema_require(value is None or (type(value) is str and value in _RUN_CANCEL_REASONS))
    requested = row.cancel_requested_at is not None and row.cancel_requested_reason is not None
    if row.cancel_request_lineage == "NONE":
        _schema_require(row.cancel_requested_at is None and row.cancel_requested_reason is None and row.first_cancel_request_id is None)
    elif row.cancel_request_lineage == "V1":
        _schema_require(requested and row.first_cancel_request_id is not None)
    else:
        _schema_require(requested and row.first_cancel_request_id is None and row.state in _RUN_TERMINAL_STATES)
    _schema_require(row.state == "cancelled" or row.cancel_reason is None)
    _schema_require(_in_range(row.owner_pid, 1, _I64_MAX) and _in_range(row.row_version, 0, _I64_MAX))
    _run_start_value(row.owner_process_start_time, "SCHEMA_DRIFT")
    _validate_run_times(row)
    _bounded_text(row.metadata_json, _OBSERVATION_LONG_TEXT_CAP)
    _read_delivery_metadata(row.metadata_json)


def _encode_run_row(row: RunRecordV1) -> bytes:
    """按原 DDL 顺序验证并编码十九列。

    Args:
        row: 一个公开运行记录。
    Returns:
        精确十九键规范 map。
    Raises:
        HostStoreOperationReadError: 原物理投影或 wire 语义错。
    """
    _validate_run_row(row)
    return _run_map((
        row.run_id, row.session_id, row.service_type, row.scene_name, row.state, row.created_at, row.started_at,
        row.completed_at, row.error_summary, row.cancel_requested_at, row.cancel_requested_reason,
        row.first_cancel_request_id, row.cancel_request_lineage, row.cancel_reason, row.owner_pid,
        row.owner_process_start_time, row.owner_boot_id, row.metadata_json, row.row_version,
    ))


def _read_run_row(reader: _RunReader) -> RunRecordV1:
    """消费且验证一个有界且严格定序的 RUN 记录。

    Args:
        reader: 位于下一原行开头的响应读取器。
    Returns:
        验过的公开原字段。
    Raises:
        HostStoreOperationReadError: 字段不规范或原行不成立。
    """
    reader.require(reader.count(5, 19) == 19)
    row = RunRecordV1(
        cast(str, reader.scalar(0)), cast(str | None, reader.scalar(1)), cast(str, reader.scalar(2)),
        cast(str | None, reader.scalar(3)), cast(str, reader.scalar(4, text_cap=_OBSERVATION_SHORT_TEXT_CAP)),
        cast(str, reader.scalar(5, text_cap=_OBSERVATION_SHORT_TEXT_CAP)),
        cast(str | None, reader.scalar(6, text_cap=_OBSERVATION_SHORT_TEXT_CAP)),
        cast(str | None, reader.scalar(7, text_cap=_OBSERVATION_SHORT_TEXT_CAP)),
        cast(str | None, reader.scalar(8, text_cap=_RUN_ERROR_CAP)),
        cast(str | None, reader.scalar(9, text_cap=_OBSERVATION_SHORT_TEXT_CAP)),
        cast(str | None, reader.scalar(10, text_cap=_OBSERVATION_SHORT_TEXT_CAP)),
        cast(str | None, reader.scalar(11, text_cap=_RUN_CANCEL_ID_CAP)),
        cast(str, reader.scalar(12, text_cap=_OBSERVATION_SHORT_TEXT_CAP)),
        cast(str | None, reader.scalar(13, text_cap=_OBSERVATION_SHORT_TEXT_CAP)),
        cast(int, reader.scalar(14)), reader.fixed_bytes(15, _RUN_START_WIDTH, nullable=True),
        cast(str | None, reader.scalar(16)), cast(str, reader.scalar(17, text_cap=_OBSERVATION_LONG_TEXT_CAP)),
        cast(int, reader.scalar(18)),
    )
    _validate_run_row(row)
    return row


def _validate_run_observation(epoch: int, writer_root: bytes) -> None:
    """验证现有 writer 观测的形状而非激活资格。

    Args:
        epoch: 同一 read snapshot 的原 writer epoch。
        writer_root: 同一行的原 receipt-chain head。
    Returns:
        无。
    Raises:
        HostStoreOperationReadError: 原形状或 epoch0 头有漂移。
    """
    _schema_require(_in_range(epoch, 0, _I64_MAX) and _is_bytes(writer_root, _RUN_ROOT_WIDTH))
    _schema_require(epoch != 0 or writer_root == _ZERO_HASH)


def _run_rows_root(count: int, array: memoryview) -> bytes:
    """以固定域和精确 array 字节计算公开行根。

    Args:
        count: 已验证的同一 array 条数。
        array: 唯一 buffer 中的完整规范 array。
    Returns:
        32 字节公开根。
    Raises:
        无。上游限定大小。
    """
    digest = sha256(_RUN_ROWS_DOMAIN + count.to_bytes(8, "big") + len(array).to_bytes(8, "big"))
    digest.update(array)
    return digest.digest()


def _accept_run_order(seen: set[str], previous: str | None, row: RunRecordV1) -> str:
    """核对唯一 ID 与公共可验证的日期原文降序。

    Args:
        seen: 前序已核的唯一行 ID 集。
        previous: 前一行原 ASCII 日期文本。
        row: 当前已验证运行记录。
    Returns:
        当前日期文本供下次检查。
    Raises:
        HostStoreOperationReadError: 日期重排或重复 ID。
    """
    _schema_require(row.run_id not in seen and (previous is None or previous >= row.created_at))
    seen.add(row.run_id)
    return row.created_at


def _pack_run_observation_v1(
    rows: Iterable[RunRecordV1], count: int, epoch: int, writer_root: bytes,
    *, maximum: int, expected_root: bytes | None = None,
) -> bytes:
    """逐行有界编码真正公开的完整响应并计算根。

    Args:
        rows: 同一 snapshot 的公开行或已构造的不可变序列。
        count: 同条件同 snapshot 的有界 count。
        epoch: 原 writer epoch。
        writer_root: 原 receipt chain head。
        maximum: 当前操作的最大条数。
        expected_root: 调用公开响应 encoder 时必须核对的原根。
    Returns:
        未截断且已验证的回复字节。
    Raises:
        HostStoreOperationReadError: 形状、顺序、根漂移或结果超限。
    """
    if type(count) is int and count > _OBSERVATION_LIST_CAP:
        raise HostStoreOperationReadError("INTERNAL_INTEGRITY")
    _schema_require(_in_range(count, 0, maximum))
    _validate_run_observation(epoch, writer_root)
    footer = b"\x04" + _encode_scalar(epoch) + b"\x05" + _encode_scalar(writer_root)
    root_prefix = b"\x03" + _header(2, _RUN_ROOT_WIDTH)
    suffix_size = len(root_prefix) + _RUN_ROOT_WIDTH + len(footer)
    with BytesIO() as output:
        output.write(b"\xa6\x00\x01\x01" + _encode_scalar(count) + b"\x02")
        array_start = output.tell()
        output.write(_header(4, count))
        seen: set[str] = set()
        previous: str | None = None
        for row in rows:
            _schema_require(len(seen) < count)
            encoded = _encode_run_row(row)
            previous = _accept_run_order(seen, previous, row)
            if output.tell() + len(encoded) + suffix_size > _OBSERVATION_RESPONSE_CAP:
                raise HostStoreOperationReadError("INTERNAL_INTEGRITY")
            output.write(encoded)
            del encoded, row
        _schema_require(len(seen) == count)
        with output.getbuffer() as view, view[array_start:] as array:
            root = _run_rows_root(count, array)
        _schema_require(expected_root is None or (_is_bytes(expected_root, _RUN_ROOT_WIDTH) and expected_root == root))
        output.write(root_prefix + root + footer)
        return output.getvalue()


def _decode_run_observation_v1(
    raw: bytes, maximum: int,
) -> tuple[tuple[RunRecordV1, ...], bytes, int, bytes]:
    """解码精确共同 envelope，用原数组跨度重算公开根。

    Args:
        raw: 唯一有界响应字节。
        maximum: 当前 operation 的最大条数。
    Returns:
        全部实际 rows、根、writer epoch 及 receipt-chain head。
    Raises:
        HostStoreOperationReadError: 结构错、行漂移、根错或资源越界。
    """
    _schema_require(type(raw) is bytes)
    if len(raw) > _OBSERVATION_RESPONSE_CAP:
        raise HostStoreOperationReadError("INTERNAL_INTEGRITY")
    reader = _RunReader(raw)
    version_ok = reader.count(5, 6) == 6
    version = reader.scalar(0)
    _schema_require(version_ok and type(version) is int and version == 1)
    count = reader.scalar(1)
    _schema_require(type(count) is int)
    count = cast(int, count)
    if count > _OBSERVATION_LIST_CAP:
        raise HostStoreOperationReadError("INTERNAL_INTEGRITY")
    _schema_require(0 <= count <= maximum)
    reader.key(2)
    array_start = reader.offset
    _schema_require(reader.count(4, maximum) == count)
    seen: set[str] = set()
    previous: str | None = None
    rows: list[RunRecordV1] = []
    for _ in range(count):
        row = _read_run_row(reader)
        previous = _accept_run_order(seen, previous, row)
        rows.append(row)
    array_end = reader.offset
    root = cast(bytes, reader.fixed_bytes(3, _RUN_ROOT_WIDTH))
    epoch = cast(int, reader.scalar(4))
    writer_root = cast(bytes, reader.fixed_bytes(5, _RUN_ROOT_WIDTH))
    reader.finish()
    _validate_run_observation(epoch, writer_root)
    with memoryview(raw) as view, view[array_start:array_end] as array:
        _schema_require(root == _run_rows_root(count, array))
    return tuple(rows), root, epoch, writer_root


def encode_host_store_run_read_response_v1(response: HostStoreRunReadResponseV1) -> bytes:
    """核对并编码精确单行读回。

    Args:
        response: 同快照的不可变 RUN_READ 响应。
    Returns:
        规范六键响应。
    Raises:
        HostStoreOperationReadError: 类型、根或内容不合。
    """
    _schema_require(type(response) is HostStoreRunReadResponseV1 and type(response.rows) is tuple)
    _schema_require(_is_bytes(response.row_root_sha256, _RUN_ROOT_WIDTH))
    return _pack_run_observation_v1(
        response.rows, response.count, response.observed_writer_epoch, response.observed_writer_root_sha256,
        maximum=1, expected_root=response.row_root_sha256,
    )


def decode_host_store_run_read_response_v1(raw: bytes) -> HostStoreRunReadResponseV1:
    """从原精确 bytes 解码零或一条记录及 observation。

    Args:
        raw: 有界 RUN_READ 回复。
    Returns:
        已验公开响应。
    Raises:
        HostStoreOperationReadError: 行数、元数据或摘要不合。
    """
    return HostStoreRunReadResponseV1(*_decode_run_observation_v1(raw, 1))


def encode_host_store_run_list_response_v1(response: HostStoreRunListResponseV1) -> bytes:
    """核对并编码完整 RUN_LIST 回复。

    Args:
        response: 按 SQLite 原顺序的不可变列表及同快照观察。
    Returns:
        不截断的规范六键响应。
    Raises:
        HostStoreOperationReadError: 类型、根、内容或容量不合。
    """
    _schema_require(type(response) is HostStoreRunListResponseV1 and type(response.rows) is tuple)
    _schema_require(_is_bytes(response.row_root_sha256, _RUN_ROOT_WIDTH))
    return _pack_run_observation_v1(
        response.rows, response.count, response.observed_writer_epoch, response.observed_writer_root_sha256,
        maximum=_OBSERVATION_LIST_CAP, expected_root=response.row_root_sha256,
    )


def decode_host_store_run_list_response_v1(raw: bytes) -> HostStoreRunListResponseV1:
    """解码保留完整原顺序及观察的严格 RUN_LIST 回复。

    Args:
        raw: 有界 RUN_LIST 回复。
    Returns:
        已验公开列表。
    Raises:
        HostStoreOperationReadError: 规范形状、根或上线不合。
    """
    return HostStoreRunListResponseV1(*_decode_run_observation_v1(raw, _OBSERVATION_LIST_CAP))


_RUN_CANCEL_OPERATION = "RUN_CANCEL_REQUEST_V1"
_RUN_CANCEL_PEER = "HOST_RUNTIME"
_RUN_CANCEL_PURPOSE = "RUN_CANCEL"
_RUN_CANCEL_CAPABILITY = "RUN_CANCEL_REQUEST"
_RUN_CANCEL_KEY_DOMAIN = b"DAYU_HOST_STORE_RUN_CANCEL_SEMANTIC_KEY_V1\0"
_RUN_PHYSICAL_ROWS_DOMAIN = b"DAYU_HOST_STORE_RUN_PHYSICAL_ROWS_V1\0"
_RUN_CANCEL_INLINE_CAP = 65_536
_RUN_CANCEL_RESULT_CAP = 33_688_579
_RUN_CANCEL_FIRST_TAG = "FIRST_REQUEST_APPLIED"
_RUN_CANCEL_RESULT_HEADER = b"\xa5\x00"
_RUN_CANCEL_RESULT_MIDDLE = b"\x01" + _obs_scalar(_RUN_CANCEL_FIRST_TAG) + b"\x02\xf5\x03"
_RUN_CANCEL_POST_KEY = b"\x04"
_RUN_PHYSICAL_ORDINARY_FIELD = b"\x13" + _obs_scalar("ORDINARY")
_RUN_CANCEL_CLOCK_MAX = 253_402_300_799_999_999
_RUN_CANCEL_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_RUN_CANCEL_UTC = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{6}Z")
_RunCancelObservation = Literal["TERMINAL_OBSERVED", "ALREADY_REQUESTED_SAME_REASON", "RUN_CANCEL_REQUEST_CONFLICT"]


class HostStoreRunCancelIdentityError(ValueError):
    """表示预期前驱冲突或原首办回执匹配失败。"""

    def __init__(self, code: Literal["IDENTITY_CONFLICT", "RUN_CANCEL_FIRST_REQUEST_IDENTITY_INVALID"]) -> None:
        """只暴露闭合诊断值。

        Args:
            code: 本操作的固定失败分类。
        Returns:
            无。
        Raises:
            无。
        """
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class HostStoreRunCancelRequestV1:
    """原取消申请的五项业务字段，无调用者授权数据。"""

    run_id: str
    expected_state: str
    expected_row_version: int
    request_id: str
    first_cancel_reason: str


@dataclass(frozen=True, slots=True)
class _RunCancelUnavailableV1:
    """同一内部不可用结果，无原行或存在证明。"""

    kind: Literal["UNAVAILABLE"] = field(default="UNAVAILABLE", init=False)


@dataclass(frozen=True, slots=True)
class _RunCancelObservationV1:
    """无需新持久化的当前普通行观察。"""

    kind: _RunCancelObservation
    current: RunRecordV1 = field(repr=False)
    row_root_sha256: bytes
    applied: Literal[False] = field(default=False, init=False)


@dataclass(frozen=True, slots=True)
class _RunCancelOriginalRequiredV1:
    """仅标识需要查验原回执的请求与当前普通行。"""

    request: HostStoreRunCancelRequestV1
    current: RunRecordV1 = field(repr=False)
    visibility: HostStoreRunVisibilityV1
    kind: Literal["REQUIRE_ORIGINAL_RECEIPT"] = field(default="REQUIRE_ORIGINAL_RECEIPT", init=False)


@dataclass(frozen=True, slots=True)
class _RunCancelFirstCandidateV1:
    """通过纯业务前驱判断、尚未提交的普通行候选。"""

    request: HostStoreRunCancelRequestV1
    before: RunRecordV1 = field(repr=False)
    visibility: HostStoreRunVisibilityV1
    kind: Literal["FIRST_CANDIDATE"] = field(default="FIRST_CANDIDATE", init=False)


_RunCancelDecisionV1 = (
    _RunCancelUnavailableV1 | _RunCancelObservationV1 | _RunCancelOriginalRequiredV1 | _RunCancelFirstCandidateV1
)


@dataclass(frozen=True, slots=True)
class HostStoreRunCancelFirstResultV1:
    """首办完整的相邻两条公开 RUN 像。"""

    before: RunRecordV1 = field(repr=False)
    after: RunRecordV1 = field(repr=False)


@dataclass(frozen=True, slots=True)
class _RunCancelFirstPlanV1:
    """交中央 owner 验证的业务材料，无回执序号、epoch 或提交身份。"""

    result: HostStoreRunCancelFirstResultV1
    canonical_request_bytes: bytes = field(repr=False)
    request_sha256: bytes
    semantic_key_sha256: bytes
    canonical_result_bytes: bytes = field(repr=False)
    result_sha256: bytes
    pre_business_root_sha256: bytes
    post_business_root_sha256: bytes
    committed_at_utc_us: int


def _run_cancel_request_values(request: HostStoreRunCancelRequestV1) -> tuple[_RunScalar, ...]:
    """校验客户端原申请并投影规范键序。

    Args:
        request: 客户端五字段取消请求。
    Returns:
        含 schema 版本的六项规范值。
    Raises:
        HostStoreOperationReadError: 字段类型、枚举或长度无效。
    """
    _request_require(type(request) is HostStoreRunCancelRequestV1)
    _request_id(request.run_id)
    _bounded_text(request.request_id, _RUN_CANCEL_ID_CAP, identifier=True, error_code="INVALID_REQUEST")
    _request_require(type(request.expected_state) is str and request.expected_state in _RUN_ORDINARY_STATES)
    _request_require(_in_range(request.expected_row_version, 0, _I64_MAX))
    _request_require(type(request.first_cancel_reason) is str and request.first_cancel_reason in _RUN_CANCEL_REASONS)
    return (1, request.run_id, request.expected_state, request.expected_row_version, request.request_id, request.first_cancel_reason)


def encode_host_store_run_cancel_request_v1(request: HostStoreRunCancelRequestV1) -> bytes:
    """编码无授权附录的原取消申请。

    Args:
        request: 五项原业务字段。
    Returns:
        有界规范 CBOR。
    Raises:
        HostStoreOperationReadError: 请求形状或字段无效。
    """
    return _run_map(_run_cancel_request_values(request))


def _read_run_cancel_request(reader: _RunReader, count: int) -> HostStoreRunCancelRequestV1:
    """读取两种取消请求共享的六键前缀。

    Args:
        reader: 已校验包大小的 RUN 读取器。
        count: 当前操作的总键数。
    Returns:
        已验证原业务字段。
    Raises:
        HostStoreOperationReadError: 键或请求语义无效。
    """
    reader.require(reader.count(5, count) == count)
    version = reader.scalar(0)
    reader.require(type(version) is int and version == 1)
    request = HostStoreRunCancelRequestV1(
        cast(str, reader.scalar(1)), cast(str, reader.scalar(2, text_cap=_OBSERVATION_SHORT_TEXT_CAP)),
        cast(int, reader.scalar(3)), cast(str, reader.scalar(4, text_cap=_RUN_CANCEL_ID_CAP)),
        cast(str, reader.scalar(5, text_cap=_OBSERVATION_SHORT_TEXT_CAP)),
    )
    _run_cancel_request_values(request)
    return request


def decode_host_store_run_cancel_request_v1(raw: bytes) -> HostStoreRunCancelRequestV1:
    """从完整规范客户端申请恢复五个业务字段。

    Args:
        raw: 有界原 CBOR 申请。
    Returns:
        已验证的取消申请。
    Raises:
        HostStoreOperationReadError: 长度、字段或规范形状失效。
    """
    _request_require(type(raw) is bytes and len(raw) <= _OBSERVATION_REQUEST_CAP)
    reader = _RunReader(raw, error_code="INVALID_REQUEST")
    request = _read_run_cancel_request(reader, 6)
    reader.finish()
    return request


def _encode_run_cancel_request_context(request: HostStoreRunCancelRequestV1, build_sha256: bytes) -> bytes:
    """编码纯首办请求字节和固定运行方附录。

    Args:
        request: 已核的五字段申请。
        build_sha256: 上游传入的32字节 build 值，本函数不赋予授权。
    Returns:
        供比较和散列的十键原请求。
    Raises:
        HostStoreOperationReadError: 请求或附录形状无效。
    """
    _request_require(_is_bytes(build_sha256, _RUN_ROOT_WIDTH))
    return _run_map((*_run_cancel_request_values(request), _RUN_CANCEL_PEER, build_sha256, _RUN_CANCEL_PURPOSE, _RUN_CANCEL_CAPABILITY))


def _decode_run_cancel_request_context(raw: bytes) -> tuple[HostStoreRunCancelRequestV1, bytes]:
    """严格恢复十键纯请求材料。

    Args:
        raw: 限定范围的原规范请求字节。
    Returns:
        原申请与 build 字节，不携带权限。
    Raises:
        HostStoreOperationReadError: 类型、附录或末尾有漂移。
    """
    _request_require(type(raw) is bytes and len(raw) <= _OBSERVATION_REQUEST_CAP)
    reader = _RunReader(raw, error_code="INVALID_REQUEST")
    request = _read_run_cancel_request(reader, 10)
    reader.require(reader.scalar(6) == _RUN_CANCEL_PEER)
    build = cast(bytes, reader.fixed_bytes(7, _RUN_ROOT_WIDTH))
    reader.require(reader.scalar(8) == _RUN_CANCEL_PURPOSE and reader.scalar(9) == _RUN_CANCEL_CAPABILITY)
    reader.finish()
    return request, build


def _run_cancel_semantic_key(request: HostStoreRunCancelRequestV1) -> bytes:
    """计算同一 run 与 request ID 的固定查找身份。

    Args:
        request: 先验的原取消请求。
    Returns:
        frame 的32字节 SHA-256。
    Raises:
        HostStoreOperationReadError: 请求形状无效。
    """
    _run_cancel_request_values(request)
    body = _run_map((1, _RUN_CANCEL_OPERATION, request.run_id, request.request_id))
    return sha256(_RUN_CANCEL_KEY_DOMAIN + len(body).to_bytes(8, "big") + body).digest()


def _classify_sessionless_run_cancel_v1(
    request: HostStoreRunCancelRequestV1, current: RunRecordV1 | None, visibility: HostStoreRunVisibilityV1 | None,
) -> _RunCancelDecisionV1:
    """用纯前驱判定执行原取消分支优先级。

    Args:
        request: 原客户端申请。
        current: 调用方限定快照中的原行或空。
        visibility: 与原行成对的私有可见性。
    Returns:
        仅用于 owner 后续处理的判定材料。
    Raises:
        HostStoreOperationReadError: 请求或原行有漂移。
        HostStoreRunCancelIdentityError: 活跃前驱与申请不匹配。
    """
    _run_cancel_request_values(request)
    if current is None:
        _schema_require(visibility is None)
        return _RunCancelUnavailableV1()
    _schema_require(type(current) is RunRecordV1 and type(visibility) is str
                    and visibility in ("ORDINARY", "PREPARATION", "OUTCOME_VISIBLE"))
    if visibility != "ORDINARY" or current.session_id is not None:
        return _RunCancelUnavailableV1()
    _validate_run_row(current)
    _schema_require(current.run_id == request.run_id and current.state != _RUN_PENDING)
    if current.cancel_request_lineage == "V1" and current.first_cancel_request_id == request.request_id:
        return _RunCancelOriginalRequiredV1(request, current, visibility)
    if current.state in _RUN_TERMINAL_STATES:
        kind: _RunCancelObservation = "TERMINAL_OBSERVED"
    elif current.cancel_request_lineage == "V1":
        kind = (
            "ALREADY_REQUESTED_SAME_REASON" if current.cancel_requested_reason == request.first_cancel_reason
            else "RUN_CANCEL_REQUEST_CONFLICT"
        )
    else:
        if (current.state, current.row_version) != (request.expected_state, request.expected_row_version) or current.row_version == _I64_MAX:
            raise HostStoreRunCancelIdentityError("IDENTITY_CONFLICT")
        return _RunCancelFirstCandidateV1(request, current, visibility)
    encoded = b"\x81" + _encode_run_row(current)
    return _RunCancelObservationV1(kind, current, _run_rows_root(1, memoryview(encoded)))


def _run_cancel_timestamp(utc_us: int) -> str:
    """从精确的整数样本生成唯一首次取消时间字面值。

    Args:
        utc_us: 自 Unix epoch 起的正 UTC 微秒。
    Returns:
        固定27字节 UTC Z 文本。
    Raises:
        HostStoreOperationReadError: 时间样本不在合法范围。
    """
    _schema_require(_in_range(utc_us, 1, _RUN_CANCEL_CLOCK_MAX))
    return (_RUN_CANCEL_EPOCH + timedelta(microseconds=utc_us)).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _validate_run_cancel_first_result(result: HostStoreRunCancelFirstResultV1) -> None:
    """核验完整相邻行只按原首次取消规则改变。

    Args:
        result: 前后完整十九列。
    Returns:
        无。
    Raises:
        HostStoreOperationReadError: 形状、原值、时间或业务关系无效。
    """
    _schema_require(type(result) is HostStoreRunCancelFirstResultV1)
    before, after = result.before, result.after
    _validate_run_row(before)
    _validate_run_row(after)
    timestamp = after.cancel_requested_at
    _schema_require(
        before.state in _RUN_ACTIVE_STATES and before.cancel_request_lineage == "NONE"
        and after.cancel_request_lineage == "V1" and timestamp is not None
        and _RUN_CANCEL_UTC.fullmatch(timestamp) is not None and timestamp > "1970-01-01T00:00:00.000000Z"
        and after == replace(
            before, cancel_requested_at=timestamp, cancel_requested_reason=after.cancel_requested_reason,
            first_cancel_request_id=after.first_cancel_request_id, cancel_request_lineage="V1", row_version=before.row_version + 1,
        )
    )


def encode_host_store_run_cancel_first_result_v1(result: HostStoreRunCancelFirstResultV1) -> bytes:
    """编码首办两个完整 RUN 像，版本随最终字节宽度唯一确定。

    Args:
        result: 完整、相邻且没有丢字段的前后像。
    Returns:
        精确完整逻辑结果字节。
    Raises:
        HostStoreOperationReadError: 前后业务关系或大小不成立。
    """
    _validate_run_cancel_first_result(result)
    before, after = _encode_run_row(result.before), _encode_run_row(result.after)
    size = (len(_RUN_CANCEL_RESULT_HEADER) + 1 + len(_RUN_CANCEL_RESULT_MIDDLE)
            + len(before) + len(_RUN_CANCEL_POST_KEY) + len(after))
    _schema_require(size <= _RUN_CANCEL_RESULT_CAP)
    discriminator = b"\x01" if size <= _RUN_CANCEL_INLINE_CAP else b"\x02"
    return b"".join((_RUN_CANCEL_RESULT_HEADER, discriminator, _RUN_CANCEL_RESULT_MIDDLE, before, _RUN_CANCEL_POST_KEY, after))


def decode_host_store_run_cancel_first_result_v1(raw: bytes) -> HostStoreRunCancelFirstResultV1:
    """恢复完整两行，按总长验证唯一逻辑版本。

    Args:
        raw: 有界确定性结果字节。
    Returns:
        无授权含义的不可变前后像。
    Raises:
        HostStoreOperationReadError: 格式、版本、长度或业务关系无效。
    """
    _schema_require(type(raw) is bytes and len(raw) <= _RUN_CANCEL_RESULT_CAP)
    discriminator = b"\x01" if len(raw) <= _RUN_CANCEL_INLINE_CAP else b"\x02"
    prefix = _RUN_CANCEL_RESULT_HEADER + discriminator + _RUN_CANCEL_RESULT_MIDDLE
    _schema_require(raw.startswith(prefix))
    reader = _RunReader(raw, offset=len(prefix))
    before = _read_run_row(reader)
    reader.key(4)
    after = _read_run_row(reader)
    reader.finish()
    result = HostStoreRunCancelFirstResultV1(before, after)
    _validate_run_cancel_first_result(result)
    return result


def _run_cancel_physical_root(row: RunRecordV1) -> bytes:
    """计算单条完整二十键 ORDINARY 前后像根。

    Args:
        row: 一条合法的公开十九列原行。
    Returns:
        独立域下的物理行根摘要。
    Raises:
        HostStoreOperationReadError: 原行不合规范。
    """
    raw = _encode_run_row(row)
    array_size = 1 + len(raw) + len(_RUN_PHYSICAL_ORDINARY_FIELD)
    digest = sha256(_RUN_PHYSICAL_ROWS_DOMAIN + (1).to_bytes(8, "big") + array_size.to_bytes(8, "big"))
    digest.update(b"\x81\xb4")
    digest.update(memoryview(raw)[1:])
    digest.update(_RUN_PHYSICAL_ORDINARY_FIELD)
    return digest.digest()


def _plan_run_cancel_first_v1(
    candidate: _RunCancelFirstCandidateV1, utc_us: int, build_sha256: bytes,
) -> _RunCancelFirstPlanV1:
    """从纯候选和给定时间构造完整原子写入所需的材料。

    Args:
        candidate: 无 session 的正常前驱，不提供写权限。
        utc_us: 调用方已取得的单一时间样本。
        build_sha256: 原请求附录的固定32字节。
    Returns:
        业务 before/after 和完整规范 bytes/hash，尚未提交。
    Raises:
        HostStoreOperationReadError: 原行、时间或附录不合法。
        HostStoreRunCancelIdentityError: 原请求与 fresh 前驱不相容。
    """
    _schema_require(type(candidate) is _RunCancelFirstCandidateV1)
    request, before = candidate.request, candidate.before
    _schema_require(type(_classify_sessionless_run_cancel_v1(request, before, candidate.visibility)) is _RunCancelFirstCandidateV1)
    request_bytes = _encode_run_cancel_request_context(request, build_sha256)
    after = replace(
        before, cancel_requested_at=_run_cancel_timestamp(utc_us), cancel_requested_reason=request.first_cancel_reason,
        first_cancel_request_id=request.request_id, cancel_request_lineage="V1", row_version=before.row_version + 1,
    )
    result = HostStoreRunCancelFirstResultV1(before, after)
    result_bytes = encode_host_store_run_cancel_first_result_v1(result)
    return _RunCancelFirstPlanV1(
        result, request_bytes, sha256(request_bytes).digest(), _run_cancel_semantic_key(request), result_bytes,
        sha256(result_bytes).digest(), _run_cancel_physical_root(before), _run_cancel_physical_root(after), utc_us,
    )

# 首次 ADMIN 编码保留旧五表的原内容根，不编码 SQLite 权限或运行状态。
_FIRST_ADMIN_VERSION = 1
_FIRST_ADMIN_ORDINAL = 1
_FIRST_ADMIN_LEGACY_NAME = "L0-CURRENT-FIVE"
_FIRST_ADMIN_LEGACY_CATALOG = bytes.fromhex("05a61872ef3d388d6a769807460587d504ada1b5062cab5e8326b56b5da4b652")
_FIRST_ADMIN_V3_CATALOG = bytes.fromhex("b7f5cb376bf3a3aab0b6395fbfeeed85437c79a95254ca7c46ff7364060ca626")
_FIRST_ADMIN_TABLES = ("pending_conversation_turns", "permits", "reply_outbox", "runs", "sessions")
_FIRST_ADMIN_PRE_DOMAIN = b"DAYU_HOST_STORE_ADMIN_INIT_PREDECESSOR_V1"
_FIRST_ADMIN_POST_DOMAIN = b"DAYU_HOST_STORE_ADMIN_INIT_POST_BUSINESS_V1"
_FIRST_ADMIN_SEMANTIC_DOMAIN = b"HOST_STORE_ADMIN_ONE_SHOT_V2"
_FIRST_ADMIN_OPERATION = "ADMIN_INITIALIZE_OR_VERIFY_V3"
_FIRST_ADMIN_RESULT = "INITIALIZED"
_FIRST_ADMIN_REQUEST_WIDTH = 130
_FIRST_ADMIN_RESULT_WIDTH = 320
# 表名固定，五个计数至多 9B，取小于业务 payload 的审计上界。
_FIRST_ADMIN_FACTS_CAP = 512


@dataclass(frozen=True, slots=True)
class HostStoreFirstAdminTableFactV1:
    """原单张旧表的核对事实。"""

    table_name: str
    row_count: int
    content_sha256: bytes


@dataclass(frozen=True, slots=True)
class HostStoreFirstAdminSourceFactsV1:
    """首办时的 CURRENT_FIVE 旧目录和完整五表事实。"""

    legacy_catalog_sha256: bytes
    tables: tuple[HostStoreFirstAdminTableFactV1, ...]


@dataclass(frozen=True, slots=True)
class HostStoreFirstAdminPostBusinessFactsV1:
    """首办重建后的目标目录和原五表逻辑投影。"""

    target_catalog_sha256: bytes
    tables: tuple[HostStoreFirstAdminTableFactV1, ...]


@dataclass(frozen=True, slots=True)
class HostStoreAdminInitializeRequestV1:
    """父进程所构造、子进程回显的 ordinal 1 业务请求。"""

    cutover_execution_id: bytes
    action: Literal[1, 2]
    established_scope_sha256: bytes
    accepted_prepared_record_sha256: bytes
    original_predecessor_root: bytes


@dataclass(frozen=True, slots=True)
class HostStoreAdminInitializedResultV1:
    """只携带首办 INITIALIZED 持久业务事实与原身份摘要。"""

    cutover_execution_id: bytes
    original_predecessor_root: bytes
    post_business_root: bytes
    post_activation_manifest_sha256: bytes
    backup_database_sha256: bytes
    backup_manifest_sha256: bytes
    original_capability_record_sha256: bytes
    original_nonce_sha256: bytes
    prepared_record_sha256: bytes


def _first_admin_encode_tables(tables: tuple[HostStoreFirstAdminTableFactV1, ...]) -> bytes:
    """按原五表顺序编码精确的名称、行数和原内容摘要。

    Args:
        tables: 五张旧表的不可变事实。
    Returns:
        有界的规范 array。
    Raises:
        HostStoreOperationReadError: 事实类型、范围或顺序不符。
    """
    _schema_require(type(tables) is tuple and len(tables) == len(_FIRST_ADMIN_TABLES))
    for fact, expected in zip(tables, _FIRST_ADMIN_TABLES, strict=True):
        _schema_require(
            type(fact) is HostStoreFirstAdminTableFactV1
            and type(fact.table_name) is str and fact.table_name == expected
            and _in_range(fact.row_count, 0, _I64_MAX)
            and _is_bytes(fact.content_sha256, 32)
        )
    return _header(4, len(tables)) + b"".join(
        _run_map((fact.table_name, fact.row_count, fact.content_sha256)) for fact in tables
    )


def _first_admin_decode_tables(reader: _RunReader, key: int) -> tuple[HostStoreFirstAdminTableFactV1, ...]:
    """读出闭合的五表 array，由原规范编码器复核语义。

    Args:
        reader: 有界 ADMIN 规范读取器。
        key: 期望的数组键。
    Returns:
        五个不可变表事实，待检查名称和计数范围。
    Raises:
        HostStoreOperationReadError: 非规范数组、固定宽度或键错误。
    """
    reader.key(key)
    total = len(_FIRST_ADMIN_TABLES)
    reader.require(reader.count(4, total) == total)
    tables: list[HostStoreFirstAdminTableFactV1] = []
    for _ in _FIRST_ADMIN_TABLES:
        reader.require(reader.count(5, 3) == 3)
        tables.append(HostStoreFirstAdminTableFactV1(
            cast(str, reader.scalar(0)), cast(int, reader.scalar(1)), cast(bytes, reader.fixed_bytes(2, 32)),
        ))
    return tuple(tables)


def encode_host_store_first_admin_source_facts_v1(facts: HostStoreFirstAdminSourceFactsV1) -> bytes:
    """构造 CURRENT_FIVE 原库聚合根的规范前像。

    Args:
        facts: 冻结的旧目录及其五表事实。
    Returns:
        含固定缺席位图 0 的 CBOR。
    Raises:
        HostStoreOperationReadError: 原定义身份、表顺序或成员非法。
    """
    _schema_require(
        type(facts) is HostStoreFirstAdminSourceFactsV1
        and _is_bytes(facts.legacy_catalog_sha256, 32)
        and facts.legacy_catalog_sha256 == _FIRST_ADMIN_LEGACY_CATALOG
    )
    return _header(5, 5) + _run_map(
        (_FIRST_ADMIN_VERSION, _FIRST_ADMIN_LEGACY_NAME, facts.legacy_catalog_sha256),
    )[1:] + b"\x03" + _first_admin_encode_tables(facts.tables) + b"\x04\x00"


def decode_host_store_first_admin_source_facts_v1(raw: bytes) -> HostStoreFirstAdminSourceFactsV1:
    """从完整而有界的 P 文档读取前像事实。

    Args:
        raw: 规范 P 文档。
    Returns:
        通过目录、五表及位图校验的事实。
    Raises:
        HostStoreOperationReadError: 非规范文法或前像语义错误。
    """
    _schema_require(type(raw) is bytes and len(raw) <= _FIRST_ADMIN_FACTS_CAP)
    reader = _RunReader(raw)
    reader.require(reader.envelope(5) == (5, _FIRST_ADMIN_LEGACY_NAME))
    catalog = cast(bytes, reader.fixed_bytes(2, 32))
    facts = HostStoreFirstAdminSourceFactsV1(catalog, _first_admin_decode_tables(reader, 3))
    reader.require(type(mask := reader.scalar(4)) is int and mask == 0)
    reader.finish()
    encode_host_store_first_admin_source_facts_v1(facts)
    return facts


def encode_host_store_first_admin_post_business_facts_v1(facts: HostStoreFirstAdminPostBusinessFactsV1) -> bytes:
    """构造首次重建后业务聚合根的规范前像。

    Args:
        facts: 精确目标目录和已匹配的原五表。
    Returns:
        escrow 和 provider 行数固定为 0 的规范 CBOR。
    Raises:
        HostStoreOperationReadError: 目标目录或表定义非法。
    """
    _schema_require(
        type(facts) is HostStoreFirstAdminPostBusinessFactsV1
        and _is_bytes(facts.target_catalog_sha256, 32)
        and facts.target_catalog_sha256 == _FIRST_ADMIN_V3_CATALOG
    )
    return _header(5, 5) + _run_map(
        (_FIRST_ADMIN_VERSION, facts.target_catalog_sha256),
    )[1:] + b"\x02" + _first_admin_encode_tables(facts.tables) + b"\x03\x00\x04\x00"


def decode_host_store_first_admin_post_business_facts_v1(raw: bytes) -> HostStoreFirstAdminPostBusinessFactsV1:
    """从完整而有界的 Q 文档读取后置业务事实。

    Args:
        raw: 规范 Q 文档。
    Returns:
        精确目标目录与原五表投影。
    Raises:
        HostStoreOperationReadError: 键、版本、目录、表或计数非法。
    """
    _schema_require(type(raw) is bytes and len(raw) <= _FIRST_ADMIN_FACTS_CAP)
    reader = _RunReader(raw)
    reader.require(reader.count(5, 5) == 5 and type(version := reader.scalar(0)) is int and version == _FIRST_ADMIN_VERSION)
    catalog = cast(bytes, reader.fixed_bytes(1, 32))
    facts = HostStoreFirstAdminPostBusinessFactsV1(catalog, _first_admin_decode_tables(reader, 2))
    for key in (3, 4):
        reader.require(type(count := reader.scalar(key)) is int and count == 0)
    reader.finish()
    encode_host_store_first_admin_post_business_facts_v1(facts)
    return facts


def _first_admin_digest(domain: bytes, raw: bytes) -> bytes:
    """通过固定 ASCII 域和 u64be 长度对规范前像取摘要。

    Args:
        domain: 本合同定义的固定 ASCII 域。
        raw: 已验活动或前像的精确字节。
    Returns:
        原二进制 SHA-256。
    Raises:
        无。输入已限制在合同上界内。
    """
    return sha256(domain + b"\0" + len(raw).to_bytes(8, "big") + raw).digest()


def host_store_first_admin_source_root_v1(facts: HostStoreFirstAdminSourceFactsV1) -> bytes:
    """计算首次 ADMIN 的 P 根。

    Args:
        facts: 旧目录和五表前像事实。
    Returns:
        独立 P 域摘要。
    Raises:
        HostStoreOperationReadError: 事实不可编码。
    """
    return _first_admin_digest(_FIRST_ADMIN_PRE_DOMAIN, encode_host_store_first_admin_source_facts_v1(facts))


def host_store_first_admin_post_business_root_v1(facts: HostStoreFirstAdminPostBusinessFactsV1) -> bytes:
    """计算首次 ADMIN 的 Q 根。

    Args:
        facts: 继任目录和重建后原五表事实。
    Returns:
        独立 Q 域摘要。
    Raises:
        HostStoreOperationReadError: 事实不可编码。
    """
    return _first_admin_digest(_FIRST_ADMIN_POST_DOMAIN, encode_host_store_first_admin_post_business_facts_v1(facts))


def encode_host_store_admin_initialize_request_v1(request: HostStoreAdminInitializeRequestV1) -> bytes:
    """编码 ordinal 1 INITIALIZE 或 VERIFY 的精确业务请求。

    Args:
        request: 父进程与子进程使用同一合同的请求值。
    Returns:
        完整 130 B 规范请求。
    Raises:
        HostStoreOperationReadError: 名义类型、执行标识、action 或摘要非法。
    """
    _request_require(
        type(request) is HostStoreAdminInitializeRequestV1
        and _is_bytes(request.cutover_execution_id, 16) and request.cutover_execution_id != _ZERO_BOOT
        and type(request.action) is int and request.action in (1, 2)
        and all(_is_bytes(value, 32) for value in (
            request.established_scope_sha256, request.accepted_prepared_record_sha256, request.original_predecessor_root,
        ))
    )
    return _run_map((
        _FIRST_ADMIN_VERSION, request.cutover_execution_id, _FIRST_ADMIN_ORDINAL, request.action,
        request.established_scope_sha256, request.accepted_prepared_record_sha256, request.original_predecessor_root,
    ))


def decode_host_store_admin_initialize_request_v1(raw: bytes) -> HostStoreAdminInitializeRequestV1:
    """严格读取 ordinal 1 的完整独立请求。

    Args:
        raw: 精确 130 B 的规范业务包。
    Returns:
        已核对标识、action 及三个摘要的请求。
    Raises:
        HostStoreOperationReadError: 缺失、非规范、错序或坏值。
    """
    _request_require(type(raw) is bytes and len(raw) == _FIRST_ADMIN_REQUEST_WIDTH)
    reader = _RunReader(raw, error_code="INVALID_REQUEST")
    reader.require(reader.count(5, 7) == 7 and type(version := reader.scalar(0)) is int and version == _FIRST_ADMIN_VERSION)
    execution_id = cast(bytes, reader.fixed_bytes(1, 16))
    reader.require(type(ordinal := reader.scalar(2)) is int and ordinal == _FIRST_ADMIN_ORDINAL)
    request = HostStoreAdminInitializeRequestV1(
        execution_id, cast(Literal[1, 2], reader.scalar(3)), cast(bytes, reader.fixed_bytes(4, 32)),
        cast(bytes, reader.fixed_bytes(5, 32)), cast(bytes, reader.fixed_bytes(6, 32)),
    )
    reader.finish()
    encode_host_store_admin_initialize_request_v1(request)
    return request


def encode_host_store_admin_initialized_result_v1(result: HostStoreAdminInitializedResultV1) -> bytes:
    """编码唯一可持久的 ordinal 1 INITIALIZED 业务结果。

    Args:
        result: 原初次提交的独立摘要和前后根。
    Returns:
        完整 320 B 规范结果。
    Raises:
        HostStoreOperationReadError: 名义结果、标识或摘要非法。
    """
    _schema_require(type(result) is HostStoreAdminInitializedResultV1)
    roots = (result.original_predecessor_root, result.post_business_root)
    retained = (
        result.post_activation_manifest_sha256, result.backup_database_sha256, result.backup_manifest_sha256,
        result.original_capability_record_sha256, result.original_nonce_sha256, result.prepared_record_sha256,
    )
    _schema_require(
        _is_bytes(result.cutover_execution_id, 16) and result.cutover_execution_id != _ZERO_BOOT
        and all(_is_bytes(value, 32) for value in (*roots, *retained))
    )
    return _run_map((
        _FIRST_ADMIN_VERSION, _FIRST_ADMIN_RESULT, result.cutover_execution_id, _FIRST_ADMIN_ORDINAL,
        *roots, 0, 0, *retained,
    ))


def decode_host_store_admin_initialized_result_v1(raw: bytes) -> HostStoreAdminInitializedResultV1:
    """严格读取首办完整 INITIALIZED 业务结果。

    Args:
        raw: 精确 320 B 的规范业务包。
    Returns:
        已核对标识、位图和摘要宽度的结果。
    Raises:
        HostStoreOperationReadError: 非规范文法、差异版本、错序或坏值。
    """
    _schema_require(type(raw) is bytes and len(raw) == _FIRST_ADMIN_RESULT_WIDTH)
    reader = _RunReader(raw)
    reader.require(reader.envelope(14) == (14, _FIRST_ADMIN_RESULT))
    execution_id = cast(bytes, reader.fixed_bytes(2, 16))
    reader.require(type(ordinal := reader.scalar(3)) is int and ordinal == _FIRST_ADMIN_ORDINAL)
    pre = cast(bytes, reader.fixed_bytes(4, 32))
    post = cast(bytes, reader.fixed_bytes(5, 32))
    for key in (6, 7):
        reader.require(type(bitmap := reader.scalar(key)) is int and bitmap == 0)
    retained = tuple(cast(bytes, reader.fixed_bytes(key, 32)) for key in range(8, 14))
    reader.finish()
    result = HostStoreAdminInitializedResultV1(execution_id, pre, post, *retained)
    encode_host_store_admin_initialized_result_v1(result)
    return result


def _match_host_store_admin_preparation_v1(
    request: HostStoreAdminInitializeRequestV1, expected_prepared_sha256: bytes,
    *, result: HostStoreAdminInitializedResultV1 | None = None,
) -> None:
    """将业务包与原外层 PREPARED 对象的独立期望字段核对。

    Args:
        request: 当前验证的原请求或重新发出的 VERIFY 请求。
        expected_prepared_sha256: 从已验外层原记录提取的 preparation_sha256 解码值。
        result: 可选的已读回原 INITIALIZED 结果。
    Returns:
        无。完成本项纯绑定校验。
    Raises:
        HostStoreOperationReadError: 包形状或任一 PREPARED 摘要不符。
    """
    encode_host_store_admin_initialize_request_v1(request)
    _request_require(
        _is_bytes(expected_prepared_sha256, 32)
        and request.accepted_prepared_record_sha256 == expected_prepared_sha256
    )
    if result is not None:
        encode_host_store_admin_initialized_result_v1(result)
        _schema_require(result.prepared_record_sha256 == expected_prepared_sha256)


def _host_store_admin_initialize_semantic_key_v1(
    request: HostStoreAdminInitializeRequestV1, capability_record_sha256: bytes, nonce_sha256: bytes,
) -> bytes:
    """派生 ordinal 1 one-shot 的纯摘要材料。

    Args:
        request: 已有的规范业务请求。
        capability_record_sha256: 调用者已独立证实的能力记录摘要。
        nonce_sha256: 调用者已独立证实的原 nonce 摘要。
    Returns:
        原固定 operation id 和完整请求摘要绑定的语义键。
    Raises:
        HostStoreOperationReadError: 请求或摘要材料不符合精确形状。
    """
    request_bytes = encode_host_store_admin_initialize_request_v1(request)
    _request_require(_is_bytes(capability_record_sha256, 32) and _is_bytes(nonce_sha256, 32))
    return _first_admin_digest(_FIRST_ADMIN_SEMANTIC_DOMAIN, _run_map((
        _FIRST_ADMIN_VERSION, request.cutover_execution_id, _FIRST_ADMIN_ORDINAL, capability_record_sha256,
        nonce_sha256, _FIRST_ADMIN_OPERATION, sha256(request_bytes).digest(),
    )))


_RUNTIME_SLOT_OPERATION = "OUTCOME_RUNTIME_SLOT_RESERVE_V1"
_RUNTIME_SLOT_STATE = "RUNTIME_SLOT_RESERVED_NO_IO"
_RUNTIME_SLOT_RUN = re.compile(r"run_[0-9a-f]{32}")
_RUNTIME_SLOT_REQUEST_DOMAIN = b"DAYU_HOST_RUNTIME_SLOT_REQUEST_V1\0"
_RUNTIME_SLOT_KEY_DOMAIN = b"DAYU_HOST_RUNTIME_SLOT_KEY_V1\0"
_RUNTIME_SLOT_RESULT_DOMAIN = b"DAYU_HOST_STORE_CANONICAL_RESULT_V1\0"


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class HostStoreRuntimeSlotReserveRequestV1:
    """中央 broker 的 NO_IO 请求值，准入由实际 owner 完成。"""

    authority: ProviderObservationAuthorityV1
    service_type: str
    scene_name: str | None

    def __post_init__(self) -> None:
        """校验原中立作用域及业务文本。

        Args:
            无。
        Returns:
            无。
        Raises:
            ValueError: 中立字段、run 或业务文本形状不符。
        """
        _validate_observation_authority_v1(self.authority)
        service = _bounded_text(self.service_type, 64, identifier=True, trimmed=True)
        scene = _bounded_text(self.scene_name, 256, nullable=True, identifier=True, trimmed=True)
        if (
            _RUNTIME_SLOT_RUN.fullmatch(self.authority[3]) is None or self.authority[9] != 0
            or service is None or normalize("NFC", service) != service
            or (scene is not None and normalize("NFC", scene) != scene)
        ):
            raise ValueError("HOST_STORE_RUNTIME_SLOT_REQUEST_INVALID")


def encode_host_store_runtime_slot_reserve_request_v1(request: HostStoreRuntimeSlotReserveRequestV1) -> bytes:
    """编码固定四键 NO_IO 请求，保留中立 authority 的全部十三项。

    Args:
        request: 原完整类型请求。
    Returns:
        唯一确定性 CBOR 前像。
    Raises:
        ValueError: 请求形状、原身份或业务文本失配。
    """
    if type(request) is not HostStoreRuntimeSlotReserveRequestV1:
        raise ValueError("HOST_STORE_RUNTIME_SLOT_REQUEST_INVALID")
    request.__post_init__()
    return (
        b"\xa4\x00\x01\x01" + _authority_cbor_v1(request.authority)
        + b"\x02" + _obs_scalar(request.service_type) + b"\x03" + _obs_scalar(request.scene_name)
    )


def decode_host_store_runtime_slot_reserve_request_v1(raw: bytes) -> HostStoreRuntimeSlotReserveRequestV1:
    """逐固定键解析 NO_IO 请求并核对完整重编码。

    Args:
        raw: 现有受限入口取得的完整候选字节。
    Returns:
        经过中立字段和规范字节核对的请求值。
    Raises:
        ValueError: 外层、内部中立字段或任何字节不符合闭合合同。
    """
    try:
        reader = _F0CborReader(raw)
        reader.map_size(4)
        if reader.unsigned(0) != 1:
            raise ValueError()
        reader.key(1)
        authority = _read_authority_cbor_v1(reader)
        service = reader.text(2, maximum=64)
        # null 是最后一个值。读当前位置并检查 EOF，不能用尾迹替代键和值。
        if raw.endswith(b"\xf6"):
            reader.key(3)
            if reader.take(1) != b"\xf6":
                raise ValueError()
            scene = None
        else:
            scene = reader.text(3, maximum=256)
        reader.finish()
        request = HostStoreRuntimeSlotReserveRequestV1(authority=authority, service_type=service, scene_name=scene)
        if encode_host_store_runtime_slot_reserve_request_v1(request) != raw:
            raise ValueError()
        return request
    except ValueError:
        raise ValueError("HOST_STORE_RUNTIME_SLOT_REQUEST_INVALID") from None


def _runtime_slot_request_wire_v1(request: HostStoreRuntimeSlotReserveRequestV1) -> tuple[bytes, bytes, bytes]:
    """取得原请求与两个独立域隔离摘要。

    Args:
        request: 原完整请求值。
    Returns:
        原请求 bytes、request SHA、semantic key SHA。
    Raises:
        ValueError: 闭合请求或文本失配。
    """
    raw = encode_host_store_runtime_slot_reserve_request_v1(request)
    run = request.authority[3].encode("utf-8")
    sink = bytes.fromhex(request.authority[10])
    digest = sha256(_RUNTIME_SLOT_REQUEST_DOMAIN + len(raw).to_bytes(8, "big") + raw).digest()
    semantic = sha256(_RUNTIME_SLOT_KEY_DOMAIN + len(run).to_bytes(4, "big") + run + sink).digest()
    return raw, digest, semantic


def _runtime_slot_result_wire_v1(request: HostStoreRuntimeSlotReserveRequestV1, created_utc_us: int) -> tuple[bytes, bytes]:
    """编码固定的 NO_IO 成功结果和原 canonical result 域。

    Args:
        request: 已验证的原 NO_IO 请求。
        created_utc_us: 原业务行和收据共用的创建 UTC 微秒。
    Returns:
        原结果 bytes 和 operation/version 绑定摘要。
    Raises:
        ValueError: 创建 UTC 不符合原时间范围。
    """
    if not _in_range(created_utc_us, 1, _MAX_UTC_US):
        raise ValueError("HOST_STORE_RUNTIME_SLOT_REQUEST_INVALID")
    raw = _run_map((1, request.authority[3], bytes.fromhex(request.authority[10]), 0, 0, created_utc_us, _RUNTIME_SLOT_STATE))
    operation = _RUNTIME_SLOT_OPERATION.encode("ascii")
    digest = sha256(
        _RUNTIME_SLOT_RESULT_DOMAIN + len(operation).to_bytes(4, "big") + operation + (1).to_bytes(4, "big")
        + len(raw).to_bytes(4, "big") + raw
    ).digest()
    return raw, digest


_FIRST_SEND_OPERATION = "OUTCOME_PROVIDER_RECEIPT_APPEND_V1"
_FIRST_SEND_INVALID = "HOST_STORE_FIRST_SEND_INTENT_REQUEST_INVALID"
_FIRST_SEND_REQUEST_DOMAIN = b"DAYU_HOST_SEND_INTENT_REQUEST_V1\0"
_FIRST_SEND_KEY_DOMAIN = b"DAYU_HOST_SEND_INTENT_KEY_V1\0"


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class _HostStoreFirstSendIntentRequestV1:
    """首条 SEND_INTENT 的逻辑请求与已提交 NO_IO 定位。"""

    authority: ProviderObservationAuthorityV1
    provider_request_fingerprint: bytes
    route_sha256: bytes | None
    model_sha256: bytes | None
    account_sha256: bytes | None
    no_io_receipt_ordinal: int
    no_io_receipt_sha256: bytes

    def __post_init__(self) -> None:
        """检查附带中立 authority 的精确结构。

        Returns:
            无。
        Raises:
            ValueError: 字段或原中立作用域失配。
        """
        _validate_observation_authority_v1(self.authority)
        if (
            _RUNTIME_SLOT_RUN.fullmatch(self.authority[3]) is None or self.authority[9] != 0
            or not _is_bytes(self.provider_request_fingerprint, 32)
            or any(v is not None and not _is_bytes(v, 32) for v in (
                self.route_sha256, self.model_sha256, self.account_sha256,
            ))
            or not _in_range(self.no_io_receipt_ordinal, 1, _I64_MAX)
            or not _is_bytes(self.no_io_receipt_sha256, 32)
        ):
            raise ValueError(_FIRST_SEND_INVALID)


def _encode_host_store_first_send_intent_request_v1(request: _HostStoreFirstSendIntentRequestV1) -> bytes:
    """编码首叶 phase0 闭合逻辑请求。

    Args:
        request: 中央 owner 使用的完整原逻辑请求。
    Returns:
        唯一确定性 CBOR 字节。
    Raises:
        ValueError: 请求形状、摘要或中立作用域失配。
    """
    if type(request) is not _HostStoreFirstSendIntentRequestV1:
        raise ValueError(_FIRST_SEND_INVALID)
    request.__post_init__()
    return (
        b"\xa3\x00\x01\x01\x00\x02\xa9\x00\x01\x01" + _authority_cbor_v1(request.authority)
        + b"\x02\x00\x03" + _encode_scalar(request.provider_request_fingerprint)
        + b"\x04" + _encode_scalar(request.route_sha256)
        + b"\x05" + _encode_scalar(request.model_sha256)
        + b"\x06" + _encode_scalar(request.account_sha256)
        + b"\x07" + _encode_scalar(request.no_io_receipt_ordinal)
        + b"\x08" + _encode_scalar(request.no_io_receipt_sha256)
    )


def _read_first_send_nullable_hash_v1(reader: _F0CborReader, key: int) -> bytes | None:
    """读取首叶固定 32 字节或精确 null。

    Args:
        reader: 位于字段键前的原 CBOR 流。
        key: 下一个固定键。
    Returns:
        完整摘要或 None。
    Raises:
        ValueError: 键、类型、长度或最短编码失配。
    """
    reader.key(key)
    marker = reader.take(1)
    if marker == b"\xf6":
        return None
    if marker != b"\x58" or reader.take(1) != b"\x20":
        raise ValueError(_FIRST_SEND_INVALID)
    return reader.take(32)


def _decode_host_store_first_send_intent_request_v1(raw: bytes) -> _HostStoreFirstSendIntentRequestV1:
    """按两个固定 map 的键序读取并校对规范首叶请求。

    Args:
        raw: 完整候选请求字节。
    Returns:
        结构闭合的逻辑请求。
    Raises:
        ValueError: 任一键、值、边界或原重编码不一致。
    """
    try:
        reader = _F0CborReader(raw)
        reader.map_size(3)
        if (reader.unsigned(0), reader.unsigned(1)) != (1, 0):
            raise ValueError()
        reader.key(2)
        reader.map_size(9)
        if reader.unsigned(0) != 1:
            raise ValueError()
        reader.key(1)
        authority = _read_authority_cbor_v1(reader)
        if reader.unsigned(2) != 0:
            raise ValueError()
        request = _HostStoreFirstSendIntentRequestV1(
            authority=authority,
            provider_request_fingerprint=reader.binary(3, maximum=32, exact=32),
            route_sha256=_read_first_send_nullable_hash_v1(reader, 4),
            model_sha256=_read_first_send_nullable_hash_v1(reader, 5),
            account_sha256=_read_first_send_nullable_hash_v1(reader, 6),
            no_io_receipt_ordinal=reader.unsigned(7),
            no_io_receipt_sha256=reader.binary(8, maximum=32, exact=32),
        )
        reader.finish()
        if _encode_host_store_first_send_intent_request_v1(request) != raw:
            raise ValueError()
        return request
    except ValueError:
        raise ValueError(_FIRST_SEND_INVALID) from None


def _first_send_request_wire_v1(request: _HostStoreFirstSendIntentRequestV1) -> tuple[bytes, bytes, bytes]:
    """派生首叶逻辑请求原字节、请求域摘要和固定 0/0 语义键。

    Args:
        request: 完整原逻辑请求。
    Returns:
        原 bytes、请求 SHA、semantic SHA。
    Raises:
        ValueError: 请求不符合闭合合同。
    """
    raw = _encode_host_store_first_send_intent_request_v1(request)
    run = request.authority[3].encode("utf-8")
    digest = sha256(_FIRST_SEND_REQUEST_DOMAIN + len(raw).to_bytes(8, "big") + raw).digest()
    semantic = sha256(_FIRST_SEND_KEY_DOMAIN + len(run).to_bytes(4, "big") + run + bytes(16)).digest()
    return raw, digest, semantic


_ADMIN_TRANSFORM_REWRITE = "ADMIN_REWRITE_PENDING_CONCURRENCY_LANE_V1"
_ADMIN_TRANSFORM_STRIP = "ADMIN_STRIP_PENDING_MAX_OUTPUT_TOKENS_V1"
_ADMIN_TRANSFORM_PURPOSE_REWRITE = "HOST_STORE_REWRITE_CONCURRENCY"
_ADMIN_TRANSFORM_PURPOSE_STRIP = "HOST_STORE_STRIP_MAX_OUTPUT_TOKENS"
_ADMIN_TRANSFORM_CAPABILITY = "ADMIN_TRANSFORM"
_ADMIN_TRANSFORM_APPLIED = "TRANSFORM_APPLIED"
_ADMIN_TRANSFORM_NOOP = "TRANSFORM_NOOP"
_ADMIN_TRANSFORM_READBACK = "ALREADY_APPLIED_READBACK"
_ADMIN_TRANSFORM_STAGE_BYTES_MAX = 4096
_AdminTransformOrdinal = Literal[2, 3]
_AdminTransformAction = Literal[1, 2]
_AdminTransformOperation = Literal["ADMIN_REWRITE_PENDING_CONCURRENCY_LANE_V1", "ADMIN_STRIP_PENDING_MAX_OUTPUT_TOKENS_V1"]
_AdminTransformPurpose = Literal["HOST_STORE_REWRITE_CONCURRENCY", "HOST_STORE_STRIP_MAX_OUTPUT_TOKENS"]
_AdminTransformCode = Literal["TRANSFORM_APPLIED", "TRANSFORM_NOOP"]


def _admin_transform_spec_v1(ordinal: int) -> tuple[_AdminTransformOperation, _AdminTransformPurpose, int, int]:
    """读取唯一段号对应的操作、用途与位图转换。

    Args:
        ordinal: 原父端阶段号。
    Returns:
        operation、purpose、apply 前位图与后位图。
    Raises:
        ValueError: 非第 2 或第 3 段。
    """
    if type(ordinal) is int:
        if ordinal == 2:
            return _ADMIN_TRANSFORM_REWRITE, _ADMIN_TRANSFORM_PURPOSE_REWRITE, 0, 1
        if ordinal == 3:
            return _ADMIN_TRANSFORM_STRIP, _ADMIN_TRANSFORM_PURPOSE_STRIP, 1, 3
    raise ValueError("HOST_STORE_ADMIN_TRANSFORM_WIRE_INVALID")


@dataclass(frozen=True, slots=True, repr=False)
class _HostStoreAdminTransformRequestV1:
    """父端生成并由同连接原请求核对的阶段逻辑身份。"""

    execution_id: bytes
    ordinal: _AdminTransformOrdinal
    action: _AdminTransformAction
    scope_sha256: bytes
    prepared_sha256: bytes
    prior_stage_result_sha256: bytes
    prior_defining_segment: int
    prior_defining_ordinal: int
    prior_defining_sha256: bytes
    pre_bitmap: int
    post_bitmap: int
    pre_manifest_sha256: bytes
    post_manifest_sha256: bytes
    prior_stage_bytes: bytes


@dataclass(frozen=True, slots=True, repr=False)
class _HostStoreAdminTransformResultV1:
    """一次真实提交的规范业务 Body，随原 A0 永久保留。"""

    result_code: _AdminTransformCode
    execution_id: bytes
    ordinal: _AdminTransformOrdinal
    transform_id: _AdminTransformOperation
    prior_stage_result_sha256: bytes
    prior_defining_segment: int
    prior_defining_ordinal: int
    prior_defining_sha256: bytes
    pre_bitmap: int
    post_bitmap: int
    pre_manifest_sha256: bytes
    post_manifest_sha256: bytes
    pre_root_sha256: bytes
    post_root_sha256: bytes
    changed_count: int
    capability_record_sha256: bytes
    nonce_sha256: bytes
    request_sha256: bytes
    owner_monotonic_us: int
    prepared_sha256: bytes


@dataclass(frozen=True, slots=True, repr=False)
class _HostStoreAdminTransformReadbackV1:
    """本私有连接只读核验生成的报告，与历史持久 Body 区分。"""

    execution_id: bytes
    ordinal: _AdminTransformOrdinal
    current_capability_record_sha256: bytes
    current_request_sha256: bytes
    prior_stage_result_sha256: bytes
    original_segment: int
    original_ordinal: int
    original_receipt_sha256: bytes
    original_result_sha256: bytes
    current_defining_segment: int
    current_defining_ordinal: int
    current_defining_sha256: bytes
    current_bitmap: int
    current_manifest_sha256: bytes


def _admin_transform_wire_require(condition: bool) -> None:
    """以统一不含原值的诊断拒绝非法字节或值。

    Args:
        condition: 阶段 codec 不变量。
    Returns:
        无。
    Raises:
        ValueError: 条件不成立。
    """
    if not condition:
        raise ValueError("HOST_STORE_ADMIN_TRANSFORM_WIRE_INVALID")


def _admin_transform_hashes_v1(values: tuple[bytes, ...]) -> bool:
    """核对原摘要的精确宽度和非哨兵值。

    Args:
        values: 同一 codec 声明的原摘要。
    Returns:
        各值均为严格非零 bstr32 是否成立。
    Raises:
        无。
    """
    return all(_is_bytes(value, 32) and value != bytes(32) for value in values)


def _encode_host_store_admin_transform_request_v1(request: _HostStoreAdminTransformRequestV1) -> bytes:
    """编码阶段 apply/verify 的确定性 15 键请求。

    Args:
        request: 原阶段请求。
    Returns:
        规范 CBOR。
    Raises:
        ValueError: 序位、位图、摘要或 prior 原字节不成立。
    """
    _admin_transform_wire_require(type(request) is _HostStoreAdminTransformRequestV1)
    _, _, bitmap_before, bitmap_after = _admin_transform_spec_v1(request.ordinal)
    _admin_transform_wire_require(
        _in_range(request.action, 1, 2)
        and _is_bytes(request.execution_id, 16) and request.execution_id != bytes(16)
        and _admin_transform_hashes_v1((
            request.scope_sha256, request.prepared_sha256, request.prior_stage_result_sha256,
            request.prior_defining_sha256, request.pre_manifest_sha256, request.post_manifest_sha256,
        ))
        and _in_range(request.prior_defining_segment, 1, _I64_MAX)
        and _in_range(request.prior_defining_ordinal, 1, _I64_MAX)
        and type(request.prior_stage_bytes) is bytes and 0 < len(request.prior_stage_bytes) <= _ADMIN_TRANSFORM_STAGE_BYTES_MAX
        and sha256(request.prior_stage_bytes).digest() == request.prior_stage_result_sha256
        and _in_range(request.pre_bitmap, 0, 3) and _in_range(request.post_bitmap, 0, 3)
        and (
            (request.action == 1 and (request.pre_bitmap, request.post_bitmap) == (bitmap_before, bitmap_after))
            or (request.action == 2 and request.pre_bitmap == request.post_bitmap
                and request.pre_bitmap & bitmap_after == bitmap_after
                and request.pre_manifest_sha256 == request.post_manifest_sha256)
        )
    )
    return _run_map((
        1, request.execution_id, request.ordinal, request.action, request.scope_sha256, request.prepared_sha256,
        request.prior_stage_result_sha256, request.prior_defining_segment, request.prior_defining_ordinal,
        request.prior_defining_sha256, request.pre_bitmap, request.post_bitmap, request.pre_manifest_sha256,
        request.post_manifest_sha256, request.prior_stage_bytes,
    ))


def _decode_host_store_admin_transform_request_v1(raw: bytes) -> _HostStoreAdminTransformRequestV1:
    """读取唯一 15 键请求，核查位图约束和完整重编码。

    Args:
        raw: 进入私有阶段的候选 CBOR 原值。
    Returns:
        完整原请求值。
    Raises:
        ValueError: 字节、规范编码或字段边界错误。
    """
    reader = _F0CborReader(raw)
    reader.map_size(15)
    _admin_transform_wire_require(reader.unsigned(0) == 1)
    value = _HostStoreAdminTransformRequestV1(
        reader.binary(1, maximum=16, exact=16), cast(_AdminTransformOrdinal, reader.unsigned(2)),
        cast(_AdminTransformAction, reader.unsigned(3)), reader.binary(4, maximum=32, exact=32),
        reader.binary(5, maximum=32, exact=32), reader.binary(6, maximum=32, exact=32),
        reader.unsigned(7), reader.unsigned(8), reader.binary(9, maximum=32, exact=32),
        reader.unsigned(10), reader.unsigned(11), reader.binary(12, maximum=32, exact=32),
        reader.binary(13, maximum=32, exact=32), reader.binary(14, maximum=_ADMIN_TRANSFORM_STAGE_BYTES_MAX),
    )
    reader.finish()
    _admin_transform_wire_require(_encode_host_store_admin_transform_request_v1(value) == raw)
    return value


def _encode_host_store_admin_transform_result_v1(result: _HostStoreAdminTransformResultV1) -> bytes:
    """编码原仅提交分支生成的 22 键 durable Body。

    Args:
        result: 实际 stage 关联和业务根。
    Returns:
        存入原 A0 的规范结果。
    Raises:
        ValueError: 字段、位图、根或候选数不符。
    """
    _admin_transform_wire_require(type(result) is _HostStoreAdminTransformResultV1)
    operation, _, before, after = _admin_transform_spec_v1(result.ordinal)
    _admin_transform_wire_require(
        _is_bytes(result.execution_id, 16) and result.execution_id != bytes(16)
        and result.transform_id == operation and type(result.transform_id) is str
        and _in_range(result.changed_count, 0, _I64_MAX) and _in_range(result.owner_monotonic_us, 0, _I64_MAX)
        and _in_range(result.prior_defining_segment, 1, _I64_MAX) and _in_range(result.prior_defining_ordinal, 1, _I64_MAX)
        and _in_range(result.pre_bitmap, before, before) and _in_range(result.post_bitmap, after, after)
        and type(result.result_code) is str
        and result.result_code == (_ADMIN_TRANSFORM_APPLIED if result.changed_count else _ADMIN_TRANSFORM_NOOP)
        and ((result.pre_root_sha256 != result.post_root_sha256) == (result.changed_count > 0))
        and _admin_transform_hashes_v1((
            result.prior_stage_result_sha256, result.prior_defining_sha256, result.pre_manifest_sha256,
            result.post_manifest_sha256, result.pre_root_sha256, result.post_root_sha256,
            result.capability_record_sha256, result.nonce_sha256, result.request_sha256, result.prepared_sha256,
        ))
    )
    return _run_map((
        1, result.result_code, result.execution_id, result.ordinal, result.transform_id, 1,
        result.prior_stage_result_sha256, result.prior_defining_segment, result.prior_defining_ordinal,
        result.prior_defining_sha256, result.pre_bitmap, result.post_bitmap, result.pre_manifest_sha256,
        result.post_manifest_sha256, result.pre_root_sha256, result.post_root_sha256, result.changed_count,
        result.capability_record_sha256, result.nonce_sha256, result.request_sha256, result.owner_monotonic_us,
        result.prepared_sha256,
    ))


def _decode_host_store_admin_transform_result_v1(raw: bytes) -> _HostStoreAdminTransformResultV1:
    """读取完整提交 Body，拒绝未定义字段或不一致的原字节。

    Args:
        raw: A0 保留的结果原 bytes。
    Returns:
        已验证的历史提交描述。
    Raises:
        ValueError: 非确定编码或结构冲突。
    """
    reader = _F0CborReader(raw)
    reader.map_size(22)
    _admin_transform_wire_require(reader.unsigned(0) == 1)
    code = cast(_AdminTransformCode, reader.text(1, maximum=32))
    execution, ordinal = reader.binary(2, maximum=16, exact=16), cast(_AdminTransformOrdinal, reader.unsigned(3))
    transform_id = cast(_AdminTransformOperation, reader.text(4, maximum=96))
    _admin_transform_wire_require(reader.unsigned(5) == 1)
    value = _HostStoreAdminTransformResultV1(
        code, execution, ordinal, transform_id, reader.binary(6, maximum=32, exact=32),
        reader.unsigned(7), reader.unsigned(8), reader.binary(9, maximum=32, exact=32),
        reader.unsigned(10), reader.unsigned(11), reader.binary(12, maximum=32, exact=32),
        reader.binary(13, maximum=32, exact=32), reader.binary(14, maximum=32, exact=32),
        reader.binary(15, maximum=32, exact=32), reader.unsigned(16),
        reader.binary(17, maximum=32, exact=32), reader.binary(18, maximum=32, exact=32),
        reader.binary(19, maximum=32, exact=32), reader.unsigned(20), reader.binary(21, maximum=32, exact=32),
    )
    reader.finish()
    _admin_transform_wire_require(_encode_host_store_admin_transform_result_v1(value) == raw)
    return value


def _encode_host_store_admin_transform_readback_v1(report: _HostStoreAdminTransformReadbackV1) -> bytes:
    """编码此连接独立产生的 16 键只读验证报告。

    Args:
        report: 本次能力/请求和历史原 A0 的关联合同。
    Returns:
        下一阶段唯一可绑定的该次报告原字节。
    Raises:
        ValueError: 连接关联、历史位置或 bitmap 格式失配。
    """
    _admin_transform_wire_require(type(report) is _HostStoreAdminTransformReadbackV1)
    _, _, _, after = _admin_transform_spec_v1(report.ordinal)
    _admin_transform_wire_require(
        _is_bytes(report.execution_id, 16) and report.execution_id != bytes(16)
        and _in_range(report.original_segment, 1, _I64_MAX) and _in_range(report.original_ordinal, 1, _I64_MAX)
        and _in_range(report.current_defining_segment, 1, _I64_MAX)
        and _in_range(report.current_defining_ordinal, report.original_ordinal, _I64_MAX)
        and _in_range(report.current_bitmap, after, 3) and report.current_bitmap & after == after
        and _admin_transform_hashes_v1((
            report.current_capability_record_sha256, report.current_request_sha256, report.prior_stage_result_sha256,
            report.original_receipt_sha256, report.original_result_sha256, report.current_defining_sha256,
            report.current_manifest_sha256,
        ))
    )
    return _run_map((
        1, _ADMIN_TRANSFORM_READBACK, report.execution_id, report.ordinal, report.current_capability_record_sha256,
        report.current_request_sha256, report.prior_stage_result_sha256, report.original_segment, report.original_ordinal,
        report.original_receipt_sha256, report.original_result_sha256, report.current_defining_segment,
        report.current_defining_ordinal, report.current_defining_sha256, report.current_bitmap, report.current_manifest_sha256,
    ))


def _decode_host_store_admin_transform_readback_v1(raw: bytes) -> _HostStoreAdminTransformReadbackV1:
    """以唯一键序读回先前 stage 的只读历史报告。

    Args:
        raw: 已持久后继请求中保留的原前驱报告。
    Returns:
        原严格规范关联。
    Raises:
        ValueError: 存在非最短、错字节或未知字段。
    """
    reader = _F0CborReader(raw)
    reader.map_size(16)
    _admin_transform_wire_require(reader.unsigned(0) == 1 and reader.text(1, maximum=32) == _ADMIN_TRANSFORM_READBACK)
    value = _HostStoreAdminTransformReadbackV1(
        reader.binary(2, maximum=16, exact=16), cast(_AdminTransformOrdinal, reader.unsigned(3)),
        reader.binary(4, maximum=32, exact=32), reader.binary(5, maximum=32, exact=32),
        reader.binary(6, maximum=32, exact=32), reader.unsigned(7), reader.unsigned(8),
        reader.binary(9, maximum=32, exact=32), reader.binary(10, maximum=32, exact=32),
        reader.unsigned(11), reader.unsigned(12), reader.binary(13, maximum=32, exact=32), reader.unsigned(14),
        reader.binary(15, maximum=32, exact=32),
    )
    reader.finish()
    _admin_transform_wire_require(_encode_host_store_admin_transform_readback_v1(value) == raw)
    return value


_OUTBOX_ID = "EXACT_DELIVERY_ID"
_OUTBOX_KEY = "EXACT_DELIVERY_KEY"
_OUTBOX_LIST = "FILTERED_REPLY_OUTBOX"
_OUTBOX_STATES = tuple(state.value for state in ReplyOutboxState)
_OUTBOX_FAILED_STATES = (ReplyOutboxState.FAILED_RETRYABLE.value, ReplyOutboxState.FAILED_TERMINAL.value)
_OUTBOX_ROWS_DOMAIN = b"DAYU_HOST_STORE_REPLY_OUTBOX_PUBLIC_ROWS_V1\0"
_OUTBOX_ERROR_CAP = 65_536
_OUTBOX_ROOT_WIDTH = len(_ZERO_HASH)


@dataclass(frozen=True, slots=True)
class HostStoreReplyOutboxReadByIdRequestV1:
    """按未经改写的原持久 delivery_id 匹配一条记录。"""

    delivery_id: str


@dataclass(frozen=True, slots=True)
class HostStoreReplyOutboxReadByKeyRequestV1:
    """按原有已规范化的 delivery_key 匹配一条记录。"""

    delivery_key: str


HostStoreReplyOutboxReadRequestV1 = HostStoreReplyOutboxReadByIdRequestV1 | HostStoreReplyOutboxReadByKeyRequestV1


@dataclass(frozen=True, slots=True)
class HostStoreReplyOutboxListRequestV1:
    """观察符合独立、可缺席筛选项的出站回复。"""

    session_id: str | None = None
    scene_name: str | None = None
    state: str | None = None


@dataclass(frozen=True, slots=True)
class ReplyOutboxReadRowV1:
    """公开观察行的十二个字段，保留原主键、正文、时间和交付上下文。"""

    delivery_id: str
    delivery_key: str
    session_id: str
    scene_name: str
    source_run_id: str
    reply_content: str
    state: str
    delivery_attempt_count: int
    last_error_message: str | None
    created_at: str
    updated_at: str
    metadata: DeliveryContextV1


@dataclass(frozen=True, slots=True)
class _ReplyOutboxObservationV1:
    """公开行及与读取快照相联的 writer 观察。"""

    rows: tuple[ReplyOutboxReadRowV1, ...]
    rows_root_sha256: bytes
    observed_writer_epoch: int
    observed_writer_root_sha256: bytes

    @property
    def count(self) -> int:
        """从实际有序记录得到条数。

        Args:
            无。
        Returns:
            当前不可变记录序列的长度。
        Raises:
            无。
        """
        return len(self.rows)


@dataclass(frozen=True, slots=True)
class HostStoreReplyOutboxReadResponseV1(_ReplyOutboxObservationV1):
    """精确匹配的一条或零条出站回复及同一快照观察。"""


@dataclass(frozen=True, slots=True)
class HostStoreReplyOutboxListResponseV1(_ReplyOutboxObservationV1):
    """同一查询快照按原生顺序返回的完整出站回复观察。"""


def _read_reply_outbox_text(reader: _ObservationReader, key: int, cap: int = _OBSERVATION_ID_CAP) -> str:
    """核对固定键的原必填文本标量。

    Args:
        reader: 本次有界整数键读取器。
        key: 下一个约定的键。
        cap: UTF-8 原字节上限。
    Returns:
        未改写的原文本。
    Raises:
        HostStoreOperationReadError: 键、类型或长度不合。
    """
    value = reader.scalar(key, text_cap=cap)
    if type(value) is not str:
        raise HostStoreOperationReadError(reader.error_code)
    return value


def _read_reply_outbox_optional_text(reader: _ObservationReader, key: int, cap: int = _OBSERVATION_ID_CAP) -> str | None:
    """核对固定键的原文本或明确的 null。

    Args:
        reader: 本次有界整数键读取器。
        key: 下一个约定的键。
        cap: UTF-8 原字节上限。
    Returns:
        未改写的原文本或合法缺席。
    Raises:
        HostStoreOperationReadError: 键、类型或长度不合。
    """
    value = reader.scalar(key, text_cap=cap)
    if value is not None and type(value) is not str:
        raise HostStoreOperationReadError(reader.error_code)
    return value


def encode_host_store_reply_outbox_read_request_v1(request: HostStoreReplyOutboxReadRequestV1) -> bytes:
    """编码确定的 ID 或 key 选择。

    Args:
        request: 精确的单项读取请求类型。
    Returns:
        三键规范请求。
    Raises:
        HostStoreOperationReadError: 请求类型或选择值非法。
    """
    if type(request) is HostStoreReplyOutboxReadByIdRequestV1:
        _request_id(request.delivery_id)
        return _obs_map((1, _OUTBOX_ID, request.delivery_id))
    if type(request) is HostStoreReplyOutboxReadByKeyRequestV1:
        _request_id(request.delivery_key, pending=True)
        return _obs_map((1, _OUTBOX_KEY, request.delivery_key))
    raise HostStoreOperationReadError("INVALID_REQUEST")


def decode_host_store_reply_outbox_read_request_v1(raw: bytes) -> HostStoreReplyOutboxReadRequestV1:
    """从原字节读取闭合的单项选择并保留原始 ID。

    Args:
        raw: 本次有界精确请求。
    Returns:
        唯一选择的 ID 或 key 请求。
    Raises:
        HostStoreOperationReadError: 请求有语法、宽度、键序或选择值错误。
    """
    reader = _request_reader(raw)
    size, tag = reader.envelope(3)
    reader.require(size == 3 and tag in (_OUTBOX_ID, _OUTBOX_KEY))
    value = _read_reply_outbox_text(reader, 2)
    reader.finish()
    _request_id(value, pending=tag == _OUTBOX_KEY)
    if tag == _OUTBOX_ID:
        return HostStoreReplyOutboxReadByIdRequestV1(value)
    return HostStoreReplyOutboxReadByKeyRequestV1(value)


def _validate_reply_outbox_list_request(request: HostStoreReplyOutboxListRequestV1) -> None:
    """验证列表的三个独立过滤字段。

    Args:
        request: 保留原值的列表选择。
    Returns:
        无。每项保留确切的原文本或缺席。
    Raises:
        HostStoreOperationReadError: 请求类型、标识或状态不合。
    """
    _request_require(type(request) is HostStoreReplyOutboxListRequestV1)
    _request_id(request.session_id, nullable=True, pending=True)
    _request_id(request.scene_name, nullable=True, pending=True)
    _validate_enum(request.state, _OUTBOX_STATES, optional=True, error_code="INVALID_REQUEST")


def encode_host_store_reply_outbox_list_request_v1(request: HostStoreReplyOutboxListRequestV1) -> bytes:
    """编码三个可选筛选项的精确请求。

    Args:
        request: 精确列表选择。
    Returns:
        包含三个值或明确 null 的规范请求。
    Raises:
        HostStoreOperationReadError: 原请求形状不合。
    """
    _validate_reply_outbox_list_request(request)
    return _obs_map((1, _OUTBOX_LIST, request.session_id, request.scene_name, request.state))


def decode_host_store_reply_outbox_list_request_v1(raw: bytes) -> HostStoreReplyOutboxListRequestV1:
    """完整读回可缺席筛选项并核对原取值。

    Args:
        raw: 本次有界精确列表请求。
    Returns:
        三个原筛选项。
    Raises:
        HostStoreOperationReadError: 请求结构、类型或状态错误。
    """
    reader = _request_reader(raw)
    reader.require(reader.envelope(5) == (5, _OUTBOX_LIST))
    request = HostStoreReplyOutboxListRequestV1(
        _read_reply_outbox_optional_text(reader, 2),
        _read_reply_outbox_optional_text(reader, 3),
        _read_reply_outbox_optional_text(reader, 4),
    )
    reader.finish()
    _validate_reply_outbox_list_request(request)
    return request


def _reply_outbox_row_values(row: ReplyOutboxReadRowV1) -> tuple[_ObservationScalar, ...]:
    """验证十二键的原业务行并返回嵌套上下文之前的十一项。

    Args:
        row: 本次公开的安全业务记录。
    Returns:
        原顺序、未经改写的十一个标量。
    Raises:
        HostStoreOperationReadError: 类型、状态、计数、错误或时间关系不合。
    """
    _schema_require(type(row) is ReplyOutboxReadRowV1)
    _bounded_text(row.delivery_id, _OBSERVATION_ID_CAP, identifier=True)
    for key in (row.delivery_key, row.session_id, row.scene_name, row.source_run_id):
        _bounded_text(key, _OBSERVATION_ID_CAP, identifier=True, trimmed=True)
    _bounded_text(row.reply_content, _OBSERVATION_LONG_TEXT_CAP, trimmed=True)
    _validate_enum(row.state, _OUTBOX_STATES)
    attempts = row.delivery_attempt_count
    _schema_require(
        _in_range(attempts, 0, _I64_MAX)
        and ((attempts == 0) == (row.state == ReplyOutboxState.PENDING_DELIVERY.value))
    )
    error = row.last_error_message
    if row.state in _OUTBOX_FAILED_STATES:
        _bounded_text(error, _OUTBOX_ERROR_CAP)
        _schema_require(error is not None and bool(error.strip()))
    else:
        _schema_require(error is None)
    _validate_observation_time(row.created_at)
    _validate_observation_time(row.updated_at)
    _schema_require(datetime.fromisoformat(row.updated_at) >= datetime.fromisoformat(row.created_at))
    return (row.delivery_id, row.delivery_key, row.session_id, row.scene_name, row.source_run_id, row.reply_content,
            row.state, attempts, error, row.created_at, row.updated_at)


def _read_reply_outbox_row(reader: _ObservationReader) -> ReplyOutboxReadRowV1:
    """依实际十二键严格读取公开行。

    Args:
        reader: 本次响应的单一有界读取器。
    Returns:
        已核的原行及交付上下文。
    Raises:
        HostStoreOperationReadError: 原形状、值或字段关系有漂移。
    """
    reader.require(reader.count(5, 12) == 12)
    delivery_id, delivery_key, session, scene, run_id = (_read_reply_outbox_text(reader, key) for key in range(5))
    content = _read_reply_outbox_text(reader, 5, _OBSERVATION_LONG_TEXT_CAP)
    state = _read_reply_outbox_text(reader, 6)
    attempts = reader.scalar(7)
    if type(attempts) is not int:
        raise HostStoreOperationReadError(reader.error_code)
    error = _read_reply_outbox_optional_text(reader, 8, _OUTBOX_ERROR_CAP)
    created = _read_reply_outbox_text(reader, 9, _OBSERVATION_SHORT_TEXT_CAP)
    updated = _read_reply_outbox_text(reader, 10, _OBSERVATION_SHORT_TEXT_CAP)
    reader.key(11)
    row = ReplyOutboxReadRowV1(delivery_id, delivery_key, session, scene, run_id, content, state, attempts,
                              error, created, updated, _read_delivery(reader))
    _reply_outbox_row_values(row)
    return row


def _append_reply_outbox_part(output: BytesIO, chunk: bytes, limit: int) -> None:
    """在完整包预算内写入一段确切原编码。

    Args:
        output: 本次唯一主包缓冲。
        chunk: 一个有单字段界的已编码片段。
        limit: 含预留尾部之后可占用的最大字节。
    Returns:
        无。保留原写入顺序。
    Raises:
        HostStoreOperationReadError: 完整包会超过硬上限。
    """
    if output.tell() + len(chunk) > limit:
        raise HostStoreOperationReadError("INTERNAL_INTEGRITY")
    output.write(chunk)


def _append_reply_outbox_row(output: BytesIO, row: ReplyOutboxReadRowV1, limit: int) -> None:
    """按字段追加规范公开行，以免超限行占用额外整段缓冲。

    Args:
        output: 本次唯一主包缓冲。
        row: 同一次响应的实际原记录。
        limit: 为原 footer 留出后可写的精确预算。
    Returns:
        无。十二键逐项写入，最后一键为八项交付上下文。
    Raises:
        HostStoreOperationReadError: 该行或整包不能形成精确响应。
    """
    values = _reply_outbox_row_values(row)
    context = _delivery_values(row.metadata)
    _append_reply_outbox_part(output, _header(5, len(values) + 1), limit)
    for key, value in enumerate(values):
        _append_reply_outbox_part(output, bytes((key,)), limit)
        _append_reply_outbox_part(output, _obs_scalar(value), limit)
    _append_reply_outbox_part(output, bytes((len(values),)) + _header(5, len(context)), limit)
    for key, value in enumerate(context):
        _append_reply_outbox_part(output, bytes((key,)), limit)
        _append_reply_outbox_part(output, _obs_scalar(value), limit)


def _accept_reply_outbox_order(
    seen: set[str], previous: tuple[str, str] | None, row: ReplyOutboxReadRowV1,
) -> tuple[str, str]:
    """仅证明原主键唯一和两个可见时间键的降序。

    Args:
        seen: 本包已核的原主键。
        previous: 前一行的原 updated_at、created_at。
        row: 已验证的当前行。
    Returns:
        当前两个保留原 ASCII 字面值的时间键。
    Raises:
        HostStoreOperationReadError: 原主键重复或两级时间顺序漂移。
    """
    # 只比较两项 ASCII 时间；相等时第三键由实际 SQLite 编码决定。
    ordering = row.updated_at, row.created_at
    _schema_require(row.delivery_id not in seen and (previous is None or previous >= ordering))
    seen.add(row.delivery_id)
    return ordering


def _reply_outbox_rows_root(count: int, array: memoryview) -> bytes:
    """从同一输出或输入缓冲的完整原数组跨度计算公开根。

    Args:
        count: 实际测得的行数。
        array: 包含原头在内的规范数组。
    Returns:
        原域分离的 32 字节摘要。
    Raises:
        无。上游限定引用长度和数量。
    """
    digest = sha256(_OUTBOX_ROWS_DOMAIN + count.to_bytes(8, "big") + len(array).to_bytes(8, "big"))
    digest.update(array)
    return digest.digest()


def _pack_reply_outbox_observation_v1(
    rows: Iterable[ReplyOutboxReadRowV1], count: int, epoch: int, writer_root: bytes,
    *, maximum: int, expected_root: bytes | None = None,
) -> bytes:
    """在已知实际数量下保留原序并按完整包预算生成响应。

    Args:
        rows: 原有序记录或同一次观察中的逐行记录流。
        count: 与原观察相同的准确条数。
        epoch: 原 writer epoch。
        writer_root: 原 writer receipt-chain head。
        maximum: 本次单读或列表所允许的最大条数。
        expected_root: 公开 encoder 必须复核的原数组根。
    Returns:
        含根和 writer 后缀的完整规范响应。
    Raises:
        HostStoreOperationReadError: 行、根、顺序、观察或整包超限。
    """
    if type(count) is int and count > _OBSERVATION_LIST_CAP:
        raise HostStoreOperationReadError("INTERNAL_INTEGRITY")
    _schema_require(_in_range(count, 0, maximum))
    _validate_run_observation(epoch, writer_root)
    footer = b"\x04" + _encode_scalar(epoch) + b"\x05" + _encode_scalar(writer_root)
    prefix = b"\x03" + _header(2, _OUTBOX_ROOT_WIDTH)
    # 逐行预算先扣完整摘要与 writer 尾部，边界处也必须交付整个包。
    limit = _OBSERVATION_RESPONSE_CAP - len(footer) - len(prefix) - _OUTBOX_ROOT_WIDTH
    seen: set[str] = set()
    previous: tuple[str, str] | None = None
    with BytesIO() as output:
        output.write(b"\xa6\x00\x01\x01" + _encode_scalar(count) + b"\x02")
        array_start = output.tell()
        output.write(_header(4, count))
        for row in rows:
            _schema_require(len(seen) < count)
            _append_reply_outbox_row(output, row, limit)
            previous = _accept_reply_outbox_order(seen, previous, row)
        _schema_require(len(seen) == count)
        with output.getbuffer() as view, view[array_start:] as array:
            root = _reply_outbox_rows_root(count, array)
        _schema_require(expected_root is None or (_is_bytes(expected_root, _OUTBOX_ROOT_WIDTH) and expected_root == root))
        output.write(prefix + root + footer)
        return output.getvalue()


def _decode_reply_outbox_observation_v1(
    raw: bytes, maximum: int,
) -> tuple[tuple[ReplyOutboxReadRowV1, ...], bytes, int, bytes]:
    """由原包读取确切行、根和 writer 观察。

    Args:
        raw: 完整规范响应字节。
        maximum: 本次公开操作的计数上限。
    Returns:
        原有序行、公开数组根、writer epoch 和原 head。
    Raises:
        HostStoreOperationReadError: 包型、行数、原顺序、根或容量失配。
    """
    _schema_require(type(raw) is bytes)
    if len(raw) > _OBSERVATION_RESPONSE_CAP:
        raise HostStoreOperationReadError("INTERNAL_INTEGRITY")
    reader = _RunReader(raw)
    reader.require(reader.count(5, 6) == 6)
    version = reader.scalar(0)
    reader.require(type(version) is int and version == 1)
    count = reader.scalar(1)
    if type(count) is not int:
        raise HostStoreOperationReadError(reader.error_code)
    if count > _OBSERVATION_LIST_CAP:
        raise HostStoreOperationReadError("INTERNAL_INTEGRITY")
    reader.require(0 <= count <= maximum)
    reader.key(2)
    array_start = reader.offset
    reader.require(reader.count(4, maximum) == count)
    seen: set[str] = set()
    previous: tuple[str, str] | None = None
    rows: list[ReplyOutboxReadRowV1] = []
    for _ in range(count):
        row = _read_reply_outbox_row(reader)
        previous = _accept_reply_outbox_order(seen, previous, row)
        rows.append(row)
    array_end = reader.offset
    root = reader.fixed_bytes(3, _OUTBOX_ROOT_WIDTH)
    epoch = reader.scalar(4)
    writer_root = reader.fixed_bytes(5, _OUTBOX_ROOT_WIDTH)
    reader.finish()
    if root is None or type(epoch) is not int or writer_root is None:
        raise HostStoreOperationReadError(reader.error_code)
    _validate_run_observation(epoch, writer_root)
    with memoryview(raw) as view, view[array_start:array_end] as array:
        reader.require(root == _reply_outbox_rows_root(count, array))
    return tuple(rows), root, epoch, writer_root


def encode_host_store_reply_outbox_read_response_v1(response: HostStoreReplyOutboxReadResponseV1) -> bytes:
    """编码零或一条原公开记录及 writer 观察。

    Args:
        response: 本次单项查询的确切不可变响应。
    Returns:
        完整六键规范响应。
    Raises:
        HostStoreOperationReadError: 类型、条数、观察或根非法。
    """
    _schema_require(type(response) is HostStoreReplyOutboxReadResponseV1 and type(response.rows) is tuple)
    _schema_require(_is_bytes(response.rows_root_sha256, _OUTBOX_ROOT_WIDTH))
    return _pack_reply_outbox_observation_v1(
        response.rows, response.count, response.observed_writer_epoch, response.observed_writer_root_sha256,
        maximum=1, expected_root=response.rows_root_sha256,
    )


def decode_host_store_reply_outbox_read_response_v1(raw: bytes) -> HostStoreReplyOutboxReadResponseV1:
    """读取精确单项响应并核原根。

    Args:
        raw: 完整规范响应。
    Returns:
        实际零或一条原行及 writer 观察。
    Raises:
        HostStoreOperationReadError: 原形状、条数、观察或根错误。
    """
    return HostStoreReplyOutboxReadResponseV1(*_decode_reply_outbox_observation_v1(raw, 1))


def encode_host_store_reply_outbox_list_response_v1(response: HostStoreReplyOutboxListResponseV1) -> bytes:
    """编码有界原列表及 writer 观察。

    Args:
        response: 本次列表的不可变响应。
    Returns:
        完整六键规范响应。
    Raises:
        HostStoreOperationReadError: 类型、条数、顺序、容量或根非法。
    """
    _schema_require(type(response) is HostStoreReplyOutboxListResponseV1 and type(response.rows) is tuple)
    _schema_require(_is_bytes(response.rows_root_sha256, _OUTBOX_ROOT_WIDTH))
    return _pack_reply_outbox_observation_v1(
        response.rows, response.count, response.observed_writer_epoch, response.observed_writer_root_sha256,
        maximum=_OBSERVATION_LIST_CAP, expected_root=response.rows_root_sha256,
    )


def decode_host_store_reply_outbox_list_response_v1(raw: bytes) -> HostStoreReplyOutboxListResponseV1:
    """读取原顺序的完整列表并核公开根。

    Args:
        raw: 完整列表响应。
    Returns:
        同一次观察的原列表、原根和 writer 观察。
    Raises:
        HostStoreOperationReadError: 原数据、容量、顺序或根不合。
    """
    return HostStoreReplyOutboxListResponseV1(*_decode_reply_outbox_observation_v1(raw, _OBSERVATION_LIST_CAP))
