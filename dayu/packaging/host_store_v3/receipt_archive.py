"""Host V3 操作回执、归档段的确定性 CBOR 与物理证据校验。"""

from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from enum import Enum, IntEnum
from hashlib import sha256
from re import compile as compile_pattern
from typing import cast

HostStoreReceiptScalarV1 = int | str | bytes | None
_I64_MAX = (1 << 63) - 1
_MIN_RECEIPT_BYTES = 602
_MAX_RECEIPT_BYTES = 131_072
_RECEIPT_WRAPPER_OVERHEAD = 37
_MAX_RESULT_BYTES = 65_536
_RUN_CANCEL_APPLIED_VERSION = 1
_MAX_CANCEL_APPLIED_RESULT_BYTES = 33_688_579
_MAX_CANCEL_APPLIED_RECEIPT_BYTES = 33_722_544
_CANCEL_APPLIED_EXTENDED_PREFIX = b"\xa5\x00\x02"
_WRAPPER_START = b"\xa2\x00"
_WRAPPER_DIGEST_START = b"\x01\x58\x20"
_MAX_INDEX_BYTES = 1_073_741_824
_BODY_DOMAIN = b"DAYU_HOST_STORE_OPERATION_RECEIPT_BODY_V1\0"
_LOWER_HEX32 = compile_pattern(r"[0-9a-f]{32}")
_LOWER_HEX64 = compile_pattern(r"[0-9a-f]{64}")


class HostStoreOperationReceiptSchemaError(ValueError):
    """表示操作回执结构或派生证据不合法。"""

    def __init__(self) -> None:
        """构造不带原负载的闭合异常。

        Args:
            无。
        Returns:
            无。
        Raises:
            无。
        """
        super().__init__("HOST_STORE_OPERATION_RECEIPT_SCHEMA_INVALID")


class _Kind(Enum):
    """冻结的物理与 wire 标量类别。"""

    UINT = 0
    BYTES = 2
    TEXT = 3
    DIGEST = 4
    REVISION = 5


@dataclass(frozen=True, slots=True)
class _Field:
    """描述一个值的原物理列、wire 类型及字节或整数范围。"""

    column: str
    kind: _Kind
    minimum: int
    maximum: int
    nullable: bool = False


# 此顺序就是 Body 的整数键 0..102。以下三项派生物理列不在这个表里。
_FIELDS = (
    _Field("receipt_ordinal", _Kind.UINT, 1, _I64_MAX),
    _Field("segment_id", _Kind.UINT, 1, _I64_MAX),
    _Field("segment_receipt_ordinal", _Kind.UINT, 1, 65536),
    _Field("operation_id", _Kind.TEXT, 1, 96),
    _Field("operation_version", _Kind.UINT, 1, _I64_MAX),
    _Field("operation_class", _Kind.TEXT, 1, 96),
    _Field("request_sha256", _Kind.DIGEST, 32, 32),
    _Field("canonical_request_bytes", _Kind.BYTES, 1, 32768),
    _Field("semantic_key_sha256", _Kind.DIGEST, 32, 32),
    _Field("pre_writer_epoch", _Kind.UINT, 0, _I64_MAX),
    _Field("post_writer_epoch", _Kind.UINT, 1, _I64_MAX),
    _Field("pre_business_root_sha256", _Kind.DIGEST, 32, 32),
    _Field("post_business_root_sha256", _Kind.DIGEST, 32, 32),
    _Field("result_code", _Kind.TEXT, 1, 96),
    _Field("result_sha256", _Kind.DIGEST, 32, 32),
    _Field("canonical_result_bytes", _Kind.BYTES, 1, _MAX_RESULT_BYTES),
    _Field("post_activation_manifest_sha256", _Kind.DIGEST, 32, 32),
    _Field("transform_id", _Kind.TEXT, 1, 96, True),
    _Field("transform_version", _Kind.UINT, 1, _I64_MAX, True),
    _Field("transform_bitmap_before", _Kind.UINT, 0, _I64_MAX, True),
    _Field("transform_bitmap_after", _Kind.UINT, 0, _I64_MAX, True),
    _Field("cleanup_request_id", _Kind.TEXT, 1, 128, True),
    _Field("cleanup_status_token_id", _Kind.BYTES, 32, 32, True),
    _Field("cleanup_status_token_sha256", _Kind.DIGEST, 32, 32, True),
    _Field("cleanup_status_token_retention_expires_at_utc_us", _Kind.UINT, 1, 253404892799999999, True),
    _Field("cleanup_session_id", _Kind.TEXT, 1, 256, True),
    _Field("cleanup_generation", _Kind.UINT, 1, _I64_MAX, True),
    _Field("cleanup_authority_mode", _Kind.TEXT, 1, 96, True),
    _Field("cleanup_purpose", _Kind.TEXT, 1, 96, True),
    _Field("cleanup_session_incarnation", _Kind.UINT, 1, _I64_MAX, True),
    _Field("cleanup_row_version_before", _Kind.UINT, 0, _I64_MAX, True),
    _Field("cleanup_row_version_after", _Kind.UINT, 1, _I64_MAX, True),
    _Field("cleanup_peer_class", _Kind.TEXT, 1, 64, True),
    _Field("cleanup_capability", _Kind.TEXT, 1, 64, True),
    _Field("cleanup_precondition_sha256", _Kind.DIGEST, 32, 32, True),
    _Field("cleanup_authority_sha256", _Kind.DIGEST, 32, 32, True),
    _Field("cleanup_original_caller_instance_id", _Kind.BYTES, 16, 16, True),
    _Field("cleanup_original_connection_generation", _Kind.UINT, 1, _I64_MAX, True),
    _Field("cleanup_original_connection_state", _Kind.TEXT, 1, 96, True),
    _Field("cleanup_recovery_enqueue_generation", _Kind.UINT, 0, _I64_MAX, True),
    _Field("cleanup_connection_death_reason", _Kind.TEXT, 1, 96, True),
    _Field("cleanup_connection_death_sha256", _Kind.DIGEST, 32, 32, True),
    _Field("cleanup_active_run_member_count", _Kind.UINT, 0, 156, True),
    _Field("cleanup_active_run_members_root_sha256", _Kind.DIGEST, 32, 32, True),
    _Field("cleanup_stage", _Kind.TEXT, 1, 32, True),
    _Field("cleanup_stage_version", _Kind.UINT, 1, _I64_MAX, True),
    _Field("cleanup_stage_result_root_sha256", _Kind.DIGEST, 32, 32, True),
    _Field("cleanup_close_barrier_id", _Kind.BYTES, 16, 16, True),
    _Field("cleanup_snapshot_locator", _Kind.TEXT, 1, 1024, True),
    _Field("cleanup_snapshot_sha256", _Kind.DIGEST, 32, 32, True),
    _Field("cleanup_archive_receipt_id", _Kind.TEXT, 1, 128, True),
    _Field("cleanup_archive_receipt_version", _Kind.UINT, 1, 1, True),
    _Field("cleanup_archive_revision_before", _Kind.REVISION, 32, 32, True),
    _Field("cleanup_archive_revision_after", _Kind.REVISION, 32, 32, True),
    _Field("cleanup_archive_prior_root_sha256", _Kind.DIGEST, 32, 32, True),
    _Field("cleanup_archive_new_root_sha256", _Kind.DIGEST, 32, 32, True),
    _Field("cleanup_archive_receipt_sha256", _Kind.DIGEST, 32, 32, True),
    _Field("cleanup_archive_full_file_sha256", _Kind.DIGEST, 32, 32, True),
    _Field("cleanup_archive_mutation_authority_kind", _Kind.TEXT, 1, 96, True),
    _Field("cleanup_archive_mutation_owner_build_sha256", _Kind.DIGEST, 32, 32, True),
    _Field("cleanup_archive_mutation_original_caller_instance_id", _Kind.BYTES, 16, 16, True),
    _Field("cleanup_archive_mutation_original_connection_generation", _Kind.UINT, 1, _I64_MAX, True),
    _Field("cleanup_archive_mutation_recovery_lease_id", _Kind.BYTES, 16, 16, True),
    _Field("cleanup_archive_mutation_recovery_fence", _Kind.UINT, 1, _I64_MAX, True),
    _Field("cleanup_advance_authority_kind", _Kind.TEXT, 1, 96, True),
    _Field("cleanup_advance_owner_build_sha256", _Kind.DIGEST, 32, 32, True),
    _Field("cleanup_advance_original_caller_instance_id", _Kind.BYTES, 16, 16, True),
    _Field("cleanup_advance_original_connection_generation", _Kind.UINT, 1, _I64_MAX, True),
    _Field("cleanup_advance_recovery_lease_id", _Kind.BYTES, 16, 16, True),
    _Field("cleanup_advance_recovery_fence", _Kind.UINT, 1, _I64_MAX, True),
    _Field("cleanup_cancelled_run_count", _Kind.UINT, 0, 156, True),
    _Field("cleanup_cancelled_run_manifest_root_sha256", _Kind.DIGEST, 32, 32, True),
    _Field("cleanup_pending_turn_deleted_count", _Kind.UINT, 0, _I64_MAX, True),
    _Field("cleanup_pending_turn_root_sha256", _Kind.DIGEST, 32, 32, True),
    _Field("cleanup_reply_outbox_deleted_count", _Kind.UINT, 0, _I64_MAX, True),
    _Field("cleanup_reply_outbox_root_sha256", _Kind.DIGEST, 32, 32, True),
    _Field("cleanup_external_state_identity_sha256", _Kind.DIGEST, 32, 32, True),
    _Field("cleanup_tracked_session_count", _Kind.UINT, 0, 4096, True),
    _Field("cleanup_tracked_session_root_sha256", _Kind.DIGEST, 32, 32, True),
    _Field("cleanup_complete_intent_count", _Kind.UINT, 0, 4096, True),
    _Field("cleanup_complete_intent_root_sha256", _Kind.DIGEST, 32, 32, True),
    _Field("cleanup_tracked_complete_pair_root_sha256", _Kind.DIGEST, 32, 32, True),
    _Field("cleanup_recovery_lease_id", _Kind.BYTES, 16, 16, True),
    _Field("cleanup_recovery_fence", _Kind.UINT, 1, _I64_MAX, True),
    _Field("cleanup_recovery_owner_build_sha256", _Kind.DIGEST, 32, 32, True),
    _Field("cleanup_recovery_expires_at_utc_us", _Kind.UINT, 1, 253402300799999999, True),
    _Field("cleanup_failure_code", _Kind.TEXT, 1, 96, True),
    _Field("cleanup_failure_digest_sha256", _Kind.DIGEST, 32, 32, True),
    _Field("cleanup_failed_stage", _Kind.TEXT, 1, 32, True),
    _Field("cleanup_failure_receipt_identity_sha256", _Kind.DIGEST, 32, 32, True),
    _Field("cleanup_failed_at_utc_us", _Kind.UINT, 1, 253402300799999999, True),
    _Field("cleanup_human_repair_receipt_id", _Kind.TEXT, 1, 128, True),
    _Field("cleanup_human_repair_receipt_sha256", _Kind.DIGEST, 32, 32, True),
    _Field("cleanup_repair_peer_class", _Kind.TEXT, 1, 96, True),
    _Field("cleanup_repair_capability", _Kind.TEXT, 1, 96, True),
    _Field("run_cancel_run_id", _Kind.TEXT, 1, 256, True),
    _Field("run_cancel_request_id", _Kind.TEXT, 1, 128, True),
    _Field("run_cancel_first_request_id", _Kind.TEXT, 1, 128, True),
    _Field("run_cancel_row_version_after", _Kind.UINT, 0, _I64_MAX, True),
    _Field("prior_boot_id", _Kind.BYTES, 16, 16),
    _Field("post_boot_id", _Kind.BYTES, 16, 16),
    _Field("committed_at_utc_us", _Kind.UINT, 1, 253402300799999999),
    _Field("prior_receipt_sha256", _Kind.DIGEST, 32, 32),
)


class _Key(IntEnum):
    """在分支校验和索引映射中给原 Body 键命名。"""

    RECEIPT_ORDINAL = 0
    SEGMENT_ID = 1
    SEGMENT_RECEIPT_ORDINAL = 2
    OPERATION_ID = 3
    OPERATION_VERSION = 4
    OPERATION_CLASS = 5
    REQUEST_SHA256 = 6
    CANONICAL_REQUEST_BYTES = 7
    SEMANTIC_KEY_SHA256 = 8
    PRE_WRITER_EPOCH = 9
    POST_WRITER_EPOCH = 10
    PRE_BUSINESS_ROOT_SHA256 = 11
    POST_BUSINESS_ROOT_SHA256 = 12
    RESULT_CODE = 13
    RESULT_SHA256 = 14
    CANONICAL_RESULT_BYTES = 15
    POST_ACTIVATION_MANIFEST_SHA256 = 16
    TRANSFORM_ID = 17
    TRANSFORM_VERSION = 18
    TRANSFORM_BITMAP_BEFORE = 19
    TRANSFORM_BITMAP_AFTER = 20
    CLEANUP_REQUEST_ID = 21
    CLEANUP_STATUS_TOKEN_ID = 22
    CLEANUP_STATUS_TOKEN_SHA256 = 23
    CLEANUP_STATUS_TOKEN_RETENTION_EXPIRES_AT_UTC_US = 24
    CLEANUP_SESSION_ID = 25
    CLEANUP_GENERATION = 26
    CLEANUP_AUTHORITY_MODE = 27
    CLEANUP_PURPOSE = 28
    CLEANUP_SESSION_INCARNATION = 29
    CLEANUP_ROW_VERSION_BEFORE = 30
    CLEANUP_ROW_VERSION_AFTER = 31
    CLEANUP_PEER_CLASS = 32
    CLEANUP_CAPABILITY = 33
    CLEANUP_PRECONDITION_SHA256 = 34
    CLEANUP_AUTHORITY_SHA256 = 35
    CLEANUP_ORIGINAL_CALLER_INSTANCE_ID = 36
    CLEANUP_ORIGINAL_CONNECTION_GENERATION = 37
    CLEANUP_ORIGINAL_CONNECTION_STATE = 38
    CLEANUP_RECOVERY_ENQUEUE_GENERATION = 39
    CLEANUP_CONNECTION_DEATH_REASON = 40
    CLEANUP_CONNECTION_DEATH_SHA256 = 41
    CLEANUP_ACTIVE_RUN_MEMBER_COUNT = 42
    CLEANUP_ACTIVE_RUN_MEMBERS_ROOT_SHA256 = 43
    CLEANUP_STAGE = 44
    CLEANUP_STAGE_VERSION = 45
    CLEANUP_STAGE_RESULT_ROOT_SHA256 = 46
    CLEANUP_CLOSE_BARRIER_ID = 47
    CLEANUP_SNAPSHOT_LOCATOR = 48
    CLEANUP_SNAPSHOT_SHA256 = 49
    CLEANUP_ARCHIVE_RECEIPT_ID = 50
    CLEANUP_ARCHIVE_RECEIPT_VERSION = 51
    CLEANUP_ARCHIVE_REVISION_BEFORE = 52
    CLEANUP_ARCHIVE_REVISION_AFTER = 53
    CLEANUP_ARCHIVE_PRIOR_ROOT_SHA256 = 54
    CLEANUP_ARCHIVE_NEW_ROOT_SHA256 = 55
    CLEANUP_ARCHIVE_RECEIPT_SHA256 = 56
    CLEANUP_ARCHIVE_FULL_FILE_SHA256 = 57
    CLEANUP_ARCHIVE_MUTATION_AUTHORITY_KIND = 58
    CLEANUP_ARCHIVE_MUTATION_OWNER_BUILD_SHA256 = 59
    CLEANUP_ARCHIVE_MUTATION_ORIGINAL_CALLER_INSTANCE_ID = 60
    CLEANUP_ARCHIVE_MUTATION_ORIGINAL_CONNECTION_GENERATION = 61
    CLEANUP_ARCHIVE_MUTATION_RECOVERY_LEASE_ID = 62
    CLEANUP_ARCHIVE_MUTATION_RECOVERY_FENCE = 63
    CLEANUP_ADVANCE_AUTHORITY_KIND = 64
    CLEANUP_ADVANCE_OWNER_BUILD_SHA256 = 65
    CLEANUP_ADVANCE_ORIGINAL_CALLER_INSTANCE_ID = 66
    CLEANUP_ADVANCE_ORIGINAL_CONNECTION_GENERATION = 67
    CLEANUP_ADVANCE_RECOVERY_LEASE_ID = 68
    CLEANUP_ADVANCE_RECOVERY_FENCE = 69
    CLEANUP_CANCELLED_RUN_COUNT = 70
    CLEANUP_CANCELLED_RUN_MANIFEST_ROOT_SHA256 = 71
    CLEANUP_PENDING_TURN_DELETED_COUNT = 72
    CLEANUP_PENDING_TURN_ROOT_SHA256 = 73
    CLEANUP_REPLY_OUTBOX_DELETED_COUNT = 74
    CLEANUP_REPLY_OUTBOX_ROOT_SHA256 = 75
    CLEANUP_EXTERNAL_STATE_IDENTITY_SHA256 = 76
    CLEANUP_TRACKED_SESSION_COUNT = 77
    CLEANUP_TRACKED_SESSION_ROOT_SHA256 = 78
    CLEANUP_COMPLETE_INTENT_COUNT = 79
    CLEANUP_COMPLETE_INTENT_ROOT_SHA256 = 80
    CLEANUP_TRACKED_COMPLETE_PAIR_ROOT_SHA256 = 81
    CLEANUP_RECOVERY_LEASE_ID = 82
    CLEANUP_RECOVERY_FENCE = 83
    CLEANUP_RECOVERY_OWNER_BUILD_SHA256 = 84
    CLEANUP_RECOVERY_EXPIRES_AT_UTC_US = 85
    CLEANUP_FAILURE_CODE = 86
    CLEANUP_FAILURE_DIGEST_SHA256 = 87
    CLEANUP_FAILED_STAGE = 88
    CLEANUP_FAILURE_RECEIPT_IDENTITY_SHA256 = 89
    CLEANUP_FAILED_AT_UTC_US = 90
    CLEANUP_HUMAN_REPAIR_RECEIPT_ID = 91
    CLEANUP_HUMAN_REPAIR_RECEIPT_SHA256 = 92
    CLEANUP_REPAIR_PEER_CLASS = 93
    CLEANUP_REPAIR_CAPABILITY = 94
    RUN_CANCEL_RUN_ID = 95
    RUN_CANCEL_REQUEST_ID = 96
    RUN_CANCEL_FIRST_REQUEST_ID = 97
    RUN_CANCEL_ROW_VERSION_AFTER = 98
    PRIOR_BOOT_ID = 99
    POST_BOOT_ID = 100
    COMMITTED_AT_UTC_US = 101
    PRIOR_RECEIPT_SHA256 = 102


