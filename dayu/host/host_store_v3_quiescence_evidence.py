"""F0_CORE V2 停写证据的唯一纯字节 owner，不执行存储或外部采样。"""

from __future__ import annotations

import base64
import binascii
import hashlib
import re
import struct
from dataclasses import dataclass
from typing import Literal, TypeAlias, TypeVar

from dayu.contracts.agent_canonical_json import (
    CanonicalInteger, CanonicalRecord, CanonicalValue,
    encode_canonical_json, parse_canonical_json, require_bounded_integer,
    require_record_keys,
)
from dayu.host.host_store_v3_quiescence import (
    decode_host_store_legacy_writer_quiescence_request_v1,
    encode_host_store_legacy_writer_quiescence_request_v1,
    decode_host_store_legacy_writer_quiescence_begin_v1,
    encode_host_store_legacy_writer_quiescence_begin_v1,
    decode_host_store_legacy_writer_quiescence_sample1_continuation_v1,
    encode_host_store_legacy_writer_quiescence_sample1_continuation_v1,
    decode_host_store_legacy_writer_quiescence_sample2_continuation_v1,
    encode_host_store_legacy_writer_quiescence_sample2_continuation_v1,
    decode_host_store_legacy_writer_quiescence_v1,
    encode_host_store_legacy_writer_quiescence_v1,
)

__all__ = ['HostStoreQuiescenceAttemptKeyV2', 'HostStoreQuiescenceEpochAllocationV2', 'HostStoreQuiescenceRequestBindingV2', 'HostStoreQuiescenceBeginPublicationV2', 'HostStoreQuiescenceSamplePublicationV2', 'HostStoreQuiescenceAttestationPublicationV2', 'HostStoreQuiescenceTerminalV2', 'HostStoreQuiescenceEvidenceStateV2', 'HostStoreQuiescenceEvidenceRecordV2', 'HostStoreQuiescenceEvidenceErrorV2', 'build_quiescence_attempt_key_v2', 'encode_host_store_quiescence_evidence_record_v2', 'decode_host_store_quiescence_evidence_record_v2']

_INT64_MAX = 9223372036854775807
_HASH = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
_RAW16 = re.compile(r"[0-9a-f]{32}\Z", re.ASCII)
_B64U = re.compile(r"[A-Za-z0-9_-]*\Z", re.ASCII)
_INVALID = "V2 证据字节无效"
_LiteralT = TypeVar("_LiteralT", bound=str)

_EvidenceErrorCodeV2: TypeAlias = Literal[
    'F0_CORE_QUIESCENCE_EPOCH_ALLOCATION_INVALID',
    'F0_CORE_QUIESCENCE_REQUEST_BINDING_INVALID',
    'F0_CORE_QUIESCENCE_EVIDENCE_RECOVERY_INVALID',
    'F0_CORE_QUIESCENCE_TERMINAL_INVALID',
]
_EvidenceErrorDetailV2: TypeAlias = Literal[
    'ATTEMPT_KEY_CODEC_INVALID',
    'SCOPE_COUNTER_OVERFLOW',
    'SCOPE_COUNTER_REGRESSION',
    'ATTEMPT_KEY_CONFLICT',
    'ALLOCATION_NOT_FOUND',
    'REQUEST_CODEC_INVALID',
    'OUTER_ATTEMPT_ID_MISMATCH',
    'REQUEST_EPOCH_MISMATCH',
    'REQUEST_SCOPE_MISMATCH',
    'REQUEST_DATABASE_IDENTITY_MISMATCH',
    'REQUEST_HASH_CONFLICT',
    'BINDING_KEY_CONFLICT',
    'STATE_SCHEMA_INVALID',
    'STATE_CODEC_INVALID',
    'STATE_HASH_MISMATCH',
    'STATE_ORDER_INVALID',
    'PREDECESSOR_HASH_MISMATCH',
    'PUBLIC_TRANSITION_BYTES_INVALID',
    'STATE_KEY_CONFLICT',
    'ACK_READBACK_MISMATCH',
    'TERMINAL_EXPECTED_STATE_MISMATCH',
    'TERMINAL_EXPECTED_HASH_MISMATCH',
    'TERMINAL_REASON_CONFLICT',
    'FINAL_TERMINAL_CONFLICT',
]
_ERROR_PAIRS: dict[_EvidenceErrorCodeV2, frozenset[_EvidenceErrorDetailV2]] = {
    'F0_CORE_QUIESCENCE_EPOCH_ALLOCATION_INVALID': frozenset(('ATTEMPT_KEY_CODEC_INVALID', 'SCOPE_COUNTER_OVERFLOW', 'SCOPE_COUNTER_REGRESSION', 'ATTEMPT_KEY_CONFLICT')),
    'F0_CORE_QUIESCENCE_REQUEST_BINDING_INVALID': frozenset(('ALLOCATION_NOT_FOUND', 'REQUEST_CODEC_INVALID', 'OUTER_ATTEMPT_ID_MISMATCH', 'REQUEST_EPOCH_MISMATCH', 'REQUEST_SCOPE_MISMATCH', 'REQUEST_DATABASE_IDENTITY_MISMATCH', 'REQUEST_HASH_CONFLICT', 'BINDING_KEY_CONFLICT')),
    'F0_CORE_QUIESCENCE_EVIDENCE_RECOVERY_INVALID': frozenset(('STATE_SCHEMA_INVALID', 'STATE_CODEC_INVALID', 'STATE_HASH_MISMATCH', 'STATE_ORDER_INVALID', 'PREDECESSOR_HASH_MISMATCH', 'PUBLIC_TRANSITION_BYTES_INVALID', 'STATE_KEY_CONFLICT', 'ACK_READBACK_MISMATCH')),
    'F0_CORE_QUIESCENCE_TERMINAL_INVALID': frozenset(('TERMINAL_EXPECTED_STATE_MISMATCH', 'TERMINAL_EXPECTED_HASH_MISMATCH', 'TERMINAL_REASON_CONFLICT', 'FINAL_TERMINAL_CONFLICT')),
}

