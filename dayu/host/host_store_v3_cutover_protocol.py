"""L0 外层切换意图的规范字节、固定元数据存储和受约束恢复；不执行业务切换。"""

from __future__ import annotations

import fcntl
import hashlib
import os
import re
import sqlite3
import stat
import struct
import sys
import time
import unicodedata
from contextlib import AbstractContextManager, contextmanager
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, NoReturn, TypeAlias, TypeVar

from dayu.contracts.agent_canonical_json import (
    CanonicalArray,
    CanonicalInteger,
    CanonicalRecord,
    CanonicalValue,
    encode_canonical_json,
    parse_canonical_json,
    require_bounded_integer,
    require_record_keys,
)
from dayu.contracts.official_launcher_evidence import (
    OfficialLauncherEvidenceError,
    OfficialLauncherRegistrySnapshotV1,
    decode_official_launcher_registry_snapshot_v1,
    encode_official_launcher_registry_snapshot_v1,
)
from dayu.host.host_store_v3_quiescence import (
    HOST_STORE_FILESYSTEM_LIMITS_V1,
    HostStoreMaintenanceScopeV1,
    HostStorePrivateCreationUmaskAuthorityV1,
    build_host_store_maintenance_marker_v1,
    encode_host_store_maintenance_marker_v1,
    resolve_host_store_maintenance_scope,
    build_host_store_legacy_writer_quiescence_request_v1,
    encode_host_store_legacy_writer_quiescence_request_v1,
    HostStoreLegacyWriterQuiescenceBeginV1,
    HostStoreLegacyWriterQuiescenceSample1ContinuationV1,
    HostStoreLegacyWriterQuiescenceSample2ContinuationV1,
    decode_host_store_legacy_writer_quiescence_request_v1,
    decode_host_store_legacy_writer_quiescence_begin_v1,
    decode_host_store_legacy_writer_quiescence_sample1_continuation_v1,
    decode_host_store_legacy_writer_quiescence_sample2_continuation_v1,
    finalize_host_store_legacy_writer_quiescence_v1,
    encode_host_store_legacy_writer_quiescence_v1,
)
from dayu.host.host_store_v3_quiescence_evidence import (
    HostStoreQuiescenceAttemptKeyV2,
    HostStoreQuiescenceEpochAllocationV2,
    HostStoreQuiescenceTerminalV2,
    HostStoreQuiescenceRequestBindingV2,
    HostStoreQuiescenceEvidenceRecordV2,
    HostStoreQuiescenceBeginPublicationV2,
    HostStoreQuiescenceSamplePublicationV2,
    HostStoreQuiescenceAttestationPublicationV2,
    decode_host_store_quiescence_evidence_record_v2,
)

_OS: TypeAlias = Literal["MACOS", "LINUX"]
_AbortState: TypeAlias = Literal["OUTER_CREATED", "PREPARED", "EPOCH_ALLOCATED", "TERMINAL"]
_Reason: TypeAlias = Literal["OPERATOR_ABORT", "REQUEST_EXPIRED", "MONOTONIC_EPOCH_DRIFT"]
_Code: TypeAlias = Literal[
    "OUTER_CODEC_INVALID", "OUTER_BINDING_INVALID", "OUTER_CREATE_CONFLICT", "OUTER_DURABILITY_UNPROVEN"
]
_Detail: TypeAlias = Literal[
    "SCHEMA_INVALID",
    "CANONICAL_INVALID",
    "FIELD_INVALID",
    "HASH_MISMATCH",
    "CONTEXT_MISMATCH",
    "ROOT_INVALID",
    "SCOPE_INVALID",
    "TARGET_IDENTITY_INVALID",
    "HANDLE_INVALID",
    "PID_INVALID",
    "LEASE_BUSY",
    "FORMAT_INVALID",
    "PREPARATION_REQUIRED",
    "CLOSED_ATTEMPT",
    "MONOTONIC_EPOCH_MISMATCH",
    "REQUEST_BYTES_CONFLICT",
    "PREPARATION_BYTES_CONFLICT",
    "ABORT_BYTES_CONFLICT",
    "UNFINISHED_SCOPE_ATTEMPT",
    "EXPECTED_PREDECESSOR_MISMATCH",
    "COMMIT_UNKNOWN",
    "NAMESPACE_SYNC_FAILED",
    "EXACT_READBACK_FAILED",
    "CLOSE_FAILED",
]
_PAIRS: dict[_Code, frozenset[_Detail]] = {
    "OUTER_CODEC_INVALID": frozenset(
        ("SCHEMA_INVALID", "CANONICAL_INVALID", "FIELD_INVALID", "HASH_MISMATCH", "CONTEXT_MISMATCH")
    ),
    "OUTER_BINDING_INVALID": frozenset(
        (
            "ROOT_INVALID",
            "SCOPE_INVALID",
            "TARGET_IDENTITY_INVALID",
            "HANDLE_INVALID",
            "PID_INVALID",
            "LEASE_BUSY",
            "FORMAT_INVALID",
            "PREPARATION_REQUIRED",
            "CLOSED_ATTEMPT",
            "MONOTONIC_EPOCH_MISMATCH",
        )
    ),
    "OUTER_CREATE_CONFLICT": frozenset(
        (
            "REQUEST_BYTES_CONFLICT",
            "PREPARATION_BYTES_CONFLICT",
            "ABORT_BYTES_CONFLICT",
            "UNFINISHED_SCOPE_ATTEMPT",
            "EXPECTED_PREDECESSOR_MISMATCH",
        )
    ),
    "OUTER_DURABILITY_UNPROVEN": frozenset(
        ("COMMIT_UNKNOWN", "NAMESPACE_SYNC_FAILED", "EXACT_READBACK_FAILED", "CLOSE_FAILED")
    ),
}
_MAX = (1 << 63) - 1
_HASH = re.compile(r"[0-9a-f]{64}\Z", re.ASCII)
_U32 = struct.Struct(">I")
_COPY_CHUNK = 65536
_SETUP_NS = 30_000_000_000
_CLEANUP_NS = 2_000_000_000
_MAIN = "evidence.sqlite3"
_AUX = (_MAIN + "-wal", _MAIN + "-shm")
_CONTROL_COMPONENTS = (".dayu", "host-store-v3", "quiescence-evidence-v2")
# 关闭结果不确定是本parent的致命状态，不允许另建同形owner绕过退出义务。
_UNCERTAIN_PIDS: set[int] = set()
_LiteralT = TypeVar("_LiteralT", bound=str)


class HostStoreCutoverOuterErrorV2(RuntimeError):
    """只公开闭集错误对，不把路径、nonce或原异常文本塞入错误记录。"""

    _code: _Code
    _detail: _Detail

    def __init__(self, code: _Code, *, detail_code: _Detail) -> None:
        """核合法code/detail；返回无，非法错误对抛ValueError。

        Args:
            code: 有限错误组。
            detail_code: 该错误组允许的只读诊断。
        Returns:
            无。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        if (
            type(code) is not str
            or type(detail_code) is not str
            or code not in _PAIRS
            or detail_code not in _PAIRS[code]
        ):
            raise ValueError("INVALID_OUTER_ERROR_PAIR")
        self._code = code
        self._detail = detail_code
        super().__init__(f"{code}:{detail_code}")

    @property
    def code(self) -> _Code:
        """返回只读错误组；无参数，无异常。

        Args:
            无。
        Returns:
            本函数概览所述的 _Code 结果。
        Raises:
            无；调用方已提供本函数签名要求的内部输入。
        """
        return self._code

    @property
    def detail_code(self) -> _Detail:
        """返回只读诊断；无参数，无异常。

        Args:
            无。
        Returns:
            本函数概览所述的 _Detail 结果。
        Raises:
            无；调用方已提供本函数签名要求的内部输入。
        """
        return self._detail


def _error(code: _Code, detail: _Detail) -> HostStoreCutoverOuterErrorV2:
    """从固定错误对构造业务异常；参数明确，非法对抛ValueError。

    Args:
        code: 有限错误组。
        detail: 该错误组允许的诊断。
    Returns:
        本函数概览所述的 HostStoreCutoverOuterErrorV2 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    return HostStoreCutoverOuterErrorV2(code, detail_code=detail)


def _hash(value: str) -> str:
    """核lowerhex64；返回原值，非法字段抛固定codec错误。

    Args:
        value: 待核验或编码的明确类型字段。
    Returns:
        本函数概览所述的 str 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    if type(value) is not str or _HASH.fullmatch(value) is None:
        raise _error("OUTER_CODEC_INVALID", "FIELD_INVALID")
    return value


def _integer(value: int) -> CanonicalInteger:
    """核非bool int64；返回typed整数，非法字段抛codec错误。

    Args:
        value: 待核验或编码的明确类型字段。
    Returns:
        本函数概览所述的 CanonicalInteger 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    if type(value) is not int or not 0 <= value <= _MAX:
        raise _error("OUTER_CODEC_INVALID", "FIELD_INVALID")
    return CanonicalInteger(str(value))


def _bytes(value: bytes, length: int) -> str:
    """核固定bytes长度；返回lowerhex，非法字段抛codec错误。

    Args:
        value: 待核验或编码的明确类型字段。
        length: 签名明确列出的length字段；语义见本函数概览。
    Returns:
        本函数概览所述的 str 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    if type(value) is not bytes or len(value) != length:
        raise _error("OUTER_CODEC_INVALID", "FIELD_INVALID")
    return value.hex()


def _path(value: Path) -> str:
    """核绝对NFC路径词法；不访问FS，非法字段抛codec错误。

    Args:
        value: 待核验或编码的明确类型字段。
    Returns:
        本函数概览所述的 str 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    if not isinstance(value, Path):
        raise _error("OUTER_CODEC_INVALID", "FIELD_INVALID")
    raw = str(value)
    try:
        raw.encode("utf-8", errors="strict")
    except UnicodeError:
        raise _error("OUTER_CODEC_INVALID", "FIELD_INVALID") from None
    if (
        not raw.startswith("/")
        or raw.startswith("//")
        or unicodedata.normalize("NFC", raw) != raw
        or "\\" in raw
        or any(unicodedata.category(c) == "Cc" for c in raw)
        or (raw != "/" and any(p in ("", ".", "..") for p in raw[1:].split("/")))
    ):
        raise _error("OUTER_CODEC_INVALID", "FIELD_INVALID")
    return raw


def _literal(value: CanonicalValue, expected: _LiteralT) -> _LiteralT:
    """核精确字面值；返回typed literal，错误抛codec错误。

    Args:
        value: 待核验或编码的明确类型字段。
        expected: 签名明确列出的expected字段；语义见本函数概览。
    Returns:
        本函数概览所述的 _LiteralT 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    if type(value) is not str or value != expected:
        raise _error("OUTER_CODEC_INVALID", "SCHEMA_INVALID")
    return expected


def _node(entries: tuple[tuple[str, CanonicalValue], ...]) -> CanonicalRecord:
    """排序构造closed typed AST；坏节点由canonical owner拒绝。

    Args:
        entries: 签名明确列出的entries字段；语义见本函数概览。
    Returns:
        本函数概览所述的 CanonicalRecord 结果。
    Raises:
        无；调用方已提供本函数签名要求的内部输入。
    """
    return CanonicalRecord(tuple(sorted(entries)))


def _json(node: CanonicalValue) -> bytes:
    """由完整AST推导编码余量，不添加payload cap；坏AST抛ValueError。

    Args:
        node: 规范JSON typed AST节点。
    Returns:
        本函数概览所述的 bytes 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    pending = [node]
    bound = 0
    while pending:
        value = pending.pop()
        if type(value) is str:
            bound += 2 + 6 * len(value.encode("utf-8"))
        elif type(value) is CanonicalInteger:
            bound += len(value.lexeme)
        elif type(value) is CanonicalRecord:
            bound += 2 + 2 * len(value.entries)
            for key, item in value.entries:
                bound += 2 + 6 * len(key.encode("utf-8"))
                pending.append(item)
        elif type(value) is CanonicalArray:
            bound += 2 + len(value.items)
            pending.extend(value.items)
        else:
            bound += 5
    return encode_canonical_json(node, max_bytes=max(bound, 1))


def _digest(domain: str, body: CanonicalRecord) -> str:
    """按domain/NUL/u32len/body计算selfhash；过大framing抛codec错误。

    Args:
        domain: 固定ASCII域分离标签。
        body: 不包含自身摘要的完整typed字段。
    Returns:
        本函数概览所述的 str 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    raw = _json(body)
    if len(raw) > 0xFFFFFFFF:
        raise _error("OUTER_CODEC_INVALID", "FIELD_INVALID")
    return hashlib.sha256(domain.encode("ascii") + b"\0" + _U32.pack(len(raw)) + raw).hexdigest()


def _decoded_string(value: CanonicalValue) -> str:
    """要求strict str节点；返回原串，错type抛codec错误。

    Args:
        value: 待核验或编码的明确类型字段。
    Returns:
        本函数概览所述的 str 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    if type(value) is not str:
        raise _error("OUTER_CODEC_INVALID", "FIELD_INVALID")
    return value


def _decoded_bytes(value: CanonicalValue, length: int) -> bytes:
    """读精确lowerhex bytes；错误抛codec错误，不截断。

    Args:
        value: 待核验或编码的明确类型字段。
        length: 签名明确列出的length字段；语义见本函数概览。
    Returns:
        本函数概览所述的 bytes 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    raw = _decoded_string(value)
    if len(raw) != length * 2 or re.fullmatch("[0-9a-f]+", raw) is None:
        raise _error("OUTER_CODEC_INVALID", "FIELD_INVALID")
    return bytes.fromhex(raw)


def _decoded_int(value: CanonicalValue) -> int:
    """经公共AST核int64；返回离散整数，非法抛ValueError。

    Args:
        value: 待核验或编码的明确类型字段。
    Returns:
        本函数概览所述的 int 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    return require_bounded_integer(value, minimum=0, maximum=_MAX)


def _decode_os(value: CanonicalValue) -> _OS:
    """核OS闭集；返回literal，未知抛codec错误。

    Args:
        value: 待核验或编码的明确类型字段。
    Returns:
        本函数概览所述的 _OS 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    if value == "MACOS":
        return _literal(value, "MACOS")
    return _literal(value, "LINUX")


def _decode_state(value: CanonicalValue) -> _AbortState:
    """核audit前驱闭集；返回literal，未知抛codec错误。

    Args:
        value: 待核验或编码的明确类型字段。
    Returns:
        本函数概览所述的 _AbortState 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    if value == "OUTER_CREATED":
        return _literal(value, "OUTER_CREATED")
    if value == "PREPARED":
        return _literal(value, "PREPARED")
    if value == "EPOCH_ALLOCATED":
        return _literal(value, "EPOCH_ALLOCATED")
    return _literal(value, "TERMINAL")


def _decode_reason(value: CanonicalValue) -> _Reason:
    """核audit理由闭集；返回literal，未知抛codec错误。

    Args:
        value: 待核验或编码的明确类型字段。
    Returns:
        本函数概览所述的 _Reason 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    if value == "OPERATOR_ABORT":
        return _literal(value, "OPERATOR_ABORT")
    if value == "REQUEST_EXPIRED":
        return _literal(value, "REQUEST_EXPIRED")
    return _literal(value, "MONOTONIC_EPOCH_DRIFT")


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreCutoverTargetV2:
    """严格且不可变的外层输入字段，不含环境或运行能力。"""

    os_family: _OS
    workspace_root: Path
    workspace_identity_sha256: str
    db_path: Path
    database_identity_sha256: str
    parent_path: Path
    parent_identity_sha256: str
    scope_sha256: str

    def __post_init__(self) -> None:
        """核字段类型和纯词法；无返回，非法抛codec错误。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        _target_node(self)


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreCutoverAcceptedInputsV2:
    """严格且不可变的外层输入字段，不含环境或运行能力。"""

    p0_accepted_implementation_sha256: str
    f0_core_accepted_implementation_sha256: str
    f0_deployment_accepted_implementation_sha256: str
    f0_deployment_install_receipt_sha256: str
    static_schema_identity_sha256: str
    static_handler_identity_sha256: str
    static_deployment_identity_sha256: str

    def __post_init__(self) -> None:
        """核字段类型和纯词法；无返回，非法抛codec错误。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        _accepted_node(self)


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreCutoverOuterRequestV2:
    """规范外层record，constructor与编解码共享同一严格语义。"""

    schema_name: Literal["HOST_STORE_CUTOVER_OUTER_REQUEST_V2"]
    schema_version: Literal[2]
    outer_attempt_id: bytes
    target: HostStoreCutoverTargetV2
    accepted: HostStoreCutoverAcceptedInputsV2
    nonce: bytes
    marker_created_at_utc_us: int
    marker_expires_at_utc_us: int
    outer_request_sha256: str

    def __post_init__(self) -> None:
        """核schema、完整字段与selfhash；无返回，非法抛codec错误。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        _validate_request(self)


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreCutoverOuterPreparationV2:
    """规范外层record，constructor与编解码共享同一严格语义。"""

    schema_name: Literal["HOST_STORE_CUTOVER_OUTER_PREPARATION_V2"]
    schema_version: Literal[2]
    outer_attempt_id: bytes
    outer_request_sha256: str
    marker_sha256: str
    official_launcher_registry: OfficialLauncherRegistrySnapshotV1
    issued_at_utc_us: int
    expires_at_utc_us: int
    issued_monotonic_ns: int
    expires_monotonic_ns: int
    monotonic_epoch_identity_sha256: str
    preparation_sha256: str

    def __post_init__(self) -> None:
        """核schema、完整字段与selfhash；无返回，非法抛codec错误。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        _validate_preparation(self)


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreCutoverOuterAbortV2:
    """规范外层record，constructor与编解码共享同一严格语义。"""

    schema_name: Literal["HOST_STORE_CUTOVER_OUTER_ABORT_V2"]
    schema_version: Literal[2]
    outer_attempt_id: bytes
    outer_request_sha256: str
    scope_sha256: str
    expected_state: _AbortState
    expected_state_sha256: str
    reason: _Reason
    abort_sha256: str

    def __post_init__(self) -> None:
        """核schema、完整字段与selfhash；无返回，非法抛codec错误。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        _validate_abort(self)