_BODY_COLUMNS = tuple(spec.column for spec in _FIELDS)
_RECEIPT_COUNT = "canonical_receipt_byte_count"
_INDEX_COUNT = "canonical_archive_index_byte_count"
_RECEIPT_SHA = "receipt_sha256"
HOST_STORE_OPERATION_RECEIPT_COLUMNS_V1 = (
    *_BODY_COLUMNS[:_Key.POST_ACTIVATION_MANIFEST_SHA256],
    _RECEIPT_COUNT,
    _INDEX_COUNT,
    *_BODY_COLUMNS[_Key.POST_ACTIVATION_MANIFEST_SHA256:],
    _RECEIPT_SHA,
)

_BEGIN = "SESSION_CLEAR_INTENT_BEGIN_V1"
_ADVANCE = "SESSION_CLEAR_INTENT_ADVANCE_V1"
_RECOVER = "SESSION_CLEAR_INTENT_RECOVER_V1"
_DEAD = "SESSION_CLEAR_ORIGINAL_CONNECTION_DEAD_V1"
_FAIL = "SESSION_CLEAR_FAIL_RECOVERABLE_V1"
_REPAIR = "SESSION_CLEAR_REPAIR_RESUME_V1"
_EXTERNAL_PENDING = "SESSION_CLEAR_EXTERNAL_STATE_RECOVERY_PENDING_V1"
_EXTERNAL_APPLIED = "SESSION_CLEAR_EXTERNAL_STATE_AUTHORITY_V1"
_RUN_CANCEL = "RUN_CANCEL_REQUEST_V1"
_ADVANCE_STAGES = {
    "SESSION_CLOSE_PREPARE", "SESSION_CLOSE_FINALIZE", "RUN_CANCEL_DRAIN", "ARCHIVE", "SWEEP", "REPLAY", "COMPLETE",
}
_CLEAR_STAGES = {
    _BEGIN: {"BEGIN"}, _ADVANCE: _ADVANCE_STAGES, _RECOVER: {"RECOVERY_LEASE"}, _DEAD: {"CONNECTION_DEAD"},
    _FAIL: {"FAIL_RECOVERABLE"}, _REPAIR: {"REPAIR_RESUME"},
}
_EXTERNAL = {_EXTERNAL_PENDING: "RECOVERY_PENDING", _EXTERNAL_APPLIED: "EXTERNAL_STATE_AUTHORITY_APPLIED"}
_CLEAR_PURPOSES = {
    "SESSION_CANCEL": ("ONLINE_PRESENT", "HOST_RUNTIME", "SESSION_CLOSE_AND_PURGE"),
    "HISTORY_CLEAR": ("ONLINE_PRESENT", "HOST_RUNTIME", "SESSION_HISTORY_CLEAR"),
    "INTERACTIVE_NEW_SESSION": ("REPLACEMENT_PRESENT_OR_ABSENT", "CLI", "SESSION_REBIND_PURGE"),
    "WECHAT_UNINSTALL": ("MAINTENANCE_PRESENT_OR_ABSENT", "WECHAT_SERVICE_MANAGER", "SESSION_UNINSTALL_PURGE"),
}
_DEATH_REASONS = {"TRANSPORT_CLOSED", "FATAL_CHANNEL", "CHECKIN_REVOKED", "BROKER_BOOT_REPLACED"}
_FAILED_STAGES = _ADVANCE_STAGES | {"CONNECTION_DEAD", "RECOVERY_LEASE"}
_CLEAR_ALWAYS = (
    _Key.CLEANUP_REQUEST_ID, _Key.CLEANUP_SESSION_ID, _Key.CLEANUP_GENERATION, _Key.CLEANUP_AUTHORITY_MODE,
    _Key.CLEANUP_PURPOSE, _Key.CLEANUP_SESSION_INCARNATION, _Key.CLEANUP_ROW_VERSION_BEFORE,
    _Key.CLEANUP_ROW_VERSION_AFTER, _Key.CLEANUP_PEER_CLASS, _Key.CLEANUP_CAPABILITY,
    _Key.CLEANUP_PRECONDITION_SHA256, _Key.CLEANUP_AUTHORITY_SHA256, _Key.CLEANUP_ORIGINAL_CALLER_INSTANCE_ID,
    _Key.CLEANUP_ORIGINAL_CONNECTION_GENERATION, _Key.CLEANUP_STAGE, _Key.CLEANUP_STAGE_VERSION,
    _Key.CLEANUP_STAGE_RESULT_ROOT_SHA256,
    _Key.CLEANUP_ORIGINAL_CONNECTION_STATE, _Key.CLEANUP_RECOVERY_ENQUEUE_GENERATION,
)
_EXTERNAL_ALWAYS = (
    _Key.CLEANUP_REQUEST_ID, _Key.CLEANUP_PURPOSE, _Key.CLEANUP_PEER_CLASS, _Key.CLEANUP_CAPABILITY,
    _Key.CLEANUP_AUTHORITY_SHA256, _Key.CLEANUP_STAGE, _Key.CLEANUP_STAGE_VERSION,
    _Key.CLEANUP_STAGE_RESULT_ROOT_SHA256, _Key.CLEANUP_EXTERNAL_STATE_IDENTITY_SHA256,
    _Key.CLEANUP_TRACKED_SESSION_COUNT, _Key.CLEANUP_TRACKED_SESSION_ROOT_SHA256,
    _Key.CLEANUP_COMPLETE_INTENT_COUNT, _Key.CLEANUP_COMPLETE_INTENT_ROOT_SHA256,
    _Key.CLEANUP_TRACKED_COMPLETE_PAIR_ROOT_SHA256,
)
_TOKEN_KEYS = (_Key.CLEANUP_STATUS_TOKEN_ID, _Key.CLEANUP_STATUS_TOKEN_SHA256)
_TOKEN_KINDS = {(_BEGIN, "BEGIN"): 1, (_FAIL, "FAIL_RECOVERABLE"): 2,
                (_REPAIR, "REPAIR_RESUME"): 3, (_ADVANCE, "COMPLETE"): 4}


def _require(condition: bool) -> None:
    """校验闭合条件。

    Args:
        condition: 已按原字段计算的约束。
    Returns:
        无。
    Raises:
        HostStoreOperationReceiptSchemaError: 条件不成立。
    """
    if not condition:
        raise HostStoreOperationReceiptSchemaError()


def _validate_scalar(value: HostStoreReceiptScalarV1, spec: _Field) -> None:
    """验证单一 wire 原值的类型和有界表示。

    Args:
        value: 保持 wire 类型的值。
        spec: 对应字段的冻结定义。
    Returns:
        无。
    Raises:
        HostStoreOperationReceiptSchemaError: 标量类型、编码或长度非法。
    """
    if value is None:
        _require(spec.nullable)
        return
    if spec.kind is _Kind.UINT and type(value) is int:
        _require(spec.minimum <= value <= spec.maximum)
        return
    if spec.kind in (_Kind.BYTES, _Kind.DIGEST) and type(value) is bytes:
        _require(spec.minimum <= len(value) <= spec.maximum)
        return
    if spec.kind in (_Kind.TEXT, _Kind.REVISION) and type(value) is str:
        try:
            length = len(value.encode("utf-8"))
        except UnicodeError:
            raise HostStoreOperationReceiptSchemaError() from None
        _require(spec.minimum <= length <= spec.maximum)
        if spec.kind is _Kind.REVISION:
            _require(_LOWER_HEX32.fullmatch(value) is not None)
        return
    raise HostStoreOperationReceiptSchemaError()


def _cancel_applied_scope(fields: Sequence[HostStoreReceiptScalarV1]) -> bool:
    """确认已校验前缀是否对应唯一允许扩容的回执分支。

    Args:
        fields: 至少已严格校验至 result_code 的有序原字段。
    Returns:
        精确 RUN_CANCEL_REQUEST_V1/1/MUTATION/APPLIED 时为真。
    Raises:
        无。调用方确保索引完整。
    """
    return (
        fields[_Key.OPERATION_ID] == _RUN_CANCEL
        and fields[_Key.OPERATION_VERSION] == _RUN_CANCEL_APPLIED_VERSION
        and fields[_Key.OPERATION_CLASS] == "MUTATION"
        and fields[_Key.RESULT_CODE] == "APPLIED"
    )


def _has_extended_result(fields: Sequence[HostStoreReceiptScalarV1]) -> bool:
    """识别必须采用新容量合同的已验证结果。

    Args:
        fields: 含原 canonical_result_bytes 的完整回执字段。
    Returns:
        原结果大于旧 cap 时为真。
    Raises:
        无。
    """
    result = fields[_Key.CANONICAL_RESULT_BYTES]
    return type(result) is bytes and len(result) > _MAX_RESULT_BYTES


def _validate_result(fields: tuple[HostStoreReceiptScalarV1, ...]) -> None:
    """验证小结果原合同或唯一扩容分支的有界原字节与摘要。

    Args:
        fields: 原 Body，扩容授权前缀字段已做标量校验。
    Returns:
        无。
    Raises:
        HostStoreOperationReceiptSchemaError: 长度、分支或扩容摘要失配。
    """
    result = fields[_Key.CANONICAL_RESULT_BYTES]
    if type(result) is bytes and len(result) > _MAX_RESULT_BYTES:
        _require(
            _cancel_applied_scope(fields)
            and len(result) <= _MAX_CANCEL_APPLIED_RESULT_BYTES
            and result.startswith(_CANCEL_APPLIED_EXTENDED_PREFIX)
            and sha256(result).digest() == fields[_Key.RESULT_SHA256],
        )
        return
    _validate_scalar(result, _FIELDS[_Key.CANONICAL_RESULT_BYTES])


def _receipt_cap(fields: tuple[HostStoreReceiptScalarV1, ...]) -> int:
    """返回已验 Body 的实际物理 wrapper 上界。

    Args:
        fields: 严格验证过的完整 Body。
    Returns:
        该分支唯一适用的旧或扩容上界。
    Raises:
        无。
    """
    return _MAX_CANCEL_APPLIED_RECEIPT_BYTES if _has_extended_result(fields) else _MAX_RECEIPT_BYTES


def _match_presence(
    fields: tuple[HostStoreReceiptScalarV1, ...], first: _Key, last: _Key,
    required: tuple[_Key, ...], optional: tuple[_Key, ...] = (),
) -> None:
    """校验指定投影恰好保存该分支的必填值及允许的可空值。

    Args:
        fields: 已逐字段验证的完整 Body。
        first: 分支开始键。
        last: 分支结束键（包含）。
        required: 必须为非空的键。
        optional: 分支内可为非空的键。
    Returns:
        无。
    Raises:
        HostStoreOperationReceiptSchemaError: 必填缺失或保存了不适用的事实。
    """
    present = {ordinal for ordinal in range(first, last + 1) if fields[ordinal] is not None}
    _require(set(required) <= present <= set(required) | set(optional))


def _check_mutation_authority(
    fields: tuple[HostStoreReceiptScalarV1, ...], *, archive: bool,
) -> tuple[_Key, ...]:
    """选择 archive 或 advance 的精确原调用者/恢复者非空投影。

    Args:
        fields: 回执的 Body 值。
        archive: 为真时检查 archive authority，其余检查 advance authority。
    Returns:
        此 authority 在当前分支必须存在的物理键。
    Raises:
        HostStoreOperationReceiptSchemaError: authority 分支不合法。
    """
    if archive:
        kind, build = _Key.CLEANUP_ARCHIVE_MUTATION_AUTHORITY_KIND, _Key.CLEANUP_ARCHIVE_MUTATION_OWNER_BUILD_SHA256
        original = (_Key.CLEANUP_ARCHIVE_MUTATION_ORIGINAL_CALLER_INSTANCE_ID,
                    _Key.CLEANUP_ARCHIVE_MUTATION_ORIGINAL_CONNECTION_GENERATION)
        recovery = (_Key.CLEANUP_ARCHIVE_MUTATION_RECOVERY_LEASE_ID, _Key.CLEANUP_ARCHIVE_MUTATION_RECOVERY_FENCE)
    else:
        kind, build = _Key.CLEANUP_ADVANCE_AUTHORITY_KIND, _Key.CLEANUP_ADVANCE_OWNER_BUILD_SHA256
        original = (_Key.CLEANUP_ADVANCE_ORIGINAL_CALLER_INSTANCE_ID, _Key.CLEANUP_ADVANCE_ORIGINAL_CONNECTION_GENERATION)
        recovery = (_Key.CLEANUP_ADVANCE_RECOVERY_LEASE_ID, _Key.CLEANUP_ADVANCE_RECOVERY_FENCE)
    choice = fields[kind]
    _require(choice in ("ORIGINAL_ONLINE_CALLER", "HOST_CLEAR_RECOVERY_WORKER"))
    return kind, build, *(original if choice == "ORIGINAL_ONLINE_CALLER" else recovery)