class HostStoreQuiescenceEvidenceErrorV2(RuntimeError):
    """只携带冻结闭集 code/detail 的只读业务异常。"""

    _code: _EvidenceErrorCodeV2
    _detail_code: _EvidenceErrorDetailV2

    def __init__(self, code: _EvidenceErrorCodeV2, *, detail_code: _EvidenceErrorDetailV2) -> None:
        """核对合法错误对。

        Args:
            code: 冻结错误分组。
            detail_code: 该分组允许的冻结细节。
        Returns:
            无返回值。
        Raises:
            ValueError: code/detail 未知或组合非法。
        """
        if code.__class__ is not str or detail_code.__class__ is not str or code not in _ERROR_PAIRS or detail_code not in _ERROR_PAIRS[code]:
            raise ValueError(_INVALID)
        self._code = code
        self._detail_code = detail_code
        super().__init__(f"{code}:{detail_code}")

    @property
    def code(self) -> _EvidenceErrorCodeV2:
        """读取错误组。

        Args:
            无。
        Returns:
            已校验的冻结错误组。
        Raises:
            无。
        """
        return self._code

    @property
    def detail_code(self) -> _EvidenceErrorDetailV2:
        """读取错误细节。

        Args:
            无。
        Returns:
            已校验的冻结错误细节。
        Raises:
            无。
        """
        return self._detail_code


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreQuiescenceAttemptKeyV2:
    """冻结 V2 AttemptKey 数据载体。"""

    schema_name: Literal['HOST_STORE_QUIESCENCE_ATTEMPT_KEY_V2']
    schema_version: Literal[2]
    scope_sha256: str
    outer_attempt_id: bytes
    attempt_key_sha256: str


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreQuiescenceEpochAllocationV2:
    """冻结 V2 EpochAllocation 数据载体。"""

    schema_name: Literal['HOST_STORE_QUIESCENCE_EPOCH_ALLOCATION_V2']
    schema_version: Literal[2]
    attempt_key_sha256: str
    scope_sha256: str
    outer_attempt_id: bytes
    admission_block_epoch: int
    predecessor_state_sha256: None
    state: Literal['EPOCH_ALLOCATED']
    allocation_sha256: str


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreQuiescenceRequestBindingV2:
    """冻结 V2 RequestBinding 数据载体。"""

    schema_name: Literal['HOST_STORE_QUIESCENCE_REQUEST_BINDING_V2']
    schema_version: Literal[2]
    allocation_sha256: str
    outer_attempt_id: bytes
    canonical_request_bytes: bytes
    canonical_request_sha256: str
    admission_block_epoch: int
    predecessor_state_sha256: str
    state: Literal['REQUEST_BOUND']
    binding_sha256: str


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreQuiescenceBeginPublicationV2:
    """冻结 V2 BeginPublication 数据载体。"""

    schema_name: Literal['HOST_STORE_QUIESCENCE_BEGIN_PUBLICATION_V2']
    schema_version: Literal[2]
    binding_sha256: str
    outer_attempt_id: bytes
    canonical_request_sha256: str
    admission_block_epoch: int
    begin_bytes: bytes
    begin_semantic_sha256: str
    predecessor_state_sha256: str
    state: Literal['BEGIN_PUBLISHED']
    publication_sha256: str


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreQuiescenceSamplePublicationV2:
    """冻结 V2 SamplePublication 数据载体。"""

    schema_name: Literal['HOST_STORE_QUIESCENCE_SAMPLE_PUBLICATION_V2']
    schema_version: Literal[2]
    binding_sha256: str
    outer_attempt_id: bytes
    canonical_request_sha256: str
    admission_block_epoch: int
    sample_ordinal: Literal[1, 2]
    continuation_schema_name: Literal['HOST_STORE_LEGACY_WRITER_QUIESCENCE_SAMPLE1_CONTINUATION_V1', 'HOST_STORE_LEGACY_WRITER_QUIESCENCE_SAMPLE2_CONTINUATION_V1']
    continuation_bytes: bytes
    continuation_semantic_sha256: str
    predecessor_state_sha256: str
    state: Literal['SAMPLE1_PUBLISHED', 'SAMPLE2_PUBLISHED']
    publication_sha256: str


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreQuiescenceAttestationPublicationV2:
    """冻结 V2 AttestationPublication 数据载体。"""

    schema_name: Literal['HOST_STORE_QUIESCENCE_ATTESTATION_PUBLICATION_V2']
    schema_version: Literal[2]
    binding_sha256: str
    outer_attempt_id: bytes
    canonical_request_sha256: str
    admission_block_epoch: int
    readback_bytes: bytes
    readback_semantic_sha256: str
    predecessor_state_sha256: str
    state: Literal['ATTESTATION_PUBLISHED']
    publication_sha256: str


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreQuiescenceTerminalV2:
    """冻结 V2 Terminal 数据载体。"""

    schema_name: Literal['HOST_STORE_QUIESCENCE_TERMINAL_V2']
    schema_version: Literal[2]
    binding_sha256: str
    outer_attempt_id: bytes
    canonical_request_sha256: str
    admission_block_epoch: int
    expected_state: Literal['REQUEST_BOUND', 'BEGIN_PUBLISHED', 'SAMPLE1_PUBLISHED', 'SAMPLE2_PUBLISHED']
    expected_state_sha256: str
    reason: Literal['MONOTONIC_EPOCH_DRIFT', 'REQUEST_EXPIRED', 'OPERATOR_ABORT']
    predecessor_state_sha256: str
    state: Literal['TERMINAL']
    terminal_sha256: str


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreQuiescenceEvidenceStateV2:
    """冻结 V2 EvidenceState 数据载体。"""

    attempt_key: HostStoreQuiescenceAttemptKeyV2
    allocation: HostStoreQuiescenceEpochAllocationV2
    binding: HostStoreQuiescenceRequestBindingV2 | None
    begin: HostStoreQuiescenceBeginPublicationV2 | None
    sample1: HostStoreQuiescenceSamplePublicationV2 | None
    sample2: HostStoreQuiescenceSamplePublicationV2 | None
    final: HostStoreQuiescenceAttestationPublicationV2 | None
    terminal: HostStoreQuiescenceTerminalV2 | None
    state: Literal['EPOCH_ALLOCATED', 'REQUEST_BOUND', 'BEGIN_PUBLISHED', 'SAMPLE1_PUBLISHED', 'SAMPLE2_PUBLISHED', 'ATTESTATION_PUBLISHED', 'TERMINAL']


