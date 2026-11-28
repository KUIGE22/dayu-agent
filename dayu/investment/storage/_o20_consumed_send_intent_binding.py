"""纯比较 Q30、留存的首叶绑定和独立读回的 C1 与 Host 投影。

投影相等只说明给定值相符。锁、真实来源、写员身份和提交证明由调用方验证；
本模块不构造 Host 操作线格式，也不写入或授予执行权限。
"""

from base64 import b64decode
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from re import compile as compile_pattern
from uuid import UUID

from dayu.investment.domain.agent_jobs import (
    verify_committed_c1_send_intent_v1,
    verify_send_intent_leaf_v1,
)
from dayu.investment.domain.invocation_authority_slot import (
    InvocationAuthoritySlotV1,
    invocation_authority_slot_fingerprint_v1,
)
from dayu.investment.domain.jobs import AgentRunOutcomeCommitRecordV1, JobRepositoryFailureError, JsonScalar
from dayu.investment.storage._q30_dispatch_codec import Q30DispatchProjection, decode_q30_dispatch_v1
from dayu.investment.storage.protocols import (
    ProviderSendAuthorityStoreResultV1,
    verify_provider_send_authority_fingerprint_v1,
)

_I64_MAX = (1 << 63) - 1
_PG_EPOCH_FROM_UNIX_US = 946_684_800_000_000
_RECEIPT_MAX_BYTES = 8192
_SHA256 = compile_pattern(r"[0-9a-f]{64}")
_SCOPE_KEYS = ("tenant_id", "invocation_id", "invocation_version", "intent_sha256")
_AUTHORITY_KEYS = (
    "send_authority_id", "send_authority_fence", "send_authority_issued_at", "send_authority_expires_at",
    "send_authority_request_fingerprint", "send_authority_fingerprint", "start_dispatch_version",
)
_DISPATCH_ORDINAL = 2
_ISSUE_FENCE = 1
_SLOT_SCHEMA_VERSION = 1
_ISSUE_ORDINAL = 1
_ISSUE_KIND = "SEND_AUTHORITY_ISSUED"
_CONSUMED = "CONSUMED"


class ConsumedSendIntentBindingError(ValueError):
    """原消费事件、Host 投影或 C1 首叶在纯比较中失配。"""


def _require_digest(value: str) -> None:
    """核对 value 为原小写 64-hex 摘要；类型或格式不符时抛 ValueError。"""
    if type(value) is not str or _SHA256.fullmatch(value) is None:
        raise ConsumedSendIntentBindingError("绑定摘要格式不符")


def _require_exact_integer(value: int, minimum: int, maximum: int) -> None:
    """核对 value 为闭区间内的精确整数，类型或范围不符时抛 ValueError。"""
    if type(value) is not int or not minimum <= value <= maximum:
        raise ConsumedSendIntentBindingError("绑定整数边界不符")


@dataclass(frozen=True, slots=True)
class ConsumedSendIntentQ30LocatorV1:
    """Q30 持久六字段键，事件序号固定为消费 ordinal 2。"""

    tenant_id: UUID
    invocation_id: UUID
    invocation_version: int
    intent_sha256: str
    event_ordinal: int
    event_sha256: str

    def __post_init__(self) -> None:
        """核对本值中的 UUID、版本、序号和摘要；格式不符时抛 ValueError。"""
        if any(type(value) is not UUID or value.int == 0 for value in (self.tenant_id, self.invocation_id)):
            raise ConsumedSendIntentBindingError("Q30 定位 UUID 不符")
        _require_exact_integer(self.invocation_version, 1, _I64_MAX)
        _require_exact_integer(self.event_ordinal, _DISPATCH_ORDINAL, _DISPATCH_ORDINAL)
        _require_digest(self.intent_sha256)
        _require_digest(self.event_sha256)