def _singular_stage_fields(
    fields: tuple[HostStoreReceiptScalarV1, ...], stage: str, purpose: str,
) -> tuple[_Key, ...]:
    """校验单 session 的各阶段额外物理列。

    Args:
        fields: 完整的已验证 wire 标量。
        stage: 当前原生阶段。
        purpose: 原 session intent 用途。
    Returns:
        此分支必须存在的额外键。
    Raises:
        HostStoreOperationReceiptSchemaError: 阶段值或组合不符合原合同。
    """
    keys: list[_Key] = []
    if purpose == "SESSION_CANCEL" and stage in ("BEGIN", "RECOVERY_LEASE", "RUN_CANCEL_DRAIN"):
        keys.extend((_Key.CLEANUP_ACTIVE_RUN_MEMBER_COUNT, _Key.CLEANUP_ACTIVE_RUN_MEMBERS_ROOT_SHA256))
    if stage in ("SESSION_CLOSE_PREPARE", "SESSION_CLOSE_FINALIZE"):
        keys.append(_Key.CLEANUP_CLOSE_BARRIER_ID)
    if stage == "SESSION_CLOSE_FINALIZE":
        keys.extend((_Key.CLEANUP_SNAPSHOT_LOCATOR, _Key.CLEANUP_SNAPSHOT_SHA256))
    if stage in ("SESSION_CLOSE_FINALIZE", "ARCHIVE"):
        keys.extend(_check_mutation_authority(fields, archive=False))
    if stage == "RUN_CANCEL_DRAIN":
        count, active = fields[_Key.CLEANUP_CANCELLED_RUN_COUNT], fields[_Key.CLEANUP_ACTIVE_RUN_MEMBER_COUNT]
        _require(purpose == "SESSION_CANCEL" and type(count) is int and type(active) is int and count <= active)
        keys.extend((_Key.CLEANUP_CANCELLED_RUN_COUNT, _Key.CLEANUP_CANCELLED_RUN_MANIFEST_ROOT_SHA256))
    if stage == "SWEEP":
        keys.extend((_Key.CLEANUP_PENDING_TURN_DELETED_COUNT, _Key.CLEANUP_PENDING_TURN_ROOT_SHA256,
                     _Key.CLEANUP_REPLY_OUTBOX_DELETED_COUNT, _Key.CLEANUP_REPLY_OUTBOX_ROOT_SHA256))
    if stage == "RECOVERY_LEASE":
        keys.extend((_Key.CLEANUP_RECOVERY_LEASE_ID, _Key.CLEANUP_RECOVERY_FENCE,
                     _Key.CLEANUP_RECOVERY_OWNER_BUILD_SHA256, _Key.CLEANUP_RECOVERY_EXPIRES_AT_UTC_US))
    if stage == "ARCHIVE":
        _require(purpose == "HISTORY_CLEAR")
        _require(fields[_Key.CLEANUP_ARCHIVE_REVISION_BEFORE] != fields[_Key.CLEANUP_ARCHIVE_REVISION_AFTER])
        _require(fields[_Key.CLEANUP_ARCHIVE_PRIOR_ROOT_SHA256] != fields[_Key.CLEANUP_ARCHIVE_NEW_ROOT_SHA256])
        keys.extend((_Key.CLEANUP_ARCHIVE_RECEIPT_ID, _Key.CLEANUP_ARCHIVE_RECEIPT_VERSION,
                     _Key.CLEANUP_ARCHIVE_REVISION_AFTER, _Key.CLEANUP_ARCHIVE_PRIOR_ROOT_SHA256,
                     _Key.CLEANUP_ARCHIVE_NEW_ROOT_SHA256, _Key.CLEANUP_ARCHIVE_RECEIPT_SHA256,
                     _Key.CLEANUP_ARCHIVE_FULL_FILE_SHA256))
        keys.extend(_check_mutation_authority(fields, archive=True))
    if stage in ("FAIL_RECOVERABLE", "REPAIR_RESUME"):
        _require(fields[_Key.CLEANUP_FAILED_STAGE] in _FAILED_STAGES)
        keys.extend((_Key.CLEANUP_FAILURE_CODE, _Key.CLEANUP_FAILURE_DIGEST_SHA256, _Key.CLEANUP_FAILED_STAGE,
                     _Key.CLEANUP_FAILURE_RECEIPT_IDENTITY_SHA256, _Key.CLEANUP_FAILED_AT_UTC_US))
    if stage == "REPAIR_RESUME":
        _require((fields[_Key.CLEANUP_REPAIR_PEER_CLASS], fields[_Key.CLEANUP_REPAIR_CAPABILITY])
                 == ("CLI", "SESSION_CLEAR_REPAIR_RESUME"))
        keys.extend((_Key.CLEANUP_HUMAN_REPAIR_RECEIPT_ID, _Key.CLEANUP_HUMAN_REPAIR_RECEIPT_SHA256,
                     _Key.CLEANUP_REPAIR_PEER_CLASS, _Key.CLEANUP_REPAIR_CAPABILITY))
    return tuple(keys)


def _validate_session_fields(
    fields: tuple[HostStoreReceiptScalarV1, ...], operation: str, outcome: str,
) -> None:
    """校验普通、单 session 或聚合 session 的闭合可空字段。

    Args:
        fields: 完整的已验证 wire 标量。
        operation: 回执原操作名。
        outcome: 回执原结果码。
    Returns:
        无。
    Raises:
        HostStoreOperationReceiptSchemaError: 可空矩阵或字段关系失配。
    """
    first, last = _Key.CLEANUP_REQUEST_ID, _Key.CLEANUP_REPAIR_CAPABILITY
    stage = fields[_Key.CLEANUP_STAGE]
    purpose = fields[_Key.CLEANUP_PURPOSE]
    peer = fields[_Key.CLEANUP_PEER_CLASS]
    capability = fields[_Key.CLEANUP_CAPABILITY]
    version = fields[_Key.CLEANUP_STAGE_VERSION]
    if operation in _EXTERNAL:
        if type(purpose) is not str or purpose not in ("INTERACTIVE_NEW_SESSION", "WECHAT_UNINSTALL"):
            raise HostStoreOperationReceiptSchemaError()
        _require((peer, capability) == _CLEAR_PURPOSES[purpose][1:])
        _require((stage, version) == (_EXTERNAL[operation], 1))
        tracked, complete = fields[_Key.CLEANUP_TRACKED_SESSION_COUNT], fields[_Key.CLEANUP_COMPLETE_INTENT_COUNT]
        _require(type(tracked) is int and type(complete) is int and complete <= tracked)
        if operation == _EXTERNAL_PENDING:
            _require(outcome == "RECOVERY_PENDING" and complete != tracked)
        else:
            _require(outcome in ("APPLIED", "IDEMPOTENT") and complete == tracked)
        _match_presence(fields, first, last, _EXTERNAL_ALWAYS)
        return
    if operation not in _CLEAR_STAGES:
        _match_presence(fields, first, last, ())
        return
    if type(purpose) is not str or purpose not in _CLEAR_PURPOSES or type(stage) is not str:
        raise HostStoreOperationReceiptSchemaError()
    _require((fields[_Key.CLEANUP_AUTHORITY_MODE], peer, capability) == _CLEAR_PURPOSES[purpose])
    _require(stage in _CLEAR_STAGES[operation])
    version_before, version_after = fields[_Key.CLEANUP_ROW_VERSION_BEFORE], fields[_Key.CLEANUP_ROW_VERSION_AFTER]
    _require(type(version_before) is int and version_after == version_before + 1)
    if stage == "RECOVERY_LEASE":
        _require(version == fields[_Key.CLEANUP_RECOVERY_FENCE])
    elif stage in ("FAIL_RECOVERABLE", "REPAIR_RESUME"):
        _require(version == version_after and outcome == ("FAILED_RECOVERABLE" if stage == "FAIL_RECOVERABLE" else "REPAIR_RESUMED"))
    else:
        _require(version == 1)
    required = _CLEAR_ALWAYS + _singular_stage_fields(fields, stage, purpose)
    connection = fields[_Key.CLEANUP_ORIGINAL_CONNECTION_STATE], fields[_Key.CLEANUP_RECOVERY_ENQUEUE_GENERATION]
    if stage == "BEGIN" or (operation not in (_DEAD, _RECOVER) and connection == ("LIVE", 0)):
        _require(connection == ("LIVE", 0))
    else:
        _require(connection == ("DISCONNECTED", 1) and fields[_Key.CLEANUP_CONNECTION_DEATH_REASON] in _DEATH_REASONS)
        required += (_Key.CLEANUP_CONNECTION_DEATH_REASON, _Key.CLEANUP_CONNECTION_DEATH_SHA256)
    if (operation, stage) in _TOKEN_KINDS:
        required += _TOKEN_KEYS
    if stage == "COMPLETE":
        required += (_Key.CLEANUP_STATUS_TOKEN_RETENTION_EXPIRES_AT_UTC_US,)
    optional = (_Key.CLEANUP_ARCHIVE_REVISION_BEFORE,) if stage == "ARCHIVE" else ()
    _match_presence(fields, first, last, required, optional)


def _validate_branches(fields: tuple[HostStoreReceiptScalarV1, ...]) -> None:
    """校验一条回执的严格物理分支、相邻 epoch 和取消字段。

    Args:
        fields: 完整的已验证 wire 标量。
    Returns:
        无。
    Raises:
        HostStoreOperationReceiptSchemaError: 相邻身份或分支失配。
    """
    prior, post, ordinal = (fields[_Key.PRE_WRITER_EPOCH], fields[_Key.POST_WRITER_EPOCH], fields[_Key.RECEIPT_ORDINAL])
    _require(type(prior) is int and post == ordinal == prior + 1)
    operation, outcome = fields[_Key.OPERATION_ID], fields[_Key.RESULT_CODE]
    if type(operation) is not str or type(outcome) is not str:
        raise HostStoreOperationReceiptSchemaError()
    classification = fields[_Key.OPERATION_CLASS]
    transform = fields[_Key.TRANSFORM_ID: _Key.TRANSFORM_BITMAP_AFTER + 1]
    has_transform = transform[0] is not None
    _require(all(value is not None for value in transform) if has_transform else all(value is None for value in transform))
    if classification == "ADMIN":
        if has_transform:
            _require(outcome in ("TRANSFORM_APPLIED", "TRANSFORM_NOOP"))
        else:
            _require(outcome == "INITIALIZED")
    elif classification == "INTERNAL":
        _require(not has_transform and outcome in ("ROTATION_PREPARED", "ROTATION_FINALIZED"))
    else:
        _require(classification == "MUTATION" and not has_transform and outcome in (
            "APPLIED", "IDEMPOTENT", "NO_ROW_CHANGED", "RECOVERY_PENDING", "FAILED_RECOVERABLE", "REPAIR_RESUMED",
        ))
    if operation in _CLEAR_STAGES or operation in _EXTERNAL or operation == _RUN_CANCEL:
        _require(classification == "MUTATION")
    _validate_session_fields(fields, operation, outcome)
    first, last = _Key.RUN_CANCEL_RUN_ID, _Key.RUN_CANCEL_ROW_VERSION_AFTER
    if operation != _RUN_CANCEL:
        _match_presence(fields, first, last, ())
        return
    required = (_Key.RUN_CANCEL_RUN_ID, _Key.RUN_CANCEL_REQUEST_ID, _Key.RUN_CANCEL_ROW_VERSION_AFTER)
    first_request = (_Key.RUN_CANCEL_FIRST_REQUEST_ID,)
    if outcome == "NO_ROW_CHANGED":
        _match_presence(fields, first, last, required, first_request)
    else:
        _require(outcome in ("APPLIED", "IDEMPOTENT"))
        _match_presence(fields, first, last, required + first_request)


def _head(major: int, value: int) -> bytes:
    """编码 RFC8949 最短整数或容器头。

    Args:
        major: 无符号、字符串或 map 的 CBOR 大类。
        value: 已验边界的整数或长度。
    Returns:
        最短头字节。
    Raises:
        OverflowError: 内部值不在 uint64 范围内。
    """
    prefix = major << 5
    if value < 24:
        return bytes((prefix | value,))
    for info, width in ((24, 1), (25, 2), (26, 4), (27, 8)):
        if value < 1 << (width * 8):
            return bytes((prefix | info,)) + value.to_bytes(width, "big")
    raise OverflowError


def _value_parts(value: HostStoreReceiptScalarV1) -> tuple[bytes, ...]:
    """返回规范单个标量的短头和原 payload。

    Args:
        value: 已校验标量。
    Returns:
        不复制原 BLOB 的确定性 CBOR 片段。
    Raises:
        无。
    """
    if value is None:
        return (b"\xf6",)
    if type(value) is int:
        return (_head(0, value),)
    if type(value) is bytes:
        return (_head(2, len(value)), value)
    raw = cast(str, value).encode("utf-8")
    return _head(3, len(raw)), raw


def _encode_value(value: HostStoreReceiptScalarV1) -> bytes:
    """编码一个已核验的确定性 CBOR 标量。

    Args:
        value: 已校验标量。
    Returns:
        实际规范 CBOR 字节。
    Raises:
        无。
    """
    return b"".join(_value_parts(value))


def _map_parts(values: tuple[HostStoreReceiptScalarV1, ...]) -> Iterator[bytes]:
    """依次生成显式整数键 map 的规范片段。

    Args:
        values: 按冻结键序排列的原值。
    Yields:
        顺序 CBOR 头、键和原值片段。
    Raises:
        无。
    """
    yield _head(5, len(values))
    for index, value in enumerate(values):
        yield _head(0, index)
        yield from _value_parts(value)


def _encode_map(values: tuple[HostStoreReceiptScalarV1, ...]) -> bytes:
    """统一编码 Body、索引成员和其它原有位置整数键 map。

    Args:
        values: 对应原有整数键次序的已校验字段。
    Returns:
        完整确定性 CBOR map。
    Raises:
        无。
    """
    return b"".join(_map_parts(values))


class _Reader:
    """只读取回执所需有限 CBOR 形状的严格最短读器。"""

    def __init__(self, raw: bytes) -> None:
        """绑定仅供本次解析的原始字节。

        Args:
            raw: 在公开入口已验证容量的 bytes。
        Returns:
            无。
        Raises:
            无。
        """
        self.raw = raw
        self.offset = 0
        self.limit = len(raw)

    def take(self, count: int) -> bytes:
        """读取接下来确定长度的原子区段。

        Args:
            count: 有界的长度。
        Returns:
            原始区段，不做解码。
        Raises:
            HostStoreOperationReceiptSchemaError: 输入截断。
        """
        end = self.offset + count
        _require(end <= self.limit)
        value = self.raw[self.offset:end]
        self.offset = end
        return value

    def argument(self, initial: int) -> int:
        """读取 RFC8949 最短形态的大小或无符号整数。

        Args:
            initial: 已读取的第一个字节。
        Returns:
            无符号整数。
        Raises:
            HostStoreOperationReceiptSchemaError: 不定长度、保留或非最短表示。
        """
        info = initial & 31
        if info < 24:
            return info
        widths = (1, 2, 4, 8)
        minimum = (24, 256, 65_536, 4_294_967_296)
        _require(info < 28)
        index = info - 24
        value = int.from_bytes(self.take(widths[index]), "big")
        _require(value >= minimum[index])
        return value

    def expect(self, major: int, value: int) -> None:
        """读取并匹配一个精确整数键或容器大小。

        Args:
            major: 期待的大类。
            value: 唯一合法的键值或元素计数。
        Returns:
            无。
        Raises:
            HostStoreOperationReceiptSchemaError: 形状、顺序或长度失配。
        """
        initial = self.take(1)[0]
        _require(initial >> 5 == major and self.argument(initial) == value)

    def scalar(self, spec: _Field, *, extend_result: bool = False) -> HostStoreReceiptScalarV1:
        """先验证字面类型/大小及扩容前缀，才读取有界标量。

        Args:
            spec: 当前原字段的固定类型和长度。
            extend_result: 仅已验证 RUN_CANCEL APPLIED 的结果字段为真。
        Returns:
            原 uint、tstr、bstr 或 null。
        Raises:
            HostStoreOperationReceiptSchemaError: 声明长度、类型、范围或 UTF-8 非法。
        """
        initial = self.take(1)[0]
        if initial == 0xF6:
            _require(spec.nullable)
            return None
        expected_major = 0
        if spec.kind in (_Kind.BYTES, _Kind.DIGEST):
            expected_major = 2
        elif spec.kind in (_Kind.TEXT, _Kind.REVISION):
            expected_major = 3
        _require(initial >> 5 == expected_major)
        size = self.argument(initial)
        cap = _MAX_CANCEL_APPLIED_RESULT_BYTES if extend_result else spec.maximum
        _require(spec.minimum <= size <= cap)
        if expected_major == 0:
            return size
        if size > spec.maximum:
            end = self.offset + size
            _require(end <= self.limit and self.raw.startswith(_CANCEL_APPLIED_EXTENDED_PREFIX, self.offset, end))
        raw = self.take(size)
        if expected_major == 2:
            return raw
        try:
            return raw.decode("utf-8")
        except UnicodeError:
            raise HostStoreOperationReceiptSchemaError() from None


@dataclass(frozen=True, slots=True)
class HostStoreOperationReceiptBodyV1:
    """唯一的整数键0..102及其验证过的不可变原标量。"""

    fields: tuple[HostStoreReceiptScalarV1, ...] = field(repr=False)

    def __post_init__(self) -> None:
        """验证闭合形状、标量和物理分支。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreOperationReceiptSchemaError: 违反回执结构或原 DDL 分支。
        """
        _require(type(self.fields) is tuple and len(self.fields) == len(_FIELDS))
        for key, (value, spec) in enumerate(zip(self.fields, _FIELDS, strict=True)):
            if key == _Key.CANONICAL_RESULT_BYTES:
                _validate_result(self.fields)
            else:
                _validate_scalar(value, spec)
        _validate_branches(self.fields)


def _hash_body(fields: tuple[HostStoreReceiptScalarV1, ...]) -> str:
    """从不复制原 BLOB 的规范片段重算原 Body 摘要。

    Args:
        fields: 已严格校验且采用 canonical key 顺序的 Body。
    Returns:
        原域小写 SHA-256。
    Raises:
        HostStoreOperationReceiptSchemaError: 该回执结构长度越界。
    """
    parts = tuple(_map_parts(fields))
    size = _measured_wrapper_size(fields, parts) - _RECEIPT_WRAPPER_OVERHEAD
    digest = sha256(_BODY_DOMAIN)
    digest.update(size.to_bytes(8, "big"))
    for part in parts:
        digest.update(part)
    return digest.hexdigest()


def _measured_wrapper_size(
    fields: tuple[HostStoreReceiptScalarV1, ...], parts: Iterable[bytes] | None = None,
) -> int:
    """从实际编码片段度量完整 wrapper，无需构建第二份大结果。

    Args:
        fields: 已验证完整 Body。
        parts: 本次已生成的相同 canonical Body 片段，缺省时直接度量。
    Returns:
        实际规范 wrapper 的完整字节数。
    Raises:
        HostStoreOperationReceiptSchemaError: 实测字节越界。
    """
    actual_parts = _map_parts(fields) if parts is None else parts
    size = sum(map(len, actual_parts)) + _RECEIPT_WRAPPER_OVERHEAD
    _require(_MIN_RECEIPT_BYTES <= size <= _receipt_cap(fields))
    return size


