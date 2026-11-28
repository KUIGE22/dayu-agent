"""O20 F 原字节解析的内部实现。"""

from dataclasses import dataclass, field
from enum import StrEnum
from hashlib import sha256
from re import fullmatch
from typing import Literal, TypeAlias
from uuid import UUID

from dayu.contracts.agent_execution import (
    ProviderObservationAuthorityV1,
    ReceiptEntryV1,
    encode_receipt_entry_v1,
    encode_run_provider_receipt_v1,
    hash_run_provider_receipt_v1,
    parse_receipt_entry_v1,
    parse_run_provider_receipt_v1,
)
from dayu.host.host_store_v3_operation_contracts import (
    HostStoreFirstSendIntentRequestV1,
    decode_host_store_first_send_intent_request_v1,
    decode_host_store_runtime_slot_reserve_request_v1,
    first_send_request_wire_v1,
    runtime_slot_request_wire_v1,
    runtime_slot_result_wire_v1,
)
from dayu.packaging.host_store_v3.receipt_archive import (
    HostStoreOperationReceiptSchemaError,
    HostStoreOperationReceiptV1,
    HostStoreReceiptArchiveSerializerV1,
)

from .o20_f_ipc_codec import F_MAX_BYTES, WRAPPER_MAX_BYTES

_DOMAIN = b"DAYU_O20_STAGED_HOST_SEND_V1\0"
_I64_MAX = (1 << 63) - 1
_MAX_UTC_US = 253_402_300_799_999_999
_A0_REQUEST_MAX_BYTES = 32_768
_A0_RESULT_MAX_BYTES = 65_536
_SEND_INTENT_RECEIPT_MAX_BYTES = 8_192
_HOST_RUN_ID_MAX_BYTES = 256
_F_ROUTE_FIXED_BYTES = 112
_F_SCOPE_FIXED_BYTES = 181
_Block: TypeAlias = Literal[
    "envelope", "route", "scope", "definition", "authority", "fingerprint", "no_io", "send", "leaf", "projection"
]


class CanonicalFErrorCode(StrEnum):
    """解码失败类别。"""

    INPUT_TYPE = "INPUT_TYPE"
    CAP = "CAP"
    TRUNCATED = "TRUNCATED"
    DOMAIN = "DOMAIN"
    TRAILING = "TRAILING"
    FIELD = "FIELD"
    DEFINITION = "DEFINITION"
    AUTHORITY = "AUTHORITY"
    A0_SCHEMA = "A0_SCHEMA"
    A0_RELATION = "A0_RELATION"
    REQUEST = "REQUEST"
    RESULT = "RESULT"
    LEAF = "LEAF"
    RELATION = "RELATION"


class CanonicalFCandidateDecodeError(ValueError):
    """仅公开固定错误类别、块和偏移。"""

    def __init__(self, code: CanonicalFErrorCode, block: _Block, offset: int) -> None:
        """保存固定错误定位，不携带候选原文。

        Args:
            code: 解码失败类别。
            block: 失败所在的封闭数据块。
            offset: 原始字节中的失败偏移。
        Returns:
            无。
        Raises:
            无；仅初始化异常字段。
        """
        self.code = code
        self.block = block
        self.offset = offset
        super().__init__(code, block, offset)


@dataclass(frozen=True, slots=True)
class CandidateRouteV1:
    """按原业务键定位的候选路由。"""

    installation_id: UUID
    ledger_id: UUID
    admission_id: UUID
    invocation_id: UUID
    actual_database_oid: int
    relay_oid: int
    invocation_version: int
    intent_sha256: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class CandidateScopeV1:
    """F 中声明的安装范围。"""

    scope_sha256: bytes = field(repr=False)
    slot_sha256: bytes = field(repr=False)
    database_observation_sha256: bytes = field(repr=False)
    catalog_sha256: bytes = field(repr=False)
    activation_manifest_sha256: bytes = field(repr=False)
    fence_device: int
    fence_inode: int
    schema_user_version: int
    transform_bitmap: int