HostStoreQuiescenceEvidenceRecordV2: TypeAlias = (
    HostStoreQuiescenceAttemptKeyV2 |
    HostStoreQuiescenceEpochAllocationV2 |
    HostStoreQuiescenceRequestBindingV2 |
    HostStoreQuiescenceBeginPublicationV2 |
    HostStoreQuiescenceSamplePublicationV2 |
    HostStoreQuiescenceAttestationPublicationV2 |
    HostStoreQuiescenceTerminalV2
)

_SCHEMAS: dict[str, tuple[tuple[str, ...], str, bytes]] = {
    'HOST_STORE_QUIESCENCE_ATTEMPT_KEY_V2': (('attempt_key_sha256', 'outer_attempt_id', 'schema_name', 'schema_version', 'scope_sha256'), 'attempt_key_sha256', b'DAYU_HOST_STORE_QUIESCENCE_ATTEMPT_KEY_V2'),
    'HOST_STORE_QUIESCENCE_EPOCH_ALLOCATION_V2': (('admission_block_epoch', 'allocation_sha256', 'attempt_key_sha256', 'outer_attempt_id', 'predecessor_state_sha256', 'schema_name', 'schema_version', 'scope_sha256', 'state'), 'allocation_sha256', b'DAYU_HOST_STORE_QUIESCENCE_EPOCH_ALLOCATION_V2'),
    'HOST_STORE_QUIESCENCE_REQUEST_BINDING_V2': (('admission_block_epoch', 'allocation_sha256', 'binding_sha256', 'canonical_request_bytes', 'canonical_request_sha256', 'outer_attempt_id', 'predecessor_state_sha256', 'schema_name', 'schema_version', 'state'), 'binding_sha256', b'DAYU_HOST_STORE_QUIESCENCE_REQUEST_BINDING_V2'),
    'HOST_STORE_QUIESCENCE_BEGIN_PUBLICATION_V2': (('admission_block_epoch', 'begin_bytes', 'begin_semantic_sha256', 'binding_sha256', 'canonical_request_sha256', 'outer_attempt_id', 'predecessor_state_sha256', 'publication_sha256', 'schema_name', 'schema_version', 'state'), 'publication_sha256', b'DAYU_HOST_STORE_QUIESCENCE_BEGIN_PUBLICATION_V2'),
    'HOST_STORE_QUIESCENCE_SAMPLE_PUBLICATION_V2': (('admission_block_epoch', 'binding_sha256', 'canonical_request_sha256', 'continuation_bytes', 'continuation_schema_name', 'continuation_semantic_sha256', 'outer_attempt_id', 'predecessor_state_sha256', 'publication_sha256', 'sample_ordinal', 'schema_name', 'schema_version', 'state'), 'publication_sha256', b'DAYU_HOST_STORE_QUIESCENCE_SAMPLE_PUBLICATION_V2'),
    'HOST_STORE_QUIESCENCE_ATTESTATION_PUBLICATION_V2': (('admission_block_epoch', 'binding_sha256', 'canonical_request_sha256', 'outer_attempt_id', 'predecessor_state_sha256', 'publication_sha256', 'readback_bytes', 'readback_semantic_sha256', 'schema_name', 'schema_version', 'state'), 'publication_sha256', b'DAYU_HOST_STORE_QUIESCENCE_ATTESTATION_PUBLICATION_V2'),
    'HOST_STORE_QUIESCENCE_TERMINAL_V2': (('admission_block_epoch', 'binding_sha256', 'canonical_request_sha256', 'expected_state', 'expected_state_sha256', 'outer_attempt_id', 'predecessor_state_sha256', 'reason', 'schema_name', 'schema_version', 'state', 'terminal_sha256'), 'terminal_sha256', b'DAYU_HOST_STORE_QUIESCENCE_TERMINAL_V2'),
}

def _literal(value: CanonicalValue, expected: _LiteralT) -> _LiteralT:
    """校验精确文本字面量。

    Args:
        value: 待校验字段。
        expected: 冻结文本。
    Returns:
        校验后的值。
    Raises:
        ValueError: 类型或字段约束无效。
    """
    if type(value) is not str or value != expected:
        raise ValueError(_INVALID)
    return expected


def _string(value: CanonicalValue) -> str:
    """读取精确文本字段。

    Args:
        value: 待校验的冻结字段。
    Returns:
        校验后的值。
    Raises:
        ValueError: 类型或字段约束无效。
    """
    if type(value) is not str:
        raise ValueError(_INVALID)
    return value


def _hash(value: CanonicalValue) -> str:
    """读取小写完整 SHA-256。

    Args:
        value: 待校验的冻结字段。
    Returns:
        校验后的值。
    Raises:
        ValueError: 类型或字段约束无效。
    """
    text = _string(value)
    if _HASH.fullmatch(text) is None:
        raise ValueError(_INVALID)
    return text


def _null(value: CanonicalValue) -> None:
    """校验唯一空前驱。

    Args:
        value: 待校验的冻结字段。
    Returns:
        校验后的值。
    Raises:
        ValueError: 类型或字段约束无效。
    """
    if value is not None:
        raise ValueError(_INVALID)
    return None


def _integer(value: int) -> CanonicalInteger:
    """编码有界且排除 bool 的 epoch。

    Args:
        value: 待校验的冻结字段。
    Returns:
        校验后的值。
    Raises:
        ValueError: 类型或字段约束无效。
    """
    if type(value) is not int or not 0 <= value <= _INT64_MAX:
        raise ValueError(_INVALID)
    return CanonicalInteger(str(value))


def _decode_integer(value: CanonicalValue) -> int:
    """读取 int64 非负整数。

    Args:
        value: 待校验的冻结字段。
    Returns:
        校验后的值。
    Raises:
        ValueError: 类型或字段约束无效。
    """
    return require_bounded_integer(value, minimum=0, maximum=_INT64_MAX)


def _version(value: int) -> CanonicalInteger:
    """编码冻结版本。

    Args:
        value: 待校验的冻结字段。
    Returns:
        校验后的值。
    Raises:
        ValueError: 类型或字段约束无效。
    """
    if type(value) is not int or value != 2:
        raise ValueError(_INVALID)
    return CanonicalInteger("2")


def _decode_version(value: CanonicalValue) -> Literal[2]:
    """读取冻结版本。

    Args:
        value: 待校验的冻结字段。
    Returns:
        校验后的值。
    Raises:
        ValueError: 类型或字段约束无效。
    """
    if _decode_integer(value) != 2:
        raise ValueError(_INVALID)
    return 2