@dataclass(frozen=True, slots=True)
class HostStoreOperationReceiptV1:
    """Body 与经过校验的独立摘要。"""

    body: HostStoreOperationReceiptBodyV1
    receipt_sha256: str

    def __post_init__(self) -> None:
        """要求摘要与 Body 的唯一规范前像一致。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreOperationReceiptSchemaError: Body 类型或摘要失配。
        """
        _require(type(self.body) is HostStoreOperationReceiptBodyV1)
        _require(
            type(self.receipt_sha256) is str
            and self.receipt_sha256 == _hash_body(self.body.fields)
        )


@dataclass(frozen=True, slots=True)
class HostStoreReceiptIndexMembersV1:
    """单条回执适用的三个规范 archive index 成员。"""

    identity: bytes = field(repr=False)
    operation: bytes | None = field(repr=False)
    status: bytes | None = field(repr=False)


def _read_body(reader: _Reader) -> HostStoreOperationReceiptBodyV1:
    """读完整的原 Body map 和精确整数键。

    Args:
        reader: 已持有有界输入的规范读器。
    Returns:
        验证过的完整 Body。
    Raises:
        HostStoreOperationReceiptSchemaError: 键或字段失配。
    """
    reader.expect(5, len(_FIELDS))
    values: list[HostStoreReceiptScalarV1] = []
    for ordinal, spec in enumerate(_FIELDS):
        reader.expect(0, ordinal)
        extend_result = ordinal == _Key.CANONICAL_RESULT_BYTES and _cancel_applied_scope(values)
        values.append(reader.scalar(spec, extend_result=extend_result))
    return HostStoreOperationReceiptBodyV1(tuple(values))


def _read_receipt(reader: _Reader) -> HostStoreOperationReceiptV1:
    """从有限读器消费一个完整 A0 wrapper。

    Args:
        reader: 当前回执所在的有界原字节。
    Returns:
        已重算 Body 摘要的回执。
    Raises:
        HostStoreOperationReceiptSchemaError: 结构、字段或摘要漂移。
    """
    start = reader.offset
    limit = reader.limit
    reader.limit = min(limit, start + _MAX_CANCEL_APPLIED_RECEIPT_BYTES)
    try:
        reader.expect(5, 2)
        reader.expect(0, 0)
        body = _read_body(reader)
        reader.expect(0, 1)
        reader.expect(2, 32)
        digest = reader.take(32)
        _require(_MIN_RECEIPT_BYTES <= reader.offset - start <= _receipt_cap(body.fields))
        return HostStoreOperationReceiptV1(body, digest.hex())
    finally:
        reader.limit = limit


def _operation_member(fields: tuple[HostStoreReceiptScalarV1, ...], digest: bytes) -> bytes | None:
    """序列化 CLEAR_STAGE、EXTERNAL_STATE 或 RUN_CANCEL 的适用分支。

    Args:
        fields: 已验证的源 Body 标量。
        digest: 已确认的 32 字节回执摘要。
    Returns:
        适用索引的规范字节或 None。
    Raises:
        UnicodeError 或 OverflowError: 内部值绕过字段校验。
    """
    ordinal = fields[_Key.RECEIPT_ORDINAL]
    if fields[_Key.OPERATION_ID] == _RUN_CANCEL:
        return _encode_map((
            1, 3, fields[_Key.RUN_CANCEL_RUN_ID], fields[_Key.RUN_CANCEL_REQUEST_ID],
            fields[_Key.RUN_CANCEL_FIRST_REQUEST_ID], fields[_Key.RESULT_CODE],
            fields[_Key.RUN_CANCEL_ROW_VERSION_AFTER], ordinal, digest,
        ))
    if fields[_Key.OPERATION_ID] in _EXTERNAL:
        return _encode_map((
            1, 2, fields[_Key.CLEANUP_EXTERNAL_STATE_IDENTITY_SHA256], fields[_Key.CLEANUP_PEER_CLASS],
            fields[_Key.CLEANUP_PURPOSE], fields[_Key.CLEANUP_CAPABILITY],
            fields[_Key.CLEANUP_TRACKED_COMPLETE_PAIR_ROOT_SHA256], fields[_Key.CLEANUP_STAGE_VERSION], ordinal, digest,
        ))
    if fields[_Key.OPERATION_ID] in _CLEAR_STAGES:
        return _encode_map((
            1, 1, fields[_Key.CLEANUP_SESSION_ID], fields[_Key.CLEANUP_SESSION_INCARNATION],
            fields[_Key.CLEANUP_GENERATION], fields[_Key.CLEANUP_STAGE], fields[_Key.CLEANUP_STAGE_VERSION], ordinal, digest,
        ))
    return None


def _status_member(receipt: HostStoreOperationReceiptV1, begin: HostStoreOperationReceiptV1 | None) -> bytes | None:
    """序列化 BEGIN 或准确链接原 BEGIN 的状态索引。

    Args:
        receipt: 本次完整回执。
        begin: 续接所对应、已验证的原 BEGIN 回执。
    Returns:
        规范状态索引或 None。
    Raises:
        HostStoreOperationReceiptSchemaError: BEGIN 缺失、意外出现或身份不一致。
    """
    fields = receipt.body.fields
    operation, stage = fields[_Key.OPERATION_ID], fields[_Key.CLEANUP_STAGE]
    kind = _TOKEN_KINDS.get((operation, stage)) if type(operation) is str and type(stage) is str else None
    if kind is None:
        _require(begin is None)
        return None
    if kind == 1:
        _require(begin is None)
        origin = receipt
        status_ordinal = status_digest = None
    else:
        if type(begin) is not HostStoreOperationReceiptV1:
            raise HostStoreOperationReceiptSchemaError()
        origin = begin
        prior = begin.body.fields
        _require(prior[_Key.OPERATION_ID] == _BEGIN and prior[_Key.CLEANUP_STAGE] == "BEGIN")
        status_ordinal, begin_ordinal = fields[_Key.RECEIPT_ORDINAL], prior[_Key.RECEIPT_ORDINAL]
        _require(type(begin_ordinal) is int and type(status_ordinal) is int and begin_ordinal < status_ordinal)
        status_digest = bytes.fromhex(receipt.receipt_sha256)
    keys = (
        _Key.CLEANUP_STATUS_TOKEN_ID, _Key.CLEANUP_STATUS_TOKEN_SHA256, _Key.CLEANUP_SESSION_ID,
        _Key.CLEANUP_SESSION_INCARNATION, _Key.CLEANUP_GENERATION, _Key.CLEANUP_REQUEST_ID,
    )
    identity = tuple(fields[key] for key in keys)
    _require(identity == tuple(origin.body.fields[key] for key in keys))
    return _encode_map((
        1, kind, *identity, origin.body.fields[_Key.RECEIPT_ORDINAL], bytes.fromhex(origin.receipt_sha256),
        status_ordinal, status_digest, fields[_Key.CLEANUP_STATUS_TOKEN_RETENTION_EXPIRES_AT_UTC_US],
    ))


_ARCHIVE_TAG = b"HOST_STORE_RECEIPT_ARCHIVE_V1"
_ARCHIVE_DOMAINS = (
    b"DAYU_HOST_STORE_ARCHIVE_RECEIPTS_ARRAY_ROOT_V1\0",
    b"DAYU_HOST_STORE_ARCHIVE_IDENTITY_INDEX_ARRAY_ROOT_V1\0",
    b"DAYU_HOST_STORE_ARCHIVE_OPERATION_READBACK_ARRAY_ROOT_V1\0",
    b"DAYU_HOST_STORE_ARCHIVE_STATUS_TOKEN_ARRAY_ROOT_V1\0",
)
_SEGMENT_DOMAIN = b"DAYU_HOST_STORE_RECEIPT_SEGMENT_ROOT_V1\0"
_MAX_ARCHIVE_RECEIPTS = 65_536
_ARCHIVE_FIXED_BYTES = 178
_ARCHIVE_ARRAY_INVALID = "HOST_STORE_RECEIPT_ARCHIVE_ARRAY_ROOT_INVALID"
_ARCHIVE_INDEX_INVALID = "HOST_STORE_ARCHIVE_INDEX_ENCODING_INVALID"
_ARCHIVE_CAPACITY_INVALID = "HOST_STORE_RECEIPT_ARCHIVE_INDEX_CAPACITY_INVALID"
_ARCHIVE_CHAIN_INVALID = "HOST_STORE_RECEIPT_SEGMENT_CHAIN_INVALID"
_BOOT_IDENTITY_INVALID = "HOST_STORE_BOOT_IDENTITY_INVALID"
_CLOCK_BACKWARD = "HOST_STORE_CLOCK_BACKWARD"
_MAX_COMMITTED_UTC_US = 253_402_300_799_999_999
_ARCHIVE_LINEAGE_INVALID = "HOST_CLEAR_RECOVERY_TOKEN_ARCHIVE_LINEAGE_INVALID"
_ARCHIVE_RECEIPT_INCOMPLETE = "HOST_STORE_OPERATION_RECEIPT_BYTES_INCOMPLETE"
_PREPARE_ROTATION = "INTERNAL_PREPARE_RECEIPT_SEGMENT_ROTATION_V1"
_ZERO_HASH = bytes(32)
_ZERO_BOOT = bytes(16)
_TokenIdentity = tuple[HostStoreReceiptScalarV1, ...]
_UniqueKey = tuple[HostStoreReceiptScalarV1, ...]
_ArrayCounts = tuple[int, int, int, int]
_ArrayRoots = tuple[str, str, str, str]
_IndexGroups = tuple[list[bytes], list[bytes], list[bytes]]
_TOKEN_IDENTITY_KEYS = (
    _Key.CLEANUP_STATUS_TOKEN_ID, _Key.CLEANUP_STATUS_TOKEN_SHA256, _Key.CLEANUP_SESSION_ID,
    _Key.CLEANUP_SESSION_INCARNATION, _Key.CLEANUP_GENERATION, _Key.CLEANUP_REQUEST_ID,
)


class HostStoreReceiptArchiveError(ValueError):
    """归档校验失败，仅携带固定诊断。"""


@dataclass(frozen=True, slots=True)
class HostStoreReceiptArchiveByteCountsV1:
    """按 wrapper、索引与外层头分别测量的归档字节。"""

    receipt_member_bytes: int
    index_member_bytes: int
    envelope_bytes: int
    archive_bytes: int


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreReceiptArchiveCheckpointV1:
    """已选物理 SEALED 行的完整投影。"""

    segment_id: int
    first_receipt_ordinal: int
    last_receipt_ordinal: int
    receipt_count: int
    canonical_receipt_byte_count: int
    canonical_archive_index_byte_count: int
    canonical_archive_envelope_byte_count: int
    receipt_array_root_sha256: str
    prior_segment_sha256: str
    archived_head_receipt_sha256: str
    archive_content_sha256: str
    archive_byte_count: int
    archive_state: str
    sealed_at_utc_us: int
    segment_sha256: str


@dataclass(frozen=True, slots=True)
class _ReceiptSpan:
    """指向已核验归档中单条 wrapper 的原始跨度。"""

    start: int
    end: int


@dataclass(frozen=True, slots=True)
class _HistoryReceiptRef:
    """原索引核验过程中取得的单回执短定位。"""

    segment_id: int
    ordinal: int
    receipt_sha256: bytes
    operation: tuple[str, int, bytes] = field(repr=False)
    operation_class: str
    result_code: str
    post_manifest_sha256: bytes = field(repr=False)
    intent: tuple[str, int, int] | None = field(repr=False)
    begin_token_id: bytes | None = field(repr=False)


def _history_receipt_ref(receipt: HostStoreOperationReceiptV1) -> _HistoryReceiptRef:
    """从同一已核 A0 提取与原 identity、operation 和 status 索引一致的键。

    Args:
        receipt: 已经核验字节和索引语义的 A0。
    Returns:
        只包含短键、坐标和摘要的定位。
    Raises:
        无。原 A0 已确认字段形态。
    """
    fields = receipt.body.fields
    operation = cast(str, fields[_Key.OPERATION_ID])
    intent = None
    if operation in _CLEAR_STAGES:
        intent = (
            cast(str, fields[_Key.CLEANUP_SESSION_ID]), cast(int, fields[_Key.CLEANUP_SESSION_INCARNATION]),
            cast(int, fields[_Key.CLEANUP_GENERATION]),
        )
    token = fields[_Key.CLEANUP_STATUS_TOKEN_ID] if operation == _BEGIN else None
    return _HistoryReceiptRef(
        cast(int, fields[_Key.SEGMENT_ID]), cast(int, fields[_Key.RECEIPT_ORDINAL]),
        bytes.fromhex(receipt.receipt_sha256),
        (operation, cast(int, fields[_Key.OPERATION_VERSION]), cast(bytes, fields[_Key.SEMANTIC_KEY_SHA256])),
        cast(str, fields[_Key.OPERATION_CLASS]), cast(str, fields[_Key.RESULT_CODE]),
        cast(bytes, fields[_Key.POST_ACTIVATION_MANIFEST_SHA256]), intent, cast(bytes | None, token),
    )


@dataclass(frozen=True, slots=True)
class _ArchivedHistoryReceipt:
    """原 key8 wrapper 的唯一跨度及受证短索引。"""

    ref: _HistoryReceiptRef
    span: _ReceiptSpan


@dataclass(frozen=True, slots=True)
class _HistoryPrefixMeasure:
    """真实前驱和同段尾前独立计量。"""

    head: "_ChainHead"
    wrapper_bytes: int
    index_bytes: int
    operation_count: int
    status_count: int


@dataclass(frozen=True, slots=True)
class _SegmentSummary:
    """确定性归档外层、链头及独立实测值。"""

    segment_id: int
    first_receipt_ordinal: int
    last_receipt_ordinal: int
    array_counts: _ArrayCounts
    array_roots: _ArrayRoots
    prior_segment_sha256: str
    segment_sha256: str
    archived_head_receipt_sha256: str
    archive_content_sha256: str
    byte_counts: HostStoreReceiptArchiveByteCountsV1


@dataclass(frozen=True, slots=True)
class _SealedClockFacts:
    """从已封 archive 实际 receipt 顺序得到的局部时钟事实。"""

    first_utc_us: int
    last_utc_us: int
    utc_nondecreasing: bool
    boot_runs: tuple[bytes, ...] = field(repr=False)


@dataclass(frozen=True, slots=True)
class _ArchiveProof:
    """仅在完整 SEALED 比对之后签发的内存验证证据。"""

    source: bytes = field(repr=False)
    summary: _SegmentSummary
    last_boot_id: bytes
    clock_facts: _SealedClockFacts
    begin_spans: tuple[tuple[_TokenIdentity, _ReceiptSpan], ...] = field(repr=False)
    uniqueness_keys: frozenset[_UniqueKey] = field(repr=False)
    history: tuple[_ArchivedHistoryReceipt, ...] = field(repr=False)
    tail_prefix: _HistoryPrefixMeasure


@dataclass(frozen=True, slots=True)
class HostStoreReceiptArchiveSegmentV1:
    """规范归档字节、实测事实及可选 SEALED 核验证据。"""

    canonical_bytes: bytes = field(repr=False)
    segment_id: int
    first_receipt_ordinal: int
    last_receipt_ordinal: int
    receipt_count: int
    array_counts: _ArrayCounts
    array_roots: _ArrayRoots
    prior_segment_sha256: str
    segment_sha256: str
    archived_head_receipt_sha256: str
    archive_content_sha256: str
    byte_counts: HostStoreReceiptArchiveByteCountsV1
    _proof: _ArchiveProof | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True, slots=True, kw_only=True)
class HostStoreReceiptArchiveOpenStateV1:
    """从同一 OPEN writer 快照取得的容量和前驱。"""

    segment_id: int
    first_receipt_ordinal: int
    receipt_count: int
    canonical_receipt_byte_count: int
    canonical_archive_index_byte_count: int
    operation_member_count: int
    status_member_count: int
    prior_receipt_sha256: str
    prior_boot_id: bytes


@dataclass(frozen=True, slots=True)
class HostStoreReceiptArchiveCandidateV1:
    """为容量仲裁提供完整回执和适用的原始 BEGIN。"""

    receipt: HostStoreOperationReceiptV1
    begin: HostStoreOperationReceiptV1 | None = None


@dataclass(frozen=True, slots=True)
class HostStoreReceiptArchiveCapacityProjectionV1:
    """按前缀长度的实测总量与可接受最大前缀。"""

    actual_max_fit: int | None
    projected_totals: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class HostStoreReceiptArchiveVerifiedCapacityProjectionV1:
    """完整 OPEN 序列验证后的继任容量计算。"""

    actual_max_fit: int | None
    projected_totals: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class HostStoreReceiptArchiveWriterBootLineageV1:
    """已核对的持久 writer 头和原 boot 集合。"""

    writer_epoch: int
    receipt_chain_head_sha256: bytes
    boot_id: bytes = field(repr=False)
    last_committed_utc_us: int
    chain_boot_ids: frozenset[bytes] = field(repr=False)


