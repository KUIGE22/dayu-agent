"""Host 会话清理阶段的严格规范字节、业务根与原回执关联。"""

from collections.abc import Sequence
from enum import IntEnum
from hashlib import sha256
from re import fullmatch
from typing import NamedTuple

_I64_MAX = (1 << 63) - 1
_U64_MAX = (1 << 64) - 1
_UTC_MAX = 253402300799999999
_MAX_BODY_BYTES = 65536
_MAX_MEMBERS = 156
_MAX_MEMBER_BYTES = 46022
_BODY_SCHEMA = 79
_VERSION = 1
_STAGE_ROOT_DOMAIN = b"DAYU_SESSION_CLEAR_STAGE_RESULT_V1\0"
_RESULT_DOMAIN = b"DAYU_HOST_STORE_CANONICAL_RESULT_V1\0"
_MEMBER_DOMAIN = b"DAYU_HOST_SESSION_CANCEL_MEMBERS_V1\0"
_BUSINESS_DOMAIN = b"DAYU_HOST_STORE_BUSINESS_ROOT_V1\0"
_FAILURE_ID_DOMAIN = b"DAYU_SESSION_CLEAR_FAILURE_RECEIPT_ID_V1\0"


class HostStoreSessionClearStageBodySchemaError(ValueError):
    """清理阶段字节、物理投影或原回执关联失配。"""

    def __init__(self) -> None:
        """使用不携带原业务材料的固定诊断。

        Returns:
            无。
        Raises:
            无。
        """
        super().__init__("HOST_STORE_SESSION_CLEAR_STAGE_BODY_SCHEMA_DRIFT")


def _require(condition: bool) -> None:
    """以原闭合诊断拒绝合同失配。

    Args:
        condition: 已计算的当前不变量。
    Raises:
        HostStoreSessionClearStageBodySchemaError: 条件未成立。
    """
    if not condition:
        raise HostStoreSessionClearStageBodySchemaError()


def _frame(value: bytes) -> bytes:
    """给确定原字节加原 u32 长度前缀。

    Args:
        value: 需要长度绑定的确切字节。
    Returns:
        四字节大端长度与原值。
    Raises:
        HostStoreSessionClearStageBodySchemaError: 长度超界。
    """
    _require(len(value) < 1 << 32)
    return len(value).to_bytes(4, "big") + value


def _head(major: int, number: int) -> bytes:
    """编码原类型和其最短 definite CBOR 参数。

    Args:
        major: 已知 CBOR 大类。
        number: 原长度或无符号参数。
    Returns:
        唯一最短 CBOR 头。
    Raises:
        HostStoreSessionClearStageBodySchemaError: 参数超出 u64。
    """
    _require(type(number) is int and 0 <= number <= _U64_MAX)
    if number < 24:
        return bytes(((major << 5) | number,))
    for marker, width in ((24, 1), (25, 2), (26, 4), (27, 8)):
        if number < 1 << (width * 8):
            return bytes(((major << 5) | marker,)) + number.to_bytes(width, "big")
    raise HostStoreSessionClearStageBodySchemaError()


_Atom = int | str | bytes | None


def _atom(value: _Atom) -> bytes:
    """编码四种物理标量，保留原值和 UTF-8。

    Args:
        value: 输入的整数、文本、字节或 null。
    Returns:
        标量的确定性 CBOR。
    Raises:
        HostStoreSessionClearStageBodySchemaError: 布尔、非原类型或无效 UTF-8。
    """
    if value is None:
        return b"\xf6"
    if type(value) is int:
        return _head(0, value) if value >= 0 else _head(1, -1 - value)
    if type(value) is bytes:
        return _head(2, len(value)) + value
    if type(value) is str:
        try:
            raw = value.encode("utf-8")
        except UnicodeError:
            raise HostStoreSessionClearStageBodySchemaError() from None
        return _head(3, len(raw)) + raw
    raise HostStoreSessionClearStageBodySchemaError()


def _numeric_fields(values: Sequence[_Atom]) -> bytes:
    """编码从零起已知数值键及其原标量。

    Args:
        values: 按原 schema 键序排列的标量。
    Returns:
        不含容器头的完整字段对。
    Raises:
        HostStoreSessionClearStageBodySchemaError: 原值无法规范表示。
    """
    return b"".join(_head(0, key) + _atom(value) for key, value in enumerate(values))


class _Reader:
    """有限闭合语法的最短 CBOR 字节读取器。"""

    def __init__(self, raw: bytes, maximum: int) -> None:
        """绑定单一不可变、已限界的原字节。

        Args:
            raw: 一个候选文档的完整字节。
            maximum: 该文档的冻结最大字节数。
        Raises:
            HostStoreSessionClearStageBodySchemaError: 类型或大小非法。
        """
        _require(type(raw) is bytes and 0 < len(raw) <= maximum)
        self.raw = raw
        self.offset = 0

    def take(self, size: int) -> bytes:
        """消费指定长度区间。

        Args:
            size: 经限定的实际长度。
        Returns:
            原始切片。
        Raises:
            HostStoreSessionClearStageBodySchemaError: 字节截断。
        """
        end = self.offset + size
        _require(end <= len(self.raw))
        part = self.raw[self.offset:end]
        self.offset = end
        return part

    def argument(self, major: int) -> int:
        """读取一种类型的最短非负数、字节数或容器大小。

        Args:
            major: 唯一期待的大类。
        Returns:
            已最短编码的参数。
        Raises:
            HostStoreSessionClearStageBodySchemaError: 错类型、不定长或非最短参数。
        """
        initial = self.take(1)[0]
        marker = initial & 31
        _require(initial >> 5 == major and marker < 28)
        if marker < 24:
            return marker
        index = marker - 24
        result = int.from_bytes(self.take((1, 2, 4, 8)[index]), "big")
        _require(result >= (24, 256, 65536, 1 << 32)[index])
        return result

    def expect(self, expected: bytes) -> None:
        """逐字核对固定键、容器头或原常量。

        Args:
            expected: 唯一合法的原规范字节。
        Raises:
            HostStoreSessionClearStageBodySchemaError: 次序、类型或字节不同。
        """
        _require(self.take(len(expected)) == expected)

    def key(self, key: int) -> None:
        """匹配下一个固定的整数键。

        Args:
            key: 此位置期望的键。
        Raises:
            HostStoreSessionClearStageBodySchemaError: 枚举键、重复键或错序键。
        """
        self.expect(_head(0, key))

    def nullable(self, key: int) -> bool:
        """在原固定键之后识别并消费标量 null。

        Args:
            key: 当前确切字段键。
        Returns:
            是否原编码为空。
        Raises:
            HostStoreSessionClearStageBodySchemaError: 键或输入边界非法。
        """
        self.key(key)
        if self.raw[self.offset:self.offset + 1] == b"\xf6":
            self.offset += 1
            return True
        return False

    def value_uint(self, high: int = _I64_MAX, low: int = 0) -> int:
        """从当前游标读取一个有界原 uint。

        Args:
            high: 上界。
            low: 下界。
        Returns:
            实际数值。
        Raises:
            HostStoreSessionClearStageBodySchemaError: 类型、范围失配。
        """
        value = self.argument(0)
        _require(low <= value <= high)
        return value

    def uint(self, key: int, low: int = 0, high: int = _I64_MAX) -> int:
        """按固定键读取限制整数。

        Args:
            key: 原键。
            low: 下界。
            high: 上界。
        Returns:
            读回的整数。
        Raises:
            HostStoreSessionClearStageBodySchemaError: 原键、类型或范围失配。
        """
        self.key(key)
        return self.value_uint(high, low)

    def optional_uint(self, key: int, low: int = 0, high: int = _I64_MAX) -> int | None:
        """按固定键读取限制整数或 null。

        Args:
            key: 原键。
            low: 非空下界。
            high: 非空上界。
        Returns:
            整数或 null。
        Raises:
            HostStoreSessionClearStageBodySchemaError: 原键、类型或范围失配。
        """
        return None if self.nullable(key) else self.value_uint(high, low)

    def value_bytes(self, low: int, high: int) -> bytes:
        """从当前游标读取有界 bstr。

        Args:
            low: 字节长度下界。
            high: 字节长度上界。
        Returns:
            精确原字节。
        Raises:
            HostStoreSessionClearStageBodySchemaError: 类型、范围或截断。
        """
        size = self.argument(2)
        _require(low <= size <= high)
        return self.take(size)

    def binary(self, key: int, low: int = 32, high: int = 32) -> bytes:
        """按原键读取 bstr。

        Args:
            key: 原键。
            low: 字节长度下界。
            high: 字节长度上界。
        Returns:
            精确原字节。
        Raises:
            HostStoreSessionClearStageBodySchemaError: 键、类型或长度失配。
        """
        self.key(key)
        return self.value_bytes(low, high)

    def optional_binary(self, key: int, low: int = 32, high: int = 32) -> bytes | None:
        """按原键读取 bstr 或 null。

        Args:
            key: 原键。
            low: 非空字节长度下界。
            high: 非空字节长度上界。
        Returns:
            字节或 null。
        Raises:
            HostStoreSessionClearStageBodySchemaError: 键、类型或长度失配。
        """
        return None if self.nullable(key) else self.value_bytes(low, high)

    def value_text(self, maximum: int) -> str:
        """读取当前位置的非空严格 UTF-8 tstr。

        Args:
            maximum: 原 UTF-8 长度上界。
        Returns:
            未改变的文本。
        Raises:
            HostStoreSessionClearStageBodySchemaError: 字节、类型或长度非法。
        """
        size = self.argument(3)
        _require(0 < size <= maximum)
        try:
            return self.take(size).decode("utf-8")
        except UnicodeError:
            raise HostStoreSessionClearStageBodySchemaError() from None

    def text(self, key: int, maximum: int) -> str:
        """按固定键读非空 tstr。

        Args:
            key: 原键。
            maximum: UTF-8 字节上界。
        Returns:
            原文本。
        Raises:
            HostStoreSessionClearStageBodySchemaError: 键、类型或文本非法。
        """
        self.key(key)
        return self.value_text(maximum)

    def optional_text(self, key: int, maximum: int) -> str | None:
        """按固定键读非空 UTF-8 tstr 或 null。

        Args:
            key: 原键。
            maximum: 非空值的 UTF-8 字节上界。
        Returns:
            原文本或 null。
        Raises:
            HostStoreSessionClearStageBodySchemaError: 键、类型或文本非法。
        """
        return None if self.nullable(key) else self.value_text(maximum)

    def finish(self) -> None:
        """要求当前文档的最后一字节已消费。

        Raises:
            HostStoreSessionClearStageBodySchemaError: 有尾随字节。
        """
        _require(self.offset == len(self.raw))


