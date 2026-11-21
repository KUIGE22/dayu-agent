"""F0_CORE V2 停写证据的唯一字节及持久证据 owner，通过显式能力执行原P0步骤。"""

from __future__ import annotations

import base64
import binascii
import hashlib
import re
import struct
import os
import sqlite3
from dataclasses import dataclass, replace
from contextlib import AbstractContextManager
from typing import TYPE_CHECKING, Literal, TypeAlias, TypeVar

from dayu.contracts.agent_canonical_json import (
    CanonicalInteger, CanonicalRecord, CanonicalValue,
    encode_canonical_json, parse_canonical_json, require_bounded_integer,
    require_record_keys,
)
from dayu.host.host_store_v3_quiescence import (
    HOST_STORE_FILESYSTEM_LIMITS_V1,
    HostStoreMaintenanceScopeV1, HostStorePrivateCreationUmaskAuthorityV1,
    HostStoreLegacyWriterQuiescenceRequestV1, HostStoreQuiescenceError,
    begin_host_store_legacy_writer_quiescence_v1,
    capture_host_store_legacy_writer_quiescence_sample1_v1,
    resume_host_store_legacy_writer_quiescence_sample2_v1,
    finalize_host_store_legacy_writer_quiescence_v1,
    build_host_store_legacy_writer_quiescence_request_v1,
    build_host_store_maintenance_marker_v1, encode_host_store_maintenance_marker_v1,
    read_host_store_maintenance_marker, resolve_host_store_maintenance_scope,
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
from dayu.contracts.official_launcher_evidence import (
    OfficialLauncherRegistrySnapshotProviderV1,
    HostStoreQuiescenceMonotonicClockV1, HostStoreQuiescenceCancellationV1,
)

if TYPE_CHECKING:
    from dayu.host.host_store_v3_cutover_protocol import (
        HostStoreCutoverControlLeaseV2, HostStoreCutoverOuterReadyV2,
    )

__all__ = ['HostStoreQuiescenceAttemptKeyV2', 'HostStoreQuiescenceEpochAllocationV2', 'HostStoreQuiescenceRequestBindingV2', 'HostStoreQuiescenceBeginPublicationV2', 'HostStoreQuiescenceSamplePublicationV2', 'HostStoreQuiescenceAttestationPublicationV2', 'HostStoreQuiescenceTerminalV2', 'HostStoreQuiescenceEvidenceStateV2', 'HostStoreQuiescenceEvidenceRecordV2', 'HostStoreQuiescenceEvidenceErrorV2', 'build_quiescence_attempt_key_v2', 'encode_host_store_quiescence_evidence_record_v2', 'decode_host_store_quiescence_evidence_record_v2', 'HostStoreQuiescenceEvidenceOwnerV2', 'run_host_store_quiescence_evidence_v2']

_INT64_MAX = 9223372036854775807
_HASH = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
_RAW16 = re.compile(r"[0-9a-f]{32}\Z", re.ASCII)
_B64U = re.compile(r"[A-Za-z0-9_-]*\Z", re.ASCII)
_INVALID = "V2 证据字节无效"
_ADMIN_CLOCK_INVALID = "F0_CORE_QUIESCENCE_ADMIN_CLOCK_INVALID"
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


_RecordT = TypeVar("_RecordT", bound=HostStoreQuiescenceEvidenceRecordV2)
_AttemptColumns = "attempt_key_sha256,scope_sha256,outer_attempt_id,admission_block_epoch,attempt_key_bytes,allocation_bytes,allocation_sha256"
_StateColumns = "attempt_key_sha256,slot,kind,binding_sha256,state_sha256,predecessor_state_sha256,state_bytes"
_Nonfinal: TypeAlias = Literal["REQUEST_BOUND", "BEGIN_PUBLISHED", "SAMPLE1_PUBLISHED", "SAMPLE2_PUBLISHED"]
_ObservationState: TypeAlias = Literal["REQUEST_BOUND", "BEGIN_PUBLISHED", "SAMPLE1_PUBLISHED"]
_Reason: TypeAlias = Literal["MONOTONIC_EPOCH_DRIFT", "REQUEST_EXPIRED", "OPERATOR_ABORT"]


def _seal(record: _RecordT) -> _RecordT:
    """由本唯一字节owner计算记录摘要，不建立第二codec。

    Args:
        record: 内部明确构造且摘要暂为零的记录。
    Returns:
        完整自摘要记录。
    Raises:
        HostStoreQuiescenceEvidenceErrorV2, ValueError: 原字节语义不合法。
    """
    node = _record_node(record)
    field = _SCHEMAS[record.schema_name][1]
    result = replace(record, **{field: _digest(node, record.schema_name)})
    encode_host_store_quiescence_evidence_record_v2(result)
    return result


def _e_rows(
    db: sqlite3.Connection, sql: str, values: tuple[str | bytes | int, ...], count: int
) -> tuple[sqlite3.Row, ...]:
    """执行Host内部固定SQL并核原生行arity，不接受外部SQL。

    Args:
        db: 租约唯一实际连接。
        sql: 本模块固定语句。
        values: 闭集绑定值。
        count: 固定列数。
    Returns:
        精确原生行。
    Raises:
        HostStoreQuiescenceEvidenceErrorV2: 行结构错误。
        sqlite3.Error: 原生执行失败，由租约失效处理。
    """
    rows: list[sqlite3.Row] = []
    for row in db.execute(sql, values):
        if type(row) is not sqlite3.Row or len(row) != count:
            raise _recovery("STATE_SCHEMA_INVALID")
        rows.append(row)
    return tuple(rows)


def _e_text(row: sqlite3.Row, key: str) -> str:
    """读取精确原生文本。

    Args:
        row: 已核arity行。
        key: 固定列名。
    Returns:
        原文本。
    Raises:
        HostStoreQuiescenceEvidenceErrorV2: 非文本。
    """
    value = row[key]
    if type(value) is not str:
        raise _recovery("STATE_SCHEMA_INVALID")
    return value


def _e_blob(row: sqlite3.Row, key: str) -> bytes:
    """读取精确原生字节。

    Args:
        row: 已核arity行。
        key: 固定列名。
    Returns:
        原字节。
    Raises:
        HostStoreQuiescenceEvidenceErrorV2: 非字节。
    """
    value = row[key]
    if type(value) is not bytes:
        raise _recovery("STATE_SCHEMA_INVALID")
    return value


def _e_int(row: sqlite3.Row, key: str) -> int:
    """读取非bool的非负int64。

    Args:
        row: 已核arity行。
        key: 固定列名。
    Returns:
        原整数。
    Raises:
        HostStoreQuiescenceEvidenceErrorV2: 类型或范围错误。
    """
    value = row[key]
    if type(value) is not int or not 0 <= value <= _INT64_MAX:
        raise _recovery("STATE_SCHEMA_INVALID")
    return value


def _next_epoch_v2(last: int | None) -> int:
    """纯checked int64递增；测试不伪造海量合法public历史。

    Args:
        last: 已经完整审计的最后epoch或真实首次缺席。
    Returns:
        首次0或严格下一代。
    Raises:
        HostStoreQuiescenceEvidenceErrorV2: 范围坏或int64已满。
    """
    if last is None:
        return 0
    if type(last) is not int or not 0 <= last <= _INT64_MAX:
        raise HostStoreQuiescenceEvidenceErrorV2(
            "F0_CORE_QUIESCENCE_EPOCH_ALLOCATION_INVALID", detail_code="SCOPE_COUNTER_REGRESSION"
        )
    if last == _INT64_MAX:
        raise HostStoreQuiescenceEvidenceErrorV2(
            "F0_CORE_QUIESCENCE_EPOCH_ALLOCATION_INVALID", detail_code="SCOPE_COUNTER_OVERFLOW"
        )
    return last + 1


def _head(state: HostStoreQuiescenceEvidenceStateV2) -> tuple[str, str]:
    """由完整聚合派生最新不可变状态，不维护可写head。

    Args:
        state: 已验证完整图。
    Returns:
        状态和对应V2摘要。
    Raises:
        无。
    """
    if state.terminal is not None:
        return state.state, state.terminal.terminal_sha256
    for value in (state.final, state.sample2, state.sample1, state.begin):
        if value is not None:
            return state.state, value.publication_sha256
    if state.binding is not None:
        return state.state, state.binding.binding_sha256
    return state.state, state.allocation.allocation_sha256


class HostStoreQuiescenceEvidenceOwnerV2:
    """同一L0实际lease上的V2持久所有者，不管理连接或source FD。"""

    def __init__(
        self,
        *,
        control_lease: HostStoreCutoverControlLeaseV2,
        maintenance_scope: HostStoreMaintenanceScopeV1,
        outer: HostStoreCutoverOuterReadyV2,
        private_creation_umask_authority: HostStorePrivateCreationUmaskAuthorityV1,
    ) -> None:
        """绑定真实已准备outer和实际租约，拒绝同形能力。

        Args:
            control_lease: 原L0实际租约。
            maintenance_scope: 原完整维护范围。
            outer: 实际durable准备聚合。
            private_creation_umask_authority: 原真实创建权限。
        Returns:
            无。
        Raises:
            HostStoreCutoverOuterErrorV2: 租约或准备事实无效。
        """
        self._lease = control_lease
        self._scope = maintenance_scope
        self._outer = outer
        self._authority = private_creation_umask_authority
        with self._check_lease():
            self._selected()

    def _check_lease(self) -> AbstractContextManager[sqlite3.Connection]:
        """局部固定导入破除初始化环，并执行exact名义入场。

        Args:
            无。
        Returns:
            原租约创建的短事务上下文，创建时已纯校验live/PID。
        Raises:
            HostStoreCutoverOuterErrorV2: 非真实L0类，不调用其方法。
        """
        # L0顶层依赖本模块pure codec，因此只在运行边界导入已初始化的L0类。
        from dayu.host.host_store_v3_cutover_protocol import (
            HostStoreCutoverControlLeaseV2,
            HostStoreCutoverOuterErrorV2,
        )

        if type(self._lease) is not HostStoreCutoverControlLeaseV2:
            raise HostStoreCutoverOuterErrorV2("OUTER_BINDING_INVALID", detail_code="HANDLE_INVALID")
        return self._lease._evidence_transaction_v2()

    def _selected(self) -> None:
        """在当前短事务验证原实际outer，不扫描其它scope历史。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreCutoverOuterErrorV2: 原选择或完整图不成立。
        """
        self._lease._evidence_outer_readback_v2(
            maintenance_scope=self._scope,
            outer=self._outer,
            private_creation_umask_authority=self._authority,
        )

    def _request(self, allocation: HostStoreQuiescenceEpochAllocationV2) -> HostStoreLegacyWriterQuiescenceRequestV1:
        """仅由原outer/PREPARED和实际allocation构造P0请求。

        Args:
            allocation: 实际分配记录。
        Returns:
            原public builder的完整请求。
        Raises:
            ValueError: 原请求语义不成立。
        """
        request, prep = self._outer.request, self._outer.preparation
        target, accepted = request.target, request.accepted
        return build_host_store_legacy_writer_quiescence_request_v1(
            outer_attempt_id=request.outer_attempt_id,
            os_family=target.os_family,
            workspace_root=target.workspace_root,
            workspace_identity_sha256=target.workspace_identity_sha256,
            db_path=target.db_path,
            database_identity_sha256=target.database_identity_sha256,
            parent_path=target.parent_path,
            parent_identity_sha256=target.parent_identity_sha256,
            p0_accepted_implementation_sha256=accepted.p0_accepted_implementation_sha256,
            f0_core_accepted_implementation_sha256=accepted.f0_core_accepted_implementation_sha256,
            f0_deployment_accepted_implementation_sha256=accepted.f0_deployment_accepted_implementation_sha256,
            f0_deployment_install_receipt_sha256=accepted.f0_deployment_install_receipt_sha256,
            admission_block_epoch=allocation.admission_block_epoch,
            official_launcher_registry=prep.official_launcher_registry,
            nonce=request.nonce,
            issued_at_utc_us=prep.issued_at_utc_us,
            expires_at_utc_us=prep.expires_at_utc_us,
            issued_monotonic_ns=prep.issued_monotonic_ns,
            expires_monotonic_ns=prep.expires_monotonic_ns,
        )

    def _allocation(
        self, row: sqlite3.Row
    ) -> tuple[HostStoreQuiescenceAttemptKeyV2, HostStoreQuiescenceEpochAllocationV2]:
        """校验mapping的完整key、allocation及七个投影。

        Args:
            row: 七列实际mapping。
        Returns:
            已验证key和allocation。
        Raises:
            HostStoreQuiescenceEvidenceErrorV2: codec或列谱系不符。
        """
        key = decode_host_store_quiescence_evidence_record_v2(_e_blob(row, "attempt_key_bytes"))
        value = decode_host_store_quiescence_evidence_record_v2(_e_blob(row, "allocation_bytes"))
        if type(key) is not HostStoreQuiescenceAttemptKeyV2 or type(value) is not HostStoreQuiescenceEpochAllocationV2:
            raise _recovery("STATE_SCHEMA_INVALID")
        if (
            key.attempt_key_sha256 != _e_text(row, "attempt_key_sha256")
            or key.scope_sha256 != _e_text(row, "scope_sha256")
            or key.outer_attempt_id != _e_blob(row, "outer_attempt_id")
            or value.scope_sha256 != key.scope_sha256
            or value.outer_attempt_id != key.outer_attempt_id
            or value.attempt_key_sha256 != key.attempt_key_sha256
            or value.admission_block_epoch != _e_int(row, "admission_block_epoch")
            or value.allocation_sha256 != _e_text(row, "allocation_sha256")
        ):
            raise _recovery("STATE_KEY_CONFLICT")
        return key, value

    def _load(self, db: sqlite3.Connection, key_sha: str) -> HostStoreQuiescenceEvidenceStateV2:
        """完整验证已选immutable图，包括无final的S2纯校验。

        Args:
            db: 唯一事务内实际连接。
            key_sha: 原attempt key摘要。
        Returns:
            从真实行派生的完整聚合。
        Raises:
            HostStoreQuiescenceEvidenceErrorV2: 前驱或投影不成立。
            HostStoreQuiescenceError: 原public pure finalize拒绝。
        """
        rows = _e_rows(
            db, "SELECT " + _AttemptColumns + " FROM quiescence_attempt_v2 WHERE attempt_key_sha256=?", (key_sha,), 7
        )
        if len(rows) != 1:
            raise _recovery("STATE_KEY_CONFLICT")
        key, allocation = self._allocation(rows[0])
        if key.scope_sha256 != self._scope.scope_sha256 or key.outer_attempt_id != self._outer.request.outer_attempt_id:
            raise _recovery("STATE_KEY_CONFLICT")
        binding: HostStoreQuiescenceRequestBindingV2 | None = None
        begin: HostStoreQuiescenceBeginPublicationV2 | None = None
        sample1: HostStoreQuiescenceSamplePublicationV2 | None = None
        sample2: HostStoreQuiescenceSamplePublicationV2 | None = None
        final: HostStoreQuiescenceAttestationPublicationV2 | None = None
        terminal: HostStoreQuiescenceTerminalV2 | None = None
        state: Literal[
            "EPOCH_ALLOCATED",
            "REQUEST_BOUND",
            "BEGIN_PUBLISHED",
            "SAMPLE1_PUBLISHED",
            "SAMPLE2_PUBLISHED",
            "ATTESTATION_PUBLISHED",
            "TERMINAL",
        ] = "EPOCH_ALLOCATED"
        previous = allocation.allocation_sha256
        for row in _e_rows(
            db,
            "SELECT "
            + _StateColumns
            + " FROM quiescence_state_v2 WHERE attempt_key_sha256=? ORDER BY CASE slot WHEN 'BINDING' THEN 0 WHEN 'BEGIN' THEN 1 WHEN 'SAMPLE1' THEN 2 WHEN 'SAMPLE2' THEN 3 WHEN 'CLOSE' THEN 4 ELSE 99 END",
            (key_sha,),
            7,
        ):
            record = decode_host_store_quiescence_evidence_record_v2(_e_blob(row, "state_bytes"))
            slot = _e_text(row, "slot")
            if isinstance(record, (HostStoreQuiescenceAttemptKeyV2, HostStoreQuiescenceEpochAllocationV2)):
                raise _recovery("STATE_SCHEMA_INVALID")
            if (
                record.predecessor_state_sha256 != previous
                or record.outer_attempt_id != key.outer_attempt_id
                or record.admission_block_epoch != allocation.admission_block_epoch
            ):
                raise _recovery("PREDECESSOR_HASH_MISMATCH")
            if isinstance(record, HostStoreQuiescenceRequestBindingV2):
                if slot != "BINDING" or binding is not None or state != "EPOCH_ALLOCATED":
                    raise _recovery("STATE_ORDER_INVALID")
                if (
                    record.allocation_sha256 != allocation.allocation_sha256
                    or record.canonical_request_bytes
                    != encode_host_store_legacy_writer_quiescence_request_v1(self._request(allocation))
                ):
                    raise _recovery("STATE_KEY_CONFLICT")
                binding = record
                digest = record.binding_sha256
            else:
                if (
                    binding is None
                    or record.binding_sha256 != binding.binding_sha256
                    or record.canonical_request_sha256 != binding.canonical_request_sha256
                ):
                    raise _recovery("STATE_KEY_CONFLICT")
                digest = (
                    record.terminal_sha256
                    if isinstance(record, HostStoreQuiescenceTerminalV2)
                    else record.publication_sha256
                )
                if isinstance(record, HostStoreQuiescenceBeginPublicationV2):
                    if slot != "BEGIN" or state != "REQUEST_BOUND":
                        raise _recovery("STATE_ORDER_INVALID")
                    decoded_begin = decode_host_store_legacy_writer_quiescence_begin_v1(record.begin_bytes)
                    if (
                        decoded_begin.monotonic_epoch_identity_sha256
                        != self._outer.preparation.monotonic_epoch_identity_sha256
                    ):
                        raise _recovery("PUBLIC_TRANSITION_BYTES_INVALID")
                    begin = record
                elif isinstance(record, HostStoreQuiescenceSamplePublicationV2):
                    if record.sample_ordinal == 1:
                        if slot != "SAMPLE1" or state != "BEGIN_PUBLISHED" or begin is None:
                            raise _recovery("STATE_ORDER_INVALID")
                        first = decode_host_store_legacy_writer_quiescence_sample1_continuation_v1(
                            record.continuation_bytes
                        )
                        if first.begin_sha256 != begin.begin_semantic_sha256:
                            raise _recovery("PREDECESSOR_HASH_MISMATCH")
                        sample1 = record
                    else:
                        if slot != "SAMPLE2" or state != "SAMPLE1_PUBLISHED" or sample1 is None:
                            raise _recovery("STATE_ORDER_INVALID")
                        second = decode_host_store_legacy_writer_quiescence_sample2_continuation_v1(
                            record.continuation_bytes
                        )
                        first = decode_host_store_legacy_writer_quiescence_sample1_continuation_v1(
                            sample1.continuation_bytes
                        )
                        finalize_host_store_legacy_writer_quiescence_v1(
                            request=self._request(allocation), sample1=first, sample2=second
                        )
                        sample2 = record
                elif isinstance(record, HostStoreQuiescenceAttestationPublicationV2):
                    if slot != "CLOSE" or state != "SAMPLE2_PUBLISHED" or sample1 is None or sample2 is None:
                        raise _recovery("STATE_ORDER_INVALID")
                    actual = finalize_host_store_legacy_writer_quiescence_v1(
                        request=self._request(allocation),
                        sample1=decode_host_store_legacy_writer_quiescence_sample1_continuation_v1(
                            sample1.continuation_bytes
                        ),
                        sample2=decode_host_store_legacy_writer_quiescence_sample2_continuation_v1(
                            sample2.continuation_bytes
                        ),
                    )
                    if record.readback_bytes != encode_host_store_legacy_writer_quiescence_v1(actual):
                        raise _recovery("PUBLIC_TRANSITION_BYTES_INVALID")
                    final = record
                else:
                    if slot != "CLOSE" or record.expected_state != state or record.expected_state_sha256 != previous:
                        raise _recovery("STATE_ORDER_INVALID")
                    terminal = record
            if (
                record.state != _e_text(row, "kind")
                or digest != _e_text(row, "state_sha256")
                or record.predecessor_state_sha256 != _e_text(row, "predecessor_state_sha256")
                or key_sha != _e_text(row, "attempt_key_sha256")
                or binding is None
                or binding.binding_sha256 != _e_text(row, "binding_sha256")
            ):
                raise _recovery("STATE_KEY_CONFLICT")
            previous, state = digest, record.state
        return HostStoreQuiescenceEvidenceStateV2(
            attempt_key=key,
            allocation=allocation,
            binding=binding,
            begin=begin,
            sample1=sample1,
            sample2=sample2,
            final=final,
            terminal=terminal,
            state=state,
        )

    def _history(self, db: sqlite3.Connection) -> int | None:
        """逐条核从零开始的scope allocation历史及counter。

        Args:
            db: 当前实际事务连接。
        Returns:
            最后epoch或首次真实空历史。
        Raises:
            HostStoreQuiescenceEvidenceErrorV2: 历史不连续或投影错误。
        """
        error = HostStoreQuiescenceEvidenceErrorV2(
            "F0_CORE_QUIESCENCE_EPOCH_ALLOCATION_INVALID", detail_code="SCOPE_COUNTER_REGRESSION"
        )
        counters = _e_rows(
            db,
            "SELECT scope_sha256,last_epoch FROM quiescence_scope_counter_v2 WHERE scope_sha256=?",
            (self._scope.scope_sha256,),
            2,
        )
        expected = 0
        for row in db.execute(
            "SELECT "
            + _AttemptColumns
            + " FROM quiescence_attempt_v2 WHERE scope_sha256=? ORDER BY admission_block_epoch,attempt_key_sha256",
            (self._scope.scope_sha256,),
        ):
            if type(row) is not sqlite3.Row or len(row) != 7:
                raise error
            key, allocation = self._allocation(row)
            if key.scope_sha256 != self._scope.scope_sha256 or allocation.admission_block_epoch != expected:
                raise error
            expected += 1
        if not counters and expected == 0:
            return None
        if len(counters) != 1 or expected == 0 or _e_int(counters[0], "last_epoch") != expected - 1:
            raise error
        return expected - 1

    def _physical(self, *, request_binding: bool = False) -> None:
        """真实public resolver和marker核完整绑定，brief FD在返回前关闭。

        Args:
            request_binding: 仅新请求绑定采用其冻结的物理身份诊断。
        Returns:
            无。
        Raises:
            HostStoreCutoverOuterErrorV2: 当前绑定不一致。
            HostStoreMaintenancePersistenceError: 原public物理核验失败。
        """
        from dayu.host.host_store_v3_cutover_protocol import HostStoreCutoverOuterErrorV2

        current = resolve_host_store_maintenance_scope(
            os.fspath(self._outer.request.target.db_path), filesystem_limits=HOST_STORE_FILESYSTEM_LIMITS_V1
        )
        request = self._outer.request
        target, accepted = request.target, request.accepted
        detail: Literal["REQUEST_SCOPE_MISMATCH", "REQUEST_DATABASE_IDENTITY_MISMATCH"] | None = None
        if current.scope_sha256 != self._scope.scope_sha256 or current.canonical_db_path != target.db_path:
            detail = "REQUEST_SCOPE_MISMATCH"
        elif (
            current != self._scope
            or current.canonical_parent_path != target.parent_path
            or current.parent_identity_sha256 != target.parent_identity_sha256
            or current.database_observation_identity_sha256 != target.database_identity_sha256
        ):
            detail = "REQUEST_DATABASE_IDENTITY_MISMATCH"
        if detail is not None:
            if request_binding:
                raise HostStoreQuiescenceEvidenceErrorV2(
                    "F0_CORE_QUIESCENCE_REQUEST_BINDING_INVALID", detail_code=detail
                )
            raise HostStoreCutoverOuterErrorV2("OUTER_BINDING_INVALID", detail_code="TARGET_IDENTITY_INVALID")
        marker = read_host_store_maintenance_marker(self._scope)
        expected = build_host_store_maintenance_marker_v1(
            scope_sha256=self._scope.scope_sha256,
            cutover_execution_id=request.outer_attempt_id,
            request_nonce_sha256=hashlib.sha256(request.nonce).hexdigest(),
            p0_accepted_implementation_sha256=accepted.p0_accepted_implementation_sha256,
            f0_core_accepted_implementation_sha256=accepted.f0_core_accepted_implementation_sha256,
            f0_deployment_accepted_implementation_sha256=accepted.f0_deployment_accepted_implementation_sha256,
            f0_deployment_install_receipt_sha256=accepted.f0_deployment_install_receipt_sha256,
            created_at_utc_us=request.marker_created_at_utc_us,
            expires_at_utc_us=request.marker_expires_at_utc_us,
        )
        if marker is None or encode_host_store_maintenance_marker_v1(marker) != encode_host_store_maintenance_marker_v1(
            expected
        ):
            raise HostStoreCutoverOuterErrorV2("OUTER_BINDING_INVALID", detail_code="TARGET_IDENTITY_INVALID")

    def _current(
        self,
        db: sqlite3.Connection,
        allocation: HostStoreQuiescenceEpochAllocationV2 | None,
        *,
        request_binding: bool = False,
    ) -> None:
        """仅新写或新观测核当前代及真实活体绑定。

        Args:
            db: 实际短事务连接。
            allocation: 已有分配；首次分配前为空。
            request_binding: 本次为新绑定，物理身份采用绑定专属诊断。
        Returns:
            无。
        Raises:
            HostStoreQuiescenceEvidenceErrorV2: 当前代不一致。
            HostStoreCutoverOuterErrorV2: current scope谱系或物理绑定不成立。
        """
        self._lease._evidence_current_outer_readback_v2(
            maintenance_scope=self._scope, outer=self._outer, private_creation_umask_authority=self._authority
        )
        last = self._history(db)
        if allocation is not None and allocation.admission_block_epoch != last:
            raise HostStoreQuiescenceEvidenceErrorV2(
                "F0_CORE_QUIESCENCE_EPOCH_ALLOCATION_INVALID", detail_code="SCOPE_COUNTER_REGRESSION"
            )
        self._physical(request_binding=request_binding)

    def _ack(self, expected: HostStoreQuiescenceEvidenceStateV2) -> None:
        """confirmed COMMIT后新实际事务完整读回，不复用transaction-local行。

        Args:
            expected: 刚提交的完整图。
        Returns:
            无。
        Raises:
            HostStoreQuiescenceEvidenceErrorV2: 完整ACK不匹配。
            HostStoreCutoverOuterErrorV2: COMMIT或关闭未知保持原优先级。
        """
        from dayu.host.host_store_v3_cutover_protocol import HostStoreCutoverOuterErrorV2

        try:
            with self._lease._evidence_transaction_v2() as db:
                self._selected()
                actual = self._load(db, expected.attempt_key.attempt_key_sha256)
        except BaseException as error:
            if isinstance(error, HostStoreCutoverOuterErrorV2) and error.code == "OUTER_DURABILITY_UNPROVEN":
                raise
            self._lease._invalidate_evidence_control_v2()
            raise _recovery("ACK_READBACK_MISMATCH") from None
        if actual != expected:
            self._lease._invalidate_evidence_control_v2()
            raise _recovery("ACK_READBACK_MISMATCH")

    def allocate_quiescence_epoch_v2(self, *, attempt_key_bytes: bytes) -> HostStoreQuiescenceEpochAllocationV2:
        """以同事务counter CAS分配，旧完整exact优先返回。

        Args:
            attempt_key_bytes: 原scope/raw16构成的规范key。
        Returns:
            原历史或本次durable分配。
        Raises:
            HostStoreQuiescenceEvidenceErrorV2: key冲突、坏历史或overflow。
            HostStoreCutoverOuterErrorV2: 实际租约或持久性失败。
        """
        transaction = self._check_lease()
        try:
            key = decode_host_store_quiescence_evidence_record_v2(attempt_key_bytes)
        except HostStoreQuiescenceEvidenceErrorV2:
            raise HostStoreQuiescenceEvidenceErrorV2(
                "F0_CORE_QUIESCENCE_EPOCH_ALLOCATION_INVALID", detail_code="ATTEMPT_KEY_CODEC_INVALID"
            ) from None
        if type(key) is not HostStoreQuiescenceAttemptKeyV2:
            raise HostStoreQuiescenceEvidenceErrorV2(
                "F0_CORE_QUIESCENCE_EPOCH_ALLOCATION_INVALID", detail_code="ATTEMPT_KEY_CODEC_INVALID"
            )
        if key.scope_sha256 != self._scope.scope_sha256 or key.outer_attempt_id != self._outer.request.outer_attempt_id:
            raise HostStoreQuiescenceEvidenceErrorV2(
                "F0_CORE_QUIESCENCE_EPOCH_ALLOCATION_INVALID", detail_code="ATTEMPT_KEY_CONFLICT"
            )
        with transaction as db:
            self._selected()
            rows = _e_rows(
                db,
                "SELECT " + _AttemptColumns + " FROM quiescence_attempt_v2 WHERE attempt_key_sha256=?",
                (key.attempt_key_sha256,),
                7,
            )
            aliases = _e_rows(
                db,
                "SELECT " + _AttemptColumns + " FROM quiescence_attempt_v2 WHERE scope_sha256=? AND outer_attempt_id=?",
                (key.scope_sha256, key.outer_attempt_id),
                7,
            )
            if rows:
                state = self._load(db, key.attempt_key_sha256)
                if len(rows) != 1 or len(aliases) != 1 or aliases[0] != rows[0] or state.attempt_key != key:
                    raise HostStoreQuiescenceEvidenceErrorV2(
                        "F0_CORE_QUIESCENCE_EPOCH_ALLOCATION_INVALID", detail_code="ATTEMPT_KEY_CONFLICT"
                    )
            else:
                if aliases or _e_rows(
                    db,
                    "SELECT " + _StateColumns + " FROM quiescence_state_v2 WHERE attempt_key_sha256=?",
                    (key.attempt_key_sha256,),
                    7,
                ):
                    raise _recovery("STATE_KEY_CONFLICT")
                self._current(db, None)
                last = self._history(db)
                epoch = _next_epoch_v2(last)
                allocation = _seal(
                    HostStoreQuiescenceEpochAllocationV2(
                        schema_name="HOST_STORE_QUIESCENCE_EPOCH_ALLOCATION_V2",
                        schema_version=2,
                        attempt_key_sha256=key.attempt_key_sha256,
                        scope_sha256=key.scope_sha256,
                        outer_attempt_id=key.outer_attempt_id,
                        admission_block_epoch=epoch,
                        predecessor_state_sha256=None,
                        state="EPOCH_ALLOCATED",
                        allocation_sha256="0" * 64,
                    )
                )
                if last is None:
                    db.execute(
                        "INSERT INTO quiescence_scope_counter_v2(scope_sha256,last_epoch) VALUES(?,0)",
                        (key.scope_sha256,),
                    )
                elif (
                    db.execute(
                        "UPDATE quiescence_scope_counter_v2 SET last_epoch=? WHERE scope_sha256=? AND last_epoch=?",
                        (epoch, key.scope_sha256, last),
                    ).rowcount
                    != 1
                ):
                    raise HostStoreQuiescenceEvidenceErrorV2(
                        "F0_CORE_QUIESCENCE_EPOCH_ALLOCATION_INVALID", detail_code="SCOPE_COUNTER_REGRESSION"
                    )
                db.execute(
                    "INSERT INTO quiescence_attempt_v2(" + _AttemptColumns + ") VALUES(?,?,?,?,?,?,?)",
                    (
                        key.attempt_key_sha256,
                        key.scope_sha256,
                        key.outer_attempt_id,
                        epoch,
                        attempt_key_bytes,
                        encode_host_store_quiescence_evidence_record_v2(allocation),
                        allocation.allocation_sha256,
                    ),
                )
                state = self._load(db, key.attempt_key_sha256)
        self._ack(state)
        return state.allocation

    def read_quiescence_evidence_state_v2(self, *, attempt_key_sha256: str) -> HostStoreQuiescenceEvidenceStateV2:
        """只读完整已选图，不将当前全局fence施于历史exact。

        Args:
            attempt_key_sha256: 原key摘要。
        Returns:
            实际完整图派生的聚合。
        Raises:
            HostStoreQuiescenceEvidenceErrorV2: 已选图坏或不存在。
            HostStoreCutoverOuterErrorV2: 原租约或outer不成立。
        """
        transaction = self._check_lease()
        try:
            _hash(attempt_key_sha256)
        except ValueError:
            raise _recovery("STATE_KEY_CONFLICT") from None
        with transaction as db:
            self._selected()
            return self._load(db, attempt_key_sha256)

    def _binding_state(self, db: sqlite3.Connection, binding_sha: str) -> HostStoreQuiescenceEvidenceStateV2:
        """从唯一实际BINDING定位selected，不从sample猜测。

        Args:
            db: 当前实际事务。
            binding_sha: 原binding摘要。
        Returns:
            完整已选图。
        Raises:
            HostStoreQuiescenceEvidenceErrorV2: binding不唯一或拼接。
        """
        rows = _e_rows(
            db,
            "SELECT " + _StateColumns + " FROM quiescence_state_v2 WHERE slot='BINDING' AND binding_sha256=?",
            (binding_sha,),
            7,
        )
        if len(rows) != 1:
            raise HostStoreQuiescenceEvidenceErrorV2(
                "F0_CORE_QUIESCENCE_REQUEST_BINDING_INVALID", detail_code="BINDING_KEY_CONFLICT"
            )
        state = self._load(db, _e_text(rows[0], "attempt_key_sha256"))
        if state.binding is None or state.binding.binding_sha256 != binding_sha:
            raise _recovery("STATE_KEY_CONFLICT")
        return state

    def _insert(
        self,
        db: sqlite3.Connection,
        state: HostStoreQuiescenceEvidenceStateV2,
        slot: str,
        record: HostStoreQuiescenceRequestBindingV2
        | HostStoreQuiescenceBeginPublicationV2
        | HostStoreQuiescenceSamplePublicationV2
        | HostStoreQuiescenceAttestationPublicationV2
        | HostStoreQuiescenceTerminalV2,
    ) -> HostStoreQuiescenceEvidenceStateV2:
        """唯一E10写入点，caller必须已验证前驱和current。

        Args:
            db: 当前实际事务。
            state: 完整已选图。
            slot: 固定槽位。
            record: 完整规范候选。
        Returns:
            实际INSERT后完整读回。
        Raises:
            HostStoreQuiescenceEvidenceErrorV2, sqlite3.Error: 写入或图校验失败。
        """
        digest = (
            record.binding_sha256
            if isinstance(record, HostStoreQuiescenceRequestBindingV2)
            else record.terminal_sha256
            if isinstance(record, HostStoreQuiescenceTerminalV2)
            else record.publication_sha256
        )
        binding_sha = record.binding_sha256
        db.execute(
            "INSERT INTO quiescence_state_v2(" + _StateColumns + ") VALUES(?,?,?,?,?,?,?)",
            (
                state.attempt_key.attempt_key_sha256,
                slot,
                record.state,
                binding_sha,
                digest,
                record.predecessor_state_sha256,
                encode_host_store_quiescence_evidence_record_v2(record),
            ),
        )
        return self._load(db, state.attempt_key.attempt_key_sha256)

    def bind_quiescence_request_v2(
        self, *, allocation_sha256: str, canonical_request_bytes: bytes
    ) -> HostStoreQuiescenceRequestBindingV2:
        """绑定原outer/PREPARED纯投影，已有完整相同请求先返回。

        Args:
            allocation_sha256: 实际allocation摘要。
            canonical_request_bytes: 完整P0请求。
        Returns:
            durable绑定。
        Raises:
            HostStoreQuiescenceEvidenceErrorV2: 请求或分配冲突。
        """
        transaction = self._check_lease()
        try:
            request = decode_host_store_legacy_writer_quiescence_request_v1(canonical_request_bytes)
        except ValueError:
            raise HostStoreQuiescenceEvidenceErrorV2(
                "F0_CORE_QUIESCENCE_REQUEST_BINDING_INVALID", detail_code="REQUEST_CODEC_INVALID"
            ) from None
        try:
            _hash(allocation_sha256)
        except ValueError:
            raise HostStoreQuiescenceEvidenceErrorV2(
                "F0_CORE_QUIESCENCE_REQUEST_BINDING_INVALID", detail_code="ALLOCATION_NOT_FOUND"
            ) from None
        with transaction as db:
            self._selected()
            rows = _e_rows(
                db,
                "SELECT " + _AttemptColumns + " FROM quiescence_attempt_v2 WHERE allocation_sha256=?",
                (allocation_sha256,),
                7,
            )
            if len(rows) != 1:
                raise HostStoreQuiescenceEvidenceErrorV2(
                    "F0_CORE_QUIESCENCE_REQUEST_BINDING_INVALID", detail_code="ALLOCATION_NOT_FOUND"
                )
            state = self._load(db, _e_text(rows[0], "attempt_key_sha256"))
            detail: _EvidenceErrorDetailV2 | None = None
            if request.outer_attempt_id != state.attempt_key.outer_attempt_id:
                detail = "OUTER_ATTEMPT_ID_MISMATCH"
            elif request.admission_block_epoch != state.allocation.admission_block_epoch:
                detail = "REQUEST_EPOCH_MISMATCH"
            elif canonical_request_bytes != encode_host_store_legacy_writer_quiescence_request_v1(
                self._request(state.allocation)
            ):
                detail = "REQUEST_HASH_CONFLICT"
            if detail is not None:
                raise HostStoreQuiescenceEvidenceErrorV2(
                    "F0_CORE_QUIESCENCE_REQUEST_BINDING_INVALID", detail_code=detail
                )
            candidate = _seal(
                HostStoreQuiescenceRequestBindingV2(
                    schema_name="HOST_STORE_QUIESCENCE_REQUEST_BINDING_V2",
                    schema_version=2,
                    allocation_sha256=allocation_sha256,
                    outer_attempt_id=request.outer_attempt_id,
                    canonical_request_bytes=canonical_request_bytes,
                    canonical_request_sha256=request.canonical_request_sha256,
                    admission_block_epoch=request.admission_block_epoch,
                    predecessor_state_sha256=allocation_sha256,
                    state="REQUEST_BOUND",
                    binding_sha256="0" * 64,
                )
            )
            if state.binding is None:
                self._current(db, state.allocation, request_binding=True)
                state = self._insert(db, state, "BINDING", candidate)
            elif state.binding != candidate:
                raise HostStoreQuiescenceEvidenceErrorV2(
                    "F0_CORE_QUIESCENCE_REQUEST_BINDING_INVALID", detail_code="REQUEST_HASH_CONFLICT"
                )
        self._ack(state)
        if state.binding is None:
            raise _recovery("STATE_ORDER_INVALID")
        return state.binding

    def _publication(
        self,
        state: HostStoreQuiescenceEvidenceStateV2,
        kind: Literal["BEGIN", "SAMPLE1", "SAMPLE2", "FINAL"],
        payload: bytes,
    ) -> (
        HostStoreQuiescenceBeginPublicationV2
        | HostStoreQuiescenceSamplePublicationV2
        | HostStoreQuiescenceAttestationPublicationV2
    ):
        """从实际持久前驱构造候选，S2在INSERT前真实pure finalize。

        Args:
            state: 实际完整图。
            kind: 固定发布种类。
            payload: 对应P0规范字节。
        Returns:
            已自摘要且跨前驱验证的候选。
        Raises:
            HostStoreQuiescenceEvidenceErrorV2: 顺序或载荷非法。
            HostStoreQuiescenceError: 双样本纯校验拒绝。
        """
        binding = state.binding
        if binding is None:
            raise _recovery("STATE_ORDER_INVALID")
        if kind == "BEGIN":
            value = decode_host_store_legacy_writer_quiescence_begin_v1(payload)
            if (
                value.monotonic_epoch_identity_sha256 != self._outer.preparation.monotonic_epoch_identity_sha256
                or value.canonical_request_sha256 != binding.canonical_request_sha256
                or value.admission_block_epoch != binding.admission_block_epoch
            ):
                raise _recovery("PUBLIC_TRANSITION_BYTES_INVALID")
            return _seal(
                HostStoreQuiescenceBeginPublicationV2(
                    schema_name="HOST_STORE_QUIESCENCE_BEGIN_PUBLICATION_V2",
                    schema_version=2,
                    binding_sha256=binding.binding_sha256,
                    outer_attempt_id=binding.outer_attempt_id,
                    canonical_request_sha256=binding.canonical_request_sha256,
                    admission_block_epoch=binding.admission_block_epoch,
                    begin_bytes=payload,
                    begin_semantic_sha256=value.begin_sha256,
                    predecessor_state_sha256=binding.binding_sha256,
                    state="BEGIN_PUBLISHED",
                    publication_sha256="0" * 64,
                )
            )
        if kind == "SAMPLE1":
            if state.begin is None:
                raise _recovery("STATE_ORDER_INVALID")
            first = decode_host_store_legacy_writer_quiescence_sample1_continuation_v1(payload)
            if (
                first.canonical_request_sha256 != binding.canonical_request_sha256
                or first.admission_block_epoch != binding.admission_block_epoch
            ):
                raise _recovery("PUBLIC_TRANSITION_BYTES_INVALID")
            if first.begin_sha256 != state.begin.begin_semantic_sha256:
                raise _recovery("PREDECESSOR_HASH_MISMATCH")
            return _seal(
                HostStoreQuiescenceSamplePublicationV2(
                    schema_name="HOST_STORE_QUIESCENCE_SAMPLE_PUBLICATION_V2",
                    schema_version=2,
                    binding_sha256=binding.binding_sha256,
                    outer_attempt_id=binding.outer_attempt_id,
                    canonical_request_sha256=binding.canonical_request_sha256,
                    admission_block_epoch=binding.admission_block_epoch,
                    sample_ordinal=1,
                    continuation_schema_name="HOST_STORE_LEGACY_WRITER_QUIESCENCE_SAMPLE1_CONTINUATION_V1",
                    continuation_bytes=payload,
                    continuation_semantic_sha256=first.continuation_sha256,
                    predecessor_state_sha256=state.begin.publication_sha256,
                    state="SAMPLE1_PUBLISHED",
                    publication_sha256="0" * 64,
                )
            )
        if state.sample1 is None:
            raise _recovery("STATE_ORDER_INVALID")
        first = decode_host_store_legacy_writer_quiescence_sample1_continuation_v1(state.sample1.continuation_bytes)
        if kind == "SAMPLE2":
            second = decode_host_store_legacy_writer_quiescence_sample2_continuation_v1(payload)
            finalize_host_store_legacy_writer_quiescence_v1(
                request=self._request(state.allocation), sample1=first, sample2=second
            )
            return _seal(
                HostStoreQuiescenceSamplePublicationV2(
                    schema_name="HOST_STORE_QUIESCENCE_SAMPLE_PUBLICATION_V2",
                    schema_version=2,
                    binding_sha256=binding.binding_sha256,
                    outer_attempt_id=binding.outer_attempt_id,
                    canonical_request_sha256=binding.canonical_request_sha256,
                    admission_block_epoch=binding.admission_block_epoch,
                    sample_ordinal=2,
                    continuation_schema_name="HOST_STORE_LEGACY_WRITER_QUIESCENCE_SAMPLE2_CONTINUATION_V1",
                    continuation_bytes=payload,
                    continuation_semantic_sha256=second.continuation_sha256,
                    predecessor_state_sha256=state.sample1.publication_sha256,
                    state="SAMPLE2_PUBLISHED",
                    publication_sha256="0" * 64,
                )
            )
        if state.sample2 is None:
            raise _recovery("STATE_ORDER_INVALID")
        second = decode_host_store_legacy_writer_quiescence_sample2_continuation_v1(state.sample2.continuation_bytes)
        final = finalize_host_store_legacy_writer_quiescence_v1(
            request=self._request(state.allocation), sample1=first, sample2=second
        )
        if payload != encode_host_store_legacy_writer_quiescence_v1(final):
            raise _recovery("PUBLIC_TRANSITION_BYTES_INVALID")
        return _seal(
            HostStoreQuiescenceAttestationPublicationV2(
                schema_name="HOST_STORE_QUIESCENCE_ATTESTATION_PUBLICATION_V2",
                schema_version=2,
                binding_sha256=binding.binding_sha256,
                outer_attempt_id=binding.outer_attempt_id,
                canonical_request_sha256=binding.canonical_request_sha256,
                admission_block_epoch=binding.admission_block_epoch,
                readback_bytes=payload,
                readback_semantic_sha256=final.record_sha256,
                predecessor_state_sha256=state.sample2.publication_sha256,
                state="ATTESTATION_PUBLISHED",
                publication_sha256="0" * 64,
            )
        )

    def _publish(
        self, binding_sha: str, kind: Literal["BEGIN", "SAMPLE1", "SAMPLE2", "FINAL"], payload: bytes
    ) -> (
        HostStoreQuiescenceBeginPublicationV2
        | HostStoreQuiescenceSamplePublicationV2
        | HostStoreQuiescenceAttestationPublicationV2
    ):
        """固定发布共用existing-first与current CAS，不接收callback。

        Args:
            binding_sha: 原实际绑定。
            kind: 固定发布类型。
            payload: 原P0规范载荷。
        Returns:
            已持久且完整ACK的记录。
        Raises:
            HostStoreQuiescenceEvidenceErrorV2: 载荷冲突或前驱错误。
            HostStoreCutoverOuterErrorV2: 持久性失败。
            HostStoreQuiescenceError: 双样本校验失败。
        """
        transaction = self._check_lease()
        try:
            if kind == "BEGIN":
                decode_host_store_legacy_writer_quiescence_begin_v1(payload)
            elif kind == "SAMPLE1":
                decode_host_store_legacy_writer_quiescence_sample1_continuation_v1(payload)
            elif kind == "SAMPLE2":
                decode_host_store_legacy_writer_quiescence_sample2_continuation_v1(payload)
            else:
                decode_host_store_legacy_writer_quiescence_v1(payload)
        except ValueError:
            raise _recovery("PUBLIC_TRANSITION_BYTES_INVALID") from None
        try:
            _hash(binding_sha)
        except ValueError:
            raise HostStoreQuiescenceEvidenceErrorV2(
                "F0_CORE_QUIESCENCE_REQUEST_BINDING_INVALID", detail_code="BINDING_KEY_CONFLICT"
            ) from None
        with transaction as db:
            self._selected()
            state = self._binding_state(db, binding_sha)
            if kind == "FINAL" and state.terminal is not None:
                raise HostStoreQuiescenceEvidenceErrorV2(
                    "F0_CORE_QUIESCENCE_TERMINAL_INVALID", detail_code="FINAL_TERMINAL_CONFLICT"
                )
            try:
                candidate = self._publication(state, kind, payload)
            except ValueError:
                raise _recovery("PUBLIC_TRANSITION_BYTES_INVALID") from None
            existing = (
                state.begin
                if kind == "BEGIN"
                else state.sample1
                if kind == "SAMPLE1"
                else state.sample2
                if kind == "SAMPLE2"
                else state.final
            )
            if existing is not None:
                if encode_host_store_quiescence_evidence_record_v2(
                    existing
                ) != encode_host_store_quiescence_evidence_record_v2(candidate):
                    raise _recovery("STATE_KEY_CONFLICT")
            else:
                if state.terminal is not None:
                    raise _recovery("STATE_ORDER_INVALID")
                expected = {
                    "BEGIN": "REQUEST_BOUND",
                    "SAMPLE1": "BEGIN_PUBLISHED",
                    "SAMPLE2": "SAMPLE1_PUBLISHED",
                    "FINAL": "SAMPLE2_PUBLISHED",
                }[kind]
                if state.state != expected:
                    raise _recovery("STATE_ORDER_INVALID")
                self._current(db, state.allocation)
                state = self._insert(db, state, "CLOSE" if kind == "FINAL" else kind, candidate)
        self._ack(state)
        return candidate

    def publish_quiescence_begin_v2(
        self, *, binding_sha256: str, begin_bytes: bytes
    ) -> HostStoreQuiescenceBeginPublicationV2:
        """持久发表原public BEGIN。

        Args:
            binding_sha256: 原绑定摘要。
            begin_bytes: 原BEGIN完整字节。
        Returns:
            持久BEGIN publication。
        Raises:
            HostStoreQuiescenceEvidenceErrorV2: 顺序、载荷或ACK错误。
        """
        value = self._publish(binding_sha256, "BEGIN", begin_bytes)
        if type(value) is not HostStoreQuiescenceBeginPublicationV2:
            raise _recovery("STATE_SCHEMA_INVALID")
        return value

    def publish_quiescence_continuation_v2(
        self, *, binding_sha256: str, sample_ordinal: Literal[1, 2], continuation_bytes: bytes
    ) -> HostStoreQuiescenceSamplePublicationV2:
        """发表首样本或第二样本，保持两类真实前驱。

        Args:
            binding_sha256: 原绑定摘要。
            sample_ordinal: 精确1或2。
            continuation_bytes: 原public continuation完整字节。
        Returns:
            持久样本publication。
        Raises:
            HostStoreQuiescenceEvidenceErrorV2: ordinal或状态不符。
            HostStoreQuiescenceError: pure双样本校验失败。
        """
        self._check_lease()
        if type(sample_ordinal) is not int or sample_ordinal not in (1, 2):
            raise _recovery("PUBLIC_TRANSITION_BYTES_INVALID")
        value = self._publish(binding_sha256, "SAMPLE1" if sample_ordinal == 1 else "SAMPLE2", continuation_bytes)
        if type(value) is not HostStoreQuiescenceSamplePublicationV2:
            raise _recovery("STATE_SCHEMA_INVALID")
        return value

    def publish_quiescence_attestation_v2(
        self, *, binding_sha256: str, readback_bytes: bytes
    ) -> HostStoreQuiescenceAttestationPublicationV2:
        """发表完整public pure finalize的唯一结果。

        Args:
            binding_sha256: 原绑定摘要。
            readback_bytes: 原public最终读回字节。
        Returns:
            持久final publication。
        Raises:
            HostStoreQuiescenceEvidenceErrorV2: 顺序、内容或ACK不符。
        """
        value = self._publish(binding_sha256, "FINAL", readback_bytes)
        if type(value) is not HostStoreQuiescenceAttestationPublicationV2:
            raise _recovery("STATE_SCHEMA_INVALID")
        return value

    def terminalize_quiescence_evidence_v2(
        self,
        *,
        binding_sha256: str,
        reason: Literal["MONOTONIC_EPOCH_DRIFT", "REQUEST_EXPIRED", "OPERATOR_ABORT"],
        expected_state: str,
        expected_state_sha256: str,
    ) -> HostStoreQuiescenceTerminalV2:
        """只对原current非final前驱CAS归责终态，原exact可重放。

        Args:
            binding_sha256: 原绑定摘要。
            reason: 已授权闭集原因。
            expected_state: 精确非final状态。
            expected_state_sha256: 对应V2摘要。
        Returns:
            唯一durable terminal。
        Raises:
            HostStoreQuiescenceEvidenceErrorV2: reason、前驱或final冲突。
        """
        transaction = self._check_lease()
        try:
            typed_reason = _reason(reason)
        except ValueError:
            raise HostStoreQuiescenceEvidenceErrorV2(
                "F0_CORE_QUIESCENCE_TERMINAL_INVALID", detail_code="TERMINAL_REASON_CONFLICT"
            ) from None
        try:
            typed_state = _expected_state(expected_state)
        except ValueError:
            raise HostStoreQuiescenceEvidenceErrorV2(
                "F0_CORE_QUIESCENCE_TERMINAL_INVALID", detail_code="TERMINAL_EXPECTED_STATE_MISMATCH"
            ) from None
        try:
            _hash(expected_state_sha256)
        except ValueError:
            raise HostStoreQuiescenceEvidenceErrorV2(
                "F0_CORE_QUIESCENCE_TERMINAL_INVALID", detail_code="TERMINAL_EXPECTED_HASH_MISMATCH"
            ) from None
        try:
            _hash(binding_sha256)
        except ValueError:
            raise HostStoreQuiescenceEvidenceErrorV2(
                "F0_CORE_QUIESCENCE_REQUEST_BINDING_INVALID", detail_code="BINDING_KEY_CONFLICT"
            ) from None
        with transaction as db:
            self._selected()
            state = self._binding_state(db, binding_sha256)
            binding = state.binding
            if binding is None:
                raise _recovery("STATE_ORDER_INVALID")
            if state.final is not None:
                raise HostStoreQuiescenceEvidenceErrorV2(
                    "F0_CORE_QUIESCENCE_TERMINAL_INVALID", detail_code="FINAL_TERMINAL_CONFLICT"
                )
            if state.terminal is not None:
                actual_state, actual_sha = state.terminal.expected_state, state.terminal.expected_state_sha256
                if typed_reason != state.terminal.reason:
                    raise HostStoreQuiescenceEvidenceErrorV2(
                        "F0_CORE_QUIESCENCE_TERMINAL_INVALID", detail_code="TERMINAL_REASON_CONFLICT"
                    )
            else:
                actual_state, actual_sha = _head(state)
            if typed_state != actual_state:
                raise HostStoreQuiescenceEvidenceErrorV2(
                    "F0_CORE_QUIESCENCE_TERMINAL_INVALID", detail_code="TERMINAL_EXPECTED_STATE_MISMATCH"
                )
            if expected_state_sha256 != actual_sha:
                raise HostStoreQuiescenceEvidenceErrorV2(
                    "F0_CORE_QUIESCENCE_TERMINAL_INVALID", detail_code="TERMINAL_EXPECTED_HASH_MISMATCH"
                )
            candidate = _seal(
                HostStoreQuiescenceTerminalV2(
                    schema_name="HOST_STORE_QUIESCENCE_TERMINAL_V2",
                    schema_version=2,
                    binding_sha256=binding_sha256,
                    outer_attempt_id=binding.outer_attempt_id,
                    canonical_request_sha256=binding.canonical_request_sha256,
                    admission_block_epoch=binding.admission_block_epoch,
                    expected_state=typed_state,
                    expected_state_sha256=expected_state_sha256,
                    reason=typed_reason,
                    predecessor_state_sha256=expected_state_sha256,
                    state="TERMINAL",
                    terminal_sha256="0" * 64,
                )
            )
            if state.terminal is None:
                self._current(db, state.allocation)
                state = self._insert(db, state, "CLOSE", candidate)
        self._ack(state)
        return candidate

    def _admit_quiescence_observation_v2(
        self,
        *,
        attempt_key_sha256: str,
        expected_state: Literal["REQUEST_BOUND", "BEGIN_PUBLISHED", "SAMPLE1_PUBLISHED"],
        expected_state_sha256: str,
    ) -> HostStoreQuiescenceEvidenceStateV2:
        """下一真实P0外部阶段前先核当前物理绑定，返回前退出短事务。

        Args:
            attempt_key_sha256: 原key摘要。
            expected_state: 原已持久前驱状态。
            expected_state_sha256: 原前驱V2摘要。
        Returns:
            刚经实际准入的完整前驱。
        Raises:
            HostStoreQuiescenceEvidenceErrorV2: 前驱改变。
            HostStoreCutoverOuterErrorV2: scope或current不成立。
        """
        transaction = self._check_lease()
        with transaction as db:
            self._selected()
            state = self._load(db, attempt_key_sha256)
            name, digest = _head(state)
            if name != expected_state:
                raise _recovery("STATE_ORDER_INVALID")
            if digest != expected_state_sha256:
                raise _recovery("PREDECESSOR_HASH_MISMATCH")
            self._current(db, state.allocation)
            return state

    def _read_current_admin_attestation_v2(
        self, *, monotonic_clock: HostStoreQuiescenceMonotonicClockV1,
    ) -> tuple[HostStoreCutoverOuterReadyV2, HostStoreQuiescenceAttestationPublicationV2]:
        """沿原 L0 租约冷读当前仍有效的完整停写证明。

        Args:
            monotonic_clock: 同一父使用的停写时钟，读取与 PREPARED 同代的当前时间。
        Returns:
            实际持久 READY 和原 ATTESTATION 发布。返回前已退出副库短事务。
        Raises:
            HostStoreCutoverOuterErrorV2: 原租约无效或现时 READY、标记、范围不符。
            HostStoreQuiescenceEvidenceErrorV2: 图缺失、未发布完整证明或已不是当前 epoch。
            RuntimeError: 当前时钟代或时刻无法证明。
        """
        transaction = self._check_lease()
        key = build_quiescence_attempt_key_v2(
            scope_sha256=self._scope.scope_sha256, outer_attempt_id=self._outer.request.outer_attempt_id,
        )
        with transaction as db:
            self._selected()
            state = self._load(db, key.attempt_key_sha256)
            publication = state.final
            if state.state != "ATTESTATION_PUBLISHED" or publication is None or state.terminal is not None:
                raise _recovery("STATE_ORDER_INVALID")
            self._current(db, state.allocation)
            readback = decode_host_store_legacy_writer_quiescence_v1(publication.readback_bytes)
            if (
                readback.writer_count != 0
                or readback.admission_block_epoch != state.allocation.admission_block_epoch
                or readback.record_sha256 != publication.readback_semantic_sha256
            ):
                raise _recovery("PUBLIC_TRANSITION_BYTES_INVALID")
            preparation = self._outer.preparation
            try:
                epoch = monotonic_clock.monotonic_epoch_identity_sha256()
                now = (
                    monotonic_clock.now_monotonic_ns()
                    if type(epoch) is str and epoch == preparation.monotonic_epoch_identity_sha256 else None
                )
            except Exception:
                raise RuntimeError(_ADMIN_CLOCK_INVALID) from None
            if type(now) is not int or not readback.sample2_monotonic_ns <= now < preparation.expires_monotonic_ns:
                raise RuntimeError(_ADMIN_CLOCK_INVALID)
            # 可信时钟调用返回后再复核实际标记，避免把此前的 ACTIVE 当成现时状态。
            self._physical()
            return self._outer, publication


_ObservedStatus: TypeAlias = Literal["UNOBSERVED", "RETURNED_VALID", "RETURNED_INVALID", "RAISED"]


class _BeginClockObservation:
    """只记录一次原BEGIN实际读取，透明转发同一bound clock。"""

    def __init__(self, clock: HostStoreQuiescenceMonotonicClockV1) -> None:
        """绑定同一clock，不预读。

        Args:
            clock: 原真实显式时钟。
        Returns:
            无。
        Raises:
            无。
        """
        self._clock = clock
        self.epoch_status: _ObservedStatus = "UNOBSERVED"
        self.now_status: _ObservedStatus = "UNOBSERVED"
        self.epoch: str | None = None
        self.now: int | None = None

    def monotonic_epoch_identity_sha256(self) -> str:
        """仅转发原epoch读并记录本次合法事实。

        Args:
            无。
        Returns:
            原值，不修正无效结果。
        Raises:
            BaseException: 原读取异常原样传播。
        """
        previous = self.epoch_status
        try:
            value = self._clock.monotonic_epoch_identity_sha256()
        except BaseException:
            self.epoch_status = "RAISED"
            raise
        if previous == "UNOBSERVED" and type(value) is str and _HASH.fullmatch(value) is not None:
            self.epoch_status, self.epoch = "RETURNED_VALID", value
        else:
            self.epoch_status, self.epoch = "RETURNED_INVALID", None
        return value

    def now_monotonic_ns(self) -> int:
        """仅转发原now读并记录本次合法事实。

        Args:
            无。
        Returns:
            原值，不改变P0检查顺序。
        Raises:
            BaseException: 原读取异常。
        """
        previous = self.now_status
        try:
            value = self._clock.now_monotonic_ns()
        except BaseException:
            self.now_status = "RAISED"
            raise
        if previous == "UNOBSERVED" and type(value) is int and 0 <= value <= _INT64_MAX:
            self.now_status, self.now = "RETURNED_VALID", value
        else:
            self.now_status, self.now = "RETURNED_INVALID", None
        return value

    def wait_until_monotonic_ns(
        self, *, target_monotonic_ns: int, cancellation: HostStoreQuiescenceCancellationV1
    ) -> None:
        """若原P0调用则透明转发；冻结BEGIN不会调用此方法。

        Args:
            target_monotonic_ns: 原等待目标。
            cancellation: 原取消令牌。
        Returns:
            原等待返回值。
        Raises:
            BaseException: 原等待异常。
        """
        return self._clock.wait_until_monotonic_ns(target_monotonic_ns=target_monotonic_ns, cancellation=cancellation)


def _initial_reason(
    observation: _BeginClockObservation,
    saved_epoch: str,
    request: HostStoreLegacyWriterQuiescenceRequestV1,
    error: HostStoreQuiescenceError,
) -> _Reason | None:
    """只按同次事实解释两个已冻结歧义INITIAL诊断。

    Args:
        observation: 原BEGIN实际读。
        saved_epoch: durable PREPARED代。
        request: durable请求。
        error: 原public BEGIN错误。
    Returns:
        有事实依据的终态原因或保留原失败。
    Raises:
        无。
    """
    if (
        observation.epoch_status != "RETURNED_VALID"
        or observation.now_status != "RETURNED_VALID"
        or observation.now is None
    ):
        return None
    pair = (error.code, error.detail_code)
    deadline = pair == ("HOST_STORE_QUIESCENCE_TIMEOUT", "DEADLINE_BEFORE_START")
    rollback = pair == ("HOST_STORE_QUIESCENCE_CLOCK_INVALID", "CLOCK_NEGATIVE_INITIAL")
    if (deadline or rollback) and observation.epoch != saved_epoch:
        return "MONOTONIC_EPOCH_DRIFT"
    if deadline and observation.epoch == saved_epoch and observation.now >= request.expires_monotonic_ns:
        return "REQUEST_EXPIRED"
    return None


def _later_reason(error: HostStoreQuiescenceError) -> _Reason | None:
    """精确匹配原P0具名later漂移/expiry，不检查异常文本。

    Args:
        error: 原public step产生的固定错误。
    Returns:
        闭集terminal理由或保留原错误。
    Raises:
        无。
    """
    if error.code == "HOST_STORE_QUIESCENCE_MONOTONIC_EPOCH_INVALID" and error.detail_code in (
        "MONOTONIC_EPOCH_IDENTITY_DRIFT_POST_PROVIDER1",
        "MONOTONIC_EPOCH_IDENTITY_DRIFT_BEFORE_RESUME_WAIT",
        "MONOTONIC_EPOCH_IDENTITY_DRIFT_POST_WAIT",
        "MONOTONIC_EPOCH_IDENTITY_DRIFT_POST_PROVIDER2",
    ):
        return "MONOTONIC_EPOCH_DRIFT"
    if error.code == "HOST_STORE_QUIESCENCE_TIMEOUT" and error.detail_code in (
        "PROVIDER1_RETURN_AT_OR_AFTER_EXPIRY",
        "RESUME_AT_OR_AFTER_EXPIRY",
        "WAIT_RETURN_AT_OR_AFTER_EXPIRY",
        "PROVIDER2_RETURN_AT_OR_AFTER_EXPIRY",
    ):
        return "REQUEST_EXPIRED"
    return None


def _terminal_failure(
    owner: HostStoreQuiescenceEvidenceOwnerV2, state: HostStoreQuiescenceEvidenceStateV2, reason: _Reason
) -> HostStoreQuiescenceEvidenceStateV2:
    """重新确认相同实际前驱后归责，不用未发表结果当前驱。

    Args:
        owner: 原实际所有者。
        state: 失败前durable前驱。
        reason: 已证实理由。
    Returns:
        完整durable终态。
    Raises:
        HostStoreQuiescenceEvidenceErrorV2: 前驱竞态或持久错误。
    """
    latest = owner.read_quiescence_evidence_state_v2(attempt_key_sha256=state.attempt_key.attempt_key_sha256)
    if _head(latest) != _head(state) or state.binding is None:
        raise _recovery("PREDECESSOR_HASH_MISMATCH")
    name, digest = _head(state)
    owner.terminalize_quiescence_evidence_v2(
        binding_sha256=state.binding.binding_sha256, reason=reason, expected_state=name, expected_state_sha256=digest
    )
    return owner.read_quiescence_evidence_state_v2(attempt_key_sha256=state.attempt_key.attempt_key_sha256)


def run_host_store_quiescence_evidence_v2(
    *,
    owner: HostStoreQuiescenceEvidenceOwnerV2,
    snapshot_provider: OfficialLauncherRegistrySnapshotProviderV1,
    monotonic_clock: HostStoreQuiescenceMonotonicClockV1,
    cancellation: HostStoreQuiescenceCancellationV1,
) -> HostStoreQuiescenceEvidenceStateV2:
    """从durable边界运行真实P0四段，已发表样本不重做。

    Args:
        owner: 已绑定真实L0的所有者。
        snapshot_provider: 原显式registry能力。
        monotonic_clock: 原显式时钟。
        cancellation: 原取消能力。
    Returns:
        最终或归责终态的完整durable图。
    Raises:
        HostStoreQuiescenceError: 非可归责映射的原P0失败。
        HostStoreQuiescenceEvidenceErrorV2: 图、前驱或持久错误。
        HostStoreCutoverOuterErrorV2: 原租约/物理绑定失败。
    """
    key = build_quiescence_attempt_key_v2(
        scope_sha256=owner._scope.scope_sha256, outer_attempt_id=owner._outer.request.outer_attempt_id
    )
    allocation = owner.allocate_quiescence_epoch_v2(
        attempt_key_bytes=encode_host_store_quiescence_evidence_record_v2(key)
    )
    request = owner._request(allocation)
    state = owner.read_quiescence_evidence_state_v2(attempt_key_sha256=key.attempt_key_sha256)
    if state.binding is None:
        owner.bind_quiescence_request_v2(
            allocation_sha256=allocation.allocation_sha256,
            canonical_request_bytes=encode_host_store_legacy_writer_quiescence_request_v1(request),
        )
        state = owner.read_quiescence_evidence_state_v2(attempt_key_sha256=key.attempt_key_sha256)
    while state.state not in ("ATTESTATION_PUBLISHED", "TERMINAL"):
        binding = state.binding
        if binding is None:
            raise _recovery("STATE_ORDER_INVALID")
        if state.state in ("REQUEST_BOUND", "BEGIN_PUBLISHED", "SAMPLE1_PUBLISHED"):
            name, digest = _head(state)
            state = owner._admit_quiescence_observation_v2(
                attempt_key_sha256=key.attempt_key_sha256,
                expected_state=_observation_state(name),
                expected_state_sha256=digest,
            )
        if state.state == "REQUEST_BOUND":
            observation = _BeginClockObservation(monotonic_clock)
            try:
                begin = begin_host_store_legacy_writer_quiescence_v1(
                    request=request, monotonic_clock=observation, cancellation=cancellation
                )
            except HostStoreQuiescenceError as error:
                reason = _initial_reason(
                    observation, owner._outer.preparation.monotonic_epoch_identity_sha256, request, error
                )
                if reason is None:
                    raise
                return _terminal_failure(owner, state, reason)
            if begin.monotonic_epoch_identity_sha256 != owner._outer.preparation.monotonic_epoch_identity_sha256:
                return _terminal_failure(owner, state, "MONOTONIC_EPOCH_DRIFT")
            owner.publish_quiescence_begin_v2(
                binding_sha256=binding.binding_sha256,
                begin_bytes=encode_host_store_legacy_writer_quiescence_begin_v1(begin),
            )
        elif state.state == "BEGIN_PUBLISHED":
            if state.begin is None:
                raise _recovery("STATE_ORDER_INVALID")
            try:
                first = capture_host_store_legacy_writer_quiescence_sample1_v1(
                    request=request,
                    begin=decode_host_store_legacy_writer_quiescence_begin_v1(state.begin.begin_bytes),
                    registry_provider=snapshot_provider,
                    monotonic_clock=monotonic_clock,
                    cancellation=cancellation,
                )
            except HostStoreQuiescenceError as error:
                reason = _later_reason(error)
                if reason is None:
                    raise
                return _terminal_failure(owner, state, reason)
            owner.publish_quiescence_continuation_v2(
                binding_sha256=binding.binding_sha256,
                sample_ordinal=1,
                continuation_bytes=encode_host_store_legacy_writer_quiescence_sample1_continuation_v1(first),
            )
        elif state.state == "SAMPLE1_PUBLISHED":
            if state.sample1 is None:
                raise _recovery("STATE_ORDER_INVALID")
            try:
                second = resume_host_store_legacy_writer_quiescence_sample2_v1(
                    request=request,
                    sample1=decode_host_store_legacy_writer_quiescence_sample1_continuation_v1(
                        state.sample1.continuation_bytes
                    ),
                    registry_provider=snapshot_provider,
                    monotonic_clock=monotonic_clock,
                    cancellation=cancellation,
                )
            except HostStoreQuiescenceError as error:
                reason = _later_reason(error)
                if reason is None:
                    raise
                return _terminal_failure(owner, state, reason)
            owner.publish_quiescence_continuation_v2(
                binding_sha256=binding.binding_sha256,
                sample_ordinal=2,
                continuation_bytes=encode_host_store_legacy_writer_quiescence_sample2_continuation_v1(second),
            )
        else:
            if state.sample1 is None or state.sample2 is None:
                raise _recovery("STATE_ORDER_INVALID")
            final = finalize_host_store_legacy_writer_quiescence_v1(
                request=request,
                sample1=decode_host_store_legacy_writer_quiescence_sample1_continuation_v1(
                    state.sample1.continuation_bytes
                ),
                sample2=decode_host_store_legacy_writer_quiescence_sample2_continuation_v1(
                    state.sample2.continuation_bytes
                ),
            )
            owner.publish_quiescence_attestation_v2(
                binding_sha256=binding.binding_sha256,
                readback_bytes=encode_host_store_legacy_writer_quiescence_v1(final),
            )
        state = owner.read_quiescence_evidence_state_v2(attempt_key_sha256=key.attempt_key_sha256)
    return state


def _observation_state(value: str) -> _ObservationState:
    """核观测前驱闭集，不以cast绕过状态类型。

    Args:
        value: 实际已选状态。
    Returns:
        可进入真实外部阶段的状态。
    Raises:
        HostStoreQuiescenceEvidenceErrorV2: 非观测状态。
    """
    if value == "REQUEST_BOUND":
        return "REQUEST_BOUND"
    if value == "BEGIN_PUBLISHED":
        return "BEGIN_PUBLISHED"
    if value == "SAMPLE1_PUBLISHED":
        return "SAMPLE1_PUBLISHED"
    raise _recovery("STATE_ORDER_INVALID")
