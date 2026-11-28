"""HostStore v3 维护范围的文件身份与维护标记的规范字节。"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import stat
import struct
import sys
import threading
import unicodedata
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, ExitStack
from dataclasses import dataclass, fields, replace
from enum import StrEnum
from pathlib import Path
from types import TracebackType
from typing import Literal, Protocol, TextIO, TypeAlias, TypeVar, final, runtime_checkable

from dayu.contracts.agent_canonical_json import (
    CanonicalArray, CanonicalInteger, CanonicalRecord, CanonicalValue,
    encode_canonical_json, parse_canonical_json, require_bounded_integer, require_record_keys,
)
from dayu.contracts.official_launcher_evidence import (
    HostStoreQuiescenceCancellationV1, HostStoreQuiescenceMonotonicClockV1,
    OfficialLauncherEvidenceError, OfficialLauncherEvidenceErrorCodeV1,
    OfficialLauncherRegistrySnapshotProviderV1, OfficialLauncherRegistrySnapshotV1,
    decode_official_launcher_registry_snapshot_v1, encode_official_launcher_registry_snapshot_v1,
)

from dayu.file_lock import acquire_text_file_lock, release_text_file_lock

if os.name == "posix":
    import fcntl

__all__ = (
    'HOST_STORE_OFFICIAL_LEGACY_ADMISSION_V1',
    'HostStoreConnectionAdmissionKindV1',
    'HostStoreMaintenanceStateV1',
    'HostStoreMaintenanceDatabaseStateV1',
    'HostStoreMaintenanceMarkerPublicationDispositionV1',
    'HostStoreMaintenanceMarkerRemovalDispositionV1',
    'HostStorePrivateCreationUmaskAuthorityV1',
    'HostStoreConnectionAdmissionRequestV1',
    'HostStoreConnectionAdmissionReadbackV1',
    'HostStoreTrustedInternalAdmissionReadbackV1',
    'HostStoreTrustedInternalAdmissionVerifierV1',
    'HostStoreTrustedAdmissionUtcClockV1',
    'HostStoreFilesystemLimitsV1',
    'HOST_STORE_FILESYSTEM_LIMITS_V1',
    'HostStoreMaintenanceScopeV1',
    'HostStoreMaintenanceMarkerV1',
    'HostStoreMaintenanceMarkerReadbackV1',
    'HostStoreMaintenanceMarkerRemovalIntentV1',
    'HostStoreMaintenanceMarkerRemovalReadbackV1',
    'HostStoreLegacyWriterQuiescenceRequestV1',
    'HostStoreLegacyWriterQuiescenceBeginV1',
    'HostStoreLegacyWriterQuiescenceSample1ContinuationV1',
    'HostStoreLegacyWriterQuiescenceSample2ContinuationV1',
    'HostStoreLegacyWriterQuiescenceV1',
    'HostStoreConnectionAdmissionDenied',
    'HostStoreMaintenancePersistenceError',
    'HostStoreQuiescenceError',
    'establish_host_store_private_creation_umask_authority_v1',
    'build_host_store_official_legacy_admission_request_v1',
    'build_host_store_trusted_internal_admission_request_v1',
    'encode_host_store_connection_admission_request_v1',
    'decode_host_store_connection_admission_request_v1',
    'encode_host_store_connection_admission_readback_v1',
    'decode_host_store_connection_admission_readback_v1',
    'build_host_store_maintenance_marker_v1',
    'encode_host_store_maintenance_marker_v1',
    'decode_host_store_maintenance_marker_v1',
    'encode_host_store_maintenance_marker_removal_intent_v1',
    'decode_host_store_maintenance_marker_removal_intent_v1',
    'encode_host_store_maintenance_marker_removal_readback_v1',
    'decode_host_store_maintenance_marker_removal_readback_v1',
    'publish_host_store_maintenance_marker_v1',
    'remove_host_store_maintenance_marker_v1',
    'build_host_store_legacy_writer_quiescence_request_v1',
    'encode_host_store_legacy_writer_quiescence_request_v1',
    'decode_host_store_legacy_writer_quiescence_request_v1',
    'encode_host_store_legacy_writer_quiescence_begin_v1',
    'decode_host_store_legacy_writer_quiescence_begin_v1',
    'encode_host_store_legacy_writer_quiescence_sample1_continuation_v1',
    'decode_host_store_legacy_writer_quiescence_sample1_continuation_v1',
    'encode_host_store_legacy_writer_quiescence_sample2_continuation_v1',
    'decode_host_store_legacy_writer_quiescence_sample2_continuation_v1',
    'encode_host_store_legacy_writer_quiescence_v1',
    'decode_host_store_legacy_writer_quiescence_v1',
    'resolve_host_store_maintenance_scope',
    'read_host_store_maintenance_marker',
    'decide_host_store_connection_admission',
    'require_host_store_connection_admission',
    'begin_host_store_legacy_writer_quiescence_v1',
    'capture_host_store_legacy_writer_quiescence_sample1_v1',
    'resume_host_store_legacy_writer_quiescence_sample2_v1',
    'finalize_host_store_legacy_writer_quiescence_v1',
    'attest_host_store_legacy_writer_quiescence',
)

_SCOPE_INVALID: Literal["HOST_STORE_MAINTENANCE_SCOPE_INVALID"] = "HOST_STORE_MAINTENANCE_SCOPE_INVALID"
_MARKER_INVALID = "HOST_STORE_MAINTENANCE_MARKER_CANONICAL_INVALID"
_CONNECTION_DENIED: Literal["HOST_STORE_CONNECTION_ADMISSION_DENIED"] = "HOST_STORE_CONNECTION_ADMISSION_DENIED"
_TRUSTED_ADMISSION_INVALID: Literal["HOST_STORE_TRUSTED_INTERNAL_ADMISSION_INVALID"] = "HOST_STORE_TRUSTED_INTERNAL_ADMISSION_INVALID"
_READBACK_INVALID: Literal["HOST_STORE_CONNECTION_ADMISSION_READBACK_INVALID"] = "HOST_STORE_CONNECTION_ADMISSION_READBACK_INVALID"
_TRUSTED_CLOCK_INVALID: Literal["HOST_STORE_TRUSTED_ADMISSION_CLOCK_INVALID"] = "HOST_STORE_TRUSTED_ADMISSION_CLOCK_INVALID"
_MARKER_TEMPORAL_INVALID: Literal["HOST_STORE_MAINTENANCE_MARKER_TEMPORAL_INVALID"] = "HOST_STORE_MAINTENANCE_MARKER_TEMPORAL_INVALID"
_CUTOVER_OPERATION = "HOST_STORE_V3_CUTOVER_V1"
_PATH_CAP_WITH_NUL = 4096
_MARKER_NAME_BYTES = 101
_MARKER_CONTENT_CAP = 4096
_INT64_MAX = (1 << 63) - 1
_MARKER_SCHEMA = "HOST_STORE_V3_MAINTENANCE_ACTIVE_V1"
_HEX64 = re.compile("[0-9a-f]{64}")
_HEX32 = re.compile("[0-9a-f]{32}")
_U32BE = struct.Struct(">I")
_RESTRICTED_MODE = stat.S_IWGRP | stat.S_IWOTH
_LimitName = Literal["PC_PATH_MAX", "PC_NAME_MAX"]
_MarkerValue = str | int


class HostStoreMaintenanceDatabaseStateV1(StrEnum):
    """数据库槽位的现时文件状态。"""

    ABSENT = "ABSENT"
    EXISTING = "EXISTING"


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreMaintenanceScopeV1:
    """绑定规范路径、持有的父目录身份和数据库槽位。"""

    canonical_db_path: Path
    canonical_parent_path: Path
    database_state: HostStoreMaintenanceDatabaseStateV1
    expected_uid: int
    expected_gid: int
    parent_st_dev: int
    parent_st_ino: int
    parent_mode: int
    parent_identity_sha256: str
    leaf_name: str
    database_slot_identity_sha256: str
    database_observation_identity_sha256: str
    marker_basename: str
    marker_path: Path
    scope_sha256: str


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreMaintenanceMarkerV1:
    """与一次维护和安装代绑定的规范活跃标记。"""

    schema_name: Literal["HOST_STORE_V3_MAINTENANCE_ACTIVE_V1"]
    schema_version: Literal[1]
    state: Literal["ACTIVE"]
    scope_sha256: str
    cutover_execution_id: bytes
    request_nonce_sha256: str
    p0_accepted_implementation_sha256: str
    f0_core_accepted_implementation_sha256: str
    f0_deployment_accepted_implementation_sha256: str
    f0_deployment_install_receipt_sha256: str
    created_at_utc_us: int
    expires_at_utc_us: int
    marker_sha256: str


_MaintenanceErrorCodeV1: TypeAlias = Literal[
    'HOST_STORE_MAINTENANCE_SCOPE_INVALID',
    'HOST_STORE_PRIVATE_CREATION_UMASK_AUTHORITY_INVALID',
    'HOST_STORE_PUBLICATION_LOCK_INVALID',
    'HOST_STORE_PUBLICATION_INODE_BINDING_INVALID',
    'HOST_STORE_MAINTENANCE_MARKER_PUBLICATION_INVALID',
    'HOST_STORE_MAINTENANCE_MARKER_PUBLICATION_CONFLICT',
    'HOST_STORE_MAINTENANCE_MARKER_REMOVAL_INVALID',
    'HOST_STORE_MAINTENANCE_MARKER_REMOVAL_CONFLICT',
]


_MaintenanceErrorDetailV1: TypeAlias = Literal[
    'PATH_TYPE_INVALID',
    'PATH_FSPATH_NON_STRING',
    'PATH_NOT_ABSOLUTE',
    'PATH_LEADING_DOUBLE_SLASH_INVALID',
    'PATH_NOT_NFC',
    'PATH_UTF8_INVALID',
    'PATH_LENGTH_INVALID',
    'PATH_LIMIT_QUERY_FAILED',
    'PATH_LIMIT_NON_INTEGER',
    'PATH_LIMIT_NON_POSITIVE',
    'PATH_LIMIT_UNLIMITED',
    'PATH_FULL_LENGTH_EXCEEDED',
    'PATH_COMPONENT_INVALID',
    'PATH_COMPONENT_OVERLONG',
    'PATH_COMPONENT_UNSAFE',
    'PATH_COMPONENT_OWNER_INVALID',
    'PATH_COMPONENT_MODE_INVALID',
    'PATH_COMPONENT_TYPE_INVALID',
    'PARENT_IDENTITY_DRIFT',
    'LEAF_SYMLINK',
    'LEAF_TYPE_INVALID',
    'LEAF_OWNER_INVALID',
    'LEAF_MODE_INVALID',
    'LEAF_NLINK_INVALID',
    'LEAF_IDENTITY_DRIFT',
    'MARKER_BASENAME_COLLISION',
    'UMASK_ESTABLISHMENT_FAILED',
    'UMASK_OLD_VALUE_INVALID',
    'UMASK_ALREADY_ESTABLISHED',
    'UMASK_ESTABLISHMENT_LATE',
    'UMASK_PROCESS_IDENTITY_MISMATCH',
    'UMASK_CAPABILITY_REQUIRED',
    'UMASK_FIXED_VALUE_INVALID',
    'UMASK_CHANGED_OR_RESTORED',
    'TARGET_LOCK_OPEN_FAILED',
    'TARGET_LOCK_CAPABILITY_INVALID',
    'TARGET_LOCK_METADATA_INVALID',
    'TARGET_LOCK_PATH_FD_IDENTITY_MISMATCH',
    'TARGET_LOCK_FSYNC_FAILED',
    'TARGET_LOCK_ACQUIRE_FAILED',
    'TARGET_LOCK_LIFETIME_INVALID',
    'TARGET_LOCK_RELEASE_FAILED',
    'PRIVATE_PATH_FD_IDENTITY_MISMATCH',
    'TARGET_PATH_FD_IDENTITY_MISMATCH',
    'REQUEST_ACCEPTANCE_SEQUENCE_INVALID',
    'PRIVATE_INITIAL_MODE_INVALID',
    'PRIVATE_STATE_INVALID',
    'PRIVATE_PREFIX_RECOVERY_INVALID',
    'PRIVATE_F_GETFL_FAILED',
    'PRIVATE_F_GETFL_UNSUPPORTED',
    'PRIVATE_ACCESS_MODE_INVALID',
    'PRIVATE_STATUS_FLAGS_INVALID',
    'TARGET_STATE_INVALID',
    'TARGET_PRIVATE_DIFFERENT_INODE',
    'EXTRA_LINK_OR_PATH',
    'MARKER_BYTES_CONFLICT',
    'REMOVE_EXPECTED_MARKER_MISMATCH',
    'REMOVE_INTENT_CONFLICT',
    'REMOVE_COMPLETION_CONFLICT',
    'REMOVE_ABSENT_WITHOUT_INTENT',
]


_AdmissionErrorCodeV1: TypeAlias = Literal[
    'HOST_STORE_MAINTENANCE_SCOPE_INVALID',
    'HOST_STORE_CONNECTION_ADMISSION_DENIED',
    'HOST_STORE_TRUSTED_INTERNAL_ADMISSION_INVALID',
    'HOST_STORE_CONNECTION_ADMISSION_READBACK_INVALID',
    'HOST_STORE_TRUSTED_ADMISSION_CLOCK_INVALID',
    'HOST_STORE_MAINTENANCE_MARKER_TEMPORAL_INVALID',
]


_AdmissionErrorDetailV1: TypeAlias = Literal[
    'SCOPE_INVALID',
    'REQUEST_KIND_MATRIX_INVALID',
    'LEGACY_MARKER_PRESENT',
    'LEGACY_VERIFIER_MUST_BE_NULL',
    'TRUSTED_MARKER_REQUIRED',
    'TRUSTED_MARKER_NOT_ACTIVE',
    'TRUSTED_MARKER_SCOPE_MISMATCH',
    'TRUSTED_MARKER_CUTOVER_MISMATCH',
    'TRUSTED_MARKER_PHASE_IDENTITY_MISMATCH',
    'TRUSTED_MARKER_HASH_MISMATCH',
    'TRUSTED_CLOCK_REQUIRED',
    'TRUSTED_CLOCK_EXCEPTION',
    'TRUSTED_CLOCK_NON_INTEGER',
    'TRUSTED_CLOCK_NEGATIVE',
    'TRUSTED_CLOCK_OUT_OF_RANGE',
    'TRUSTED_MARKER_NOT_YET_VALID',
    'TRUSTED_MARKER_EXPIRED',
    'TRUSTED_VERIFIER_REQUIRED',
    'TRUSTED_VERIFIER_EXCEPTION',
    'TRUSTED_VERIFIER_KIND_MISMATCH',
    'TRUSTED_VERIFIER_REQUEST_HASH_MISMATCH',
    'TRUSTED_VERIFIER_SCOPE_MISMATCH',
    'TRUSTED_VERIFIER_MARKER_HASH_MISMATCH',
    'TRUSTED_VERIFIER_DECISION_MISMATCH',
    'READBACK_KIND_DECISION_MISMATCH',
    'READBACK_REQUEST_HASH_MISMATCH',
    'READBACK_MARKER_PAIR_INVALID',
    'READBACK_MARKER_SCOPE_MISMATCH',
]


_ScopeErrorDetailV1: TypeAlias = Literal[
    'PATH_TYPE_INVALID',
    'PATH_FSPATH_NON_STRING',
    'PATH_NOT_ABSOLUTE',
    'PATH_LEADING_DOUBLE_SLASH_INVALID',
    'PATH_NOT_NFC',
    'PATH_UTF8_INVALID',
    'PATH_LENGTH_INVALID',
    'PATH_LIMIT_QUERY_FAILED',
    'PATH_LIMIT_NON_INTEGER',
    'PATH_LIMIT_NON_POSITIVE',
    'PATH_LIMIT_UNLIMITED',
    'PATH_FULL_LENGTH_EXCEEDED',
    'PATH_COMPONENT_INVALID',
    'PATH_COMPONENT_OVERLONG',
    'PATH_COMPONENT_UNSAFE',
    'PATH_COMPONENT_OWNER_INVALID',
    'PATH_COMPONENT_MODE_INVALID',
    'PATH_COMPONENT_TYPE_INVALID',
    'PARENT_IDENTITY_DRIFT',
    'LEAF_SYMLINK',
    'LEAF_TYPE_INVALID',
    'LEAF_OWNER_INVALID',
    'LEAF_MODE_INVALID',
    'LEAF_NLINK_INVALID',
    'LEAF_IDENTITY_DRIFT',
    'MARKER_BASENAME_COLLISION',
]


_MAINTENANCE_ERROR_PAIRS_V1: dict[_MaintenanceErrorCodeV1, frozenset[_MaintenanceErrorDetailV1]] = {
    'HOST_STORE_MAINTENANCE_SCOPE_INVALID': frozenset((
        'PATH_TYPE_INVALID',
        'PATH_FSPATH_NON_STRING',
        'PATH_NOT_ABSOLUTE',
        'PATH_LEADING_DOUBLE_SLASH_INVALID',
        'PATH_NOT_NFC',
        'PATH_UTF8_INVALID',
        'PATH_LENGTH_INVALID',
        'PATH_LIMIT_QUERY_FAILED',
        'PATH_LIMIT_NON_INTEGER',
        'PATH_LIMIT_NON_POSITIVE',
        'PATH_LIMIT_UNLIMITED',
        'PATH_FULL_LENGTH_EXCEEDED',
        'PATH_COMPONENT_INVALID',
        'PATH_COMPONENT_OVERLONG',
        'PATH_COMPONENT_UNSAFE',
        'PATH_COMPONENT_OWNER_INVALID',
        'PATH_COMPONENT_MODE_INVALID',
        'PATH_COMPONENT_TYPE_INVALID',
        'PARENT_IDENTITY_DRIFT',
        'LEAF_SYMLINK',
        'LEAF_TYPE_INVALID',
        'LEAF_OWNER_INVALID',
        'LEAF_MODE_INVALID',
        'LEAF_NLINK_INVALID',
        'LEAF_IDENTITY_DRIFT',
        'MARKER_BASENAME_COLLISION',
    )),
    'HOST_STORE_PRIVATE_CREATION_UMASK_AUTHORITY_INVALID': frozenset((
        'UMASK_ESTABLISHMENT_FAILED',
        'UMASK_OLD_VALUE_INVALID',
        'UMASK_ALREADY_ESTABLISHED',
        'UMASK_ESTABLISHMENT_LATE',
        'UMASK_PROCESS_IDENTITY_MISMATCH',
        'UMASK_CAPABILITY_REQUIRED',
        'UMASK_FIXED_VALUE_INVALID',
        'UMASK_CHANGED_OR_RESTORED',
    )),
    'HOST_STORE_PUBLICATION_LOCK_INVALID': frozenset((
        'TARGET_LOCK_OPEN_FAILED',
        'TARGET_LOCK_CAPABILITY_INVALID',
        'TARGET_LOCK_METADATA_INVALID',
        'TARGET_LOCK_PATH_FD_IDENTITY_MISMATCH',
        'TARGET_LOCK_FSYNC_FAILED',
        'TARGET_LOCK_ACQUIRE_FAILED',
        'TARGET_LOCK_LIFETIME_INVALID',
        'TARGET_LOCK_RELEASE_FAILED',
        'REQUEST_ACCEPTANCE_SEQUENCE_INVALID',
    )),
    'HOST_STORE_PUBLICATION_INODE_BINDING_INVALID': frozenset((
        'PRIVATE_PATH_FD_IDENTITY_MISMATCH',
        'TARGET_PATH_FD_IDENTITY_MISMATCH',
    )),
    'HOST_STORE_MAINTENANCE_MARKER_PUBLICATION_INVALID': frozenset((
        'PRIVATE_INITIAL_MODE_INVALID',
        'PRIVATE_STATE_INVALID',
        'PRIVATE_PREFIX_RECOVERY_INVALID',
        'PRIVATE_F_GETFL_FAILED',
        'PRIVATE_F_GETFL_UNSUPPORTED',
        'PRIVATE_ACCESS_MODE_INVALID',
        'PRIVATE_STATUS_FLAGS_INVALID',
        'TARGET_STATE_INVALID',
        'TARGET_PRIVATE_DIFFERENT_INODE',
        'EXTRA_LINK_OR_PATH',
    )),
    'HOST_STORE_MAINTENANCE_MARKER_PUBLICATION_CONFLICT': frozenset((
        'MARKER_BYTES_CONFLICT',
    )),
    'HOST_STORE_MAINTENANCE_MARKER_REMOVAL_INVALID': frozenset((
        'REMOVE_ABSENT_WITHOUT_INTENT',
    )),
    'HOST_STORE_MAINTENANCE_MARKER_REMOVAL_CONFLICT': frozenset((
        'REMOVE_EXPECTED_MARKER_MISMATCH',
        'REMOVE_INTENT_CONFLICT',
        'REMOVE_COMPLETION_CONFLICT',
    )),
}


_ADMISSION_ERROR_PAIRS_V1: dict[_AdmissionErrorCodeV1, frozenset[_AdmissionErrorDetailV1]] = {
    'HOST_STORE_MAINTENANCE_SCOPE_INVALID': frozenset((
        'SCOPE_INVALID',
    )),
    'HOST_STORE_CONNECTION_ADMISSION_DENIED': frozenset((
        'REQUEST_KIND_MATRIX_INVALID',
        'LEGACY_MARKER_PRESENT',
    )),
    'HOST_STORE_TRUSTED_ADMISSION_CLOCK_INVALID': frozenset((
        'TRUSTED_CLOCK_REQUIRED',
        'TRUSTED_CLOCK_EXCEPTION',
        'TRUSTED_CLOCK_NON_INTEGER',
        'TRUSTED_CLOCK_NEGATIVE',
        'TRUSTED_CLOCK_OUT_OF_RANGE',
    )),
    'HOST_STORE_MAINTENANCE_MARKER_TEMPORAL_INVALID': frozenset((
        'TRUSTED_MARKER_NOT_YET_VALID',
        'TRUSTED_MARKER_EXPIRED',
    )),
    'HOST_STORE_CONNECTION_ADMISSION_READBACK_INVALID': frozenset((
        'LEGACY_VERIFIER_MUST_BE_NULL',
        'READBACK_KIND_DECISION_MISMATCH',
        'READBACK_REQUEST_HASH_MISMATCH',
        'READBACK_MARKER_PAIR_INVALID',
        'READBACK_MARKER_SCOPE_MISMATCH',
    )),
    'HOST_STORE_TRUSTED_INTERNAL_ADMISSION_INVALID': frozenset((
        'TRUSTED_MARKER_REQUIRED',
        'TRUSTED_MARKER_NOT_ACTIVE',
        'TRUSTED_MARKER_SCOPE_MISMATCH',
        'TRUSTED_MARKER_CUTOVER_MISMATCH',
        'TRUSTED_MARKER_PHASE_IDENTITY_MISMATCH',
        'TRUSTED_MARKER_HASH_MISMATCH',
        'TRUSTED_VERIFIER_REQUIRED',
        'TRUSTED_VERIFIER_EXCEPTION',
        'TRUSTED_VERIFIER_KIND_MISMATCH',
        'TRUSTED_VERIFIER_REQUEST_HASH_MISMATCH',
        'TRUSTED_VERIFIER_SCOPE_MISMATCH',
        'TRUSTED_VERIFIER_MARKER_HASH_MISMATCH',
        'TRUSTED_VERIFIER_DECISION_MISMATCH',
    )),
}


def _validate_error_context(scope_sha256: str | None, path: Path | None) -> None:
    """只验证已有错误上下文，不探测路径或产生新的现场身份。

    Args:
        scope_sha256: 已知槽位摘要，未知时为 None。
        path: 已绑定的规范路径，未知时为 None。
    Returns:
        无。
    Raises:
        ValueError: 非空上下文的类型或语法不合法。
    """
    if scope_sha256 is not None and (type(scope_sha256) is not str or _HEX64.fullmatch(scope_sha256) is None):
        raise ValueError("HOST_STORE_ERROR_CONTEXT_INVALID")
    if path is not None:
        _q_path(path)


@final
class HostStoreMaintenancePersistenceError(RuntimeError):
    """维护持久化的闭集错误及始终存在的只读 scope/path 上下文。"""

    def __init__(
        self, code: _MaintenanceErrorCodeV1, *, detail_code: _MaintenanceErrorDetailV1,
        scope_sha256: str | None = None, path: Path | None = None,
    ) -> None:
        """构造固定合法代码配对与可用的已绑定上下文。

        Args:
            code: 冻结维护代码。
            detail_code: 该代码唯一允许组内的细分原因。
            scope_sha256: 可用范围摘要，未知时为 None。
            path: 可用规范路径，未知时为 None。
        Returns:
            无。
        Raises:
            ValueError: 非冻结配对或上下文类型/语法不合法。
        """
        typed_code: _MaintenanceErrorCodeV1 = code
        typed_detail: _MaintenanceErrorDetailV1 = detail_code
        if type(code) is not str or type(detail_code) is not str or detail_code not in _MAINTENANCE_ERROR_PAIRS_V1.get(code, ()):
            raise ValueError("HOST_STORE_MAINTENANCE_ERROR_PAIR_INVALID")
        _validate_error_context(scope_sha256, path)
        super().__init__(f"{code} {detail_code}")
        self._code: _MaintenanceErrorCodeV1 = typed_code
        self._detail_code: _MaintenanceErrorDetailV1 = typed_detail
        self._scope_sha256 = scope_sha256
        self._path = path

    @property
    def code(self) -> _MaintenanceErrorCodeV1:
        """读取固定维护代码。

        Args:
            无。
        Returns:
            冻结代码。
        Raises:
            无。
        """
        return self._code

    @property
    def detail_code(self) -> _MaintenanceErrorDetailV1:
        """读取冻结维护原因。

        Args:
            无。
        Returns:
            冻结细分原因。
        Raises:
            无。
        """
        return self._detail_code

    @property
    def scope_sha256(self) -> str | None:
        """读取可用范围身份。

        Args:
            无。
        Returns:
            已知摘要或 None。
        Raises:
            无。
        """
        return self._scope_sha256

    @property
    def path(self) -> Path | None:
        """读取可用规范路径。

        Args:
            无。
        Returns:
            已绑定路径或 None。
        Raises:
            无。
        """
        return self._path


def _persistence_error_in_scope(
    error: HostStoreMaintenancePersistenceError, scope: HostStoreMaintenanceScopeV1,
) -> HostStoreMaintenancePersistenceError:
    """将已验证的同一范围附到既有固定错误配对。

    Args:
        error: 已构造的冻结合法配对。
        scope: 当前已持有并校验的实际范围。
    Returns:
        配对相同且带明确上下文的错误。
    Raises:
        ValueError: 内部范围的上下文语法不合法。
    """
    return HostStoreMaintenancePersistenceError(
        error.code, detail_code=error.detail_code, scope_sha256=scope.scope_sha256, path=scope.canonical_db_path,
    )


@runtime_checkable
class HostStoreFilesystemLimitsV1(Protocol):
    """只通过持有的目录 FD 查询文件系统边界。"""

    def query(self, *, directory_fd: int, name: _LimitName) -> int:
        """查询指定已打开目录的文件系统限制。

        Args:
            directory_fd: 已持有的目录描述符。
            name: POSIX 路径或文件名限制。

        Returns:
            文件系统报告的字节上界。

        Raises:
            OSError: 文件系统查询失败。
        """
        ...


class _PosixFilesystemLimits:
    """生产的 POSIX fpathconf 适配器。"""

    def query(self, *, directory_fd: int, name: _LimitName) -> int:
        """读取目录描述符的实际限制。

        Args:
            directory_fd: 已绑定的目录描述符。
            name: 需要查询的限制。

        Returns:
            操作系统报告的限制。

        Raises:
            OSError: 无法读取限制。
        """
        return os.fpathconf(directory_fd, name)


HOST_STORE_FILESYSTEM_LIMITS_V1: HostStoreFilesystemLimitsV1 = _PosixFilesystemLimits()


def _scope_error(detail_code: _ScopeErrorDetailV1) -> HostStoreMaintenancePersistenceError:
    """返回不含路径原始值的固定错误。

    Args:
        detail_code: 冻结的作用域细分原因。

    Returns:
        固定范围错误。

    Raises:
        无。
    """
    return HostStoreMaintenancePersistenceError(_SCOPE_INVALID, detail_code=detail_code)


def _query_limit(limits: HostStoreFilesystemLimitsV1, fd: int, name: _LimitName) -> int:
    """读取且校验一个目录 FD 的上界。

    Args:
        limits: 明确传入的限制来源。
        fd: 当前持有的目录描述符。
        name: POSIX 限制名。

    Returns:
        正整数的已观察上界。

    Raises:
        HostStoreMaintenancePersistenceError: 查询失败或上界非法。
    """
    try:
        value = limits.query(directory_fd=fd, name=name)
    except Exception:
        raise _scope_error("PATH_LIMIT_QUERY_FAILED") from None
    if type(value) is not int:
        raise _scope_error("PATH_LIMIT_NON_INTEGER")
    if value == -1:
        raise _scope_error("PATH_LIMIT_UNLIMITED")
    if value <= 0:
        raise _scope_error("PATH_LIMIT_NON_POSITIVE")
    return value


def _path_bytes(db_path_text: str) -> bytes:
    """检查原始文本的绝对 UTF-8 NFC 表示。

    Args:
        db_path_text: 构造 Path 以前的原始文本。

    Returns:
        完整路径的 UTF-8 字节。

    Raises:
        HostStoreMaintenancePersistenceError: 原始词法非法。
    """
    if type(db_path_text) is not str:
        raise _scope_error("PATH_TYPE_INVALID")
    if not db_path_text.startswith("/"):
        raise _scope_error("PATH_NOT_ABSOLUTE")
    if db_path_text.startswith("//"):
        raise _scope_error("PATH_LEADING_DOUBLE_SLASH_INVALID")
    if not unicodedata.is_normalized("NFC", db_path_text):
        raise _scope_error("PATH_NOT_NFC")
    try:
        encoded = db_path_text.encode("utf-8", errors="strict")
    except UnicodeEncodeError:
        raise _scope_error("PATH_UTF8_INVALID") from None
    if len(encoded) == 1:
        raise _scope_error("PATH_LENGTH_INVALID")
    return encoded


def _framed_sha256(domain: bytes, *members: bytes) -> str:
    """编码精确域分隔和 u32be 长度。

    Args:
        domain: 固定身份域。
        members: 依顺序传入的身份字段。

    Returns:
        小写十六进制摘要。

    Raises:
        struct.error: 输入字段超出可编码上界。
    """
    digest = hashlib.sha256(domain + b"\x00")
    for member in members:
        digest.update(_U32BE.pack(len(member)))
        digest.update(member)
    return digest.hexdigest()


def _stat_identity(info: os.stat_result) -> tuple[int, int, int, int, int, int]:
    """取比较路径与已打开对象所需的完整身份字段。

    Args:
        info: 文件系统的 stat 结果。

    Returns:
        设备、inode、类型与权限、拥有者、组及文件链接数。

    Raises:
        无。
    """
    links = 0 if stat.S_ISDIR(info.st_mode) else info.st_nlink
    return info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_gid, links


def _validate_parent(info: os.stat_result, *, uid: int, gid: int, final_parent: bool) -> None:
    """拒绝不属于维护拥有者的祖先或最终父目录。

    Args:
        info: 不跟随链接读回的目录候选。
        uid: 当前有效用户。
        gid: 当前有效组。
        final_parent: 是否是数据库的直接父目录。

    Returns:
        无。

    Raises:
        HostStoreMaintenancePersistenceError: 路径内容或目录元数据不符合要求。
    """
    if stat.S_ISLNK(info.st_mode):
        raise _scope_error("PATH_COMPONENT_UNSAFE")
    if info.st_uid not in (0, uid) or (final_parent and (info.st_uid != uid or info.st_gid != gid)):
        raise _scope_error("PATH_COMPONENT_OWNER_INVALID")
    if info.st_mode & _RESTRICTED_MODE:
        raise _scope_error("PATH_COMPONENT_MODE_INVALID")
    if not stat.S_ISDIR(info.st_mode):
        raise _scope_error("PATH_COMPONENT_TYPE_INVALID")


def _read_child(parent_fd: int, name: str) -> os.stat_result | None:
    """通过当前目录 FD 观察一个子项，保留缺席语义。

    Args:
        parent_fd: 子项的持有父目录。
        name: 单个冻结组件。

    Returns:
        不跟随链接的元数据，缺席返回 None。

    Raises:
        OSError: 其他文件系统错误。
    """
    try:
        return os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
    except FileNotFoundError:
        return None


def _open_exact(
    stack: ExitStack, parent_fd: int, name: str, expected: os.stat_result, *, flags: int, error: _ScopeErrorDetailV1
) -> int:
    """打开同一条目录项并保持描述符直到整段解析完成。

    Args:
        stack: 描述符生命周期。
        parent_fd: 目录项的实际父 FD。
        name: 已校验词法的单个目录项。
        expected: 打开前不跟随链接的元数据。
        flags: 区分目录和普通文件的附加标志。
        error: 身份发生漂移时的固定诊断。

    Returns:
        已绑定目录项和 inode 的描述符。

    Raises:
        HostStoreMaintenancePersistenceError: 打开对象与先前观察不一致。
    """
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | flags, dir_fd=parent_fd)
        stack.callback(os.close, fd)
        if _stat_identity(os.fstat(fd)) != _stat_identity(expected):
            raise _scope_error(error)
        return fd
    except OSError:
        raise _scope_error(error) from None


def _validate_leaf(info: os.stat_result, uid: int, gid: int) -> None:
    """验证已存在数据库必须是当前拥有者的单链接普通文件。

    Args:
        info: 目录项元数据。
        uid: 当前有效用户。
        gid: 当前有效组。

    Returns:
        无。

    Raises:
        HostStoreMaintenancePersistenceError: 数据库叶节点元数据不合法。
    """
    if stat.S_ISLNK(info.st_mode):
        raise _scope_error("LEAF_SYMLINK")
    if not stat.S_ISREG(info.st_mode):
        raise _scope_error("LEAF_TYPE_INVALID")
    if (info.st_uid, info.st_gid) != (uid, gid):
        raise _scope_error("LEAF_OWNER_INVALID")
    if info.st_mode & _RESTRICTED_MODE:
        raise _scope_error("LEAF_MODE_INVALID")
    if info.st_nlink != 1:
        raise _scope_error("LEAF_NLINK_INVALID")


def _revalidate_entry(parent_fd: int, name: str, expected: os.stat_result | None, *, error: _ScopeErrorDetailV1) -> None:
    """在所有 FD 保持打开时重新核对路径到对象的绑定。

    Args:
        parent_fd: 目录项的持有父目录。
        name: 目录项名。
        expected: 初次观察，None 表示缺席。
        error: 发现漂移时的细分原因。

    Returns:
        无。

    Raises:
        HostStoreMaintenancePersistenceError: 目录项出现、消失或身份变化。
    """
    try:
        observed = _read_child(parent_fd, name)
    except OSError:
        raise _scope_error(error) from None
    if expected is None or observed is None:
        if expected is not observed:
            raise _scope_error(error)
    elif _stat_identity(expected) != _stat_identity(observed):
        raise _scope_error(error)


def _scope_from_stat(
    db_path_text: str, parent: os.stat_result, leaf: os.stat_result | None, uid: int, gid: int
) -> HostStoreMaintenanceScopeV1:
    """从实际 FD 身份构造冻结域分隔的父、槽位、观察和范围。

    Args:
        db_path_text: 已验证的完整 UTF-8 路径文本。
        parent: 经过 FD 绑定的最终父目录。
        leaf: 已验证数据库叶，缺席用 None。
        uid: 当前有效用户。
        gid: 当前有效组。

    Returns:
        按冻结字段顺序创建的作用域。

    Raises:
        无。
    """
    db_path = Path(db_path_text)
    parent_path = db_path.parent
    parent_bytes = str(parent_path).encode("utf-8")
    uid_bytes, gid_bytes = str(uid).encode("ascii"), str(gid).encode("ascii")
    parent_mode = stat.S_IMODE(parent.st_mode)
    parent_sha = _framed_sha256(
        b"DAYU_HOST_STORE_PARENT_IDENTITY_V1",
        parent_bytes, uid_bytes, gid_bytes, str(parent.st_dev).encode("ascii"),
        str(parent.st_ino).encode("ascii"), b"DIRECTORY", f"{parent_mode:04o}".encode("ascii"),
    )
    slot_sha = _framed_sha256(
        b"DAYU_HOST_STORE_DATABASE_SLOT_V1",
        parent_sha.encode("ascii"), parent_bytes, db_path.name.encode("utf-8"), uid_bytes, gid_bytes,
    )
    slot_bytes = slot_sha.encode("ascii")
    if leaf is None:
        state = HostStoreMaintenanceDatabaseStateV1.ABSENT
        observation = _framed_sha256(b"DAYU_HOST_STORE_DATABASE_ABSENT_V1", slot_bytes)
    else:
        state = HostStoreMaintenanceDatabaseStateV1.EXISTING
        observation = _framed_sha256(
            b"DAYU_HOST_STORE_DATABASE_EXISTING_V1", slot_bytes,
            str(leaf.st_dev).encode("ascii"), str(leaf.st_ino).encode("ascii"),
            str(leaf.st_uid).encode("ascii"), str(leaf.st_gid).encode("ascii"),
            f"{stat.S_IMODE(leaf.st_mode):04o}".encode("ascii"),
            str(leaf.st_nlink).encode("ascii"), b"REGULAR",
        )
    scope_sha = _framed_sha256(b"DAYU_HOST_STORE_MAINTENANCE_SCOPE_V2", slot_bytes)
    basename = f".dayu-host-store-v3-maintenance-{scope_sha}.json"
    return HostStoreMaintenanceScopeV1(
        canonical_db_path=db_path, canonical_parent_path=parent_path, database_state=state,
        expected_uid=uid, expected_gid=gid, parent_st_dev=parent.st_dev, parent_st_ino=parent.st_ino,
        parent_mode=parent_mode, parent_identity_sha256=parent_sha, leaf_name=db_path.name,
        database_slot_identity_sha256=slot_sha, database_observation_identity_sha256=observation,
        marker_basename=basename, marker_path=parent_path / basename, scope_sha256=scope_sha,
    )


def resolve_host_store_maintenance_scope(
    db_path_text: str, *, filesystem_limits: HostStoreFilesystemLimitsV1
) -> HostStoreMaintenanceScopeV1:
    """解析和核验维护范围。解析只读取目录及文件身份。

    Args:
        db_path_text: 构造 Path 以前的绝对 UTF-8 NFC 路径。
        filesystem_limits: 对持有的目录 FD 查询实际限制的实现。

    Returns:
        绑定父目录、槽位、当前观察及标记名的范围。

    Raises:
        HostStoreMaintenancePersistenceError: 路径、文件系统限制或身份不符合冻结约束。
    """
    scope, _ = _resolve_scope_and_marker(db_path_text, filesystem_limits=filesystem_limits)
    return scope


def _resolve_scope_and_marker(
    db_path_text: str, *, filesystem_limits: HostStoreFilesystemLimitsV1
) -> tuple[HostStoreMaintenanceScopeV1, HostStoreMaintenanceMarkerV1 | None]:
    """在同一组描述符上核对数据库路径及当前维护标记。

    Args:
        db_path_text: 未经 Path 归一化的绝对路径文本。
        filesystem_limits: 查询持有目录的限制的实现。

    Returns:
        路径范围及同槽位的现时维护标记。

    Raises:
        HostStoreMaintenancePersistenceError: 路径、身份或标记无效。
    """
    with _hold_maintenance_scope(db_path_text, filesystem_limits=filesystem_limits) as held:
        try:
            with ExitStack() as marker_stack:
                marker = _verify_marker_slot(marker_stack, held.parent_fd, held.scope)
                held.revalidate()
                return held.scope, marker
        except HostStoreMaintenancePersistenceError as error:
            raise _persistence_error_in_scope(error, held.scope) from None


@dataclass(frozen=True, slots=True)
class _HeldMaintenanceScope:
    """保持路径从根到父目录及数据库叶的绑定。"""

    scope: HostStoreMaintenanceScopeV1
    parent_fd: int
    parent_bindings: tuple[tuple[int, str, os.stat_result], ...]
    leaf: os.stat_result | None
    name_max: int
    path_max: int

    def revalidate(self) -> None:
        """逐级核对仍打开的祖先目录和之前观察到的数据库。

        Raises:
            HostStoreMaintenancePersistenceError: 父目录或数据库身份漂移。
        """
        for ancestor_fd, component, entry in self.parent_bindings:
            _revalidate_entry(ancestor_fd, component, entry, error="PARENT_IDENTITY_DRIFT")
        _revalidate_entry(self.parent_fd, self.scope.leaf_name, self.leaf, error="LEAF_IDENTITY_DRIFT")


@contextmanager
def _hold_maintenance_path_v1(
    db_path_text: str, *, filesystem_limits: HostStoreFilesystemLimitsV1, hold_leaf: bool,
) -> Iterator[_HeldMaintenanceScope]:
    """打开并保持规范路径，从父 FD 执行后续标记操作。

    Args:
        db_path_text: 原始绝对路径。
        filesystem_limits: POSIX 持有 FD 上的限额查询。
        hold_leaf: 原维护调用是否同时实持数据库叶 FD。

    Yields:
        生命周期内保持打开的路径范围。

    Raises:
        HostStoreMaintenancePersistenceError: 路径或文件身份不符。
    """
    path_bytes = _path_bytes(db_path_text)
    uid, gid = os.geteuid(), os.getegid()
    if type(uid) is not int or type(gid) is not int or uid < 0 or gid < 0:
        raise _scope_error("PATH_COMPONENT_OWNER_INVALID")
    components = db_path_text[1:].split("/")
    parent_bindings: list[tuple[int, str, os.stat_result]] = []
    with ExitStack() as stack:
        try:
            parent_fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
            stack.callback(os.close, parent_fd)
            parent_stat = os.fstat(parent_fd)
        except OSError:
            raise _scope_error("PATH_COMPONENT_UNSAFE") from None

        root_path_max = _query_limit(filesystem_limits, parent_fd, "PC_PATH_MAX")
        if len(path_bytes) + 1 > min(_PATH_CAP_WITH_NUL, root_path_max):
            raise _scope_error("PATH_FULL_LENGTH_EXCEEDED")
        if any(
            component in ("", ".", "..") or "\\" in component
            or any(ord(char) < 32 or ord(char) == 127 for char in component)
            for component in components
        ):
            raise _scope_error("PATH_COMPONENT_INVALID")
        _validate_parent(parent_stat, uid=uid, gid=gid, final_parent=len(components) == 1)
        for index, component in enumerate(components[:-1]):
            name_max = _query_limit(filesystem_limits, parent_fd, "PC_NAME_MAX")
            if len(component.encode("utf-8")) > name_max:
                raise _scope_error("PATH_COMPONENT_OVERLONG")
            try:
                entry = _read_child(parent_fd, component)
            except OSError:
                raise _scope_error("PATH_COMPONENT_UNSAFE") from None
            if entry is None:
                raise _scope_error("PATH_COMPONENT_UNSAFE")
            _validate_parent(entry, uid=uid, gid=gid, final_parent=index == len(components) - 2)
            parent_bindings.append((parent_fd, component, entry))
            parent_fd = _open_exact(
                stack, parent_fd, component, entry, flags=os.O_DIRECTORY, error="PARENT_IDENTITY_DRIFT",
            )
            parent_stat = entry

        leaf_name = components[-1]
        leaf_name_max = _query_limit(filesystem_limits, parent_fd, "PC_NAME_MAX")
        parent_path_max = _query_limit(filesystem_limits, parent_fd, "PC_PATH_MAX")
        path_max = min(_PATH_CAP_WITH_NUL, root_path_max, parent_path_max)
        if len(path_bytes) + 1 > path_max:
            raise _scope_error("PATH_FULL_LENGTH_EXCEEDED")
        if len(leaf_name.encode("utf-8")) > leaf_name_max:
            raise _scope_error("PATH_COMPONENT_OVERLONG")
        try:
            leaf = _read_child(parent_fd, leaf_name)
        except OSError:
            raise _scope_error("LEAF_IDENTITY_DRIFT") from None
        if leaf is not None:
            _validate_leaf(leaf, uid, gid)
            if hold_leaf:
                _open_exact(stack, parent_fd, leaf_name, leaf, flags=0, error="LEAF_IDENTITY_DRIFT")

        scope = _scope_from_stat(db_path_text, parent_stat, leaf, uid, gid)
        marker_name_max = _query_limit(filesystem_limits, parent_fd, "PC_NAME_MAX")
        if marker_name_max < _MARKER_NAME_BYTES:
            raise _scope_error("MARKER_BASENAME_COLLISION")
        if len(str(scope.marker_path).encode("utf-8")) + 1 > path_max:
            raise _scope_error("PATH_FULL_LENGTH_EXCEEDED")
        yield _HeldMaintenanceScope(scope, parent_fd, tuple(parent_bindings), leaf, marker_name_max, path_max)


@contextmanager
def _hold_maintenance_scope(
    db_path_text: str, *, filesystem_limits: HostStoreFilesystemLimitsV1,
) -> Iterator[_HeldMaintenanceScope]:
    """按原维护路径持有全部祖先和实际数据库叶。

    Args:
        db_path_text: 原规范维护库路径。
        filesystem_limits: 原描述符路径限额。
    Yields:
        原维护作用域与完整物理绑定。
    Raises:
        HostStoreMaintenancePersistenceError: 原路径或叶状态失配。
    """
    with _hold_maintenance_path_v1(db_path_text, filesystem_limits=filesystem_limits, hold_leaf=True) as held:
        yield held


@contextmanager
def _hold_maintenance_directory_scope_v1(
    db_path_text: str, *, filesystem_limits: HostStoreFilesystemLimitsV1,
) -> Iterator[_HeldMaintenanceScope]:
    """保留原目录绑定与 main 元数据，避免开启 SQLite inode 辅助 FD。

    Args:
        db_path_text: broker 原规范维护库路径。
        filesystem_limits: 原描述符路径限额。
    Yields:
        仅持目录 FD 的原作用域。
    Raises:
        HostStoreMaintenancePersistenceError: 原路径或叶静态身份失配。
    """
    with _hold_maintenance_path_v1(db_path_text, filesystem_limits=filesystem_limits, hold_leaf=False) as held:
        yield held


def _canonical_host_json(values: Mapping[str, _MarkerValue | None]) -> bytes:
    """生成不附加换行的严格排序 JSON。

    Args:
        values: 已类型化的维护协议字段。

    Returns:
        规范协议字节。

    Raises:
        ValueError: 数据无法编码。
    """
    return json.dumps(values, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("ascii")


def _hex_field(text: str | int, *, pattern: re.Pattern[str] = _HEX64) -> str:
    """确保标记身份字段是确切小写十六进制。

    Args:
        text: 待验证的输入。
        pattern: 允许的固定宽度。

    Returns:
        已验证的标记文本。

    Raises:
        ValueError: 类型、长度或编码不符。
    """
    if type(text) is not str or pattern.fullmatch(text) is None:
        raise ValueError(_MARKER_INVALID)
    return text


def _marker_time(value: str | int) -> int:
    """验证标记时间的 int64 边界。

    Args:
        value: 需要验证的 UTC 微秒。

    Returns:
        精确整数时间。

    Raises:
        ValueError: 时间超出标记支持范围。
    """
    if type(value) is not int or not 0 <= value <= _INT64_MAX:
        raise ValueError(_MARKER_INVALID)
    return value


def build_host_store_maintenance_marker_v1(
    *, scope_sha256: str, cutover_execution_id: bytes, request_nonce_sha256: str,
    p0_accepted_implementation_sha256: str, f0_core_accepted_implementation_sha256: str,
    f0_deployment_accepted_implementation_sha256: str, f0_deployment_install_receipt_sha256: str,
    created_at_utc_us: int, expires_at_utc_us: int,
) -> HostStoreMaintenanceMarkerV1:
    """构建规范维护标记并计算不包含自身字段的业务哈希。

    Args:
        scope_sha256: 维护范围哈希。
        cutover_execution_id: 16 字节切换身份。
        request_nonce_sha256: 请求 nonce 的摘要。
        p0_accepted_implementation_sha256: 已批准的 P0 实现身份。
        f0_core_accepted_implementation_sha256: 已批准的 F0 核心实现身份。
        f0_deployment_accepted_implementation_sha256: 已批准的 F0 部署实现身份。
        f0_deployment_install_receipt_sha256: F0 安装回执身份。
        created_at_utc_us: 标记开始 UTC 时间。
        expires_at_utc_us: 排他失效 UTC 时间。

    Returns:
        绑定全部字段的不可变标记。

    Raises:
        ValueError: 身份或离散时间窗口不合法。
    """
    if type(cutover_execution_id) is not bytes or len(cutover_execution_id) != 16:
        raise ValueError(_MARKER_INVALID)
    if _marker_time(created_at_utc_us) >= _marker_time(expires_at_utc_us):
        raise ValueError(_MARKER_INVALID)
    body: dict[str, _MarkerValue] = {
        "schema_name": _MARKER_SCHEMA,
        "schema_version": 1,
        "state": "ACTIVE",
        "scope_sha256": _hex_field(scope_sha256),
        "cutover_execution_id": cutover_execution_id.hex(),
        "request_nonce_sha256": _hex_field(request_nonce_sha256),
        "p0_accepted_implementation_sha256": _hex_field(p0_accepted_implementation_sha256),
        "f0_core_accepted_implementation_sha256": _hex_field(f0_core_accepted_implementation_sha256),
        "f0_deployment_accepted_implementation_sha256": _hex_field(f0_deployment_accepted_implementation_sha256),
        "f0_deployment_install_receipt_sha256": _hex_field(f0_deployment_install_receipt_sha256),
        "created_at_utc_us": created_at_utc_us,
        "expires_at_utc_us": expires_at_utc_us,
    }
    return HostStoreMaintenanceMarkerV1(
        schema_name=_MARKER_SCHEMA, schema_version=1, state="ACTIVE", scope_sha256=scope_sha256,
        cutover_execution_id=cutover_execution_id, request_nonce_sha256=request_nonce_sha256,
        p0_accepted_implementation_sha256=p0_accepted_implementation_sha256,
        f0_core_accepted_implementation_sha256=f0_core_accepted_implementation_sha256,
        f0_deployment_accepted_implementation_sha256=f0_deployment_accepted_implementation_sha256,
        f0_deployment_install_receipt_sha256=f0_deployment_install_receipt_sha256,
        created_at_utc_us=created_at_utc_us, expires_at_utc_us=expires_at_utc_us,
        marker_sha256=hashlib.sha256(_canonical_host_json(body)).hexdigest(),
    )


def _marker_payload(marker: HostStoreMaintenanceMarkerV1) -> dict[str, _MarkerValue]:
    """获取规范标记的全量 wire 字段。

    Args:
        marker: 标记 DTO。

    Returns:
        字段值，执行身份按 lowerhex32 表示。

    Raises:
        ValueError: 标记并非该精确 DTO。
    """
    if type(marker) is not HostStoreMaintenanceMarkerV1 or type(marker.cutover_execution_id) is not bytes:
        raise ValueError(_MARKER_INVALID)
    return {
        "schema_name": marker.schema_name,
        "schema_version": marker.schema_version,
        "state": marker.state,
        "scope_sha256": marker.scope_sha256,
        "cutover_execution_id": marker.cutover_execution_id.hex(),
        "request_nonce_sha256": marker.request_nonce_sha256,
        "p0_accepted_implementation_sha256": marker.p0_accepted_implementation_sha256,
        "f0_core_accepted_implementation_sha256": marker.f0_core_accepted_implementation_sha256,
        "f0_deployment_accepted_implementation_sha256": marker.f0_deployment_accepted_implementation_sha256,
        "f0_deployment_install_receipt_sha256": marker.f0_deployment_install_receipt_sha256,
        "created_at_utc_us": marker.created_at_utc_us,
        "expires_at_utc_us": marker.expires_at_utc_us,
        "marker_sha256": marker.marker_sha256,
    }


def _marker_from_fields(values: dict[str, _MarkerValue]) -> HostStoreMaintenanceMarkerV1:
    """按封闭字段集复建并校验标记业务哈希。

    Args:
        values: wire 字段。

    Returns:
        与这些字段完全一致的标记。

    Raises:
        ValueError: 字段、类型或摘要不合法。
    """
    if (
        set(values) != {field.name for field in fields(HostStoreMaintenanceMarkerV1)}
        or values["schema_name"] != _MARKER_SCHEMA
        or type(values["schema_version"]) is not int
        or values["schema_version"] != 1
        or values["state"] != "ACTIVE"
    ):
        raise ValueError(_MARKER_INVALID)
    marker = build_host_store_maintenance_marker_v1(
        scope_sha256=_hex_field(values["scope_sha256"]),
        cutover_execution_id=bytes.fromhex(_hex_field(values["cutover_execution_id"], pattern=_HEX32)),
        request_nonce_sha256=_hex_field(values["request_nonce_sha256"]),
        p0_accepted_implementation_sha256=_hex_field(values["p0_accepted_implementation_sha256"]),
        f0_core_accepted_implementation_sha256=_hex_field(values["f0_core_accepted_implementation_sha256"]),
        f0_deployment_accepted_implementation_sha256=_hex_field(values["f0_deployment_accepted_implementation_sha256"]),
        f0_deployment_install_receipt_sha256=_hex_field(values["f0_deployment_install_receipt_sha256"]),
        created_at_utc_us=_marker_time(values["created_at_utc_us"]),
        expires_at_utc_us=_marker_time(values["expires_at_utc_us"]),
    )
    if marker.marker_sha256 != _hex_field(values["marker_sha256"]):
        raise ValueError(_MARKER_INVALID)
    return marker


def encode_host_store_maintenance_marker_v1(marker: HostStoreMaintenanceMarkerV1) -> bytes:
    """将完整验证后的标记编码为无尾部换行的规范 JSON。

    Args:
        marker: 标记 DTO。

    Returns:
        规范标记字节。

    Raises:
        ValueError: 非法字段或业务摘要漂移。
    """
    values = _marker_payload(marker)
    _marker_from_fields(values)
    return _canonical_host_json(values)


def decode_host_store_maintenance_marker_v1(payload: bytes) -> HostStoreMaintenanceMarkerV1:
    """严格读取冻结标记格式。重复键或非规范字节均失败。

    Args:
        payload: 完整当前标记文件字节。

    Returns:
        已重新验证的标记。

    Raises:
        ValueError: 非规范数据或摘要漂移。
    """
    if type(payload) is not bytes or len(payload) > _MARKER_CONTENT_CAP:
        raise ValueError(_MARKER_INVALID)
    try:
        values = json.loads(payload.decode("ascii"))
        if not isinstance(values, dict):
            raise ValueError(_MARKER_INVALID)
        marker = _marker_from_fields(values)
        if _canonical_host_json(values) != payload:
            raise ValueError(_MARKER_INVALID)
        return marker
    except (ValueError, RecursionError):
        raise ValueError(_MARKER_INVALID) from None


def _verify_marker_slot(
    stack: ExitStack, parent_fd: int, scope: HostStoreMaintenanceScopeV1
) -> HostStoreMaintenanceMarkerV1 | None:
    """检查已存在的标记名确实属于同一个数据库槽位。

    Args:
        stack: 读取期间持有的父和叶描述符。
        parent_fd: 已绑定的最终父目录。
        scope: 刚计算的范围。

    Returns:
        当前标记。文件缺席返回 None。

    Raises:
        HostStoreMaintenancePersistenceError: 标记存在但身份或内容无法绑定。
    """
    error = "MARKER_BASENAME_COLLISION"
    try:
        info = _read_child(parent_fd, scope.marker_basename)
        if info is None:
            return None
        if (
            not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1
            or (info.st_uid, info.st_gid) != (scope.expected_uid, scope.expected_gid)
        ):
            raise _scope_error(error)
        fd = _open_exact(stack, parent_fd, scope.marker_basename, info, flags=os.O_NONBLOCK, error=error)
        marker = decode_host_store_maintenance_marker_v1(os.pread(fd, _MARKER_CONTENT_CAP + 1, 0))
        if marker.scope_sha256 != scope.scope_sha256:
            raise _scope_error(error)
        _revalidate_entry(parent_fd, scope.marker_basename, info, error=error)
        return marker
    except (OSError, ValueError):
        raise _scope_error(error) from None


class HostStoreConnectionAdmissionKindV1(StrEnum):
    """Host SQLite 连接准入的封闭入口。"""

    OFFICIAL_LEGACY = "OFFICIAL_LEGACY"
    CUTOVER_TRUSTED_INTERNAL = "CUTOVER_TRUSTED_INTERNAL"


class HostStoreMaintenanceStateV1(StrEnum):
    """维护标记在准入协议中的状态。"""

    INACTIVE = "INACTIVE"
    ACTIVE = "ACTIVE"


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreConnectionAdmissionRequestV1:
    """绑定连接入口及受控切换授权的固定请求。"""

    kind: HostStoreConnectionAdmissionKindV1
    operation_id: str | None
    cutover_request_id: bytes | None
    p0_accepted_implementation_sha256: str | None
    f0_core_accepted_implementation_sha256: str | None
    f0_deployment_accepted_implementation_sha256: str | None
    f0_deployment_install_receipt_sha256: str | None
    canonical_request_sha256: str


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreConnectionAdmissionReadbackV1:
    """将连接许可绑定到请求、槽位和有条件维护标记。"""

    request_kind: HostStoreConnectionAdmissionKindV1
    canonical_request_sha256: str
    scope_sha256: str
    marker_state: HostStoreMaintenanceStateV1 | None
    marker_sha256: str | None
    decision: Literal["LEGACY_ALLOWED", "TRUSTED_INTERNAL_ALLOWED"]


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreTrustedInternalAdmissionReadbackV1:
    """外部可信准入核验器的封闭回执。"""

    request_kind: Literal[HostStoreConnectionAdmissionKindV1.CUTOVER_TRUSTED_INTERNAL]
    canonical_request_sha256: str
    scope_sha256: str
    marker_sha256: str
    verifier_build_sha256: str
    decision: Literal["TRUSTED_INTERNAL_ACCEPTED"]


@runtime_checkable
class HostStoreTrustedAdmissionUtcClockV1(Protocol):
    """受信切换专用 UTC 时间来源。"""

    def now_utc_us(self) -> int:
        """读取一次可信 UTC 微秒。

        Returns:
            UTC 微秒。

        Raises:
            RuntimeError: 授权时钟读取失败。
        """
        ...


@runtime_checkable
class HostStoreTrustedInternalAdmissionVerifierV1(Protocol):
    """维护所有者注入的验证器。"""

    def verify(
        self, *, request: HostStoreConnectionAdmissionRequestV1, scope: HostStoreMaintenanceScopeV1,
        marker: HostStoreMaintenanceMarkerV1,
    ) -> HostStoreTrustedInternalAdmissionReadbackV1:
        """核对受控操作及其部署授权。

        Args:
            request: 已固定哈希的维护请求。
            scope: 已复核的数据库槽位。
            marker: 同一次切换持久标记。

        Returns:
            精确绑定三项凭据的回执。

        Raises:
            RuntimeError: 受信校验失败。
        """
        ...


@final
class HostStoreConnectionAdmissionDenied(RuntimeError):
    """连接准入的闭集代码配对及只读槽位身份。"""

    def __init__(
        self, code: _AdmissionErrorCodeV1, *, detail_code: _AdmissionErrorDetailV1, scope_sha256: str | None,
    ) -> None:
        """绑定固定合法配对和已知槽位。

        Args:
            code: 冻结准入代码。
            detail_code: 与该代码匹配的冻结原因。
            scope_sha256: 已知槽位摘要，未知时为 None。
        Returns:
            无。
        Raises:
            ValueError: 代码配对或 scope 语法不合法。
        """
        typed_code: _AdmissionErrorCodeV1 = code
        typed_detail: _AdmissionErrorDetailV1 = detail_code
        if type(code) is not str or type(detail_code) is not str or detail_code not in _ADMISSION_ERROR_PAIRS_V1.get(code, ()):
            raise ValueError("HOST_STORE_ADMISSION_ERROR_PAIR_INVALID")
        _validate_error_context(scope_sha256, None)
        super().__init__(f"{code} {detail_code}")
        self._code: _AdmissionErrorCodeV1 = typed_code
        self._detail_code: _AdmissionErrorDetailV1 = typed_detail
        self._scope_sha256 = scope_sha256

    @property
    def code(self) -> _AdmissionErrorCodeV1:
        """读取固定准入代码。

        Args:
            无。
        Returns:
            冻结代码。
        Raises:
            无。
        """
        return self._code

    @property
    def detail_code(self) -> _AdmissionErrorDetailV1:
        """读取冻结准入原因。

        Args:
            无。
        Returns:
            冻结细分原因。
        Raises:
            无。
        """
        return self._detail_code

    @property
    def scope_sha256(self) -> str | None:
        """读取可用槽位身份。

        Args:
            无。
        Returns:
            已知摘要或 None。
        Raises:
            无。
        """
        return self._scope_sha256


def _request_error(scope_sha256: str | None = None) -> HostStoreConnectionAdmissionDenied:
    """返回请求不满足严格字段矩阵的错误。

    Args:
        scope_sha256: 可用槽位身份。

    Returns:
        固定请求错误。

    Raises:
        无。
    """
    return HostStoreConnectionAdmissionDenied(
        _CONNECTION_DENIED, detail_code="REQUEST_KIND_MATRIX_INVALID", scope_sha256=scope_sha256,
    )


def _readback_error(detail: _AdmissionErrorDetailV1, scope_sha256: str | None = None) -> HostStoreConnectionAdmissionDenied:
    """返回许可回执不一致的错误。

    Args:
        detail: 固定回执拒绝原因。
        scope_sha256: 可用槽位身份。

    Returns:
        固定回执错误。

    Raises:
        无。
    """
    return HostStoreConnectionAdmissionDenied(_READBACK_INVALID, detail_code=detail, scope_sha256=scope_sha256)


def _is_sha256(value: str | int | None) -> bool:
    """判断身份字段是否是准确的小写哈希。

    Args:
        value: 待检查字段。

    Returns:
        严格 lowerhex64 时为真。

    Raises:
        无。
    """
    return type(value) is str and _HEX64.fullmatch(value) is not None


def _request_body(request: HostStoreConnectionAdmissionRequestV1) -> dict[str, str | None]:
    """生成严格请求的自排除哈希前像字段。

    Args:
        request: 当前请求。

    Returns:
        固定 wire 字段及 cutover 身份的小写表示。

    Raises:
        无。
    """
    return {
        "kind": request.kind,
        "operation_id": request.operation_id,
        "cutover_request_id": request.cutover_request_id.hex() if request.cutover_request_id is not None else None,
        "p0_accepted_implementation_sha256": request.p0_accepted_implementation_sha256,
        "f0_core_accepted_implementation_sha256": request.f0_core_accepted_implementation_sha256,
        "f0_deployment_accepted_implementation_sha256": request.f0_deployment_accepted_implementation_sha256,
        "f0_deployment_install_receipt_sha256": request.f0_deployment_install_receipt_sha256,
    }


def build_host_store_official_legacy_admission_request_v1() -> HostStoreConnectionAdmissionRequestV1:
    """构造普通入口的固定请求和自排除哈希。

    Returns:
        完全确定的普通连接请求。

    Raises:
        无。
    """
    return HostStoreConnectionAdmissionRequestV1(
        kind=HostStoreConnectionAdmissionKindV1.OFFICIAL_LEGACY, operation_id=None, cutover_request_id=None,
        p0_accepted_implementation_sha256=None, f0_core_accepted_implementation_sha256=None,
        f0_deployment_accepted_implementation_sha256=None, f0_deployment_install_receipt_sha256=None,
        canonical_request_sha256="14b6e7640ae175dbfca470c650f5defa49828cbfe747745c75153a14288541a8",
    )


HOST_STORE_OFFICIAL_LEGACY_ADMISSION_V1 = build_host_store_official_legacy_admission_request_v1()


def build_host_store_trusted_internal_admission_request_v1(
    *, cutover_request_id: bytes, p0_accepted_implementation_sha256: str, f0_core_accepted_implementation_sha256: str,
    f0_deployment_accepted_implementation_sha256: str, f0_deployment_install_receipt_sha256: str,
) -> HostStoreConnectionAdmissionRequestV1:
    """构造严格绑定部署身份的受控切换请求。

    Args:
        cutover_request_id: 固定 16 字节切换身份。
        p0_accepted_implementation_sha256: 已验收 P0 实现摘要。
        f0_core_accepted_implementation_sha256: 已验收 F0 核心摘要。
        f0_deployment_accepted_implementation_sha256: 已验收部署实现摘要。
        f0_deployment_install_receipt_sha256: 部署安装回执。

    Returns:
        确定的、带自排除哈希的受控切换请求。

    Raises:
        HostStoreConnectionAdmissionDenied: 身份不符合固定矩阵。
    """
    if type(cutover_request_id) is not bytes or len(cutover_request_id) != 16 or not all(map(_is_sha256, (
        p0_accepted_implementation_sha256, f0_core_accepted_implementation_sha256,
        f0_deployment_accepted_implementation_sha256, f0_deployment_install_receipt_sha256,
    ))):
        raise _request_error()
    body = {
        "kind": HostStoreConnectionAdmissionKindV1.CUTOVER_TRUSTED_INTERNAL,
        "operation_id": _CUTOVER_OPERATION,
        "cutover_request_id": cutover_request_id.hex(),
        "p0_accepted_implementation_sha256": p0_accepted_implementation_sha256,
        "f0_core_accepted_implementation_sha256": f0_core_accepted_implementation_sha256,
        "f0_deployment_accepted_implementation_sha256": f0_deployment_accepted_implementation_sha256,
        "f0_deployment_install_receipt_sha256": f0_deployment_install_receipt_sha256,
    }
    return HostStoreConnectionAdmissionRequestV1(
        kind=HostStoreConnectionAdmissionKindV1.CUTOVER_TRUSTED_INTERNAL, operation_id=_CUTOVER_OPERATION,
        cutover_request_id=cutover_request_id,
        p0_accepted_implementation_sha256=p0_accepted_implementation_sha256,
        f0_core_accepted_implementation_sha256=f0_core_accepted_implementation_sha256,
        f0_deployment_accepted_implementation_sha256=f0_deployment_accepted_implementation_sha256,
        f0_deployment_install_receipt_sha256=f0_deployment_install_receipt_sha256,
        canonical_request_sha256=hashlib.sha256(_canonical_host_json(body)).hexdigest(),
    )


def encode_host_store_connection_admission_request_v1(request: HostStoreConnectionAdmissionRequestV1) -> bytes:
    """按请求类型核对精确字段、自排除哈希并编码。

    Args:
        request: 当前普通或受信维护请求。

    Returns:
        规范 JSON。

    Raises:
        HostStoreConnectionAdmissionDenied: 请求不满足固定字段矩阵。
    """
    if type(request) is not HostStoreConnectionAdmissionRequestV1:
        raise _request_error()
    if request.kind is HostStoreConnectionAdmissionKindV1.OFFICIAL_LEGACY:
        if request != HOST_STORE_OFFICIAL_LEGACY_ADMISSION_V1:
            raise _request_error()
    elif request.kind is HostStoreConnectionAdmissionKindV1.CUTOVER_TRUSTED_INTERNAL:
        if (
            request.operation_id != _CUTOVER_OPERATION
            or type(request.cutover_request_id) is not bytes
            or len(request.cutover_request_id) != 16
            or not all(map(_is_sha256, (
                request.p0_accepted_implementation_sha256, request.f0_core_accepted_implementation_sha256,
                request.f0_deployment_accepted_implementation_sha256, request.f0_deployment_install_receipt_sha256,
            )))
            or hashlib.sha256(_canonical_host_json(_request_body(request))).hexdigest() != request.canonical_request_sha256
        ):
            raise _request_error()
    else:
        raise _request_error()
    return _canonical_host_json({**_request_body(request), "canonical_request_sha256": request.canonical_request_sha256})


def decode_host_store_connection_admission_request_v1(payload: bytes) -> HostStoreConnectionAdmissionRequestV1:
    """严格解码并要求重编码后字节完全一致。

    Args:
        payload: 有界请求 JSON。

    Returns:
        已通过请求字段、哈希和规范字节校验的请求。

    Raises:
        HostStoreConnectionAdmissionDenied: 字段、类型、哈希或字节不规范。
    """
    if type(payload) is not bytes or len(payload) > _MARKER_CONTENT_CAP:
        raise _request_error()
    try:
        values = json.loads(payload.decode("ascii"))
        if not isinstance(values, dict):
            raise _request_error()
        if values["kind"] == HostStoreConnectionAdmissionKindV1.OFFICIAL_LEGACY:
            request = HOST_STORE_OFFICIAL_LEGACY_ADMISSION_V1
        else:
            request = build_host_store_trusted_internal_admission_request_v1(
                cutover_request_id=bytes.fromhex(_hex_field(values["cutover_request_id"], pattern=_HEX32)),
                p0_accepted_implementation_sha256=_hex_field(values["p0_accepted_implementation_sha256"]),
                f0_core_accepted_implementation_sha256=_hex_field(values["f0_core_accepted_implementation_sha256"]),
                f0_deployment_accepted_implementation_sha256=_hex_field(values["f0_deployment_accepted_implementation_sha256"]),
                f0_deployment_install_receipt_sha256=_hex_field(values["f0_deployment_install_receipt_sha256"]),
            )
    except (ValueError, KeyError, RecursionError):
        raise _request_error() from None
    if encode_host_store_connection_admission_request_v1(request) != payload:
        raise _request_error()
    return request


def encode_host_store_connection_admission_readback_v1(readback: HostStoreConnectionAdmissionReadbackV1) -> bytes:
    """验证准入回执交叉字段后编码。

    Args:
        readback: 普通或受控连接的准入回执。

    Returns:
        无尾部换行的规范 JSON。

    Raises:
        HostStoreConnectionAdmissionDenied: 回执的绑定字段不合法。
    """
    if type(readback) is not HostStoreConnectionAdmissionReadbackV1:
        raise _readback_error("READBACK_KIND_DECISION_MISMATCH")
    kind = readback.request_kind
    legacy = kind is HostStoreConnectionAdmissionKindV1.OFFICIAL_LEGACY
    trusted = kind is HostStoreConnectionAdmissionKindV1.CUTOVER_TRUSTED_INTERNAL
    if not ((legacy and readback.decision == "LEGACY_ALLOWED")
            or (trusted and readback.decision == "TRUSTED_INTERNAL_ALLOWED")):
        raise _readback_error("READBACK_KIND_DECISION_MISMATCH")
    legacy_hash = HOST_STORE_OFFICIAL_LEGACY_ADMISSION_V1.canonical_request_sha256
    if not _is_sha256(readback.canonical_request_sha256) or (legacy != (readback.canonical_request_sha256 == legacy_hash)):
        raise _readback_error("READBACK_REQUEST_HASH_MISMATCH")
    if not _is_sha256(readback.scope_sha256):
        raise _readback_error("READBACK_MARKER_SCOPE_MISMATCH")
    if not (
        (legacy and readback.marker_state is None and readback.marker_sha256 is None)
        or (trusted and readback.marker_state is HostStoreMaintenanceStateV1.ACTIVE and _is_sha256(readback.marker_sha256))
    ):
        raise _readback_error("READBACK_MARKER_PAIR_INVALID", readback.scope_sha256)
    return _canonical_host_json({
        "request_kind": kind, "canonical_request_sha256": readback.canonical_request_sha256,
        "scope_sha256": readback.scope_sha256, "marker_state": readback.marker_state,
        "marker_sha256": readback.marker_sha256, "decision": readback.decision,
    })


def decode_host_store_connection_admission_readback_v1(payload: bytes) -> HostStoreConnectionAdmissionReadbackV1:
    """解码回执并调用同一编码校验器核对规范字节。

    Args:
        payload: 有界准入回执 JSON。

    Returns:
        精确匹配回执字段矩阵的 DTO。

    Raises:
        HostStoreConnectionAdmissionDenied: 回执字段、类型或规范字节失败。
    """
    if type(payload) is not bytes or len(payload) > _MARKER_CONTENT_CAP:
        raise _readback_error("READBACK_KIND_DECISION_MISMATCH")
    try:
        values = json.loads(payload.decode("ascii"))
        if not isinstance(values, dict) or set(values) != {
            field.name for field in fields(HostStoreConnectionAdmissionReadbackV1)
        }:
            raise _readback_error("READBACK_KIND_DECISION_MISMATCH")
        kind = HostStoreConnectionAdmissionKindV1(values["request_kind"])
    except (ValueError, RecursionError):
        raise _readback_error("READBACK_KIND_DECISION_MISMATCH") from None
    marker_state = values["marker_state"]
    # 未知状态交给同一矩阵拒绝，保留请求哈希与范围的错误顺序。
    state = None if marker_state is None else (
        HostStoreMaintenanceStateV1.ACTIVE if marker_state == "ACTIVE" else HostStoreMaintenanceStateV1.INACTIVE
    )
    decoded = HostStoreConnectionAdmissionReadbackV1(
        request_kind=kind, canonical_request_sha256=values["canonical_request_sha256"],
        scope_sha256=values["scope_sha256"], marker_state=state, marker_sha256=values["marker_sha256"],
        decision=values["decision"],
    )
    if encode_host_store_connection_admission_readback_v1(decoded) != payload:
        raise _readback_error("READBACK_KIND_DECISION_MISMATCH", decoded.scope_sha256)
    return decoded


def _admission_error(
    scope: HostStoreMaintenanceScopeV1, detail: _AdmissionErrorDetailV1, *, code: _AdmissionErrorCodeV1 = _TRUSTED_ADMISSION_INVALID
) -> HostStoreConnectionAdmissionDenied:
    """返回绑定已观察槽位的准入拒绝。

    Args:
        scope: 已观察的范围。
        detail: 固定拒绝原因。
        code: 对应阶段的稳定错误码。

    Returns:
        含范围的准入错误。

    Raises:
        无。
    """
    return HostStoreConnectionAdmissionDenied(code, detail_code=detail, scope_sha256=scope.scope_sha256)


def _validate_trusted_time(
    scope: HostStoreMaintenanceScopeV1, marker: HostStoreMaintenanceMarkerV1,
    clock: HostStoreTrustedAdmissionUtcClockV1 | None,
) -> None:
    """在标记身份完整后只读取一次可信 UTC。

    Args:
        scope: 已观察槽位。
        marker: 已复核标记。
        clock: 仅受信入口需要的 UTC 时钟。

    Returns:
        无。

    Raises:
        HostStoreConnectionAdmissionDenied: 时钟不可用或超出标记时间窗口。
    """
    if clock is None:
        raise _admission_error(scope, "TRUSTED_CLOCK_REQUIRED", code=_TRUSTED_CLOCK_INVALID)
    try:
        current = clock.now_utc_us()
    except Exception:
        raise _admission_error(scope, "TRUSTED_CLOCK_EXCEPTION", code=_TRUSTED_CLOCK_INVALID) from None
    if type(current) is not int:
        raise _admission_error(scope, "TRUSTED_CLOCK_NON_INTEGER", code=_TRUSTED_CLOCK_INVALID)
    if current < 0:
        raise _admission_error(scope, "TRUSTED_CLOCK_NEGATIVE", code=_TRUSTED_CLOCK_INVALID)
    if current > _INT64_MAX:
        raise _admission_error(scope, "TRUSTED_CLOCK_OUT_OF_RANGE", code=_TRUSTED_CLOCK_INVALID)
    if current < marker.created_at_utc_us:
        raise _admission_error(scope, "TRUSTED_MARKER_NOT_YET_VALID", code=_MARKER_TEMPORAL_INVALID)
    if current >= marker.expires_at_utc_us:
        raise _admission_error(scope, "TRUSTED_MARKER_EXPIRED", code=_MARKER_TEMPORAL_INVALID)


def _validate_trusted_verifier(
    request: HostStoreConnectionAdmissionRequestV1, scope: HostStoreMaintenanceScopeV1,
    marker: HostStoreMaintenanceMarkerV1, verifier: HostStoreTrustedInternalAdmissionVerifierV1 | None,
) -> None:
    """校验外部受信回执明确绑定同一请求、槽位和标记。

    Args:
        request: 已核对的受控切换请求。
        scope: 已观察槽位。
        marker: 处于有效窗口的标记。
        verifier: 与切换操作匹配的受信外部核验器。

    Returns:
        无。

    Raises:
        HostStoreConnectionAdmissionDenied: 外部核验失败或返回不匹配的凭据。
    """
    if verifier is None:
        raise _admission_error(scope, "TRUSTED_VERIFIER_REQUIRED")
    try:
        answer = verifier.verify(request=request, scope=scope, marker=marker)
    except Exception:
        raise _admission_error(scope, "TRUSTED_VERIFIER_EXCEPTION") from None
    if (type(answer) is not HostStoreTrustedInternalAdmissionReadbackV1
            or answer.request_kind is not HostStoreConnectionAdmissionKindV1.CUTOVER_TRUSTED_INTERNAL):
        raise _admission_error(scope, "TRUSTED_VERIFIER_KIND_MISMATCH")
    if answer.canonical_request_sha256 != request.canonical_request_sha256:
        raise _admission_error(scope, "TRUSTED_VERIFIER_REQUEST_HASH_MISMATCH")
    if answer.scope_sha256 != scope.scope_sha256:
        raise _admission_error(scope, "TRUSTED_VERIFIER_SCOPE_MISMATCH")
    if answer.marker_sha256 != marker.marker_sha256:
        raise _admission_error(scope, "TRUSTED_VERIFIER_MARKER_HASH_MISMATCH")
    if answer.decision != "TRUSTED_INTERNAL_ACCEPTED" or not _is_sha256(answer.verifier_build_sha256):
        raise _admission_error(scope, "TRUSTED_VERIFIER_DECISION_MISMATCH")


def decide_host_store_connection_admission(
    *, request: HostStoreConnectionAdmissionRequestV1, scope: HostStoreMaintenanceScopeV1,
    marker: HostStoreMaintenanceMarkerV1 | None,
    trusted_admission_clock: HostStoreTrustedAdmissionUtcClockV1 | None,
    trusted_internal_verifier: HostStoreTrustedInternalAdmissionVerifierV1 | None,
) -> HostStoreConnectionAdmissionReadbackV1:
    """依次校验当前范围、维护标记、可信时间和回执。

    Args:
        request: 被签入连接上下文的规范请求。
        scope: 已从系统路径观察的范围。
        marker: 现时维护标记。
        trusted_admission_clock: 受信分支的明确时钟注入。
        trusted_internal_verifier: 受信分支的外部核验器。

    Returns:
        已绑定的准入许可。

    Raises:
        HostStoreConnectionAdmissionDenied: 请求或任一阶段的证据失败。
    """
    if type(scope) is not HostStoreMaintenanceScopeV1 or not _is_sha256(scope.scope_sha256):
        raise HostStoreConnectionAdmissionDenied(_SCOPE_INVALID, detail_code="SCOPE_INVALID", scope_sha256=None)
    try:
        encode_host_store_connection_admission_request_v1(request)
    except HostStoreConnectionAdmissionDenied:
        raise _request_error(scope.scope_sha256) from None
    if request.kind is HostStoreConnectionAdmissionKindV1.OFFICIAL_LEGACY:
        if marker is not None:
            raise _admission_error(scope, "LEGACY_MARKER_PRESENT", code=_CONNECTION_DENIED)
        if trusted_internal_verifier is not None:
            raise _admission_error(scope, "LEGACY_VERIFIER_MUST_BE_NULL", code=_READBACK_INVALID)
        return HostStoreConnectionAdmissionReadbackV1(
            request_kind=request.kind, canonical_request_sha256=request.canonical_request_sha256,
            scope_sha256=scope.scope_sha256, marker_state=None, marker_sha256=None, decision="LEGACY_ALLOWED",
        )
    if marker is None:
        raise _admission_error(scope, "TRUSTED_MARKER_REQUIRED")
    if type(marker) is not HostStoreMaintenanceMarkerV1 or marker.state != "ACTIVE":
        raise _admission_error(scope, "TRUSTED_MARKER_NOT_ACTIVE")
    if marker.scope_sha256 != scope.scope_sha256:
        raise _admission_error(scope, "TRUSTED_MARKER_SCOPE_MISMATCH")
    if marker.cutover_execution_id != request.cutover_request_id:
        raise _admission_error(scope, "TRUSTED_MARKER_CUTOVER_MISMATCH")
    if (
        marker.p0_accepted_implementation_sha256 != request.p0_accepted_implementation_sha256
        or marker.f0_core_accepted_implementation_sha256 != request.f0_core_accepted_implementation_sha256
        or marker.f0_deployment_accepted_implementation_sha256 != request.f0_deployment_accepted_implementation_sha256
        or marker.f0_deployment_install_receipt_sha256 != request.f0_deployment_install_receipt_sha256
    ):
        raise _admission_error(scope, "TRUSTED_MARKER_PHASE_IDENTITY_MISMATCH")
    try:
        encode_host_store_maintenance_marker_v1(marker)
    except ValueError:
        raise _admission_error(scope, "TRUSTED_MARKER_HASH_MISMATCH") from None
    _validate_trusted_time(scope, marker, trusted_admission_clock)
    _validate_trusted_verifier(request, scope, marker, trusted_internal_verifier)
    return HostStoreConnectionAdmissionReadbackV1(
        request_kind=request.kind, canonical_request_sha256=request.canonical_request_sha256,
        scope_sha256=scope.scope_sha256, marker_state=HostStoreMaintenanceStateV1.ACTIVE,
        marker_sha256=marker.marker_sha256, decision="TRUSTED_INTERNAL_ALLOWED",
    )


def read_host_store_maintenance_marker(scope: HostStoreMaintenanceScopeV1) -> HostStoreMaintenanceMarkerV1 | None:
    """重新绑定同一物理槽位，在持有目录 FD 时读取标记。

    Args:
        scope: 先前解析的范围。

    Returns:
        同槽位的持久标记，缺席返回 None。

    Raises:
        HostStoreMaintenancePersistenceError: 槽位或数据库观察身份已漂移。
    """
    if type(scope) is not HostStoreMaintenanceScopeV1 or not isinstance(scope.canonical_db_path, Path):
        raise _scope_error("PATH_TYPE_INVALID")
    observed, marker = _resolve_scope_and_marker(
        os.fspath(scope.canonical_db_path), filesystem_limits=HOST_STORE_FILESYSTEM_LIMITS_V1,
    )
    if observed != scope:
        detail = "PARENT_IDENTITY_DRIFT" if observed.scope_sha256 != scope.scope_sha256 else "LEAF_IDENTITY_DRIFT"
        raise _persistence_error_in_scope(_scope_error(detail), observed)
    return marker


def require_host_store_connection_admission(
    *, scope: HostStoreMaintenanceScopeV1, request: HostStoreConnectionAdmissionRequestV1,
    trusted_admission_clock: HostStoreTrustedAdmissionUtcClockV1 | None,
    trusted_internal_verifier: HostStoreTrustedInternalAdmissionVerifierV1 | None,
) -> HostStoreConnectionAdmissionReadbackV1:
    """读取当前实物，完成准入并核对将交给 SQLite 的上下文。

    Args:
        scope: 已解析范围。
        request: 当前官方或受信请求。
        trusted_admission_clock: 受信入口时钟，普通入口不读取。
        trusted_internal_verifier: 受信入口的证据验证器。

    Returns:
        可交给连接所有者的许可。

    Raises:
        HostStoreConnectionAdmissionDenied: 当前范围、请求、标记或回执不匹配。
    """
    try:
        marker = read_host_store_maintenance_marker(scope)
    except HostStoreMaintenancePersistenceError as error:
        raise HostStoreConnectionAdmissionDenied(
            _SCOPE_INVALID, detail_code="SCOPE_INVALID", scope_sha256=error.scope_sha256,
        ) from None
    readback = decide_host_store_connection_admission(
        request=request, scope=scope, marker=marker, trusted_admission_clock=trusted_admission_clock,
        trusted_internal_verifier=trusted_internal_verifier,
    )
    encode_host_store_connection_admission_readback_v1(readback)
    if readback.canonical_request_sha256 != request.canonical_request_sha256:
        raise _readback_error("READBACK_REQUEST_HASH_MISMATCH", scope.scope_sha256)
    if (
        readback.scope_sha256 != scope.scope_sha256
        or readback.marker_sha256 != (None if marker is None else marker.marker_sha256)
    ):
        raise _readback_error("READBACK_MARKER_SCOPE_MISMATCH", scope.scope_sha256)
    if marker is not None:
        # 可信回调返回后，路径和标记必须仍属于同一次授权。
        try:
            latest = read_host_store_maintenance_marker(scope)
        except HostStoreMaintenancePersistenceError:
            raise _readback_error("READBACK_MARKER_SCOPE_MISMATCH", scope.scope_sha256) from None
        if latest != marker:
            raise _readback_error("READBACK_MARKER_SCOPE_MISMATCH", scope.scope_sha256)
    return readback


_UMASK_INVALID: Literal["HOST_STORE_PRIVATE_CREATION_UMASK_AUTHORITY_INVALID"] = "HOST_STORE_PRIVATE_CREATION_UMASK_AUTHORITY_INVALID"
_LOCK_INVALID: Literal["HOST_STORE_PUBLICATION_LOCK_INVALID"] = "HOST_STORE_PUBLICATION_LOCK_INVALID"
_INODE_INVALID: Literal["HOST_STORE_PUBLICATION_INODE_BINDING_INVALID"] = "HOST_STORE_PUBLICATION_INODE_BINDING_INVALID"
_PUBLICATION_INVALID: Literal["HOST_STORE_MAINTENANCE_MARKER_PUBLICATION_INVALID"] = "HOST_STORE_MAINTENANCE_MARKER_PUBLICATION_INVALID"
_PUBLICATION_CONFLICT: Literal["HOST_STORE_MAINTENANCE_MARKER_PUBLICATION_CONFLICT"] = "HOST_STORE_MAINTENANCE_MARKER_PUBLICATION_CONFLICT"
_REMOVAL_INVALID: Literal["HOST_STORE_MAINTENANCE_MARKER_REMOVAL_INVALID"] = "HOST_STORE_MAINTENANCE_MARKER_REMOVAL_INVALID"
_REMOVAL_CONFLICT: Literal["HOST_STORE_MAINTENANCE_MARKER_REMOVAL_CONFLICT"] = "HOST_STORE_MAINTENANCE_MARKER_REMOVAL_CONFLICT"
_PRIVATE_FILE_MODE = 0o600
_PUBLICATION_LOCK_SUFFIX = ".publication-lock-v1"
_LOCK_OPEN_ATTEMPTS = 3
_LOCK_NAME = "HostStore v3 maintenance publication"
_PUBLISH_COMPONENT = ".publish-"
_REMOVE_COMPONENT = ".remove-"
_TEMP_SUFFIX = ".pending-v1"
_INTENT_SUFFIX = ".intent-v1"
_COMPLETION_SUFFIX = ".completion-v1"
_FIXED_UMASK = 0o077
# Linux 的 F_GETFL 会回显内核的 O_LARGEFILE，即使 Python 的 os 值在 64 位 ABI 为 0。
_LINUX_KERNEL_LARGEFILE = {"aarch64": 0x20000, "arm64": 0x20000, "x86_64": 0x8000, "amd64": 0x8000}


@final
@dataclass(frozen=True, slots=True)
class _HostStorePrivateCreationUmaskFactoryTokenV1:
    """只在本模块产生的名义权限。"""


_HOST_STORE_PRIVATE_CREATION_UMASK_FACTORY_TOKEN_V1 = _HostStorePrivateCreationUmaskFactoryTokenV1()


@final
@dataclass(frozen=True, slots=True, kw_only=True)
class HostStorePrivateCreationUmaskAuthorityV1:
    """单进程一次性固定私有创建掩码的凭据。"""

    publisher_pid: int
    fixed_umask: Literal[63]
    old_umask_audit: int
    factory_only_module_token_identity: _HostStorePrivateCreationUmaskFactoryTokenV1

    def __post_init__(self) -> None:
        """拒绝通过私有工厂以外的构造来源。

        Raises:
            HostStoreMaintenancePersistenceError: 私有 token 不匹配。
        """
        token = self.factory_only_module_token_identity
        if (
            type(token) is not _HostStorePrivateCreationUmaskFactoryTokenV1
            or token is not _HOST_STORE_PRIVATE_CREATION_UMASK_FACTORY_TOKEN_V1
        ):
            raise HostStoreMaintenancePersistenceError(_UMASK_INVALID, detail_code="UMASK_CAPABILITY_REQUIRED")


_HOST_STORE_PRIVATE_CREATION_UMASK_AUTHORITY_V1: HostStorePrivateCreationUmaskAuthorityV1 | None = None


def establish_host_store_private_creation_umask_authority_v1() -> HostStorePrivateCreationUmaskAuthorityV1:
    """在发布进程的单线程启动期一次性设置私有创建掩码。

    Returns:
        只在本进程有效的唯一发布凭据。

    Raises:
        HostStoreMaintenancePersistenceError: 进程、线程、掩码或平台与契约不符。
    """
    global _HOST_STORE_PRIVATE_CREATION_UMASK_AUTHORITY_V1
    if _HOST_STORE_PRIVATE_CREATION_UMASK_AUTHORITY_V1 is not None:
        raise HostStoreMaintenancePersistenceError(_UMASK_INVALID, detail_code="UMASK_ALREADY_ESTABLISHED")
    active_threads = threading.active_count()
    if sys.platform not in ("darwin", "linux") or type(active_threads) is not int or active_threads != 1:
        raise HostStoreMaintenancePersistenceError(_UMASK_INVALID, detail_code="UMASK_ESTABLISHMENT_LATE")
    pid = os.getpid()
    if type(pid) is not int or pid <= 0:
        raise HostStoreMaintenancePersistenceError(_UMASK_INVALID, detail_code="UMASK_PROCESS_IDENTITY_MISMATCH")
    try:
        previous = os.umask(_FIXED_UMASK)
    except OSError:
        raise HostStoreMaintenancePersistenceError(_UMASK_INVALID, detail_code="UMASK_ESTABLISHMENT_FAILED") from None
    if type(previous) is not int or not 0 <= previous <= 0o777:
        raise HostStoreMaintenancePersistenceError(_UMASK_INVALID, detail_code="UMASK_OLD_VALUE_INVALID")
    authority = HostStorePrivateCreationUmaskAuthorityV1(
        publisher_pid=pid, fixed_umask=63, old_umask_audit=previous,
        factory_only_module_token_identity=_HOST_STORE_PRIVATE_CREATION_UMASK_FACTORY_TOKEN_V1,
    )
    _HOST_STORE_PRIVATE_CREATION_UMASK_AUTHORITY_V1 = authority
    return authority


def _require_private_creation(authority: HostStorePrivateCreationUmaskAuthorityV1) -> None:
    """验证实际进程持有同一创建权限。

    Args:
        authority: 调用者提供的单进程凭据。

    Returns:
        无。

    Raises:
        HostStoreMaintenancePersistenceError: 名义身份、进程或固定值不符。
    """
    if (
        type(authority) is not HostStorePrivateCreationUmaskAuthorityV1
        or authority is not _HOST_STORE_PRIVATE_CREATION_UMASK_AUTHORITY_V1
        or type(authority.factory_only_module_token_identity) is not _HostStorePrivateCreationUmaskFactoryTokenV1
        or authority.factory_only_module_token_identity is not _HOST_STORE_PRIVATE_CREATION_UMASK_FACTORY_TOKEN_V1
    ):
        raise HostStoreMaintenancePersistenceError(_UMASK_INVALID, detail_code="UMASK_CAPABILITY_REQUIRED")
    pid = os.getpid()
    if type(pid) is not int or pid <= 0 or type(authority.publisher_pid) is not int or authority.publisher_pid != pid:
        raise HostStoreMaintenancePersistenceError(_UMASK_INVALID, detail_code="UMASK_PROCESS_IDENTITY_MISMATCH")
    if type(authority.fixed_umask) is not int or authority.fixed_umask != _FIXED_UMASK:
        raise HostStoreMaintenancePersistenceError(_UMASK_INVALID, detail_code="UMASK_FIXED_VALUE_INVALID")


def _file_is_private(info: os.stat_result, scope: HostStoreMaintenanceScopeV1, *, links: tuple[int, ...]) -> bool:
    """比较当前文件是否为同一拥有者的指定链接数私有文件。

    Args:
        info: FD 或不跟随链接目录项的元数据。
        scope: 当前工作区范围。
        links: 状态允许的链接数。

    Returns:
        精确普通 0600 文件且拥有者与链接数匹配时为真。
    """
    return (
        stat.S_ISREG(info.st_mode) and stat.S_IMODE(info.st_mode) == _PRIVATE_FILE_MODE
        and (info.st_uid, info.st_gid) == (scope.expected_uid, scope.expected_gid) and info.st_nlink in links
    )


def _check_open_capability(fd: int, *, lock: bool, writable: bool) -> None:
    """按同一 FD 的实际状态校验读写能力和关闭执行继承标记。

    Args:
        fd: 同一个协议文件 FD。
        lock: 是否为永久发布锁描述符。
        writable: 该协议阶段是否要求读写。

    Raises:
        HostStoreMaintenancePersistenceError: 文件访问模式或继承标记不符。
    """
    try:
        flags = fcntl.fcntl(fd, fcntl.F_GETFL)
        descriptor = fcntl.fcntl(fd, fcntl.F_GETFD)
    except OSError:
        code, detail = (_LOCK_INVALID, "TARGET_LOCK_CAPABILITY_INVALID") if lock else (
            _PUBLICATION_INVALID, "PRIVATE_F_GETFL_FAILED"
        )
        raise HostStoreMaintenancePersistenceError(code, detail_code=detail) from None
    detail = ""
    permitted = os.O_ACCMODE
    if sys.platform == "linux":
        permitted |= os.O_NOFOLLOW | _LINUX_KERNEL_LARGEFILE.get(platform.machine(), 0)
    if type(flags) is not int:
        detail = "PRIVATE_F_GETFL_UNSUPPORTED"
    elif flags & os.O_ACCMODE != (os.O_RDWR if writable else os.O_RDONLY):
        detail = "PRIVATE_ACCESS_MODE_INVALID"
    elif flags & ~permitted or type(descriptor) is not int or descriptor != fcntl.FD_CLOEXEC:
        detail = "PRIVATE_STATUS_FLAGS_INVALID"
    if detail:
        if lock:
            raise HostStoreMaintenancePersistenceError(_LOCK_INVALID, detail_code="TARGET_LOCK_CAPABILITY_INVALID")
        raise HostStoreMaintenancePersistenceError(_PUBLICATION_INVALID, detail_code=detail)


class _MaintenancePublicationLock:
    """在同一个持有父目录上串行化标记及其伴随回执。"""

    def __init__(self, held: _HeldMaintenanceScope) -> None:
        """初始化永久锁的文件名和作用域。

        Args:
            held: 已经保持打开的目录和数据库身份。
        """
        self.held = held
        self.name = held.scope.marker_basename + _PUBLICATION_LOCK_SUFFIX
        self.fd = -1
        self.stream: TextIO | None = None
        self.locked = False

    def __enter__(self) -> _MaintenancePublicationLock:
        """打开、验证、同步并锁定同一个永久文件。

        Returns:
            已获取锁的同一对象。

        Raises:
            HostStoreMaintenancePersistenceError: 锁创建、绑定、同步或获取失败。
        """
        self.held.revalidate()
        _validate_protocol_name(self.held, self.name)
        for attempt in range(_LOCK_OPEN_ATTEMPTS):
            try:
                self.fd = os.open(
                    self.name, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC,
                    _PRIVATE_FILE_MODE, dir_fd=self.held.parent_fd,
                )
                break
            except FileNotFoundError:
                if attempt + 1 == _LOCK_OPEN_ATTEMPTS:
                    raise HostStoreMaintenancePersistenceError(_LOCK_INVALID, detail_code="TARGET_LOCK_OPEN_FAILED") from None
                # APFS 并发首次 O_CREAT 可返回 ENOENT。未取得 FD，允许在同一父目录重试。
                self.held.revalidate()
            except OSError:
                raise HostStoreMaintenancePersistenceError(_LOCK_INVALID, detail_code="TARGET_LOCK_OPEN_FAILED") from None
        try:
            _check_open_capability(self.fd, lock=True, writable=True)
            self._check_binding("TARGET_LOCK_PATH_FD_IDENTITY_MISMATCH")
            try:
                os.fsync(self.fd)
                os.fsync(self.held.parent_fd)
            except OSError:
                raise HostStoreMaintenancePersistenceError(_LOCK_INVALID, detail_code="TARGET_LOCK_FSYNC_FAILED") from None
            try:
                self.stream = os.fdopen(self.fd, "r+", encoding="ascii", newline="", closefd=False)
                while True:
                    try:
                        acquire_text_file_lock(self.stream, blocking=True, lock_name=_LOCK_NAME)
                        break
                    except InterruptedError:
                        continue
                self.locked = True
            except OSError:
                raise HostStoreMaintenancePersistenceError(_LOCK_INVALID, detail_code="TARGET_LOCK_ACQUIRE_FAILED") from None
            self.revalidate()
            return self
        except BaseException:
            self._close()
            raise

    def _check_binding(self, detail: _MaintenanceErrorDetailV1) -> None:
        """核对锁文件的 inode、权限和零字节大小。

        Args:
            detail: 路径身份错误时使用的固定详情。

        Raises:
            HostStoreMaintenancePersistenceError: 当前永久锁发生漂移。
        """
        try:
            owner = os.fstat(self.fd)
            path = _read_child(self.held.parent_fd, self.name)
        except OSError:
            raise HostStoreMaintenancePersistenceError(_LOCK_INVALID, detail_code=detail) from None
        if not _file_is_private(owner, self.held.scope, links=(1,)) or owner.st_size != 0:
            raise HostStoreMaintenancePersistenceError(_LOCK_INVALID, detail_code="TARGET_LOCK_METADATA_INVALID")
        if path is None or _stat_identity(owner) != _stat_identity(path) or path.st_size != 0:
            raise HostStoreMaintenancePersistenceError(_LOCK_INVALID, detail_code=detail)

    def revalidate(self) -> None:
        """在变更前确认仍持有同一锁及路径。

        Raises:
            HostStoreMaintenancePersistenceError: 锁生命周期或范围失效。
        """
        if not self.locked or self.stream is None or self.stream.fileno() != self.fd:
            raise HostStoreMaintenancePersistenceError(_LOCK_INVALID, detail_code="TARGET_LOCK_LIFETIME_INVALID")
        try:
            self.held.revalidate()
        except HostStoreMaintenancePersistenceError:
            raise HostStoreMaintenancePersistenceError(_LOCK_INVALID, detail_code="TARGET_LOCK_LIFETIME_INVALID") from None
        self._check_binding("TARGET_LOCK_LIFETIME_INVALID")

    def _close(self) -> None:
        """先显式解锁，再关闭流和 FD。

        Raises:
            HostStoreMaintenancePersistenceError: 底层释放或关闭失败。
        """
        try:
            try:
                if self.locked and self.stream is not None:
                    release_text_file_lock(self.stream, lock_name=_LOCK_NAME)
            finally:
                try:
                    if self.stream is not None:
                        self.stream.close()
                finally:
                    os.close(self.fd)
        except OSError:
            raise HostStoreMaintenancePersistenceError(_LOCK_INVALID, detail_code="TARGET_LOCK_RELEASE_FAILED") from None

    def __exit__(
        self, _type: type[BaseException] | None, _exc: BaseException | None, _traceback: TracebackType | None,
    ) -> None:
        """在任何结果返回前同步释放该永久锁。"""
        self._close()


def _validate_protocol_name(held: _HeldMaintenanceScope, name: str) -> None:
    """拒绝超出已观察文件系统边界的协议叶名。

    Args:
        held: 当前维护目录及其真实限额。
        name: 工厂派生的协议叶名。

    Raises:
        HostStoreMaintenancePersistenceError: 文件名或完整路径越界。
    """
    if len(name.encode("ascii")) > held.name_max:
        raise _scope_error("PATH_COMPONENT_OVERLONG")
    if len(os.fspath(held.scope.canonical_parent_path / name).encode("utf-8")) + 1 > held.path_max:
        raise _scope_error("PATH_FULL_LENGTH_EXCEEDED")


@dataclass(frozen=True, slots=True)
class _ProtocolFile:
    """已绑定协议叶名和同一个打开描述符。"""

    name: str
    fd: int
    private: bool


def _verify_protocol_binding(
    lock: _MaintenancePublicationLock, file: _ProtocolFile, *, links: tuple[int, ...],
) -> os.stat_result:
    """验证同一个文件描述符仍对应精确路径和权限。

    Args:
        lock: 维护发布锁。
        file: 当前已打开对象。
        links: 当前协议状态允许的链接数。

    Returns:
        经验证的同一 FD 元数据。

    Raises:
        HostStoreMaintenancePersistenceError: 路径或文件状态已漂移。
    """
    detail = "PRIVATE_PATH_FD_IDENTITY_MISMATCH" if file.private else "TARGET_PATH_FD_IDENTITY_MISMATCH"
    try:
        descriptor = os.fstat(file.fd)
        path = _read_child(lock.held.parent_fd, file.name)
    except OSError:
        raise HostStoreMaintenancePersistenceError(_INODE_INVALID, detail_code=detail) from None
    if (
        path is None or not _file_is_private(descriptor, lock.held.scope, links=links)
        or _stat_identity(descriptor) != _stat_identity(path) or descriptor.st_size != path.st_size
    ):
        raise HostStoreMaintenancePersistenceError(_INODE_INVALID, detail_code=detail)
    return descriptor


def _open_protocol_file(
    stack: ExitStack, lock: _MaintenancePublicationLock, name: str, *,
    private: bool, create: bool = False,
) -> _ProtocolFile | None:
    """以当前状态要求的权限打开已有或新建协议文件。

    Args:
        stack: 保持文件打开到当前协议步骤完成。
        lock: 此槽位发布持有的锁。
        name: 安全且有界的文件名。
        private: 真值表示需要可写 private FD。
        create: 使用独占创建。

    Returns:
        已验证的描述符。未请求创建且文件缺席返回 None。

    Raises:
        HostStoreMaintenancePersistenceError: 文件打不开、能力或初始元数据不符。
    """
    _validate_protocol_name(lock.held, name)
    detail = "PRIVATE_STATE_INVALID" if private else "TARGET_STATE_INVALID"
    flags = os.O_RDWR if private else os.O_RDONLY
    if create:
        flags |= os.O_CREAT | os.O_EXCL
    try:
        before = _read_child(lock.held.parent_fd, name)
        if before is None and not create:
            return None
        if before is not None and not _file_is_private(before, lock.held.scope, links=(1, 2)):
            raise HostStoreMaintenancePersistenceError(_PUBLICATION_INVALID, detail_code=detail)
        fd = os.open(
            name, flags | os.O_NOFOLLOW | os.O_CLOEXEC, _PRIVATE_FILE_MODE, dir_fd=lock.held.parent_fd,
        )
        stack.callback(os.close, fd)
        _check_open_capability(fd, lock=False, writable=private)
        descriptor = os.fstat(fd)
        if not _file_is_private(descriptor, lock.held.scope, links=(1,) if create else (1, 2)):
            raise HostStoreMaintenancePersistenceError(
                _PUBLICATION_INVALID, detail_code="PRIVATE_INITIAL_MODE_INVALID" if create else detail,
            )
        if before is not None and _stat_identity(before) != _stat_identity(descriptor):
            inode_detail = "PRIVATE_PATH_FD_IDENTITY_MISMATCH" if private else "TARGET_PATH_FD_IDENTITY_MISMATCH"
            raise HostStoreMaintenancePersistenceError(_INODE_INVALID, detail_code=inode_detail)
        file = _ProtocolFile(name, fd, private)
        _verify_protocol_binding(lock, file, links=(descriptor.st_nlink,))
        return file
    except OSError:
        raise HostStoreMaintenancePersistenceError(_PUBLICATION_INVALID, detail_code=detail) from None


def _pread_protocol_bytes(file: _ProtocolFile) -> bytes:
    """从已检查能力的同一个 FD 核对完整大小、EOF 和稳定元数据。

    Args:
        file: 已打开的协议文件。

    Returns:
        封闭上限内的完整字节。

    Raises:
        HostStoreMaintenancePersistenceError: 短读、EOF 缺失、元数据漂移或读取失败。
    """
    detail = "PRIVATE_STATE_INVALID" if file.private else "TARGET_STATE_INVALID"
    try:
        before = os.fstat(file.fd)
        if not 0 <= before.st_size <= _MARKER_CONTENT_CAP:
            raise HostStoreMaintenancePersistenceError(_PUBLICATION_INVALID, detail_code=detail)
        content = os.pread(file.fd, _MARKER_CONTENT_CAP + 1, 0)
        # 短读不能充当崩溃留下的合法前缀，否则会解除仍含分歧尾部的文件。
        if len(content) != before.st_size or os.pread(file.fd, 1, before.st_size) != b"":
            raise HostStoreMaintenancePersistenceError(_PUBLICATION_INVALID, detail_code=detail)
        after = os.fstat(file.fd)
    except OSError:
        raise HostStoreMaintenancePersistenceError(_PUBLICATION_INVALID, detail_code=detail) from None
    if (
        _stat_identity(before) != _stat_identity(after)
        or before.st_size != after.st_size
        or before.st_mtime_ns != after.st_mtime_ns
        or before.st_ctime_ns != after.st_ctime_ns
    ):
        raise HostStoreMaintenancePersistenceError(_PUBLICATION_INVALID, detail_code=detail)
    return content


def _unlink_bound_protocol_file(
    lock: _MaintenancePublicationLock, file: _ProtocolFile, *, links: int, expected: bytes,
) -> None:
    """立即重新绑定同一 FD 和字节后，只解除指定目录项。

    Args:
        lock: 当前持有的发布锁。
        file: 将要解除的精确协议文件。
        links: 删除前应该观察的链接数。
        expected: 此目录项的确切规范字节或已经核验的合法前缀。

    Raises:
        HostStoreMaintenancePersistenceError: 路径、内容或解除后读回不一致。
    """
    detail = "PRIVATE_PATH_FD_IDENTITY_MISMATCH" if file.private else "TARGET_PATH_FD_IDENTITY_MISMATCH"
    lock.revalidate()
    _verify_protocol_binding(lock, file, links=(links,))
    if _pread_protocol_bytes(file) != expected:
        raise HostStoreMaintenancePersistenceError(_INODE_INVALID, detail_code=detail)
    try:
        os.unlink(file.name, dir_fd=lock.held.parent_fd)
        if os.fstat(file.fd).st_nlink != links - 1 or _read_child(lock.held.parent_fd, file.name) is not None:
            raise HostStoreMaintenancePersistenceError(_INODE_INVALID, detail_code=detail)
        os.fsync(lock.held.parent_fd)
    except OSError:
        raise HostStoreMaintenancePersistenceError(_INODE_INVALID, detail_code=detail) from None


def _prepare_private_bytes(
    lock: _MaintenancePublicationLock, file: _ProtocolFile, expected: bytes, *, empty: bool,
) -> None:
    """在专属 FD 写入或重核验完整备份字节。

    Args:
        lock: 当前槽位发布锁。
        file: 当前阶段的已验证可写 FD。
        expected: 要完整公布的规范字节。
        empty: 是否来自独占新建。

    Raises:
        HostStoreMaintenancePersistenceError: 写入、模式重申或持久核验失败。
    """
    try:
        if empty:
            pending = memoryview(expected)
            while pending:
                consumed = os.write(file.fd, pending)
                if consumed <= 0:
                    raise OSError("incomplete private write")
                pending = pending[consumed:]
        os.fchmod(file.fd, _PRIVATE_FILE_MODE)
        _verify_protocol_binding(lock, file, links=(1,))
        os.fsync(file.fd)
    except OSError:
        raise HostStoreMaintenancePersistenceError(_PUBLICATION_INVALID, detail_code="PRIVATE_STATE_INVALID") from None
    if _pread_protocol_bytes(file) != expected:
        raise HostStoreMaintenancePersistenceError(_PUBLICATION_INVALID, detail_code="PRIVATE_STATE_INVALID")


def _publish_protocol_link(
    lock: _MaintenancePublicationLock, file: _ProtocolFile, target: str, expected: bytes,
) -> os.stat_result:
    """使用同一父 FD 的 no-replace 链接公布 private 文件。

    Args:
        lock: 当前维护发布锁。
        file: 已经同步的 private 文件。
        target: 新公布的文件名。
        expected: 全量规范字节。

    Returns:
        清理 private 名后同一 inode 的元数据。

    Raises:
        HostStoreMaintenancePersistenceError: 预读回、链接或末态验证失败。
    """
    lock.revalidate()
    _verify_protocol_binding(lock, file, links=(1,))
    if _pread_protocol_bytes(file) != expected:
        raise HostStoreMaintenancePersistenceError(_PUBLICATION_INVALID, detail_code="PRIVATE_STATE_INVALID")
    try:
        parent = lock.held.parent_fd
        os.link(file.name, target, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
        os.fsync(parent)
    except FileExistsError:
        raise HostStoreMaintenancePersistenceError(_PUBLICATION_CONFLICT, detail_code="MARKER_BYTES_CONFLICT") from None
    except OSError:
        raise HostStoreMaintenancePersistenceError(_PUBLICATION_INVALID, detail_code="TARGET_STATE_INVALID") from None
    target_file = _ProtocolFile(target, file.fd, False)
    _verify_protocol_binding(lock, target_file, links=(2,))
    _unlink_bound_protocol_file(lock, file, links=2, expected=expected)
    final = _verify_protocol_binding(lock, target_file, links=(1,))
    if _pread_protocol_bytes(target_file) != expected:
        raise HostStoreMaintenancePersistenceError(_PUBLICATION_INVALID, detail_code="TARGET_STATE_INVALID")
    return final


def _publish_create_once(
    lock: _MaintenancePublicationLock, *, target: str, private: str, payload: bytes,
    conflict_code: _MaintenanceErrorCodeV1, conflict_detail: _MaintenanceErrorDetailV1,
) -> tuple[bool, os.stat_result]:
    """恢复既有目标或在同一把锁内从有界 private 状态发布。

    Args:
        lock: 发布、移除与伴随回执共享的锁。
        target: 发布对象的最终名。
        private: 此内容唯一的暂存名。
        payload: 要逐字节证明的内容。
        conflict_code: 目标证据不同时的错误码。
        conflict_detail: 目标证据不同时的详情。

    Returns:
        本次是否创建最终名及最终文件的已验证元数据。

    Raises:
        HostStoreMaintenancePersistenceError: 声明状态不合法或存在冲突。
    """
    with ExitStack() as stack:
        published = _open_protocol_file(stack, lock, target, private=False)
        staging = _open_protocol_file(stack, lock, private, private=True)
        if published is not None:
            if _pread_protocol_bytes(published) != payload:
                raise HostStoreMaintenancePersistenceError(conflict_code, detail_code=conflict_detail)
            if staging is not None:
                public_stat = _verify_protocol_binding(lock, published, links=(1, 2))
                private_stat = _verify_protocol_binding(lock, staging, links=(1, 2))
                if (public_stat.st_dev, public_stat.st_ino) != (private_stat.st_dev, private_stat.st_ino):
                    raise HostStoreMaintenancePersistenceError(
                        _PUBLICATION_INVALID, detail_code="TARGET_PRIVATE_DIFFERENT_INODE",
                    )
                _unlink_bound_protocol_file(lock, staging, links=2, expected=payload)
            end = _verify_protocol_binding(lock, published, links=(1,))
            os.fsync(lock.held.parent_fd)
            return False, end
        if staging is not None:
            _verify_protocol_binding(lock, staging, links=(1,))
            previous = _pread_protocol_bytes(staging)
            if previous == payload:
                _prepare_private_bytes(lock, staging, payload, empty=False)
                return True, _publish_protocol_link(lock, staging, target, payload)
            if not payload.startswith(previous):
                raise HostStoreMaintenancePersistenceError(_PUBLICATION_INVALID, detail_code="PRIVATE_PREFIX_RECOVERY_INVALID")
            _unlink_bound_protocol_file(lock, staging, links=1, expected=previous)

    with ExitStack() as stack:
        new = _open_protocol_file(stack, lock, private, private=True, create=True)
        assert new is not None
        _prepare_private_bytes(lock, new, payload, empty=True)
        return True, _publish_protocol_link(lock, new, target, payload)


class HostStoreMaintenanceMarkerPublicationDispositionV1(StrEnum):
    """发布后可由重新打开的读取方核验的结果。"""

    PUBLISHED = "PUBLISHED"
    EXACT_ALREADY_PUBLISHED = "EXACT_ALREADY_PUBLISHED"


class HostStoreMaintenanceMarkerRemovalDispositionV1(StrEnum):
    """移除和读取已完成移除的结果。"""

    REMOVED = "REMOVED"
    EXACT_ALREADY_REMOVED = "EXACT_ALREADY_REMOVED"


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreMaintenanceMarkerReadbackV1:
    """发布后最终标记的绑定和已核验元数据。"""

    scope_sha256: str
    marker_path: Path
    marker_sha256: str
    marker_size: int
    marker_st_dev: int
    marker_st_ino: int
    marker_uid: int
    marker_gid: int
    marker_mode: Literal[384]
    marker_nlink: Literal[1]
    disposition: HostStoreMaintenanceMarkerPublicationDispositionV1


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreMaintenanceMarkerRemovalIntentV1:
    """先于解除标记持久化的精确移除意图。"""

    scope_sha256: str
    expected_marker_sha256: str
    intent_sha256: str


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreMaintenanceMarkerRemovalReadbackV1:
    """同一标记移除完成后的固定记录。"""

    scope_sha256: str
    expected_marker_sha256: str
    intent_sha256: str
    disposition: HostStoreMaintenanceMarkerRemovalDispositionV1
    completion_sha256: str


def _removal_intent(scope_sha256: str, expected_marker_sha256: str) -> HostStoreMaintenanceMarkerRemovalIntentV1:
    """构造固定范围与待移除标记的自排除哈希。

    Args:
        scope_sha256: 当前工作区槽位。
        expected_marker_sha256: 调用者明确验证的标记身份。

    Returns:
        完整移除意图。

    Raises:
        HostStoreMaintenancePersistenceError: 输入哈希形状不合法。
    """
    if not (_is_sha256(scope_sha256) and _is_sha256(expected_marker_sha256)):
        raise HostStoreMaintenancePersistenceError(_REMOVAL_INVALID, detail_code="REMOVE_EXPECTED_MARKER_MISMATCH")
    digest = hashlib.sha256(_canonical_host_json({
        "scope_sha256": scope_sha256, "expected_marker_sha256": expected_marker_sha256,
    })).hexdigest()
    return HostStoreMaintenanceMarkerRemovalIntentV1(
        scope_sha256=scope_sha256, expected_marker_sha256=expected_marker_sha256, intent_sha256=digest,
    )


def _removal_completion(
    intent: HostStoreMaintenanceMarkerRemovalIntentV1,
) -> HostStoreMaintenanceMarkerRemovalReadbackV1:
    """构造与原始移除意图相绑定的持久完成记录。

    Args:
        intent: 原始已验证移除意图。

    Returns:
        业务摘要与重放处置无关的持久移除记录。
    """
    body = {
        "scope_sha256": intent.scope_sha256, "expected_marker_sha256": intent.expected_marker_sha256,
        "intent_sha256": intent.intent_sha256, "disposition": HostStoreMaintenanceMarkerRemovalDispositionV1.REMOVED,
    }
    return HostStoreMaintenanceMarkerRemovalReadbackV1(
        scope_sha256=intent.scope_sha256, expected_marker_sha256=intent.expected_marker_sha256,
        intent_sha256=intent.intent_sha256, disposition=HostStoreMaintenanceMarkerRemovalDispositionV1.REMOVED,
        completion_sha256=hashlib.sha256(_canonical_host_json(body)).hexdigest(),
    )


def encode_host_store_maintenance_marker_removal_intent_v1(intent: HostStoreMaintenanceMarkerRemovalIntentV1) -> bytes:
    """验证并编码规范移除意图。

    Args:
        intent: 要持久化的移除意图。

    Returns:
        严格规范字节。

    Raises:
        HostStoreMaintenancePersistenceError: 摘要或字段不一致。
    """
    if type(intent) is not HostStoreMaintenanceMarkerRemovalIntentV1 or intent != _removal_intent(
        intent.scope_sha256, intent.expected_marker_sha256,
    ):
        raise HostStoreMaintenancePersistenceError(_REMOVAL_CONFLICT, detail_code="REMOVE_INTENT_CONFLICT")
    return _canonical_host_json({
        "scope_sha256": intent.scope_sha256, "expected_marker_sha256": intent.expected_marker_sha256,
        "intent_sha256": intent.intent_sha256,
    })


def decode_host_store_maintenance_marker_removal_intent_v1(payload: bytes) -> HostStoreMaintenanceMarkerRemovalIntentV1:
    """解码移除意图并验证精确字节。

    Args:
        payload: 有界规范 JSON。

    Returns:
        完整移除意图。

    Raises:
        HostStoreMaintenancePersistenceError: 格式、字段或摘要不一致。
    """
    try:
        if type(payload) is not bytes or len(payload) > _MARKER_CONTENT_CAP:
            raise ValueError
        values = json.loads(payload.decode("ascii"))
        if not isinstance(values, dict):
            raise ValueError
        intent = _removal_intent(values["scope_sha256"], values["expected_marker_sha256"])
        if encode_host_store_maintenance_marker_removal_intent_v1(intent) != payload:
            raise ValueError
        return intent
    except (ValueError, KeyError, RecursionError, HostStoreMaintenancePersistenceError):
        raise HostStoreMaintenancePersistenceError(_REMOVAL_CONFLICT, detail_code="REMOVE_INTENT_CONFLICT") from None


def encode_host_store_maintenance_marker_removal_readback_v1(
    readback: HostStoreMaintenanceMarkerRemovalReadbackV1,
) -> bytes:
    """验证并编码移除完成回执。

    Args:
        readback: 已完成或已精确重读的移除回执。

    Returns:
        严格规范字节。

    Raises:
        HostStoreMaintenancePersistenceError: 移除意图、完成摘要或处置不符。
    """
    if type(readback) is not HostStoreMaintenanceMarkerRemovalReadbackV1:
        raise HostStoreMaintenancePersistenceError(_REMOVAL_CONFLICT, detail_code="REMOVE_COMPLETION_CONFLICT")
    intent = _removal_intent(readback.scope_sha256, readback.expected_marker_sha256)
    if (
        type(readback.disposition) is not HostStoreMaintenanceMarkerRemovalDispositionV1
        or readback.intent_sha256 != intent.intent_sha256
        or readback.completion_sha256 != _removal_completion(intent).completion_sha256
    ):
        raise HostStoreMaintenancePersistenceError(_REMOVAL_CONFLICT, detail_code="REMOVE_COMPLETION_CONFLICT")
    return _canonical_host_json({
        "scope_sha256": readback.scope_sha256, "expected_marker_sha256": readback.expected_marker_sha256,
        "intent_sha256": readback.intent_sha256, "disposition": readback.disposition,
        "completion_sha256": readback.completion_sha256,
    })


def decode_host_store_maintenance_marker_removal_readback_v1(
    payload: bytes,
) -> HostStoreMaintenanceMarkerRemovalReadbackV1:
    """解析完成回执并要求与规范重编码相等。

    Args:
        payload: 有界规范 JSON。

    Returns:
        与固定意图和完成身份相绑定的回执。

    Raises:
        HostStoreMaintenancePersistenceError: 字节、处置或摘要不同。
    """
    try:
        if type(payload) is not bytes or len(payload) > _MARKER_CONTENT_CAP:
            raise ValueError
        values = json.loads(payload.decode("ascii"))
        if not isinstance(values, dict):
            raise ValueError
        readback = HostStoreMaintenanceMarkerRemovalReadbackV1(
            scope_sha256=values["scope_sha256"], expected_marker_sha256=values["expected_marker_sha256"],
            intent_sha256=values["intent_sha256"], completion_sha256=values["completion_sha256"],
            disposition=HostStoreMaintenanceMarkerRemovalDispositionV1(values["disposition"]),
        )
        if encode_host_store_maintenance_marker_removal_readback_v1(readback) != payload:
            raise ValueError
        return readback
    except (ValueError, KeyError, RecursionError, HostStoreMaintenancePersistenceError):
        raise HostStoreMaintenancePersistenceError(_REMOVAL_CONFLICT, detail_code="REMOVE_COMPLETION_CONFLICT") from None


def _removal_names(scope: HostStoreMaintenanceScopeV1, marker_sha256: str) -> tuple[str, str]:
    """返回固定意图和完成回执的永久文件名。

    Args:
        scope: 当前维护槽位。
        marker_sha256: 明确的标记摘要。

    Returns:
        永久意图名和完成名。
    """
    prefix = scope.marker_basename + _REMOVE_COMPONENT + marker_sha256
    return prefix + _INTENT_SUFFIX, prefix + _COMPLETION_SUFFIX


def _inspect_marker_protocol(
    lock: _MaintenancePublicationLock, expected_marker_sha256: str, *, removing: bool,
) -> None:
    """阻止与已移除标记或未完成其他协议状态冲突的操作。

    Args:
        lock: 当前共享发布锁。
        expected_marker_sha256: 本次操作绑定的标记身份。
        removing: 当前操作是否为移除。

    Raises:
        HostStoreMaintenancePersistenceError: 存在额外暂存对象、未完成移除或旧代重发。
    """
    scope = lock.held.scope
    publish_prefix = scope.marker_basename + _PUBLISH_COMPONENT
    remove_prefix = scope.marker_basename + _REMOVE_COMPONENT
    names = set(os.listdir(lock.held.parent_fd))
    allowed_publish = publish_prefix + expected_marker_sha256 + _TEMP_SUFFIX
    removals: set[str] = set()
    for name in names:
        if not name.startswith(scope.marker_basename) or name in (scope.marker_basename, lock.name):
            continue
        if name.startswith(publish_prefix):
            if removing or name != allowed_publish:
                raise HostStoreMaintenancePersistenceError(_PUBLICATION_INVALID, detail_code="EXTRA_LINK_OR_PATH")
            continue
        if not name.startswith(remove_prefix):
            raise HostStoreMaintenancePersistenceError(_PUBLICATION_INVALID, detail_code="EXTRA_LINK_OR_PATH")
        match = re.fullmatch(r"([0-9a-f]{64})(?:\.intent-v1|\.completion-v1)(?:\.pending-v1)?", name[len(remove_prefix):])
        if match is None:
            raise HostStoreMaintenancePersistenceError(_PUBLICATION_INVALID, detail_code="EXTRA_LINK_OR_PATH")
        removals.add(match.group(1))
    for digest in sorted(removals):
        if digest == expected_marker_sha256:
            if removing:
                continue
            raise HostStoreMaintenancePersistenceError(_PUBLICATION_CONFLICT, detail_code="MARKER_BYTES_CONFLICT")
        intent_name, complete_name = _removal_names(scope, digest)
        if not {intent_name, complete_name} <= names or any(
            name + _TEMP_SUFFIX in names for name in (intent_name, complete_name)
        ):
            raise HostStoreMaintenancePersistenceError(_REMOVAL_CONFLICT, detail_code="REMOVE_INTENT_CONFLICT")
        intent = _removal_intent(scope.scope_sha256, digest)
        with ExitStack() as evidence:
            old_intent = _open_protocol_file(evidence, lock, intent_name, private=False)
            old_completion = _open_protocol_file(evidence, lock, complete_name, private=False)
            if old_intent is None or old_completion is None:
                raise HostStoreMaintenancePersistenceError(_REMOVAL_CONFLICT, detail_code="REMOVE_COMPLETION_CONFLICT")
            _verify_protocol_binding(lock, old_intent, links=(1,))
            _verify_protocol_binding(lock, old_completion, links=(1,))
            if (
                _pread_protocol_bytes(old_intent) != encode_host_store_maintenance_marker_removal_intent_v1(intent)
                or _pread_protocol_bytes(old_completion) != encode_host_store_maintenance_marker_removal_readback_v1(
                    _removal_completion(intent)
                )
            ):
                raise HostStoreMaintenancePersistenceError(_REMOVAL_CONFLICT, detail_code="REMOVE_COMPLETION_CONFLICT")


def publish_host_store_maintenance_marker_v1(
    *, scope: HostStoreMaintenanceScopeV1, marker: HostStoreMaintenanceMarkerV1,
    private_creation_umask_authority: HostStorePrivateCreationUmaskAuthorityV1,
) -> HostStoreMaintenanceMarkerReadbackV1:
    """使用同槽位同目录永久锁，公开经持久化的维护标记。

    Args:
        scope: 先前观察到的规范维护范围。
        marker: 要发布的规范活跃标记。
        private_creation_umask_authority: 当前进程的明确私有创建权限。

    Returns:
        新发布或相同文件重读的精确证据。

    Raises:
        HostStoreMaintenancePersistenceError: 文件身份、协议状态或持久发布失败。
    """
    _require_private_creation(private_creation_umask_authority)
    if type(scope) is not HostStoreMaintenanceScopeV1:
        raise _scope_error("PATH_TYPE_INVALID")
    try:
        payload = encode_host_store_maintenance_marker_v1(marker)
    except ValueError:
        raise HostStoreMaintenancePersistenceError(_PUBLICATION_INVALID, detail_code="TARGET_STATE_INVALID") from None
    if marker.scope_sha256 != scope.scope_sha256:
        raise _scope_error("MARKER_BASENAME_COLLISION")
    bound_scope: HostStoreMaintenanceScopeV1 | None = None
    try:
        with _hold_maintenance_scope(
            os.fspath(scope.canonical_db_path), filesystem_limits=HOST_STORE_FILESYSTEM_LIMITS_V1,
        ) as held:
            bound_scope = held.scope
            if scope != held.scope:
                raise _scope_error("LEAF_IDENTITY_DRIFT")
            with _MaintenancePublicationLock(held) as lock:
                _inspect_marker_protocol(lock, marker.marker_sha256, removing=False)
                published, info = _publish_create_once(
                    lock, target=scope.marker_basename,
                    private=scope.marker_basename + _PUBLISH_COMPONENT + marker.marker_sha256 + _TEMP_SUFFIX,
                    payload=payload, conflict_code=_PUBLICATION_CONFLICT, conflict_detail="MARKER_BYTES_CONFLICT",
                )
    except HostStoreMaintenancePersistenceError as error:
        if bound_scope is None:
            raise
        raise _persistence_error_in_scope(error, bound_scope) from None
    except OSError:
        error = HostStoreMaintenancePersistenceError(_PUBLICATION_INVALID, detail_code="TARGET_STATE_INVALID")
        if bound_scope is not None:
            error = _persistence_error_in_scope(error, bound_scope)
        raise error from None
    disposition = (HostStoreMaintenanceMarkerPublicationDispositionV1.PUBLISHED if published
                   else HostStoreMaintenanceMarkerPublicationDispositionV1.EXACT_ALREADY_PUBLISHED)
    return HostStoreMaintenanceMarkerReadbackV1(
        scope_sha256=scope.scope_sha256, marker_path=scope.marker_path, marker_sha256=marker.marker_sha256,
        marker_size=info.st_size, marker_st_dev=info.st_dev, marker_st_ino=info.st_ino,
        marker_uid=info.st_uid, marker_gid=info.st_gid, marker_mode=384, marker_nlink=1, disposition=disposition,
    )


def _remove_marker_under_lock(
    lock: _MaintenancePublicationLock, intent: HostStoreMaintenanceMarkerRemovalIntentV1,
) -> HostStoreMaintenanceMarkerRemovalReadbackV1:
    """按意图、解除目录项和完成记录的顺序移除。

    Args:
        lock: 当前槽位的持有发布锁。
        intent: 调用者明确的移除意图。

    Returns:
        可恢复的完成凭据。

    Raises:
        HostStoreMaintenancePersistenceError: 标记、移除状态或持久验证失败。
    """
    scope = lock.held.scope
    target = scope.marker_basename
    intent_name, completion_name = _removal_names(scope, intent.expected_marker_sha256)
    completion = _removal_completion(intent)
    _inspect_marker_protocol(lock, intent.expected_marker_sha256, removing=True)
    with ExitStack() as files:
        current = _open_protocol_file(files, lock, target, private=False)
        completion_present = _read_child(lock.held.parent_fd, completion_name) is not None
        intent_present = _read_child(lock.held.parent_fd, intent_name) is not None
        if current is None and not intent_present:
            detail = "REMOVE_COMPLETION_CONFLICT" if completion_present else "REMOVE_ABSENT_WITHOUT_INTENT"
            code = _REMOVAL_CONFLICT if completion_present else _REMOVAL_INVALID
            raise HostStoreMaintenancePersistenceError(code, detail_code=detail)
        current_payload = None
        if current is not None:
            _verify_protocol_binding(lock, current, links=(1,))
            current_payload = _pread_protocol_bytes(current)
            try:
                observed = decode_host_store_maintenance_marker_v1(current_payload)
            except ValueError:
                raise HostStoreMaintenancePersistenceError(
                    _REMOVAL_CONFLICT, detail_code="REMOVE_EXPECTED_MARKER_MISMATCH",
                ) from None
            if observed.scope_sha256 != scope.scope_sha256 or observed.marker_sha256 != intent.expected_marker_sha256:
                raise HostStoreMaintenancePersistenceError(_REMOVAL_CONFLICT, detail_code="REMOVE_EXPECTED_MARKER_MISMATCH")
            if completion_present or _read_child(lock.held.parent_fd, completion_name + _TEMP_SUFFIX) is not None:
                raise HostStoreMaintenancePersistenceError(_REMOVAL_CONFLICT, detail_code="REMOVE_COMPLETION_CONFLICT")

        _publish_create_once(
            lock, target=intent_name, private=intent_name + _TEMP_SUFFIX,
            payload=encode_host_store_maintenance_marker_removal_intent_v1(intent),
            conflict_code=_REMOVAL_CONFLICT, conflict_detail="REMOVE_INTENT_CONFLICT",
        )
        if current is not None:
            assert current_payload is not None
            _unlink_bound_protocol_file(lock, current, links=1, expected=current_payload)
    if _read_child(lock.held.parent_fd, target) is not None:
        raise HostStoreMaintenancePersistenceError(_INODE_INVALID, detail_code="TARGET_PATH_FD_IDENTITY_MISMATCH")

    published, _ = _publish_create_once(
        lock, target=completion_name, private=completion_name + _TEMP_SUFFIX,
        payload=encode_host_store_maintenance_marker_removal_readback_v1(completion),
        conflict_code=_REMOVAL_CONFLICT, conflict_detail="REMOVE_COMPLETION_CONFLICT",
    )
    if _read_child(lock.held.parent_fd, target) is not None:
        raise HostStoreMaintenancePersistenceError(_INODE_INVALID, detail_code="TARGET_PATH_FD_IDENTITY_MISMATCH")
    if published:
        return completion
    return HostStoreMaintenanceMarkerRemovalReadbackV1(
        scope_sha256=completion.scope_sha256, expected_marker_sha256=completion.expected_marker_sha256,
        intent_sha256=completion.intent_sha256, completion_sha256=completion.completion_sha256,
        disposition=HostStoreMaintenanceMarkerRemovalDispositionV1.EXACT_ALREADY_REMOVED,
    )


def remove_host_store_maintenance_marker_v1(
    *, scope: HostStoreMaintenanceScopeV1, expected_marker_sha256: str,
    private_creation_umask_authority: HostStorePrivateCreationUmaskAuthorityV1,
) -> HostStoreMaintenanceMarkerRemovalReadbackV1:
    """持久化移除意图后释放精确标记，并公布可重读完成回执。

    Args:
        scope: 先前观察到的规范维护范围。
        expected_marker_sha256: 要移除的精确标记摘要。
        private_creation_umask_authority: 当前进程的私有创建权限。

    Returns:
        本次完成或已经精确完成的证据。

    Raises:
        HostStoreMaintenancePersistenceError: 范围、文件、预期摘要或协议状态不一致。
    """
    _require_private_creation(private_creation_umask_authority)
    if type(scope) is not HostStoreMaintenanceScopeV1:
        raise _scope_error("PATH_TYPE_INVALID")
    intent = _removal_intent(scope.scope_sha256, expected_marker_sha256)
    bound_scope: HostStoreMaintenanceScopeV1 | None = None
    try:
        with _hold_maintenance_scope(
            os.fspath(scope.canonical_db_path), filesystem_limits=HOST_STORE_FILESYSTEM_LIMITS_V1,
        ) as held:
            bound_scope = held.scope
            if scope != held.scope:
                raise _scope_error("LEAF_IDENTITY_DRIFT")
            with _MaintenancePublicationLock(held) as lock:
                return _remove_marker_under_lock(lock, intent)
    except HostStoreMaintenancePersistenceError as error:
        if bound_scope is None:
            raise
        raise _persistence_error_in_scope(error, bound_scope) from None
    except OSError:
        error = HostStoreMaintenancePersistenceError(_PUBLICATION_INVALID, detail_code="TARGET_STATE_INVALID")
        if bound_scope is not None:
            error = _persistence_error_in_scope(error, bound_scope)
        raise error from None


_Q_SAMPLE_INTERVAL_NS = 500_000_000
_Q_TTL_MAX_NS = 300_000_000_000
_Q_SAMPLE_MAX = 65535
_Q_SAMPLE_DOMAIN = b"DAYU_HOST_STORE_QUIESCENCE_SAMPLE_ROOT_V1"
_Q_CODEC_INVALID = "HOST_STORE_QUIESCENCE_CODEC_INVALID"


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreLegacyWriterQuiescenceRequestV1:
    """冻结的 双样本请求及完整启动器快照。"""

    schema_name: Literal['HOST_STORE_LEGACY_WRITER_QUIESCENCE_REQUEST_V1']
    schema_version: Literal[1]
    outer_attempt_id: bytes
    os_family: Literal['MACOS', 'LINUX']
    workspace_root: Path
    workspace_identity_sha256: str
    db_path: Path
    database_identity_sha256: str
    parent_path: Path
    parent_identity_sha256: str
    p0_accepted_implementation_sha256: str
    f0_core_accepted_implementation_sha256: str
    f0_deployment_accepted_implementation_sha256: str
    f0_deployment_install_receipt_sha256: str
    admission_block_epoch: int
    official_launcher_registry: OfficialLauncherRegistrySnapshotV1
    nonce: bytes
    issued_at_utc_us: int
    expires_at_utc_us: int
    issued_monotonic_ns: int
    expires_monotonic_ns: int
    sample_interval_ns: Literal[500000000]
    canonical_request_sha256: str


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreLegacyWriterQuiescenceBeginV1:
    """冻结的 BEGIN 时钟代与既定等待目标。"""

    schema_name: Literal['HOST_STORE_LEGACY_WRITER_QUIESCENCE_BEGIN_V1']
    schema_version: Literal[1]
    canonical_request_sha256: str
    admission_block_epoch: int
    monotonic_epoch_identity_sha256: str
    now0_monotonic_ns: int
    wait_target_monotonic_ns: int
    begin_sha256: str


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreLegacyWriterQuiescenceSample1ContinuationV1:
    """冻结的 首样本完整可重开续接证据。"""

    schema_name: Literal['HOST_STORE_LEGACY_WRITER_QUIESCENCE_SAMPLE1_CONTINUATION_V1']
    schema_version: Literal[1]
    canonical_request_sha256: str
    admission_block_epoch: int
    monotonic_epoch_identity_sha256: str
    begin_sha256: str
    now0_monotonic_ns: int
    wait_target_monotonic_ns: int
    sample1_monotonic_ns: int
    sample1_utc_us: int
    official_launcher_registry: OfficialLauncherRegistrySnapshotV1
    sample1_snapshot_file_sha256: str
    sample1_row_count: int
    sample1_root_sha256: str
    sample1_writer_count: Literal[0]
    continuation_sha256: str


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreLegacyWriterQuiescenceSample2ContinuationV1:
    """冻结的 第二样本完整可重开续接证据。"""

    schema_name: Literal['HOST_STORE_LEGACY_WRITER_QUIESCENCE_SAMPLE2_CONTINUATION_V1']
    schema_version: Literal[1]
    canonical_request_sha256: str
    admission_block_epoch: int
    monotonic_epoch_identity_sha256: str
    sample1_continuation_sha256: str
    wait_target_monotonic_ns: int
    wait_return_monotonic_ns: int
    sample2_monotonic_ns: int
    sample2_utc_us: int
    official_launcher_registry: OfficialLauncherRegistrySnapshotV1
    sample2_snapshot_file_sha256: str
    sample2_row_count: int
    sample2_root_sha256: str
    sample2_writer_count: Literal[0]
    continuation_sha256: str


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreLegacyWriterQuiescenceV1:
    """冻结的 仅含规定根与计数的停写回执。"""

    schema_name: Literal['HOST_STORE_LEGACY_WRITER_QUIESCENCE_V1']
    schema_version: Literal[1]
    canonical_request_sha256: str
    os_family: Literal['MACOS', 'LINUX']
    official_launcher_registry_schema_name: Literal['OFFICIAL_LAUNCHER_REGISTRY_SNAPSHOT_V1']
    official_launcher_registry_schema_version: Literal[1]
    official_launcher_discovery_source_sha256: str
    official_launcher_count: int
    official_launcher_root_sha256: str
    sample1_utc_us: int
    sample1_monotonic_ns: int
    sample1_row_count: int
    sample1_root_sha256: str
    sample2_utc_us: int
    sample2_monotonic_ns: int
    sample2_row_count: int
    sample2_root_sha256: str
    admission_block_epoch: int
    writer_count: Literal[0]
    record_sha256: str


_QuiescenceRecord = HostStoreLegacyWriterQuiescenceRequestV1 | HostStoreLegacyWriterQuiescenceBeginV1 | HostStoreLegacyWriterQuiescenceSample1ContinuationV1 | HostStoreLegacyWriterQuiescenceSample2ContinuationV1 | HostStoreLegacyWriterQuiescenceV1
_QuiescenceRecordT = TypeVar("_QuiescenceRecordT", bound=_QuiescenceRecord)

_QuiescenceErrorCode: TypeAlias = Literal[
    'HOST_STORE_QUIESCENCE_CANCELLED',
    'HOST_STORE_QUIESCENCE_CANCELLATION_FAILED',
    'HOST_STORE_QUIESCENCE_TIMEOUT',
    'HOST_STORE_QUIESCENCE_CLOCK_INVALID',
    'HOST_STORE_QUIESCENCE_CLOCK_FAILED',
    'HOST_STORE_QUIESCENCE_MONOTONIC_EPOCH_INVALID',
    'HOST_STORE_QUIESCENCE_CONTINUATION_INVALID',
    'HOST_STORE_QUIESCENCE_WAIT_EARLY_RETURN',
    'HOST_STORE_QUIESCENCE_WAIT_FAILED',
    'HOST_STORE_OFFICIAL_LAUNCHER_PROVIDER_FAILED',
    'HOST_STORE_OFFICIAL_LAUNCHER_SNAPSHOT_DRIFT',
    'HOST_STORE_OFFICIAL_LAUNCHER_OBSERVATION_INVALID',
    'HOST_STORE_OFFICIAL_LAUNCHER_WRITER_PRESENT',
]
_QuiescenceErrorDetail: TypeAlias = Literal[
    'CANCEL_BEFORE_START',
    'CANCEL_DURING_PROVIDER1',
    'CANCEL_BEFORE_RESUME_WAIT',
    'CANCEL_DURING_WAIT',
    'CANCEL_DURING_PROVIDER2',
    'CANCELLATION_EXCEPTION_BEFORE_START',
    'CANCELLATION_EXCEPTION_POST_PROVIDER1',
    'CANCELLATION_EXCEPTION_BEFORE_RESUME_WAIT',
    'CANCELLATION_EXCEPTION_POST_WAIT',
    'CANCELLATION_EXCEPTION_POST_PROVIDER2',
    'DEADLINE_BEFORE_START',
    'PROVIDER1_RETURN_AT_OR_AFTER_EXPIRY',
    'RESUME_AT_OR_AFTER_EXPIRY',
    'WAIT_RETURN_AT_OR_AFTER_EXPIRY',
    'PROVIDER2_RETURN_AT_OR_AFTER_EXPIRY',
    'CLOCK_NON_INTEGER_INITIAL',
    'CLOCK_NON_INTEGER_POST_PROVIDER1',
    'CLOCK_NON_INTEGER_RESUME',
    'CLOCK_NON_INTEGER_POST_WAIT',
    'CLOCK_NON_INTEGER_POST_PROVIDER2',
    'CLOCK_NEGATIVE_INITIAL',
    'CLOCK_ROLLBACK_POST_PROVIDER1',
    'CLOCK_ROLLBACK_RESUME',
    'CLOCK_ROLLBACK_POST_WAIT',
    'CLOCK_ROLLBACK_POST_PROVIDER2',
    'UTC_DERIVATION_NEGATIVE_SAMPLE1',
    'UTC_DERIVATION_NEGATIVE_SAMPLE2',
    'UTC_DERIVATION_OVERFLOW_SAMPLE1',
    'UTC_DERIVATION_OVERFLOW_SAMPLE2',
    'CLOCK_EXCEPTION_INITIAL',
    'CLOCK_EXCEPTION_POST_PROVIDER1',
    'CLOCK_EXCEPTION_RESUME',
    'CLOCK_EXCEPTION_POST_WAIT',
    'CLOCK_EXCEPTION_POST_PROVIDER2',
    'MONOTONIC_EPOCH_IDENTITY_INVALID_INITIAL',
    'MONOTONIC_EPOCH_IDENTITY_DRIFT_POST_PROVIDER1',
    'MONOTONIC_EPOCH_IDENTITY_DRIFT_BEFORE_RESUME_WAIT',
    'MONOTONIC_EPOCH_IDENTITY_DRIFT_POST_WAIT',
    'MONOTONIC_EPOCH_IDENTITY_DRIFT_POST_PROVIDER2',
    'BEGIN_REQUEST_MISMATCH',
    'BEGIN_WAIT_TARGET_INVALID',
    'SAMPLE1_REQUEST_MISMATCH',
    'SAMPLE1_CONTINUATION_HASH_MISMATCH',
    'SAMPLE2_REQUEST_MISMATCH',
    'SAMPLE2_CONTINUATION_HASH_MISMATCH',
    'WAIT_RETURNED_BEFORE_TARGET',
    'WAIT_EXCEPTION',
    'PROVIDER1_EXCEPTION',
    'PROVIDER2_EXCEPTION',
    'SNAPSHOT1_REQUEST_MISMATCH',
    'SNAPSHOT2_REQUEST_MISMATCH',
    'SNAPSHOT2_SAMPLE1_MISMATCH',
    'SNAPSHOT_OBSERVATION_ROW_INVALID',
    'SNAPSHOT_MEMBER_STATE_INVALID',
    'SNAPSHOT_MEMBER_PROCESS_COUNT_MISMATCH',
    'SNAPSHOT_MEMBER_PROCESS_ROOT_MISMATCH',
    'SNAPSHOT_MEMBER_EVIDENCE_COUNT_MISMATCH',
    'SNAPSHOT_MEMBER_EVIDENCE_ROOT_MISMATCH',
    'SAMPLE_ROW_COUNT_MISMATCH',
    'SAMPLE_ROOT_MISMATCH',
    'WRITER_PRESENT_SAMPLE1',
    'WRITER_PRESENT_SAMPLE2',
]
_Q_ERROR_PAIRS: dict[_QuiescenceErrorCode, frozenset[_QuiescenceErrorDetail]] = {
    'HOST_STORE_QUIESCENCE_CANCELLED': frozenset(('CANCEL_BEFORE_START', 'CANCEL_DURING_PROVIDER1', 'CANCEL_BEFORE_RESUME_WAIT', 'CANCEL_DURING_WAIT', 'CANCEL_DURING_PROVIDER2',)),
    'HOST_STORE_QUIESCENCE_CANCELLATION_FAILED': frozenset(('CANCELLATION_EXCEPTION_BEFORE_START', 'CANCELLATION_EXCEPTION_POST_PROVIDER1', 'CANCELLATION_EXCEPTION_BEFORE_RESUME_WAIT', 'CANCELLATION_EXCEPTION_POST_WAIT', 'CANCELLATION_EXCEPTION_POST_PROVIDER2',)),
    'HOST_STORE_QUIESCENCE_TIMEOUT': frozenset(('DEADLINE_BEFORE_START', 'PROVIDER1_RETURN_AT_OR_AFTER_EXPIRY', 'RESUME_AT_OR_AFTER_EXPIRY', 'WAIT_RETURN_AT_OR_AFTER_EXPIRY', 'PROVIDER2_RETURN_AT_OR_AFTER_EXPIRY',)),
    'HOST_STORE_QUIESCENCE_CLOCK_INVALID': frozenset(('CLOCK_NON_INTEGER_INITIAL', 'CLOCK_NON_INTEGER_POST_PROVIDER1', 'CLOCK_NON_INTEGER_RESUME', 'CLOCK_NON_INTEGER_POST_WAIT', 'CLOCK_NON_INTEGER_POST_PROVIDER2', 'CLOCK_NEGATIVE_INITIAL', 'CLOCK_ROLLBACK_POST_PROVIDER1', 'CLOCK_ROLLBACK_RESUME', 'CLOCK_ROLLBACK_POST_WAIT', 'CLOCK_ROLLBACK_POST_PROVIDER2', 'UTC_DERIVATION_NEGATIVE_SAMPLE1', 'UTC_DERIVATION_NEGATIVE_SAMPLE2', 'UTC_DERIVATION_OVERFLOW_SAMPLE1', 'UTC_DERIVATION_OVERFLOW_SAMPLE2',)),
    'HOST_STORE_QUIESCENCE_CLOCK_FAILED': frozenset(('CLOCK_EXCEPTION_INITIAL', 'CLOCK_EXCEPTION_POST_PROVIDER1', 'CLOCK_EXCEPTION_RESUME', 'CLOCK_EXCEPTION_POST_WAIT', 'CLOCK_EXCEPTION_POST_PROVIDER2',)),
    'HOST_STORE_QUIESCENCE_MONOTONIC_EPOCH_INVALID': frozenset(('MONOTONIC_EPOCH_IDENTITY_INVALID_INITIAL', 'MONOTONIC_EPOCH_IDENTITY_DRIFT_POST_PROVIDER1', 'MONOTONIC_EPOCH_IDENTITY_DRIFT_BEFORE_RESUME_WAIT', 'MONOTONIC_EPOCH_IDENTITY_DRIFT_POST_WAIT', 'MONOTONIC_EPOCH_IDENTITY_DRIFT_POST_PROVIDER2',)),
    'HOST_STORE_QUIESCENCE_CONTINUATION_INVALID': frozenset(('BEGIN_REQUEST_MISMATCH', 'BEGIN_WAIT_TARGET_INVALID', 'SAMPLE1_REQUEST_MISMATCH', 'SAMPLE1_CONTINUATION_HASH_MISMATCH', 'SAMPLE2_REQUEST_MISMATCH', 'SAMPLE2_CONTINUATION_HASH_MISMATCH',)),
    'HOST_STORE_QUIESCENCE_WAIT_EARLY_RETURN': frozenset(('WAIT_RETURNED_BEFORE_TARGET',)),
    'HOST_STORE_QUIESCENCE_WAIT_FAILED': frozenset(('WAIT_EXCEPTION',)),
    'HOST_STORE_OFFICIAL_LAUNCHER_PROVIDER_FAILED': frozenset(('PROVIDER1_EXCEPTION', 'PROVIDER2_EXCEPTION',)),
    'HOST_STORE_OFFICIAL_LAUNCHER_SNAPSHOT_DRIFT': frozenset(('SNAPSHOT1_REQUEST_MISMATCH', 'SNAPSHOT2_REQUEST_MISMATCH', 'SNAPSHOT2_SAMPLE1_MISMATCH',)),
    'HOST_STORE_OFFICIAL_LAUNCHER_OBSERVATION_INVALID': frozenset(('SNAPSHOT_OBSERVATION_ROW_INVALID', 'SNAPSHOT_MEMBER_STATE_INVALID', 'SNAPSHOT_MEMBER_PROCESS_COUNT_MISMATCH', 'SNAPSHOT_MEMBER_PROCESS_ROOT_MISMATCH', 'SNAPSHOT_MEMBER_EVIDENCE_COUNT_MISMATCH', 'SNAPSHOT_MEMBER_EVIDENCE_ROOT_MISMATCH', 'SAMPLE_ROW_COUNT_MISMATCH', 'SAMPLE_ROOT_MISMATCH',)),
    'HOST_STORE_OFFICIAL_LAUNCHER_WRITER_PRESENT': frozenset(('WRITER_PRESENT_SAMPLE1', 'WRITER_PRESENT_SAMPLE2',)),
}


@final
class HostStoreQuiescenceError(RuntimeError):
    """双样本阶段的只读闭集错误及可定位观察索引。"""

    def __init__(
        self, code: _QuiescenceErrorCode, *, detail_code: _QuiescenceErrorDetail,
        observation_index: int | None,
    ) -> None:
        """建立不携带原始异常或可变载荷的语义错误。

        Args:
            code: 冻结错误代码。
            detail_code: 与代码配对的固定原因。
            observation_index: 可定位单行时的零基索引，否则为 None。
        Returns:
            无。
        Raises:
            ValueError: 代码、原因或索引不符合冻结闭集。
        """
        typed_code: _QuiescenceErrorCode = code
        typed_detail: _QuiescenceErrorDetail = detail_code
        if type(code) is not str or type(detail_code) is not str or detail_code not in _Q_ERROR_PAIRS.get(code, ()):
            raise ValueError(_Q_CODEC_INVALID)
        if observation_index is not None and (type(observation_index) is not int or not 0 <= observation_index < _Q_SAMPLE_MAX):
            raise ValueError(_Q_CODEC_INVALID)
        super().__init__(f"{code} {detail_code}")
        self._code: _QuiescenceErrorCode = typed_code
        self._detail_code: _QuiescenceErrorDetail = typed_detail
        self._observation_index = observation_index

    @property
    def code(self) -> _QuiescenceErrorCode:
        """读取固定错误代码。

        Args:
            无。
        Returns:
            原代码。
        Raises:
            无。
        """
        return self._code

    @property
    def detail_code(self) -> _QuiescenceErrorDetail:
        """读取与代码配对的固定原因。

        Args:
            无。
        Returns:
            原原因。
        Raises:
            无。
        """
        return self._detail_code

    @property
    def observation_index(self) -> int | None:
        """读取可定位的排序观察索引。

        Args:
            无。
        Returns:
            零基索引或 None。
        Raises:
            无。
        """
        return self._observation_index


def _q_error(
    code: _QuiescenceErrorCode, detail: _QuiescenceErrorDetail, *, index: int | None = None,
) -> HostStoreQuiescenceError:
    """生成本模块拥有的闭集语义异常。

    Args:
        code: 固定代码。
        detail: 固定原因。
        index: 可定位观察的零基索引。
    Returns:
        只读异常。
    Raises:
        ValueError: 内部调用给出非合同配对。
    """
    return HostStoreQuiescenceError(code, detail_code=detail, observation_index=index)


def _q_int(value: int, *, maximum: int = _INT64_MAX, minimum: int = 0) -> CanonicalInteger:
    """将精确非布尔区间整数表示为规范词元。

    Args:
        value: 原始语义整数。
        maximum: 包含的上界。
        minimum: 包含的下界。
    Returns:
        规范整数词元。
    Raises:
        ValueError: 类型或边界不合法。
    """
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(_Q_CODEC_INVALID)
    return CanonicalInteger(str(value))


def _q_hash(value: str) -> str:
    """要求精确小写 ASCII SHA-256 字符串。

    Args:
        value: 原摘要。
    Returns:
        未改写的摘要。
    Raises:
        ValueError: 类型或语法不合法。
    """
    if type(value) is not str or _HEX64.fullmatch(value) is None:
        raise ValueError(_Q_CODEC_INVALID)
    return value


def _q_literal(value: str, expected: str) -> str:
    """要求精确文本字面。

    Args:
        value: 原字段。
        expected: 冻结字面。
    Returns:
        原字段。
    Raises:
        ValueError: 类型或内容不符。
    """
    if type(value) is not str or value != expected:
        raise ValueError(_Q_CODEC_INVALID)
    return value


def _q_os(value: str) -> Literal["MACOS", "LINUX"]:
    """将精确 OS 字面收窄到冻结类型。

    Args:
        value: 原字段。
    Returns:
        MACOS 或 LINUX。
    Raises:
        ValueError: 非冻结 OS。
    """
    if type(value) is not str or value not in ("MACOS", "LINUX"):
        raise ValueError(_Q_CODEC_INVALID)
    return value


def _q_hex_bytes(value: bytes, length: int) -> str:
    """核对精确 bytes 长度并编码小写十六进制。

    Args:
        value: 二进制身份或 nonce。
        length: 冻结长度。
    Returns:
        小写十六进制。
    Raises:
        ValueError: 类型或长度不符。
    """
    if type(value) is not bytes or len(value) != length:
        raise ValueError(_Q_CODEC_INVALID)
    return value.hex()


def _q_path_text(value: str) -> str:
    """先核对原始绝对路径拼写，避免 Path 消除空组件或点组件。

    Args:
        value: 构造 Path 之前的路径原文。
    Returns:
        未改写的规范路径原文。
    Raises:
        ValueError: Unicode、绝对性或组件不合法。
    """
    if type(value) is not str or unicodedata.normalize("NFC", value) != value or not value.startswith("/"):
        raise ValueError(_Q_CODEC_INVALID)
    try:
        value.encode("utf-8", errors="strict")
    except UnicodeError:
        raise ValueError(_Q_CODEC_INVALID) from None
    if any(unicodedata.category(char) == "Cc" for char in value):
        raise ValueError(_Q_CODEC_INVALID)
    if value != "/" and any(part in ("", ".", "..") for part in value[1:].split("/")):
        raise ValueError(_Q_CODEC_INVALID)
    return value


def _q_path(value: Path) -> str:
    """核对 Path 参数可观察到的规范绝对文本。

    Args:
        value: typed 路径。
    Returns:
        原路径的规范文本。
    Raises:
        ValueError: 类型或路径不合法。
    """
    if not isinstance(value, Path):
        raise ValueError(_Q_CODEC_INVALID)
    return _q_path_text(str(value))


def _q_record(entries: tuple[tuple[str, CanonicalValue], ...]) -> CanonicalRecord:
    """对本 owner 的显式字段建立规范对象。

    Args:
        entries: 本地具名字段。
    Returns:
        UTF-8 排序的不可变对象。
    Raises:
        ValueError: 键或值节点不合法。
    """
    return CanonicalRecord(tuple(sorted(entries, key=lambda entry: entry[0].encode("utf-8"))))


def _q_json(value: CanonicalRecord) -> bytes:
    """按当前 AST 推导编码余量，不添加总载荷协议上限。

    Args:
        value: 需要规范编码的对象。
    Returns:
        唯一规范字节。
    Raises:
        ValueError: 节点本身非法。
    """
    pending: list[CanonicalValue] = [value]
    size = 0
    while pending:
        node = pending.pop()
        if node is None:
            size += 4
        elif type(node) is bool:
            size += 5
        elif type(node) is str:
            size += 2 + 6 * len(node.encode("utf-8", errors="strict"))
        elif type(node) is CanonicalInteger:
            size += len(node.lexeme)
        elif type(node) is CanonicalArray:
            size += 2 + max(0, len(node.items) - 1)
            pending.extend(node.items)
        elif type(node) is CanonicalRecord:
            size += 2 + max(0, len(node.entries) - 1) + len(node.entries)
            for key, child in node.entries:
                pending.extend((key, child))
        else:
            raise ValueError(_Q_CODEC_INVALID)
    return encode_canonical_json(value, max_bytes=size)


def _q_fields(value: CanonicalValue, keys: tuple[str, ...]) -> dict[str, CanonicalValue]:
    """要求严格类型化对象的精确键集。

    Args:
        value: 解析对象。
        keys: 冻结完整键集。
    Returns:
        完整类型化字段。
    Raises:
        ValueError: 类型或键集不合法。
    """
    return dict(require_record_keys(value, tuple(sorted(keys))).entries)


def _q_string(value: CanonicalValue) -> str:
    """要求精确文本节点。

    Args:
        value: 原节点。
    Returns:
        原文本。
    Raises:
        ValueError: 节点类型不合法。
    """
    if type(value) is not str:
        raise ValueError(_Q_CODEC_INVALID)
    return value


def _q_array(value: CanonicalValue) -> tuple[CanonicalValue, ...]:
    """要求精确数组节点。

    Args:
        value: 原节点。
    Returns:
        原数组子项。
    Raises:
        ValueError: 节点类型不合法。
    """
    if type(value) is not CanonicalArray:
        raise ValueError(_Q_CODEC_INVALID)
    return value.items


def _q_snapshot_node(snapshot: OfficialLauncherRegistrySnapshotV1) -> CanonicalRecord:
    """只通过中立公开 encoder 获得完整 snapshot 的规范 AST。

    Args:
        snapshot: 完整中立 snapshot。
    Returns:
        原规范 snapshot 的 AST。
    Raises:
        ValueError: 中立 snapshot 不合法。
    """
    try:
        raw = encode_official_launcher_registry_snapshot_v1(snapshot)
    except OfficialLauncherEvidenceError:
        raise ValueError(_Q_CODEC_INVALID) from None
    value = parse_canonical_json(raw, max_bytes=len(raw))
    if type(value) is not CanonicalRecord:
        raise ValueError(_Q_CODEC_INVALID)
    return value


def _q_inventory(snapshot: OfficialLauncherRegistrySnapshotV1) -> tuple[int, str, int, int | None]:
    """从唯一中立 wire 的观察行计算 Host 自有完整 inventory 帧。

    Args:
        snapshot: 已由中立公开 API 表达的完整证据。
    Returns:
        行数、sample root、FD 数量和首个 FD 的排序索引。
    Raises:
        ValueError: 观察重复、总数超界或中立证据不合法。
    """
    snapshot_node = _q_snapshot_node(snapshot)
    snapshot_fields = dict(snapshot_node.entries)
    rows: list[tuple[bytes, bool]] = []
    for member_node in _q_array(snapshot_fields["members"]):
        if type(member_node) is not CanonicalRecord:
            raise ValueError(_Q_CODEC_INVALID)
        member_fields = dict(member_node.entries)
        for row in _q_array(member_fields["observations"]):
            if type(row) is not CanonicalRecord:
                raise ValueError(_Q_CODEC_INVALID)
            row_fields = dict(row.entries)
            rows.append((_q_json(row), row_fields["kind"] == "HOST_STORE_FD"))
    rows.sort(key=lambda entry: entry[0])
    if len(rows) > _Q_SAMPLE_MAX or any(one[0] == two[0] for one, two in zip(rows, rows[1:])):
        raise ValueError(_Q_CODEC_INVALID)
    digest = hashlib.sha256(_Q_SAMPLE_DOMAIN + b"\0" + _U32BE.pack(len(rows)))
    first_writer: int | None = None
    writer_count = 0
    for index, (raw, writer) in enumerate(rows):
        digest.update(_U32BE.pack(len(raw)))
        digest.update(raw)
        if writer:
            writer_count += 1
            if first_writer is None:
                first_writer = index
    return len(rows), digest.hexdigest(), writer_count, first_writer


def _q_decode_hex(value: CanonicalValue, length: int) -> bytes:
    """解码精确长度的小写十六进制身份。

    Args:
        value: 原文本节点。
        length: 原始 bytes 的固定长度。
    Returns:
        完整 bytes。
    Raises:
        ValueError: 字母表、大小写或长度不符。
    """
    text = _q_string(value)
    if len(text) != length * 2 or any(char not in "0123456789abcdef" for char in text):
        raise ValueError(_Q_CODEC_INVALID)
    return bytes.fromhex(text)


def _q_decode_snapshot(value: CanonicalValue) -> OfficialLauncherRegistrySnapshotV1:
    """只通过中立公开 decoder 恢复完整 nested snapshot。

    Args:
        value: nested snapshot 的原 AST。
    Returns:
        完整中立 DTO。
    Raises:
        ValueError: 对象或中立证据非法。
    """
    if type(value) is not CanonicalRecord:
        raise ValueError(_Q_CODEC_INVALID)
    try:
        return decode_official_launcher_registry_snapshot_v1(_q_json(value))
    except OfficialLauncherEvidenceError:
        raise ValueError(_Q_CODEC_INVALID) from None


_Q_REQUEST_KEYS = ('admission_block_epoch', 'canonical_request_sha256', 'database_identity_sha256', 'db_path', 'expires_at_utc_us', 'expires_monotonic_ns', 'f0_core_accepted_implementation_sha256', 'f0_deployment_accepted_implementation_sha256', 'f0_deployment_install_receipt_sha256', 'issued_at_utc_us', 'issued_monotonic_ns', 'nonce', 'official_launcher_registry', 'os_family', 'outer_attempt_id', 'p0_accepted_implementation_sha256', 'parent_identity_sha256', 'parent_path', 'sample_interval_ns', 'schema_name', 'schema_version', 'workspace_identity_sha256', 'workspace_root')


def _q_request_body(value: HostStoreLegacyWriterQuiescenceRequestV1) -> CanonicalRecord:
    """验证 request 的完整语义并构造自排除摘要节点。

    Args:
        value: 对应完整 DTO。
    Returns:
        经验证的 body。
    Raises:
        ValueError: 类型、字段或本地关系不合法。
    """
    if type(value) is not HostStoreLegacyWriterQuiescenceRequestV1:
        raise ValueError(_Q_CODEC_INVALID)
    body = _q_record((
        ('schema_name', _q_literal(value.schema_name, 'HOST_STORE_LEGACY_WRITER_QUIESCENCE_REQUEST_V1')),
        ('schema_version', _q_int(value.schema_version, minimum=1, maximum=1)),
        ('outer_attempt_id', _q_hex_bytes(value.outer_attempt_id, 16)),
        ('os_family', _q_os(value.os_family)),
        ('workspace_root', _q_path(value.workspace_root)),
        ('workspace_identity_sha256', _q_hash(value.workspace_identity_sha256)),
        ('db_path', _q_path(value.db_path)),
        ('database_identity_sha256', _q_hash(value.database_identity_sha256)),
        ('parent_path', _q_path(value.parent_path)),
        ('parent_identity_sha256', _q_hash(value.parent_identity_sha256)),
        ('p0_accepted_implementation_sha256', _q_hash(value.p0_accepted_implementation_sha256)),
        ('f0_core_accepted_implementation_sha256', _q_hash(value.f0_core_accepted_implementation_sha256)),
        ('f0_deployment_accepted_implementation_sha256', _q_hash(value.f0_deployment_accepted_implementation_sha256)),
        ('f0_deployment_install_receipt_sha256', _q_hash(value.f0_deployment_install_receipt_sha256)),
        ('admission_block_epoch', _q_int(value.admission_block_epoch, maximum=_INT64_MAX)),
        ('official_launcher_registry', _q_snapshot_node(value.official_launcher_registry)),
        ('nonce', _q_hex_bytes(value.nonce, 32)),
        ('issued_at_utc_us', _q_int(value.issued_at_utc_us, maximum=_INT64_MAX)),
        ('expires_at_utc_us', _q_int(value.expires_at_utc_us, maximum=_INT64_MAX)),
        ('issued_monotonic_ns', _q_int(value.issued_monotonic_ns, maximum=_INT64_MAX)),
        ('expires_monotonic_ns', _q_int(value.expires_monotonic_ns, maximum=_INT64_MAX)),
        ('sample_interval_ns', _q_int(value.sample_interval_ns, minimum=500000000, maximum=500000000)),
    ))
    if (
        value.os_family != value.official_launcher_registry.os_family
        or not 1 <= value.expires_monotonic_ns - value.issued_monotonic_ns <= _Q_TTL_MAX_NS
        or value.expires_at_utc_us <= value.issued_at_utc_us
    ):
        raise ValueError(_Q_CODEC_INVALID)
    return body


_Q_BEGIN_KEYS = ('admission_block_epoch', 'begin_sha256', 'canonical_request_sha256', 'monotonic_epoch_identity_sha256', 'now0_monotonic_ns', 'schema_name', 'schema_version', 'wait_target_monotonic_ns')


def _q_begin_body(value: HostStoreLegacyWriterQuiescenceBeginV1) -> CanonicalRecord:
    """验证 begin 的完整语义并构造自排除摘要节点。

    Args:
        value: 对应完整 DTO。
    Returns:
        经验证的 body。
    Raises:
        ValueError: 类型、字段或本地关系不合法。
    """
    if type(value) is not HostStoreLegacyWriterQuiescenceBeginV1:
        raise ValueError(_Q_CODEC_INVALID)
    body = _q_record((
        ('schema_name', _q_literal(value.schema_name, 'HOST_STORE_LEGACY_WRITER_QUIESCENCE_BEGIN_V1')),
        ('schema_version', _q_int(value.schema_version, minimum=1, maximum=1)),
        ('canonical_request_sha256', _q_hash(value.canonical_request_sha256)),
        ('admission_block_epoch', _q_int(value.admission_block_epoch, maximum=_INT64_MAX)),
        ('monotonic_epoch_identity_sha256', _q_hash(value.monotonic_epoch_identity_sha256)),
        ('now0_monotonic_ns', _q_int(value.now0_monotonic_ns, maximum=_INT64_MAX)),
        ('wait_target_monotonic_ns', _q_int(value.wait_target_monotonic_ns, maximum=_INT64_MAX)),
    ))
    if value.now0_monotonic_ns + _Q_SAMPLE_INTERVAL_NS != value.wait_target_monotonic_ns:
        raise ValueError(_Q_CODEC_INVALID)
    return body


_Q_SAMPLE1_KEYS = ('admission_block_epoch', 'begin_sha256', 'canonical_request_sha256', 'continuation_sha256', 'monotonic_epoch_identity_sha256', 'now0_monotonic_ns', 'official_launcher_registry', 'sample1_monotonic_ns', 'sample1_root_sha256', 'sample1_row_count', 'sample1_snapshot_file_sha256', 'sample1_utc_us', 'sample1_writer_count', 'schema_name', 'schema_version', 'wait_target_monotonic_ns')


def _q_sample1_body(value: HostStoreLegacyWriterQuiescenceSample1ContinuationV1) -> CanonicalRecord:
    """验证 sample1 的完整语义并构造自排除摘要节点。

    Args:
        value: 对应完整 DTO。
    Returns:
        经验证的 body。
    Raises:
        ValueError: 类型、字段或本地关系不合法。
    """
    if type(value) is not HostStoreLegacyWriterQuiescenceSample1ContinuationV1:
        raise ValueError(_Q_CODEC_INVALID)
    body = _q_record((
        ('schema_name', _q_literal(value.schema_name, 'HOST_STORE_LEGACY_WRITER_QUIESCENCE_SAMPLE1_CONTINUATION_V1')),
        ('schema_version', _q_int(value.schema_version, minimum=1, maximum=1)),
        ('canonical_request_sha256', _q_hash(value.canonical_request_sha256)),
        ('admission_block_epoch', _q_int(value.admission_block_epoch, maximum=_INT64_MAX)),
        ('monotonic_epoch_identity_sha256', _q_hash(value.monotonic_epoch_identity_sha256)),
        ('begin_sha256', _q_hash(value.begin_sha256)),
        ('now0_monotonic_ns', _q_int(value.now0_monotonic_ns, maximum=_INT64_MAX)),
        ('wait_target_monotonic_ns', _q_int(value.wait_target_monotonic_ns, maximum=_INT64_MAX)),
        ('sample1_monotonic_ns', _q_int(value.sample1_monotonic_ns, maximum=_INT64_MAX)),
        ('sample1_utc_us', _q_int(value.sample1_utc_us, maximum=_INT64_MAX)),
        ('official_launcher_registry', _q_snapshot_node(value.official_launcher_registry)),
        ('sample1_snapshot_file_sha256', _q_hash(value.sample1_snapshot_file_sha256)),
        ('sample1_row_count', _q_int(value.sample1_row_count, maximum=_Q_SAMPLE_MAX)),
        ('sample1_root_sha256', _q_hash(value.sample1_root_sha256)),
        ('sample1_writer_count', _q_int(value.sample1_writer_count, minimum=0, maximum=0)),
    ))
    begin = HostStoreLegacyWriterQuiescenceBeginV1(
        schema_name="HOST_STORE_LEGACY_WRITER_QUIESCENCE_BEGIN_V1", schema_version=1,
        canonical_request_sha256=value.canonical_request_sha256, admission_block_epoch=value.admission_block_epoch,
        monotonic_epoch_identity_sha256=value.monotonic_epoch_identity_sha256, now0_monotonic_ns=value.now0_monotonic_ns,
        wait_target_monotonic_ns=value.wait_target_monotonic_ns, begin_sha256=value.begin_sha256,
    )
    _q_validate(begin)
    if value.sample1_monotonic_ns < value.now0_monotonic_ns:
        raise ValueError(_Q_CODEC_INVALID)
    _q_validate_sample_inventory(
        value.official_launcher_registry, value.sample1_snapshot_file_sha256,
        value.sample1_row_count, value.sample1_root_sha256,
    )
    return body


_Q_SAMPLE2_KEYS = ('admission_block_epoch', 'canonical_request_sha256', 'continuation_sha256', 'monotonic_epoch_identity_sha256', 'official_launcher_registry', 'sample1_continuation_sha256', 'sample2_monotonic_ns', 'sample2_root_sha256', 'sample2_row_count', 'sample2_snapshot_file_sha256', 'sample2_utc_us', 'sample2_writer_count', 'schema_name', 'schema_version', 'wait_return_monotonic_ns', 'wait_target_monotonic_ns')


def _q_sample2_body(value: HostStoreLegacyWriterQuiescenceSample2ContinuationV1) -> CanonicalRecord:
    """验证 sample2 的完整语义并构造自排除摘要节点。

    Args:
        value: 对应完整 DTO。
    Returns:
        经验证的 body。
    Raises:
        ValueError: 类型、字段或本地关系不合法。
    """
    if type(value) is not HostStoreLegacyWriterQuiescenceSample2ContinuationV1:
        raise ValueError(_Q_CODEC_INVALID)
    body = _q_record((
        ('schema_name', _q_literal(value.schema_name, 'HOST_STORE_LEGACY_WRITER_QUIESCENCE_SAMPLE2_CONTINUATION_V1')),
        ('schema_version', _q_int(value.schema_version, minimum=1, maximum=1)),
        ('canonical_request_sha256', _q_hash(value.canonical_request_sha256)),
        ('admission_block_epoch', _q_int(value.admission_block_epoch, maximum=_INT64_MAX)),
        ('monotonic_epoch_identity_sha256', _q_hash(value.monotonic_epoch_identity_sha256)),
        ('sample1_continuation_sha256', _q_hash(value.sample1_continuation_sha256)),
        ('wait_target_monotonic_ns', _q_int(value.wait_target_monotonic_ns, maximum=_INT64_MAX)),
        ('wait_return_monotonic_ns', _q_int(value.wait_return_monotonic_ns, maximum=_INT64_MAX)),
        ('sample2_monotonic_ns', _q_int(value.sample2_monotonic_ns, maximum=_INT64_MAX)),
        ('sample2_utc_us', _q_int(value.sample2_utc_us, maximum=_INT64_MAX)),
        ('official_launcher_registry', _q_snapshot_node(value.official_launcher_registry)),
        ('sample2_snapshot_file_sha256', _q_hash(value.sample2_snapshot_file_sha256)),
        ('sample2_row_count', _q_int(value.sample2_row_count, maximum=_Q_SAMPLE_MAX)),
        ('sample2_root_sha256', _q_hash(value.sample2_root_sha256)),
        ('sample2_writer_count', _q_int(value.sample2_writer_count, minimum=0, maximum=0)),
    ))
    if value.wait_return_monotonic_ns < value.wait_target_monotonic_ns or value.sample2_monotonic_ns < value.wait_return_monotonic_ns:
        raise ValueError(_Q_CODEC_INVALID)
    _q_validate_sample_inventory(
        value.official_launcher_registry, value.sample2_snapshot_file_sha256,
        value.sample2_row_count, value.sample2_root_sha256,
    )
    return body


_Q_READBACK_KEYS = ('admission_block_epoch', 'canonical_request_sha256', 'official_launcher_count', 'official_launcher_discovery_source_sha256', 'official_launcher_registry_schema_name', 'official_launcher_registry_schema_version', 'official_launcher_root_sha256', 'os_family', 'record_sha256', 'sample1_monotonic_ns', 'sample1_root_sha256', 'sample1_row_count', 'sample1_utc_us', 'sample2_monotonic_ns', 'sample2_root_sha256', 'sample2_row_count', 'sample2_utc_us', 'schema_name', 'schema_version', 'writer_count')


def _q_readback_body(value: HostStoreLegacyWriterQuiescenceV1) -> CanonicalRecord:
    """验证 readback 的完整语义并构造自排除摘要节点。

    Args:
        value: 对应完整 DTO。
    Returns:
        经验证的 body。
    Raises:
        ValueError: 类型、字段或本地关系不合法。
    """
    if type(value) is not HostStoreLegacyWriterQuiescenceV1:
        raise ValueError(_Q_CODEC_INVALID)
    body = _q_record((
        ('schema_name', _q_literal(value.schema_name, 'HOST_STORE_LEGACY_WRITER_QUIESCENCE_V1')),
        ('schema_version', _q_int(value.schema_version, minimum=1, maximum=1)),
        ('canonical_request_sha256', _q_hash(value.canonical_request_sha256)),
        ('os_family', _q_os(value.os_family)),
        ('official_launcher_registry_schema_name', _q_literal(value.official_launcher_registry_schema_name, 'OFFICIAL_LAUNCHER_REGISTRY_SNAPSHOT_V1')),
        ('official_launcher_registry_schema_version', _q_int(value.official_launcher_registry_schema_version, minimum=1, maximum=1)),
        ('official_launcher_discovery_source_sha256', _q_hash(value.official_launcher_discovery_source_sha256)),
        ('official_launcher_count', _q_int(value.official_launcher_count, maximum=4096)),
        ('official_launcher_root_sha256', _q_hash(value.official_launcher_root_sha256)),
        ('sample1_utc_us', _q_int(value.sample1_utc_us, maximum=_INT64_MAX)),
        ('sample1_monotonic_ns', _q_int(value.sample1_monotonic_ns, maximum=_INT64_MAX)),
        ('sample1_row_count', _q_int(value.sample1_row_count, maximum=_Q_SAMPLE_MAX)),
        ('sample1_root_sha256', _q_hash(value.sample1_root_sha256)),
        ('sample2_utc_us', _q_int(value.sample2_utc_us, maximum=_INT64_MAX)),
        ('sample2_monotonic_ns', _q_int(value.sample2_monotonic_ns, maximum=_INT64_MAX)),
        ('sample2_row_count', _q_int(value.sample2_row_count, maximum=_Q_SAMPLE_MAX)),
        ('sample2_root_sha256', _q_hash(value.sample2_root_sha256)),
        ('admission_block_epoch', _q_int(value.admission_block_epoch, maximum=_INT64_MAX)),
        ('writer_count', _q_int(value.writer_count, minimum=0, maximum=0)),
    ))
    if (
        value.sample2_monotonic_ns < value.sample1_monotonic_ns or value.sample2_utc_us < value.sample1_utc_us
        or value.sample1_row_count != value.sample2_row_count or value.sample1_root_sha256 != value.sample2_root_sha256
    ):
        raise ValueError(_Q_CODEC_INVALID)
    return body


def _q_validate_sample_inventory(snapshot: OfficialLauncherRegistrySnapshotV1, file_hash: str, count: int, root: str) -> None:
    """核对 continuation 携带的完整 snapshot、文件摘要与零 writer inventory。

    Args:
        snapshot: 完整中立证据。
        file_hash: snapshot 文件摘要。
        count: Host sample 行数。
        root: Host sample 内容根。
    Returns:
        无。
    Raises:
        ValueError: 派生字段不符或存在 writer。
    """
    raw = _q_json(_q_snapshot_node(snapshot))
    actual_count, actual_root, writers, _ = _q_inventory(snapshot)
    if hashlib.sha256(raw).hexdigest() != file_hash or count != actual_count or root != actual_root or writers:
        raise ValueError(_Q_CODEC_INVALID)


def _q_body(value: _QuiescenceRecord) -> CanonicalRecord:
    """选择确切 DTO 的唯一本地语义投影。

    Args:
        value: 五种冻结 DTO 之一。
    Returns:
        自排除 body。
    Raises:
        ValueError: 非冻结类型或语义不合法。
    """
    if type(value) is HostStoreLegacyWriterQuiescenceRequestV1:
        return _q_request_body(value)
    if type(value) is HostStoreLegacyWriterQuiescenceBeginV1:
        return _q_begin_body(value)
    if type(value) is HostStoreLegacyWriterQuiescenceSample1ContinuationV1:
        return _q_sample1_body(value)
    if type(value) is HostStoreLegacyWriterQuiescenceSample2ContinuationV1:
        return _q_sample2_body(value)
    if type(value) is HostStoreLegacyWriterQuiescenceV1:
        return _q_readback_body(value)
    raise ValueError(_Q_CODEC_INVALID)


def _q_self_hash(value: _QuiescenceRecord) -> tuple[str, str]:
    """读取确切 DTO 的自排除摘要字段名及值。

    Args:
        value: 冻结 DTO。
    Returns:
        摘要字段名和原值。
    Raises:
        ValueError: 非冻结类型。
    """
    if type(value) is HostStoreLegacyWriterQuiescenceRequestV1:
        return 'canonical_request_sha256', _q_hash(value.canonical_request_sha256)
    if type(value) is HostStoreLegacyWriterQuiescenceBeginV1:
        return 'begin_sha256', _q_hash(value.begin_sha256)
    if type(value) is HostStoreLegacyWriterQuiescenceSample1ContinuationV1:
        return 'continuation_sha256', _q_hash(value.continuation_sha256)
    if type(value) is HostStoreLegacyWriterQuiescenceSample2ContinuationV1:
        return 'continuation_sha256', _q_hash(value.continuation_sha256)
    if type(value) is HostStoreLegacyWriterQuiescenceV1:
        return 'record_sha256', _q_hash(value.record_sha256)
    raise ValueError(_Q_CODEC_INVALID)


def _q_validate(value: _QuiescenceRecord) -> CanonicalRecord:
    """复核本地语义与自排除摘要。

    Args:
        value: 完整 DTO。
    Returns:
        已验证 body。
    Raises:
        ValueError: 本地语义或摘要不一致。
    """
    body = _q_body(value)
    _, digest = _q_self_hash(value)
    if hashlib.sha256(_q_json(body)).hexdigest() != digest:
        raise ValueError(_Q_CODEC_INVALID)
    return body


def _q_finish(value: _QuiescenceRecordT) -> _QuiescenceRecordT:
    """由本 owner 的语义构造步骤最后计算摘要并重新校验。

    Args:
        value: 本地明确字段构造的暂存 DTO，摘要尚未计算。
    Returns:
        完整已核验的同类型 DTO。
    Raises:
        ValueError: 本地字段或语义不合法。
    """
    body = _q_body(value)
    name, _ = _q_self_hash(value)
    completed = replace(value, **{name: hashlib.sha256(_q_json(body)).hexdigest()})
    _q_validate(completed)
    return completed


def _q_encode(value: _QuiescenceRecord) -> bytes:
    """完整重验后编码唯一规范字节。

    Args:
        value: 原完整 DTO。
    Returns:
        规范 UTF-8。
    Raises:
        ValueError: DTO 不合法。
    """
    body = _q_validate(value)
    name, digest = _q_self_hash(value)
    return _q_json(_q_record((*body.entries, (name, digest))))


def _q_parse(payload: bytes, keys: tuple[str, ...]) -> dict[str, CanonicalValue]:
    """严格读取原始字节和精确键集。

    Args:
        payload: 完整原始 bytes。
        keys: 固定完整键集。
    Returns:
        原字段节点。
    Raises:
        ValueError: 编码、语法或键集不合法。
    """
    if type(payload) is not bytes:
        raise ValueError(_Q_CODEC_INVALID)
    return _q_fields(parse_canonical_json(payload, max_bytes=max(1, len(payload))), keys)


def encode_host_store_legacy_writer_quiescence_request_v1(request: HostStoreLegacyWriterQuiescenceRequestV1) -> bytes:
    """编码完整 request 证据。

    Args:
        request: 原 DTO。
    Returns:
        唯一规范字节。
    Raises:
        ValueError: 本地语义或摘要不合法。
    """
    return _q_encode(request)


def decode_host_store_legacy_writer_quiescence_request_v1(payload: bytes) -> HostStoreLegacyWriterQuiescenceRequestV1:
    """从完整原字节恢复 request 并独立重算摘要。

    Args:
        payload: 原始规范字节。
    Returns:
        通过本地完整验证的 DTO。
    Raises:
        ValueError: 类型、编码、语义或摘要不合法。
    """
    values = _q_parse(payload, _Q_REQUEST_KEYS)
    require_bounded_integer(values['sample_interval_ns'], minimum=500000000, maximum=500000000)
    _q_literal(_q_string(values['schema_name']), 'HOST_STORE_LEGACY_WRITER_QUIESCENCE_REQUEST_V1')
    require_bounded_integer(values['schema_version'], minimum=1, maximum=1)
    value = HostStoreLegacyWriterQuiescenceRequestV1(
        schema_name='HOST_STORE_LEGACY_WRITER_QUIESCENCE_REQUEST_V1',
        schema_version=1,
        outer_attempt_id=_q_decode_hex(values['outer_attempt_id'], 16),
        os_family=_q_os(_q_string(values['os_family'])),
        workspace_root=Path(_q_path_text(_q_string(values['workspace_root']))),
        workspace_identity_sha256=_q_hash(_q_string(values['workspace_identity_sha256'])),
        db_path=Path(_q_path_text(_q_string(values['db_path']))),
        database_identity_sha256=_q_hash(_q_string(values['database_identity_sha256'])),
        parent_path=Path(_q_path_text(_q_string(values['parent_path']))),
        parent_identity_sha256=_q_hash(_q_string(values['parent_identity_sha256'])),
        p0_accepted_implementation_sha256=_q_hash(_q_string(values['p0_accepted_implementation_sha256'])),
        f0_core_accepted_implementation_sha256=_q_hash(_q_string(values['f0_core_accepted_implementation_sha256'])),
        f0_deployment_accepted_implementation_sha256=_q_hash(_q_string(values['f0_deployment_accepted_implementation_sha256'])),
        f0_deployment_install_receipt_sha256=_q_hash(_q_string(values['f0_deployment_install_receipt_sha256'])),
        admission_block_epoch=require_bounded_integer(values['admission_block_epoch'], minimum=0, maximum=_INT64_MAX),
        official_launcher_registry=_q_decode_snapshot(values['official_launcher_registry']),
        nonce=_q_decode_hex(values['nonce'], 32),
        issued_at_utc_us=require_bounded_integer(values['issued_at_utc_us'], minimum=0, maximum=_INT64_MAX),
        expires_at_utc_us=require_bounded_integer(values['expires_at_utc_us'], minimum=0, maximum=_INT64_MAX),
        issued_monotonic_ns=require_bounded_integer(values['issued_monotonic_ns'], minimum=0, maximum=_INT64_MAX),
        expires_monotonic_ns=require_bounded_integer(values['expires_monotonic_ns'], minimum=0, maximum=_INT64_MAX),
        sample_interval_ns=500000000,
        canonical_request_sha256=_q_hash(_q_string(values['canonical_request_sha256'])),
    )
    if _q_encode(value) != payload:
        raise ValueError(_Q_CODEC_INVALID)
    return value


def encode_host_store_legacy_writer_quiescence_begin_v1(begin: HostStoreLegacyWriterQuiescenceBeginV1) -> bytes:
    """编码完整 begin 证据。

    Args:
        begin: 原 DTO。
    Returns:
        唯一规范字节。
    Raises:
        ValueError: 本地语义或摘要不合法。
    """
    return _q_encode(begin)


def decode_host_store_legacy_writer_quiescence_begin_v1(payload: bytes) -> HostStoreLegacyWriterQuiescenceBeginV1:
    """从完整原字节恢复 begin 并独立重算摘要。

    Args:
        payload: 原始规范字节。
    Returns:
        通过本地完整验证的 DTO。
    Raises:
        ValueError: 类型、编码、语义或摘要不合法。
    """
    values = _q_parse(payload, _Q_BEGIN_KEYS)
    _q_literal(_q_string(values['schema_name']), 'HOST_STORE_LEGACY_WRITER_QUIESCENCE_BEGIN_V1')
    require_bounded_integer(values['schema_version'], minimum=1, maximum=1)
    value = HostStoreLegacyWriterQuiescenceBeginV1(
        schema_name='HOST_STORE_LEGACY_WRITER_QUIESCENCE_BEGIN_V1',
        schema_version=1,
        canonical_request_sha256=_q_hash(_q_string(values['canonical_request_sha256'])),
        admission_block_epoch=require_bounded_integer(values['admission_block_epoch'], minimum=0, maximum=_INT64_MAX),
        monotonic_epoch_identity_sha256=_q_hash(_q_string(values['monotonic_epoch_identity_sha256'])),
        now0_monotonic_ns=require_bounded_integer(values['now0_monotonic_ns'], minimum=0, maximum=_INT64_MAX),
        wait_target_monotonic_ns=require_bounded_integer(values['wait_target_monotonic_ns'], minimum=0, maximum=_INT64_MAX),
        begin_sha256=_q_hash(_q_string(values['begin_sha256'])),
    )
    if _q_encode(value) != payload:
        raise ValueError(_Q_CODEC_INVALID)
    return value


def encode_host_store_legacy_writer_quiescence_sample1_continuation_v1(continuation: HostStoreLegacyWriterQuiescenceSample1ContinuationV1) -> bytes:
    """编码完整 sample1 证据。

    Args:
        continuation: 原 DTO。
    Returns:
        唯一规范字节。
    Raises:
        ValueError: 本地语义或摘要不合法。
    """
    return _q_encode(continuation)


def decode_host_store_legacy_writer_quiescence_sample1_continuation_v1(payload: bytes) -> HostStoreLegacyWriterQuiescenceSample1ContinuationV1:
    """从完整原字节恢复 sample1 并独立重算摘要。

    Args:
        payload: 原始规范字节。
    Returns:
        通过本地完整验证的 DTO。
    Raises:
        ValueError: 类型、编码、语义或摘要不合法。
    """
    values = _q_parse(payload, _Q_SAMPLE1_KEYS)
    require_bounded_integer(values['sample1_writer_count'], minimum=0, maximum=0)
    _q_literal(_q_string(values['schema_name']), 'HOST_STORE_LEGACY_WRITER_QUIESCENCE_SAMPLE1_CONTINUATION_V1')
    require_bounded_integer(values['schema_version'], minimum=1, maximum=1)
    value = HostStoreLegacyWriterQuiescenceSample1ContinuationV1(
        schema_name='HOST_STORE_LEGACY_WRITER_QUIESCENCE_SAMPLE1_CONTINUATION_V1',
        schema_version=1,
        canonical_request_sha256=_q_hash(_q_string(values['canonical_request_sha256'])),
        admission_block_epoch=require_bounded_integer(values['admission_block_epoch'], minimum=0, maximum=_INT64_MAX),
        monotonic_epoch_identity_sha256=_q_hash(_q_string(values['monotonic_epoch_identity_sha256'])),
        begin_sha256=_q_hash(_q_string(values['begin_sha256'])),
        now0_monotonic_ns=require_bounded_integer(values['now0_monotonic_ns'], minimum=0, maximum=_INT64_MAX),
        wait_target_monotonic_ns=require_bounded_integer(values['wait_target_monotonic_ns'], minimum=0, maximum=_INT64_MAX),
        sample1_monotonic_ns=require_bounded_integer(values['sample1_monotonic_ns'], minimum=0, maximum=_INT64_MAX),
        sample1_utc_us=require_bounded_integer(values['sample1_utc_us'], minimum=0, maximum=_INT64_MAX),
        official_launcher_registry=_q_decode_snapshot(values['official_launcher_registry']),
        sample1_snapshot_file_sha256=_q_hash(_q_string(values['sample1_snapshot_file_sha256'])),
        sample1_row_count=require_bounded_integer(values['sample1_row_count'], minimum=0, maximum=_Q_SAMPLE_MAX),
        sample1_root_sha256=_q_hash(_q_string(values['sample1_root_sha256'])),
        sample1_writer_count=0,
        continuation_sha256=_q_hash(_q_string(values['continuation_sha256'])),
    )
    if _q_encode(value) != payload:
        raise ValueError(_Q_CODEC_INVALID)
    return value


def encode_host_store_legacy_writer_quiescence_sample2_continuation_v1(continuation: HostStoreLegacyWriterQuiescenceSample2ContinuationV1) -> bytes:
    """编码完整 sample2 证据。

    Args:
        continuation: 原 DTO。
    Returns:
        唯一规范字节。
    Raises:
        ValueError: 本地语义或摘要不合法。
    """
    return _q_encode(continuation)


def decode_host_store_legacy_writer_quiescence_sample2_continuation_v1(payload: bytes) -> HostStoreLegacyWriterQuiescenceSample2ContinuationV1:
    """从完整原字节恢复 sample2 并独立重算摘要。

    Args:
        payload: 原始规范字节。
    Returns:
        通过本地完整验证的 DTO。
    Raises:
        ValueError: 类型、编码、语义或摘要不合法。
    """
    values = _q_parse(payload, _Q_SAMPLE2_KEYS)
    require_bounded_integer(values['sample2_writer_count'], minimum=0, maximum=0)
    _q_literal(_q_string(values['schema_name']), 'HOST_STORE_LEGACY_WRITER_QUIESCENCE_SAMPLE2_CONTINUATION_V1')
    require_bounded_integer(values['schema_version'], minimum=1, maximum=1)
    value = HostStoreLegacyWriterQuiescenceSample2ContinuationV1(
        schema_name='HOST_STORE_LEGACY_WRITER_QUIESCENCE_SAMPLE2_CONTINUATION_V1',
        schema_version=1,
        canonical_request_sha256=_q_hash(_q_string(values['canonical_request_sha256'])),
        admission_block_epoch=require_bounded_integer(values['admission_block_epoch'], minimum=0, maximum=_INT64_MAX),
        monotonic_epoch_identity_sha256=_q_hash(_q_string(values['monotonic_epoch_identity_sha256'])),
        sample1_continuation_sha256=_q_hash(_q_string(values['sample1_continuation_sha256'])),
        wait_target_monotonic_ns=require_bounded_integer(values['wait_target_monotonic_ns'], minimum=0, maximum=_INT64_MAX),
        wait_return_monotonic_ns=require_bounded_integer(values['wait_return_monotonic_ns'], minimum=0, maximum=_INT64_MAX),
        sample2_monotonic_ns=require_bounded_integer(values['sample2_monotonic_ns'], minimum=0, maximum=_INT64_MAX),
        sample2_utc_us=require_bounded_integer(values['sample2_utc_us'], minimum=0, maximum=_INT64_MAX),
        official_launcher_registry=_q_decode_snapshot(values['official_launcher_registry']),
        sample2_snapshot_file_sha256=_q_hash(_q_string(values['sample2_snapshot_file_sha256'])),
        sample2_row_count=require_bounded_integer(values['sample2_row_count'], minimum=0, maximum=_Q_SAMPLE_MAX),
        sample2_root_sha256=_q_hash(_q_string(values['sample2_root_sha256'])),
        sample2_writer_count=0,
        continuation_sha256=_q_hash(_q_string(values['continuation_sha256'])),
    )
    if _q_encode(value) != payload:
        raise ValueError(_Q_CODEC_INVALID)
    return value


def encode_host_store_legacy_writer_quiescence_v1(readback: HostStoreLegacyWriterQuiescenceV1) -> bytes:
    """编码完整 readback 证据。

    Args:
        readback: 原 DTO。
    Returns:
        唯一规范字节。
    Raises:
        ValueError: 本地语义或摘要不合法。
    """
    return _q_encode(readback)


def decode_host_store_legacy_writer_quiescence_v1(payload: bytes) -> HostStoreLegacyWriterQuiescenceV1:
    """从完整原字节恢复 readback 并独立重算摘要。

    Args:
        payload: 原始规范字节。
    Returns:
        通过本地完整验证的 DTO。
    Raises:
        ValueError: 类型、编码、语义或摘要不合法。
    """
    values = _q_parse(payload, _Q_READBACK_KEYS)
    require_bounded_integer(values['writer_count'], minimum=0, maximum=0)
    _q_literal(_q_string(values['schema_name']), 'HOST_STORE_LEGACY_WRITER_QUIESCENCE_V1')
    require_bounded_integer(values['schema_version'], minimum=1, maximum=1)
    _q_literal(_q_string(values['official_launcher_registry_schema_name']), 'OFFICIAL_LAUNCHER_REGISTRY_SNAPSHOT_V1')
    require_bounded_integer(values['official_launcher_registry_schema_version'], minimum=1, maximum=1)
    value = HostStoreLegacyWriterQuiescenceV1(
        schema_name='HOST_STORE_LEGACY_WRITER_QUIESCENCE_V1',
        schema_version=1,
        canonical_request_sha256=_q_hash(_q_string(values['canonical_request_sha256'])),
        os_family=_q_os(_q_string(values['os_family'])),
        official_launcher_registry_schema_name='OFFICIAL_LAUNCHER_REGISTRY_SNAPSHOT_V1',
        official_launcher_registry_schema_version=1,
        official_launcher_discovery_source_sha256=_q_hash(_q_string(values['official_launcher_discovery_source_sha256'])),
        official_launcher_count=require_bounded_integer(values['official_launcher_count'], minimum=0, maximum=4096),
        official_launcher_root_sha256=_q_hash(_q_string(values['official_launcher_root_sha256'])),
        sample1_utc_us=require_bounded_integer(values['sample1_utc_us'], minimum=0, maximum=_INT64_MAX),
        sample1_monotonic_ns=require_bounded_integer(values['sample1_monotonic_ns'], minimum=0, maximum=_INT64_MAX),
        sample1_row_count=require_bounded_integer(values['sample1_row_count'], minimum=0, maximum=_Q_SAMPLE_MAX),
        sample1_root_sha256=_q_hash(_q_string(values['sample1_root_sha256'])),
        sample2_utc_us=require_bounded_integer(values['sample2_utc_us'], minimum=0, maximum=_INT64_MAX),
        sample2_monotonic_ns=require_bounded_integer(values['sample2_monotonic_ns'], minimum=0, maximum=_INT64_MAX),
        sample2_row_count=require_bounded_integer(values['sample2_row_count'], minimum=0, maximum=_Q_SAMPLE_MAX),
        sample2_root_sha256=_q_hash(_q_string(values['sample2_root_sha256'])),
        admission_block_epoch=require_bounded_integer(values['admission_block_epoch'], minimum=0, maximum=_INT64_MAX),
        writer_count=0,
        record_sha256=_q_hash(_q_string(values['record_sha256'])),
    )
    if _q_encode(value) != payload:
        raise ValueError(_Q_CODEC_INVALID)
    return value


def build_host_store_legacy_writer_quiescence_request_v1(
    *, os_family: Literal["MACOS", "LINUX"], workspace_root: Path, workspace_identity_sha256: str,
    db_path: Path, database_identity_sha256: str, parent_path: Path, parent_identity_sha256: str,
    p0_accepted_implementation_sha256: str, f0_core_accepted_implementation_sha256: str,
    f0_deployment_accepted_implementation_sha256: str, f0_deployment_install_receipt_sha256: str,
    outer_attempt_id: bytes, admission_block_epoch: int, official_launcher_registry: OfficialLauncherRegistrySnapshotV1,
    nonce: bytes, issued_at_utc_us: int, expires_at_utc_us: int, issued_monotonic_ns: int, expires_monotonic_ns: int,
) -> HostStoreLegacyWriterQuiescenceRequestV1:
    """从显式语义输入构造唯一双样本请求并最后计算摘要。

    Args:
        os_family: 冻结操作系统字面。
        workspace_root: 合成或已绑定工作区的绝对路径。
        workspace_identity_sha256: 工作区身份摘要。
        db_path: HostStore 绝对路径。
        database_identity_sha256: 数据库身份摘要。
        parent_path: 父目录绝对路径。
        parent_identity_sha256: 父目录身份摘要。
        p0_accepted_implementation_sha256: P0 实现身份。
        f0_core_accepted_implementation_sha256: F0 core 实现身份。
        f0_deployment_accepted_implementation_sha256: deployment 实现身份。
        f0_deployment_install_receipt_sha256: 安装回执身份。
        outer_attempt_id: 唯一外层 attempt bytes16。
        admission_block_epoch: 当前准入屏障代。
        official_launcher_registry: 完整中立启动器快照。
        nonce: 精确 bytes32 的请求熵。
        issued_at_utc_us: 签发 UTC 微秒。
        expires_at_utc_us: UTC 有效期上界。
        issued_monotonic_ns: 签发单调纳秒。
        expires_monotonic_ns: 单调期限上界。
    Returns:
        通过完整校验并含自排除摘要的请求。
    Raises:
        ValueError: 类型、路径、时间、快照或身份不合法。
    """
    return _q_finish(HostStoreLegacyWriterQuiescenceRequestV1(
        schema_name="HOST_STORE_LEGACY_WRITER_QUIESCENCE_REQUEST_V1", schema_version=1,
        outer_attempt_id=outer_attempt_id, os_family=os_family, workspace_root=workspace_root,
        workspace_identity_sha256=workspace_identity_sha256, db_path=db_path,
        database_identity_sha256=database_identity_sha256, parent_path=parent_path,
        parent_identity_sha256=parent_identity_sha256, p0_accepted_implementation_sha256=p0_accepted_implementation_sha256,
        f0_core_accepted_implementation_sha256=f0_core_accepted_implementation_sha256,
        f0_deployment_accepted_implementation_sha256=f0_deployment_accepted_implementation_sha256,
        f0_deployment_install_receipt_sha256=f0_deployment_install_receipt_sha256,
        admission_block_epoch=admission_block_epoch, official_launcher_registry=official_launcher_registry,
        nonce=nonce, issued_at_utc_us=issued_at_utc_us, expires_at_utc_us=expires_at_utc_us,
        issued_monotonic_ns=issued_monotonic_ns, expires_monotonic_ns=expires_monotonic_ns,
        sample_interval_ns=500000000, canonical_request_sha256="0" * 64,
    ))


_QCheckpointPhase = Literal["INITIAL", "POST_PROVIDER1", "RESUME", "POST_WAIT", "POST_PROVIDER2"]
_QCheckpointDetails = tuple[
    _QuiescenceErrorDetail, _QuiescenceErrorDetail, _QuiescenceErrorDetail,
    _QuiescenceErrorDetail, _QuiescenceErrorDetail, _QuiescenceErrorDetail, _QuiescenceErrorDetail,
]
_Q_CHECK_DETAILS: dict[_QCheckpointPhase, _QCheckpointDetails] = {
    "INITIAL": (
        "CANCEL_BEFORE_START", "CANCELLATION_EXCEPTION_BEFORE_START", "MONOTONIC_EPOCH_IDENTITY_INVALID_INITIAL",
        "CLOCK_EXCEPTION_INITIAL", "CLOCK_NON_INTEGER_INITIAL", "CLOCK_NEGATIVE_INITIAL", "DEADLINE_BEFORE_START",
    ),
    "POST_PROVIDER1": (
        "CANCEL_DURING_PROVIDER1", "CANCELLATION_EXCEPTION_POST_PROVIDER1", "MONOTONIC_EPOCH_IDENTITY_DRIFT_POST_PROVIDER1",
        "CLOCK_EXCEPTION_POST_PROVIDER1", "CLOCK_NON_INTEGER_POST_PROVIDER1", "CLOCK_ROLLBACK_POST_PROVIDER1",
        "PROVIDER1_RETURN_AT_OR_AFTER_EXPIRY",
    ),
    "RESUME": (
        "CANCEL_BEFORE_RESUME_WAIT", "CANCELLATION_EXCEPTION_BEFORE_RESUME_WAIT", "MONOTONIC_EPOCH_IDENTITY_DRIFT_BEFORE_RESUME_WAIT",
        "CLOCK_EXCEPTION_RESUME", "CLOCK_NON_INTEGER_RESUME", "CLOCK_ROLLBACK_RESUME", "RESUME_AT_OR_AFTER_EXPIRY",
    ),
    "POST_WAIT": (
        "CANCEL_DURING_WAIT", "CANCELLATION_EXCEPTION_POST_WAIT", "MONOTONIC_EPOCH_IDENTITY_DRIFT_POST_WAIT",
        "CLOCK_EXCEPTION_POST_WAIT", "CLOCK_NON_INTEGER_POST_WAIT", "CLOCK_ROLLBACK_POST_WAIT", "WAIT_RETURN_AT_OR_AFTER_EXPIRY",
    ),
    "POST_PROVIDER2": (
        "CANCEL_DURING_PROVIDER2", "CANCELLATION_EXCEPTION_POST_PROVIDER2", "MONOTONIC_EPOCH_IDENTITY_DRIFT_POST_PROVIDER2",
        "CLOCK_EXCEPTION_POST_PROVIDER2", "CLOCK_NON_INTEGER_POST_PROVIDER2", "CLOCK_ROLLBACK_POST_PROVIDER2",
        "PROVIDER2_RETURN_AT_OR_AFTER_EXPIRY",
    ),
}


def _q_checkpoint(
    *, phase: _QCheckpointPhase, clock: HostStoreQuiescenceMonotonicClockV1,
    cancellation: HostStoreQuiescenceCancellationV1, expected_epoch: str | None, minimum: int, expires: int,
) -> tuple[str, int]:
    """唯一执行 cancel→epoch→fresh clock 的闭集短路顺序。

    Args:
        phase: 五个冻结检查点之一。
        clock: 显式单调时钟。
        cancellation: 同一显式取消令牌。
        expected_epoch: BEGIN 时的时钟代，初始检查时为 None。
        minimum: 当前时间必须达到的前驱下界。
        expires: 不包含的到期时间。
    Returns:
        已验证时钟代与本次唯一 fresh clock。
    Raises:
        HostStoreQuiescenceError: 当前最高优先级检查失败。
    """
    cancel, cancellation_exception, epoch_failure, clock_exception, clock_type, clock_rollback, deadline = _Q_CHECK_DETAILS[phase]
    try:
        if cancellation.raise_if_cancelled() is not None:
            raise RuntimeError("取消协议返回类型无效")
    except OfficialLauncherEvidenceError as error:
        if error.code is OfficialLauncherEvidenceErrorCodeV1.CANCELLED:
            raise _q_error("HOST_STORE_QUIESCENCE_CANCELLED", cancel) from None
        raise _q_error("HOST_STORE_QUIESCENCE_CANCELLATION_FAILED", cancellation_exception) from None
    except Exception:
        raise _q_error("HOST_STORE_QUIESCENCE_CANCELLATION_FAILED", cancellation_exception) from None
    try:
        epoch = clock.monotonic_epoch_identity_sha256()
    except Exception:
        raise _q_error("HOST_STORE_QUIESCENCE_MONOTONIC_EPOCH_INVALID", epoch_failure) from None
    if type(epoch) is not str or _HEX64.fullmatch(epoch) is None or expected_epoch is not None and epoch != expected_epoch:
        raise _q_error("HOST_STORE_QUIESCENCE_MONOTONIC_EPOCH_INVALID", epoch_failure)
    try:
        now = clock.now_monotonic_ns()
    except Exception:
        raise _q_error("HOST_STORE_QUIESCENCE_CLOCK_FAILED", clock_exception) from None
    if type(now) is not int:
        raise _q_error("HOST_STORE_QUIESCENCE_CLOCK_INVALID", clock_type)
    if now < 0 or now < minimum:
        raise _q_error("HOST_STORE_QUIESCENCE_CLOCK_INVALID", clock_rollback)
    if now >= expires:
        raise _q_error("HOST_STORE_QUIESCENCE_TIMEOUT", deadline)
    return epoch, now


def _q_begin_context(request: HostStoreLegacyWriterQuiescenceRequestV1, begin: HostStoreLegacyWriterQuiescenceBeginV1) -> None:
    """在调用外部边界前验证完整 BEGIN 与当前请求关系。

    Args:
        request: 已验证请求。
        begin: 原完整 BEGIN。
    Returns:
        无。
    Raises:
        HostStoreQuiescenceError: 请求绑定、hash 或目标关系不符。
    """
    if (
        type(begin) is not HostStoreLegacyWriterQuiescenceBeginV1
        or begin.canonical_request_sha256 != request.canonical_request_sha256
        or type(begin.admission_block_epoch) is not int or begin.admission_block_epoch != request.admission_block_epoch
    ):
        raise _q_error("HOST_STORE_QUIESCENCE_CONTINUATION_INVALID", "BEGIN_REQUEST_MISMATCH")
    if (
        type(begin.now0_monotonic_ns) is not int or type(begin.wait_target_monotonic_ns) is not int
        or not request.issued_monotonic_ns <= begin.now0_monotonic_ns < request.expires_monotonic_ns
        or begin.wait_target_monotonic_ns != begin.now0_monotonic_ns + _Q_SAMPLE_INTERVAL_NS
        or not begin.wait_target_monotonic_ns <= _INT64_MAX or begin.wait_target_monotonic_ns >= request.expires_monotonic_ns
    ):
        raise _q_error("HOST_STORE_QUIESCENCE_CONTINUATION_INVALID", "BEGIN_WAIT_TARGET_INVALID")
    try:
        _q_validate(begin)
    except ValueError:
        raise _q_error("HOST_STORE_QUIESCENCE_CONTINUATION_INVALID", "BEGIN_REQUEST_MISMATCH") from None


def _q_utc(request: HostStoreLegacyWriterQuiescenceRequestV1, now: int, *, ordinal: Literal[1, 2]) -> int:
    """以 request-relative 整数差推导 UTC，不读取环境时钟。

    Args:
        request: 已验证请求。
        now: 对应样本的单调纳秒。
        ordinal: 样本序号。
    Returns:
        精确整数 UTC 微秒。
    Raises:
        HostStoreQuiescenceError: 相对偏移为负或 UTC 溢出。
    """
    delta = now - request.issued_monotonic_ns
    if delta < 0:
        detail: _QuiescenceErrorDetail = "UTC_DERIVATION_NEGATIVE_SAMPLE1" if ordinal == 1 else "UTC_DERIVATION_NEGATIVE_SAMPLE2"
        raise _q_error("HOST_STORE_QUIESCENCE_CLOCK_INVALID", detail)
    utc = request.issued_at_utc_us + delta // 1000
    if utc > _INT64_MAX:
        overflow: _QuiescenceErrorDetail = "UTC_DERIVATION_OVERFLOW_SAMPLE1" if ordinal == 1 else "UTC_DERIVATION_OVERFLOW_SAMPLE2"
        raise _q_error("HOST_STORE_QUIESCENCE_CLOCK_INVALID", overflow)
    return utc


def _q_observed_snapshot(
    candidate: OfficialLauncherRegistrySnapshotV1 | None, expected: OfficialLauncherRegistrySnapshotV1, *, ordinal: Literal[1, 2],
) -> tuple[bytes, int, str]:
    """先核唯一中立证据及完整字节相等，再核 Host inventory 和 writer。

    Args:
        candidate: provider 返回的完整候选。
        expected: 请求绑定的完整 snapshot。
        ordinal: 当前样本序号。
    Returns:
        snapshot 文件字节、完整行数和内容根。
    Raises:
        HostStoreQuiescenceError: 证据非法、漂移或存在 writer。
    """
    if candidate is None:
        raise _q_error("HOST_STORE_OFFICIAL_LAUNCHER_OBSERVATION_INVALID", "SNAPSHOT_OBSERVATION_ROW_INVALID")
    try:
        raw = encode_official_launcher_registry_snapshot_v1(candidate)
    except OfficialLauncherEvidenceError:
        raise _q_error("HOST_STORE_OFFICIAL_LAUNCHER_OBSERVATION_INVALID", "SNAPSHOT_OBSERVATION_ROW_INVALID") from None
    if raw != encode_official_launcher_registry_snapshot_v1(expected):
        detail: _QuiescenceErrorDetail = "SNAPSHOT1_REQUEST_MISMATCH" if ordinal == 1 else "SNAPSHOT2_REQUEST_MISMATCH"
        raise _q_error("HOST_STORE_OFFICIAL_LAUNCHER_SNAPSHOT_DRIFT", detail)
    try:
        count, root, writers, index = _q_inventory(candidate)
    except ValueError:
        raise _q_error("HOST_STORE_OFFICIAL_LAUNCHER_OBSERVATION_INVALID", "SNAPSHOT_OBSERVATION_ROW_INVALID") from None
    if writers:
        writer_detail: _QuiescenceErrorDetail = "WRITER_PRESENT_SAMPLE1" if ordinal == 1 else "WRITER_PRESENT_SAMPLE2"
        raise _q_error("HOST_STORE_OFFICIAL_LAUNCHER_WRITER_PRESENT", writer_detail, index=index)
    return raw, count, root


def _q_sample1_context(
    request: HostStoreLegacyWriterQuiescenceRequestV1, sample: HostStoreLegacyWriterQuiescenceSample1ContinuationV1,
) -> None:
    """独立重新验证已携首样本的完整续接上下文。

    Args:
        request: 已验证请求。
        sample: 首样本完整续接记录。
    Returns:
        无。
    Raises:
        HostStoreQuiescenceError: 请求、hash、时间或 snapshot 上下文不符。
    """
    if (
        type(sample) is not HostStoreLegacyWriterQuiescenceSample1ContinuationV1
        or sample.canonical_request_sha256 != request.canonical_request_sha256
        or type(sample.admission_block_epoch) is not int or sample.admission_block_epoch != request.admission_block_epoch
    ):
        raise _q_error("HOST_STORE_QUIESCENCE_CONTINUATION_INVALID", "SAMPLE1_REQUEST_MISMATCH")
    try:
        _q_validate(sample)
        _q_begin_context(request, HostStoreLegacyWriterQuiescenceBeginV1(
            schema_name="HOST_STORE_LEGACY_WRITER_QUIESCENCE_BEGIN_V1", schema_version=1,
            canonical_request_sha256=sample.canonical_request_sha256, admission_block_epoch=sample.admission_block_epoch,
            monotonic_epoch_identity_sha256=sample.monotonic_epoch_identity_sha256, now0_monotonic_ns=sample.now0_monotonic_ns,
            wait_target_monotonic_ns=sample.wait_target_monotonic_ns, begin_sha256=sample.begin_sha256,
        ))
    except (ValueError, HostStoreQuiescenceError):
        raise _q_error("HOST_STORE_QUIESCENCE_CONTINUATION_INVALID", "SAMPLE1_CONTINUATION_HASH_MISMATCH") from None
    if sample.sample1_monotonic_ns >= request.expires_monotonic_ns:
        raise _q_error("HOST_STORE_QUIESCENCE_CONTINUATION_INVALID", "SAMPLE1_CONTINUATION_HASH_MISMATCH")
    _q_observed_snapshot(sample.official_launcher_registry, request.official_launcher_registry, ordinal=1)
    if sample.sample1_utc_us != _q_utc(request, sample.sample1_monotonic_ns, ordinal=1):
        raise _q_error("HOST_STORE_QUIESCENCE_CONTINUATION_INVALID", "SAMPLE1_CONTINUATION_HASH_MISMATCH")


def _q_sample2_context(
    request: HostStoreLegacyWriterQuiescenceRequestV1, sample1: HostStoreLegacyWriterQuiescenceSample1ContinuationV1,
    sample2: HostStoreLegacyWriterQuiescenceSample2ContinuationV1,
) -> None:
    """重新验证第二样本与请求、首样本和既定等待目标的关系。

    Args:
        request: 已验证请求。
        sample1: 已验证首样本。
        sample2: 原第二样本。
    Returns:
        无。
    Raises:
        HostStoreQuiescenceError: 请求、hash chain、snapshot 或时间关系不符。
    """
    if (
        type(sample2) is not HostStoreLegacyWriterQuiescenceSample2ContinuationV1
        or sample2.canonical_request_sha256 != request.canonical_request_sha256
        or type(sample2.admission_block_epoch) is not int or sample2.admission_block_epoch != request.admission_block_epoch
    ):
        raise _q_error("HOST_STORE_QUIESCENCE_CONTINUATION_INVALID", "SAMPLE2_REQUEST_MISMATCH")
    try:
        _q_validate(sample2)
    except ValueError:
        raise _q_error("HOST_STORE_QUIESCENCE_CONTINUATION_INVALID", "SAMPLE2_CONTINUATION_HASH_MISMATCH") from None
    if (
        sample2.sample1_continuation_sha256 != sample1.continuation_sha256
        or sample2.monotonic_epoch_identity_sha256 != sample1.monotonic_epoch_identity_sha256
        or sample2.wait_target_monotonic_ns != sample1.wait_target_monotonic_ns
        or sample2.wait_return_monotonic_ns < sample1.sample1_monotonic_ns
        or sample2.sample2_monotonic_ns >= request.expires_monotonic_ns
    ):
        raise _q_error("HOST_STORE_QUIESCENCE_CONTINUATION_INVALID", "SAMPLE2_CONTINUATION_HASH_MISMATCH")
    _q_observed_snapshot(sample2.official_launcher_registry, request.official_launcher_registry, ordinal=2)
    if (
        encode_official_launcher_registry_snapshot_v1(sample2.official_launcher_registry)
        != encode_official_launcher_registry_snapshot_v1(sample1.official_launcher_registry)
    ):
        raise _q_error("HOST_STORE_OFFICIAL_LAUNCHER_SNAPSHOT_DRIFT", "SNAPSHOT2_SAMPLE1_MISMATCH")
    if sample2.sample2_utc_us != _q_utc(request, sample2.sample2_monotonic_ns, ordinal=2):
        raise _q_error("HOST_STORE_QUIESCENCE_CONTINUATION_INVALID", "SAMPLE2_CONTINUATION_HASH_MISMATCH")


def begin_host_store_legacy_writer_quiescence_v1(
    *, request: HostStoreLegacyWriterQuiescenceRequestV1, monotonic_clock: HostStoreQuiescenceMonotonicClockV1,
    cancellation: HostStoreQuiescenceCancellationV1,
) -> HostStoreLegacyWriterQuiescenceBeginV1:
    """先校验请求再执行首个检查点并冻结等待目标。

    Args:
        request: 完整请求。
        monotonic_clock: 显式单调时钟。
        cancellation: 显式取消令牌。
    Returns:
        含精确时钟代和等待目标的 BEGIN。
    Raises:
        ValueError: 请求 codec 不合法。
        HostStoreQuiescenceError: 取消、时钟代、时间或目标检查失败。
    """
    _q_validate(request)
    epoch, now = _q_checkpoint(
        phase="INITIAL", clock=monotonic_clock, cancellation=cancellation, expected_epoch=None,
        minimum=request.issued_monotonic_ns, expires=request.expires_monotonic_ns,
    )
    target = now + _Q_SAMPLE_INTERVAL_NS
    if target > _INT64_MAX or target >= request.expires_monotonic_ns:
        raise _q_error("HOST_STORE_QUIESCENCE_TIMEOUT", "DEADLINE_BEFORE_START")
    return _q_finish(HostStoreLegacyWriterQuiescenceBeginV1(
        schema_name="HOST_STORE_LEGACY_WRITER_QUIESCENCE_BEGIN_V1", schema_version=1,
        canonical_request_sha256=request.canonical_request_sha256, admission_block_epoch=request.admission_block_epoch,
        monotonic_epoch_identity_sha256=epoch, now0_monotonic_ns=now, wait_target_monotonic_ns=target,
        begin_sha256="0" * 64,
    ))


def capture_host_store_legacy_writer_quiescence_sample1_v1(
    *, request: HostStoreLegacyWriterQuiescenceRequestV1, begin: HostStoreLegacyWriterQuiescenceBeginV1,
    registry_provider: OfficialLauncherRegistrySnapshotProviderV1, monotonic_clock: HostStoreQuiescenceMonotonicClockV1,
    cancellation: HostStoreQuiescenceCancellationV1,
) -> HostStoreLegacyWriterQuiescenceSample1ContinuationV1:
    """恰一次采首样本，并在 provider 返回后按固定优先级检查。

    Args:
        request: 完整请求。
        begin: 已冻结 BEGIN。
        registry_provider: 显式中立证据 provider。
        monotonic_clock: 与 BEGIN 同代的时钟。
        cancellation: 同一取消令牌。
    Returns:
        可编码后交持久所有者保管的完整首样本。
    Raises:
        ValueError: 请求 codec 不合法。
        HostStoreQuiescenceError: 续接、外部检查或证据失败。
    """
    _q_validate(request)
    _q_begin_context(request, begin)
    candidate: OfficialLauncherRegistrySnapshotV1 | None = None
    pending_exception = False
    try:
        candidate = registry_provider.build_snapshot_v1(
            deadline_monotonic_ns=request.expires_monotonic_ns, cancellation=cancellation,
        )
    except Exception:
        pending_exception = True
    epoch, now = _q_checkpoint(
        phase="POST_PROVIDER1", clock=monotonic_clock, cancellation=cancellation,
        expected_epoch=begin.monotonic_epoch_identity_sha256, minimum=begin.now0_monotonic_ns,
        expires=request.expires_monotonic_ns,
    )
    if pending_exception:
        raise _q_error("HOST_STORE_OFFICIAL_LAUNCHER_PROVIDER_FAILED", "PROVIDER1_EXCEPTION")
    raw, count, root = _q_observed_snapshot(candidate, request.official_launcher_registry, ordinal=1)
    if candidate is None:
        raise _q_error("HOST_STORE_OFFICIAL_LAUNCHER_OBSERVATION_INVALID", "SNAPSHOT_OBSERVATION_ROW_INVALID")
    utc = _q_utc(request, now, ordinal=1)
    return _q_finish(HostStoreLegacyWriterQuiescenceSample1ContinuationV1(
        schema_name="HOST_STORE_LEGACY_WRITER_QUIESCENCE_SAMPLE1_CONTINUATION_V1", schema_version=1,
        canonical_request_sha256=request.canonical_request_sha256, admission_block_epoch=request.admission_block_epoch,
        monotonic_epoch_identity_sha256=epoch, begin_sha256=begin.begin_sha256,
        now0_monotonic_ns=begin.now0_monotonic_ns, wait_target_monotonic_ns=begin.wait_target_monotonic_ns,
        sample1_monotonic_ns=now, sample1_utc_us=utc, official_launcher_registry=candidate,
        sample1_snapshot_file_sha256=hashlib.sha256(raw).hexdigest(), sample1_row_count=count,
        sample1_root_sha256=root, sample1_writer_count=0, continuation_sha256="0" * 64,
    ))


def resume_host_store_legacy_writer_quiescence_sample2_v1(
    *, request: HostStoreLegacyWriterQuiescenceRequestV1, sample1: HostStoreLegacyWriterQuiescenceSample1ContinuationV1,
    registry_provider: OfficialLauncherRegistrySnapshotProviderV1, monotonic_clock: HostStoreQuiescenceMonotonicClockV1,
    cancellation: HostStoreQuiescenceCancellationV1,
) -> HostStoreLegacyWriterQuiescenceSample2ContinuationV1:
    """从完整首样本重开，等待既存目标后恰一次采第二样本。

    Args:
        request: 原完整请求。
        sample1: 原完整首样本。
        registry_provider: 当前显式 provider。
        monotonic_clock: 同代单调时钟。
        cancellation: 同一取消令牌。
    Returns:
        可持久保管的完整第二样本。
    Raises:
        ValueError: 请求 codec 不合法。
        HostStoreQuiescenceError: 续接、等待、外部检查或证据失败。
    """
    _q_validate(request)
    _q_sample1_context(request, sample1)
    epoch, resume_now = _q_checkpoint(
        phase="RESUME", clock=monotonic_clock, cancellation=cancellation,
        expected_epoch=sample1.monotonic_epoch_identity_sha256, minimum=sample1.sample1_monotonic_ns,
        expires=request.expires_monotonic_ns,
    )
    pending_wait_exception = False
    try:
        monotonic_clock.wait_until_monotonic_ns(target_monotonic_ns=sample1.wait_target_monotonic_ns, cancellation=cancellation)
    except Exception:
        pending_wait_exception = True
    epoch, wait_return = _q_checkpoint(
        phase="POST_WAIT", clock=monotonic_clock, cancellation=cancellation, expected_epoch=epoch,
        minimum=resume_now, expires=request.expires_monotonic_ns,
    )
    if pending_wait_exception:
        raise _q_error("HOST_STORE_QUIESCENCE_WAIT_FAILED", "WAIT_EXCEPTION")
    if wait_return < sample1.wait_target_monotonic_ns:
        raise _q_error("HOST_STORE_QUIESCENCE_WAIT_EARLY_RETURN", "WAIT_RETURNED_BEFORE_TARGET")
    candidate: OfficialLauncherRegistrySnapshotV1 | None = None
    pending_provider_exception = False
    try:
        candidate = registry_provider.build_snapshot_v1(
            deadline_monotonic_ns=request.expires_monotonic_ns, cancellation=cancellation,
        )
    except Exception:
        pending_provider_exception = True
    epoch, now = _q_checkpoint(
        phase="POST_PROVIDER2", clock=monotonic_clock, cancellation=cancellation, expected_epoch=epoch,
        minimum=wait_return, expires=request.expires_monotonic_ns,
    )
    if pending_provider_exception:
        raise _q_error("HOST_STORE_OFFICIAL_LAUNCHER_PROVIDER_FAILED", "PROVIDER2_EXCEPTION")
    raw, count, root = _q_observed_snapshot(candidate, request.official_launcher_registry, ordinal=2)
    if candidate is None:
        raise _q_error("HOST_STORE_OFFICIAL_LAUNCHER_OBSERVATION_INVALID", "SNAPSHOT_OBSERVATION_ROW_INVALID")
    if raw != encode_official_launcher_registry_snapshot_v1(sample1.official_launcher_registry):
        raise _q_error("HOST_STORE_OFFICIAL_LAUNCHER_SNAPSHOT_DRIFT", "SNAPSHOT2_SAMPLE1_MISMATCH")
    utc = _q_utc(request, now, ordinal=2)
    return _q_finish(HostStoreLegacyWriterQuiescenceSample2ContinuationV1(
        schema_name="HOST_STORE_LEGACY_WRITER_QUIESCENCE_SAMPLE2_CONTINUATION_V1", schema_version=1,
        canonical_request_sha256=request.canonical_request_sha256, admission_block_epoch=request.admission_block_epoch,
        monotonic_epoch_identity_sha256=epoch, sample1_continuation_sha256=sample1.continuation_sha256,
        wait_target_monotonic_ns=sample1.wait_target_monotonic_ns, wait_return_monotonic_ns=wait_return,
        sample2_monotonic_ns=now, sample2_utc_us=utc, official_launcher_registry=candidate,
        sample2_snapshot_file_sha256=hashlib.sha256(raw).hexdigest(), sample2_row_count=count,
        sample2_root_sha256=root, sample2_writer_count=0, continuation_sha256="0" * 64,
    ))


def finalize_host_store_legacy_writer_quiescence_v1(
    *, request: HostStoreLegacyWriterQuiescenceRequestV1, sample1: HostStoreLegacyWriterQuiescenceSample1ContinuationV1,
    sample2: HostStoreLegacyWriterQuiescenceSample2ContinuationV1,
) -> HostStoreLegacyWriterQuiescenceV1:
    """不调用外部边界，独立验证完整双样本链后构造 roots-only 回执。

    Args:
        request: 原完整请求。
        sample1: 原完整首样本。
        sample2: 原完整第二样本。
    Returns:
        最后计算 record hash 的冻结回执。
    Raises:
        ValueError: 请求 codec 不合法。
        HostStoreQuiescenceError: 任一续接或跨对象关系失败。
    """
    _q_validate(request)
    _q_sample1_context(request, sample1)
    _q_sample2_context(request, sample1, sample2)
    snapshot = request.official_launcher_registry
    return _q_finish(HostStoreLegacyWriterQuiescenceV1(
        schema_name="HOST_STORE_LEGACY_WRITER_QUIESCENCE_V1", schema_version=1,
        canonical_request_sha256=request.canonical_request_sha256, os_family=request.os_family,
        official_launcher_registry_schema_name="OFFICIAL_LAUNCHER_REGISTRY_SNAPSHOT_V1",
        official_launcher_registry_schema_version=1, official_launcher_discovery_source_sha256=snapshot.discovery_source_root_sha256,
        official_launcher_count=snapshot.member_count, official_launcher_root_sha256=snapshot.member_root_sha256,
        sample1_utc_us=sample1.sample1_utc_us, sample1_monotonic_ns=sample1.sample1_monotonic_ns,
        sample1_row_count=sample1.sample1_row_count, sample1_root_sha256=sample1.sample1_root_sha256,
        sample2_utc_us=sample2.sample2_utc_us, sample2_monotonic_ns=sample2.sample2_monotonic_ns,
        sample2_row_count=sample2.sample2_row_count, sample2_root_sha256=sample2.sample2_root_sha256,
        admission_block_epoch=request.admission_block_epoch, writer_count=0, record_sha256="0" * 64,
    ))


def attest_host_store_legacy_writer_quiescence(
    *, request: HostStoreLegacyWriterQuiescenceRequestV1, registry_provider: OfficialLauncherRegistrySnapshotProviderV1,
    monotonic_clock: HostStoreQuiescenceMonotonicClockV1, cancellation: HostStoreQuiescenceCancellationV1,
) -> HostStoreLegacyWriterQuiescenceV1:
    """仅顺序组合本 owner 的四个公开步骤。

    Args:
        request: 完整原请求。
        registry_provider: 显式中立 provider。
        monotonic_clock: 显式同代时钟。
        cancellation: 显式同一取消令牌。
    Returns:
        完整校验的双样本回执。
    Raises:
        ValueError: 请求 codec 不合法。
        HostStoreQuiescenceError: 对应公开步骤的固定失败。
    """
    begin = begin_host_store_legacy_writer_quiescence_v1(request=request, monotonic_clock=monotonic_clock, cancellation=cancellation)
    sample1 = capture_host_store_legacy_writer_quiescence_sample1_v1(
        request=request, begin=begin, registry_provider=registry_provider, monotonic_clock=monotonic_clock, cancellation=cancellation,
    )
    sample2 = resume_host_store_legacy_writer_quiescence_sample2_v1(
        request=request, sample1=sample1, registry_provider=registry_provider, monotonic_clock=monotonic_clock, cancellation=cancellation,
    )
    return finalize_host_store_legacy_writer_quiescence_v1(request=request, sample1=sample1, sample2=sample2)