class HostStoreSessionClearOperationV1(IntEnum):
    """清理阶段 Body 的固定操作判别码。"""

    BEGIN = 1
    CONNECTION_DEAD = 2
    RECOVERY_LEASE = 3
    ADVANCE = 4
    AGGREGATE_RECOVERY_PENDING = 5
    AGGREGATE_AUTHORITY_APPLIED = 6
    FAIL_RECOVERABLE = 7
    REPAIR_RESUME = 8


class HostStoreSessionClearStageV1(IntEnum):
    """清理阶段 Body 的固定阶段判别码。"""

    BEGIN = 1
    CONNECTION_DEAD = 2
    RECOVERY_LEASE = 3
    SESSION_CLOSE_PREPARE = 4
    SESSION_CLOSE_FINALIZE = 5
    RUN_CANCEL_DRAIN = 6
    ARCHIVE = 7
    SWEEP = 8
    REPLAY = 9
    COMPLETE = 10
    RECOVERY_PENDING = 11
    EXTERNAL_STATE_AUTHORITY_APPLIED = 12
    FAIL_RECOVERABLE = 13
    REPAIR_RESUME = 14


class HostStoreSessionClearOutcomeV1(IntEnum):
    """清理阶段 Body 的固定结果码。"""

    APPLIED = 1
    IDEMPOTENT = 2
    NO_ROW_CHANGED = 3
    RECOVERY_PENDING = 4
    FAILED_RECOVERABLE = 5
    REPAIR_RESUMED = 6


class SessionClearBeginPayloadV1(NamedTuple):
    """原 BEGIN 键0..15，保留原 scope、成员与前后状态。"""

    request_id: str
    authority_mode: int
    purpose: int
    peer_class: int
    capability: int
    precondition_sha256: bytes
    authority_sha256: bytes
    original_instance_id: bytes
    original_connection_generation: int
    member_count: int | None
    member_bytes: bytes | None
    member_root_sha256: bytes | None
    state_before: int
    state_after: int
    archive_revision_before: str | None
    archive_prior_root_sha256: bytes


class SessionClearConnectionDeadPayloadV1(NamedTuple):
    """原单一死亡事件成员的精确接收与排队证据。"""

    death_event_id: bytes
    original_instance_id: bytes
    original_connection_generation: int
    reason: int
    observed_at_utc_us: int
    death_preimage_sha256: bytes
    enqueue_before: int
    enqueue_after: int
    retry_request_bytes: bytes
    member_ordinal: int
    member_count: int
    member_root_sha256: bytes


class SessionClearRecoveryLeasePayloadV1(NamedTuple):
    """一次获得、更续或接管恢复租约的已有物理身份。"""

    action: int
    lease_id: bytes
    fence: int
    owner_build_sha256: bytes
    expires_at_utc_us: int
    death_receipt_ordinal: int
    death_receipt_sha256: bytes
    prior_fence: int


class SessionClearClosePreparePayloadV1(NamedTuple):
    """真实关闭屏障、PREPARE 根和 CLOSED 后像。"""

    barrier_id: bytes
    prepare_root_sha256: bytes
    state_after: int


class SessionClearCloseFinalizePayloadV1(NamedTuple):
    """关闭快照与此刻唯一 ORIGINAL 或 WORKER 推进证据。"""

    barrier_id: bytes
    snapshot_locator: str
    snapshot_sha256: bytes
    advance_authority: int
    owner_build_sha256: bytes
    original_instance_id: bytes | None
    lease_id: bytes | None
    fence: int | None


class SessionClearRunCancelDrainPayloadV1(NamedTuple):
    """原有效成员与逐一终态分类的集合摘要。"""

    member_count: int
    member_root_sha256: bytes
    cancelled_count: int
    cancelled_root_sha256: bytes
    already_terminal_count: int
    already_terminal_root_sha256: bytes
    terminal_manifest_root_sha256: bytes


class SessionClearArchivePayloadV1(NamedTuple):
    """历史归档证据与另一次当前推进的原独立事实。"""

    archive_receipt_id: str
    archive_receipt_version: int
    revision_before: str | None
    revision_after: str
    prior_payload_root_sha256: bytes
    new_payload_root_sha256: bytes
    envelope_sha256: bytes
    full_file_sha256: bytes
    historical_receipt_bytes: bytes
    historical_receipt_sha256: bytes
    current_authority: int
    current_owner_build_sha256: bytes
    original_instance_id: bytes | None
    original_connection_generation: int | None
    lease_id: bytes | None
    fence: int | None
    canonical_begin_request_sha256: bytes


class SessionClearSweepPayloadV1(NamedTuple):
    """两张按会话扫除的原成员数及摘要。"""

    pending_deleted_count: int
    pending_root_sha256: bytes
    outbox_deleted_count: int
    outbox_root_sha256: bytes


class SessionClearReplayPayloadV1(NamedTuple):
    """原重放证据的确切摘要。"""

    replay_root_sha256: bytes


class SessionClearCompletePayloadV1(NamedTuple):
    """实际完成状态、各阶段原根及闭合清单。"""

    final_session_state: int
    session_close_root_sha256: bytes | None
    run_drain_root_sha256: bytes | None
    archive_root_sha256: bytes | None
    sweep_root_sha256: bytes | None
    replay_root_sha256: bytes | None
    final_stage_manifest_root_sha256: bytes
    outstanding_stage_count: int


class SessionClearAggregatePayloadV1(NamedTuple):
    """正式外部状态前像与追踪、完成配对根。"""

    external_identity_sha256: bytes
    peer_class: int
    purpose: int
    capability: int
    authority_sha256: bytes
    tracked_count: int
    tracked_root_sha256: bytes
    complete_count: int
    complete_root_sha256: bytes
    paired_root_sha256: bytes


class SessionClearFailRecoverablePayloadV1(NamedTuple):
    """原可恢复失败及其不自含回执身份。"""

    failure_code: str
    failure_digest_sha256: bytes
    failed_stage: int
    failed_at_utc_us: int
    failure_receipt_identity_sha256: bytes
    receipt_chain_head_before_sha256: bytes


class SessionClearRepairResumePayloadV1(NamedTuple):
    """原故障、人类修复原回执和目标恢复阶段。"""

    failure_code: str
    failure_digest_sha256: bytes
    failed_stage: int
    failed_at_utc_us: int
    failure_receipt_identity_sha256: bytes
    human_repair_receipt_id: str
    human_repair_receipt_sha256: bytes
    resumed_stage: int
    verified_chain_head_sha256: bytes


HostStoreSessionClearStagePayloadV1 = (
    SessionClearBeginPayloadV1 | SessionClearConnectionDeadPayloadV1 | SessionClearRecoveryLeasePayloadV1
    | SessionClearClosePreparePayloadV1 | SessionClearCloseFinalizePayloadV1 | SessionClearRunCancelDrainPayloadV1
    | SessionClearArchivePayloadV1 | SessionClearSweepPayloadV1 | SessionClearReplayPayloadV1
    | SessionClearCompletePayloadV1 | SessionClearAggregatePayloadV1
    | SessionClearFailRecoverablePayloadV1 | SessionClearRepairResumePayloadV1
)


class HostStoreSessionClearStageDraftV1(NamedTuple):
    """不含根的 keys2..10，供同一快照形成完整 Body。"""

    operation: HostStoreSessionClearOperationV1
    session_id: str | None
    session_incarnation: int | None
    clear_generation: int | None
    stage: HostStoreSessionClearStageV1
    stage_version: int
    row_version_after: int | None
    outcome: HostStoreSessionClearOutcomeV1
    payload: HostStoreSessionClearStagePayloadV1


class HostStoreSessionClearStageBodyV1(NamedTuple):
    """原 Body 的业务判别及 keys11..13 三份确切根。"""

    draft: HostStoreSessionClearStageDraftV1
    pre_business_root_sha256: bytes
    post_business_root_sha256: bytes
    stage_result_root_sha256: bytes


class HostStoreSessionClearStageResultV1(NamedTuple):
    """只供中央 owner 核验后组装的原五项外层结果。"""

    body: HostStoreSessionClearStageBodyV1
    receipt_ordinal: int
    receipt_sha256: bytes
    post_writer_epoch: int
    post_root_sha256: bytes


class _ActiveMemberV1(NamedTuple):
    """原成员三键的结构前像，运行状态资格归原上层。"""

    state: int
    run_id: str
    run_version: int


class _TerminalProofV1(NamedTuple):
    """原终态证据的五项结构前像。"""

    member_ordinal_be16: bytes
    terminal_state: int
    terminal_run_version: int
    receipt_sha256: bytes
    disposition: int


