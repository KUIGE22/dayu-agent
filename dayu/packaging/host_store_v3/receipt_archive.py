"""Host V3 操作回执的确定性 CBOR 与物理行校验。"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum, IntEnum
from hashlib import sha256
from re import compile as compile_pattern

HostStoreReceiptScalarV1 = int | str | bytes | None
_I64_MAX = (1 << 63) - 1
_MAX_RECEIPT_BYTES = 131_072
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
    _Field("canonical_result_bytes", _Kind.BYTES, 1, 65536),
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


def _encode_value(value: HostStoreReceiptScalarV1) -> bytes:
    """编码通过源字段类型校验的一个标量。

    Args:
        value: uint、tstr、bstr 或 null。
    Returns:
        最短规范标量字节。
    Raises:
        UnicodeError: 内部文本绕过 UTF-8 检查。
    """
    if value is None:
        return b"\xf6"
    if isinstance(value, int):
        return _head(0, value)
    if isinstance(value, str):
        raw = value.encode("utf-8")
        return _head(3, len(raw)) + raw
    return _head(2, len(value)) + value


def _encode_map(values: tuple[HostStoreReceiptScalarV1, ...]) -> bytes:
    """以唯一的连续整数键顺序编码一个平面 map。

    Args:
        values: 从键0开始的完整已验证值。
    Returns:
        规范整数键 map 原字节。
    Raises:
        UnicodeError 或 OverflowError: 内部值绕过校验。
    """
    return _head(5, len(values)) + b"".join(
        _head(0, index) + _encode_value(value) for index, value in enumerate(values)
    )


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
        _require(end <= len(self.raw))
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

    def scalar(self) -> HostStoreReceiptScalarV1:
        """读取一个原样保留的 Body 标量。

        Args:
            无。
        Returns:
            原 uint、tstr、bstr 或 null。
        Raises:
            HostStoreOperationReceiptSchemaError: 类型、长度或 UTF-8 无效。
        """
        initial = self.take(1)[0]
        if initial == 0xF6:
            return None
        major = initial >> 5
        _require(major in (0, 2, 3))
        argument = self.argument(initial)
        if major == 0:
            return argument
        raw = self.take(argument)
        if major == 2:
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
        for value, spec in zip(self.fields, _FIELDS, strict=True):
            _validate_scalar(value, spec)
        _validate_branches(self.fields)


def _hash_body(raw: bytes) -> str:
    """对已编码的 Body 计算唯一域隔离摘要。

    Args:
        raw: 精确 canonical Body 原字节。
    Returns:
        小写 SHA-256。
    Raises:
        OverflowError: 内部未作容量限制。
    """
    return sha256(_BODY_DOMAIN + len(raw).to_bytes(8, "big") + raw).hexdigest()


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
            and self.receipt_sha256 == _hash_body(_encode_map(self.body.fields))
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
    for ordinal in range(len(_FIELDS)):
        reader.expect(0, ordinal)
        values.append(reader.scalar())
    return HostStoreOperationReceiptBodyV1(tuple(values))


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
        return _encode_map(body.fields)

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
        _require(type(raw) is bytes and 565 <= len(raw) <= _MAX_RECEIPT_BYTES - 37)
        reader = _Reader(raw)
        body = _read_body(reader)
        _require(reader.offset == len(raw))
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
        raw = HostStoreReceiptArchiveSerializerV1.encode_body(body)
        return HostStoreOperationReceiptV1(body, _hash_body(raw))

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
        raw = b"\xa2\x00" + _encode_map(receipt.body.fields) + b"\x01\x58\x20" + bytes.fromhex(receipt.receipt_sha256)
        _require(602 <= len(raw) <= _MAX_RECEIPT_BYTES)
        return raw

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
        _require(type(raw) is bytes and 602 <= len(raw) <= _MAX_RECEIPT_BYTES)
        reader = _Reader(raw)
        reader.expect(5, 2)
        reader.expect(0, 0)
        body = _read_body(reader)
        reader.expect(0, 1)
        digest = reader.scalar()
        _require(reader.offset == len(raw))
        if type(digest) is not bytes or len(digest) != 32:
            raise HostStoreOperationReceiptSchemaError()
        return HostStoreOperationReceiptV1(body, digest.hex())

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
        _require(type(count) is int and count == len(HostStoreReceiptArchiveSerializerV1.encode_receipt(receipt)))
        _require(type(index_count) is int and index_count == HostStoreReceiptArchiveSerializerV1.measure_index_bytes(
            receipt, begin=begin,
        ))
        if expected_post_activation_sha256 is not None:
            manifest = row[_FIELDS[_Key.POST_ACTIVATION_MANIFEST_SHA256].column]
            _require(type(expected_post_activation_sha256) is str and expected_post_activation_sha256 == manifest)
        return receipt