@dataclass(frozen=True, slots=True)
class CandidateDefinerV1:
    """F 中的单条定义历史。"""

    segment_id: int
    ordinal: int
    receipt_sha256: bytes = field(repr=False)
    operation: Literal[1, 2, 3]
    post_M: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class _A0Wire:
    """尚未经过原归档 codec 核对的 A0 头与 wrapper 原文。"""

    ordinal: int
    post_writer_epoch: int
    receipt_sha256: bytes = field(repr=False)
    request_sha256: bytes = field(repr=False)
    result_sha256: bytes = field(repr=False)
    post_business_root_sha256: bytes = field(repr=False)
    post_M: bytes = field(repr=False)
    raw_wrapper: bytes = field(repr=False)
    offset: int


@dataclass(frozen=True, slots=True)
class _FWire:
    """已按有界 wire 切分、尚待跨块关系验证的 F 原件。"""

    route: CandidateRouteV1
    scope: CandidateScopeV1
    definition: tuple[CandidateDefinerV1, CandidateDefinerV1, CandidateDefinerV1]
    authority: ProviderObservationAuthorityV1 = field(repr=False)
    provider_request_fingerprint: bytes = field(repr=False)
    no_io: _A0Wire
    send: _A0Wire
    leaf: bytes = field(repr=False)
    leaf_sha256: bytes = field(repr=False)
    leaf_offset: int


class _Cursor:
    """跟踪数据块与原文偏移的有界只读游标。"""

    def __init__(self, raw: bytes) -> None:
        """初始化原文及起始位置。

        Args:
            raw: 上游已核对类型和总长度的 F 原文。
        Returns:
            无。
        Raises:
            无；不在此处校验原文内容。
        """
        self.raw = raw
        self.offset = 0
        self.block: _Block = "envelope"

    def take(self, size: int) -> bytes:
        """读取指定字节数并推进偏移。

        Args:
            size: 上游给出的读取字节数。
        Returns:
            当前偏移开始的原文字节。
        Raises:
            CanonicalFCandidateDecodeError: 剩余原文不足，类别为 TRUNCATED。
        """
        start = self.offset
        if size > len(self.raw) - start:
            raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.TRUNCATED, self.block, start)
        self.offset += size
        return self.raw[start:self.offset]

    def uint(self, width: int, minimum: int, maximum: int) -> int:
        """读取指定宽度的大端无符号整数并校验闭区间。

        Args:
            width: 整数字段占用的字节数。
            minimum: 允许的最小值。
            maximum: 允许的最大值。
        Returns:
            已通过范围检查的整数。
        Raises:
            CanonicalFCandidateDecodeError: 原文截断或字段超出范围。
        """
        start = self.offset
        value = int.from_bytes(self.take(width), "big")
        if not minimum <= value <= maximum:
            raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.FIELD, self.block, start)
        return value

    def uuid(self, *, nonzero: bool = False) -> UUID:
        """读取固定宽度 UUID，并按要求拒绝全零值。

        Args:
            nonzero: 是否要求 UUID 非零。
        Returns:
            从原文字节构造的 UUID。
        Raises:
            CanonicalFCandidateDecodeError: 原文截断或出现不允许的全零 UUID。
        """
        start = self.offset
        value = UUID(bytes=self.take(16))
        if nonzero and value.int == 0:
            raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.FIELD, self.block, start)
        return value

    def sized(self, width: int, maximum: int) -> bytes:
        """按有界长度前缀读取非空字节串。

        Args:
            width: 长度前缀占用的字节数。
            maximum: 允许的最大内容长度。
        Returns:
            长度前缀之后的原始内容。
        Raises:
            CanonicalFCandidateDecodeError: 长度越界或原文截断。
        """
        return self.take(self.uint(width, 1, maximum))

    def digest(self) -> bytes:
        """读取固定宽度的 SHA-256 摘要。

        Args:
            无。
        Returns:
            32 字节原摘要，不在此处复算。
        Raises:
            CanonicalFCandidateDecodeError: 摘要字节不足。
        """
        return self.take(32)