HostStoreCutoverOuterRecordV2: TypeAlias = (
    HostStoreCutoverOuterRequestV2 | HostStoreCutoverOuterPreparationV2 | HostStoreCutoverOuterAbortV2
)


def _target_node(value: HostStoreCutoverTargetV2) -> CanonicalRecord:
    """核纯字段并生成typed AST；非法抛codec错误。

    Args:
        value: 待核验或编码的明确类型字段。
    Returns:
        本函数概览所述的 CanonicalRecord 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    if type(value) is not HostStoreCutoverTargetV2:
        raise _error("OUTER_CODEC_INVALID", "FIELD_INVALID")
    for path in (value.workspace_root, value.db_path, value.parent_path):
        _path(path)
    if value.db_path != value.workspace_root / ".dayu/host/dayu_host.db" or value.parent_path != value.db_path.parent:
        raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
    return _node(
        (
            ("os_family", _decode_os(value.os_family)),
            ("workspace_root", _path(value.workspace_root)),
            ("workspace_identity_sha256", _hash(value.workspace_identity_sha256)),
            ("db_path", _path(value.db_path)),
            ("database_identity_sha256", _hash(value.database_identity_sha256)),
            ("parent_path", _path(value.parent_path)),
            ("parent_identity_sha256", _hash(value.parent_identity_sha256)),
            ("scope_sha256", _hash(value.scope_sha256)),
        )
    )


def _decode_target(node: CanonicalValue) -> HostStoreCutoverTargetV2:
    """读取精确嵌套keys；返回typed DTO，坏字段抛codec错误。

    Args:
        node: 规范JSON typed AST节点。
    Returns:
        本函数概览所述的 HostStoreCutoverTargetV2 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    values = dict(
        require_record_keys(
            node,
            (
                "database_identity_sha256",
                "db_path",
                "os_family",
                "parent_identity_sha256",
                "parent_path",
                "scope_sha256",
                "workspace_identity_sha256",
                "workspace_root",
            ),
        ).entries
    )
    return HostStoreCutoverTargetV2(
        os_family=_decode_os(values["os_family"]),
        workspace_root=Path(_decoded_string(values["workspace_root"])),
        workspace_identity_sha256=_hash(_decoded_string(values["workspace_identity_sha256"])),
        db_path=Path(_decoded_string(values["db_path"])),
        database_identity_sha256=_hash(_decoded_string(values["database_identity_sha256"])),
        parent_path=Path(_decoded_string(values["parent_path"])),
        parent_identity_sha256=_hash(_decoded_string(values["parent_identity_sha256"])),
        scope_sha256=_hash(_decoded_string(values["scope_sha256"])),
    )


def _accepted_node(value: HostStoreCutoverAcceptedInputsV2) -> CanonicalRecord:
    """核纯字段并生成typed AST；非法抛codec错误。

    Args:
        value: 待核验或编码的明确类型字段。
    Returns:
        本函数概览所述的 CanonicalRecord 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    if type(value) is not HostStoreCutoverAcceptedInputsV2:
        raise _error("OUTER_CODEC_INVALID", "FIELD_INVALID")
    return _node(
        (
            ("p0_accepted_implementation_sha256", _hash(value.p0_accepted_implementation_sha256)),
            ("f0_core_accepted_implementation_sha256", _hash(value.f0_core_accepted_implementation_sha256)),
            ("f0_deployment_accepted_implementation_sha256", _hash(value.f0_deployment_accepted_implementation_sha256)),
            ("f0_deployment_install_receipt_sha256", _hash(value.f0_deployment_install_receipt_sha256)),
            ("static_schema_identity_sha256", _hash(value.static_schema_identity_sha256)),
            ("static_handler_identity_sha256", _hash(value.static_handler_identity_sha256)),
            ("static_deployment_identity_sha256", _hash(value.static_deployment_identity_sha256)),
        )
    )


def _decode_accepted(node: CanonicalValue) -> HostStoreCutoverAcceptedInputsV2:
    """读取精确嵌套keys；返回typed DTO，坏字段抛codec错误。

    Args:
        node: 规范JSON typed AST节点。
    Returns:
        本函数概览所述的 HostStoreCutoverAcceptedInputsV2 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    values = dict(
        require_record_keys(
            node,
            (
                "f0_core_accepted_implementation_sha256",
                "f0_deployment_accepted_implementation_sha256",
                "f0_deployment_install_receipt_sha256",
                "p0_accepted_implementation_sha256",
                "static_deployment_identity_sha256",
                "static_handler_identity_sha256",
                "static_schema_identity_sha256",
            ),
        ).entries
    )
    return HostStoreCutoverAcceptedInputsV2(
        p0_accepted_implementation_sha256=_hash(_decoded_string(values["p0_accepted_implementation_sha256"])),
        f0_core_accepted_implementation_sha256=_hash(_decoded_string(values["f0_core_accepted_implementation_sha256"])),
        f0_deployment_accepted_implementation_sha256=_hash(
            _decoded_string(values["f0_deployment_accepted_implementation_sha256"])
        ),
        f0_deployment_install_receipt_sha256=_hash(_decoded_string(values["f0_deployment_install_receipt_sha256"])),
        static_schema_identity_sha256=_hash(_decoded_string(values["static_schema_identity_sha256"])),
        static_handler_identity_sha256=_hash(_decoded_string(values["static_handler_identity_sha256"])),
        static_deployment_identity_sha256=_hash(_decoded_string(values["static_deployment_identity_sha256"])),
    )


def _snapshot_node(value: OfficialLauncherRegistrySnapshotV1) -> CanonicalValue:
    """仅用neutral公开codec读取snapshot；返回AST，坏字段抛codec错误。

    Args:
        value: 待核验或编码的明确类型字段。
    Returns:
        本函数概览所述的 CanonicalValue 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    try:
        raw = encode_official_launcher_registry_snapshot_v1(value)
        return parse_canonical_json(raw, max_bytes=len(raw))
    except (OfficialLauncherEvidenceError, ValueError):
        raise _error("OUTER_CODEC_INVALID", "FIELD_INVALID") from None


def _decode_snapshot(node: CanonicalValue) -> OfficialLauncherRegistrySnapshotV1:
    """经neutral公开codec恢复snapshot；错字段抛原neutral错误。

    Args:
        node: 规范JSON typed AST节点。
    Returns:
        本函数概览所述的 OfficialLauncherRegistrySnapshotV1 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    try:
        return decode_official_launcher_registry_snapshot_v1(_json(node))
    except (OfficialLauncherEvidenceError, ValueError):
        raise _error("OUTER_CODEC_INVALID", "FIELD_INVALID") from None


def _request_body(
    *,
    outer_attempt_id: bytes,
    target: HostStoreCutoverTargetV2,
    accepted: HostStoreCutoverAcceptedInputsV2,
    nonce: bytes,
    marker_created_at_utc_us: int,
    marker_expires_at_utc_us: int,
) -> CanonicalRecord:
    """核完整record纯字段；返回排除selfhash的AST，非法抛codec错误。

    Args:
        outer_attempt_id: 签名明确列出的outer_attempt_id字段；语义见本函数概览。
        target: 签名明确列出的target字段；语义见本函数概览。
        accepted: 签名明确列出的accepted字段；语义见本函数概览。
        nonce: 签名明确列出的nonce字段；语义见本函数概览。
        marker_created_at_utc_us: 签名明确列出的marker_created_at_utc_us字段；语义见本函数概览。
        marker_expires_at_utc_us: 签名明确列出的marker_expires_at_utc_us字段；语义见本函数概览。
    Returns:
        本函数概览所述的 CanonicalRecord 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    _integer(marker_created_at_utc_us)
    _integer(marker_expires_at_utc_us)
    if marker_expires_at_utc_us <= marker_created_at_utc_us:
        raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
    return _node(
        (
            ("schema_name", "HOST_STORE_CUTOVER_OUTER_REQUEST_V2"),
            ("schema_version", CanonicalInteger("2")),
            ("outer_attempt_id", _bytes(outer_attempt_id, 16)),
            ("target", _target_node(target)),
            ("accepted", _accepted_node(accepted)),
            ("nonce", _bytes(nonce, 32)),
            ("marker_created_at_utc_us", _integer(marker_created_at_utc_us)),
            ("marker_expires_at_utc_us", _integer(marker_expires_at_utc_us)),
        )
    )


def _validate_request(record: HostStoreCutoverOuterRequestV2) -> CanonicalRecord:
    """核名义类型/schema/selfhash；返回body，错误抛codec错误。

    Args:
        record: 待核验的完整不可变记录。
    Returns:
        本函数概览所述的 CanonicalRecord 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    if type(record) is not HostStoreCutoverOuterRequestV2:
        raise _error("OUTER_CODEC_INVALID", "FIELD_INVALID")
    _literal(record.schema_name, "HOST_STORE_CUTOVER_OUTER_REQUEST_V2")
    if type(record.schema_version) is not int or record.schema_version != 2:
        raise _error("OUTER_CODEC_INVALID", "SCHEMA_INVALID")
    body = _request_body(
        outer_attempt_id=record.outer_attempt_id,
        target=record.target,
        accepted=record.accepted,
        nonce=record.nonce,
        marker_created_at_utc_us=record.marker_created_at_utc_us,
        marker_expires_at_utc_us=record.marker_expires_at_utc_us,
    )
    if _hash(record.outer_request_sha256) != _digest("DAYU_HOST_STORE_CUTOVER_OUTER_REQUEST_V2", body):
        raise _error("OUTER_CODEC_INVALID", "HASH_MISMATCH")
    return body


def build_host_store_cutover_outer_request_v2(
    *,
    outer_attempt_id: bytes,
    target: HostStoreCutoverTargetV2,
    accepted: HostStoreCutoverAcceptedInputsV2,
    nonce: bytes,
    marker_created_at_utc_us: int,
    marker_expires_at_utc_us: int,
) -> HostStoreCutoverOuterRequestV2:
    """从明确纯参数构造规范record。

    Args:
        参数逐项对应本record的非schema/version/selfhash字段。
    Returns:
        selfhash完整的不可变record。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、上下文或hash语义非法。
    """
    body = _request_body(
        outer_attempt_id=outer_attempt_id,
        target=target,
        accepted=accepted,
        nonce=nonce,
        marker_created_at_utc_us=marker_created_at_utc_us,
        marker_expires_at_utc_us=marker_expires_at_utc_us,
    )
    return HostStoreCutoverOuterRequestV2(
        schema_name="HOST_STORE_CUTOVER_OUTER_REQUEST_V2",
        schema_version=2,
        outer_attempt_id=outer_attempt_id,
        target=target,
        accepted=accepted,
        nonce=nonce,
        marker_created_at_utc_us=marker_created_at_utc_us,
        marker_expires_at_utc_us=marker_expires_at_utc_us,
        outer_request_sha256=_digest("DAYU_HOST_STORE_CUTOVER_OUTER_REQUEST_V2", body),
    )


def _preparation_body(
    *,
    outer_attempt_id: bytes,
    outer_request_sha256: str,
    marker_sha256: str,
    official_launcher_registry: OfficialLauncherRegistrySnapshotV1,
    issued_at_utc_us: int,
    expires_at_utc_us: int,
    issued_monotonic_ns: int,
    expires_monotonic_ns: int,
    monotonic_epoch_identity_sha256: str,
) -> CanonicalRecord:
    """核完整record纯字段；返回排除selfhash的AST，非法抛codec错误。

    Args:
        outer_attempt_id: 签名明确列出的outer_attempt_id字段；语义见本函数概览。
        outer_request_sha256: 签名明确列出的outer_request_sha256字段；语义见本函数概览。
        marker_sha256: 签名明确列出的marker_sha256字段；语义见本函数概览。
        official_launcher_registry: 签名明确列出的official_launcher_registry字段；语义见本函数概览。
        issued_at_utc_us: 签名明确列出的issued_at_utc_us字段；语义见本函数概览。
        expires_at_utc_us: 签名明确列出的expires_at_utc_us字段；语义见本函数概览。
        issued_monotonic_ns: 签名明确列出的issued_monotonic_ns字段；语义见本函数概览。
        expires_monotonic_ns: 签名明确列出的expires_monotonic_ns字段；语义见本函数概览。
        monotonic_epoch_identity_sha256: 签名明确列出的monotonic_epoch_identity_sha256字段；语义见本函数概览。
    Returns:
        本函数概览所述的 CanonicalRecord 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    for value in (issued_at_utc_us, expires_at_utc_us, issued_monotonic_ns, expires_monotonic_ns):
        _integer(value)
    remaining = expires_at_utc_us - issued_at_utc_us
    if not 1 <= remaining <= 300_000_000 or expires_monotonic_ns - issued_monotonic_ns != remaining * 1000:
        raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
    return _node(
        (
            ("schema_name", "HOST_STORE_CUTOVER_OUTER_PREPARATION_V2"),
            ("schema_version", CanonicalInteger("2")),
            ("outer_attempt_id", _bytes(outer_attempt_id, 16)),
            ("outer_request_sha256", _hash(outer_request_sha256)),
            ("marker_sha256", _hash(marker_sha256)),
            ("official_launcher_registry", _snapshot_node(official_launcher_registry)),
            ("issued_at_utc_us", _integer(issued_at_utc_us)),
            ("expires_at_utc_us", _integer(expires_at_utc_us)),
            ("issued_monotonic_ns", _integer(issued_monotonic_ns)),
            ("expires_monotonic_ns", _integer(expires_monotonic_ns)),
            ("monotonic_epoch_identity_sha256", _hash(monotonic_epoch_identity_sha256)),
        )
    )


def _validate_preparation(record: HostStoreCutoverOuterPreparationV2) -> CanonicalRecord:
    """核名义类型/schema/selfhash；返回body，错误抛codec错误。

    Args:
        record: 待核验的完整不可变记录。
    Returns:
        本函数概览所述的 CanonicalRecord 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    if type(record) is not HostStoreCutoverOuterPreparationV2:
        raise _error("OUTER_CODEC_INVALID", "FIELD_INVALID")
    _literal(record.schema_name, "HOST_STORE_CUTOVER_OUTER_PREPARATION_V2")
    if type(record.schema_version) is not int or record.schema_version != 2:
        raise _error("OUTER_CODEC_INVALID", "SCHEMA_INVALID")
    body = _preparation_body(
        outer_attempt_id=record.outer_attempt_id,
        outer_request_sha256=record.outer_request_sha256,
        marker_sha256=record.marker_sha256,
        official_launcher_registry=record.official_launcher_registry,
        issued_at_utc_us=record.issued_at_utc_us,
        expires_at_utc_us=record.expires_at_utc_us,
        issued_monotonic_ns=record.issued_monotonic_ns,
        expires_monotonic_ns=record.expires_monotonic_ns,
        monotonic_epoch_identity_sha256=record.monotonic_epoch_identity_sha256,
    )
    if _hash(record.preparation_sha256) != _digest("DAYU_HOST_STORE_CUTOVER_OUTER_PREPARATION_V2", body):
        raise _error("OUTER_CODEC_INVALID", "HASH_MISMATCH")
    return body