def _ordinal(value: CanonicalValue) -> Literal[1, 2]:
    """读取冻结样本序号。

    Args:
        value: 待校验的冻结字段。
    Returns:
        校验后的值。
    Raises:
        ValueError: 类型或字段约束无效。
    """
    number = _decode_integer(value)
    if number == 1:
        return 1
    if number == 2:
        return 2
    raise ValueError(_INVALID)


def _raw16(value: bytes) -> str:
    """编码完整原始 outer ID。

    Args:
        value: 待校验的冻结字段。
    Returns:
        校验后的值。
    Raises:
        ValueError: 类型或字段约束无效。
    """
    if type(value) is not bytes or len(value) != 16:
        raise ValueError(_INVALID)
    return value.hex()


def _decode_raw16(value: CanonicalValue) -> bytes:
    """读取小写原始 outer ID。

    Args:
        value: 待校验的冻结字段。
    Returns:
        校验后的值。
    Raises:
        ValueError: 类型或字段约束无效。
    """
    text = _string(value)
    if _RAW16.fullmatch(text) is None:
        raise ValueError(_INVALID)
    return bytes.fromhex(text)


def _payload(value: bytes) -> str:
    """编码不带填充的完整载荷。

    Args:
        value: 待校验的冻结字段。
    Returns:
        校验后的值。
    Raises:
        ValueError: 类型或字段约束无效。
    """
    if type(value) is not bytes:
        raise ValueError(_INVALID)
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode("ascii")


def _decode_payload(value: CanonicalValue) -> bytes:
    """读取最短 base64url 表示。

    Args:
        value: 待校验的冻结字段。
    Returns:
        校验后的值。
    Raises:
        ValueError: 类型或字段约束无效。
    """
    text = _string(value)
    if _B64U.fullmatch(text) is None:
        raise ValueError(_INVALID)
    raw = base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)
    if _payload(raw) != text:
        raise ValueError(_INVALID)
    return raw


def _sample_state(value: CanonicalValue) -> Literal['SAMPLE1_PUBLISHED', 'SAMPLE2_PUBLISHED']:
    """读取冻结文本闭集。

    Args:
        value: 待校验的冻结字段。
    Returns:
        校验后的值。
    Raises:
        ValueError: 类型或字段约束无效。
    """
    if type(value) is str and value == 'SAMPLE1_PUBLISHED':
        return 'SAMPLE1_PUBLISHED'
    if type(value) is str and value == 'SAMPLE2_PUBLISHED':
        return 'SAMPLE2_PUBLISHED'
    raise ValueError(_INVALID)


def _continuation_schema(value: CanonicalValue) -> Literal['HOST_STORE_LEGACY_WRITER_QUIESCENCE_SAMPLE1_CONTINUATION_V1', 'HOST_STORE_LEGACY_WRITER_QUIESCENCE_SAMPLE2_CONTINUATION_V1']:
    """读取冻结文本闭集。

    Args:
        value: 待校验的冻结字段。
    Returns:
        校验后的值。
    Raises:
        ValueError: 类型或字段约束无效。
    """
    if type(value) is str and value == 'HOST_STORE_LEGACY_WRITER_QUIESCENCE_SAMPLE1_CONTINUATION_V1':
        return 'HOST_STORE_LEGACY_WRITER_QUIESCENCE_SAMPLE1_CONTINUATION_V1'
    if type(value) is str and value == 'HOST_STORE_LEGACY_WRITER_QUIESCENCE_SAMPLE2_CONTINUATION_V1':
        return 'HOST_STORE_LEGACY_WRITER_QUIESCENCE_SAMPLE2_CONTINUATION_V1'
    raise ValueError(_INVALID)


def _expected_state(value: CanonicalValue) -> Literal['REQUEST_BOUND', 'BEGIN_PUBLISHED', 'SAMPLE1_PUBLISHED', 'SAMPLE2_PUBLISHED']:
    """读取冻结文本闭集。

    Args:
        value: 待校验的冻结字段。
    Returns:
        校验后的值。
    Raises:
        ValueError: 类型或字段约束无效。
    """
    if type(value) is str and value == 'REQUEST_BOUND':
        return 'REQUEST_BOUND'
    if type(value) is str and value == 'BEGIN_PUBLISHED':
        return 'BEGIN_PUBLISHED'
    if type(value) is str and value == 'SAMPLE1_PUBLISHED':
        return 'SAMPLE1_PUBLISHED'
    if type(value) is str and value == 'SAMPLE2_PUBLISHED':
        return 'SAMPLE2_PUBLISHED'
    raise ValueError(_INVALID)


def _reason(value: CanonicalValue) -> Literal['MONOTONIC_EPOCH_DRIFT', 'REQUEST_EXPIRED', 'OPERATOR_ABORT']:
    """读取冻结文本闭集。

    Args:
        value: 待校验的冻结字段。
    Returns:
        校验后的值。
    Raises:
        ValueError: 类型或字段约束无效。
    """
    if type(value) is str and value == 'MONOTONIC_EPOCH_DRIFT':
        return 'MONOTONIC_EPOCH_DRIFT'
    if type(value) is str and value == 'REQUEST_EXPIRED':
        return 'REQUEST_EXPIRED'
    if type(value) is str and value == 'OPERATOR_ABORT':
        return 'OPERATOR_ABORT'
    raise ValueError(_INVALID)


def _json(node: CanonicalRecord) -> bytes:
    """从本 DTO 的平坦 AST 推导充分编码余量，不添加协议上限。

    Args:
        node: 只含本协议原子值的规范对象。
    Returns:
        唯一规范字节。
    Raises:
        ValueError: 类型或字段约束无效。
    """
    size = 2 + len(node.entries) * 2
    for key, value in node.entries:
        size += 2 + 6 * len(key.encode("utf-8"))
        if value is None:
            size += 4
        elif type(value) is str:
            size += 2 + 6 * len(value.encode("utf-8"))
        elif type(value) is CanonicalInteger:
            size += len(value.lexeme)
        else:
            raise ValueError(_INVALID)
    return encode_canonical_json(node, max_bytes=size)