def _read_definer(cursor: _Cursor) -> CandidateDefinerV1:
    """读取一条有界定义历史定位。

    Args:
        cursor: 已定位到定义历史的原文游标。
    Returns:
        定义回执的位置、摘要、操作与后像清单摘要。
    Raises:
        CanonicalFCandidateDecodeError: 字段越界、原文截断或操作不属于三种定义操作。
    """
    segment_id = cursor.uint(8, 1, _I64_MAX)
    ordinal = cursor.uint(8, 1, _I64_MAX)
    receipt = cursor.digest()
    offset = cursor.offset
    operation = cursor.take(1)[0]
    match operation:
        case 1 | 2 | 3:
            return CandidateDefinerV1(segment_id, ordinal, receipt, operation, cursor.digest())
        case _:
            raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.DEFINITION, "definition", offset)


def _read_authority(cursor: _Cursor) -> ProviderObservationAuthorityV1:
    """读取并核对原提供方观察授权字段。

    Args:
        cursor: 已定位到授权块的原文游标。
    Returns:
        包含父键、run、原尝试和发行范围的授权元组。
    Raises:
        CanonicalFCandidateDecodeError: 原文截断、编码无效、字段越界或授权时间范围不合法。
    """
    offset = cursor.offset
    tenant, job, correlation = cursor.uuid(), cursor.uuid(), cursor.uuid()
    run_bytes = cursor.sized(2, _HOST_RUN_ID_MAX_BYTES)
    try:
        run = run_bytes.decode("utf-8")
    except UnicodeDecodeError as error:
        raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.AUTHORITY, "authority", offset) from error
    attempt, send_id = cursor.uuid(), cursor.uuid()
    fence = cursor.uint(8, 1, _I64_MAX)
    issued = cursor.uint(8, 0, _MAX_UTC_US)
    expiry = cursor.uint(8, 0, _MAX_UTC_US)
    dispatch = cursor.uint(8, 0, 0)
    sink, binding, fingerprint = cursor.digest().hex(), cursor.digest().hex(), cursor.digest().hex()
    if fullmatch(r"run_[0-9a-f]{32}", run) is None or expiry <= issued:
        raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.AUTHORITY, "authority", offset)
    return tenant, job, correlation, run, attempt, send_id, fence, issued, expiry, dispatch, sink, binding, fingerprint


def _read_a0(cursor: _Cursor) -> _A0Wire:
    """读取单条 A0 的短头与有界原 wrapper。

    Args:
        cursor: 已定位到 NO_IO 或 SEND 块的原文游标。
    Returns:
        尚待原归档 codec 校验的 A0 wire。
    Raises:
        CanonicalFCandidateDecodeError: 原文截断、序号越界或 wrapper 长度不合法。
    """
    offset = cursor.offset
    return _A0Wire(
        cursor.uint(8, 1, _I64_MAX), cursor.uint(8, 1, _I64_MAX),
        cursor.digest(), cursor.digest(), cursor.digest(), cursor.digest(), cursor.digest(),
        cursor.sized(4, WRAPPER_MAX_BYTES), offset,
    )


def _read_wire(raw: bytes) -> _FWire:
    """读取有界 wire，暂不认证原回执及跨块关系。

    Args:
        raw: 待解析的完整 F 原文。
    Returns:
        已切分的路由、范围、定义历史、授权、两条 A0 与首叶。
    Raises:
        CanonicalFCandidateDecodeError: 类型、总长、域、字段或尾随字节不合法。
    """
    if type(raw) is not bytes:
        raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.INPUT_TYPE, "envelope", 0)
    if not 1 <= len(raw) <= F_MAX_BYTES:
        raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.CAP, "envelope", 0)
    cursor = _Cursor(raw)
    if cursor.take(len(_DOMAIN)) != _DOMAIN:
        raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.DOMAIN, "envelope", 0)

    cursor.block = "route"
    route = CandidateRouteV1(
        cursor.uuid(nonzero=True), cursor.uuid(nonzero=True), cursor.uuid(nonzero=True), cursor.uuid(nonzero=True),
        cursor.uint(4, 1, (1 << 32) - 1), cursor.uint(4, 1, (1 << 32) - 1),
        cursor.uint(8, 1, _I64_MAX), cursor.digest(),
    )
    cursor.block = "scope"
    scope = CandidateScopeV1(
        cursor.digest(), cursor.digest(), cursor.digest(), cursor.digest(), cursor.digest(),
        cursor.uint(8, 0, _I64_MAX), cursor.uint(8, 1, _I64_MAX), cursor.uint(4, 1, (1 << 31) - 1),
        cursor.uint(1, 3, 3),
    )
    cursor.block = "definition"
    definition_offset = cursor.offset
    if cursor.take(1) != b"\x03":
        raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.DEFINITION, "definition", definition_offset)
    definition = _read_definer(cursor), _read_definer(cursor), _read_definer(cursor)

    cursor.block = "authority"
    authority = _read_authority(cursor)
    cursor.block = "fingerprint"
    fingerprint = cursor.digest()
    cursor.block = "no_io"
    no_io = _read_a0(cursor)
    cursor.block = "send"
    send = _read_a0(cursor)
    cursor.block = "leaf"
    leaf_offset = cursor.offset
    leaf, leaf_sha = cursor.sized(4, _SEND_INTENT_RECEIPT_MAX_BYTES), cursor.digest()
    if cursor.offset != len(raw):
        raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.TRAILING, "envelope", cursor.offset)
    return _FWire(route, scope, definition, authority, fingerprint, no_io, send, leaf, leaf_sha, leaf_offset)