def build_host_store_cutover_outer_preparation_v2(
    *,
    outer_attempt_id: bytes,
    outer_request_sha256: str,
    marker_sha256: str,
    official_launcher_registry: OfficialLauncherRegistrySnapshotV1,
    issued_at_utc_us: int,
    expires_at_utc_us: int,
    issued_monotonic_ns: int,
    expires_monotonic_ns: int,
    monotonic_epoch_identity_sha256: str,
) -> HostStoreCutoverOuterPreparationV2:
    """从明确纯参数构造规范record。

    Args:
        参数逐项对应本record的非schema/version/selfhash字段。
    Returns:
        selfhash完整的不可变record。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、上下文或hash语义非法。
    """
    body = _preparation_body(
        outer_attempt_id=outer_attempt_id,
        outer_request_sha256=outer_request_sha256,
        marker_sha256=marker_sha256,
        official_launcher_registry=official_launcher_registry,
        issued_at_utc_us=issued_at_utc_us,
        expires_at_utc_us=expires_at_utc_us,
        issued_monotonic_ns=issued_monotonic_ns,
        expires_monotonic_ns=expires_monotonic_ns,
        monotonic_epoch_identity_sha256=monotonic_epoch_identity_sha256,
    )
    return HostStoreCutoverOuterPreparationV2(
        schema_name="HOST_STORE_CUTOVER_OUTER_PREPARATION_V2",
        schema_version=2,
        outer_attempt_id=outer_attempt_id,
        outer_request_sha256=outer_request_sha256,
        marker_sha256=marker_sha256,
        official_launcher_registry=official_launcher_registry,
        issued_at_utc_us=issued_at_utc_us,
        expires_at_utc_us=expires_at_utc_us,
        issued_monotonic_ns=issued_monotonic_ns,
        expires_monotonic_ns=expires_monotonic_ns,
        monotonic_epoch_identity_sha256=monotonic_epoch_identity_sha256,
        preparation_sha256=_digest("DAYU_HOST_STORE_CUTOVER_OUTER_PREPARATION_V2", body),
    )


def _abort_body(
    *,
    outer_attempt_id: bytes,
    outer_request_sha256: str,
    scope_sha256: str,
    expected_state: _AbortState,
    expected_state_sha256: str,
    reason: _Reason,
) -> CanonicalRecord:
    """核完整record纯字段；返回排除selfhash的AST，非法抛codec错误。

    Args:
        outer_attempt_id: 签名明确列出的outer_attempt_id字段；语义见本函数概览。
        outer_request_sha256: 签名明确列出的outer_request_sha256字段；语义见本函数概览。
        scope_sha256: 签名明确列出的scope_sha256字段；语义见本函数概览。
        expected_state: 签名明确列出的expected_state字段；语义见本函数概览。
        expected_state_sha256: 签名明确列出的expected_state_sha256字段；语义见本函数概览。
        reason: 签名明确列出的reason字段；语义见本函数概览。
    Returns:
        本函数概览所述的 CanonicalRecord 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    return _node(
        (
            ("schema_name", "HOST_STORE_CUTOVER_OUTER_ABORT_V2"),
            ("schema_version", CanonicalInteger("2")),
            ("outer_attempt_id", _bytes(outer_attempt_id, 16)),
            ("outer_request_sha256", _hash(outer_request_sha256)),
            ("scope_sha256", _hash(scope_sha256)),
            ("expected_state", _decode_state(expected_state)),
            ("expected_state_sha256", _hash(expected_state_sha256)),
            ("reason", _decode_reason(reason)),
        )
    )


def _validate_abort(record: HostStoreCutoverOuterAbortV2) -> CanonicalRecord:
    """核名义类型/schema/selfhash；返回body，错误抛codec错误。

    Args:
        record: 待核验的完整不可变记录。
    Returns:
        本函数概览所述的 CanonicalRecord 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    if type(record) is not HostStoreCutoverOuterAbortV2:
        raise _error("OUTER_CODEC_INVALID", "FIELD_INVALID")
    _literal(record.schema_name, "HOST_STORE_CUTOVER_OUTER_ABORT_V2")
    if type(record.schema_version) is not int or record.schema_version != 2:
        raise _error("OUTER_CODEC_INVALID", "SCHEMA_INVALID")
    body = _abort_body(
        outer_attempt_id=record.outer_attempt_id,
        outer_request_sha256=record.outer_request_sha256,
        scope_sha256=record.scope_sha256,
        expected_state=record.expected_state,
        expected_state_sha256=record.expected_state_sha256,
        reason=record.reason,
    )
    if _hash(record.abort_sha256) != _digest("DAYU_HOST_STORE_CUTOVER_OUTER_ABORT_V2", body):
        raise _error("OUTER_CODEC_INVALID", "HASH_MISMATCH")
    return body


def build_host_store_cutover_outer_abort_v2(
    *,
    outer_attempt_id: bytes,
    outer_request_sha256: str,
    scope_sha256: str,
    expected_state: _AbortState,
    expected_state_sha256: str,
    reason: _Reason,
) -> HostStoreCutoverOuterAbortV2:
    """从明确纯参数构造规范record。

    Args:
        参数逐项对应本record的非schema/version/selfhash字段。
    Returns:
        selfhash完整的不可变record。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、上下文或hash语义非法。
    """
    body = _abort_body(
        outer_attempt_id=outer_attempt_id,
        outer_request_sha256=outer_request_sha256,
        scope_sha256=scope_sha256,
        expected_state=expected_state,
        expected_state_sha256=expected_state_sha256,
        reason=reason,
    )
    return HostStoreCutoverOuterAbortV2(
        schema_name="HOST_STORE_CUTOVER_OUTER_ABORT_V2",
        schema_version=2,
        outer_attempt_id=outer_attempt_id,
        outer_request_sha256=outer_request_sha256,
        scope_sha256=scope_sha256,
        expected_state=expected_state,
        expected_state_sha256=expected_state_sha256,
        reason=reason,
        abort_sha256=_digest("DAYU_HOST_STORE_CUTOVER_OUTER_ABORT_V2", body),
    )


def encode_host_store_cutover_outer_record_v2(record: HostStoreCutoverOuterRecordV2) -> bytes:
    """编码严格完整record；输入非wire聚合/坏hash抛codec错误。

    Args:
        record: 待核验的完整不可变记录。
    Returns:
        本函数概览所述的 bytes 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    if type(record) is HostStoreCutoverOuterRequestV2:
        body = _validate_request(record)
        return _json(_node((*body.entries, ("outer_request_sha256", record.outer_request_sha256))))
    elif type(record) is HostStoreCutoverOuterPreparationV2:
        body = _validate_preparation(record)
        return _json(_node((*body.entries, ("preparation_sha256", record.preparation_sha256))))
    elif type(record) is HostStoreCutoverOuterAbortV2:
        body = _validate_abort(record)
        return _json(_node((*body.entries, ("abort_sha256", record.abort_sha256))))
    raise _error("OUTER_CODEC_INVALID", "FIELD_INVALID")


def decode_host_store_cutover_outer_record_v2(payload: bytes) -> HostStoreCutoverOuterRecordV2:
    """解码严格canonical完整record；返回closed DTO，非法抛codec错误。

    Args:
        payload: 待恢复的完整规范记录字节。
    Returns:
        本函数概览所述的 HostStoreCutoverOuterRecordV2 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    if type(payload) is not bytes or not payload:
        raise _error("OUTER_CODEC_INVALID", "CANONICAL_INVALID")
    try:
        node = parse_canonical_json(payload, max_bytes=len(payload))
        if type(node) is not CanonicalRecord:
            raise ValueError("RECORD_REQUIRED")
        schema = dict(node.entries).get("schema_name")
        if schema == "HOST_STORE_CUTOVER_OUTER_REQUEST_V2":
            values = dict(
                require_record_keys(
                    node,
                    (
                        "accepted",
                        "marker_created_at_utc_us",
                        "marker_expires_at_utc_us",
                        "nonce",
                        "outer_attempt_id",
                        "outer_request_sha256",
                        "schema_name",
                        "schema_version",
                        "target",
                    ),
                ).entries
            )
            version = _decoded_int(values["schema_version"])
            if version != 2:
                raise _error("OUTER_CODEC_INVALID", "SCHEMA_INVALID")
            record = HostStoreCutoverOuterRequestV2(
                schema_name="HOST_STORE_CUTOVER_OUTER_REQUEST_V2",
                schema_version=2,
                outer_attempt_id=_decoded_bytes(values["outer_attempt_id"], 16),
                target=_decode_target(values["target"]),
                accepted=_decode_accepted(values["accepted"]),
                nonce=_decoded_bytes(values["nonce"], 32),
                marker_created_at_utc_us=_decoded_int(values["marker_created_at_utc_us"]),
                marker_expires_at_utc_us=_decoded_int(values["marker_expires_at_utc_us"]),
                outer_request_sha256=_hash(_decoded_string(values["outer_request_sha256"])),
            )
        elif schema == "HOST_STORE_CUTOVER_OUTER_PREPARATION_V2":
            values = dict(
                require_record_keys(
                    node,
                    (
                        "expires_at_utc_us",
                        "expires_monotonic_ns",
                        "issued_at_utc_us",
                        "issued_monotonic_ns",
                        "marker_sha256",
                        "monotonic_epoch_identity_sha256",
                        "official_launcher_registry",
                        "outer_attempt_id",
                        "outer_request_sha256",
                        "preparation_sha256",
                        "schema_name",
                        "schema_version",
                    ),
                ).entries
            )
            version = _decoded_int(values["schema_version"])
            if version != 2:
                raise _error("OUTER_CODEC_INVALID", "SCHEMA_INVALID")
            record = HostStoreCutoverOuterPreparationV2(
                schema_name="HOST_STORE_CUTOVER_OUTER_PREPARATION_V2",
                schema_version=2,
                outer_attempt_id=_decoded_bytes(values["outer_attempt_id"], 16),
                outer_request_sha256=_hash(_decoded_string(values["outer_request_sha256"])),
                marker_sha256=_hash(_decoded_string(values["marker_sha256"])),
                official_launcher_registry=_decode_snapshot(values["official_launcher_registry"]),
                issued_at_utc_us=_decoded_int(values["issued_at_utc_us"]),
                expires_at_utc_us=_decoded_int(values["expires_at_utc_us"]),
                issued_monotonic_ns=_decoded_int(values["issued_monotonic_ns"]),
                expires_monotonic_ns=_decoded_int(values["expires_monotonic_ns"]),
                monotonic_epoch_identity_sha256=_hash(_decoded_string(values["monotonic_epoch_identity_sha256"])),
                preparation_sha256=_hash(_decoded_string(values["preparation_sha256"])),
            )
        elif schema == "HOST_STORE_CUTOVER_OUTER_ABORT_V2":
            values = dict(
                require_record_keys(
                    node,
                    (
                        "abort_sha256",
                        "expected_state",
                        "expected_state_sha256",
                        "outer_attempt_id",
                        "outer_request_sha256",
                        "reason",
                        "schema_name",
                        "schema_version",
                        "scope_sha256",
                    ),
                ).entries
            )
            version = _decoded_int(values["schema_version"])
            if version != 2:
                raise _error("OUTER_CODEC_INVALID", "SCHEMA_INVALID")
            record = HostStoreCutoverOuterAbortV2(
                schema_name="HOST_STORE_CUTOVER_OUTER_ABORT_V2",
                schema_version=2,
                outer_attempt_id=_decoded_bytes(values["outer_attempt_id"], 16),
                outer_request_sha256=_hash(_decoded_string(values["outer_request_sha256"])),
                scope_sha256=_hash(_decoded_string(values["scope_sha256"])),
                expected_state=_decode_state(values["expected_state"]),
                expected_state_sha256=_hash(_decoded_string(values["expected_state_sha256"])),
                reason=_decode_reason(values["reason"]),
                abort_sha256=_hash(_decoded_string(values["abort_sha256"])),
            )
        else:
            raise _error("OUTER_CODEC_INVALID", "SCHEMA_INVALID")
        if encode_host_store_cutover_outer_record_v2(record) != payload:
            raise _error("OUTER_CODEC_INVALID", "CANONICAL_INVALID")
        return record
    except ValueError:
        raise _error("OUTER_CODEC_INVALID", "CANONICAL_INVALID") from None


def _marker_bytes(request: HostStoreCutoverOuterRequestV2) -> bytes:
    """纯构造原P0 marker；返回规范bytes，非法请求抛public/codec错误。

    Args:
        request: 完整外层意图或其纯P0投影。
    Returns:
        本函数概览所述的 bytes 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    a = request.accepted
    return encode_host_store_maintenance_marker_v1(
        build_host_store_maintenance_marker_v1(
            scope_sha256=request.target.scope_sha256,
            cutover_execution_id=request.outer_attempt_id,
            request_nonce_sha256=hashlib.sha256(request.nonce).hexdigest(),
            p0_accepted_implementation_sha256=a.p0_accepted_implementation_sha256,
            f0_core_accepted_implementation_sha256=a.f0_core_accepted_implementation_sha256,
            f0_deployment_accepted_implementation_sha256=a.f0_deployment_accepted_implementation_sha256,
            f0_deployment_install_receipt_sha256=a.f0_deployment_install_receipt_sha256,
            created_at_utc_us=request.marker_created_at_utc_us,
            expires_at_utc_us=request.marker_expires_at_utc_us,
        )
    )


def _ready_context(request: HostStoreCutoverOuterRequestV2, preparation: HostStoreCutoverOuterPreparationV2) -> None:
    """核两个完整record和P0 marker谱系；无返回，拼接抛context错误。

    Args:
        request: 完整外层意图或其纯P0投影。
        preparation: 已固定的准备记录。
    Returns:
        无。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    _validate_request(request)
    _validate_preparation(preparation)
    marker = parse_canonical_json(_marker_bytes(request), max_bytes=len(_marker_bytes(request)))
    if type(marker) is not CanonicalRecord:
        raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
    marker_sha = dict(marker.entries)["marker_sha256"]
    if (
        request.outer_attempt_id != preparation.outer_attempt_id
        or request.outer_request_sha256 != preparation.outer_request_sha256
        or marker_sha != preparation.marker_sha256
        or preparation.official_launcher_registry.os_family != request.target.os_family
        or preparation.issued_at_utc_us < request.marker_created_at_utc_us
        or preparation.expires_at_utc_us != request.marker_expires_at_utc_us
    ):
        raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreCutoverOuterReadyV2:
    """非wire双record聚合，不创建新authority/hash。"""

    request: HostStoreCutoverOuterRequestV2
    preparation: HostStoreCutoverOuterPreparationV2

    def __post_init__(self) -> None:
        """核精确聚合上下文；无返回，坏谱系抛codec错误。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        _ready_context(self.request, self.preparation)


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreCutoverOuterReadbackV2:
    """非wire历史聚合；absence仅由存储API的None表示。"""

    request: HostStoreCutoverOuterRequestV2
    preparation: HostStoreCutoverOuterPreparationV2 | None
    abort: HostStoreCutoverOuterAbortV2 | None

    def __post_init__(self) -> None:
        """核完整record和共同outer/scope；无返回，拼接抛codec错误。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        _validate_request(self.request)
        if self.preparation is not None:
            _ready_context(self.request, self.preparation)
        if self.abort is not None:
            _validate_abort(self.abort)
            if (
                self.abort.outer_attempt_id != self.request.outer_attempt_id
                or self.abort.outer_request_sha256 != self.request.outer_request_sha256
                or self.abort.scope_sha256 != self.request.target.scope_sha256
            ):
                raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")