def _node(entries: tuple[tuple[str, CanonicalValue], ...]) -> CanonicalRecord:
    """建立排序的 typed AST。

    Args:
        entries: 显式 DTO 字段。
    Returns:
        规范对象。
    Raises:
        ValueError: 类型或字段约束无效。
    """
    return CanonicalRecord(tuple(sorted(entries)))


def _record_node(record: HostStoreQuiescenceEvidenceRecordV2) -> CanonicalRecord:
    """按七种明确 DTO 编码字段，不接纳聚合或子类。

    Args:
        record: 单条冻结记录。
    Returns:
        完整字段的规范 AST。
    Raises:
        ValueError: 类型或字段约束无效。
    """
    if type(record) is HostStoreQuiescenceAttemptKeyV2:
        return _node((
            ('schema_name', _literal(record.schema_name, 'HOST_STORE_QUIESCENCE_ATTEMPT_KEY_V2')),
            ('schema_version', _version(record.schema_version)),
            ('scope_sha256', _hash(record.scope_sha256)),
            ('outer_attempt_id', _raw16(record.outer_attempt_id)),
            ('attempt_key_sha256', _hash(record.attempt_key_sha256)),
        ))
    if type(record) is HostStoreQuiescenceEpochAllocationV2:
        return _node((
            ('schema_name', _literal(record.schema_name, 'HOST_STORE_QUIESCENCE_EPOCH_ALLOCATION_V2')),
            ('schema_version', _version(record.schema_version)),
            ('attempt_key_sha256', _hash(record.attempt_key_sha256)),
            ('scope_sha256', _hash(record.scope_sha256)),
            ('outer_attempt_id', _raw16(record.outer_attempt_id)),
            ('admission_block_epoch', _integer(record.admission_block_epoch)),
            ('predecessor_state_sha256', _null(record.predecessor_state_sha256)),
            ('state', _literal(record.state, 'EPOCH_ALLOCATED')),
            ('allocation_sha256', _hash(record.allocation_sha256)),
        ))
    if type(record) is HostStoreQuiescenceRequestBindingV2:
        return _node((
            ('schema_name', _literal(record.schema_name, 'HOST_STORE_QUIESCENCE_REQUEST_BINDING_V2')),
            ('schema_version', _version(record.schema_version)),
            ('allocation_sha256', _hash(record.allocation_sha256)),
            ('outer_attempt_id', _raw16(record.outer_attempt_id)),
            ('canonical_request_bytes', _payload(record.canonical_request_bytes)),
            ('canonical_request_sha256', _hash(record.canonical_request_sha256)),
            ('admission_block_epoch', _integer(record.admission_block_epoch)),
            ('predecessor_state_sha256', _hash(record.predecessor_state_sha256)),
            ('state', _literal(record.state, 'REQUEST_BOUND')),
            ('binding_sha256', _hash(record.binding_sha256)),
        ))
    if type(record) is HostStoreQuiescenceBeginPublicationV2:
        return _node((
            ('schema_name', _literal(record.schema_name, 'HOST_STORE_QUIESCENCE_BEGIN_PUBLICATION_V2')),
            ('schema_version', _version(record.schema_version)),
            ('binding_sha256', _hash(record.binding_sha256)),
            ('outer_attempt_id', _raw16(record.outer_attempt_id)),
            ('canonical_request_sha256', _hash(record.canonical_request_sha256)),
            ('admission_block_epoch', _integer(record.admission_block_epoch)),
            ('begin_bytes', _payload(record.begin_bytes)),
            ('begin_semantic_sha256', _hash(record.begin_semantic_sha256)),
            ('predecessor_state_sha256', _hash(record.predecessor_state_sha256)),
            ('state', _literal(record.state, 'BEGIN_PUBLISHED')),
            ('publication_sha256', _hash(record.publication_sha256)),
        ))
    if type(record) is HostStoreQuiescenceSamplePublicationV2:
        return _node((
            ('schema_name', _literal(record.schema_name, 'HOST_STORE_QUIESCENCE_SAMPLE_PUBLICATION_V2')),
            ('schema_version', _version(record.schema_version)),
            ('binding_sha256', _hash(record.binding_sha256)),
            ('outer_attempt_id', _raw16(record.outer_attempt_id)),
            ('canonical_request_sha256', _hash(record.canonical_request_sha256)),
            ('admission_block_epoch', _integer(record.admission_block_epoch)),
            ('sample_ordinal', _integer(record.sample_ordinal)),
            ('continuation_schema_name', _continuation_schema(record.continuation_schema_name)),
            ('continuation_bytes', _payload(record.continuation_bytes)),
            ('continuation_semantic_sha256', _hash(record.continuation_semantic_sha256)),
            ('predecessor_state_sha256', _hash(record.predecessor_state_sha256)),
            ('state', _sample_state(record.state)),
            ('publication_sha256', _hash(record.publication_sha256)),
        ))
    if type(record) is HostStoreQuiescenceAttestationPublicationV2:
        return _node((
            ('schema_name', _literal(record.schema_name, 'HOST_STORE_QUIESCENCE_ATTESTATION_PUBLICATION_V2')),
            ('schema_version', _version(record.schema_version)),
            ('binding_sha256', _hash(record.binding_sha256)),
            ('outer_attempt_id', _raw16(record.outer_attempt_id)),
            ('canonical_request_sha256', _hash(record.canonical_request_sha256)),
            ('admission_block_epoch', _integer(record.admission_block_epoch)),
            ('readback_bytes', _payload(record.readback_bytes)),
            ('readback_semantic_sha256', _hash(record.readback_semantic_sha256)),
            ('predecessor_state_sha256', _hash(record.predecessor_state_sha256)),
            ('state', _literal(record.state, 'ATTESTATION_PUBLISHED')),
            ('publication_sha256', _hash(record.publication_sha256)),
        ))
    if type(record) is HostStoreQuiescenceTerminalV2:
        return _node((
            ('schema_name', _literal(record.schema_name, 'HOST_STORE_QUIESCENCE_TERMINAL_V2')),
            ('schema_version', _version(record.schema_version)),
            ('binding_sha256', _hash(record.binding_sha256)),
            ('outer_attempt_id', _raw16(record.outer_attempt_id)),
            ('canonical_request_sha256', _hash(record.canonical_request_sha256)),
            ('admission_block_epoch', _integer(record.admission_block_epoch)),
            ('expected_state', _expected_state(record.expected_state)),
            ('expected_state_sha256', _hash(record.expected_state_sha256)),
            ('reason', _reason(record.reason)),
            ('predecessor_state_sha256', _hash(record.predecessor_state_sha256)),
            ('state', _literal(record.state, 'TERMINAL')),
            ('terminal_sha256', _hash(record.terminal_sha256)),
        ))
    raise ValueError(_INVALID)