@dataclass(frozen=True, slots=True)
class HostStoreReceiptArchiveVerifiedWriterOpenV1:
    """同一次实际持久前缀校验的历史与容量。"""

    lineage: HostStoreReceiptArchiveWriterBootLineageV1
    capacity: HostStoreReceiptArchiveVerifiedCapacityProjectionV1


class HostStoreReceiptArchiveSerializerV1:
    """共享的回执字节、索引成员和物理 readback 验证器。"""

    @staticmethod
    def encode_body(body: HostStoreOperationReceiptBodyV1) -> bytes:
        """编码 103 个有序键的唯一规范前像。

        Args:
            body: 已验证的原字段值。
        Returns:
            规范 Body 字节。
        Raises:
            HostStoreOperationReceiptSchemaError: 非精确 Body 类型。
        """
        _require(type(body) is HostStoreOperationReceiptBodyV1)
        parts = tuple(_map_parts(body.fields))
        _measured_wrapper_size(body.fields, parts)
        return b"".join(parts)

    @staticmethod
    def decode_body(raw: bytes) -> HostStoreOperationReceiptBodyV1:
        """严格读取单个完整的 103 键 Body。

        Args:
            raw: 未包装的原始 Body 字节。
        Returns:
            验证过的原 Body。
        Raises:
            HostStoreOperationReceiptSchemaError: 非规范、类型、范围或尾部字节错误。
        """
        _require(
            type(raw) is bytes
            and _MIN_RECEIPT_BYTES - _RECEIPT_WRAPPER_OVERHEAD <= len(raw)
            <= _MAX_CANCEL_APPLIED_RECEIPT_BYTES - _RECEIPT_WRAPPER_OVERHEAD,
        )
        reader = _Reader(raw)
        body = _read_body(reader)
        _require(reader.offset == len(raw) <= _receipt_cap(body.fields) - _RECEIPT_WRAPPER_OVERHEAD)
        return body

    @staticmethod
    def seal(body: HostStoreOperationReceiptBodyV1) -> HostStoreOperationReceiptV1:
        """从经过验证的 Body 计算原回执摘要。

        Args:
            body: 已验证 Body。
        Returns:
            完整不可变回执。
        Raises:
            HostStoreOperationReceiptSchemaError: Body 类型失配。
        """
        _require(type(body) is HostStoreOperationReceiptBodyV1)
        return HostStoreOperationReceiptV1(body, _hash_body(body.fields))

    @staticmethod
    def encode_receipt(receipt: HostStoreOperationReceiptV1) -> bytes:
        """把已验证回执编码为嵌套 map 与 bstr32 的二键 wrapper。

        Args:
            receipt: 已通过 Body 摘要验证的原回执。
        Returns:
            完整确定性 CBOR。
        Raises:
            HostStoreOperationReceiptSchemaError: 非精确回执类型或长度超界。
        """
        _require(type(receipt) is HostStoreOperationReceiptV1)
        parts = tuple(_map_parts(receipt.body.fields))
        _measured_wrapper_size(receipt.body.fields, parts)
        return b"".join((_WRAPPER_START, *parts, _WRAPPER_DIGEST_START, bytes.fromhex(receipt.receipt_sha256)))

    @staticmethod
    def decode_receipt(raw: bytes) -> HostStoreOperationReceiptV1:
        """严格读取一个确定性 wrapper 并独立复核摘要。

        Args:
            raw: 单个完整 wrapper 的原字节。
        Returns:
            已验证的原回执。
        Raises:
            HostStoreOperationReceiptSchemaError: framing、值、hash 或尾部字节失配。
        """
        _require(type(raw) is bytes and _MIN_RECEIPT_BYTES <= len(raw) <= _MAX_CANCEL_APPLIED_RECEIPT_BYTES)
        reader = _Reader(raw)
        receipt = _read_receipt(reader)
        _require(reader.offset == len(raw))
        return receipt

    @staticmethod
    def index_members(
        receipt: HostStoreOperationReceiptV1, *, begin: HostStoreOperationReceiptV1 | None = None,
    ) -> HostStoreReceiptIndexMembersV1:
        """生成单条回执适用的实际 archive 索引成员字节。

        Args:
            receipt: 已验证回执。
            begin: 只有状态续接使用的原 BEGIN 回执。
        Returns:
            identity 与适用的 operation、status 成员。
        Raises:
            HostStoreOperationReceiptSchemaError: 回执类型、BEGIN 或原身份失配。
        """
        _require(type(receipt) is HostStoreOperationReceiptV1)
        fields = receipt.body.fields
        digest = bytes.fromhex(receipt.receipt_sha256)
        identity = _encode_map((
            1, fields[_Key.OPERATION_ID], fields[_Key.OPERATION_VERSION], fields[_Key.SEMANTIC_KEY_SHA256],
            fields[_Key.REQUEST_SHA256], fields[_Key.RECEIPT_ORDINAL], fields[_Key.SEGMENT_RECEIPT_ORDINAL], digest,
        ))
        return HostStoreReceiptIndexMembersV1(identity, _operation_member(fields, digest), _status_member(receipt, begin))

    @staticmethod
    def measure_index_bytes(
        receipt: HostStoreOperationReceiptV1, *, begin: HostStoreOperationReceiptV1 | None = None,
    ) -> int:
        """计算实际适用成员字节之和。

        Args:
            receipt: 已验证回执。
            begin: 只有状态续接使用的完整原 BEGIN。
        Returns:
            适用的 canonical member bytes 实测长度。
        Raises:
            HostStoreOperationReceiptSchemaError: 证据不完整或超出冻结界限。
        """
        members = HostStoreReceiptArchiveSerializerV1.index_members(receipt, begin=begin)
        total = sum(len(value) for value in (members.identity, members.operation, members.status) if value is not None)
        _require(1 <= total <= _MAX_INDEX_BYTES)
        return total

    @staticmethod
    def project_physical_row(
        receipt: HostStoreOperationReceiptV1, *, begin: HostStoreOperationReceiptV1 | None = None,
    ) -> tuple[HostStoreReceiptScalarV1, ...]:
        """将规范回执写投影为原 106 列顺序，保留原 BLOB 对象。

        Args:
            receipt: 已经封好并验证的规范回执。
            begin: 仅原状态续接适用的完整 BEGIN。
        Returns:
            原物理顺序的只读绑定值，派生三列由原编码规则实测。
        Raises:
            HostStoreOperationReceiptSchemaError: 回执、BEGIN 或字节计数不符合原合同。
        """
        _require(type(receipt) is HostStoreOperationReceiptV1)
        fields = receipt.body.fields
        values = tuple(
            cast(bytes, value).hex() if value is not None and spec.kind is _Kind.DIGEST else value
            for spec, value in zip(_FIELDS, fields, strict=True)
        )
        manifest_index = _Key.POST_ACTIVATION_MANIFEST_SHA256
        return (
            *values[:manifest_index],
            _measured_wrapper_size(fields),
            HostStoreReceiptArchiveSerializerV1.measure_index_bytes(receipt, begin=begin),
            *values[manifest_index:],
            receipt.receipt_sha256,
        )

    @staticmethod
    def read_physical_row(
        row: Mapping[str, HostStoreReceiptScalarV1], *, begin: HostStoreOperationReceiptV1 | None = None,
        expected_post_activation_sha256: str | None = None,
    ) -> HostStoreOperationReceiptV1:
        """从有序 SQLite 物理投影重建 Body 并复核三个派生列。

        Args:
            row: 完整并具有冻结物理列顺序的投影。
            begin: 只有状态续接使用的原 BEGIN。
            expected_post_activation_sha256: 可信上游可附带的独立 post-M。
        Returns:
            已精确验证的原 Body 与摘要。
        Raises:
            HostStoreOperationReceiptSchemaError: 列、类型、派生值或可信 M 失配。
        """
        _require(tuple(row) == HOST_STORE_OPERATION_RECEIPT_COLUMNS_V1)
        fields: list[HostStoreReceiptScalarV1] = []
        for spec in _FIELDS:
            value = row[spec.column]
            if value is not None and spec.kind is _Kind.DIGEST:
                if type(value) is not str or _LOWER_HEX64.fullmatch(value) is None:
                    raise HostStoreOperationReceiptSchemaError()
                value = bytes.fromhex(value)
            fields.append(value)
        digest = row[_RECEIPT_SHA]
        if type(digest) is not str:
            raise HostStoreOperationReceiptSchemaError()
        receipt = HostStoreOperationReceiptV1(HostStoreOperationReceiptBodyV1(tuple(fields)), digest)
        count, index_count = row[_RECEIPT_COUNT], row[_INDEX_COUNT]
        _require(type(count) is int and count == _measured_wrapper_size(receipt.body.fields))
        _require(type(index_count) is int and index_count == HostStoreReceiptArchiveSerializerV1.measure_index_bytes(
            receipt, begin=begin,
        ))
        if expected_post_activation_sha256 is not None:
            manifest = row[_FIELDS[_Key.POST_ACTIVATION_MANIFEST_SHA256].column]
            _require(type(expected_post_activation_sha256) is str and expected_post_activation_sha256 == manifest)
        return receipt

    @staticmethod
    def build_segment(
        receipts: tuple[HostStoreOperationReceiptV1, ...], *, prior: tuple[HostStoreReceiptArchiveSegmentV1, ...] = (),
    ) -> HostStoreReceiptArchiveSegmentV1:
        """从相邻 A0 回执渲染一个完整归档段。

        Args:
            receipts: 当前段按序的非空合法回执。
            prior: 已与物理 SEALED 行比对的连续历史段，自第一段开始。
        Returns:
            规范字节和实测事实，等待物理核对。
        Raises:
            HostStoreReceiptArchiveError: 历史、索引、容量或段形状失配。
        """
        return _build_archive(receipts, prior)

    @staticmethod
    def verify_segment(
        raw: bytes, *, checkpoint: HostStoreReceiptArchiveCheckpointV1,
        prior: tuple[HostStoreReceiptArchiveSegmentV1, ...] = (),
    ) -> HostStoreReceiptArchiveSegmentV1:
        """比对完整归档和同一稳定快照的 SEALED 行。

        Args:
            raw: 实际读回的不可变规范段字节。
            checkpoint: 已选的物理 checkpoint。
            prior: 按序已验证的前档。
        Returns:
            可在后续段作历史证据的精确归档字节和摘要。
        Raises:
            HostStoreOperationReceiptSchemaError: 原 A0 回执结构或摘要不成立。
            HostStoreReceiptArchiveError: 外层、索引、校验列或相邻链失配。
        """
        return _verify_archive(raw, checkpoint, prior)

    @staticmethod
    def outer_byte_count(receipt_count: int, operation_count: int, status_count: int) -> int:
        """计算固定外层与四个 definite array 头的实际字节数。

        Args:
            receipt_count: 两个基础数组的共同大小，零可用于结构诊断。
            operation_count: 适用 operation members 数。
            status_count: 适用 status members 数。
        Returns:
            182..198 中实际头字节。
        Raises:
            HostStoreReceiptArchiveError: 个数范围或关系不成立。
        """
        return _archive_outer_bytes(receipt_count, operation_count, status_count)

    @staticmethod
    def project_capacity(
        state: HostStoreReceiptArchiveOpenStateV1, candidates: tuple[HostStoreReceiptArchiveCandidateV1, ...],
        prepare_after_prefix: tuple[HostStoreOperationReceiptV1, ...], *,
        prior: tuple[HostStoreReceiptArchiveSegmentV1, ...] = (),
        open_receipts: tuple[HostStoreOperationReceiptV1, ...] | None = None,
    ) -> HostStoreReceiptArchiveCapacityProjectionV1:
        """计算原短回执的诊断容量。后继 owning path 使用严格入口。

        Args:
            state: 同一 OPEN 状态的前驱与实际汇总。
            candidates: 有序候选及适用 BEGIN。
            prepare_after_prefix: 自 k=0 起各前缀的精确 PREPARE 回执。
            prior: 早于 OPEN 段的连续已核 SEALED 历史。
            open_receipts: 与 state 同快照的完整 OPEN 前缀。None 仅使用汇总及本批可证的 BEGIN。
        Returns:
            所有实际总量和最大可容许业务前缀。
        Raises:
            HostStoreReceiptArchiveError: 范围、时序、前驱或留位证据不成立。
        """
        projection = _project_archive_capacity(
            state, candidates, prepare_after_prefix, prior=prior, open_receipts=open_receipts, verified_open=False,
        )
        return HostStoreReceiptArchiveCapacityProjectionV1(*projection)

    @staticmethod
    def project_verified_open_capacity(
        state: HostStoreReceiptArchiveOpenStateV1, candidates: tuple[HostStoreReceiptArchiveCandidateV1, ...],
        prepare_after_prefix: tuple[HostStoreOperationReceiptV1, ...], *,
        prior: tuple[HostStoreReceiptArchiveSegmentV1, ...],
        open_receipts: Iterable[HostStoreOperationReceiptV1],
    ) -> HostStoreReceiptArchiveVerifiedCapacityProjectionV1:
        """只以同一已锁 writer 视图中的实际 OPEN 前缀量容量。

        Args:
            state: 当前 writer/range 的原持久事实。
            candidates: 已生成的闭合有序候选。
            prepare_after_prefix: 对每个候选前缀的精确 PREPARE。
            prior: 同物理存储已经逐段校验的连续 SEALED 证据。
            open_receipts: 当前快照下已按完整物理行读回的单遍有序输入。
        Returns:
            严格验证后的实测序列总量和最大前缀。
        Raises:
            HostStoreReceiptArchiveError: 无确证前缀、容量或留位不可验证。
            HostStoreOperationReceiptSchemaError: 已提供回执的实际字节不闭合。
        """
        _archive_require(isinstance(open_receipts, Iterable), _ARCHIVE_CAPACITY_INVALID)
        projection = _project_archive_capacity(
            state, candidates, prepare_after_prefix, prior=prior, open_receipts=open_receipts, verified_open=True,
        )
        return HostStoreReceiptArchiveVerifiedCapacityProjectionV1(*projection)

    @staticmethod
    def verify_writer_boot_lineage(
        state: HostStoreReceiptArchiveOpenStateV1, *,
        prior: tuple[HostStoreReceiptArchiveSegmentV1, ...],
        open_receipts: Iterable[HostStoreOperationReceiptV1],
        writer_last_committed_utc_us: int,
    ) -> HostStoreReceiptArchiveWriterBootLineageV1:
        """校验同一持久快照的全部 boot/UTC 历史，允许已写满的段。

        Args:
            state: 同一原 writer 读回提供的活段区间及头。
            prior: 已从实际 SEALED checkpoint 验证的完整前档。
            open_receipts: 从同一持锁范围逐条核对的完整物理流。
            writer_last_committed_utc_us: 同一 writer 读回的原 UTC。
        Returns:
            来自原持久回执的头和原 boot 集合。
        Raises:
            HostStoreReceiptArchiveError: 原链、快照或历史时间不成立。
            HostStoreOperationReceiptSchemaError: 原 receipt bytes 不成立。
        """
        head = _open_archive_head(state, verified_open=True, require_prepare_slot=False)
        _, lineage = _scan_writer_boot_lineage(
            state, head, prior, open_receipts, writer_last_committed_utc_us,
        )
        return lineage

    @staticmethod
    def project_verified_writer_open_capacity(
        state: HostStoreReceiptArchiveOpenStateV1, candidates: tuple[HostStoreReceiptArchiveCandidateV1, ...],
        prepare_after_prefix: tuple[HostStoreOperationReceiptV1, ...], *,
        prior: tuple[HostStoreReceiptArchiveSegmentV1, ...],
        open_receipts: Iterable[HostStoreOperationReceiptV1],
        writer_last_committed_utc_us: int,
    ) -> HostStoreReceiptArchiveVerifiedWriterOpenV1:
        """一次验证持久 OPEN 历史，然后在原扫描上量候选和 PREPARE。

        Args:
            state: 同一原 writer 读回提供的活段区间及头。
            candidates: 可能接着写入的已生成封闭候选。
            prepare_after_prefix: 各前缀对应的精确 PREPARE。
            prior: 由实际 SEALED 主链核得的完整前档。
            open_receipts: 同一持锁范围的唯一一次完整有序物理流。
            writer_last_committed_utc_us: 同一 writer 读回的原 UTC。
        Returns:
            只含已持久事实的 lineage 和候选精确容量。
        Raises:
            HostStoreReceiptArchiveError: 原链、历史、容量或留位不成立。
            HostStoreOperationReceiptSchemaError: 原 receipt bytes 不成立。
        """
        head = _capacity_head(state, candidates, prepare_after_prefix, verified_open=True)
        scan, lineage = _scan_writer_boot_lineage(
            state, head, prior, open_receipts, writer_last_committed_utc_us,
        )
        totals = _project_scanned_capacity(
            state, candidates, prepare_after_prefix, scan, verified_open=True, aggregate_only=False,
        )
        return HostStoreReceiptArchiveVerifiedWriterOpenV1(
            lineage, HostStoreReceiptArchiveVerifiedCapacityProjectionV1(*totals),
        )