def _read_receipt(
    wire: _A0Wire,
    *,
    block: Literal["no_io", "send"],
    activation_manifest: bytes,
) -> HostStoreOperationReceiptV1:
    """使用原 archive codec 验证回执和对应的 F 头。

    Args:
        wire: 待核对的 A0 短头及 wrapper 原文。
        block: 标识 NO_IO 或 SEND 的错误定位块。
        activation_manifest: F 声明的当前激活清单摘要。
    Returns:
        与原文编码、短头及清单一致的原操作回执。
    Raises:
        CanonicalFCandidateDecodeError: 归档格式、回执关系或请求与结果长度失配。
    """
    try:
        receipt = HostStoreReceiptArchiveSerializerV1.decode_receipt(wire.raw_wrapper)
        encoded = HostStoreReceiptArchiveSerializerV1.encode_receipt(receipt)
    except HostStoreOperationReceiptSchemaError as error:
        raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.A0_SCHEMA, block, wire.offset) from error
    if encoded != wire.raw_wrapper:
        raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.A0_SCHEMA, block, wire.offset)

    fields = receipt.body.fields
    expected_operation = (
        "OUTCOME_RUNTIME_SLOT_RESERVE_V1" if block == "no_io" else "OUTCOME_PROVIDER_RECEIPT_APPEND_V1"
    )
    (
        ordinal, _, _, operation, version, operation_class, request_hash, request_bytes,
        _, _, post_epoch, _, post_root, result_code, result_hash, result_bytes, post_m,
    ) = fields[:17]
    if (
        ordinal != wire.ordinal
        or post_epoch != wire.post_writer_epoch
        or operation != expected_operation
        or version != 1
        or operation_class != "MUTATION"
        or result_code != "APPLIED"
        or receipt.receipt_sha256 != wire.receipt_sha256.hex()
        or request_hash != wire.request_sha256
        or result_hash != wire.result_sha256
        or post_root != wire.post_business_root_sha256
        or post_m != wire.post_M
        or post_m != activation_manifest
        or any(value is not None for value in fields[17:99])
    ):
        raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.A0_RELATION, block, wire.offset)
    if type(request_bytes) is not bytes or not 1 <= len(request_bytes) <= _A0_REQUEST_MAX_BYTES:
        raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.REQUEST, block, wire.offset)
    if type(result_bytes) is not bytes or not 1 <= len(result_bytes) <= _A0_RESULT_MAX_BYTES:
        raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.RESULT, block, wire.offset)
    return receipt


@dataclass(frozen=True, slots=True)
class CandidateA0V1:
    """候选 A0 的原回执及原始字节。"""

    ordinal: int
    post_writer_epoch: int
    receipt_sha256: bytes = field(repr=False)
    request_sha256: bytes = field(repr=False)
    result_sha256: bytes = field(repr=False)
    post_business_root_sha256: bytes = field(repr=False)
    post_M: bytes = field(repr=False)
    raw_wrapper: bytes = field(repr=False)
    receipt: HostStoreOperationReceiptV1 = field(repr=False)