def _construct(schema: str, values: dict[str, CanonicalValue]) -> HostStoreQuiescenceEvidenceRecordV2:
    """按闭合 schema 建立完整 DTO。

    Args:
        schema: 已识别的冻结 schema。
        values: 已核精确键集合。
    Returns:
        完整 DTO。
    Raises:
        ValueError: 类型或字段约束无效。
    """
    if schema == 'HOST_STORE_QUIESCENCE_ATTEMPT_KEY_V2':
        return HostStoreQuiescenceAttemptKeyV2(
            schema_name=_literal(values['schema_name'], 'HOST_STORE_QUIESCENCE_ATTEMPT_KEY_V2'),
            schema_version=_decode_version(values['schema_version']),
            scope_sha256=_hash(values['scope_sha256']),
            outer_attempt_id=_decode_raw16(values['outer_attempt_id']),
            attempt_key_sha256=_hash(values['attempt_key_sha256']),
        )
    if schema == 'HOST_STORE_QUIESCENCE_EPOCH_ALLOCATION_V2':
        return HostStoreQuiescenceEpochAllocationV2(
            schema_name=_literal(values['schema_name'], 'HOST_STORE_QUIESCENCE_EPOCH_ALLOCATION_V2'),
            schema_version=_decode_version(values['schema_version']),
            attempt_key_sha256=_hash(values['attempt_key_sha256']),
            scope_sha256=_hash(values['scope_sha256']),
            outer_attempt_id=_decode_raw16(values['outer_attempt_id']),
            admission_block_epoch=_decode_integer(values['admission_block_epoch']),
            predecessor_state_sha256=_null(values['predecessor_state_sha256']),
            state=_literal(values['state'], 'EPOCH_ALLOCATED'),
            allocation_sha256=_hash(values['allocation_sha256']),
        )
    if schema == 'HOST_STORE_QUIESCENCE_REQUEST_BINDING_V2':
        return HostStoreQuiescenceRequestBindingV2(
            schema_name=_literal(values['schema_name'], 'HOST_STORE_QUIESCENCE_REQUEST_BINDING_V2'),
            schema_version=_decode_version(values['schema_version']),
            allocation_sha256=_hash(values['allocation_sha256']),
            outer_attempt_id=_decode_raw16(values['outer_attempt_id']),
            canonical_request_bytes=_decode_payload(values['canonical_request_bytes']),
            canonical_request_sha256=_hash(values['canonical_request_sha256']),
            admission_block_epoch=_decode_integer(values['admission_block_epoch']),
            predecessor_state_sha256=_hash(values['predecessor_state_sha256']),
            state=_literal(values['state'], 'REQUEST_BOUND'),
            binding_sha256=_hash(values['binding_sha256']),
        )
    if schema == 'HOST_STORE_QUIESCENCE_BEGIN_PUBLICATION_V2':
        return HostStoreQuiescenceBeginPublicationV2(
            schema_name=_literal(values['schema_name'], 'HOST_STORE_QUIESCENCE_BEGIN_PUBLICATION_V2'),
            schema_version=_decode_version(values['schema_version']),
            binding_sha256=_hash(values['binding_sha256']),
            outer_attempt_id=_decode_raw16(values['outer_attempt_id']),
            canonical_request_sha256=_hash(values['canonical_request_sha256']),
            admission_block_epoch=_decode_integer(values['admission_block_epoch']),
            begin_bytes=_decode_payload(values['begin_bytes']),
            begin_semantic_sha256=_hash(values['begin_semantic_sha256']),
            predecessor_state_sha256=_hash(values['predecessor_state_sha256']),
            state=_literal(values['state'], 'BEGIN_PUBLISHED'),
            publication_sha256=_hash(values['publication_sha256']),
        )
    if schema == 'HOST_STORE_QUIESCENCE_SAMPLE_PUBLICATION_V2':
        return HostStoreQuiescenceSamplePublicationV2(
            schema_name=_literal(values['schema_name'], 'HOST_STORE_QUIESCENCE_SAMPLE_PUBLICATION_V2'),
            schema_version=_decode_version(values['schema_version']),
            binding_sha256=_hash(values['binding_sha256']),
            outer_attempt_id=_decode_raw16(values['outer_attempt_id']),
            canonical_request_sha256=_hash(values['canonical_request_sha256']),
            admission_block_epoch=_decode_integer(values['admission_block_epoch']),
            sample_ordinal=_ordinal(values['sample_ordinal']),
            continuation_schema_name=_continuation_schema(values['continuation_schema_name']),
            continuation_bytes=_decode_payload(values['continuation_bytes']),
            continuation_semantic_sha256=_hash(values['continuation_semantic_sha256']),
            predecessor_state_sha256=_hash(values['predecessor_state_sha256']),
            state=_sample_state(values['state']),
            publication_sha256=_hash(values['publication_sha256']),
        )
    if schema == 'HOST_STORE_QUIESCENCE_ATTESTATION_PUBLICATION_V2':
        return HostStoreQuiescenceAttestationPublicationV2(
            schema_name=_literal(values['schema_name'], 'HOST_STORE_QUIESCENCE_ATTESTATION_PUBLICATION_V2'),
            schema_version=_decode_version(values['schema_version']),
            binding_sha256=_hash(values['binding_sha256']),
            outer_attempt_id=_decode_raw16(values['outer_attempt_id']),
            canonical_request_sha256=_hash(values['canonical_request_sha256']),
            admission_block_epoch=_decode_integer(values['admission_block_epoch']),
            readback_bytes=_decode_payload(values['readback_bytes']),
            readback_semantic_sha256=_hash(values['readback_semantic_sha256']),
            predecessor_state_sha256=_hash(values['predecessor_state_sha256']),
            state=_literal(values['state'], 'ATTESTATION_PUBLISHED'),
            publication_sha256=_hash(values['publication_sha256']),
        )
    if schema == 'HOST_STORE_QUIESCENCE_TERMINAL_V2':
        return HostStoreQuiescenceTerminalV2(
            schema_name=_literal(values['schema_name'], 'HOST_STORE_QUIESCENCE_TERMINAL_V2'),
            schema_version=_decode_version(values['schema_version']),
            binding_sha256=_hash(values['binding_sha256']),
            outer_attempt_id=_decode_raw16(values['outer_attempt_id']),
            canonical_request_sha256=_hash(values['canonical_request_sha256']),
            admission_block_epoch=_decode_integer(values['admission_block_epoch']),
            expected_state=_expected_state(values['expected_state']),
            expected_state_sha256=_hash(values['expected_state_sha256']),
            reason=_reason(values['reason']),
            predecessor_state_sha256=_hash(values['predecessor_state_sha256']),
            state=_literal(values['state'], 'TERMINAL'),
            terminal_sha256=_hash(values['terminal_sha256']),
        )
    raise ValueError(_INVALID)


