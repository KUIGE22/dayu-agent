"""Host V3 固定操作目录与两条私有只读投影的字节合同。"""

from dataclasses import dataclass
from typing import Literal, cast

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
_COMPILED_READ_IDS = ("SCHEMA_VERIFY_V3", "WRITER_STATE_READ_V1")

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
HostStoreOperationReadErrorCode = Literal["INVALID_REQUEST", "SCHEMA_DRIFT"]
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
        无。目录和现有两项均为代码内固定值。
    Returns:
        当前缺失的 42 项操作 ID。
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


class _WriterReader:
    """只消费有限封闭 writer 标量的读取器。"""

    def __init__(self, raw: bytes) -> None:
        """绑定已验包络的输入。

        Args:
            raw: 最多 512 字节的规范响应候选。
        Returns:
            无。
        Raises:
            无。
        """
        self.raw = raw
        self.offset = len(_WRITER_RESPONSE_PREFIX)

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
        _schema_require(end <= len(self.raw))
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
        _schema_require(info < 28)
        width = 1 << (info - 24)
        value = int.from_bytes(self._take(width), "big")
        _schema_require(value >= (24, 256, 65_536, 4_294_967_296)[info - 24])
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
        _schema_require(self._take(1) == bytes((key,)))
        initial = self._take(1)[0]
        if initial == 0xF6:
            return None
        major = initial >> 5
        _schema_require(major in (0, 2, 3))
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
    reader = _WriterReader(raw)
    values = tuple(reader.field(key) for key in range(len(HOST_STORE_WRITER_STATE_COLUMNS_V1)))
    _schema_require(reader.offset == len(raw))
    return HostStoreWriterStateReadResponseV1(WriterRecordV1(*cast(_WriterTuple, values)))