_DDL = """CREATE TABLE f0_core_outer_cutover_requests_v2 (
 outer_attempt_id BLOB NOT NULL PRIMARY KEY CHECK(typeof(outer_attempt_id)='blob' AND length(outer_attempt_id)=16),
 scope_sha256 TEXT NOT NULL CHECK(typeof(scope_sha256)='text' AND length(scope_sha256)=64 AND scope_sha256 NOT GLOB '*[^0-9a-f]*'),
 canonical_outer_request_bytes BLOB NOT NULL CHECK(typeof(canonical_outer_request_bytes)='blob' AND length(canonical_outer_request_bytes)>0),
 canonical_outer_request_file_sha256 TEXT NOT NULL CHECK(typeof(canonical_outer_request_file_sha256)='text' AND length(canonical_outer_request_file_sha256)=64 AND canonical_outer_request_file_sha256 NOT GLOB '*[^0-9a-f]*'),
 UNIQUE(scope_sha256,outer_attempt_id)
);
CREATE TABLE f0_core_outer_cutover_events_v2 (
 outer_attempt_id BLOB NOT NULL CHECK(typeof(outer_attempt_id)='blob' AND length(outer_attempt_id)=16),
 scope_sha256 TEXT NOT NULL CHECK(typeof(scope_sha256)='text' AND length(scope_sha256)=64 AND scope_sha256 NOT GLOB '*[^0-9a-f]*'),
 slot TEXT NOT NULL CHECK(slot IN ('PREPARED','CLOSED')),
 kind TEXT NOT NULL CHECK((slot='PREPARED' AND kind='PREPARED') OR (slot='CLOSED' AND kind='ABORTED')),
 event_sha256 TEXT NOT NULL UNIQUE CHECK(typeof(event_sha256)='text' AND length(event_sha256)=64 AND event_sha256 NOT GLOB '*[^0-9a-f]*'),
 event_bytes BLOB NOT NULL CHECK(typeof(event_bytes)='blob' AND length(event_bytes)>0),
 PRIMARY KEY(outer_attempt_id,slot),
 FOREIGN KEY(scope_sha256,outer_attempt_id) REFERENCES f0_core_outer_cutover_requests_v2(scope_sha256,outer_attempt_id)
);
CREATE TABLE quiescence_scope_counter_v2 (
 scope_sha256 TEXT NOT NULL PRIMARY KEY CHECK(typeof(scope_sha256)='text' AND length(scope_sha256)=64 AND scope_sha256 NOT GLOB '*[^0-9a-f]*'),
 last_epoch INTEGER NOT NULL CHECK(typeof(last_epoch)='integer' AND last_epoch BETWEEN 0 AND 9223372036854775807)
);
CREATE TABLE quiescence_attempt_v2 (
 attempt_key_sha256 TEXT NOT NULL PRIMARY KEY CHECK(typeof(attempt_key_sha256)='text' AND length(attempt_key_sha256)=64 AND attempt_key_sha256 NOT GLOB '*[^0-9a-f]*'),
 scope_sha256 TEXT NOT NULL CHECK(typeof(scope_sha256)='text' AND length(scope_sha256)=64 AND scope_sha256 NOT GLOB '*[^0-9a-f]*'),
 outer_attempt_id BLOB NOT NULL CHECK(typeof(outer_attempt_id)='blob' AND length(outer_attempt_id)=16),
 admission_block_epoch INTEGER NOT NULL CHECK(typeof(admission_block_epoch)='integer' AND admission_block_epoch BETWEEN 0 AND 9223372036854775807),
 attempt_key_bytes BLOB NOT NULL CHECK(typeof(attempt_key_bytes)='blob' AND length(attempt_key_bytes)>0),
 allocation_bytes BLOB NOT NULL CHECK(typeof(allocation_bytes)='blob' AND length(allocation_bytes)>0),
 allocation_sha256 TEXT NOT NULL UNIQUE CHECK(typeof(allocation_sha256)='text' AND length(allocation_sha256)=64 AND allocation_sha256 NOT GLOB '*[^0-9a-f]*'),
 UNIQUE(scope_sha256,outer_attempt_id), UNIQUE(scope_sha256,admission_block_epoch),
 FOREIGN KEY(scope_sha256,outer_attempt_id) REFERENCES f0_core_outer_cutover_requests_v2(scope_sha256,outer_attempt_id)
);
CREATE TABLE quiescence_state_v2 (
 attempt_key_sha256 TEXT NOT NULL CHECK(typeof(attempt_key_sha256)='text' AND length(attempt_key_sha256)=64 AND attempt_key_sha256 NOT GLOB '*[^0-9a-f]*'),
 slot TEXT NOT NULL CHECK(slot IN ('BINDING','BEGIN','SAMPLE1','SAMPLE2','CLOSE')),
 kind TEXT NOT NULL CHECK((slot='BINDING' AND kind='REQUEST_BOUND') OR (slot='BEGIN' AND kind='BEGIN_PUBLISHED') OR (slot='SAMPLE1' AND kind='SAMPLE1_PUBLISHED') OR (slot='SAMPLE2' AND kind='SAMPLE2_PUBLISHED') OR (slot='CLOSE' AND kind IN ('ATTESTATION_PUBLISHED','TERMINAL'))),
 binding_sha256 TEXT NOT NULL CHECK(typeof(binding_sha256)='text' AND length(binding_sha256)=64 AND binding_sha256 NOT GLOB '*[^0-9a-f]*'),
 state_sha256 TEXT NOT NULL UNIQUE CHECK(typeof(state_sha256)='text' AND length(state_sha256)=64 AND state_sha256 NOT GLOB '*[^0-9a-f]*'),
 predecessor_state_sha256 TEXT NOT NULL CHECK(typeof(predecessor_state_sha256)='text' AND length(predecessor_state_sha256)=64 AND predecessor_state_sha256 NOT GLOB '*[^0-9a-f]*'),
 state_bytes BLOB NOT NULL CHECK(typeof(state_bytes)='blob' AND length(state_bytes)>0),
 PRIMARY KEY(attempt_key_sha256,slot),
 FOREIGN KEY(attempt_key_sha256) REFERENCES quiescence_attempt_v2(attempt_key_sha256)
);
CREATE TRIGGER outer_request_no_update BEFORE UPDATE ON f0_core_outer_cutover_requests_v2 BEGIN SELECT RAISE(ABORT,'IMMUTABLE'); END;
CREATE TRIGGER outer_request_no_delete BEFORE DELETE ON f0_core_outer_cutover_requests_v2 BEGIN SELECT RAISE(ABORT,'IMMUTABLE'); END;
CREATE TRIGGER outer_event_no_update BEFORE UPDATE ON f0_core_outer_cutover_events_v2 BEGIN SELECT RAISE(ABORT,'IMMUTABLE'); END;
CREATE TRIGGER outer_event_no_delete BEFORE DELETE ON f0_core_outer_cutover_events_v2 BEGIN SELECT RAISE(ABORT,'IMMUTABLE'); END;
CREATE TRIGGER attempt_no_update BEFORE UPDATE ON quiescence_attempt_v2 BEGIN SELECT RAISE(ABORT,'IMMUTABLE'); END;
CREATE TRIGGER attempt_no_delete BEFORE DELETE ON quiescence_attempt_v2 BEGIN SELECT RAISE(ABORT,'IMMUTABLE'); END;
CREATE TRIGGER state_no_update BEFORE UPDATE ON quiescence_state_v2 BEGIN SELECT RAISE(ABORT,'IMMUTABLE'); END;
CREATE TRIGGER state_no_delete BEFORE DELETE ON quiescence_state_v2 BEGIN SELECT RAISE(ABORT,'IMMUTABLE'); END;
CREATE TRIGGER counter_first_zero BEFORE INSERT ON quiescence_scope_counter_v2 WHEN NEW.last_epoch<>0 BEGIN SELECT RAISE(ABORT,'COUNTER_FIRST_ZERO'); END;
CREATE TRIGGER counter_next BEFORE UPDATE ON quiescence_scope_counter_v2 WHEN NEW.scope_sha256<>OLD.scope_sha256 OR OLD.last_epoch=9223372036854775807 OR NEW.last_epoch<>OLD.last_epoch+1 BEGIN SELECT RAISE(ABORT,'COUNTER_NEXT'); END;
CREATE TRIGGER counter_no_delete BEFORE DELETE ON quiescence_scope_counter_v2 BEGIN SELECT RAISE(ABORT,'COUNTER_NO_DELETE'); END;"""


@dataclass(frozen=True, slots=True)
class _Catalog:
    """native schema完整行，不依赖header或对象计数猜测。"""

    rows: tuple[tuple[str, str, str, str | None], ...]
    version: int


def _rows(
    conn: sqlite3.Connection, sql: str, parameters: tuple[str | bytes | int, ...] = ()
) -> tuple[sqlite3.Row, ...]:
    """执行owner内部固定SQL；返回已核Row，SQLite错误原样抛出。

    Args:
        conn: 当前内部native SQLite连接。
        sql: 签名明确列出的sql字段；语义见本函数概览。
        parameters: 签名明确列出的parameters字段；语义见本函数概览。
    Returns:
        本函数概览所述的 tuple[sqlite3.Row, ...] 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    result: list[sqlite3.Row] = []
    for row in conn.execute(sql, parameters).fetchall():
        if type(row) is not sqlite3.Row:
            raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID")
        result.append(row)
    return tuple(result)


def _sql_text(row: sqlite3.Row, key: str) -> str:
    """核native结果的text类型；返回原值，错type拒绝。

    Args:
        row: 签名明确列出的row字段；语义见本函数概览。
        key: 签名明确列出的key字段；语义见本函数概览。
    Returns:
        本函数概览所述的 str 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    value = row[key]
    if type(value) is not str:
        raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
    return value


def _sql_blob(row: sqlite3.Row, key: str) -> bytes:
    """核native结果的blob类型；返回原值，错type拒绝。

    Args:
        row: 签名明确列出的row字段；语义见本函数概览。
        key: 签名明确列出的key字段；语义见本函数概览。
    Returns:
        本函数概览所述的 bytes 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    value = row[key]
    if type(value) is not bytes:
        raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
    return value


def _sql_int(row: sqlite3.Row, key: str) -> int:
    """核native结果的int64；返回离散整数，错type拒绝。

    Args:
        row: 签名明确列出的row字段；语义见本函数概览。
        key: 签名明确列出的key字段；语义见本函数概览。
    Returns:
        本函数概览所述的 int 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    value = row[key]
    if type(value) is not int or not 0 <= value <= _MAX:
        raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
    return value


def _catalog(conn: sqlite3.Connection) -> _Catalog:
    """读取完整native目录与version；不执行任意schema body，错格式拒绝。

    Args:
        conn: 当前内部native SQLite连接。
    Returns:
        本函数概览所述的 _Catalog 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    result: list[tuple[str, str, str, str | None]] = []
    for row in _rows(conn, "SELECT type,name,tbl_name,sql FROM main.sqlite_schema ORDER BY type,name"):
        sql = row["sql"]
        if sql is not None and type(sql) is not str:
            raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID")
        result.append((_sql_text(row, "type"), _sql_text(row, "name"), _sql_text(row, "tbl_name"), sql))
    version_rows = _rows(conn, "PRAGMA user_version")
    return _Catalog(tuple(result), _sql_int(version_rows[0], "user_version"))


def _ddl_statements() -> tuple[str, ...]:
    """用SQLite自身语句完备检查分割固定DDL；不解析外来SQL，不打开DB。

    Args:
        无。
    Returns:
        本函数概览所述的 tuple[str, ...] 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    statements: list[str] = []
    pending = ""
    for line in _DDL.splitlines(keepends=True):
        pending += line
        if sqlite3.complete_statement(pending):
            statements.append(pending.strip())
            pending = ""
    if pending.strip():
        raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID")
    return tuple(statements)


def _connect(path: Path | Literal[":memory:"]) -> sqlite3.Connection:
    """只打开owner已派生路径/内部参考库；返回原生连接，SQLite错误原样抛出。

    Args:
        path: 由owner固定派生的路径。
    Returns:
        本函数概览所述的 sqlite3.Connection 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    conn = sqlite3.connect(path, timeout=0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    return conn


def _expected_catalog() -> _Catalog:
    """在调用期而非import创建native内存参考；返回literal目录，关闭失败拒绝。

    Args:
        无。
    Returns:
        本函数概览所述的 _Catalog 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    conn = _connect(":memory:")
    try:
        for statement in _ddl_statements():
            conn.execute(statement)
        conn.execute("PRAGMA user_version=2")
        return _catalog(conn)
    finally:
        try:
            conn.close()
        except BaseException:
            raise _error("OUTER_DURABILITY_UNPROVEN", "CLOSE_FAILED") from None


def _classify_catalog(conn: sqlite3.Connection) -> Literal["EMPTY", "V2"]:
    """区分完整空v0/exactv2；未知view/内部/virtual对象不省略，失败抛格式错误。

    Args:
        conn: 当前内部native SQLite连接。
    Returns:
        本函数概览所述的 Literal['EMPTY', 'V2'] 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    actual = _catalog(conn)
    if actual.version == 0 and not actual.rows:
        return "EMPTY"
    if actual == _expected_catalog():
        return "V2"
    raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID")


def _core_identity(info: os.stat_result) -> tuple[int, ...]:
    """取held路径的结构身份；时间/size由snapshot另核，无异常。

    Args:
        info: 同一held FD的初始完整metadata。
    Returns:
        本函数概览所述的 tuple[int, ...] 结果。
    Raises:
        无；调用方已提供本函数签名要求的内部输入。
    """
    return (
        info.st_dev,
        info.st_ino,
        info.st_uid,
        info.st_gid,
        info.st_mode,
        info.st_nlink if stat.S_ISREG(info.st_mode) else 0,
    )


def _full_identity(info: os.stat_result) -> tuple[int, ...]:
    """取snapshot完整非atime身份；返回固定元组，无异常。

    Args:
        info: 同一held FD的初始完整metadata。
    Returns:
        本函数概览所述的 tuple[int, ...] 结果。
    Raises:
        无；调用方已提供本函数签名要求的内部输入。
    """
    return (*_core_identity(info), info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _fsync(fd: int) -> None:
    """实际同步FD；失败映射namespace未证明，不伪作SQLite VFS同步。

    Args:
        fd: 本函数已取得所有权的描述符。
    Returns:
        无。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    try:
        os.fsync(fd)
    except OSError:
        raise _error("OUTER_DURABILITY_UNPROVEN", "NAMESPACE_SYNC_FAILED") from None


def _close(fd: int) -> None:
    """只尝试一次关闭已知FD；结果不确定不重试，抛固定关闭错误。

    Args:
        fd: 本函数已取得所有权的描述符。
    Returns:
        无。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    try:
        os.close(fd)
    except BaseException:
        raise _error("OUTER_DURABILITY_UNPROVEN", "CLOSE_FAILED") from None


def _check_regular(info: os.stat_result, uid: int, gid: int, *, empty: bool = False) -> None:
    """核私有单链接regular文件；非法身份或lock大小拒绝，无修复。

    Args:
        info: 同一held FD的初始完整metadata。
        uid: 应当匹配的有效用户ID。
        gid: 应当匹配的有效组ID。
        empty: 签名明确列出的empty字段；语义见本函数概览。
    Returns:
        无。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_nlink != 1
        or stat.S_IMODE(info.st_mode) != 0o600
        or (info.st_uid, info.st_gid) != (uid, gid)
        or (empty and info.st_size != 0)
    ):
        raise _error("OUTER_BINDING_INVALID", "ROOT_INVALID")


@dataclass(frozen=True, slots=True)
class _Binding:
    """held目录项与inode，不用字符串存在性替代路径绑定。"""

    parent_fd: int | None
    name: str
    fd: int
    core: tuple[int, ...]

    def verify(self) -> None:
        """核同一path/FD结构身份；变化抛ROOT_INVALID。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        info = os.fstat(self.fd)
        path_info = os.stat(self.name, dir_fd=self.parent_fd, follow_symlinks=False)
        if _core_identity(info) != self.core or _core_identity(path_info) != self.core:
            raise _error("OUTER_BINDING_INVALID", "ROOT_INVALID")


@dataclass(slots=True)
class _Tree:
    """固定控制根的FD所有权集合，不含SQL或外部callback。"""

    workspace: Path
    uid: int
    gid: int
    bindings: list[_Binding]
    root_path: Path
    root_fd: int
    workspace_stat: os.stat_result
    lock_fd: int
    main_fd: int
    main_created: bool

    def verify(self) -> None:
        """逐一核所有held对象；OS/漂移错误阻止后续存储。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        for binding in self.bindings:
            binding.verify()
        _check_regular(os.fstat(self.lock_fd), self.uid, self.gid, empty=True)
        if self.main_fd >= 0:
            _check_regular(os.fstat(self.main_fd), self.uid, self.gid)
        for name in _AUX:
            try:
                binding = _child_binding(
                    self.root_fd, name, self.uid, self.gid, directory=False, private=True, create=False
                )
            except FileNotFoundError:
                continue
            try:
                binding.verify()
            finally:
                _close(binding.fd)

    def close(self) -> None:
        """清空并逐个关闭FD；任何失败不重试未知FD、不吞成功。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        _close_bindings(self.bindings)


def _close_bindings(bindings: list[_Binding]) -> None:
    """尝试所有已登记FD；保留最后关闭失败，不因一个错误跳过其余清理。

    Args:
        bindings: 待关闭且不得重复尝试的已登记FD集合。
    Returns:
        无。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    failure: HostStoreCutoverOuterErrorV2 | None = None
    while bindings:
        binding = bindings.pop()
        try:
            _close(binding.fd)
        except HostStoreCutoverOuterErrorV2 as error:
            failure = error
    if failure is not None:
        raise failure