@dataclass(frozen=True, slots=True)
class ConsumedSendIntentHostCaptureV1:
    """Host 的稳定字段，保留请求和首叶原字节，独立于 C1 生命周期根。"""

    writer_binding_sha256: str
    operation_receipt_ordinal: int
    operation_receipt_sha256: str
    request_sha256: str
    result_sha256: str
    writer_epoch: int
    post_root_sha256: str
    request_ordinal: int
    lifecycle_ordinal: int
    provider_request_fingerprint: str
    send_intent_receipt_bytes: bytes
    send_intent_receipt_sha256: str

    def __post_init__(self) -> None:
        """核对本值中稳定字段的类型和边界；格式不符时抛 ValueError。"""
        for value in (
            self.writer_binding_sha256, self.operation_receipt_sha256, self.request_sha256,
            self.result_sha256, self.post_root_sha256, self.provider_request_fingerprint,
            self.send_intent_receipt_sha256,
        ):
            _require_digest(value)
        _require_exact_integer(self.operation_receipt_ordinal, 1, _I64_MAX)
        _require_exact_integer(self.writer_epoch, 1, _I64_MAX)
        _require_exact_integer(self.request_ordinal, 0, 0)
        _require_exact_integer(self.lifecycle_ordinal, 0, 0)
        leaf = self.send_intent_receipt_bytes
        if type(leaf) is not bytes or not 1 <= len(leaf) <= _RECEIPT_MAX_BYTES:
            raise ConsumedSendIntentBindingError("首叶字节边界不符")


@dataclass(frozen=True, slots=True)
class ConsumedSendIntentBindingV1:
    """从待验证的绑定行读取的 Q30 键与 Host 稳定字段。"""

    q30: ConsumedSendIntentQ30LocatorV1
    host: ConsumedSendIntentHostCaptureV1


def _verify_issued_scope(q30: Q30DispatchProjection, locator: ConsumedSendIntentQ30LocatorV1) -> None:
    """核对 locator、Q30 外层和早前发行捕获的键、时钟与原字节。

    核对事件自身的谱系，失配时抛 ValueError。
    """
    event = q30.event
    issued = q30.issued_event
    scope = (str(locator.tenant_id), str(locator.invocation_id), locator.invocation_version, locator.intent_sha256)
    if (
        tuple(event[key] for key in _SCOPE_KEYS) != scope
        or event["event_ordinal"] != locator.event_ordinal
        or tuple(issued[key] for key in _SCOPE_KEYS) != scope
        or issued["event_ordinal"] != _ISSUE_ORDINAL
        or issued["event_kind"] != _ISSUE_KIND
        or issued["occurred_at"] != event["send_authority_issued_at"]
        or issued["event_sha256"] != event["send_authority_fingerprint"]
    ):
        raise ConsumedSendIntentBindingError("Q30 消费和原发行谱系失配")
    raw = issued["event_bytes"]
    if type(raw) is not str:
        raise ConsumedSendIntentBindingError("Q30 没有原发行字节")
    issued_bytes = b64decode(raw, validate=True)
    if not issued_bytes or sha256(issued_bytes).hexdigest() != issued["event_sha256"]:
        raise ConsumedSendIntentBindingError("Q30 原发行字节摘要失配")


def _verify_original_issuer(
    q30: Q30DispatchProjection, issuer: ProviderSendAuthorityStoreResultV1, issuer_request_fingerprint: str,
) -> None:
    """以独立 Q29 发行投影复算原 FRAME，并核对 Q30 的完整发行字段。

    issuer 的绝对 UTC 微秒先换算为 C9 存储的 PG epoch 微秒文本。
    issuer_request_fingerprint 为独立发行请求指纹，字段漂移时抛 ValueError。
    """
    try:
        expected = verify_provider_send_authority_fingerprint_v1(issuer_request_fingerprint, issuer)
    except JobRepositoryFailureError:
        raise ConsumedSendIntentBindingError("独立 Q29 发行投影格式不符") from None
    event = q30.event
    if (
        expected != issuer.authority_fingerprint
        or issuer.send_authority_fence != _ISSUE_FENCE
        or event["correlation_id"] != str(issuer.correlation_id)
        or event["reserved_host_run_id"] != issuer.reserved_host_run_id
        or event["send_authority_id"] != str(issuer.send_authority_id)
        or event["send_authority_fence"] != issuer.send_authority_fence
        or event["send_authority_expires_at"] != str(issuer.send_authority_expires_at_utc_us - _PG_EPOCH_FROM_UNIX_US)
        or event["send_authority_issued_at"] != str(issuer.transaction_now_utc_us - _PG_EPOCH_FROM_UNIX_US)
        or event["start_dispatch_version"] != issuer.start_dispatch_version
        or event["authority_sink_key_sha256"] != issuer.sink_key_sha256
        or event["send_authority_fingerprint"] != expected
        or event["send_authority_request_fingerprint"] != issuer_request_fingerprint
    ):
        raise ConsumedSendIntentBindingError("Q30 与独立 Q29 发行前像失配")