def _archive_require(condition: bool, code: str) -> None:
    """以固定公开诊断拒绝归档形状或证明漂移。

    Args:
        condition: 待核验的不变量。
        code: 该类不变量唯一的固定错误。
    Returns:
        无。
    Raises:
        HostStoreReceiptArchiveError: 条件不成立。
    """
    if not condition:
        raise HostStoreReceiptArchiveError(code)


def _archive_outer_bytes(n: int, oi: int, ti: int) -> int:
    """测量固定外层与各 array 头，不将成员计入外层。

    Args:
        n: 回执与 identity 项数。
        oi: operation 项数。
        ti: status 项数。
    Returns:
        外层总字节。
    Raises:
        HostStoreReceiptArchiveError: 计数或相互包含关系错误。
    """
    _archive_require(
        all(type(value) is int for value in (n, oi, ti)) and 0 <= ti <= oi <= n <= _MAX_ARCHIVE_RECEIPTS,
        _ARCHIVE_CAPACITY_INVALID,
    )
    return _ARCHIVE_FIXED_BYTES + 2 * len(_head(4, n)) + len(_head(4, oi)) + len(_head(4, ti))


@dataclass(frozen=True, slots=True)
class _ChainHead:
    """相邻声明核对需要的原回执头。"""

    ordinal: int
    receipt_hash: bytes
    boot_id: bytes


_GENESIS_HEAD = _ChainHead(0, _ZERO_HASH, _ZERO_BOOT)


@dataclass(slots=True)
class _SealedClockScan:
    """保留单个 SEALED 段的实际时间边界与连续 boot 区间。"""

    first_utc_us: int = 0
    last_utc_us: int = 0
    utc_nondecreasing: bool = True
    boot_runs: list[bytes] = field(default_factory=list, repr=False)

    def observe(self, boot_id: bytes, utc_us: int) -> None:
        """观察实际 validated receipt，只记录 facts，不改变原结构拒绝规则。

        Args:
            boot_id: 当前实际 post boot。
            utc_us: 当前实际 key101。
        Returns:
            无。
        Raises:
            无。原 receipt 已验证域和类型。
        """
        if not self.boot_runs:
            self.first_utc_us = utc_us
        self.utc_nondecreasing = self.utc_nondecreasing and self.last_utc_us <= utc_us
        if not self.boot_runs or self.boot_runs[-1] != boot_id:
            self.boot_runs.append(boot_id)
        self.last_utc_us = utc_us

    def freeze(self) -> _SealedClockFacts:
        """将本段局部校验事实固定到原 proof。

        Args:
            无。
        Returns:
            不含原大 payload 的不可变时钟摘要。
        Raises:
            无。SEALED 入参已要求至少一条。
        """
        return _SealedClockFacts(self.first_utc_us, self.last_utc_us, self.utc_nondecreasing, tuple(self.boot_runs))


@dataclass(slots=True)
class _WriterBootFold:
    """按连续持久头顺序检查 boot 重入和 UTC 倒退。"""

    last_utc_us: int = 0
    current_boot: bytes = _ZERO_BOOT
    boot_ids: set[bytes] = field(default_factory=set, repr=False)
    boot_invalid: bool = False

    def _visit_boot(self, boot_id: bytes) -> None:
        """处理已验证的连续 boot 区间。

        Args:
            boot_id: 从真实原 key100 取得的 boot。
        Returns:
            无。
        Raises:
            无。延后至当前段的原 UTC 通过再报告 boot 问题。
        """
        if type(boot_id) is not bytes or len(boot_id) != 16 or boot_id == _ZERO_BOOT:
            self.boot_invalid = True
        elif boot_id != self.current_boot:
            self.boot_invalid = self.boot_invalid or boot_id in self.boot_ids
            self.boot_ids.add(boot_id)
            self.current_boot = boot_id

    def observe(self, boot_id: bytes, utc_us: int) -> None:
        """检查单条已验 live receipt 的原时钟，相同 UTC 合法。

        Args:
            boot_id: 已验逐条相邻后的实际 post boot。
            utc_us: 该条原 key101。
        Returns:
            无。
        Raises:
            HostStoreReceiptArchiveError: 时钟回退。
        """
        _archive_require(self.last_utc_us <= utc_us, _CLOCK_BACKWARD)
        self._visit_boot(boot_id)
        self.last_utc_us = utc_us

    def extend(self, facts: _SealedClockFacts) -> None:
        """按已验原 SEALED 时间摘要推进，无需重读原大 wrapper。

        Args:
            facts: 固定到该段实际原 bytes 和 checkpoint 的局部事实。
        Returns:
            无。
        Raises:
            HostStoreReceiptArchiveError: 原内外段的 UTC 或 boot 不成立。
        """
        _archive_require(facts.utc_nondecreasing and self.last_utc_us <= facts.first_utc_us, _CLOCK_BACKWARD)
        for boot_id in facts.boot_runs:
            self._visit_boot(boot_id)
        _archive_require(not self.boot_invalid, _BOOT_IDENTITY_INVALID)
        self.last_utc_us = facts.last_utc_us


@dataclass(frozen=True, slots=True)
class _HistoricalBegin:
    """已验证归档中的 immutable BEGIN wrapper 指针。"""

    source: bytes = field(repr=False)
    span: _ReceiptSpan

    def read(self) -> HostStoreOperationReceiptV1:
        """重读受证 BEGIN 的单条有界原字节。

        Args:
            无。
        Returns:
            已由 A0 核过的 BEGIN。
        Raises:
            HostStoreOperationReceiptSchemaError: wrapper 或范围无效。
        """
        return HostStoreReceiptArchiveSerializerV1.decode_receipt(self.source[self.span.start:self.span.end])


@dataclass(slots=True)
class _SegmentScan:
    """逐条归档扫描，持有短索引与原始跨度。"""

    segment_id: int
    prior_root: bytes
    head: _ChainHead
    begins: dict[bytes, tuple[_TokenIdentity, _HistoricalBegin | HostStoreOperationReceiptV1]] = field(default_factory=dict)
    keys: set[_UniqueKey] = field(default_factory=set)
    own_begins: list[tuple[_TokenIdentity, _ReceiptSpan]] = field(default_factory=list)
    own_keys: set[_UniqueKey] = field(default_factory=set)
    groups: _IndexGroups = field(default_factory=lambda: ([], [], []))
    wrapper_bytes: int = 0
    index_bytes: int = 0

    def append(
        self, receipt: HostStoreOperationReceiptV1, *, local: int, wrapper_size: int,
        source: _HistoricalBegin | None = None, asserted_begin: HostStoreOperationReceiptV1 | None = None,
    ) -> None:
        """验证相邻前驱及各索引语义，再测量该条候选。

        Args:
            receipt: 完整 A0 回执。
            local: 当前段内连续序号。
            wrapper_size: wrapper 实测长度。
            source: 校验归档时该条回执的原始跨度。
            asserted_begin: 调用方可选断言，必须与实际链中核到的 BEGIN 完全相同。
        Returns:
            无。
        Raises:
            HostStoreReceiptArchiveError: 链、唯一性、BEGIN 或容量失败。
        """
        self.head = _advance_head(self.head, receipt, self.segment_id, local)
        keys = _archive_uniqueness_keys(receipt.body.fields)
        _archive_require(all(key not in self.keys for key in keys), _ARCHIVE_INDEX_INVALID)
        self.keys.update(keys)
        self.own_keys.update(keys)

        begin = self._clearing_begin(receipt, source)
        if asserted_begin is not None:
            _archive_require(
                type(asserted_begin) is HostStoreOperationReceiptV1 and asserted_begin == begin, _ARCHIVE_LINEAGE_INVALID,
            )
        members = HostStoreReceiptArchiveSerializerV1.index_members(receipt, begin=begin)
        for group, member in zip(self.groups, (members.identity, members.operation, members.status), strict=True):
            if member is not None:
                group.append(member)
                self.index_bytes += len(member)
        self.wrapper_bytes += wrapper_size

    def require_member_budget(self) -> None:
        """在保留实际归档成员之前校验其总量。

        Args:
            无。
        Returns:
            无。
        Raises:
            HostStoreReceiptArchiveError: 段成员已不可能放入一个合法归档。
        """
        _archive_require(
            self.wrapper_bytes + self.index_bytes + _ARCHIVE_FIXED_BYTES <= _MAX_INDEX_BYTES,
            _ARCHIVE_CAPACITY_INVALID,
        )

    def _clearing_begin(
        self, receipt: HostStoreOperationReceiptV1, source: _HistoricalBegin | None,
    ) -> HostStoreOperationReceiptV1 | None:
        """绑定状态成员到本段或已核历史的确切 BEGIN。

        Args:
            receipt: 当前正在验证的回执。
            source: 当前回执在原归档中的跨度。
        Returns:
            只有续接状态带对应的 BEGIN。
        Raises:
            HostStoreReceiptArchiveError: BEGIN 缺失、重复或同 token 身份不同。
        """
        fields = receipt.body.fields
        operation, stage = fields[_Key.OPERATION_ID], fields[_Key.CLEANUP_STAGE]
        kind = _TOKEN_KINDS.get((operation, stage)) if type(operation) is str and type(stage) is str else None
        if kind is None:
            return None
        identity = tuple(fields[key] for key in _TOKEN_IDENTITY_KEYS)
        token = identity[0]
        if type(token) is not bytes:
            raise HostStoreReceiptArchiveError(_ARCHIVE_LINEAGE_INVALID)
        prior = self.begins.get(token)
        if kind == 1:
            _archive_require(prior is None, _ARCHIVE_LINEAGE_INVALID)
            self.begins[token] = identity, receipt if source is None else source
            if source is not None:
                self.own_begins.append((identity, source.span))
            return None
        if prior is None or prior[0] != identity:
            raise HostStoreReceiptArchiveError(_ARCHIVE_LINEAGE_INVALID)
        begin = prior[1]
        return begin.read() if isinstance(begin, _HistoricalBegin) else begin


def _history_prefix_measure(scan: _SegmentScan) -> _HistoryPrefixMeasure:
    """从单次原活扫描观察当前链头及段内成员计量。

    Args:
        scan: 原扫描到此次末条以前的实际状态。
    Returns:
        与原前驱和计数同时关联的短投影。
    Raises:
        无。
    """
    return _HistoryPrefixMeasure(scan.head, scan.wrapper_bytes, scan.index_bytes, len(scan.groups[1]), len(scan.groups[2]))


def _archive_uniqueness_keys(fields: tuple[HostStoreReceiptScalarV1, ...]) -> tuple[_UniqueKey, ...]:
    """按归档查找与原物理约束识别重复操作。

    Args:
        fields: 已验证的完整 A0 Body。
    Returns:
        各本条参与的去重键，独立于索引 member 字节排序。
    Raises:
        无。
    """
    identity = ("identity", fields[_Key.OPERATION_ID], fields[_Key.OPERATION_VERSION], fields[_Key.SEMANTIC_KEY_SHA256])
    operation = fields[_Key.OPERATION_ID]
    if operation in _CLEAR_STAGES:
        return identity, (
            "clear", fields[_Key.CLEANUP_SESSION_ID], fields[_Key.CLEANUP_SESSION_INCARNATION],
            fields[_Key.CLEANUP_GENERATION], fields[_Key.CLEANUP_STAGE], fields[_Key.CLEANUP_STAGE_VERSION],
        )
    if operation in _EXTERNAL:
        return identity, (
            "external", fields[_Key.CLEANUP_EXTERNAL_STATE_IDENTITY_SHA256], fields[_Key.CLEANUP_PEER_CLASS],
            fields[_Key.CLEANUP_PURPOSE], fields[_Key.CLEANUP_CAPABILITY], fields[_Key.CLEANUP_AUTHORITY_SHA256],
            fields[_Key.CLEANUP_STAGE_VERSION],
        )
    if operation == _RUN_CANCEL:
        run_id = fields[_Key.RUN_CANCEL_RUN_ID]
        request = ("cancel", run_id, fields[_Key.RUN_CANCEL_REQUEST_ID])
        first = fields[_Key.RUN_CANCEL_FIRST_REQUEST_ID]
        if first is None:
            return identity, request
        return identity, request, ("cancel-version", run_id, first, fields[_Key.RUN_CANCEL_ROW_VERSION_AFTER])
    return (identity,)


def _advance_head(
    head: _ChainHead, receipt: HostStoreOperationReceiptV1, segment_id: int, local: int,
) -> _ChainHead:
    """核验回执前驱并返回精确的新链头。

    Args:
        head: 已验证前条或原 seed。
        receipt: 当前 A0 回执。
        segment_id: 当前归档段号。
        local: 本段内连续位置。
    Returns:
        当前条真实哈希、序号与 post boot。
    Raises:
        HostStoreReceiptArchiveError: 形状、序号、boot 或 hash 断链。
    """
    _archive_require(type(receipt) is HostStoreOperationReceiptV1, _ARCHIVE_RECEIPT_INCOMPLETE)
    fields = receipt.body.fields
    post_boot = fields[_Key.POST_BOOT_ID]
    if type(post_boot) is not bytes:
        raise HostStoreReceiptArchiveError(_ARCHIVE_CHAIN_INVALID)
    ordinal = head.ordinal + 1
    _archive_require(
        fields[_Key.SEGMENT_ID] == segment_id
        and fields[_Key.SEGMENT_RECEIPT_ORDINAL] == local
        and fields[_Key.RECEIPT_ORDINAL] == ordinal
        and fields[_Key.PRE_WRITER_EPOCH] == head.ordinal
        and fields[_Key.PRIOR_RECEIPT_SHA256] == head.receipt_hash
        and fields[_Key.PRIOR_BOOT_ID] == head.boot_id,
        _ARCHIVE_CHAIN_INVALID,
    )
    return _ChainHead(ordinal, bytes.fromhex(receipt.receipt_sha256), post_boot)


def _segment_readback(
    raw: bytes, summary: _SegmentSummary, proof: _ArchiveProof | None = None,
) -> HostStoreReceiptArchiveSegmentV1:
    """构造段读回并保留共享原 bytes。

    Args:
        raw: 本段规范字节。
        summary: 独立推导的元数据。
        proof: 只有完成 SEALED checkpoint 验证才生成。
    Returns:
        类型化段。
    Raises:
        无。
    """
    return HostStoreReceiptArchiveSegmentV1(
        raw, summary.segment_id, summary.first_receipt_ordinal, summary.last_receipt_ordinal, summary.array_counts[0],
        summary.array_counts, summary.array_roots, summary.prior_segment_sha256, summary.segment_sha256,
        summary.archived_head_receipt_sha256, summary.archive_content_sha256, summary.byte_counts, proof,
    )


def _scan_from_prior(
    prior: tuple[HostStoreReceiptArchiveSegmentV1, ...], *, boot_fold: _WriterBootFold | None = None,
) -> _SegmentScan:
    """验证明确覆盖 genesis 到前档的完整历史前缀。

    Args:
        prior: 有序的已核 SEALED 段。
        boot_fold: 若严格检查持久 writer，同步折叠实际段时钟。
    Returns:
        从最后已核链头延伸的扫描状态。
    Raises:
        HostStoreReceiptArchiveError: 前档缺失、换字节、重复键或段链断开。
    """
    _archive_require(type(prior) is tuple, _ARCHIVE_CHAIN_INVALID)
    scan = _SegmentScan(1, _ZERO_HASH, _GENESIS_HEAD)
    for segment in prior:
        if type(segment) is not HostStoreReceiptArchiveSegmentV1:
            raise HostStoreReceiptArchiveError(_ARCHIVE_CHAIN_INVALID)
        proof = segment._proof
        if (
            type(proof) is not _ArchiveProof
            or proof.source is not segment.canonical_bytes
            or _segment_readback(proof.source, proof.summary) != segment
            or segment.segment_id != scan.segment_id
            or segment.first_receipt_ordinal != scan.head.ordinal + 1
            or segment.prior_segment_sha256 != scan.prior_root.hex()
        ):
            raise HostStoreReceiptArchiveError(_ARCHIVE_CHAIN_INVALID)

        _archive_require(scan.keys.isdisjoint(proof.uniqueness_keys), _ARCHIVE_INDEX_INVALID)
        scan.keys.update(proof.uniqueness_keys)
        for identity, span in proof.begin_spans:
            token = identity[0]
            if type(token) is not bytes or token in scan.begins:
                raise HostStoreReceiptArchiveError(_ARCHIVE_LINEAGE_INVALID)
            scan.begins[token] = identity, _HistoricalBegin(proof.source, span)
        scan.segment_id += 1
        scan.prior_root = bytes.fromhex(segment.segment_sha256)
        scan.head = _ChainHead(segment.last_receipt_ordinal, bytes.fromhex(segment.archived_head_receipt_sha256), proof.last_boot_id)
        if boot_fold is not None:
            boot_fold.extend(proof.clock_facts)
    return scan