@dataclass(frozen=True, slots=True)
class StableHostProjectionCandidateV1:
    """仅由 F 内部关系导出的候选投影。"""

    writer_binding_sha256: str = field(repr=False)
    operation_receipt_ordinal: int
    operation_receipt_sha256: str = field(repr=False)
    request_sha256: str = field(repr=False)
    result_sha256: str = field(repr=False)
    writer_epoch: int
    post_root_sha256: str = field(repr=False)
    request_ordinal: int
    lifecycle_ordinal: int
    provider_request_fingerprint: str = field(repr=False)
    send_intent_receipt_bytes: bytes = field(repr=False)
    send_intent_receipt_sha256: str = field(repr=False)


@dataclass(frozen=True, slots=True)
class CanonicalFCandidateV1:
    """保留原始字节的候选证据。"""

    raw_bytes: bytes = field(repr=False)
    transport_bytes_sha256: str = field(repr=False)
    route: CandidateRouteV1
    scope: CandidateScopeV1
    definition: tuple[CandidateDefinerV1, CandidateDefinerV1, CandidateDefinerV1]
    authority: ProviderObservationAuthorityV1 = field(repr=False)
    provider_request_fingerprint: bytes = field(repr=False)
    no_io: CandidateA0V1
    send: CandidateA0V1
    first_leaf_bytes: bytes = field(repr=False)
    first_leaf_sha256: str = field(repr=False)
    stable_host_projection: StableHostProjectionCandidateV1


def _candidate_a0(wire: _A0Wire, receipt: HostStoreOperationReceiptV1) -> CandidateA0V1:
    """组合已核对的 A0 原文和回执候选。

    Args:
        wire: 已通过关系检查的 A0 wire。
        receipt: 对应的原操作回执。
    Returns:
        保留原始 wrapper 与摘要的 A0 候选。
    Raises:
        无；此处仅组合上游已核对的数据。
    """
    return CandidateA0V1(
        wire.ordinal, wire.post_writer_epoch, wire.receipt_sha256, wire.request_sha256,
        wire.result_sha256, wire.post_business_root_sha256, wire.post_M, wire.raw_wrapper, receipt,
    )


def _verify_no_io(wire: _FWire, receipt: HostStoreOperationReceiptV1) -> int:
    """核对 NO_IO 原请求、授权和规范结果。

    Args:
        wire: 已切分的 F 原件。
        receipt: 已通过归档关系检查的 NO_IO 回执。
    Returns:
        原回执中经结果重编码验证的 UTC 微秒。
    Raises:
        CanonicalFCandidateDecodeError: 字段类型、请求、授权或结果不一致。
    """
    fields = receipt.body.fields
    raw, utc = fields[7], fields[101]
    if type(raw) is not bytes or type(utc) is not int:
        raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.A0_SCHEMA, "no_io", wire.no_io.offset)
    try:
        request = decode_host_store_runtime_slot_reserve_request_v1(raw)
        expected_raw, digest, semantic = runtime_slot_request_wire_v1(request)
    except ValueError as error:
        raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.REQUEST, "no_io", wire.no_io.offset) from error
    if (expected_raw, digest, semantic) != (fields[7], fields[6], fields[8]) or request.authority != wire.authority:
        raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.REQUEST, "no_io", wire.no_io.offset)
    try:
        result, result_hash = runtime_slot_result_wire_v1(request, utc)
    except ValueError as error:
        raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.RESULT, "no_io", wire.no_io.offset) from error
    if (result, result_hash) != (fields[15], fields[14]):
        raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.RESULT, "no_io", wire.no_io.offset)
    return utc