def _child_binding(
    parent: int | None, name: str, uid: int, gid: int, *, directory: bool, private: bool, create: bool
) -> _Binding:
    """在held父下创建/打开受限项；返回绑定，无chmod/chown或链接跟随。

    Args:
        parent: 已held父目录描述符。
        name: 固定目录项名称或本次owned临时目录名。
        uid: 应当匹配的有效用户ID。
        gid: 应当匹配的有效组ID。
        directory: 签名明确列出的directory字段；语义见本函数概览。
        private: 签名明确列出的private字段；语义见本函数概览。
        create: 签名明确列出的create字段；语义见本函数概览。
    Returns:
        本函数概览所述的 _Binding 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    if create:
        try:
            if directory:
                os.mkdir(name, mode=0o700, dir_fd=parent)
            else:
                created = os.open(
                    name, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=parent
                )
                try:
                    _fsync(created)
                finally:
                    _close(created)
        except FileExistsError:
            pass
    before = os.stat(name, dir_fd=parent, follow_symlinks=False)
    if directory:
        if (
            not stat.S_ISDIR(before.st_mode)
            or before.st_uid not in (0, uid)
            or before.st_mode & 0o022
            or (private and ((before.st_uid, before.st_gid) != (uid, gid) or stat.S_IMODE(before.st_mode) != 0o700))
        ):
            raise _error("OUTER_BINDING_INVALID", "ROOT_INVALID")
    else:
        _check_regular(before, uid, gid, empty=name == "owner.lock")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | (os.O_DIRECTORY if directory else os.O_NONBLOCK)
    fd = os.open(name, flags, dir_fd=parent)
    try:
        if _core_identity(before) != _core_identity(os.fstat(fd)):
            raise _error("OUTER_BINDING_INVALID", "ROOT_INVALID")
        # 即使是上次namespace-sync失败留下的合法prefix，也补齐barrier后才返回。
        if create:
            _fsync(fd)
            if parent is not None:
                _fsync(parent)
        return _Binding(parent, name, fd, _core_identity(before))
    except BaseException:
        _close(fd)
        raise


def _directory_hash(path: Path, info: os.stat_result, uid: int, gid: int) -> str:
    """采用原V9目录framing做本地workspace映射；不生成attempt身份。

    Args:
        path: 由owner固定派生的路径。
        info: 同一held FD的初始完整metadata。
        uid: 应当匹配的有效用户ID。
        gid: 应当匹配的有效组ID。
    Returns:
        本函数概览所述的 str 结果。
    Raises:
        无；调用方已提供本函数签名要求的内部输入。
    """
    fields = (
        str(path).encode("utf-8"),
        str(uid).encode("ascii"),
        str(gid).encode("ascii"),
        str(info.st_dev).encode("ascii"),
        str(info.st_ino).encode("ascii"),
        b"DIRECTORY",
        f"{stat.S_IMODE(info.st_mode):04o}".encode("ascii"),
    )
    return hashlib.sha256(
        b"DAYU_HOST_STORE_PARENT_IDENTITY_V1\0" + b"".join(_U32.pack(len(v)) + v for v in fields)
    ).hexdigest()


def _open_tree(workspace: Path, scope: HostStoreMaintenanceScopeV1) -> _Tree:
    """持有从根到固定metadata位置；返回所有权集合，失败清理且不修原件。

    Args:
        workspace: 本次已绑定的workspace目录。
        scope: 已验证的维护范围或其精确摘要。
    Returns:
        本函数概览所述的 _Tree 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    bindings: list[_Binding] = []
    try:
        root = _child_binding(
            None, "/", scope.expected_uid, scope.expected_gid, directory=True, private=False, create=False
        )
        bindings.append(root)
        fd = root.fd
        for component in _path(workspace)[1:].split("/") if str(workspace) != "/" else ():
            binding = _child_binding(
                fd, component, scope.expected_uid, scope.expected_gid, directory=True, private=False, create=False
            )
            bindings.append(binding)
            fd = binding.fd
        workspace_stat = os.fstat(fd)
        if (workspace_stat.st_uid, workspace_stat.st_gid) != (scope.expected_uid, scope.expected_gid):
            raise _error("OUTER_BINDING_INVALID", "ROOT_INVALID")
        for index, name in enumerate(_CONTROL_COMPONENTS):
            binding = _child_binding(
                fd, name, scope.expected_uid, scope.expected_gid, directory=True, private=index > 0, create=index > 0
            )
            bindings.append(binding)
            fd = binding.fd
        lock = _child_binding(
            fd, "owner.lock", scope.expected_uid, scope.expected_gid, directory=False, private=True, create=True
        )
        bindings.append(lock)
        # sqlite format/creation必须持永久锁；main仅在acquire后建立。
        return _Tree(
            workspace,
            scope.expected_uid,
            scope.expected_gid,
            bindings,
            workspace.joinpath(*_CONTROL_COMPONENTS),
            fd,
            workspace_stat,
            lock.fd,
            -1,
            False,
        )
    except BaseException:
        _close_bindings(bindings)
        raise


@dataclass(frozen=True, slots=True)
class _SnapshotFile:
    """原control文件只读snapshot，不是业务库FD。"""

    name: str
    fd: int
    info: os.stat_result
    sha256: str


def _check_budget(deadline: int) -> None:
    """核owner私有setup预算；过期只报失败，不成为P0时钟证据。

    Args:
        deadline: 不重置的owner私有绝对单调预算。
    Returns:
        无。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    if time.monotonic_ns() >= deadline:
        raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID")


def _file_bytes(fd: int, info: os.stat_result, deadline: int, destination: int | None = None) -> str:
    """按声明size完整pread/hash/可选copy；短读、EOF/身份漂移拒绝。

    Args:
        fd: 本函数已取得所有权的描述符。
        info: 同一held FD的初始完整metadata。
        deadline: 不重置的owner私有绝对单调预算。
        destination: 签名明确列出的destination字段；语义见本函数概览。
    Returns:
        本函数概览所述的 str 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    if type(info.st_size) is not int or not 0 <= info.st_size <= _MAX:
        raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID")
    digest = hashlib.sha256()
    position = 0
    while position < info.st_size:
        _check_budget(deadline)
        amount = min(_COPY_CHUNK, info.st_size - position)
        chunk = os.pread(fd, amount, position)
        if len(chunk) != amount:
            raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID")
        digest.update(chunk)
        if destination is not None:
            offset = 0
            while offset < len(chunk):
                written = os.write(destination, chunk[offset:])
                if written <= 0:
                    raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID")
                offset += written
        position += amount
    if os.pread(fd, 1, info.st_size) or _full_identity(os.fstat(fd)) != _full_identity(info):
        raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID")
    _check_budget(deadline)
    return digest.hexdigest()


def _snapshot(tree: _Tree, deadline: int) -> tuple[_SnapshotFile, ...]:
    """只读hold实际main/WAL/SHM；未知journal或aux拒绝，失败关闭已开FD。

    Args:
        tree: 已held的固定control资源集合。
        deadline: 不重置的owner私有绝对单调预算。
    Returns:
        本函数概览所述的 tuple[_SnapshotFile, ...] 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    result: list[_SnapshotFile] = []
    try:
        try:
            os.stat(_MAIN + "-journal", dir_fd=tree.root_fd, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID")
        for name in (_MAIN, *_AUX):
            _check_budget(deadline)
            try:
                before = os.stat(name, dir_fd=tree.root_fd, follow_symlinks=False)
            except FileNotFoundError:
                if name == _MAIN:
                    raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID") from None
                continue
            _check_regular(before, tree.uid, tree.gid)
            fd = os.open(name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=tree.root_fd)
            try:
                if _full_identity(before) != _full_identity(os.fstat(fd)):
                    raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID")
                digest = _file_bytes(fd, before, deadline)
            except BaseException:
                _close(fd)
                raise
            result.append(_SnapshotFile(name, fd, before, digest))
        return tuple(result)
    except BaseException:
        failure: HostStoreCutoverOuterErrorV2 | None = None
        for item in result:
            try:
                _close(item.fd)
            except HostStoreCutoverOuterErrorV2 as error:
                failure = error
        if failure is not None:
            raise failure
        raise


def _snapshot_verify(tree: _Tree, items: tuple[_SnapshotFile, ...], deadline: int) -> None:
    """重新核原完整bytes/identity及absence集合；任何变化使clone结果失效。

    Args:
        tree: 已held的固定control资源集合。
        items: 签名明确列出的items字段；语义见本函数概览。
        deadline: 不重置的owner私有绝对单调预算。
    Returns:
        无。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    expected = {item.name for item in items}
    for name in (_MAIN, *_AUX):
        try:
            info = os.stat(name, dir_fd=tree.root_fd, follow_symlinks=False)
        except FileNotFoundError:
            if name in expected:
                raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID") from None
        else:
            if name not in expected:
                raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID")
            item = next(item for item in items if item.name == name)
            if (
                _full_identity(info) != _full_identity(item.info)
                or _file_bytes(item.fd, item.info, deadline) != item.sha256
            ):
                raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID")
    try:
        os.stat(_MAIN + "-journal", dir_fd=tree.root_fd, follow_symlinks=False)
    except FileNotFoundError:
        pass
    else:
        raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID")
    tree.verify()


def _scratch_cleanup(
    tree: _Tree, name: str, fd: int, identity: tuple[int, ...], owned: dict[str, tuple[int, ...]]
) -> None:
    """仅清本次manifest-owned scratch，未知项不递归删除；失败不可ACK。

    Args:
        tree: 已held的固定control资源集合。
        name: 固定目录项名称或本次owned临时目录名。
        fd: 本函数已取得所有权的描述符。
        identity: 预先观察到的同一路径/FD身份。
        owned: 本次创建项的内存inode所有权清单。
    Returns:
        无。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    deadline = time.monotonic_ns() + _CLEANUP_NS
    failure = False
    if (
        _core_identity(os.stat(name, dir_fd=tree.root_fd, follow_symlinks=False)) != identity
        or _core_identity(os.fstat(fd)) != identity
    ):
        raise _error("OUTER_DURABILITY_UNPROVEN", "CLOSE_FAILED")
    names = os.listdir(fd)
    if set(names) - set(owned):
        raise _error("OUTER_DURABILITY_UNPROVEN", "CLOSE_FAILED")
    for leaf in names:
        info = os.stat(leaf, dir_fd=fd, follow_symlinks=False)
        if _core_identity(info) != owned[leaf]:
            raise _error("OUTER_DURABILITY_UNPROVEN", "CLOSE_FAILED")
        os.unlink(leaf, dir_fd=fd)
        failure = failure or time.monotonic_ns() >= deadline
    os.rmdir(name, dir_fd=tree.root_fd)
    _fsync(tree.root_fd)
    if failure or time.monotonic_ns() >= deadline:
        raise _error("OUTER_DURABILITY_UNPROVEN", "CLOSE_FAILED")


def _catalog_preflight(tree: _Tree) -> Literal["EMPTY", "V2"]:
    """held原文件复制到owned副本后才native分类；clone绝不作为durable结果。

    Args:
        tree: 已held的固定control资源集合。
    Returns:
        本函数概览所述的 Literal['EMPTY', 'V2'] 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    deadline = time.monotonic_ns() + _SETUP_NS
    original = _snapshot(tree, deadline)
    scratch_fd = -1
    clone: sqlite3.Connection | None = None
    owned: dict[str, tuple[int, ...]] = {}
    name = ""
    identity: tuple[int, ...] = ()
    try:
        if sum(item.info.st_size for item in original if not item.name.endswith("-shm")) > _MAX:
            raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID")
        # 临时名只作namespace碰撞规避，不进入任何协议ID/nonce/hash。
        for _ in range(16):
            name = ".catalog-preflight-" + str(os.getpid()) + "-" + str(time.monotonic_ns())
            try:
                os.mkdir(name, mode=0o700, dir_fd=tree.root_fd)
                break
            except FileExistsError:
                _check_budget(deadline)
        else:
            raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID")
        scratch_fd = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=tree.root_fd)
        identity = _core_identity(os.fstat(scratch_fd))
        path = tree.root_path / name
        for item in original:
            if item.name.endswith("-shm"):
                continue
            destination = os.open(
                item.name, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=scratch_fd
            )
            owned[item.name] = _core_identity(os.fstat(destination))
            try:
                digest = _file_bytes(item.fd, item.info, deadline, destination)
                _fsync(destination)
                if digest != item.sha256 or _file_bytes(destination, os.fstat(destination), deadline) != digest:
                    raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID")
            finally:
                _close(destination)
        tree.verify()
        if _core_identity(os.stat(name, dir_fd=tree.root_fd, follow_symlinks=False)) != identity:
            raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID")
        clone = _connect(path / _MAIN)
        clone.execute("PRAGMA busy_timeout=0")
        clone.set_progress_handler(lambda: int(time.monotonic_ns() >= deadline), 1000)
        classification = _classify_catalog(clone)
        _check_budget(deadline)
        _snapshot_verify(tree, original, deadline)
        return classification
    except sqlite3.Error:
        raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID") from None
    finally:
        _finish_preflight(tree, original, clone, name, scratch_fd, identity, owned)


def _finish_preflight(
    tree: _Tree,
    original: tuple[_SnapshotFile, ...],
    clone: sqlite3.Connection | None,
    name: str,
    scratch_fd: int,
    identity: tuple[int, ...],
    owned: dict[str, tuple[int, ...]],
) -> None:
    """所有路径都尝试关闭原只读FD；未知clone关闭不删除其文件、不ACK。

    Args:
        tree: 已held的固定control资源集合。
        original: 原main/WAL/SHM的完整只读快照。
        clone: 仅供格式分类的owned native副本连接。
        name: 固定目录项名称或本次owned临时目录名。
        scratch_fd: 本次owned scratch目录描述符。
        identity: 预先观察到的同一路径/FD身份。
        owned: 本次创建项的内存inode所有权清单。
    Returns:
        无。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    failure: HostStoreCutoverOuterErrorV2 | None = None
    if clone is not None:
        try:
            clone.close()
        except BaseException:
            failure = _error("OUTER_DURABILITY_UNPROVEN", "CLOSE_FAILED")
    if scratch_fd >= 0:
        try:
            if failure is None:
                for leaf in (_MAIN, _MAIN + "-wal", _MAIN + "-shm", _MAIN + "-journal"):
                    try:
                        info = os.stat(leaf, dir_fd=scratch_fd, follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    _check_regular(info, tree.uid, tree.gid)
                    if leaf not in owned:
                        owned[leaf] = _core_identity(info)
                _scratch_cleanup(tree, name, scratch_fd, identity, owned)
        except HostStoreCutoverOuterErrorV2 as error:
            failure = (
                error
                if error.code == "OUTER_DURABILITY_UNPROVEN"
                else _error("OUTER_DURABILITY_UNPROVEN", "CLOSE_FAILED")
            )
        except OSError:
            failure = _error("OUTER_DURABILITY_UNPROVEN", "CLOSE_FAILED")
        finally:
            try:
                _close(scratch_fd)
            except HostStoreCutoverOuterErrorV2 as error:
                failure = error
    for item in original:
        try:
            _close(item.fd)
        except HostStoreCutoverOuterErrorV2 as error:
            failure = error
    if failure is not None:
        raise failure


def _check_authority(authority: HostStorePrivateCreationUmaskAuthorityV1) -> None:
    """核公开authority来源形状和PID；不导入P0私有token/registry。

    Args:
        authority: 签名明确列出的authority字段；语义见本函数概览。
    Returns:
        无。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    if (
        type(authority) is not HostStorePrivateCreationUmaskAuthorityV1
        or type(authority.publisher_pid) is not int
        or authority.publisher_pid != os.getpid()
        or type(authority.fixed_umask) is not int
        or authority.fixed_umask != 63
    ):
        raise _error("OUTER_BINDING_INVALID", "HANDLE_INVALID")