def _archive_array_root(domain: bytes, count: int, encoded: list[bytes] | memoryview) -> bytes:
    """用同一 framing 计算由成员或原切片表示的数组根。

    Args:
        domain: 四个数组之一的固定域（含 NUL）。
        count: 明确数组项数。
        encoded: 原数组跨度或散列前已确定顺序的具体成员。
    Returns:
        32 字节根。
    Raises:
        无。
    """
    if isinstance(encoded, memoryview):
        digest = sha256(domain + count.to_bytes(8, "big") + len(encoded).to_bytes(8, "big"))
        digest.update(encoded)
    else:
        header = _head(4, count)
        size = len(header) + sum(map(len, encoded))
        digest = sha256(domain + count.to_bytes(8, "big") + size.to_bytes(8, "big") + header)
        for member in encoded:
            digest.update(member)
    return digest.digest()


def _sort_archive_indexes(groups: _IndexGroups) -> None:
    """按完整 member 原字节无符号字典序排序并拒绝相等。

    Args:
        groups: 三组由 A0 独立派生的实际 members。
    Returns:
        无。
    Raises:
        HostStoreReceiptArchiveError: 重复 member。
    """
    for group in groups:
        group.sort()
        _archive_require(all(left != right for left, right in zip(group, group[1:])), _ARCHIVE_INDEX_INVALID)


@dataclass(frozen=True, slots=True)
class _ArchiveArrays:
    """固定四组数组计数和 bstr 根。"""

    counts: _ArrayCounts
    roots: tuple[bytes, bytes, bytes, bytes]


def _archive_arrays(scan: _SegmentScan, receipts: list[bytes] | memoryview) -> _ArchiveArrays:
    """测量实际索引组并计算四个不同的数组根。

    Args:
        scan: 已核索引。
        receipts: 精确 wrapper spans 或 build 的原成员。
    Returns:
        有顺序的数组计数和根。
    Raises:
        HostStoreReceiptArchiveError: 某个数组重复。
    """
    _sort_archive_indexes(scan.groups)
    identities, operations, statuses = scan.groups
    n, oi, ti = len(identities), len(operations), len(statuses)
    return _ArchiveArrays((n, n, oi, ti), (
        _archive_array_root(_ARCHIVE_DOMAINS[0], n, receipts),
        _archive_array_root(_ARCHIVE_DOMAINS[1], n, identities),
        _archive_array_root(_ARCHIVE_DOMAINS[2], oi, operations),
        _archive_array_root(_ARCHIVE_DOMAINS[3], ti, statuses),
    ))


def _archive_prefix(
    segment_id: int, first: int, last: int, arrays: _ArchiveArrays, prior_root: bytes,
) -> tuple[bytes, bytes]:
    """构造 outer 的前七对和自排除的本段根。

    Args:
        segment_id: 正的当前段号。
        first: 第一条全局序号。
        last: 最后一条全局序号。
        arrays: 四个实际 count/root。
        prior_root: 确切前段根。
    Returns:
        可一字不变放入两个 map 的键0..6及本段摘要。
    Raises:
        无。调用者先校验冻结整数范围。
    """
    fields = (
        _ARCHIVE_TAG.decode("ascii"), segment_id.to_bytes(8, "big"), first.to_bytes(8, "big"),
        last.to_bytes(8, "big"), arrays.counts[0].to_bytes(4, "big"), arrays.roots[0], prior_root,
    )
    common = _encode_map(fields)[1:]
    commitments = b"".join(
        _head(0, index) + b"\x82" + _head(0, count) + _encode_value(root)
        for index, (count, root) in enumerate(zip(arrays.counts, arrays.roots, strict=True))
    )
    preimage = b"\xa8" + common + b"\x08\xa4" + commitments
    digest = sha256(_SEGMENT_DOMAIN + (8).to_bytes(8, "big") + len(preimage).to_bytes(8, "big") + preimage).digest()
    return common, digest


def _section_counts(scan: _SegmentScan, arrays: _ArchiveArrays) -> HostStoreReceiptArchiveByteCountsV1:
    """按相同原成员计数给出实际 byte totals。

    Args:
        scan: 当前段 wrapper 与索引累计。
        arrays: 已排序的真实数组计数。
    Returns:
        四份相互闭合的物理计数。
    Raises:
        HostStoreReceiptArchiveError: 实际归档超出总上限。
    """
    n, _, oi, ti = arrays.counts
    envelope = _archive_outer_bytes(n, oi, ti)
    total = scan.wrapper_bytes + scan.index_bytes + envelope
    _archive_require(total <= _MAX_INDEX_BYTES, _ARCHIVE_CAPACITY_INVALID)
    return HostStoreReceiptArchiveByteCountsV1(scan.wrapper_bytes, scan.index_bytes, envelope, total)


def _archive_summary(
    raw: bytes, scan: _SegmentScan, arrays: _ArchiveArrays, counts: HostStoreReceiptArchiveByteCountsV1,
    first: int, root: bytes,
) -> _SegmentSummary:
    """把绝对字节事实和链头组合为只读摘要。

    Args:
        raw: 精确归档 bytes。
        scan: 已核相邻链及最后回执。
        arrays: 四组确定性数组。
        counts: 精确物理计数。
        first: 第一条全局序号。
        root: 本段自排除根。
    Returns:
        已与完整输入大小核对的摘要。
    Raises:
        HostStoreReceiptArchiveError: byte sum 和实际输入不相等。
    """
    _archive_require(len(raw) == counts.archive_bytes, _ARCHIVE_CAPACITY_INVALID)
    r0, r1, r2, r3 = arrays.roots
    return _SegmentSummary(
        scan.segment_id, first, scan.head.ordinal, arrays.counts, (r0.hex(), r1.hex(), r2.hex(), r3.hex()),
        scan.prior_root.hex(), root.hex(), scan.head.receipt_hash.hex(), sha256(raw).hexdigest(), counts,
    )


def _build_archive(
    receipts: tuple[HostStoreOperationReceiptV1, ...], prior: tuple[HostStoreReceiptArchiveSegmentV1, ...],
) -> HostStoreReceiptArchiveSegmentV1:
    """根据已经类型化的相邻 receipts 构建完整归档候选。

    Args:
        receipts: 非空、原顺序的当前段回执。
        prior: 已对照物理 checkpoint 的历史。
    Returns:
        精确候选归档，无自身 SEALED 证明。
    Raises:
        HostStoreReceiptArchiveError: 数量、形状、前驱或索引失败。
    """
    _archive_require(type(receipts) is tuple and 1 <= len(receipts) <= _MAX_ARCHIVE_RECEIPTS, _ARCHIVE_CAPACITY_INVALID)
    scan = _scan_from_prior(prior)
    first = scan.head.ordinal + 1
    wrappers: list[bytes] = []
    for local, receipt in enumerate(receipts, start=1):
        _archive_require(type(receipt) is HostStoreOperationReceiptV1, _ARCHIVE_RECEIPT_INCOMPLETE)
        wrapper = HostStoreReceiptArchiveSerializerV1.encode_receipt(receipt)
        scan.append(receipt, local=local, wrapper_size=len(wrapper))
        scan.require_member_budget()
        wrappers.append(wrapper)
    arrays = _archive_arrays(scan, wrappers)
    counts = _section_counts(scan, arrays)
    common, digest = _archive_prefix(scan.segment_id, first, scan.head.ordinal, arrays, scan.prior_root)
    parts = [b"\xac", common, b"\x07", _encode_value(digest)]
    for key, members in zip(range(8, 12), (wrappers, *scan.groups), strict=True):
        parts.extend((_head(0, key), _head(4, len(members))))
        parts.extend(members)
    raw = b"".join(parts)
    return _segment_readback(raw, _archive_summary(raw, scan, arrays, counts, first, digest))


@dataclass(frozen=True, slots=True)
class _ArchiveHeader:
    """解析后的前八对归档字段。"""

    segment_id: int
    first: int
    last: int
    count: int
    receipt_root: bytes
    prior_root: bytes
    segment_root: bytes


def _read_fixed(reader: _Reader, width: int) -> bytes:
    """消费具有冻结长度的 bstr，不分配调用者声明的大小。

    Args:
        reader: 当前归档读器。
        width: 格式规定的固定宽度。
    Returns:
        bstr 的值。
    Raises:
        HostStoreOperationReceiptSchemaError: 大类、长度或头不规范。
    """
    reader.expect(2, width)
    return reader.take(width)


def _read_archive_header(reader: _Reader) -> _ArchiveHeader:
    """按有限 map 头和固定字段解析外层前缀。

    Args:
        reader: 已校验总输入大小的归档读器。
    Returns:
        严格结构化的前八对。
    Raises:
        HostStoreReceiptArchiveError: 头、宽度或数组形状无效。
    """
    try:
        reader.expect(5, 12)
        reader.expect(0, 0)
        reader.expect(3, len(_ARCHIVE_TAG))
        _require(reader.take(len(_ARCHIVE_TAG)) == _ARCHIVE_TAG)
        fixed: list[int] = []
        for key, width in ((1, 8), (2, 8), (3, 8), (4, 4)):
            reader.expect(0, key)
            fixed.append(int.from_bytes(_read_fixed(reader, width), "big"))
        reader.expect(0, 5)
        receipt_root = _read_fixed(reader, 32)
        reader.expect(0, 6)
        prior_root = _read_fixed(reader, 32)
        reader.expect(0, 7)
        segment_root = _read_fixed(reader, 32)
    except HostStoreOperationReceiptSchemaError:
        raise HostStoreReceiptArchiveError(_ARCHIVE_ARRAY_INVALID) from None
    segment_id, first, last, count = fixed
    _archive_require(1 <= count <= _MAX_ARCHIVE_RECEIPTS, _ARCHIVE_CAPACITY_INVALID)
    _archive_require(1 <= segment_id <= _I64_MAX and 1 <= first <= last <= _I64_MAX, _ARCHIVE_CHAIN_INVALID)
    _archive_require(last == first + count - 1, _ARCHIVE_CHAIN_INVALID)
    return _ArchiveHeader(segment_id, first, last, count, receipt_root, prior_root, segment_root)


def _expect_archive_head(reader: _Reader, major: int, value: int, code: str) -> None:
    """按预先推导的长度核对一个外层或数组头。

    Args:
        reader: 原段浏览器。
        major: 期待的 CBOR 大类。
        value: 唯一键或项数。
        code: 此位置允许返回的固定错误。
    Returns:
        无。
    Raises:
        HostStoreReceiptArchiveError: 头不规范或大小错误。
    """
    try:
        reader.expect(major, value)
    except HostStoreOperationReceiptSchemaError:
        raise HostStoreReceiptArchiveError(code) from None


def _compare_index_arrays(reader: _Reader, raw_view: memoryview, groups: _IndexGroups) -> None:
    """比较全部索引原切片与重新生成的规范元素。

    Args:
        reader: 位于 receipt 数组之后的读器。
        raw_view: 唯一原段 bytes 的只读视图。
        groups: 三组已排序的规范 members。
    Returns:
        无。
    Raises:
        HostStoreReceiptArchiveError: 索引头、元素或顺序不符。
    """
    for key, group in enumerate(groups, start=9):
        _expect_archive_head(reader, 0, key, _ARCHIVE_ARRAY_INVALID)
        _expect_archive_head(reader, 4, len(group), _ARCHIVE_INDEX_INVALID)
        for member in group:
            end = reader.offset + len(member)
            _archive_require(end <= reader.limit and raw_view[reader.offset:end] == member, _ARCHIVE_INDEX_INVALID)
            reader.offset = end


def _compare_checkpoint(checkpoint: HostStoreReceiptArchiveCheckpointV1, summary: _SegmentSummary) -> None:
    """与受信物理 SEALED 投影比对全部由归档独立可核的值。

    Args:
        checkpoint: 上游同一读快照的 SEALED 行。
        summary: 从 raw bytes 完整重新推导的只读事实。
    Returns:
        无。
    Raises:
        HostStoreReceiptArchiveError: 时间形态、链、计数或根漂移。
    """
    _archive_require(type(checkpoint) is HostStoreReceiptArchiveCheckpointV1, _ARCHIVE_CHAIN_INVALID)
    _archive_require(
        type(checkpoint.archive_state) is str and checkpoint.archive_state == "SEALED"
        and type(checkpoint.sealed_at_utc_us) is int and 1 <= checkpoint.sealed_at_utc_us <= 253_402_300_799_999_999,
        _ARCHIVE_CHAIN_INVALID,
    )
    actual_anchor = checkpoint.segment_id, checkpoint.first_receipt_ordinal, checkpoint.last_receipt_ordinal
    expected_anchor = summary.segment_id, summary.first_receipt_ordinal, summary.last_receipt_ordinal
    actual_chain_hashes = (
        checkpoint.prior_segment_sha256, checkpoint.archived_head_receipt_sha256, checkpoint.archive_content_sha256,
    )
    expected_chain_hashes = (
        summary.prior_segment_sha256, summary.archived_head_receipt_sha256, summary.archive_content_sha256,
    )
    _archive_require(
        all(type(value) is int for value in actual_anchor) and actual_anchor == expected_anchor
        and all(type(value) is str for value in actual_chain_hashes) and actual_chain_hashes == expected_chain_hashes,
        _ARCHIVE_CHAIN_INVALID,
    )
    counts = summary.byte_counts
    actual_counts = (
        checkpoint.receipt_count, checkpoint.canonical_receipt_byte_count,
        checkpoint.canonical_archive_index_byte_count, checkpoint.canonical_archive_envelope_byte_count,
        checkpoint.archive_byte_count,
    )
    expected_counts = (
        summary.array_counts[0], counts.receipt_member_bytes, counts.index_member_bytes, counts.envelope_bytes, counts.archive_bytes,
    )
    _archive_require(
        all(type(value) is int for value in actual_counts) and actual_counts == expected_counts, _ARCHIVE_CAPACITY_INVALID,
    )
    actual_roots = checkpoint.receipt_array_root_sha256, checkpoint.segment_sha256
    _archive_require(
        all(type(value) is str for value in actual_roots) and actual_roots == (summary.array_roots[0], summary.segment_sha256),
        _ARCHIVE_ARRAY_INVALID,
    )


def _verify_archive(
    raw: bytes, checkpoint: HostStoreReceiptArchiveCheckpointV1, prior: tuple[HostStoreReceiptArchiveSegmentV1, ...],
) -> HostStoreReceiptArchiveSegmentV1:
    """验证 raw archive 而不构造第二份完整归档。

    Args:
        raw: 唯一不可变输入缓冲区。
        checkpoint: 同一证据范围的 SEALED 行。
        prior: 已验证的连续历史。
    Returns:
        带有 SEALED 核验证据和受证 BEGIN 原跨度的段。
    Raises:
        HostStoreReceiptArchiveError: 归档链、字节、索引或 proof 不成立。
        HostStoreOperationReceiptSchemaError: 某个单回执未通过 A0。
    """
    _archive_require(type(raw) is bytes and _ARCHIVE_FIXED_BYTES + 4 <= len(raw), _ARCHIVE_ARRAY_INVALID)
    _archive_require(len(raw) <= _MAX_INDEX_BYTES, _ARCHIVE_CAPACITY_INVALID)
    _archive_require(type(checkpoint) is HostStoreReceiptArchiveCheckpointV1, _ARCHIVE_CHAIN_INVALID)
    return _verify_archive_in_scan(raw, checkpoint, _scan_from_prior(prior))