def _decode_active_members_v1(raw: bytes) -> tuple[_ActiveMemberV1, ...]:
    """在既定宽度内验证三键成员、原 UTF-8 字节顺序与唯一性。

    Args:
        raw: 原完整成员 CBOR 数组。
    Returns:
        成员的闭合原值。
    Raises:
        HostStoreSessionClearStageBodySchemaError: 超界、成员形状或顺序失配。
    """
    reader = _Reader(raw, _MAX_MEMBER_BYTES)
    count = reader.argument(4)
    _require(count <= _MAX_MEMBERS)
    members: list[_ActiveMemberV1] = []
    previous: bytes | None = None
    for _ in range(count):
        reader.expect(b"\xa3" + _atom("state"))
        state = reader.value_uint(3, 1)
        reader.expect(_atom("run_id"))
        run_id = reader.value_text(256)
        reader.expect(_atom("run_version"))
        version = reader.value_uint(_U64_MAX)
        order = run_id.encode("utf-8")
        _require(previous is None or previous < order)
        previous = order
        members.append(_ActiveMemberV1(state, run_id, version))
    reader.finish()
    return tuple(members)


def _encode_active_members_v1(members: tuple[_ActiveMemberV1, ...]) -> bytes:
    """按原短文本键顺序编码已有的结构成员。

    Args:
        members: 已按原 UTF-8 顺序排列的原值。
    Returns:
        原封闭规范数组。
    Raises:
        HostStoreSessionClearStageBodySchemaError: 成员不具备闭合形状、非法次序或超界。
    """
    _require(type(members) is tuple and len(members) <= _MAX_MEMBERS and all(type(item) is _ActiveMemberV1 for item in members))
    raw = _head(4, len(members)) + b"".join(
        b"\xa3" + _atom("state") + _atom(item.state)
        + _atom("run_id") + _atom(item.run_id) + _atom("run_version") + _atom(item.run_version)
        for item in members
    )
    _require(_decode_active_members_v1(raw) == members)
    return raw


def _decode_terminal_proof_v1(raw: bytes) -> _TerminalProofV1:
    """读取一条原终态五项 proof 的有界结构。

    Args:
        raw: 单条原 proof 的完整 CBOR。
    Returns:
        结构合法的单条原值。
    Raises:
        HostStoreSessionClearStageBodySchemaError: 形状、范围或尾随字节非法。
    """
    reader = _Reader(raw, 49)
    reader.expect(b"\x85")
    ordinal = reader.value_bytes(2, 2)
    _require(1 <= int.from_bytes(ordinal, "big") <= _MAX_MEMBERS)
    proof = _TerminalProofV1(
        ordinal, reader.value_uint(10, 7), reader.value_uint(_U64_MAX),
        reader.value_bytes(32, 32), reader.value_uint(2, 1),
    )
    reader.finish()
    return proof


def _encode_terminal_proof_v1(proof: _TerminalProofV1) -> bytes:
    """编码单条闭合终态 proof 结构。

    Args:
        proof: 原五项输入。
    Returns:
        唯一确定性 CBOR。
    Raises:
        HostStoreSessionClearStageBodySchemaError: 原值不合法。
    """
    _require(type(proof) is _TerminalProofV1)
    raw = b"\x85" + b"".join(_atom(value) for value in proof)
    _require(_decode_terminal_proof_v1(raw) == proof)
    return raw


def _member_root_v1(session_id: str, incarnation: int, generation: int, raw: bytes) -> bytes:
    """计算 S1a 定义的原始成员数组和清理范围共同根。

    Args:
        session_id: 固定原 session 身份。
        incarnation: 同一原实例。
        generation: 同一清理代。
        raw: 已经严格核对的原规范数组。
    Returns:
        此清理范围原成员数组的唯一根。
    Raises:
        HostStoreSessionClearStageBodySchemaError: 幅宽或编码不成立。
    """
    payload = b"\xa5" + _numeric_fields((1, session_id, incarnation, generation, raw))
    return sha256(_MEMBER_DOMAIN + len(payload).to_bytes(8, "big") + payload).digest()


_Op = HostStoreSessionClearOperationV1
_Stage = HostStoreSessionClearStageV1
_Outcome = HostStoreSessionClearOutcomeV1
_OP_NAMES = (
    "", "SESSION_CLEAR_INTENT_BEGIN_V1", "SESSION_CLEAR_ORIGINAL_CONNECTION_DEAD_V1",
    "SESSION_CLEAR_INTENT_RECOVER_V1", "SESSION_CLEAR_INTENT_ADVANCE_V1",
    "SESSION_CLEAR_EXTERNAL_STATE_RECOVERY_PENDING_V1", "SESSION_CLEAR_EXTERNAL_STATE_AUTHORITY_V1",
    "SESSION_CLEAR_FAIL_RECOVERABLE_V1", "SESSION_CLEAR_REPAIR_RESUME_V1",
)
_OUTCOME_NAMES = ("", "APPLIED", "IDEMPOTENT", "NO_ROW_CHANGED", "RECOVERY_PENDING", "FAILED_RECOVERABLE", "REPAIR_RESUMED")
_OPERATION_STAGES: dict[HostStoreSessionClearOperationV1, frozenset[HostStoreSessionClearStageV1]] = {
    _Op.BEGIN: frozenset({_Stage.BEGIN}),
    _Op.CONNECTION_DEAD: frozenset({_Stage.CONNECTION_DEAD}),
    _Op.RECOVERY_LEASE: frozenset({_Stage.RECOVERY_LEASE}),
    _Op.ADVANCE: frozenset({
        _Stage.SESSION_CLOSE_PREPARE, _Stage.SESSION_CLOSE_FINALIZE, _Stage.RUN_CANCEL_DRAIN, _Stage.ARCHIVE,
        _Stage.SWEEP, _Stage.REPLAY, _Stage.COMPLETE,
    }),
    _Op.AGGREGATE_RECOVERY_PENDING: frozenset({_Stage.RECOVERY_PENDING}),
    _Op.AGGREGATE_AUTHORITY_APPLIED: frozenset({_Stage.EXTERNAL_STATE_AUTHORITY_APPLIED}),
    _Op.FAIL_RECOVERABLE: frozenset({_Stage.FAIL_RECOVERABLE}),
    _Op.REPAIR_RESUME: frozenset({_Stage.REPAIR_RESUME}),
}
_ROLES = (
    (0, 0, 0), (1, 1, 1), (1, 1, 2), (2, 2, 3), (3, 3, 4),
)
_MODES = ("", "ONLINE_PRESENT", "REPLACEMENT_PRESENT_OR_ABSENT", "MAINTENANCE_PRESENT_OR_ABSENT")
_PURPOSES = ("", "SESSION_CANCEL", "HISTORY_CLEAR", "INTERACTIVE_NEW_SESSION", "WECHAT_UNINSTALL")
_PEERS = ("", "HOST_RUNTIME", "CLI", "WECHAT_SERVICE_MANAGER")
_CAPABILITIES = ("", "SESSION_CLOSE_AND_PURGE", "SESSION_HISTORY_CLEAR", "SESSION_REBIND_PURGE", "SESSION_UNINSTALL_PURGE")
_DEATH_REASONS = ("", "TRANSPORT_CLOSED", "FATAL_CHANNEL", "CHECKIN_REVOKED", "BROKER_BOOT_REPLACED")
_SESSION_STATES = ("", "active", "closing", "clearing", "closed", "clear_intent_absent_tombstone", "clearing_failed")
_BEGIN_STAGE_STATES = (
    (),
    ("PENDING", "PENDING", "NOT_REQUIRED", "PENDING", "PENDING"),
    ("NOT_REQUIRED", "NOT_REQUIRED", "PENDING", "PENDING", "PENDING"),
    ("NOT_REQUIRED", "NOT_REQUIRED", "NOT_REQUIRED", "PENDING", "NOT_REQUIRED"),
    ("NOT_REQUIRED", "NOT_REQUIRED", "NOT_REQUIRED", "PENDING", "NOT_REQUIRED"),
)
_ADVANCE_KINDS = ("", "ORIGINAL_ONLINE_CALLER", "HOST_CLEAR_RECOVERY_WORKER")
_PAYLOAD_SHAPES = (
    (0, None), (16, SessionClearBeginPayloadV1), (12, SessionClearConnectionDeadPayloadV1),
    (8, SessionClearRecoveryLeasePayloadV1), (3, SessionClearClosePreparePayloadV1),
    (8, SessionClearCloseFinalizePayloadV1), (7, SessionClearRunCancelDrainPayloadV1),
    (17, SessionClearArchivePayloadV1), (4, SessionClearSweepPayloadV1), (1, SessionClearReplayPayloadV1),
    (8, SessionClearCompletePayloadV1), (10, SessionClearAggregatePayloadV1), (10, SessionClearAggregatePayloadV1),
    (6, SessionClearFailRecoverablePayloadV1), (9, SessionClearRepairResumePayloadV1),
)