def _verify_send(
    wire: _FWire, receipt: HostStoreOperationReceiptV1,
) -> tuple[HostStoreFirstSendIntentRequestV1, ReceiptEntryV1, int]:
    """核对 SEND 原请求、NO_IO 前驱和规范结果首叶。

    Args:
        wire: 已切分的 F 原件。
        receipt: 已通过归档关系检查的 SEND 回执。
    Returns:
        原首发请求、结果回执项及 SEND 的 UTC 微秒。
    Raises:
        CanonicalFCandidateDecodeError: 字段类型、请求谱系或结果编码与摘要失配。
    """
    fields = receipt.body.fields
    raw, result, utc = fields[7], fields[15], fields[101]
    if type(raw) is not bytes or type(result) is not bytes or type(utc) is not int:
        raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.A0_SCHEMA, "send", wire.send.offset)
    try:
        request = decode_host_store_first_send_intent_request_v1(raw)
        expected_raw, digest, semantic = first_send_request_wire_v1(request)
    except ValueError as error:
        raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.REQUEST, "send", wire.send.offset) from error
    if (
        (expected_raw, digest, semantic) != (fields[7], fields[6], fields[8])
        or request.authority != wire.authority
        or request.provider_request_fingerprint != wire.provider_request_fingerprint
        or request.no_io_receipt_ordinal != wire.no_io.ordinal
        or request.no_io_receipt_sha256 != wire.no_io.receipt_sha256
    ):
        raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.REQUEST, "send", wire.send.offset)
    try:
        entry = parse_receipt_entry_v1(result)
        canonical_result = encode_receipt_entry_v1(entry)
    except ValueError as error:
        raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.RESULT, "send", wire.send.offset) from error
    operation = b"OUTCOME_PROVIDER_RECEIPT_APPEND_V1"
    result_hash = sha256(
        b"DAYU_HOST_STORE_CANONICAL_RESULT_V1\0"
        + len(operation).to_bytes(4, "big") + operation
        + (1).to_bytes(4, "big")
        + len(result).to_bytes(4, "big") + result
    ).digest()
    if canonical_result != result or result_hash != wire.send.result_sha256:
        raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.RESULT, "send", wire.send.offset)
    return request, entry, utc


def _verify_order(
    wire: _FWire,
    no_io: HostStoreOperationReceiptV1,
    send: HostStoreOperationReceiptV1,
    no_io_utc: int,
    send_utc: int,
) -> None:
    """核对定义历史、两条原回执及其 UTC 顺序。

    Args:
        wire: 包含定义历史和原授权范围的 F 原件。
        no_io: 已核对的 NO_IO 回执。
        send: 已核对的 SEND 回执。
        no_io_utc: NO_IO 回执中的 UTC 微秒。
        send_utc: SEND 回执中的 UTC 微秒。
    Returns:
        无。
    Raises:
        CanonicalFCandidateDecodeError: 定义顺序、回执连续关系或授权时序失配。
    """
    first, second, third = wire.definition
    if (
        first.operation != 1
        or {first.operation, second.operation, third.operation} != {1, 2, 3}
        or not first.ordinal < second.ordinal < third.ordinal < wire.no_io.ordinal
        or not first.segment_id <= second.segment_id <= third.segment_id
        or third.post_M != wire.scope.activation_manifest_sha256
    ):
        raise CanonicalFCandidateDecodeError(
            CanonicalFErrorCode.RELATION, "definition", len(_DOMAIN) + _F_ROUTE_FIXED_BYTES + _F_SCOPE_FIXED_BYTES,
        )

    no_io_fields, send_fields = no_io.body.fields, send.body.fields
    no_io_segment, no_io_in_segment = no_io_fields[1], no_io_fields[2]
    send_segment, send_in_segment = send_fields[1], send_fields[2]
    if (
        type(no_io_segment) is not int
        or type(no_io_in_segment) is not int
        or no_io_segment < third.segment_id
        or (wire.no_io.ordinal == third.ordinal + 1 and no_io_fields[102] != third.receipt_sha256)
    ):
        raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.RELATION, "no_io", wire.no_io.offset)
    ordinal_distance = wire.send.ordinal - wire.no_io.ordinal
    if (
        type(send_segment) is not int
        or type(send_in_segment) is not int
        or ordinal_distance <= 0
        or send_segment < no_io_segment
        # 原 archive scanner 在同段内逐条递增全局和段内序号。
        or (send_segment == no_io_segment and send_in_segment - no_io_in_segment != ordinal_distance)
    ):
        raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.RELATION, "send", wire.send.offset)
    if ordinal_distance == 1 and (
        send_fields[102] != wire.no_io.receipt_sha256
        or send_fields[11] != wire.no_io.post_business_root_sha256
    ):
        raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.RELATION, "send", wire.send.offset)
    if no_io_utc < wire.authority[7]:
        raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.RELATION, "no_io", wire.no_io.offset)
    if not no_io_utc <= send_utc < wire.authority[8]:
        raise CanonicalFCandidateDecodeError(CanonicalFErrorCode.RELATION, "send", wire.send.offset)