def _verify_capture_scope(
    q30: Q30DispatchProjection,
    slot: InvocationAuthoritySlotV1,
    sink: str,
    *,
    mismatch: str,
) -> None:
    """核对独立父链与 Q30 内各项捕获。

    Args:
        q30: 已解码的消费事件及其任务、原尝试、历史租约和关联捕获。
        slot: 独立读回的原调用授权槽。
        sink: 独立父链给出的结果接收端摘要。
        mismatch: 捕获与独立身份失配时使用的固定诊断。
    Returns:
        无。
    Raises:
        ConsumedSendIntentBindingError: 捕获身份、授权组或原 B1 槽不一致。
        KeyError: 捕获缺少必需字段。
    """
    tenant = str(slot.tenant_id)
    job = str(slot.job_run_id)
    correlation = str(slot.correlation_id)
    attempt = str(slot.original_invocation_attempt_id)
    run = slot.reserved_host_run_id
    fence = slot.original_invocation_attempt_fence
    token = slot.original_invocation_attempt_token_sha256
    comparisons: tuple[tuple[Mapping[str, JsonScalar], dict[str, JsonScalar]], ...] = (
        (q30.event, {
            "tenant_id": tenant, "job_run_id": job, "correlation_id": correlation, "reserved_host_run_id": run,
            "original_invocation_attempt_id": attempt, "original_invocation_attempt_fence": fence,
            "original_invocation_attempt_token_sha256": token, "authority_sink_key_sha256": sink,
        }),
        (q30.job, {"tenant_id": tenant, "id": job}),
        (q30.original_attempt, {
            "tenant_id": tenant, "job_run_id": job, "id": attempt, "fence": fence, "lease_token_sha256": token,
        }),
        (q30.historical_lease, {
            "tenant_id": tenant, "job_run_id": job, "attempt_id": attempt, "fence": fence, "token_sha256": token,
        }),
        (q30.correlation, {
            "tenant_id": tenant, "job_run_id": job, "id": correlation, "reserved_host_run_id": run,
            "attempt_id": attempt, "idempotency_key": q30.job["idempotency_key"],
            "original_invocation_attempt_id": attempt, "original_invocation_attempt_fence": fence,
            "original_invocation_attempt_token_sha256": token, "sink_key_sha256": sink,
            "send_authority_state": _CONSUMED,
        }),
    )
    if any(row[key] != expected for row, fields in comparisons for key, expected in fields.items()):
        raise ConsumedSendIntentBindingError(mismatch)
    if any(q30.event[key] != q30.correlation[key] for key in _AUTHORITY_KEYS):
        raise ConsumedSendIntentBindingError("Q30 授权组与消费捕获失配")
    if (
        run != f"run_{slot.original_invocation_attempt_id.hex}"
        or q30.correlation["invocation_authority_slot_active"] is not True
        or q30.correlation["invocation_authority_slot_fingerprint"] != invocation_authority_slot_fingerprint_v1(slot)
    ):
        raise ConsumedSendIntentBindingError("Q30 原 B1 槽失配")