def _recovery(detail: _EvidenceErrorDetailV2) -> HostStoreQuiescenceEvidenceErrorV2:
    """建立固定恢复错误。

    Args:
        detail: 恢复组允许的冻结细节。
    Returns:
        合法业务异常。
    Raises:
        ValueError: 传入了其它分组的细节。
    """
    return HostStoreQuiescenceEvidenceErrorV2(
        "F0_CORE_QUIESCENCE_EVIDENCE_RECOVERY_INVALID", detail_code=detail,
    )


def _digest(node: CanonicalRecord, schema: str) -> str:
    """独立于完整文件摘要计算 V2 域分离自摘要。

    Args:
        node: 完整字段 AST。
        schema: 闭集 schema。
    Returns:
        排除命名自摘要字段后的域分离 SHA-256。
    Raises:
        ValueError: body 超出冻结 u32 长度帧或 AST 非法。
    """
    _, self_field, domain = _SCHEMAS[schema]
    body = _json(CanonicalRecord(tuple((key, value) for key, value in node.entries if key != self_field)))
    if len(body) > 0xFFFFFFFF:
        raise ValueError(_INVALID)
    return hashlib.sha256(domain + b"\0" + struct.pack(">I", len(body)) + body).hexdigest()


def _validate_links(record: HostStoreQuiescenceEvidenceRecordV2) -> None:
    """核对本记录可证明的引用与公开 P0 完整载荷，不查询外部前驱。

    Args:
        record: 字段约束已校验的记录。
    Returns:
        无返回值。
    Raises:
        HostStoreQuiescenceEvidenceErrorV2: 本地引用或嵌套公开 codec 不一致。
    """
    if isinstance(record, HostStoreQuiescenceEpochAllocationV2):
        attempt = build_quiescence_attempt_key_v2(scope_sha256=record.scope_sha256, outer_attempt_id=record.outer_attempt_id)
        if record.attempt_key_sha256 != attempt.attempt_key_sha256:
            raise _recovery("PREDECESSOR_HASH_MISMATCH")
    if isinstance(record, HostStoreQuiescenceRequestBindingV2):
        if record.predecessor_state_sha256 != record.allocation_sha256:
            raise _recovery("PREDECESSOR_HASH_MISMATCH")
    if isinstance(record, HostStoreQuiescenceBeginPublicationV2):
        if record.predecessor_state_sha256 != record.binding_sha256:
            raise _recovery("PREDECESSOR_HASH_MISMATCH")
    if isinstance(record, HostStoreQuiescenceTerminalV2):
        if record.expected_state_sha256 != record.predecessor_state_sha256:
            raise HostStoreQuiescenceEvidenceErrorV2(
                "F0_CORE_QUIESCENCE_TERMINAL_INVALID", detail_code="TERMINAL_EXPECTED_HASH_MISMATCH",
            )
    try:
        if isinstance(record, HostStoreQuiescenceRequestBindingV2):
            request = decode_host_store_legacy_writer_quiescence_request_v1(record.canonical_request_bytes)
            if encode_host_store_legacy_writer_quiescence_request_v1(request) != record.canonical_request_bytes:
                raise ValueError(_INVALID)
            if request.outer_attempt_id != record.outer_attempt_id:
                raise HostStoreQuiescenceEvidenceErrorV2(
                    "F0_CORE_QUIESCENCE_REQUEST_BINDING_INVALID", detail_code="OUTER_ATTEMPT_ID_MISMATCH",
                )
            if request.admission_block_epoch != record.admission_block_epoch:
                raise HostStoreQuiescenceEvidenceErrorV2(
                    "F0_CORE_QUIESCENCE_REQUEST_BINDING_INVALID", detail_code="REQUEST_EPOCH_MISMATCH",
                )
            if request.canonical_request_sha256 != record.canonical_request_sha256:
                raise HostStoreQuiescenceEvidenceErrorV2(
                    "F0_CORE_QUIESCENCE_REQUEST_BINDING_INVALID", detail_code="REQUEST_HASH_CONFLICT",
                )
        elif isinstance(record, HostStoreQuiescenceBeginPublicationV2):
            begin = decode_host_store_legacy_writer_quiescence_begin_v1(record.begin_bytes)
            if (encode_host_store_legacy_writer_quiescence_begin_v1(begin) != record.begin_bytes
                    or begin.canonical_request_sha256 != record.canonical_request_sha256
                    or begin.admission_block_epoch != record.admission_block_epoch
                    or begin.begin_sha256 != record.begin_semantic_sha256):
                raise ValueError(_INVALID)
        elif isinstance(record, HostStoreQuiescenceSamplePublicationV2):
            if record.sample_ordinal == 1:
                if (record.state != "SAMPLE1_PUBLISHED" or record.continuation_schema_name != "HOST_STORE_LEGACY_WRITER_QUIESCENCE_SAMPLE1_CONTINUATION_V1"):
                    raise _recovery("STATE_ORDER_INVALID")
                sample1 = decode_host_store_legacy_writer_quiescence_sample1_continuation_v1(record.continuation_bytes)
                if (encode_host_store_legacy_writer_quiescence_sample1_continuation_v1(sample1) != record.continuation_bytes
                        or sample1.canonical_request_sha256 != record.canonical_request_sha256
                        or sample1.admission_block_epoch != record.admission_block_epoch
                        or sample1.continuation_sha256 != record.continuation_semantic_sha256):
                    raise ValueError(_INVALID)
            elif record.sample_ordinal == 2:
                if (record.state != "SAMPLE2_PUBLISHED" or record.continuation_schema_name != "HOST_STORE_LEGACY_WRITER_QUIESCENCE_SAMPLE2_CONTINUATION_V1"):
                    raise _recovery("STATE_ORDER_INVALID")
                sample2 = decode_host_store_legacy_writer_quiescence_sample2_continuation_v1(record.continuation_bytes)
                if (encode_host_store_legacy_writer_quiescence_sample2_continuation_v1(sample2) != record.continuation_bytes
                        or sample2.canonical_request_sha256 != record.canonical_request_sha256
                        or sample2.admission_block_epoch != record.admission_block_epoch
                        or sample2.continuation_sha256 != record.continuation_semantic_sha256):
                    raise ValueError(_INVALID)
            else:
                raise _recovery("STATE_ORDER_INVALID")
        elif isinstance(record, HostStoreQuiescenceAttestationPublicationV2):
            final = decode_host_store_legacy_writer_quiescence_v1(record.readback_bytes)
            if (encode_host_store_legacy_writer_quiescence_v1(final) != record.readback_bytes
                    or final.canonical_request_sha256 != record.canonical_request_sha256
                    or final.admission_block_epoch != record.admission_block_epoch
                    or final.record_sha256 != record.readback_semantic_sha256):
                raise ValueError(_INVALID)
    except ValueError:
        if isinstance(record, HostStoreQuiescenceRequestBindingV2):
            raise HostStoreQuiescenceEvidenceErrorV2(
                "F0_CORE_QUIESCENCE_REQUEST_BINDING_INVALID", detail_code="REQUEST_CODEC_INVALID",
            ) from None
        raise _recovery("PUBLIC_TRANSITION_BYTES_INVALID") from None