def _verify_leaf(
    wire: _FWire, request: HostStoreFirstSendIntentRequestV1, entry: ReceiptEntryV1, send_utc: int,
) -> None:
    """核对原首叶、SEND 结果项与请求身份。

    Args:
        wire: 含首叶原文及声明摘要的 F 原件。
        request: 已核对的首发请求。
        entry: SEND 结果中的原回执项。
        send_utc: 原 SEND 回执中的 UTC 微秒。
    Returns:
        无。
    Raises:
        CanonicalFCandidateDecodeError: 首叶格式、规范编码、摘要或请求身份关系不一致。
    """
    error = CanonicalFCandidateDecodeError(CanonicalFErrorCode.LEAF, "leaf", wire.leaf_offset)
    try:
        leaf = parse_run_provider_receipt_v1(wire.leaf)
        canonical = encode_run_provider_receipt_v1(leaf)
        digest = hash_run_provider_receipt_v1(leaf)
    except ValueError as cause:
        raise error from cause
    route, model, account = (
        value.hex() if value is not None else None
        for value in (request.route_sha256, request.model_sha256, request.account_sha256)
    )
    # The original leaf/entry codecs enforce usage contents and identity hash for SEND_INTENT.
    if (
        canonical != wire.leaf
        or leaf != entry.receipt
        or digest != entry.receipt_sha256
        or digest != wire.leaf_sha256.hex()
        or entry.lifecycle_ordinal != 0
        or entry.request_fingerprint != wire.provider_request_fingerprint.hex()
        or entry.provider_operation_identity_state != "NOT_OBSERVED"
        or leaf.request_ordinal != 0
        or leaf.lifecycle_state != "SEND_INTENT"
        or leaf.run_id != wire.authority[3]
        or (leaf.route_sha256, leaf.model_sha256, leaf.account_sha256) != (route, model, account)
        or leaf.provider_request_id is not None
        or leaf.occurred_at_utc_us != send_utc
    ):
        raise error


def decode_canonical_f_candidate_v1(raw: bytes) -> CanonicalFCandidateV1:
    """解码原 F 并校验全部内部关系，不认证外部来源。

    Args:
        raw: 有界的完整 F 原文字节。
    Returns:
        保留原始字节、原回执和稳定 Host 投影的候选。
    Raises:
        CanonicalFCandidateDecodeError: 原文格式、回执、时序、首叶或跨块关系失配。
    """
    wire = _read_wire(raw)
    activation_manifest = wire.scope.activation_manifest_sha256
    no_io = _read_receipt(wire.no_io, block="no_io", activation_manifest=activation_manifest)
    send = _read_receipt(wire.send, block="send", activation_manifest=activation_manifest)
    no_io_utc = _verify_no_io(wire, no_io)
    request, entry, send_utc = _verify_send(wire, send)
    _verify_order(wire, no_io, send, no_io_utc, send_utc)
    _verify_leaf(wire, request, entry, send_utc)
    writer_binding = sha256(
        b"DAYU_O20_WRITER_BINDING_V1\0"
        + wire.route.ledger_id.bytes + wire.route.admission_id.bytes + wire.scope.scope_sha256
    ).hexdigest()
    leaf_sha256 = wire.leaf_sha256.hex()
    projection = StableHostProjectionCandidateV1(
        writer_binding, wire.send.ordinal, wire.send.receipt_sha256.hex(),
        wire.send.request_sha256.hex(), wire.send.result_sha256.hex(), wire.send.post_writer_epoch,
        wire.send.post_business_root_sha256.hex(), entry.receipt.request_ordinal,
        entry.lifecycle_ordinal, wire.provider_request_fingerprint.hex(), wire.leaf, leaf_sha256,
    )
    return CanonicalFCandidateV1(
        raw, sha256(raw).hexdigest(), wire.route, wire.scope, wire.definition, wire.authority,
        wire.provider_request_fingerprint, _candidate_a0(wire.no_io, no_io), _candidate_a0(wire.send, send),
        wire.leaf, leaf_sha256, projection,
    )