def _verify_c1_scope(q30: Q30DispatchProjection, original: AgentRunOutcomeCommitRecordV1) -> None:
    """以原 C1 身份核对 Q30 共有键和原 B1 槽。

    Args:
        q30: 已解码的消费事件及其父链捕获。
        original: 独立读回的原 C1 提交记录。
    Returns:
        无。
    Raises:
        ConsumedSendIntentBindingError: 原槽格式不合法或捕获与 C1 身份失配。
        KeyError: Q30 捕获缺少必需字段。
    """
    try:
        slot = InvocationAuthoritySlotV1(
            schema_version=_SLOT_SCHEMA_VERSION, tenant_id=UUID(original.tenant_id.value),
            job_run_id=original.job_run_id, correlation_id=original.correlation_id,
            reserved_host_run_id=original.reserved_host_run_id,
            original_invocation_attempt_id=original.original_invocation_attempt_id,
            original_invocation_attempt_fence=original.original_invocation_attempt_fence,
            original_invocation_attempt_token_sha256=original.original_invocation_attempt_token_sha256,
        )
    except ValueError:
        raise ConsumedSendIntentBindingError("Q30 原 B1 槽格式不符") from None
    _verify_capture_scope(q30, slot, original.sink_key_sha256, mismatch="Q30 捕获与原 C1 身份失配")


def verify_consumed_send_intent_recovery_v1(
    q30: ConsumedSendIntentQ30LocatorV1,
    q30_event_bytes: bytes,
    retained: ConsumedSendIntentBindingV1,
    expected_host: ConsumedSendIntentHostCaptureV1,
    *,
    issued_event_bytes: bytes,
    expected_slot: InvocationAuthoritySlotV1,
    dispatch_occurred_at_utc_us: int,
    expected_issuer: ProviderSendAuthorityStoreResultV1,
    issuer_request_fingerprint: str,
    max_q30_bytes: int,
) -> None:
    """比较独立读回的消费、发行和 Host 原件，不要求消费后的 C1。

    输入必须由调用方从各自读取边界取得。

    Args:
        q30: 独立读回的消费事件精确定位。
        q30_event_bytes: 对应的原消费事件字节。
        retained: 持久化的消费绑定记录。
        expected_host: 独立取得的 Host 首发提交投影。
        issued_event_bytes: 独立读回的原发行事件字节。
        expected_slot: 原父链的调用授权槽。
        dispatch_occurred_at_utc_us: 持久消费事件行的 UTC 微秒。
        expected_issuer: 独立读回的原 Q29 发行投影。
        issuer_request_fingerprint: 原发行请求指纹。
        max_q30_bytes: 原消费事件允许的最大字节数。
    Returns:
        无。
    Raises:
        ConsumedSendIntentBindingError: 类型、绑定、事件、发行、父链、时序或首叶失配。
        ValueError: 捕获的时间文本或内嵌发行字节编码无法解析。
        KeyError: Q30 捕获缺少必需字段。
    """
    if (
        type(q30) is not ConsumedSendIntentQ30LocatorV1
        or type(retained) is not ConsumedSendIntentBindingV1
        or type(retained.q30) is not ConsumedSendIntentQ30LocatorV1
        or type(retained.host) is not ConsumedSendIntentHostCaptureV1
        or type(expected_host) is not ConsumedSendIntentHostCaptureV1
        or type(issued_event_bytes) is not bytes
        or type(expected_slot) is not InvocationAuthoritySlotV1
    ):
        raise ConsumedSendIntentBindingError("恢复缺少精确读回类型")
    if retained.q30 != q30 or retained.host != expected_host:
        raise ConsumedSendIntentBindingError("恢复绑定或独立 Host 投影失配")
    if expected_host.operation_receipt_ordinal != expected_host.writer_epoch:
        raise ConsumedSendIntentBindingError("恢复 Host 回执序号与 epoch 失配")
    try:
        projection = decode_q30_dispatch_v1(q30_event_bytes, q30.event_sha256, max_bytes=max_q30_bytes)
        leaf_run_id = verify_send_intent_leaf_v1(
            expected_host.send_intent_receipt_bytes, expected_host.send_intent_receipt_sha256,
            request_ordinal=expected_host.request_ordinal,
        )
    except ValueError as error:
        raise ConsumedSendIntentBindingError("恢复原事件或首叶格式失配") from error
    _verify_issued_scope(projection, q30)
    _verify_original_issuer(projection, expected_issuer, issuer_request_fingerprint)
    _verify_capture_scope(
        projection, expected_slot, expected_issuer.sink_key_sha256, mismatch="恢复 Q30 与原父链失配",
    )
    occurred = projection.event["occurred_at"]
    if type(occurred) is not str or occurred in ("infinity", "-infinity"):
        raise ConsumedSendIntentBindingError("恢复 Q30 消费时刻无效")
    occurred_utc_us = int(occurred) + _PG_EPOCH_FROM_UNIX_US
    if type(dispatch_occurred_at_utc_us) is not int or occurred_utc_us != dispatch_occurred_at_utc_us:
        raise ConsumedSendIntentBindingError("恢复 Q30 发生时间与持久行失配")
    if not expected_issuer.transaction_now_utc_us <= occurred_utc_us < expected_issuer.send_authority_expires_at_utc_us:
        raise ConsumedSendIntentBindingError("恢复 Q30 消费时刻超出原发行范围")
    embedded = projection.issued_event["event_bytes"]
    if type(embedded) is not str or b64decode(embedded, validate=True) != issued_event_bytes:
        raise ConsumedSendIntentBindingError("恢复原发行字节与 Q30 捕获失配")
    if leaf_run_id is None or leaf_run_id != projection.event["reserved_host_run_id"]:
        raise ConsumedSendIntentBindingError("恢复 Host 首叶与原消费失配")