def _decode_payload(reader: _Reader, stage: HostStoreSessionClearStageV1) -> HostStoreSessionClearStagePayloadV1:
    """按确定阶段读取唯一的有序 payload。

    Args:
        reader: 位于 keys10 值的读取器。
        stage: 已知阶段判别码。
    Returns:
        对应闭合的 immutable payload。
    Raises:
        HostStoreSessionClearStageBodySchemaError: 错误大小、键、类型或边界。
    """
    reader.expect(_head(5, _PAYLOAD_SHAPES[stage][0]))
    u, b, t = reader.uint, reader.binary, reader.text
    ou, ob, ot = reader.optional_uint, reader.optional_binary, reader.optional_text
    match stage:
        case _Stage.BEGIN:
            return SessionClearBeginPayloadV1(
                t(0, 128), u(1, 1, 3), u(2, 1, 4), u(3, 1, 3), u(4, 1, 4), b(5), b(6), b(7, 16, 16), u(8, 1),
                ou(9, 0, _MAX_MEMBERS), ob(10, 1, _MAX_MEMBER_BYTES), ob(11),
                u(12, 0, 6), u(13, 1, 6), ot(14, 32), b(15),
            )
        case _Stage.CONNECTION_DEAD:
            return SessionClearConnectionDeadPayloadV1(
                b(0, 16, 16), b(1, 16, 16), u(2, 1), u(3, 1, 4), u(4, 1, _UTC_MAX), b(5),
                u(6, 0, 0), u(7, 1, 1), b(8, 1, 32768), u(9, 0, 4095), u(10, 1, 4096), b(11),
            )
        case _Stage.RECOVERY_LEASE:
            return SessionClearRecoveryLeasePayloadV1(
                u(0, 1, 3), b(1, 16, 16), u(2, 1), b(3), u(4, 1, _UTC_MAX), u(5, 1), b(6), u(7),
            )
        case _Stage.SESSION_CLOSE_PREPARE:
            return SessionClearClosePreparePayloadV1(b(0, 16, 16), b(1), u(2, 4, 4))
        case _Stage.SESSION_CLOSE_FINALIZE:
            return SessionClearCloseFinalizePayloadV1(
                b(0, 16, 16), t(1, 1024), b(2), u(3, 1, 2), b(4), ob(5, 16, 16), ob(6, 16, 16), ou(7, 1),
            )
        case _Stage.RUN_CANCEL_DRAIN:
            return SessionClearRunCancelDrainPayloadV1(u(0, 0, _MAX_MEMBERS), b(1), u(2), b(3), u(4), b(5), b(6))
        case _Stage.ARCHIVE:
            return SessionClearArchivePayloadV1(
                t(0, 128), u(1, 1, 1), ot(2, 32), t(3, 32), b(4), b(5), b(6), b(7), b(8, 1, 16384), b(9),
                u(10, 1, 2), b(11), ob(12, 16, 16), ou(13, 1), ob(14, 16, 16), ou(15, 1), b(16),
            )
        case _Stage.SWEEP:
            return SessionClearSweepPayloadV1(u(0), b(1), u(2), b(3))
        case _Stage.REPLAY:
            return SessionClearReplayPayloadV1(b(0))
        case _Stage.COMPLETE:
            return SessionClearCompletePayloadV1(u(0, 1, 6), ob(1), ob(2), ob(3), ob(4), ob(5), b(6), u(7, 0, 0))
        case _Stage.RECOVERY_PENDING | _Stage.EXTERNAL_STATE_AUTHORITY_APPLIED:
            return SessionClearAggregatePayloadV1(b(0), u(1, 1, 3), u(2, 3, 4), u(3, 1, 4), b(4), u(5, 0, 4096), b(6), u(7, 0, 4096), b(8), b(9))
        case _Stage.FAIL_RECOVERABLE:
            return SessionClearFailRecoverablePayloadV1(t(0, 96), b(1), u(2, 1, 10), u(3, 1, _UTC_MAX), b(4), b(5))
        case _Stage.REPAIR_RESUME:
            return SessionClearRepairResumePayloadV1(
                t(0, 96), b(1), u(2, 1, 10), u(3, 1, _UTC_MAX), b(4), t(5, 128), b(6), u(7, 1, 10), b(8),
            )
    raise HostStoreSessionClearStageBodySchemaError()


def _revision(value: str | None) -> bool:
    """检查允许空的原 128-bit 小写 revision。

    Args:
        value: 原归档修订文本或无前像。
    Returns:
        是否符合原修订格式。
    Raises:
        无。
    """
    return value is None or fullmatch(r"[0-9a-f]{32}", value) is not None


def _consistent_authority(kind: int, original: bytes | None, lease: bytes | None, fence: int | None) -> bool:
    """验证唯一允许的 ORIGINAL/WORKER 明确联合形状。

    Args:
        kind: 原推进权限判别。
        original: 原调用者实例。
        lease: 当前恢复租约。
        fence: 当前恢复 fence。
    Returns:
        非空分支是否唯一且完整。
    Raises:
        无。
    """
    return (kind == 1 and original is not None and lease is None and fence is None) or (
        kind == 2 and original is None and lease is not None and fence is not None
    )


def _validate_begin(draft: HostStoreSessionClearStageDraftV1, value: SessionClearBeginPayloadV1) -> None:
    """验证真实目的、成员范围与新建 tombstone 的唯一配对。

    Args:
        draft: 原 session scope。
        value: BEGIN payload 已符合标量宽度。
    Raises:
        HostStoreSessionClearStageBodySchemaError: 作用域、状态或成员根不合。
    """
    _require(
        (value.authority_mode, value.peer_class, value.capability) == _ROLES[value.purpose]
        and _revision(value.archive_revision_before)
    )
    if value.state_before == 0:
        _require(value.purpose in (3, 4) and value.state_after == 5)
    else:
        _require(value.state_before == 1 and value.state_after == (2 if value.purpose == 1 else 3))
    if value.purpose == 1:
        if (
            value.member_count is None or value.member_bytes is None or value.member_root_sha256 is None
            or draft.session_id is None or draft.session_incarnation is None or draft.clear_generation is None
        ):
            raise HostStoreSessionClearStageBodySchemaError()
        _require(
            len(_decode_active_members_v1(value.member_bytes)) == value.member_count
            and value.member_root_sha256 == _member_root_v1(
                draft.session_id, draft.session_incarnation, draft.clear_generation, value.member_bytes,
            )
        )
    else:
        _require((value.member_count, value.member_bytes, value.member_root_sha256) == (None, None, None))


def _validate_draft(draft: HostStoreSessionClearStageDraftV1) -> None:
    """验证闭合操作/阶段、原目的、版本、计数与条件型字段。

    Args:
        draft: 已通过固定 scalar 结构的原阶段内容。
    Raises:
        HostStoreSessionClearStageBodySchemaError: 任意阶段间组合失配。
    """
    op, stage, outcome, payload = draft.operation, draft.stage, draft.outcome, draft.payload
    _require(stage in _OPERATION_STAGES[op] and type(payload) is _PAYLOAD_SHAPES[stage][1])
    scope = (draft.session_id, draft.session_incarnation, draft.clear_generation, draft.row_version_after)
    if isinstance(payload, SessionClearAggregatePayloadV1):
        _require(scope == (None, None, None, None) and draft.stage_version == 1)
        _require((payload.peer_class, payload.capability) == _ROLES[payload.purpose][1:])
        if op == _Op.AGGREGATE_RECOVERY_PENDING:
            _require(outcome == _Outcome.RECOVERY_PENDING and payload.complete_count < payload.tracked_count)
        else:
            _require(outcome in (_Outcome.APPLIED, _Outcome.IDEMPOTENT) and payload.complete_count == payload.tracked_count)
        return
    _require(all(value is not None for value in scope))
    if isinstance(payload, SessionClearFailRecoverablePayloadV1):
        _require(outcome == _Outcome.FAILED_RECOVERABLE and draft.stage_version == draft.row_version_after)
    elif isinstance(payload, SessionClearRepairResumePayloadV1):
        _require(
            outcome == _Outcome.REPAIR_RESUMED and draft.stage_version == draft.row_version_after
            and payload.resumed_stage == payload.failed_stage
        )
    else:
        _require(outcome in (_Outcome.APPLIED, _Outcome.IDEMPOTENT, _Outcome.NO_ROW_CHANGED))
        _require(draft.stage_version == (payload.fence if isinstance(payload, SessionClearRecoveryLeasePayloadV1) else 1))
    if isinstance(payload, SessionClearBeginPayloadV1):
        _validate_begin(draft, payload)
    elif isinstance(payload, SessionClearConnectionDeadPayloadV1):
        _require(payload.member_ordinal < payload.member_count)
    elif isinstance(payload, SessionClearRecoveryLeasePayloadV1):
        _require(payload.fence == payload.prior_fence + 1 and (payload.action == 1) == (payload.prior_fence == 0))
    elif isinstance(payload, SessionClearCloseFinalizePayloadV1):
        _require(_consistent_authority(payload.advance_authority, payload.original_instance_id, payload.lease_id, payload.fence))
    elif isinstance(payload, SessionClearRunCancelDrainPayloadV1):
        _require(payload.cancelled_count + payload.already_terminal_count == payload.member_count)
    elif isinstance(payload, SessionClearArchivePayloadV1):
        _require(
            _revision(payload.revision_before) and _revision(payload.revision_after) and payload.revision_after != payload.revision_before
            and payload.prior_payload_root_sha256 != payload.new_payload_root_sha256
            and _consistent_authority(payload.current_authority, payload.original_instance_id, payload.lease_id, payload.fence)
            and (payload.original_connection_generation is not None) == (payload.current_authority == 1)
        )
    elif isinstance(payload, SessionClearCompletePayloadV1):
        _require(payload.final_session_state in (1, 4, 5))


def _read_draft(reader: _Reader) -> HostStoreSessionClearStageDraftV1:
    """读取 Body keys0..10 并核所有阶段组合。

    Args:
        reader: 已消费外层头的原游标。
    Returns:
        已核原结构的阶段内容。
    Raises:
        HostStoreSessionClearStageBodySchemaError: 外键、枚举或原值不合法。
    """
    _require(reader.uint(0, _BODY_SCHEMA, _BODY_SCHEMA) == _BODY_SCHEMA)
    _require(reader.uint(1, _VERSION, _VERSION) == _VERSION)
    op = _Op(reader.uint(2, 1, 8))
    session_id = reader.optional_text(3, 256)
    incarnation, generation = reader.optional_uint(4, 1), reader.optional_uint(5, 1)
    stage, version = _Stage(reader.uint(6, 1, 14)), reader.uint(7, 1)
    row_version, outcome = reader.optional_uint(8), _Outcome(reader.uint(9, 1, 6))
    reader.key(10)
    draft = HostStoreSessionClearStageDraftV1(
        op, session_id, incarnation, generation, stage, version, row_version, outcome, _decode_payload(reader, stage),
    )
    _validate_draft(draft)
    return draft