def _verify_archive_in_scan(
    raw: bytes, checkpoint: HostStoreReceiptArchiveCheckpointV1, scan: _SegmentScan,
) -> HostStoreReceiptArchiveSegmentV1:
    """在已经归并原前档的扫描中核验一个真实物理段。

    Args:
        raw: inspector 返回的唯一原不可变字节。
        checkpoint: 同一 SQLite 快照的 P15。
        scan: 按真实顺序延伸至当前空段的原 scanner。
    Returns:
        原文件、跨度和索引全部与 P15 一致的段证明。
    Raises:
        HostStoreReceiptArchiveError: 原链、字节、容量或索引失配。
        HostStoreOperationReceiptSchemaError: 单条 A0 不合。
    """
    _archive_require(type(raw) is bytes and _ARCHIVE_FIXED_BYTES + 4 <= len(raw), _ARCHIVE_ARRAY_INVALID)
    _archive_require(len(raw) <= _MAX_INDEX_BYTES, _ARCHIVE_CAPACITY_INVALID)
    _archive_require(type(checkpoint) is HostStoreReceiptArchiveCheckpointV1, _ARCHIVE_CHAIN_INVALID)
    reader = _Reader(raw)
    header = _read_archive_header(reader)
    _archive_require(
        (header.segment_id, header.first, header.prior_root) == (scan.segment_id, scan.head.ordinal + 1, scan.prior_root),
        _ARCHIVE_CHAIN_INVALID,
    )
    _expect_archive_head(reader, 0, 8, _ARCHIVE_ARRAY_INVALID)
    array_start = reader.offset
    _expect_archive_head(reader, 4, header.count, _ARCHIVE_ARRAY_INVALID)
    _archive_require(header.count <= (reader.limit - reader.offset) // _MIN_RECEIPT_BYTES, _ARCHIVE_ARRAY_INVALID)
    clocks = _SealedClockScan()
    history: list[_ArchivedHistoryReceipt] = []
    tail_prefix = None
    for local in range(1, header.count + 1):
        if local == header.count:
            tail_prefix = _history_prefix_measure(scan)
        start = reader.offset
        receipt = _read_receipt(reader)
        end = reader.offset
        span = _ReceiptSpan(start, end)
        scan.append(receipt, local=local, wrapper_size=end - start, source=_HistoricalBegin(raw, span))
        scan.require_member_budget()
        clocks.observe(scan.head.boot_id, cast(int, receipt.body.fields[_Key.COMMITTED_AT_UTC_US]))
        history.append(_ArchivedHistoryReceipt(_history_receipt_ref(receipt), span))
        del receipt

    raw_view = memoryview(raw)
    arrays = _archive_arrays(scan, raw_view[array_start:reader.offset])
    _compare_index_arrays(reader, raw_view, scan.groups)
    _archive_require(reader.offset == reader.limit, _ARCHIVE_ARRAY_INVALID)
    counts = _section_counts(scan, arrays)
    _, root = _archive_prefix(header.segment_id, header.first, header.last, arrays, scan.prior_root)
    _archive_require(header.receipt_root == arrays.roots[0] and header.segment_root == root, _ARCHIVE_ARRAY_INVALID)
    summary = _archive_summary(raw, scan, arrays, counts, header.first, root)
    _compare_checkpoint(checkpoint, summary)
    if tail_prefix is None:
        raise HostStoreReceiptArchiveError(_ARCHIVE_ARRAY_INVALID)
    proof = _ArchiveProof(
        raw, summary, scan.head.boot_id, clocks.freeze(), tuple(scan.own_begins), frozenset(scan.own_keys),
        tuple(history), tail_prefix,
    )
    return _segment_readback(raw, summary, proof)


def _open_archive_head(
    state: HostStoreReceiptArchiveOpenStateV1, *, verified_open: bool, require_prepare_slot: bool = True,
) -> _ChainHead:
    """从有界 typed OPEN 汇总提取当前真实前驱。

    Args:
        state: 当前归档段与已持久前驱的同一快照。
        verified_open: 严格路径必读真实回执流。
        require_prepare_slot: 容量必须为新 PREPARE 留局部和全局序位。
    Returns:
        可与实际最后已持久回执校验的头。
    Raises:
        HostStoreReceiptArchiveError: 计数、规范整数或前驱摘要越界。
    """
    _archive_require(type(state) is HostStoreReceiptArchiveOpenStateV1, _ARCHIVE_CAPACITY_INVALID)
    _archive_outer_bytes(state.receipt_count, state.operation_member_count, state.status_member_count)
    counts = state.receipt_count, state.canonical_receipt_byte_count, state.canonical_archive_index_byte_count
    wrapper_cap = _MAX_CANCEL_APPLIED_RECEIPT_BYTES if verified_open else _MAX_RECEIPT_BYTES
    next_ordinal_cap = _I64_MAX if require_prepare_slot else _I64_MAX + 1
    _archive_require(
        all(type(value) is int for value in counts)
        and (not require_prepare_slot or state.receipt_count < _MAX_ARCHIVE_RECEIPTS)
        and _MIN_RECEIPT_BYTES * state.receipt_count <= state.canonical_receipt_byte_count
        <= min(_MAX_INDEX_BYTES, wrapper_cap * state.receipt_count)
        and state.receipt_count <= state.canonical_archive_index_byte_count <= _MAX_INDEX_BYTES
        and (
            state.receipt_count != 0
            or state.canonical_receipt_byte_count == state.canonical_archive_index_byte_count == 0
        ),
        _ARCHIVE_CAPACITY_INVALID,
    )
    _archive_require(
        type(state.segment_id) is int and 1 <= state.segment_id <= _I64_MAX
        and type(state.first_receipt_ordinal) is int and 1 <= state.first_receipt_ordinal <= _I64_MAX
        and state.first_receipt_ordinal + state.receipt_count <= next_ordinal_cap
        and type(state.prior_boot_id) is bytes and len(state.prior_boot_id) == 16
        and type(state.prior_receipt_sha256) is str and _LOWER_HEX64.fullmatch(state.prior_receipt_sha256) is not None,
        _ARCHIVE_CHAIN_INVALID,
    )
    head = _ChainHead(
        state.first_receipt_ordinal + state.receipt_count - 1, bytes.fromhex(state.prior_receipt_sha256), state.prior_boot_id,
    )
    if head.ordinal == 0:
        _archive_require(state.segment_id == 1 and head == _GENESIS_HEAD, _ARCHIVE_CHAIN_INVALID)
    return head


def _projection_scan(
    state: HostStoreReceiptArchiveOpenStateV1, head: _ChainHead,
    prior: tuple[HostStoreReceiptArchiveSegmentV1, ...],
    open_receipts: Iterable[HostStoreOperationReceiptV1] | None, *,
    verified_open: bool, boot_fold: _WriterBootFold | None = None,
) -> _SegmentScan:
    """将精确 OPEN 回执与已核历史绑定到同一容量快照。

    Args:
        state: 已校验的 OPEN 汇总。
        head: 由 state 选出的末条回执事实。
        prior: 连续已核的 SEALED 前段。
        open_receipts: 同一快照的当前段原回执，或无历史证明的汇总模式。
        verified_open: 严格入口要求完整流。
        boot_fold: 如请求验证 writer 历史，同一次迭代折叠原时钟。
    Returns:
        实际验证过的有序扫描，或只有当前汇总的扫描。
    Raises:
        HostStoreReceiptArchiveError: 前驱、实际计数或 BEGIN 证据缺失。
    """
    if open_receipts is None:
        _archive_require(not verified_open and type(prior) is tuple and not prior, _ARCHIVE_LINEAGE_INVALID)
        return _SegmentScan(
            state.segment_id, _ZERO_HASH, head, wrapper_bytes=state.canonical_receipt_byte_count,
            index_bytes=state.canonical_archive_index_byte_count,
        )
    stream: Iterable[HostStoreOperationReceiptV1] = open_receipts
    if not verified_open:
        _archive_require(type(open_receipts) is tuple and len(open_receipts) == state.receipt_count, _ARCHIVE_CAPACITY_INVALID)
    scan = _scan_from_prior(prior, boot_fold=boot_fold)
    _archive_require(
        scan.segment_id == state.segment_id and scan.head.ordinal + 1 == state.first_receipt_ordinal,
        _ARCHIVE_CHAIN_INVALID,
    )
    seen = 0
    # enumerate 会在拉取下一条前继续持有上一条的缓存元组。
    for receipt in stream:
        seen += 1
        _archive_require(seen <= state.receipt_count, _ARCHIVE_CAPACITY_INVALID)
        _check_capacity_receipt(receipt, verified_open=verified_open)
        wrapper_size = _measured_wrapper_size(receipt.body.fields)
        scan.append(receipt, local=seen, wrapper_size=wrapper_size)
        scan.require_member_budget()
        if boot_fold is not None:
            boot_fold.observe(scan.head.boot_id, cast(int, receipt.body.fields[_Key.COMMITTED_AT_UTC_US]))
        del receipt
    _archive_require(seen == state.receipt_count, _ARCHIVE_CAPACITY_INVALID)
    _archive_require(scan.head == head, _ARCHIVE_CHAIN_INVALID)
    _, operations, statuses = scan.groups
    _archive_require(
        (
            scan.wrapper_bytes, scan.index_bytes, len(operations), len(statuses),
        ) == (
            state.canonical_receipt_byte_count, state.canonical_archive_index_byte_count,
            state.operation_member_count, state.status_member_count,
        ),
        _ARCHIVE_CAPACITY_INVALID,
    )
    return scan


def _scan_writer_boot_lineage(
    state: HostStoreReceiptArchiveOpenStateV1, head: _ChainHead,
    prior: tuple[HostStoreReceiptArchiveSegmentV1, ...],
    open_receipts: Iterable[HostStoreOperationReceiptV1], writer_last_committed_utc_us: int,
) -> tuple[_SegmentScan, HostStoreReceiptArchiveWriterBootLineageV1]:
    """让原完整 OPEN 扫描同时验证持久 writer 的时钟边界。

    Args:
        state: 持锁范围内的原段汇总。
        head: 待用实际原 chain 对比的持久头。
        prior: 实际 SEALED checkpoint 验得的前段。
        open_receipts: 当前实际物理回执的一次有序迭代。
        writer_last_committed_utc_us: 同快照实际 writer UTC。
    Returns:
        已校验私有 scan 和只含持久事实的证据。
    Raises:
        HostStoreReceiptArchiveError: 回执链、原 writer 时钟或配额事实失败。
    """
    _archive_require(isinstance(open_receipts, Iterable), _ARCHIVE_CAPACITY_INVALID)
    _archive_require(
        type(writer_last_committed_utc_us) is int and 0 <= writer_last_committed_utc_us <= _MAX_COMMITTED_UTC_US,
        _ARCHIVE_CHAIN_INVALID,
    )
    fold = _WriterBootFold()
    scan = _projection_scan(state, head, prior, open_receipts, verified_open=True, boot_fold=fold)
    _archive_require(not fold.boot_invalid, _BOOT_IDENTITY_INVALID)
    _archive_require(
        fold.last_utc_us == writer_last_committed_utc_us and fold.current_boot == scan.head.boot_id,
        _ARCHIVE_CHAIN_INVALID,
    )
    actual_outer = _archive_outer_bytes(state.receipt_count, state.operation_member_count, state.status_member_count)
    _archive_require(scan.wrapper_bytes + scan.index_bytes + actual_outer <= _MAX_INDEX_BYTES, _ARCHIVE_CAPACITY_INVALID)
    return scan, HostStoreReceiptArchiveWriterBootLineageV1(
        scan.head.ordinal, scan.head.receipt_hash, scan.head.boot_id, fold.last_utc_us, frozenset(fold.boot_ids),
    )


def _check_capacity_receipt(receipt: HostStoreOperationReceiptV1, *, verified_open: bool) -> None:
    """拒绝未查证路径中明确出现的新格式或错误回执形状。

    Args:
        receipt: 已解码的当前 OPEN 成员或业务候选。
        verified_open: 当前路径必查真实 OPEN。
    Returns:
        无。
    Raises:
        HostStoreReceiptArchiveError: 扩容越过诊断边界或回执类型不合法。
    """
    _archive_require(type(receipt) is HostStoreOperationReceiptV1, _ARCHIVE_RECEIPT_INCOMPLETE)
    _archive_require(verified_open or not _has_extended_result(receipt.body.fields), _ARCHIVE_CAPACITY_INVALID)


def _project_archive_capacity(
    state: HostStoreReceiptArchiveOpenStateV1, candidates: tuple[HostStoreReceiptArchiveCandidateV1, ...],
    prepare_after_prefix: tuple[HostStoreOperationReceiptV1, ...], *,
    prior: tuple[HostStoreReceiptArchiveSegmentV1, ...],
    open_receipts: Iterable[HostStoreOperationReceiptV1] | None, verified_open: bool,
) -> tuple[int | None, tuple[int, ...]]:
    """用实际 wrapper、index、前驱和 PREPARE 测量每个前缀。

    Args:
        state: 已选 OPEN 汇总。
        candidates: 依次与当前实际前驱相连的候选。
        prepare_after_prefix: 各前缀各自的准确 PREPARE。
        prior: 可用于证明较早 BEGIN 的完整已核 SEALED 历史。
        open_receipts: 可用于证明历史和本段 BEGIN 的完整真实 OPEN 前缀。
        verified_open: 严格路径必须验证完整流。
    Returns:
        每个投影以及真正可容纳的最大前缀。
    Raises:
        HostStoreReceiptArchiveError: 溢出计数、PREPARE 形态或前驱错误。
        HostStoreOperationReceiptSchemaError: 候选 wrapper 或 BEGIN 无法规范化。
    """
    head = _capacity_head(state, candidates, prepare_after_prefix, verified_open=verified_open)
    scan = _projection_scan(state, head, prior, open_receipts, verified_open=verified_open)
    return _project_scanned_capacity(
        state, candidates, prepare_after_prefix, scan, verified_open=verified_open, aggregate_only=open_receipts is None,
    )


def _capacity_head(
    state: HostStoreReceiptArchiveOpenStateV1, candidates: tuple[HostStoreReceiptArchiveCandidateV1, ...],
    prepare_after_prefix: tuple[HostStoreOperationReceiptV1, ...], *, verified_open: bool,
) -> _ChainHead:
    """在遍历任何原流之前核候选数量、PREPARE 和待核头。

    Args:
        state: 当前可继续写入的 OPEN 区间。
        candidates: 有序候选元组。
        prepare_after_prefix: 对应每个前缀的候选 PREPARE。
        verified_open: 当前入口是否必须核实际原流。
    Returns:
        原结构容量规则待核的头。
    Raises:
        HostStoreReceiptArchiveError: 无可保留序位或形状失配。
    """
    head = _open_archive_head(state, verified_open=verified_open)
    _archive_require(
        type(candidates) is tuple and type(prepare_after_prefix) is tuple
        and len(prepare_after_prefix) == len(candidates) + 1
        and len(candidates) <= _MAX_ARCHIVE_RECEIPTS - state.receipt_count - 1,
        _ARCHIVE_CAPACITY_INVALID,
    )
    return head


def _project_scanned_capacity(
    state: HostStoreReceiptArchiveOpenStateV1, candidates: tuple[HostStoreReceiptArchiveCandidateV1, ...],
    prepare_after_prefix: tuple[HostStoreOperationReceiptV1, ...], scan: _SegmentScan, *,
    verified_open: bool, aggregate_only: bool,
) -> tuple[int | None, tuple[int, ...]]:
    """仅在现有已核前缀上量候选，不重新拉取物理流。

    Args:
        state: 已选当前 OPEN 区间和持久事实。
        candidates: 在该 scan 后续的候选。
        prepare_after_prefix: 对应每个前缀的候选 PREPARE。
        scan: 本次已完成的严格前缀或旧纯诊断汇总。
        verified_open: 此路径是否有完整原流。
        aggregate_only: 只有旧诊断入口可从指定的原汇总计算起步。
    Returns:
        真正可容纳的最大前缀和所有实测总量。
    Raises:
        HostStoreReceiptArchiveError: 回执邻接或 PREPARE 不成立。
        HostStoreOperationReceiptSchemaError: 某条实际 wrapper 不闭合。
    """
    base_operations = state.operation_member_count if aggregate_only else 0
    base_statuses = state.status_member_count if aggregate_only else 0
    _, operations, statuses = scan.groups
    projections: list[int] = []
    best: int | None = None
    for k, prepare in enumerate(prepare_after_prefix):
        local = state.receipt_count + k
        if k:
            candidate = candidates[k - 1]
            _archive_require(type(candidate) is HostStoreReceiptArchiveCandidateV1, _ARCHIVE_CAPACITY_INVALID)
            receipt = candidate.receipt
            _check_capacity_receipt(receipt, verified_open=verified_open)
            wrapper_size = _measured_wrapper_size(receipt.body.fields)
            scan.append(receipt, local=local, wrapper_size=wrapper_size, asserted_begin=candidate.begin)

        _archive_require(type(prepare) is HostStoreOperationReceiptV1, _ARCHIVE_CAPACITY_INVALID)
        fields = prepare.body.fields
        _archive_require(
            fields[_Key.OPERATION_ID] == _PREPARE_ROTATION and fields[_Key.OPERATION_CLASS] == "INTERNAL"
            and fields[_Key.RESULT_CODE] == "ROTATION_PREPARED",
            _ARCHIVE_CAPACITY_INVALID,
        )
        _advance_head(scan.head, prepare, state.segment_id, local + 1)
        members = HostStoreReceiptArchiveSerializerV1.index_members(prepare)
        _archive_require(members.operation is None and members.status is None, _ARCHIVE_CAPACITY_INVALID)
        projected = (
            scan.wrapper_bytes + scan.index_bytes + _measured_wrapper_size(prepare.body.fields)
            + len(members.identity) + _archive_outer_bytes(
                local + 1, base_operations + len(operations), base_statuses + len(statuses),
            )
        )
        projections.append(projected)
        if projected <= _MAX_INDEX_BYTES:
            best = k
    return best, tuple(projections)