def verify_consumed_send_intent_binding_v1(
    q30: ConsumedSendIntentQ30LocatorV1,
    q30_event_bytes: bytes,
    retained: ConsumedSendIntentBindingV1 | None,
    expected_host: ConsumedSendIntentHostCaptureV1 | None,
    original_c1: AgentRunOutcomeCommitRecordV1,
    *,
    expected_issuer: ProviderSendAuthorityStoreResultV1,
    issuer_request_fingerprint: str,
    max_q30_bytes: int,
) -> None:
    """精确验证给定的 Q30、绑定行、独立 Host 投影和原 C1 成功结果。

    q30 与 q30_event_bytes 为事件定位及原字节，max_q30_bytes 是完整事件预算。
    retained 与 expected_host 来自两个读取边界，original_c1 保存原 C1 信封。
    expected_issuer 和 issuer_request_fingerprint 来自同一 Q30 调用的独立 Q29 发行读回。
    发行请求指纹与 Host 首叶中的客户端请求指纹各自比较。
    完全匹配时返回 None；缺少记录、类型或证据不符时抛 ConsumedSendIntentBindingError。
    """
    if (
        type(q30) is not ConsumedSendIntentQ30LocatorV1
        or type(retained) is not ConsumedSendIntentBindingV1
        or type(retained.q30) is not ConsumedSendIntentQ30LocatorV1
        or type(retained.host) is not ConsumedSendIntentHostCaptureV1
        or type(expected_host) is not ConsumedSendIntentHostCaptureV1
        or type(original_c1) is not AgentRunOutcomeCommitRecordV1
    ):
        raise ConsumedSendIntentBindingError("缺少消费绑定或精确读回类型")
    if retained.q30 != q30 or retained.host != expected_host:
        raise ConsumedSendIntentBindingError("绑定的 Q30 或独立 Host 投影失配")
    if expected_host.operation_receipt_ordinal != expected_host.writer_epoch:
        raise ConsumedSendIntentBindingError("Host 操作回执序号与其写后 epoch 失配")

    decoded: Q30DispatchProjection
    try:
        decoded = decode_q30_dispatch_v1(q30_event_bytes, q30.event_sha256, max_bytes=max_q30_bytes)
    except ValueError:
        raise ConsumedSendIntentBindingError("Q30 消费事件线格式或摘要失配") from None
    _verify_issued_scope(decoded, q30)
    _verify_original_issuer(decoded, expected_issuer, issuer_request_fingerprint)
    try:
        verify_committed_c1_send_intent_v1(
            original_c1, receipt_bytes=expected_host.send_intent_receipt_bytes,
            receipt_sha256=expected_host.send_intent_receipt_sha256,
            request_fingerprint=expected_host.provider_request_fingerprint,
        )
    except ValueError:
        raise ConsumedSendIntentBindingError("原 C1 或首 SEND_INTENT 失配") from None
    _verify_c1_scope(decoded, original_c1)