def _draft_prefix(draft: HostStoreSessionClearStageDraftV1) -> bytes:
    """产生用于独立 stage root 的完整 keys0..10 原 map。

    Args:
        draft: 精确类型的阶段内容。
    Returns:
        11 键规范 CBOR。
    Raises:
        HostStoreSessionClearStageBodySchemaError: DTO、标量或语义关系失配。
    """
    _require(
        type(draft) is HostStoreSessionClearStageDraftV1 and type(draft.operation) is _Op
        and type(draft.stage) is _Stage and type(draft.outcome) is _Outcome
        and type(draft.payload) is _PAYLOAD_SHAPES[draft.stage][1]
    )
    payload = draft.payload
    raw = b"\xab" + _numeric_fields((
        _BODY_SCHEMA, _VERSION, int(draft.operation), draft.session_id, draft.session_incarnation, draft.clear_generation,
        int(draft.stage), draft.stage_version, draft.row_version_after, int(draft.outcome),
    )) + b"\x0a" + _head(5, len(payload)) + _numeric_fields(payload)
    reader = _Reader(raw, _MAX_BODY_BYTES)
    reader.expect(b"\xab")
    _require(_read_draft(reader) == draft)
    reader.finish()
    return raw


def _stage_root(prefix: bytes, pre: bytes, post: bytes) -> bytes:
    """计算精确前缀和两份业务根共同绑定的原 stage root。

    Args:
        prefix: 唯一 11 键原 map。
        pre: 原前根。
        post: 原后根。
    Returns:
        唯一 stage root。
    Raises:
        HostStoreSessionClearStageBodySchemaError: 业务根非法。
    """
    _require(type(pre) is bytes and len(pre) == 32 and type(post) is bytes and len(post) == 32)
    return sha256(_STAGE_ROOT_DOMAIN + _frame(prefix) + pre + post).digest()


class HostStoreSessionClearBusinessRowV1(NamedTuple):
    """一个原物理表单列 PK 及确切全列行或空后像。"""

    table_code: int
    primary_key: str
    row: tuple[_Atom, ...] | None


class HostStoreSessionClearBusinessProofV1(NamedTuple):
    """同一原阶段由 owner 独立取得的完整前后成员。"""

    before: tuple[HostStoreSessionClearBusinessRowV1, ...]
    after: tuple[HostStoreSessionClearBusinessRowV1, ...]


_COLUMNS = (0, 63, 15, 13)
_INTEGERS = (frozenset(), frozenset({7, 8, 12, 13, 21, 23, 26, 40, 45, 53, 55, 59, 61}), frozenset({7, 10}), frozenset({7}))
_BLOBS = (frozenset(), frozenset({10, 20, 27, 34, 52}), frozenset(), frozenset())
_REQUIRED = (
    frozenset(), frozenset({0, 1, 2, 4, 5, 6, 7, 8, 29, 30, 31, 32, 33, 62}),
    frozenset({0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 14}), frozenset({0, 1, 2, 3, 4, 5, 6, 7, 9, 10, 11}),
)
_BUSINESS_EMPTY_ROOT = sha256(_BUSINESS_DOMAIN + bytes(4)).digest()


def _business_member(value: HostStoreSessionClearBusinessRowV1) -> tuple[int, bytes, bytes]:
    """按原表列类型重建一个成员，保留真实单列 PK 和完整行。

    Args:
        value: 原同一快照的物理成员。
    Returns:
        用于排序的表代码、PK-CBOR，及完整待散列成员。
    Raises:
        HostStoreSessionClearStageBodySchemaError: 表、PK、存储类型或原列个数不合。
    """
    _require(type(value) is HostStoreSessionClearBusinessRowV1)
    table, key, row = value
    _require(type(table) is int and 1 <= table <= 3 and type(key) is str)
    pk = b"\x81" + _atom(key)
    raw = b"\xf6"
    if row is not None:
        _require(type(row) is tuple and len(row) == _COLUMNS[table] and row[0] == key)
        for index, field in enumerate(row):
            if field is None:
                _require(index not in _REQUIRED[table])
            elif index in _INTEGERS[table]:
                _require(type(field) is int and -_I64_MAX - 1 <= field <= _I64_MAX)
            else:
                _require(type(field) is (bytes if index in _BLOBS[table] else str))
        raw = _head(4, len(row)) + b"".join(_atom(field) for field in row)
    return table, pk, bytes((table,)) + _frame(pk) + _frame(raw)


def _business_root(rows: tuple[HostStoreSessionClearBusinessRowV1, ...]) -> bytes:
    """按真实表编号和规范 PK-CBOR 字节顺序计算原根。

    Args:
        rows: 原完整成员集。
    Returns:
        原 u32 成员帧业务根。
    Raises:
        HostStoreSessionClearStageBodySchemaError: 重复成员、越界或行结构不合。
    """
    _require(type(rows) is tuple and len(rows) < 1 << 32)
    members = sorted((_business_member(row) for row in rows), key=lambda item: item[:2])
    digest = sha256(_BUSINESS_DOMAIN + len(members).to_bytes(4, "big"))
    previous: tuple[int, bytes] | None = None
    for table, pk, raw in members:
        _require(previous is None or previous < (table, pk))
        digest.update(_frame(raw))
        previous = table, pk
    return digest.digest()


def _business_views(
    draft: HostStoreSessionClearStageDraftV1, proof: HostStoreSessionClearBusinessProofV1,
) -> tuple[tuple[_Atom, ...] | None, tuple[_Atom, ...] | None]:
    """要求实际成员集与阶段选择、类型及原会话严格一致。

    Args:
        draft: 已核原阶段 Body 作用域与 payload。
        proof: 原完整前后快照的中立输入。
    Returns:
        单 session 分支的前后原生行，或非单 session 分支的空元组。
    Raises:
        HostStoreSessionClearStageBodySchemaError: 成员范围或实际前后像不合。
    """
    _require(type(proof) is HostStoreSessionClearBusinessProofV1)
    before, after = proof
    payload = draft.payload
    if isinstance(payload, SessionClearAggregatePayloadV1):
        _require(before == after == ())
        return None, None
    if isinstance(payload, SessionClearSweepPayloadV1):
        prior = {(member.table_code, member.primary_key) for member in before}
        post = {(member.table_code, member.primary_key) for member in after}
        _require(
            len(prior) == len(before) == len(after) == len(post) and prior == post
            and all(
                row.table_code in (2, 3) and row.row is not None and row.row[row.table_code - 1] == draft.session_id
                for row in before
            )
            and all(row.row is None for row in after)
            and sum(row.table_code == 2 for row in before) == payload.pending_deleted_count
            and sum(row.table_code == 3 for row in before) == payload.outbox_deleted_count
        )
        return None, None
    _require(len(before) == len(after) == 1)
    old, new = before[0], after[0]
    _require(old.table_code == new.table_code == 1 and old.primary_key == new.primary_key == draft.session_id)
    final = new.row
    if final is None:
        raise HostStoreSessionClearStageBodySchemaError()
    first = old.row
    _require(final[7] == draft.session_incarnation and final[8] == draft.row_version_after and final[13] == draft.clear_generation)
    if isinstance(payload, SessionClearBeginPayloadV1):
        absent = payload.state_before == 0
        _require((first is None) == absent and final[2] == _SESSION_STATES[payload.state_after])
        _require((final[1] == "__system_clear_intent__") == absent)
        _require(final[29:34] == _BEGIN_STAGE_STATES[payload.purpose] and final[62] == "ACTIVE")
        if first is not None:
            _require(first[2] == _SESSION_STATES[payload.state_before])
    elif first is None:
        raise HostStoreSessionClearStageBodySchemaError()
    if first is not None:
        previous_version = first[8]
        _require(
            type(previous_version) is int and previous_version + 1 == final[8]
            and first[7] == draft.session_incarnation and first[1] == final[1]
        )
        if draft.stage is not _Stage.BEGIN:
            _require(first[9:12] == final[9:12] and first[13:22] == final[13:22])
    return first, final


class HostStoreSessionClearA0EvidenceV1(NamedTuple):
    """原 A0 verifier 从同一已验回执形成的 typed 中立输入。"""

    fields: tuple[_Atom, ...]
    receipt_sha256: bytes


class HostStoreSessionClearHistoricalArchiveAuthorityV1(NamedTuple):
    """从原归档来源独立查证的历史变更 authority 六项。"""

    kind: str
    owner_build_sha256: bytes
    original_instance_id: bytes | None
    original_connection_generation: int | None
    recovery_lease_id: bytes | None
    recovery_fence: int | None


class HostStoreSessionClearHistoricalArchiveBaseV1(NamedTuple):
    """已验证历史归档从原规范输入和文件计算的确切八字段。"""

    archive_receipt_id: str
    archive_receipt_version: int
    revision_before: str | None
    revision_after: str
    prior_payload_root_sha256: bytes
    new_payload_root_sha256: bytes
    envelope_sha256: bytes
    full_file_sha256: bytes


class HostStoreSessionClearArchiveEvidenceV1(NamedTuple):
    """同一已查证的原 BEGIN 和历史归档原字节，独立于当前推进。"""

    begin_request_bytes: bytes
    historical_receipt_bytes: bytes
    historical_receipt_sha256: bytes
    historical_authority: HostStoreSessionClearHistoricalArchiveAuthorityV1
    historical_base: HostStoreSessionClearHistoricalArchiveBaseV1