def _check_scope(workspace: Path, scope: HostStoreMaintenanceScopeV1) -> None:
    """经P0公开resolver核真实default target；短暂identity leaf FD在返回前关闭。

    Args:
        workspace: 本次已绑定的workspace目录。
        scope: 已验证的维护范围或其精确摘要。
    Returns:
        无。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    if (
        type(scope) is not HostStoreMaintenanceScopeV1
        or scope.canonical_db_path != workspace / ".dayu/host/dayu_host.db"
        or scope.expected_uid != os.geteuid()
        or scope.expected_gid != os.getegid()
    ):
        raise _error("OUTER_BINDING_INVALID", "SCOPE_INVALID")
    current = resolve_host_store_maintenance_scope(
        str(scope.canonical_db_path), filesystem_limits=HOST_STORE_FILESYSTEM_LIMITS_V1
    )
    if current != scope:
        raise _error("OUTER_BINDING_INVALID", "TARGET_IDENTITY_INVALID")


class HostStoreCutoverControlV2:
    """唯一parent的固定control资源owner；正常调用只由公开factory建立。"""

    def __init__(
        self, tree: _Tree, scope: HostStoreMaintenanceScopeV1, authority: HostStorePrivateCreationUmaskAuthorityV1
    ) -> None:
        """接收Host内部已held资源；不允许caller选择连接或数据库路径。

        Args:
            tree: 已held的固定control资源集合。
            scope: 已验证的维护范围或其精确摘要。
            authority: 签名明确列出的authority字段；语义见本函数概览。
        Returns:
            无。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        self._tree = tree
        self._scope = scope
        self._authority = authority
        self._pid = os.getpid()
        self._db: sqlite3.Connection | None = None
        self._lease: HostStoreCutoverControlLeaseV2 | None = None
        self._locked = False
        self._poisoned = False
        self._closed = False
        self._close_uncertain = False

    def _pid_check(self) -> None:
        """任何FD动作前核创建PID；fork对象拒绝，不释放parent锁。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        if self._pid != os.getpid():
            raise _error("OUTER_BINDING_INVALID", "PID_INVALID")

    def _live(self) -> None:
        """核正常资源状态/实际FD；旧poison能力在任何I/O前拒绝。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        self._pid_check()
        if (
            self._closed
            or self._poisoned
            or self._close_uncertain
            or self._pid in _UNCERTAIN_PIDS
            or type(self._tree) is not _Tree
        ):
            raise _error("OUTER_BINDING_INVALID", "HANDLE_INVALID")
        _check_authority(self._authority)
        try:
            self._tree.verify()
        except HostStoreCutoverOuterErrorV2 as error:
            if error.detail_code == "CLOSE_FAILED":
                self._uncertain()
            raise
        except OSError:
            raise _error("OUTER_BINDING_INVALID", "ROOT_INVALID") from None

    def _uncertain(self) -> None:
        """永久标记本parent关闭结果未知；返回无，不再重试未知FD。

        Args:
            无。
        Returns:
            无。
        Raises:
            无；调用方已提供本函数签名要求的内部输入。
        """
        self._poisoned = self._close_uncertain = True
        _UNCERTAIN_PIDS.add(self._pid)

    def _close_connection(self) -> None:
        """持锁确认关闭SQLite；结果不确定不unlock或重试未知连接。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        if self._db is not None:
            try:
                self._db.close()
            except BaseException:
                self._uncertain()
                raise _error("OUTER_DURABILITY_UNPROVEN", "CLOSE_FAILED") from None
            self._db = None

    def _unlock(self) -> None:
        """仅在连接确认关闭后释放原lock；未知结果要求parent退出。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        if self._locked:
            try:
                fcntl.flock(self._tree.lock_fd, fcntl.LOCK_UN)
            except BaseException:
                self._uncertain()
                raise _error("OUTER_DURABILITY_UNPROVEN", "CLOSE_FAILED") from None
            self._locked = False

    def _invalidate(self) -> None:
        """poison所有旧能力并按持锁关闭顺序清理；关闭失败不冒称重绑可用。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        self._poisoned = True
        if self._lease is not None:
            self._lease._live_flag = False
        self._close_connection()
        # main identity FD也必须在永久lock仍held时确认关闭。
        main = [b for b in self._tree.bindings if b.fd == self._tree.main_fd]
        if main:
            self._tree.bindings.remove(main[0])
            self._tree.main_fd = -1
            try:
                _close(main[0].fd)
            except HostStoreCutoverOuterErrorV2:
                self._uncertain()
                raise
        self._unlock()
        try:
            self._tree.close()
        except HostStoreCutoverOuterErrorV2:
            self._uncertain()
            raise
        self._closed = True

    def _commit(self) -> None:
        """真正COMMIT，异常先永久poison再关闭；旧self-visible行绝不ACK。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        if self._db is None:
            raise _error("OUTER_BINDING_INVALID", "HANDLE_INVALID")
        try:
            self._db.commit()
        except BaseException:
            # native COMMIT后真实SIGINT/SystemExit同样不能从旧能力ACK。
            # _invalidate先poison全部能力，再开始任何SQL close/FD close/unlock。
            self._invalidate()
            raise _error("OUTER_DURABILITY_UNPROVEN", "COMMIT_UNKNOWN") from None

    def _bind_database(self) -> None:
        """锁内做clone gate后才fresh actual打开、核格式/pragma和原目录绑定。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        tree = self._tree
        if tree.main_fd < 0:
            try:
                os.stat(_MAIN, dir_fd=tree.root_fd, follow_symlinks=False)
            except FileNotFoundError:
                # 孤立WAL/SHM/journal不是known-create空库；保留原件且不补造main。
                for name in (*_AUX, _MAIN + "-journal"):
                    try:
                        os.stat(name, dir_fd=tree.root_fd, follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID")
            try:
                fd = os.open(
                    _MAIN, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=tree.root_fd
                )
            except FileExistsError:
                binding = _child_binding(
                    tree.root_fd, _MAIN, tree.uid, tree.gid, directory=False, private=True, create=False
                )
                tree.bindings.append(binding)
                tree.main_fd = binding.fd
            else:
                # 只有真正O_EXCL创建的这个held inode才能走known-create空前像。
                tree.bindings.append(_Binding(tree.root_fd, _MAIN, fd, _core_identity(os.fstat(fd))))
                tree.main_fd = fd
                tree.main_created = True
                _check_regular(os.fstat(fd), tree.uid, tree.gid)
                _fsync(fd)
                _fsync(tree.root_fd)
        tree.verify()
        classification: Literal["EMPTY", "V2"] = (
            "EMPTY" if tree.main_created and os.fstat(tree.main_fd).st_size == 0 else _catalog_preflight(tree)
        )
        self._db = _connect(tree.root_path / _MAIN)
        db = self._db
        if _classify_catalog(db) != classification:
            raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID")
        database_rows = _rows(db, "PRAGMA database_list")
        if (
            len(database_rows) != 1
            or _sql_text(database_rows[0], "name") != "main"
            or _sql_text(database_rows[0], "file") != str(tree.root_path / _MAIN)
        ):
            raise _error("OUTER_BINDING_INVALID", "HANDLE_INVALID")
        if _sql_text(_rows(db, "PRAGMA journal_mode=WAL")[0], "journal_mode") != "wal":
            raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID")
        for statement in (
            "PRAGMA synchronous=FULL",
            "PRAGMA foreign_keys=ON",
            "PRAGMA recursive_triggers=ON",
            "PRAGMA busy_timeout=0",
        ):
            db.execute(statement)
        for statement, field, value in (
            ("PRAGMA synchronous", "synchronous", 2),
            ("PRAGMA foreign_keys", "foreign_keys", 1),
            ("PRAGMA recursive_triggers", "recursive_triggers", 1),
            ("PRAGMA busy_timeout", "timeout", 0),
        ):
            if _sql_int(_rows(db, statement)[0], field) != value:
                raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID")
        if classification == "EMPTY":
            db.execute("BEGIN IMMEDIATE")
            for statement in _ddl_statements():
                db.execute(statement)
            db.execute("PRAGMA user_version=2")
            if _catalog(db) != _expected_catalog():
                raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID")
            self._commit()
        tree.main_created = False
        tree.verify()
        _fsync(tree.main_fd)
        _fsync(tree.root_fd)

    def acquire_lease(self) -> HostStoreCutoverControlLeaseV2:
        """非阻塞独占固定owner.lock并绑定actual连接；忙/格式/关闭错误拒绝。

        Args:
            无。
        Returns:
            本函数概览所述的 HostStoreCutoverControlLeaseV2 结果。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        self._live()
        if self._lease is not None and self._lease._live_flag:
            raise _error("OUTER_BINDING_INVALID", "LEASE_BUSY")
        try:
            fcntl.flock(self._tree.lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise _error("OUTER_BINDING_INVALID", "LEASE_BUSY") from None
        except OSError:
            raise _error("OUTER_BINDING_INVALID", "ROOT_INVALID") from None
        self._locked = True
        try:
            self._bind_database()
            lease = HostStoreCutoverControlLeaseV2(self)
            self._lease = lease
            return lease
        except BaseException as error:
            if not self._closed and not self._close_uncertain:
                self._invalidate()
            if isinstance(error, HostStoreCutoverOuterErrorV2) and error.detail_code == "CLOSE_FAILED":
                self._uncertain()
            if isinstance(error, sqlite3.Error):
                raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID") from None
            if isinstance(error, OSError):
                raise _error("OUTER_BINDING_INVALID", "ROOT_INVALID") from None
            raise

    def close(self) -> None:
        """关闭正常control；poison结果不确定不重试，fork拒绝，无隐式资源移交。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        self._pid_check()
        if self._close_uncertain:
            raise _error("OUTER_DURABILITY_UNPROVEN", "CLOSE_FAILED")
        if self._closed:
            return
        if self._lease is not None:
            self._lease.close()
        self._close_connection()
        self._unlock()
        try:
            self._tree.close()
        except HostStoreCutoverOuterErrorV2:
            self._uncertain()
            raise
        self._closed = True


def open_host_store_cutover_control_v2(
    *,
    workspace_root: Path,
    maintenance_scope: HostStoreMaintenanceScopeV1,
    private_creation_umask_authority: HostStorePrivateCreationUmaskAuthorityV1,
) -> HostStoreCutoverControlV2:
    """只绑定固定metadata根，不打开业务SQLite或执行cutover。

    Args:
        workspace_root: trusted绝对workspace路径。
        maintenance_scope: P0公开resolver的真实default目标scope。
        private_creation_umask_authority: 本PID单线程启动期真实public factory返回对象。
    Returns:
        显式资源owner；actual SQLite仅在其永久lease内建立。
    Raises:
        HostStoreCutoverOuterErrorV2: 输入/路径/物理身份或namespace未证明。
    """
    _check_authority(private_creation_umask_authority)
    if os.getpid() in _UNCERTAIN_PIDS:
        raise _error("OUTER_DURABILITY_UNPROVEN", "CLOSE_FAILED")
    _path(workspace_root)
    _check_scope(workspace_root, maintenance_scope)
    try:
        tree = _open_tree(workspace_root, maintenance_scope)
        return HostStoreCutoverControlV2(tree, maintenance_scope, private_creation_umask_authority)
    except HostStoreCutoverOuterErrorV2 as error:
        if error.detail_code == "CLOSE_FAILED":
            _UNCERTAIN_PIDS.add(os.getpid())
        raise
    except OSError:
        raise _error("OUTER_BINDING_INVALID", "ROOT_INVALID") from None


def _request_target(
    control: HostStoreCutoverControlV2, request: HostStoreCutoverOuterRequestV2, *, fresh: bool
) -> None:
    """核历史stable路径/scope；只有首次创建/准备要求当前database observation。

    Args:
        control: 签名明确列出的control字段；语义见本函数概览。
        request: 完整外层意图或其纯P0投影。
        fresh: 签名明确列出的fresh字段；语义见本函数概览。
    Returns:
        无。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    _validate_request(request)
    t, scope, tree = request.target, control._scope, control._tree
    actual_os = "MACOS" if sys.platform == "darwin" else "LINUX" if sys.platform == "linux" else ""
    if (
        t.os_family != actual_os
        or t.workspace_root != tree.workspace
        or t.workspace_identity_sha256 != _directory_hash(tree.workspace, tree.workspace_stat, tree.uid, tree.gid)
        or t.db_path != scope.canonical_db_path
        or t.parent_path != scope.canonical_parent_path
        or t.parent_identity_sha256 != scope.parent_identity_sha256
        or t.scope_sha256 != scope.scope_sha256
    ):
        raise _error("OUTER_BINDING_INVALID", "SCOPE_INVALID")
    if fresh:
        _check_scope(tree.workspace, scope)
        if t.database_identity_sha256 != scope.database_observation_identity_sha256:
            raise _error("OUTER_BINDING_INVALID", "TARGET_IDENTITY_INVALID")


def _history_head(db: sqlite3.Connection, readback: HostStoreCutoverOuterReadbackV2) -> tuple[str, str, str | None]:
    """只读验证未来E2投影/谱系，返回audit前驱；绝不分配epoch或写state。

    Args:
        db: lease内唯一actual SQLite连接。
        readback: 签名明确列出的readback字段；语义见本函数概览。
    Returns:
        本函数概览所述的 tuple[str, str, str | None] 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    req = readback.request
    rows = _rows(db, "SELECT * FROM quiescence_attempt_v2 WHERE outer_attempt_id=?", (req.outer_attempt_id,))
    if not rows:
        if readback.preparation is not None:
            return "PREPARED", readback.preparation.preparation_sha256, None
        return "OUTER_CREATED", req.outer_request_sha256, None
    if len(rows) != 1 or readback.preparation is None:
        raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
    row = rows[0]
    key = decode_host_store_quiescence_evidence_record_v2(_sql_blob(row, "attempt_key_bytes"))
    allocation = decode_host_store_quiescence_evidence_record_v2(_sql_blob(row, "allocation_bytes"))
    if (
        type(key) is not HostStoreQuiescenceAttemptKeyV2
        or type(allocation) is not HostStoreQuiescenceEpochAllocationV2
        or key.outer_attempt_id != req.outer_attempt_id
        or key.scope_sha256 != req.target.scope_sha256
        or key.attempt_key_sha256 != _sql_text(row, "attempt_key_sha256")
        or key.scope_sha256 != _sql_text(row, "scope_sha256")
        or allocation.attempt_key_sha256 != key.attempt_key_sha256
        or allocation.scope_sha256 != key.scope_sha256
        or allocation.outer_attempt_id != key.outer_attempt_id
        or allocation.allocation_sha256 != _sql_text(row, "allocation_sha256")
        or allocation.admission_block_epoch != _sql_int(row, "admission_block_epoch")
    ):
        raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
    states = _rows(db, "SELECT * FROM quiescence_state_v2 WHERE attempt_key_sha256=?", (key.attempt_key_sha256,))
    if not states:
        return "EPOCH_ALLOCATED", allocation.allocation_sha256, None
    # L0只消费最终可归责引用。E2仍独占state producer/context guards与完整恢复调度。
    binding_rows = [r for r in states if _sql_text(r, "slot") == "BINDING"]
    terminal_rows = [r for r in states if _sql_text(r, "slot") == "CLOSE"]
    if len(binding_rows) != 1:
        raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
    from_binding = decode_host_store_quiescence_evidence_record_v2(_sql_blob(binding_rows[0], "state_bytes"))
    if type(from_binding) is not HostStoreQuiescenceRequestBindingV2:
        raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
    if (
        from_binding.allocation_sha256 != allocation.allocation_sha256
        or from_binding.predecessor_state_sha256 != allocation.allocation_sha256
        or from_binding.outer_attempt_id != req.outer_attempt_id
        or from_binding.admission_block_epoch != allocation.admission_block_epoch
        or from_binding.canonical_request_bytes != _bound_request_bytes(readback, allocation.admission_block_epoch)
    ):
        raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
    previous_state, previous_hash = "REQUEST_BOUND", from_binding.binding_sha256
    projections: dict[str, tuple[str, str]] = {"BINDING": ("REQUEST_BOUND", previous_hash)}
    for slot, expected in (
        ("BEGIN", "BEGIN_PUBLISHED"),
        ("SAMPLE1", "SAMPLE1_PUBLISHED"),
        ("SAMPLE2", "SAMPLE2_PUBLISHED"),
    ):
        matches = [r for r in states if _sql_text(r, "slot") == slot]
        if matches:
            record = decode_host_store_quiescence_evidence_record_v2(_sql_blob(matches[0], "state_bytes"))
            state, digest, predecessor = _publication_projection(record, from_binding)
            required = {"BEGIN": "REQUEST_BOUND", "SAMPLE1": "BEGIN_PUBLISHED", "SAMPLE2": "SAMPLE1_PUBLISHED"}[slot]
            if state != expected or previous_state != required or predecessor != previous_hash:
                raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
            previous_state, previous_hash = state, digest
            projections[slot] = (state, digest)
    reason: str | None = None
    if terminal_rows:
        record = decode_host_store_quiescence_evidence_record_v2(_sql_blob(terminal_rows[0], "state_bytes"))
        state, digest, predecessor = _publication_projection(record, from_binding)
        if predecessor != previous_hash:
            raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
        if type(record) is HostStoreQuiescenceTerminalV2:
            if record.expected_state != previous_state or record.expected_state_sha256 != previous_hash:
                raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
            reason = record.reason
        elif state != "ATTESTATION_PUBLISHED" or previous_state != "SAMPLE2_PUBLISHED":
            raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
        previous_state, previous_hash = state, digest
        projections["CLOSE"] = (state, digest)
    for state_row in states:
        slot = _sql_text(state_row, "slot")
        if (
            slot not in projections
            or projections[slot] != (_sql_text(state_row, "kind"), _sql_text(state_row, "state_sha256"))
            or _sql_text(state_row, "binding_sha256") != from_binding.binding_sha256
        ):
            raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
        decoded = decode_host_store_quiescence_evidence_record_v2(_sql_blob(state_row, "state_bytes"))
        if type(decoded) is HostStoreQuiescenceRequestBindingV2:
            predecessor = decoded.predecessor_state_sha256
        else:
            _, _, predecessor = _publication_projection(decoded, from_binding)
        if predecessor != _sql_text(state_row, "predecessor_state_sha256"):
            raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
    _validate_nested_history(from_binding, states, readback.preparation.monotonic_epoch_identity_sha256)
    return previous_state, previous_hash, reason


def _validate_nested_history(
    binding: HostStoreQuiescenceRequestBindingV2,
    states: tuple[sqlite3.Row, ...],
    expected_epoch: str,
) -> None:
    """只读核实际相邻P0载荷；stateless E1记录合法不能替代存储前驱关系。

    Args:
        binding: 已核对outer/PREPARED投影的实际stored binding。
        states: 同一attempt从actual连接读取的完整state行。
        expected_epoch: 原PREPARED签发时固定的时钟代。
    Returns:
        无；不采样、不等待、不写入任何E2状态。
    Raises:
        HostStoreCutoverOuterErrorV2: 相邻载荷、request或epoch拼接不一致。
        ValueError, HostStoreQuiescenceError: P0公开codec或pure finalize拒绝原始字节。
    """
    begin: HostStoreLegacyWriterQuiescenceBeginV1 | None = None
    sample1: HostStoreLegacyWriterQuiescenceSample1ContinuationV1 | None = None
    sample2: HostStoreLegacyWriterQuiescenceSample2ContinuationV1 | None = None
    final: HostStoreQuiescenceAttestationPublicationV2 | None = None
    for row in states:
        value = decode_host_store_quiescence_evidence_record_v2(_sql_blob(row, "state_bytes"))
        if type(value) is HostStoreQuiescenceBeginPublicationV2:
            begin = decode_host_store_legacy_writer_quiescence_begin_v1(value.begin_bytes)
        elif type(value) is HostStoreQuiescenceSamplePublicationV2:
            if value.sample_ordinal == 1:
                sample1 = decode_host_store_legacy_writer_quiescence_sample1_continuation_v1(value.continuation_bytes)
            else:
                sample2 = decode_host_store_legacy_writer_quiescence_sample2_continuation_v1(value.continuation_bytes)
        elif type(value) is HostStoreQuiescenceAttestationPublicationV2:
            final = value
    for record in (begin, sample1, sample2):
        if record is not None and (
            record.canonical_request_sha256 != binding.canonical_request_sha256
            or record.admission_block_epoch != binding.admission_block_epoch
            or record.monotonic_epoch_identity_sha256 != expected_epoch
        ):
            raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
    if sample1 is not None and (
        begin is None
        or sample1.begin_sha256 != begin.begin_sha256
        or sample1.now0_monotonic_ns != begin.now0_monotonic_ns
        or sample1.wait_target_monotonic_ns != begin.wait_target_monotonic_ns
    ):
        raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
    if sample2 is not None:
        if sample1 is None:
            raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
        # 复用公开纯验证器，禁止复制P0 timing/inventory私有guard或重采provider。
        request = decode_host_store_legacy_writer_quiescence_request_v1(binding.canonical_request_bytes)
        actual = finalize_host_store_legacy_writer_quiescence_v1(request=request, sample1=sample1, sample2=sample2)
        if final is not None and final.readback_bytes != encode_host_store_legacy_writer_quiescence_v1(actual):
            raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")


def _bound_request_bytes(readback: HostStoreCutoverOuterReadbackV2, epoch: int) -> bytes:
    """仅纯重构producer应绑定的P0模板以校验投影；不创建binding/state。

    Args:
        readback: 签名明确列出的readback字段；语义见本函数概览。
        epoch: 签名明确列出的epoch字段；语义见本函数概览。
    Returns:
        本函数概览所述的 bytes 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    req, prep = readback.request, readback.preparation
    if prep is None:
        raise _error("OUTER_BINDING_INVALID", "PREPARATION_REQUIRED")
    t, a = req.target, req.accepted
    return encode_host_store_legacy_writer_quiescence_request_v1(
        build_host_store_legacy_writer_quiescence_request_v1(
            outer_attempt_id=req.outer_attempt_id,
            os_family=t.os_family,
            workspace_root=t.workspace_root,
            workspace_identity_sha256=t.workspace_identity_sha256,
            db_path=t.db_path,
            database_identity_sha256=t.database_identity_sha256,
            parent_path=t.parent_path,
            parent_identity_sha256=t.parent_identity_sha256,
            p0_accepted_implementation_sha256=a.p0_accepted_implementation_sha256,
            f0_core_accepted_implementation_sha256=a.f0_core_accepted_implementation_sha256,
            f0_deployment_accepted_implementation_sha256=a.f0_deployment_accepted_implementation_sha256,
            f0_deployment_install_receipt_sha256=a.f0_deployment_install_receipt_sha256,
            admission_block_epoch=epoch,
            official_launcher_registry=prep.official_launcher_registry,
            nonce=req.nonce,
            issued_at_utc_us=prep.issued_at_utc_us,
            expires_at_utc_us=prep.expires_at_utc_us,
            issued_monotonic_ns=prep.issued_monotonic_ns,
            expires_monotonic_ns=prep.expires_monotonic_ns,
        )
    )


def _publication_projection(
    record: HostStoreQuiescenceEvidenceRecordV2,
    binding: HostStoreQuiescenceRequestBindingV2,
) -> tuple[str, str, str]:
    """核未来E2存储record的共同谱系投影；不复制P0计时/采样guard。

    Args:
        record: 待核验的完整不可变记录。
        binding: 签名明确列出的binding字段；语义见本函数概览。
    Returns:
        本函数概览所述的 tuple[str, str, str] 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    if not isinstance(
        record,
        (
            HostStoreQuiescenceBeginPublicationV2,
            HostStoreQuiescenceSamplePublicationV2,
            HostStoreQuiescenceAttestationPublicationV2,
            HostStoreQuiescenceTerminalV2,
        ),
    ):
        raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
    if (
        record.binding_sha256 != binding.binding_sha256
        or record.outer_attempt_id != binding.outer_attempt_id
        or record.canonical_request_sha256 != binding.canonical_request_sha256
        or record.admission_block_epoch != binding.admission_block_epoch
    ):
        raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
    digest = record.terminal_sha256 if isinstance(record, HostStoreQuiescenceTerminalV2) else record.publication_sha256
    return record.state, digest, record.predecessor_state_sha256


def _readback(
    db: sqlite3.Connection, control: HostStoreCutoverControlV2, raw: bytes
) -> HostStoreCutoverOuterReadbackV2 | None:
    """保留L0原全局优先级，再调用共享已选谱系读取。

    Args:
        db: 唯一实际连接。
        control: 已绑定的控制所有者。
        raw: 原始执行标识。
    Returns:
        完整已选记录或真实缺席。
    Raises:
        HostStoreCutoverOuterErrorV2: 格式、全局历史或已选图错误。
        ValueError, sqlite3.Error: 原公开codec或实际SQLite失败。
    """
    _bytes(raw, 16)
    if _rows(db, "PRAGMA foreign_key_check") or _catalog(db) != _expected_catalog():
        raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID")
    scope = control._scope.scope_sha256
    count_rows = _rows(
        db,
        "SELECT COUNT(*) AS n, MIN(admission_block_epoch) AS first, MAX(admission_block_epoch) AS last FROM quiescence_attempt_v2 WHERE scope_sha256=?",
        (scope,),
    )
    counters = _rows(db, "SELECT last_epoch FROM quiescence_scope_counter_v2 WHERE scope_sha256=?", (scope,))
    count = _sql_int(count_rows[0], "n")
    if bool(counters) != bool(count) or (
        counters
        and (
            _sql_int(counters[0], "last_epoch") != _sql_int(count_rows[0], "last")
            or _sql_int(count_rows[0], "first") != 0
            or _sql_int(counters[0], "last_epoch") + 1 != count
        )
    ):
        raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
    return _selected_readback(db, control, raw)


def _selected_readback(
    db: sqlite3.Connection, control: HostStoreCutoverControlV2, raw: bytes
) -> HostStoreCutoverOuterReadbackV2 | None:
    """从actual连接读完整canonical前驱；partial、orphan、跨scope不冒作None。

    Args:
        db: lease内唯一actual SQLite连接。
        control: 签名明确列出的control字段；语义见本函数概览。
        raw: 既有原始十六字节outer标识。
    Returns:
        本函数概览所述的 HostStoreCutoverOuterReadbackV2 | None 结果。
    Raises:
        HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
        OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
    """
    _bytes(raw, 16)
    scope = control._scope.scope_sha256
    requests = _rows(db, "SELECT * FROM f0_core_outer_cutover_requests_v2 WHERE outer_attempt_id=?", (raw,))
    events = _rows(db, "SELECT * FROM f0_core_outer_cutover_events_v2 WHERE outer_attempt_id=? ORDER BY slot", (raw,))
    if not requests:
        if events or _rows(db, "SELECT attempt_key_sha256 FROM quiescence_attempt_v2 WHERE outer_attempt_id=?", (raw,)):
            raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
        return None
    row = requests[0]
    if _sql_text(row, "scope_sha256") != scope:
        raise _error("OUTER_BINDING_INVALID", "SCOPE_INVALID")
    payload = _sql_blob(row, "canonical_outer_request_bytes")
    request = decode_host_store_cutover_outer_record_v2(payload)
    if (
        type(request) is not HostStoreCutoverOuterRequestV2
        or request.outer_attempt_id != raw
        or hashlib.sha256(payload).hexdigest() != _sql_text(row, "canonical_outer_request_file_sha256")
    ):
        raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
    _request_target(control, request, fresh=False)
    preparation: HostStoreCutoverOuterPreparationV2 | None = None
    abort: HostStoreCutoverOuterAbortV2 | None = None
    for event in events:
        value = decode_host_store_cutover_outer_record_v2(_sql_blob(event, "event_bytes"))
        if _sql_text(event, "scope_sha256") != scope:
            raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
        slot = _sql_text(event, "slot")
        if (
            slot == "PREPARED"
            and type(value) is HostStoreCutoverOuterPreparationV2
            and _sql_text(event, "kind") == "PREPARED"
        ):
            preparation = value
            digest = value.preparation_sha256
        elif slot == "CLOSED" and type(value) is HostStoreCutoverOuterAbortV2 and _sql_text(event, "kind") == "ABORTED":
            abort = value
            digest = value.abort_sha256
        else:
            raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
        if digest != _sql_text(event, "event_sha256"):
            raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
    result = HostStoreCutoverOuterReadbackV2(request=request, preparation=preparation, abort=abort)
    state, head_sha, reason = _history_head(db, result)
    if abort is not None and (
        abort.expected_state != state
        or abort.expected_state_sha256 != head_sha
        or (reason is not None and abort.reason != reason)
    ):
        raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
    return result


class HostStoreCutoverControlLeaseV2:
    """固定control的单live lease；不暴露raw SQL、连接、FD或任意path入口。"""

    def __init__(self, control: HostStoreCutoverControlV2) -> None:
        """仅acquire内部创建；伪造实例不等于control登记的live lease。

        Args:
            control: 签名明确列出的control字段；语义见本函数概览。
        Returns:
            无。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        self._control = control
        self._live_flag = True

    def _evidence_receiver_v2(self) -> HostStoreCutoverControlV2:
        """在candidate codec之前纯校验创建能力/PID，不触达FD或SQL。

        Args:
            无。
        Returns:
            原登记的实际Control。
        Raises:
            HostStoreCutoverOuterErrorV2: 伪造、closed、fork或poison。
        """
        try:
            c = self._control
            if type(c) is not HostStoreCutoverControlV2 or c._lease is not self or not self._live_flag:
                raise _error("OUTER_BINDING_INVALID", "HANDLE_INVALID")
            c._pid_check()
            if c._closed or c._poisoned or c._close_uncertain or c._pid in _UNCERTAIN_PIDS or not c._locked:
                raise _error("OUTER_BINDING_INVALID", "HANDLE_INVALID")
        except AttributeError:
            raise _error("OUTER_BINDING_INVALID", "HANDLE_INVALID") from None
        return c

    def _evidence_transaction_v2(self) -> AbstractContextManager[sqlite3.Connection]:
        """先纯校验能力，再返回唯一连接的短事务上下文。

        Args:
            无。
        Returns:
            同源实际连接上下文，不允许caller替换连接。
        Raises:
            HostStoreCutoverOuterErrorV2: 能力校验失败。
        """
        self._evidence_receiver_v2()
        return self._evidence_transaction_body_v2()

    def _evidence_bound_connection_v2(self, *, active: bool) -> sqlite3.Connection:
        """核对 E2 原连接的物理绑定和事务状态，失败时永久失效。

        Args:
            active: 本次调用是否必须位于已开启的事务中。
        Returns:
            租约唯一的实际 SQLite 连接。
        Raises:
            HostStoreCutoverOuterErrorV2: 能力、物理绑定或事务状态未证明。
        """
        c = self._evidence_receiver_v2()
        try:
            db = self._connection()
            if db.in_transaction is not active:
                raise _error("OUTER_BINDING_INVALID", "HANDLE_INVALID")
        except BaseException as error:
            try:
                c._invalidate()
            finally:
                if isinstance(error, HostStoreCutoverOuterErrorV2) and error.detail_code == "CLOSE_FAILED":
                    c._uncertain()
            if isinstance(error, HostStoreCutoverOuterErrorV2):
                raise
            raise _error("OUTER_BINDING_INVALID", "HANDLE_INVALID") from None
        return db

    @contextmanager
    def _evidence_transaction_body_v2(self) -> Iterator[sqlite3.Connection]:
        """实际入场时重核物理绑定，未知退出永久失效。

        Args:
            无。
        Returns:
            唯一连接的生成器，供固定上下文使用。
        Raises:
            HostStoreCutoverOuterErrorV2: 事务或持久性未证明。
            BaseException: 已知回滚后的原业务失败。
        """
        db = self._evidence_bound_connection_v2(active=False)
        c = self._control
        try:
            db.execute("BEGIN IMMEDIATE")
        except BaseException:
            c._invalidate()
            raise _error("OUTER_BINDING_INVALID", "HANDLE_INVALID") from None
        try:
            yield db
        except BaseException as error:
            if c._db is db and not c._poisoned:
                try:
                    db.rollback()
                    if db.in_transaction:
                        raise sqlite3.OperationalError("E2_ROLLBACK_PENDING")
                except BaseException:
                    c._invalidate()
                    raise _error("OUTER_DURABILITY_UNPROVEN", "COMMIT_UNKNOWN") from None
            if isinstance(error, (sqlite3.Error, OSError)):
                if not c._poisoned:
                    c._invalidate()
                detail: _Detail = "FORMAT_INVALID" if isinstance(error, sqlite3.Error) else "ROOT_INVALID"
                raise _error("OUTER_BINDING_INVALID", detail) from None
            raise
        else:
            c._commit()
            try:
                if c._db is not db or db.in_transaction:
                    raise _error("OUTER_DURABILITY_UNPROVEN", "COMMIT_UNKNOWN")
                c._live()
                _fsync(c._tree.root_fd)
            except BaseException:
                if not c._poisoned:
                    c._invalidate()
                raise

    def _evidence_outer_readback_v2(
        self,
        *,
        maintenance_scope: HostStoreMaintenanceScopeV1,
        outer: HostStoreCutoverOuterReadyV2,
        private_creation_umask_authority: HostStorePrivateCreationUmaskAuthorityV1,
    ) -> HostStoreCutoverOuterReadbackV2:
        """在当前事务读取完整已选事实，不以其它历史撤销旧exact。

        Args:
            maintenance_scope: 构造时绑定的完整范围。
            outer: 原不可变准备聚合。
            private_creation_umask_authority: 原真实创建权限。
        Returns:
            实际连接中完整已选记录。
        Raises:
            HostStoreCutoverOuterErrorV2: 能力、范围或已选图不一致。
            ValueError, sqlite3.Error: 原codec或实际SQL失败。
        """
        db = self._evidence_bound_connection_v2(active=True)
        if type(outer) is not HostStoreCutoverOuterReadyV2:
            raise _error("OUTER_CODEC_INVALID", "FIELD_INVALID")
        _check_authority(private_creation_umask_authority)
        if private_creation_umask_authority is not self._control._authority:
            raise _error("OUTER_BINDING_INVALID", "HANDLE_INVALID")
        if type(maintenance_scope) is not HostStoreMaintenanceScopeV1 or maintenance_scope != self._control._scope:
            raise _error("OUTER_BINDING_INVALID", "SCOPE_INVALID")
        if _catalog(db) != _expected_catalog():
            raise _error("OUTER_BINDING_INVALID", "FORMAT_INVALID")
        _ready_context(outer.request, outer.preparation)
        value = _selected_readback(db, self._control, outer.request.outer_attempt_id)
        if value is None or value.preparation is None:
            raise _error("OUTER_BINDING_INVALID", "PREPARATION_REQUIRED")
        if value.request != outer.request or value.preparation != outer.preparation:
            raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
        return value

    def _evidence_current_outer_readback_v2(
        self,
        *,
        maintenance_scope: HostStoreMaintenanceScopeV1,
        outer: HostStoreCutoverOuterReadyV2,
        private_creation_umask_authority: HostStorePrivateCreationUmaskAuthorityV1,
    ) -> HostStoreCutoverOuterReadbackV2:
        """同事务审计scope双向谱系，只有真实唯一current可新增。

        Args:
            maintenance_scope: 已绑定完整范围。
            outer: 原不可变准备聚合。
            private_creation_umask_authority: 原真实创建权限。
        Returns:
            唯一合法current的实际完整记录。
        Raises:
            HostStoreCutoverOuterErrorV2: 当前性、孤立项或历史链不成立。
            ValueError, sqlite3.Error: 原codec或实际SQL失败。
        """
        selected = self._evidence_outer_readback_v2(
            maintenance_scope=maintenance_scope,
            outer=outer,
            private_creation_umask_authority=private_creation_umask_authority,
        )
        if selected.abort is not None:
            raise _error("OUTER_BINDING_INVALID", "CLOSED_ATTEMPT")
        db = self._evidence_bound_connection_v2(active=True)
        scope = maintenance_scope.scope_sha256
        requests = _rows(
            db,
            "SELECT outer_attempt_id,scope_sha256,canonical_outer_request_bytes,canonical_outer_request_file_sha256 FROM f0_core_outer_cutover_requests_v2 WHERE scope_sha256=? ORDER BY outer_attempt_id",
            (scope,),
        )
        events = _rows(
            db,
            "SELECT outer_attempt_id,scope_sha256,slot,kind,event_sha256,event_bytes FROM f0_core_outer_cutover_events_v2 WHERE scope_sha256=? OR outer_attempt_id IN (SELECT outer_attempt_id FROM f0_core_outer_cutover_requests_v2 WHERE scope_sha256=?) ORDER BY outer_attempt_id,slot",
            (scope, scope),
        )
        witnesses = _rows(
            db,
            "SELECT r.outer_attempt_id,r.scope_sha256,c.outer_attempt_id AS closed_raw,c.scope_sha256 AS closed_scope,c.slot,c.kind,c.event_sha256,c.event_bytes FROM f0_core_outer_cutover_requests_v2 AS r LEFT JOIN f0_core_outer_cutover_events_v2 AS c ON c.outer_attempt_id=r.outer_attempt_id AND c.slot='CLOSED' WHERE r.scope_sha256=? ORDER BY r.outer_attempt_id",
            (scope,),
        )
        orphans = _rows(
            db,
            "SELECT a.attempt_key_sha256,a.scope_sha256,a.outer_attempt_id,a.admission_block_epoch,a.attempt_key_bytes,a.allocation_bytes,a.allocation_sha256 FROM quiescence_attempt_v2 AS a LEFT JOIN f0_core_outer_cutover_requests_v2 AS r ON r.scope_sha256=a.scope_sha256 AND r.outer_attempt_id=a.outer_attempt_id WHERE a.scope_sha256=? AND r.outer_attempt_id IS NULL ORDER BY a.admission_block_epoch,a.attempt_key_sha256",
            (scope,),
        )
        if orphans:
            raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
        checked: dict[bytes, HostStoreCutoverOuterReadbackV2] = {}
        current: list[bytes] = []
        for row in requests:
            raw = _sql_blob(row, "outer_attempt_id")
            value = _selected_readback(db, self._control, raw)
            if value is None or raw in checked or _sql_text(row, "scope_sha256") != scope:
                raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
            checked[raw] = value
            if value.abort is None:
                current.append(raw)
        for row in events:
            raw = _sql_blob(row, "outer_attempt_id")
            if raw not in checked or _sql_text(row, "scope_sha256") != scope:
                raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
        for row in witnesses:
            raw = _sql_blob(row, "outer_attempt_id")
            fields = tuple(
                row[k] is None for k in ("closed_raw", "closed_scope", "slot", "kind", "event_sha256", "event_bytes")
            )
            if raw not in checked or (any(fields) and not all(fields)):
                raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
            if all(fields) != (checked[raw].abort is None):
                raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
        for row in db.execute(
            "SELECT attempt_key_sha256,scope_sha256,outer_attempt_id,admission_block_epoch,attempt_key_bytes,allocation_bytes,allocation_sha256 FROM quiescence_attempt_v2 WHERE scope_sha256=? ORDER BY admission_block_epoch,attempt_key_sha256",
            (scope,),
        ):
            if type(row) is not sqlite3.Row or len(row) != 7:
                raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
            value = checked.get(_sql_blob(row, "outer_attempt_id"))
            if value is None or value.preparation is None:
                raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
            _history_head(db, value)
        if current != [outer.request.outer_attempt_id]:
            raise _error("OUTER_CREATE_CONFLICT", "UNFINISHED_SCOPE_ATTEMPT")
        return selected

    def _invalidate_evidence_control_v2(self) -> None:
        """使ACK不确定的旧能力永久失效，清理未知保持优先。

        Args:
            无。
        Returns:
            无返回。
        Raises:
            HostStoreCutoverOuterErrorV2: 能力无效或关闭未知。
        """
        self._control._pid_check()
        if self._control._close_uncertain:
            raise _error("OUTER_DURABILITY_UNPROVEN", "CLOSE_FAILED")
        if (
            self._control._poisoned
            and self._control._closed
            and self._control._db is None
            and not self._control._locked
        ):
            # 下层已经确认失效时只确认事实，不重试SQL close/FD close/unlock。
            return
        if not self._live_flag or self._control._poisoned:
            raise _error("OUTER_BINDING_INVALID", "HANDLE_INVALID")
        self._control._invalidate()

    def _connection(self) -> sqlite3.Connection:
        """先核唯一live登记和PID/物理绑定；失效旧能力I/O0拒绝。

        Args:
            无。
        Returns:
            本函数概览所述的 sqlite3.Connection 结果。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        c = self._control
        c._pid_check()
        if not self._live_flag or c._lease is not self or not c._locked:
            raise _error("OUTER_BINDING_INVALID", "HANDLE_INVALID")
        c._live()
        if c._db is None:
            raise _error("OUTER_BINDING_INVALID", "HANDLE_INVALID")
        return c._db

    def _begin(self) -> sqlite3.Connection:
        """开始短CAS事务；不跨provider/wait或外部回调。

        Args:
            无。
        Returns:
            本函数概览所述的 sqlite3.Connection 结果。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        db = self._connection()
        try:
            db.execute("BEGIN IMMEDIATE")
        except sqlite3.Error:
            self._control._invalidate()
            raise _error("OUTER_BINDING_INVALID", "HANDLE_INVALID") from None
        return db

    def _rollback(self, db: sqlite3.Connection) -> None:
        """只回滚本次尚未COMMIT的失败操作；未知结果poison，不复活旧连接。

        Args:
            db: lease内唯一actual SQLite连接。
        Returns:
            无。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        if self._control._db is db and not self._control._poisoned:
            try:
                db.rollback()
            except sqlite3.Error:
                self._control._invalidate()
                raise _error("OUTER_DURABILITY_UNPROVEN", "COMMIT_UNKNOWN") from None

    def _operation_failed(self, db: sqlite3.Connection, error: BaseException) -> NoReturn:
        """回滚已知未提交操作；底层身份/SQLite错误失效owner，typed合同错误原样保留。

        Args:
            db: lease内唯一actual SQLite连接。
            error: 本次操作的原异常，按有限合同传播。
        Returns:
            本函数概览所述的 NoReturn 结果。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        self._rollback(db)
        if isinstance(error, HostStoreCutoverOuterErrorV2) and error.detail_code == "CLOSE_FAILED":
            try:
                self._control._invalidate()
            finally:
                self._control._uncertain()
            raise error
        if isinstance(error, (OSError, sqlite3.Error)):
            self._control._invalidate()
            detail: _Detail = "ROOT_INVALID" if isinstance(error, OSError) else "FORMAT_INVALID"
            raise _error("OUTER_BINDING_INVALID", detail) from None
        raise error

    def _ack(self, db: sqlite3.Connection, scope: str, raw: bytes) -> HostStoreCutoverOuterReadbackV2 | None:
        """COMMIT成功后重核path/FD并从actual读回；namespace证明后再核一次才ACK。

        Args:
            db: lease内唯一actual SQLite连接。
            scope: 已验证的维护范围或其精确摘要。
            raw: 既有原始十六字节outer标识。
        Returns:
            本函数概览所述的 HostStoreCutoverOuterReadbackV2 | None 结果。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        try:
            self._control._live()
            result = self._read(db, scope, raw)
            _fsync(self._control._tree.root_fd)
            self._control._live()
            return result
        except BaseException as error:
            self._operation_failed(db, error)

    def _read(self, db: sqlite3.Connection, scope: str, raw: bytes) -> HostStoreCutoverOuterReadbackV2 | None:
        """核精确scope/key后读actual完整前驱；不按latest接管。

        Args:
            db: lease内唯一actual SQLite连接。
            scope: 已验证的维护范围或其精确摘要。
            raw: 既有原始十六字节outer标识。
        Returns:
            本函数概览所述的 HostStoreCutoverOuterReadbackV2 | None 结果。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        if _hash(scope) != self._control._scope.scope_sha256:
            raise _error("OUTER_BINDING_INVALID", "SCOPE_INVALID")
        return _readback(db, self._control, raw)

    def read_outer_request(
        self, *, scope_sha256: str, outer_attempt_id: bytes
    ) -> HostStoreCutoverOuterReadbackV2 | None:
        """读取精确key；仅全无关联记录返回None，partial/绑定错误抛typed错误。

        Args:
            scope_sha256: 签名明确列出的scope_sha256字段；语义见本函数概览。
            outer_attempt_id: 签名明确列出的outer_attempt_id字段；语义见本函数概览。
        Returns:
            本函数概览所述的 HostStoreCutoverOuterReadbackV2 | None 结果。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        db = self._begin()
        try:
            result = self._read(db, scope_sha256, outer_attempt_id)
        except BaseException as error:
            self._operation_failed(db, error)
        self._control._commit()
        actual = self._ack(db, scope_sha256, outer_attempt_id)
        if actual != result:
            raise _error("OUTER_DURABILITY_UNPROVEN", "EXACT_READBACK_FAILED")
        return actual

    def create_outer_request(self, *, request: HostStoreCutoverOuterRequestV2) -> HostStoreCutoverOuterReadbackV2:
        """先existing完整bytes，再创建唯一未关闭intent；COMMIT后exact actual读回。

        Args:
            request: 完整外层意图或其纯P0投影。
        Returns:
            本函数概览所述的 HostStoreCutoverOuterReadbackV2 结果。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        payload = encode_host_store_cutover_outer_record_v2(request)
        db = self._begin()
        try:
            existing = self._read(db, request.target.scope_sha256, request.outer_attempt_id)
            if existing is not None:
                if encode_host_store_cutover_outer_record_v2(existing.request) != payload:
                    raise _error("OUTER_CREATE_CONFLICT", "REQUEST_BYTES_CONFLICT")
            else:
                _request_target(self._control, request, fresh=True)
                for row in _rows(
                    db,
                    "SELECT outer_attempt_id FROM f0_core_outer_cutover_requests_v2 WHERE scope_sha256=?",
                    (request.target.scope_sha256,),
                ):
                    old = self._read(db, request.target.scope_sha256, _sql_blob(row, "outer_attempt_id"))
                    if old is None or old.abort is None:
                        raise _error("OUTER_CREATE_CONFLICT", "UNFINISHED_SCOPE_ATTEMPT")
                db.execute(
                    "INSERT INTO f0_core_outer_cutover_requests_v2 VALUES (?,?,?,?)",
                    (
                        request.outer_attempt_id,
                        request.target.scope_sha256,
                        payload,
                        hashlib.sha256(payload).hexdigest(),
                    ),
                )
        except BaseException as error:
            self._operation_failed(db, error)
        self._control._commit()
        result = self._ack(db, request.target.scope_sha256, request.outer_attempt_id)
        if result is None or encode_host_store_cutover_outer_record_v2(result.request) != payload:
            raise _error("OUTER_DURABILITY_UNPROVEN", "EXACT_READBACK_FAILED")
        return result

    def publish_outer_preparation(
        self, *, preparation: HostStoreCutoverOuterPreparationV2
    ) -> HostStoreCutoverOuterReadyV2:
        """发布不可变准备结果；existing exact优先，无allocation后才新写。

        Args:
            preparation: 已固定的准备记录。
        Returns:
            本函数概览所述的 HostStoreCutoverOuterReadyV2 结果。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        payload = encode_host_store_cutover_outer_record_v2(preparation)
        db = self._begin()
        scope = self._control._scope.scope_sha256
        try:
            readback = self._read(db, scope, preparation.outer_attempt_id)
            if readback is None:
                raise _error("OUTER_BINDING_INVALID", "PREPARATION_REQUIRED")
            if readback.preparation is not None:
                if encode_host_store_cutover_outer_record_v2(readback.preparation) != payload:
                    raise _error("OUTER_CREATE_CONFLICT", "PREPARATION_BYTES_CONFLICT")
            else:
                if readback.abort is not None:
                    raise _error("OUTER_BINDING_INVALID", "CLOSED_ATTEMPT")
                _request_target(self._control, readback.request, fresh=True)
                _ready_context(readback.request, preparation)
                if _rows(
                    db,
                    "SELECT attempt_key_sha256 FROM quiescence_attempt_v2 WHERE outer_attempt_id=?",
                    (preparation.outer_attempt_id,),
                ):
                    raise _error("OUTER_CREATE_CONFLICT", "EXPECTED_PREDECESSOR_MISMATCH")
                marker = _marker_bytes(readback.request)
                marker_fd = os.open(
                    self._control._scope.marker_path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW | os.O_CLOEXEC
                )
                try:
                    info = os.fstat(marker_fd)
                    _check_regular(info, self._control._tree.uid, self._control._tree.gid)
                    if (
                        info.st_size != len(marker)
                        or os.pread(marker_fd, len(marker) + 1, 0) != marker
                        or os.pread(marker_fd, 1, len(marker))
                    ):
                        raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
                    if _full_identity(info) != _full_identity(os.fstat(marker_fd)) or _core_identity(
                        info
                    ) != _core_identity(os.stat(self._control._scope.marker_path, follow_symlinks=False)):
                        raise _error("OUTER_CODEC_INVALID", "CONTEXT_MISMATCH")
                finally:
                    _close(marker_fd)
                db.execute(
                    "INSERT INTO f0_core_outer_cutover_events_v2 VALUES (?,?,?,?,?,?)",
                    (
                        preparation.outer_attempt_id,
                        scope,
                        "PREPARED",
                        "PREPARED",
                        preparation.preparation_sha256,
                        payload,
                    ),
                )
        except BaseException as error:
            self._operation_failed(db, error)
        self._control._commit()
        result = self._ack(db, scope, preparation.outer_attempt_id)
        if result is None or result.preparation != preparation:
            raise _error("OUTER_DURABILITY_UNPROVEN", "EXACT_READBACK_FAILED")
        return HostStoreCutoverOuterReadyV2(request=result.request, preparation=preparation)

    def close_outer_attempt(self, *, abort: HostStoreCutoverOuterAbortV2) -> HostStoreCutoverOuterReadbackV2:
        """exact前驱CAS关闭outer；绑定后只接受既有TERMINAL，不造E2 state。

        Args:
            abort: 完整可归责关闭记录。
        Returns:
            本函数概览所述的 HostStoreCutoverOuterReadbackV2 结果。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        payload = encode_host_store_cutover_outer_record_v2(abort)
        db = self._begin()
        try:
            readback = self._read(db, abort.scope_sha256, abort.outer_attempt_id)
            if readback is None:
                raise _error("OUTER_CREATE_CONFLICT", "EXPECTED_PREDECESSOR_MISMATCH")
            if readback.abort is not None:
                if encode_host_store_cutover_outer_record_v2(readback.abort) != payload:
                    raise _error("OUTER_CREATE_CONFLICT", "ABORT_BYTES_CONFLICT")
            else:
                state, digest, reason = _history_head(db, readback)
                if (
                    abort.outer_request_sha256 != readback.request.outer_request_sha256
                    or abort.expected_state != state
                    or abort.expected_state_sha256 != digest
                    or state not in ("OUTER_CREATED", "PREPARED", "EPOCH_ALLOCATED", "TERMINAL")
                    or (reason is not None and reason != abort.reason)
                ):
                    raise _error("OUTER_CREATE_CONFLICT", "EXPECTED_PREDECESSOR_MISMATCH")
                db.execute(
                    "INSERT INTO f0_core_outer_cutover_events_v2 VALUES (?,?,?,?,?,?)",
                    (abort.outer_attempt_id, abort.scope_sha256, "CLOSED", "ABORTED", abort.abort_sha256, payload),
                )
        except BaseException as error:
            self._operation_failed(db, error)
        self._control._commit()
        result = self._ack(db, abort.scope_sha256, abort.outer_attempt_id)
        if result is None or result.abort != abort:
            raise _error("OUTER_DURABILITY_UNPROVEN", "EXACT_READBACK_FAILED")
        return result

    def close(self) -> None:
        """失效本lease，持锁关SQLite后unlock；不复用关闭不确定的能力。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreCutoverOuterErrorV2: 字段、谱系、资源身份或持久性核验不成立。
            OSError, sqlite3.Error: 仅底层内部操作传播原异常，由公开owner映射；P0公开错误保留原合同。
        """
        c = self._control
        c._pid_check()
        if c._close_uncertain:
            raise _error("OUTER_DURABILITY_UNPROVEN", "CLOSE_FAILED")
        if not self._live_flag:
            return
        if c._lease is not self:
            raise _error("OUTER_BINDING_INVALID", "HANDLE_INVALID")
        self._live_flag = False
        c._close_connection()
        c._unlock()
        c._lease = None


__all__ = [
    "open_host_store_cutover_control_v2",
    "HostStoreCutoverControlV2",
    "HostStoreCutoverControlLeaseV2",
    "HostStoreCutoverTargetV2",
    "HostStoreCutoverAcceptedInputsV2",
    "HostStoreCutoverOuterRequestV2",
    "HostStoreCutoverOuterPreparationV2",
    "HostStoreCutoverOuterAbortV2",
    "HostStoreCutoverOuterReadyV2",
    "HostStoreCutoverOuterReadbackV2",
    "HostStoreCutoverOuterErrorV2",
    "build_host_store_cutover_outer_request_v2",
    "build_host_store_cutover_outer_preparation_v2",
    "build_host_store_cutover_outer_abort_v2",
    "HostStoreCutoverOuterRecordV2",
    "encode_host_store_cutover_outer_record_v2",
    "decode_host_store_cutover_outer_record_v2",
]