def build_quiescence_attempt_key_v2(*, scope_sha256: str, outer_attempt_id: bytes) -> HostStoreQuiescenceAttemptKeyV2:
    """只用明确提供的 scope 和原始 ID 建立纯 attempt key。

    Args:
        scope_sha256: 已由调用方确定的 scope 摘要。
        outer_attempt_id: 调用方明确提供的完整原始十六字节；本函数不证明其持久来源。
    Returns:
        含域分离自摘要的冻结 attempt key。
    Raises:
        HostStoreQuiescenceEvidenceErrorV2: scope 或 ID 字段不合法。
    """
    schema = "HOST_STORE_QUIESCENCE_ATTEMPT_KEY_V2"
    try:
        node = _node((("schema_name", schema), ("schema_version", CanonicalInteger("2")),
                      ("scope_sha256", _hash(scope_sha256)), ("outer_attempt_id", _raw16(outer_attempt_id))))
        return HostStoreQuiescenceAttemptKeyV2(
            schema_name=schema, schema_version=2, scope_sha256=scope_sha256,
            outer_attempt_id=outer_attempt_id, attempt_key_sha256=_digest(node, schema),
        )
    except (ValueError, UnicodeError):
        raise HostStoreQuiescenceEvidenceErrorV2(
            "F0_CORE_QUIESCENCE_EPOCH_ALLOCATION_INVALID", detail_code="ATTEMPT_KEY_CODEC_INVALID",
        ) from None


def encode_host_store_quiescence_evidence_record_v2(record: HostStoreQuiescenceEvidenceRecordV2) -> bytes:
    """校验并编码一条 V2 记录，不实现任何持久化步骤。

    Args:
        record: 七种冻结记录之一；不接纳 EvidenceState 聚合。
    Returns:
        完整规范字节。
    Raises:
        HostStoreQuiescenceEvidenceErrorV2: 字段、嵌套公开载荷、引用或自摘要不合法。
    """
    try:
        node = _record_node(record)
        schema = record.schema_name
        _validate_links(record)
        self_field = _SCHEMAS[schema][1]
        if dict(node.entries)[self_field] != _digest(node, schema):
            if isinstance(record, HostStoreQuiescenceAttemptKeyV2):
                raise ValueError(_INVALID)
            raise _recovery("STATE_HASH_MISMATCH")
        return _json(node)
    except (ValueError, UnicodeError, binascii.Error):
        if isinstance(record, HostStoreQuiescenceAttemptKeyV2):
            raise HostStoreQuiescenceEvidenceErrorV2(
                "F0_CORE_QUIESCENCE_EPOCH_ALLOCATION_INVALID", detail_code="ATTEMPT_KEY_CODEC_INVALID",
            ) from None
        raise _recovery("STATE_CODEC_INVALID") from None


def decode_host_store_quiescence_evidence_record_v2(payload: bytes) -> HostStoreQuiescenceEvidenceRecordV2:
    """读取完整严格规范字节并重算嵌套公开载荷及 V2 自摘要。

    Args:
        payload: 完整单条 V2 字节。
    Returns:
        七种冻结记录之一。
    Raises:
        HostStoreQuiescenceEvidenceErrorV2: schema、规范字节或本地引用无效。
    """
    schema: str | None = None
    try:
        if type(payload) is not bytes:
            raise ValueError(_INVALID)
        node = parse_canonical_json(payload, max_bytes=max(1, len(payload)))
        if not isinstance(node, CanonicalRecord):
            raise ValueError(_INVALID)
        values = dict(node.entries)
        if "schema_name" not in values or type(values["schema_name"]) is not str:
            raise _recovery("STATE_SCHEMA_INVALID")
        schema = _string(values["schema_name"])
        if schema not in _SCHEMAS:
            raise _recovery("STATE_SCHEMA_INVALID")
        require_record_keys(node, _SCHEMAS[schema][0])
        record = _construct(schema, values)
        if encode_host_store_quiescence_evidence_record_v2(record) != payload:
            raise ValueError(_INVALID)
        return record
    except (ValueError, UnicodeError, binascii.Error):
        if schema == "HOST_STORE_QUIESCENCE_ATTEMPT_KEY_V2":
            raise HostStoreQuiescenceEvidenceErrorV2(
                "F0_CORE_QUIESCENCE_EPOCH_ALLOCATION_INVALID", detail_code="ATTEMPT_KEY_CODEC_INVALID",
            ) from None
        raise _recovery("STATE_CODEC_INVALID") from None