class _A0(IntEnum):
    """原 0..102 已核投影中实际与阶段对应的字段位置。"""

    ORDINAL = 0
    OPERATION = 3
    OPERATION_VERSION = 4
    OPERATION_CLASS = 5
    REQUEST_SHA = 6
    REQUEST_BYTES = 7
    SEMANTIC_KEY = 8
    PRE_EPOCH = 9
    POST_EPOCH = 10
    PRE_ROOT = 11
    POST_ROOT = 12
    OUTCOME = 13
    RESULT_SHA = 14
    RESULT_BYTES = 15
    REQUEST_ID = 21
    TOKEN_ID = 22
    TOKEN_SHA = 23
    TOKEN_RETENTION = 24
    SESSION_ID = 25
    GENERATION = 26
    MODE = 27
    PURPOSE = 28
    INCARNATION = 29
    PRE_ROW_VERSION = 30
    POST_ROW_VERSION = 31
    PEER = 32
    CAPABILITY = 33
    PRECONDITION = 34
    AUTHORITY = 35
    INSTANCE = 36
    CONNECTION_GENERATION = 37
    CONNECTION_STATE = 38
    ENQUEUE = 39
    DEATH_REASON = 40
    DEATH_PREIMAGE = 41
    ACTIVE_COUNT = 42
    MEMBER_ROOT = 43
    STAGE = 44
    STAGE_VERSION = 45
    STAGE_ROOT = 46
    BARRIER = 47
    LOCATOR = 48
    SNAPSHOT = 49
    ARCHIVE_ID = 50
    ARCHIVE_FILE_SHA = 57
    HISTORICAL_ARCHIVE_KIND = 58
    ADVANCE_KIND = 64
    ADVANCE_GENERATION = 67
    CANCELLED_COUNT = 70
    OUTBOX_ROOT = 75
    EXTERNAL_IDENTITY = 76
    PAIRED_ROOT = 81
    LEASE = 82
    RECOVERY_EXPIRY = 85
    FAILURE = 86
    FAILED_AT = 90
    HUMAN_REPAIR_ID = 91
    REPAIR_CAPABILITY = 94
    COMMITTED_AT = 101
    PRIOR_SHA = 102


_STAGE_NAMES = (
    "", "BEGIN", "CONNECTION_DEAD", "RECOVERY_LEASE", "SESSION_CLOSE_PREPARE", "SESSION_CLOSE_FINALIZE", "RUN_CANCEL_DRAIN",
    "ARCHIVE", "SWEEP", "REPLAY", "COMPLETE", "RECOVERY_PENDING", "EXTERNAL_STATE_AUTHORITY_APPLIED",
    "FAIL_RECOVERABLE", "REPAIR_RESUME",
)


def _cell_to_digest(value: _Atom) -> bytes | None:
    """严格识别实际原 SQLite 小写摘要 TEXT 或 NULL。

    Args:
        value: 原摘要列值。
    Returns:
        对应的原 bytes 或 None。
    Raises:
        HostStoreSessionClearStageBodySchemaError: 不合法物理摘要。
    """
    if value is None:
        return None
    if type(value) is not str or fullmatch(r"[0-9a-f]{64}", value) is None:
        raise HostStoreSessionClearStageBodySchemaError()
    return bytes.fromhex(value)


def _row_echo(fields: tuple[_Atom, ...], row: tuple[_Atom, ...]) -> None:
    """比对阶段后像可见的原物理 lineage 和 A0 的共同原列。

    Args:
        fields: 已由原 A0 verifier 取得的完整事实。
        row: 同一阶段原实际 session 后像。
    Raises:
        HostStoreSessionClearStageBodySchemaError: scope、角色、token、连接状态或摘要漂移。
    """
    _require(
        (row[9], row[13], row[14], row[15], row[16], row[17], _cell_to_digest(row[18]),
         _cell_to_digest(row[19]), *row[20:25], _cell_to_digest(row[25]))
        == (
            fields[_A0.REQUEST_ID], fields[_A0.GENERATION], fields[_A0.MODE], fields[_A0.PURPOSE],
            fields[_A0.PEER], fields[_A0.CAPABILITY], fields[_A0.PRECONDITION], fields[_A0.AUTHORITY],
            fields[_A0.INSTANCE], fields[_A0.CONNECTION_GENERATION], fields[_A0.CONNECTION_STATE],
            fields[_A0.ENQUEUE], fields[_A0.DEATH_REASON], fields[_A0.DEATH_PREIMAGE],
        )
    )
    if fields[_A0.TOKEN_ID] is not None:
        _require(
            (row[10], _cell_to_digest(row[11]), row[12])
            == (fields[_A0.TOKEN_ID], fields[_A0.TOKEN_SHA], fields[_A0.TOKEN_RETENTION])
        )


def _advance_echo(
    fields: tuple[_Atom, ...], row: tuple[_Atom, ...] | None,
    kind: int, build: bytes, instance: bytes | None, generation: int | None, lease: bytes | None, fence: int | None,
) -> None:
    """比较 ADVANCE 当前分支与原 caller 或恢复 lease 的真实物理键。

    Args:
        fields: 原已核 A0 字段。
        row: 该阶段实际 session 后像。
        kind: 当前 authority 判别。
        build: 当前推进者原 build。
        instance: 原调用者实例或空。
        generation: 原调用者连接代或空。
        lease: 当前恢复 lease 或空。
        fence: 当前恢复 fence 或空。
    Raises:
        HostStoreSessionClearStageBodySchemaError: 原分支或继承键漂移。
    """
    _require(fields[_A0.ADVANCE_KIND: _A0.CANCELLED_COUNT] == (_ADVANCE_KINDS[kind], build, instance, generation, lease, fence))
    if kind == 1:
        _require(
            fields[_A0.CONNECTION_STATE] == "LIVE" and fields[_A0.ENQUEUE] == 0
            and (instance, generation) == (fields[_A0.INSTANCE], fields[_A0.CONNECTION_GENERATION])
            and row is not None and row[52:56] == (None, None, None, None)
        )
    else:
        _require(
            fields[_A0.CONNECTION_STATE] == "DISCONNECTED" and fields[_A0.ENQUEUE] == 1
            and row is not None and (row[52], row[53], _cell_to_digest(row[54])) == (lease, fence, build)
        )


def _failure_id(fields: tuple[_Atom, ...], value: SessionClearFailRecoverablePayloadV1) -> bytes:
    """绑定失败前驱实际 A0 的原自排除失败身份。

    Args:
        fields: 经原 A0 verifier 取得的确定回执字段。
        value: 当前 fail 的规范业务 payload。
    Returns:
        不包含自身、过渡后根或完整回执散列的身份。
    Raises:
        HostStoreSessionClearStageBodySchemaError: 原 frame 标量类型不符合设计。
    """
    facts = (
        fields[_A0.ORDINAL], fields[_A0.OPERATION], fields[_A0.OPERATION_VERSION], fields[_A0.SEMANTIC_KEY],
        fields[_A0.REQUEST_SHA], fields[_A0.SESSION_ID], fields[_A0.INCARNATION], fields[_A0.GENERATION],
        value.failed_stage, value.failure_code, value.failure_digest_sha256, value.failed_at_utc_us,
    )
    digest = sha256(_FAILURE_ID_DOMAIN)
    for item in facts:
        if type(item) is int and 0 <= item <= _I64_MAX:
            raw = item.to_bytes(8, "big")
        elif type(item) is str:
            try:
                raw = item.encode("utf-8")
            except UnicodeError:
                raise HostStoreSessionClearStageBodySchemaError() from None
        elif type(item) is bytes and len(item) == 32:
            raw = item
        else:
            raise HostStoreSessionClearStageBodySchemaError()
        digest.update(_frame(raw))
    return digest.digest()


def _completed_predecessor_roots(
    before: tuple[_Atom, ...], after: tuple[_Atom, ...], stage_count: int,
) -> tuple[bytes | None, ...]:
    """核实际已完成前置阶段及其不变根，按原用途决定空值。

    Args:
        before: 当前阶段原 session 前像。
        after: 当前阶段原 session 后像。
        stage_count: 在当前步骤前必须完成的阶段数。
    Returns:
        已核原前置阶段根，按原阶段顺序。
    Raises:
        HostStoreSessionClearStageBodySchemaError: 必需阶段未完成、根缺失或在本阶段被改变。
    """
    purpose = after[15]
    if type(purpose) is not str or purpose not in _PURPOSES[1:]:
        raise HostStoreSessionClearStageBodySchemaError()
    roots: list[bytes | None] = []
    applicable = _BEGIN_STAGE_STATES[_PURPOSES.index(purpose)][:stage_count]
    for index, (initial, root_column) in enumerate(zip(applicable, (36, 39, 43, 50, 51)[:stage_count], strict=True), 29):
        state = "APPLIED" if initial == "PENDING" else "NOT_REQUIRED"
        root = _cell_to_digest(before[root_column])
        _require(
            before[index] == after[index] == state
            and (root is None) == (state == "NOT_REQUIRED") and root == _cell_to_digest(after[root_column])
        )
        roots.append(root)
    return tuple(roots)


def _complete_echo(
    value: SessionClearCompletePayloadV1, before: tuple[_Atom, ...] | None, row: tuple[_Atom, ...],
) -> None:
    """核对 COMPLETE 前已完成的实际阶段状态与五份原根。

    Args:
        value: 当前规范 COMPLETE payload。
        before: 原仍 ACTIVE 的已完成必需阶段前像。
        row: 原实际完成后像。
    Raises:
        HostStoreSessionClearStageBodySchemaError: 未闭合阶段或根与其存在性不合。
    """
    purpose = row[15]
    absent = row[1] == "__system_clear_intent__"
    final_state = 5 if absent else 4 if purpose == "SESSION_CANCEL" else 1
    if before is None or before[62] != "ACTIVE":
        raise HostStoreSessionClearStageBodySchemaError()
    _require(
        purpose in _PURPOSES[1:] and (not absent or purpose in _PURPOSES[3:])
        and value.final_session_state == final_state and row[2] == _SESSION_STATES[final_state]
        and row[52:56] == (None, None, None, None) and row[62] == "COMPLETE"
    )
    expected = (
        value.session_close_root_sha256, value.run_drain_root_sha256, value.archive_root_sha256,
        value.sweep_root_sha256, value.replay_root_sha256,
    )
    _require(_completed_predecessor_roots(before, row, 5) == expected)


