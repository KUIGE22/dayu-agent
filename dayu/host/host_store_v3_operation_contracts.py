"""Host V3 固定操作目录与私有只读投影的字节合同。"""

from dataclasses import dataclass
from datetime import datetime
from io import BytesIO
import re
from typing import Callable, Iterable, Literal, TypeVar, cast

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
    "SCHEMA_VERIFY_V3", "WRITER_STATE_READ_V1",
    "SESSION_READ_V1", "SESSION_LIST_V1", "CONCURRENCY_READ_V1",
    "PENDING_TURN_READ_V1", "PENDING_TURN_LIST_V1",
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
        当前缺失的 37 项操作 ID。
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