def _replay_echo(
    value: SessionClearReplayPayloadV1, before: tuple[_Atom, ...] | None, after: tuple[_Atom, ...],
) -> None:
    """核 REPLAY 的原本地先行阶段与这一步新根。

    Args:
        value: 本次原规范 REPLAY payload。
        before: 仍待重放的原 ACTIVE session。
        after: 同一作用域刚完成重放的后像。
    Raises:
        HostStoreSessionClearStageBodySchemaError: 原用途、前置阶段、重放后像不合。
    """
    if before is None:
        raise HostStoreSessionClearStageBodySchemaError()
    purpose = after[15]
    _require(
        purpose in ("SESSION_CANCEL", "HISTORY_CLEAR") and before[62] == after[62] == "ACTIVE"
        and before[33] == "PENDING" and before[51] is None and after[33] == "APPLIED"
        and _cell_to_digest(after[51]) == value.replay_root_sha256
    )
    _completed_predecessor_roots(before, after, 4)


def _recovery_echo(
    value: SessionClearRecoveryLeasePayloadV1, fields: tuple[_Atom, ...],
    before: tuple[_Atom, ...] | None, after: tuple[_Atom, ...],
) -> None:
    """用完整旧租约和原提交时钟区分获得、续期、接管。

    Args:
        value: 此次已分配的新租约及旧 fence。
        fields: 已核原 A0 的同次实际提交事实。
        before: 本次原 session 前像。
        after: 本次原 session 后像。
    Raises:
        HostStoreSessionClearStageBodySchemaError: 原旧租约、时钟、动作或后像不符。
    """
    if before is None:
        raise HostStoreSessionClearStageBodySchemaError()
    committed = fields[_A0.COMMITTED_AT]
    if type(committed) is not int or value.expires_at_utc_us <= committed:
        raise HostStoreSessionClearStageBodySchemaError()
    _require(
        fields[_A0.LEASE:_A0.RECOVERY_EXPIRY + 1] == value[1:5]
        and (after[52], after[53], _cell_to_digest(after[54]), after[55]) == value[1:5]
        and before[22:26] == after[22:26] and after[22:24] == ("DISCONNECTED", 1)
    )
    old_id, old_fence, old_build_text, old_expiry = before[52:56]
    if value.action == 1:
        _require((old_id, old_fence, old_build_text, old_expiry) == (None, None, None, None))
        return
    old_build = _cell_to_digest(old_build_text)
    _require(
        type(old_id) is bytes and len(old_id) == 16 and old_build is not None
        and type(old_expiry) is int and 0 < old_expiry <= _UTC_MAX and old_fence == value.prior_fence
    )
    if type(old_expiry) is not int:
        raise HostStoreSessionClearStageBodySchemaError()
    _require(old_expiry <= committed)
    if value.action == 2:
        _require(old_build == value.owner_build_sha256)


def _archive_history_echo(
    value: SessionClearArchivePayloadV1, fields: tuple[_Atom, ...], evidence: HostStoreSessionClearArchiveEvidenceV1 | None,
) -> None:
    """以独立已验归档事实绑定历史字段，与当前推进 authority 分开。

    Args:
        value: 现阶段规范 ARCHIVE 的原记录字段。
        fields: 当前已核 A0 的原物理键值。
        evidence: 从原 BEGIN 和原归档验真来源取得的历史证明。
    Raises:
        HostStoreSessionClearStageBodySchemaError: 独立证据缺失、原字节或历史 authority 漂移。
    """
    if type(evidence) is not HostStoreSessionClearArchiveEvidenceV1:
        raise HostStoreSessionClearStageBodySchemaError()
    historical = evidence.historical_authority
    base = evidence.historical_base
    _require(
        type(base) is HostStoreSessionClearHistoricalArchiveBaseV1
        and type(base.archive_receipt_id) is str and type(base.archive_receipt_version) is int
        and (base.revision_before is None or type(base.revision_before) is str) and type(base.revision_after) is str
        and all(type(root) is bytes for root in base[4:])
        and base == fields[_A0.ARCHIVE_ID:_A0.ARCHIVE_FILE_SHA + 1] == value[:8]
        and type(historical) is HostStoreSessionClearHistoricalArchiveAuthorityV1
        and type(historical.kind) is str and historical.kind in _ADVANCE_KINDS[1:]
        and type(historical.owner_build_sha256) is bytes and len(historical.owner_build_sha256) == 32
        and all(type(value) is int and 0 < value <= _I64_MAX for value in (
            historical.original_connection_generation, historical.recovery_fence,
        ) if value is not None)
        and all(type(value) is bytes and len(value) == 16 for value in (
            historical.original_instance_id, historical.recovery_lease_id,
        ) if value is not None)
        and type(evidence.begin_request_bytes) is bytes and 1 <= len(evidence.begin_request_bytes) <= 32768
        and sha256(evidence.begin_request_bytes).digest() == value.canonical_begin_request_sha256
        and type(evidence.historical_receipt_bytes) is bytes and evidence.historical_receipt_bytes == value.historical_receipt_bytes
        and type(evidence.historical_receipt_sha256) is bytes and evidence.historical_receipt_sha256 == value.historical_receipt_sha256
        and fields[_A0.HISTORICAL_ARCHIVE_KIND:_A0.ADVANCE_KIND] == historical
    )


def _payload_echo(
    draft: HostStoreSessionClearStageDraftV1, fields: tuple[_Atom, ...],
    before: tuple[_Atom, ...] | None, after: tuple[_Atom, ...] | None,
    archive_evidence: HostStoreSessionClearArchiveEvidenceV1 | None,
) -> None:
    """逐个匹配开放来源实际存在的 StagePayload 和原物理回执字段。

    Args:
        draft: 已严格检验的原阶段 Body 前缀。
        fields: 原 A0 的同一实际来源投影。
        before: 同一阶段实际原 session 前像。
        after: 同一阶段实际原 session 后像。
        archive_evidence: ARCHIVE 的独立原 BEGIN 和已验证历史来源。
    Raises:
        HostStoreSessionClearStageBodySchemaError: 分支、A0 或实际业务回读不相符。
    """
    value = draft.payload
    _require(archive_evidence is None or isinstance(value, SessionClearArchivePayloadV1))
    if isinstance(value, SessionClearAggregatePayloadV1):
        _require(
            (fields[_A0.PEER], fields[_A0.PURPOSE], fields[_A0.CAPABILITY], fields[_A0.AUTHORITY])
            == (_PEERS[value.peer_class], _PURPOSES[value.purpose], _CAPABILITIES[value.capability], value.authority_sha256)
            and fields[_A0.EXTERNAL_IDENTITY:_A0.PAIRED_ROOT + 1] == (value[0], *value[5:])
        )
        return
    if isinstance(value, SessionClearSweepPayloadV1):
        _require(fields[_A0.CANCELLED_COUNT + 2:_A0.OUTBOX_ROOT + 1] == value)
        return
    if after is None:
        raise HostStoreSessionClearStageBodySchemaError()
    _row_echo(fields, after)
    _require(fields[_A0.PRE_ROW_VERSION] == (0 if before is None else before[8]))
    if isinstance(value, SessionClearBeginPayloadV1):
        _require(
            (fields[_A0.REQUEST_ID], fields[_A0.MODE], fields[_A0.PURPOSE], fields[_A0.PEER], fields[_A0.CAPABILITY],
             fields[_A0.PRECONDITION], fields[_A0.AUTHORITY], fields[_A0.INSTANCE], fields[_A0.CONNECTION_GENERATION],
             fields[_A0.ACTIVE_COUNT], fields[_A0.MEMBER_ROOT])
            == (
                value.request_id, _MODES[value.authority_mode], _PURPOSES[value.purpose], _PEERS[value.peer_class],
                _CAPABILITIES[value.capability], value.precondition_sha256, value.authority_sha256, value.original_instance_id,
                value.original_connection_generation, value.member_count, value.member_root_sha256,
            )
            and (after[26], after[27], _cell_to_digest(after[28])) == (value.member_count, value.member_bytes, value.member_root_sha256)
        )
    elif isinstance(value, SessionClearConnectionDeadPayloadV1):
        committed = fields[_A0.COMMITTED_AT]
        _require(
            before is not None and before[22:24] == ("LIVE", value.enqueue_before)
            and type(committed) is int and value.observed_at_utc_us <= committed
            and (fields[_A0.INSTANCE], fields[_A0.CONNECTION_GENERATION], fields[_A0.DEATH_REASON],
                 fields[_A0.DEATH_PREIMAGE], fields[_A0.ENQUEUE], fields[_A0.REQUEST_BYTES])
            == (
                value.original_instance_id, value.original_connection_generation, _DEATH_REASONS[value.reason],
                value.death_preimage_sha256, value.enqueue_after, value.retry_request_bytes,
            )
        )
    elif isinstance(value, SessionClearRecoveryLeasePayloadV1):
        _recovery_echo(value, fields, before, after)
    elif isinstance(value, SessionClearClosePreparePayloadV1):
        _require(
            fields[_A0.BARRIER] == value.barrier_id and after[34] == value.barrier_id
            and _cell_to_digest(after[35]) == value.prepare_root_sha256 and after[2] == _SESSION_STATES[value.state_after]
        )
    elif isinstance(value, SessionClearCloseFinalizePayloadV1):
        _require(
            fields[_A0.BARRIER:_A0.SNAPSHOT + 1] == value[:3]
            and (after[34], after[37], _cell_to_digest(after[38])) == value[:3]
        )
        generation = fields[_A0.ADVANCE_GENERATION]
        if generation is not None and type(generation) is not int:
            raise HostStoreSessionClearStageBodySchemaError()
        _advance_echo(fields, after, value.advance_authority, value.owner_build_sha256, value.original_instance_id, generation, value.lease_id, value.fence)
    elif isinstance(value, SessionClearRunCancelDrainPayloadV1):
        _require(
            (fields[_A0.ACTIVE_COUNT], fields[_A0.MEMBER_ROOT], *fields[_A0.CANCELLED_COUNT:_A0.CANCELLED_COUNT + 2])
            == (value.member_count, value.member_root_sha256, value.cancelled_count, value.cancelled_root_sha256)
            and (after[26], _cell_to_digest(after[28]), after[40], _cell_to_digest(after[41]))
            == (value.member_count, value.member_root_sha256, value.cancelled_count, value.cancelled_root_sha256)
        )
    elif isinstance(value, SessionClearArchivePayloadV1):
        _archive_history_echo(value, fields, archive_evidence)
        _require(
            (after[44], after[45], after[46], after[47], _cell_to_digest(after[42]),
             _cell_to_digest(after[43]), _cell_to_digest(after[48]), _cell_to_digest(after[49])) == value[:8]
        )
        _advance_echo(
            fields, after, value.current_authority, value.current_owner_build_sha256, value.original_instance_id,
            value.original_connection_generation, value.lease_id, value.fence,
        )
    elif isinstance(value, (SessionClearFailRecoverablePayloadV1, SessionClearRepairResumePayloadV1)):
        expected = (
            value.failure_code, value.failure_digest_sha256, _STAGE_NAMES[value.failed_stage],
            value.failure_receipt_identity_sha256, value.failed_at_utc_us,
        )
        _require(fields[_A0.FAILURE:_A0.FAILED_AT + 1] == expected)
        row = after if isinstance(value, SessionClearFailRecoverablePayloadV1) else before
        _require(
            row is not None and (row[56], _cell_to_digest(row[57]), row[58], _cell_to_digest(row[60]), row[61]) == expected
            and before is not None and before[52:56] == after[52:56]
        )
        if isinstance(value, SessionClearFailRecoverablePayloadV1):
            _require(
                after[62] == "FAILED_RECOVERABLE" and after[59] == fields[_A0.ORDINAL]
                and value.receipt_chain_head_before_sha256 == fields[_A0.PRIOR_SHA]
                and value.failure_receipt_identity_sha256 == _failure_id(fields, value)
            )
        else:
            _require(
                before is not None and before[62] == "FAILED_RECOVERABLE" and after[62] == "ACTIVE"
                and after[56:62] == (None,) * 6 and fields[_A0.HUMAN_REPAIR_ID:_A0.REPAIR_CAPABILITY + 1]
                == (value.human_repair_receipt_id, value.human_repair_receipt_sha256, "CLI", "SESSION_CLEAR_REPAIR_RESUME")
            )


class HostStoreSessionClearStageBodyCodecV1:
    """清理阶段 Body 的纯规范编解码和原已核来源关联。"""

    @staticmethod
    def seal(
        draft: HostStoreSessionClearStageDraftV1, proof: HostStoreSessionClearBusinessProofV1,
    ) -> HostStoreSessionClearStageBodyV1:
        """从固定阶段和物理前后像形成原三个根。

        Args:
            draft: keys2..10 的原阶段输入。
            proof: 同一次原阶段的完整物理成员集。
        Returns:
            原 typed Body。
        Raises:
            HostStoreSessionClearStageBodySchemaError: 阶段、成员或根前像不合。
        """
        _require(type(proof) is HostStoreSessionClearBusinessProofV1)
        prefix = _draft_prefix(draft)
        pre, post = _business_root(proof.before), _business_root(proof.after)
        initial, final = _business_views(draft, proof)
        if isinstance(draft.payload, (SessionClearCompletePayloadV1, SessionClearReplayPayloadV1)):
            if final is None:
                raise HostStoreSessionClearStageBodySchemaError()
            if isinstance(draft.payload, SessionClearCompletePayloadV1):
                _complete_echo(draft.payload, initial, final)
            else:
                _replay_echo(draft.payload, initial, final)
        return HostStoreSessionClearStageBodyV1(draft, pre, post, _stage_root(prefix, pre, post))

    @staticmethod
    def encode(body: HostStoreSessionClearStageBodyV1) -> bytes:
        """编码原唯一 14 键 canonical result bytes。

        Args:
            body: 明确业务投影且具有正确 stage root 的 Body。
        Returns:
            原严格规范 CBOR。
        Raises:
            HostStoreSessionClearStageBodySchemaError: 不是精确 Body、原根不合或编码太长。
        """
        _require(type(body) is HostStoreSessionClearStageBodyV1)
        draft, pre, post, root = body
        prefix = _draft_prefix(draft)
        _require(type(root) is bytes and root == _stage_root(prefix, pre, post))
        if isinstance(draft.payload, SessionClearAggregatePayloadV1):
            _require(pre == post == _BUSINESS_EMPTY_ROOT)
        raw = b"\xae" + prefix[1:] + b"\x0b" + _atom(pre) + b"\x0c" + _atom(post) + b"\x0d" + _atom(root)
        _require(len(raw) <= _MAX_BODY_BYTES)
        return raw

    @staticmethod
    def decode(raw: bytes) -> HostStoreSessionClearStageBodyV1:
        """读取唯一原 14 键 Body，并按其实际原前缀复算 stage root。

        Args:
            raw: 原回执 canonical_result_bytes 候选。
        Returns:
            已检查精确类型、顺序、范围与 stage root 的 Body。
        Raises:
            HostStoreSessionClearStageBodySchemaError: 错编码、根或阶段事实。
        """
        reader = _Reader(raw, _MAX_BODY_BYTES)
        reader.expect(b"\xae")
        draft = _read_draft(reader)
        prefix = b"\xab" + raw[1:reader.offset]
        pre, post, root = reader.binary(11), reader.binary(12), reader.binary(13)
        reader.finish()
        if isinstance(draft.payload, SessionClearAggregatePayloadV1):
            _require(pre == post == _BUSINESS_EMPTY_ROOT)
        _require(root == _stage_root(prefix, pre, post))
        return HostStoreSessionClearStageBodyV1(draft, pre, post, root)

    @staticmethod
    def result_sha256(body: HostStoreSessionClearStageBodyV1) -> bytes:
        """按原结果域同时绑定 operation、版本和确切 14 键原字节。

        Args:
            body: 已核完整 canonical result Body。
        Returns:
            A0 key14 使用的确切域 SHA。
        Raises:
            HostStoreSessionClearStageBodySchemaError: 原 Body 无法规范编码。
        """
        raw = HostStoreSessionClearStageBodyCodecV1.encode(body)
        operation = _OP_NAMES[body.draft.operation].encode("ascii")
        return sha256(_RESULT_DOMAIN + _frame(operation) + _VERSION.to_bytes(4, "big") + _frame(raw)).digest()

    @staticmethod
    def assemble_result(
        evidence: HostStoreSessionClearA0EvidenceV1, proof: HostStoreSessionClearBusinessProofV1,
        *, archive_evidence: HostStoreSessionClearArchiveEvidenceV1 | None = None,
    ) -> HostStoreSessionClearStageResultV1:
        """在外层已核原 A0 和同一物理前后像下组装窄五项返回值。

        Args:
            evidence: 中央 owner 从实际查证的一条 A0 投影的原 103 字段与原摘要。
            proof: 同一操作原物理前后像。归档、scope、时钟和真实性由实际 owner 确认。
            archive_evidence: ARCHIVE 必需的独立原 BEGIN 和经原 owner 验真的历史归档来源。
        Returns:
            原 Body、receipt ordinal/SHA、post epoch 与 post root 的五项值。
        Raises:
            HostStoreSessionClearStageBodySchemaError: 原 Body、结果、物理回执或前后像不一致。
        """
        _require(type(evidence) is HostStoreSessionClearA0EvidenceV1)
        fields, digest = evidence
        _require(
            type(fields) is tuple and len(fields) == 103 and type(digest) is bytes and len(digest) == 32
            and all(value is None or type(value) is int or type(value) is str or type(value) is bytes for value in fields)
        )
        raw, ordinal, pre_epoch, post_epoch = (
            fields[_A0.RESULT_BYTES], fields[_A0.ORDINAL], fields[_A0.PRE_EPOCH], fields[_A0.POST_EPOCH],
        )
        if (
            type(raw) is not bytes or type(ordinal) is not int or type(pre_epoch) is not int or type(post_epoch) is not int
            or not 0 < ordinal <= _I64_MAX or ordinal != post_epoch or pre_epoch != post_epoch - 1
        ):
            raise HostStoreSessionClearStageBodySchemaError()
        body = HostStoreSessionClearStageBodyCodecV1.decode(raw)
        draft = body.draft
        _require(
            (fields[_A0.OPERATION], fields[_A0.OPERATION_VERSION], fields[_A0.OPERATION_CLASS], fields[_A0.OUTCOME])
            == (_OP_NAMES[draft.operation], _VERSION, "MUTATION", _OUTCOME_NAMES[draft.outcome])
            and (fields[_A0.SESSION_ID], fields[_A0.INCARNATION], fields[_A0.GENERATION], fields[_A0.POST_ROW_VERSION])
            == (draft.session_id, draft.session_incarnation, draft.clear_generation, draft.row_version_after)
            and (fields[_A0.STAGE], fields[_A0.STAGE_VERSION], fields[_A0.STAGE_ROOT])
            == (_STAGE_NAMES[draft.stage], draft.stage_version, body.stage_result_root_sha256)
            and (fields[_A0.PRE_ROOT], fields[_A0.POST_ROOT], fields[_A0.RESULT_SHA])
            == (body.pre_business_root_sha256, body.post_business_root_sha256, HostStoreSessionClearStageBodyCodecV1.result_sha256(body))
            and body == HostStoreSessionClearStageBodyCodecV1.seal(draft, proof)
        )
        before, after = _business_views(draft, proof)
        _payload_echo(draft, fields, before, after, archive_evidence)
        return HostStoreSessionClearStageResultV1(body, ordinal, digest, post_epoch, body.post_business_root_sha256)
