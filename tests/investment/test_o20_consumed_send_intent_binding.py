"""验证合成 Q30、Host 和原 C1 首 SEND_INTENT 的冷读比较。"""

from base64 import b64encode
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from hashlib import sha256
from inspect import signature
from uuid import UUID

import pytest

from dayu.contracts import agent_execution as contracts
from dayu.investment.domain.agent_jobs import (
    validate_agent_run_outcome_wire_v1,
    verify_committed_c1_send_intent_v1,
)
from dayu.investment.domain.identifiers import TenantId
from dayu.investment.domain.invocation_authority_slot import (
    InvocationAuthoritySlotV1,
    invocation_authority_slot_fingerprint_v1,
)
from dayu.investment.domain.jobs import (
    AgentRunNativeOutcomeV1,
    AgentRunOutcomeCommitRecordV1,
    AgentRunOutcomeCommitRequestV1,
    JsonScalar,
)
from dayu.investment.storage._o20_consumed_send_intent_binding import (
    ConsumedSendIntentBindingError,
    ConsumedSendIntentBindingV1,
    ConsumedSendIntentHostCaptureV1,
    ConsumedSendIntentQ30LocatorV1,
    verify_consumed_send_intent_binding_v1,
    verify_consumed_send_intent_recovery_v1,
)
from dayu.investment.storage._q30_dispatch_codec import Q30DispatchProjection, encode_q30_dispatch_v1
from dayu.investment.storage.protocols import ProviderSendAuthorityStoreResultV1
from tests.investment.test_agent_execution_outcome_contract import _C1_GOLDENS, _c2_native_record
from tests.investment.test_q30_dispatch_codec import _golden_projection

_Q30_BUDGET = 16_384
_PG_EPOCH_US = 946_684_800_000_000
_INVOCATION = UUID(int=901)
_AUTHORITY = UUID(int=902)
_LEASE = UUID(int=903)
_INTENT = sha256(b"synthetic.r3.invocation").hexdigest()
_REQUEST_SHA = sha256(b"synthetic.r3.issued.request").hexdigest()
_BINDING_SHA = sha256(b"synthetic.r3.issued.binding").hexdigest()
_DIFFERENT_SHA = sha256(b"synthetic.r3.other").hexdigest()


def _original_c1(history: contracts.ReceiptSetV1) -> AgentRunOutcomeCommitRecordV1:
    """为 history 重建完整合法 C1，包括独立的历史域哈希；形状不符时抛 ValueError。"""
    initial = contracts.parse_generic_document_hash_input_v1(_C1_GOLDENS["G23_FINAL_RESULT_AFTER_NORMAL_SET"][0])
    body = contracts.parse_outcome_document_body_v1(initial.canonical_bytes)
    document = contracts.build_outcome_document_v1(replace(
        body, identity=replace(body.identity, original_attempt_id=history.original_attempt_id),
        lifecycle_receipt_set_sha256=contracts.hash_receipt_set_v1(history),
    ))
    envelope = contracts.build_run_outcome_envelope_v1(document, history)
    return AgentRunOutcomeCommitRecordV1(
        TenantId(envelope.tenant_id.hex), envelope.sink_key_sha256, envelope.job_run_id,
        envelope.correlation_id, envelope.reserved_host_run_id, envelope.original_attempt_id,
        envelope.original_fence, envelope.original_token_sha256, envelope.initial_completing_attempt_id,
        envelope.initial_completing_fence, envelope.initial_completing_token_sha256,
        AgentRunNativeOutcomeV1(envelope.host_invocation_outcome.value), envelope.canonical_envelope_bytes,
        envelope.envelope_sha256, envelope.result_schema_name, envelope.result_schema_version,
        envelope.result_canonical_bytes, envelope.result_sha256, datetime(2026, 11, 22, tzinfo=UTC),
    )


def _authority_frame(issuer: ProviderSendAuthorityStoreResultV1, request_sha: str) -> bytes:
    """依据原 staged-O20 SQL 的字段顺序编码合成签发行；返回原 FRAME。"""
    fields = (
        "PROVIDER_SEND_AUTHORITY_V1", request_sha, str(issuer.schema_version), issuer.correlation_id.hex,
        issuer.reserved_host_run_id, issuer.send_authority_id.hex, str(issuer.send_authority_fence),
        str(issuer.send_authority_expires_at_utc_us), str(issuer.start_dispatch_version),
        issuer.sink_key_sha256, issuer.binding_fingerprint, str(issuer.transaction_now_utc_us),
    )
    return b"".join(str(len(raw)).encode("ascii") + b":" + raw for raw in (field.encode("utf-8") for field in fields))


def _new_issuer(
    original: AgentRunOutcomeCommitRecordV1, first: contracts.ReceiptEntryV1,
) -> ProviderSendAuthorityStoreResultV1:
    """构造独立于 Q30 解码结果的合成 Q29 发行元组，返回原发行字段及摘要。"""
    intent_at = first.receipt.occurred_at_utc_us
    issuer = ProviderSendAuthorityStoreResultV1(
        schema_version=1, correlation_id=original.correlation_id, reserved_host_run_id=original.reserved_host_run_id,
        send_authority_id=_AUTHORITY, send_authority_fence=1, send_authority_expires_at_utc_us=intent_at + 2_000_000,
        start_dispatch_version=0, sink_key_sha256=original.sink_key_sha256, binding_fingerprint=_BINDING_SHA,
        authority_fingerprint=_DIFFERENT_SHA, transaction_now_utc_us=intent_at - 2,
    )
    return replace(issuer, authority_fingerprint=sha256(_authority_frame(issuer, _REQUEST_SHA)).hexdigest())


def _new_capture(
    original: AgentRunOutcomeCommitRecordV1, first: contracts.ReceiptEntryV1,
    issuer: ProviderSendAuthorityStoreResultV1, request_sha: str = _REQUEST_SHA,
) -> Q30DispatchProjection:
    """沿 C9 字段模板组装原键、原发行及消费一致的全组合成捕获。"""
    template = _golden_projection()
    tenant = str(UUID(original.tenant_id.value))
    job = str(original.job_run_id)
    arc = str(original.correlation_id)
    attempt = str(original.original_invocation_attempt_id)
    fence = original.original_invocation_attempt_fence
    token = original.original_invocation_attempt_token_sha256
    run = original.reserved_host_run_id
    intent_at = first.receipt.occurred_at_utc_us
    issued_us, expires_us = issuer.transaction_now_utc_us, issuer.send_authority_expires_at_utc_us
    issue_pg_us = str(issued_us - _PG_EPOCH_US)
    consume_pg_us = str(intent_at + 1 - _PG_EPOCH_US)
    lease_end_pg_us = str(expires_us - _PG_EPOCH_US)
    issued_bytes = _authority_frame(issuer, request_sha)
    authority: dict[str, JsonScalar] = {
        "send_authority_id": str(issuer.send_authority_id), "send_authority_fence": issuer.send_authority_fence,
        "send_authority_issued_at": issue_pg_us, "send_authority_expires_at": lease_end_pg_us,
        "send_authority_request_fingerprint": request_sha,
        "send_authority_fingerprint": sha256(issued_bytes).hexdigest(),
        "start_dispatch_version": issuer.start_dispatch_version,
    }
    slot = InvocationAuthoritySlotV1(
        schema_version=1, tenant_id=UUID(tenant), job_run_id=UUID(job), correlation_id=UUID(arc),
        reserved_host_run_id=run, original_invocation_attempt_id=UUID(attempt),
        original_invocation_attempt_fence=fence, original_invocation_attempt_token_sha256=token,
    )
    original_lineage: dict[str, JsonScalar] = {
        "original_invocation_attempt_id": attempt, "original_invocation_attempt_fence": fence,
        "original_invocation_attempt_token_sha256": token,
    }
    scope: dict[str, JsonScalar] = {
        "tenant_id": tenant, "invocation_id": str(_INVOCATION), "invocation_version": 1, "intent_sha256": _INTENT,
    }
    return Q30DispatchProjection(
        event={
            **template.event, **scope, **authority, **original_lineage, "occurred_at": consume_pg_us,
            "job_run_id": job, "correlation_id": arc, "reserved_host_run_id": run,
            "authority_sink_key_sha256": original.sink_key_sha256,
        },
        issued_event={
            **template.issued_event, **scope, "event_ordinal": 1, "event_kind": "SEND_AUTHORITY_ISSUED",
            "event_bytes": b64encode(issued_bytes).decode("ascii"), "event_sha256": authority["send_authority_fingerprint"],
            "occurred_at": issue_pg_us,
        },
        job={
            **template.job, "tenant_id": tenant, "id": job, "state": "leased", "current_attempt_number": 1,
            "idempotency_key": "synthetic.research.job",
            "available_at": issue_pg_us, "deadline_at": lease_end_pg_us,
            "created_at": issue_pg_us, "updated_at": issue_pg_us, "completed_at": None, "safe_failure_code": None,
            "cancel_requested_at": None, "cancel_reason": None,
        },
        original_attempt={
            **template.original_attempt, "tenant_id": tenant, "job_run_id": job, "id": attempt, "state": "leased",
            "attempt_number": 1, "fence": fence, "lease_token_sha256": token,
            "claimed_at": issue_pg_us, "lease_expires_at": lease_end_pg_us, "last_heartbeat_at": None,
            "created_at": issue_pg_us, "updated_at": issue_pg_us, "finished_at": None, "safe_failure_code": None,
        },
        historical_lease={
            **template.historical_lease, "tenant_id": tenant, "job_run_id": job, "attempt_id": attempt,
            "id": str(_LEASE), "fence": fence, "token_sha256": token,
            "acquired_at": issue_pg_us, "expires_at": lease_end_pg_us, "released_at": None, "release_reason": None,
            "created_at": issue_pg_us, "updated_at": issue_pg_us,
        },
        correlation={
            **template.correlation, **authority, **original_lineage, "tenant_id": tenant, "job_run_id": job,
            "id": arc, "attempt_id": attempt, "reserved_host_run_id": run, "state": "reserved", "observed_at": None,
            "idempotency_key": "synthetic.research.job",
            "send_authority_state": "CONSUMED", "sink_key_sha256": original.sink_key_sha256,
            "updated_at": consume_pg_us, "created_at": issue_pg_us, "invocation_authority_slot_active": True,
            "invocation_authority_slot_fingerprint": invocation_authority_slot_fingerprint_v1(slot),
            "last_observation_sha256": None,
        },
    )


def _host_capture(first: contracts.ReceiptEntryV1) -> ConsumedSendIntentHostCaptureV1:
    """使用合成 Host 读回元数据及原 C1 叶构造稳定投影，类型不符时抛 ValueError。"""
    return ConsumedSendIntentHostCaptureV1(
        writer_binding_sha256=sha256(b"synthetic.host.binding").hexdigest(),
        operation_receipt_ordinal=8,
        operation_receipt_sha256=sha256(b"synthetic.host.receipt").hexdigest(),
        request_sha256=sha256(b"synthetic.host.request").hexdigest(),
        result_sha256=sha256(b"synthetic.host.result").hexdigest(),
        writer_epoch=8,
        post_root_sha256=sha256(b"synthetic.host.post-root").hexdigest(),
        request_ordinal=first.receipt.request_ordinal,
        lifecycle_ordinal=first.lifecycle_ordinal,
        provider_request_fingerprint=first.request_fingerprint,
        send_intent_receipt_bytes=contracts.encode_run_provider_receipt_v1(first.receipt),
        send_intent_receipt_sha256=first.receipt_sha256,
    )


@dataclass(frozen=True, slots=True)
class _Example:
    """保留 C9/C1 原字节与分别比较的两份合成 Host 读回。"""

    capture: Q30DispatchProjection
    history: contracts.ReceiptSetV1
    original: AgentRunOutcomeCommitRecordV1
    host: ConsumedSendIntentHostCaptureV1
    issuer: ProviderSendAuthorityStoreResultV1


@pytest.fixture
def example() -> _Example:
    """返回身份和状态一致的合成正例；原合约校验失败时传播异常。"""
    history = contracts.parse_receipt_set_v1(_C1_GOLDENS["G22_COMPLETE_NORMAL_SET"][0])
    # C1 的独立向量允许任意原 attempt 和 run。本正例重建二者符合真实 B1 保留关系的信封。
    attempt = UUID(hex=history.reserved_host_run_id.removeprefix("run_"))
    history = replace(history, original_attempt_id=attempt)
    original = _original_c1(history)
    first = history.entries[0]
    issuer = _new_issuer(original, first)
    return _Example(_new_capture(original, first, issuer), history, original, _host_capture(first), issuer)


def _q30_inputs(
    original: AgentRunOutcomeCommitRecordV1, raw: bytes,
) -> ConsumedSendIntentQ30LocatorV1:
    """用原已知投影和事件原字节构建六字段 locator，字段不符时抛 ValueError。"""
    return ConsumedSendIntentQ30LocatorV1(
        UUID(original.tenant_id.value), _INVOCATION, 1, _INTENT, 2, sha256(raw).hexdigest(),
    )


def _check(case: _Example, *, issuer_request_fingerprint: str = _REQUEST_SHA) -> None:
    """使用合成前像及两份不同对象执行精确比较，证据失配时抛 ValueError。"""
    raw = encode_q30_dispatch_v1(case.capture, max_bytes=_Q30_BUDGET)
    locator = _q30_inputs(case.original, raw)
    retained = ConsumedSendIntentBindingV1(locator, replace(case.host))
    verify_consumed_send_intent_binding_v1(
        locator, raw, retained, case.host, case.original, expected_issuer=case.issuer,
        issuer_request_fingerprint=issuer_request_fingerprint, max_q30_bytes=_Q30_BUDGET,
    )


def test_coherent_synthetic_readback(example: _Example) -> None:
    """完整正例可读回，Host 与 C1 生命周期根分离，失配时抛异常。"""
    assert example.host.post_root_sha256 != contracts.hash_receipt_set_v1(example.history)
    assert example.host.provider_request_fingerprint != _REQUEST_SHA
    _check(example)


def test_equal_c1_leaf_bytes_cannot_splice_a_different_client_request(example: _Example) -> None:
    """构造合法 C1 B，首叶字节与 A 相同但请求指纹不同，比较必须拒绝。"""
    history = replace(example.history, entries=tuple(
        replace(entry, request_fingerprint=_DIFFERENT_SHA) for entry in example.history.entries
    ))
    original_b = _original_c1(history)
    c1_b = contracts.parse_run_outcome_envelope_v1(original_b.envelope_bytes)
    first_b = contracts.parse_receipt_set_v1(c1_b.lifecycle_receipt_set_canonical_bytes).entries[0]
    assert contracts.encode_run_provider_receipt_v1(first_b.receipt) == example.host.send_intent_receipt_bytes
    assert first_b.receipt_sha256 == example.host.send_intent_receipt_sha256
    assert first_b.request_fingerprint != example.host.provider_request_fingerprint
    with pytest.raises(ConsumedSendIntentBindingError, match="首 SEND_INTENT"):
        _check(replace(example, original=original_b))


@pytest.mark.parametrize("variant", ("missing", "wrong_request", "wrong_result", "wrong_root", "wrong_binding"))
def test_requires_independent_host_exact_fields(example: _Example, variant: str) -> None:
    """缺独立 Host 读回，或同原叶但稳定 Host 元数据漂移时必须拒绝。"""
    raw = encode_q30_dispatch_v1(example.capture, max_bytes=_Q30_BUDGET)
    locator = _q30_inputs(example.original, raw)
    candidates = {
        "missing": None,
        "wrong_request": replace(example.host, request_sha256=_DIFFERENT_SHA),
        "wrong_result": replace(example.host, result_sha256=_DIFFERENT_SHA),
        "wrong_root": replace(example.host, post_root_sha256=_DIFFERENT_SHA),
        "wrong_binding": replace(example.host, writer_binding_sha256=_DIFFERENT_SHA),
    }
    with pytest.raises(ConsumedSendIntentBindingError):
        verify_consumed_send_intent_binding_v1(
            locator, raw, ConsumedSendIntentBindingV1(locator, example.host), candidates[variant], example.original,
            expected_issuer=example.issuer, issuer_request_fingerprint=_REQUEST_SHA, max_q30_bytes=_Q30_BUDGET,
        )


@pytest.mark.parametrize(("field", "value"), [
    ("tenant_id", "00000000-0000-0000-0000-000000000099"),
    ("invocation_id", "00000000-0000-0000-0000-000000000099"),
    ("event_kind", "BOUND"),
    ("occurred_at", "0"),
    ("event_sha256", _DIFFERENT_SHA),
    ("event_bytes", "YQ=="),
    ("event_bytes", ""),
])
def test_issued_event_must_be_exact_predecessor(example: _Example, field: str, value: JsonScalar) -> None:
    """即使消费事件摘要正确，替换原发行各字段也必须拒绝。"""
    corrupt = replace(example.capture, issued_event={**example.capture.issued_event, field: value})
    with pytest.raises(ConsumedSendIntentBindingError, match="原发行"):
        _check(replace(example, capture=corrupt))


def test_rehashed_q30_issuer_frame_cannot_replace_original(example: _Example) -> None:
    """即使同改 Q30 内外发行摘要，独立 Q29 投影也能识别嵌入 FRAME 被换。"""
    other_issuer = replace(example.issuer, binding_fingerprint=_DIFFERENT_SHA)
    alternate = _new_capture(example.original, example.history.entries[0], other_issuer)
    assert alternate.issued_event["event_sha256"] == alternate.event["send_authority_fingerprint"]
    assert alternate.event["send_authority_fingerprint"] == alternate.correlation["send_authority_fingerprint"]
    assert alternate.event["send_authority_fingerprint"] != example.issuer.authority_fingerprint
    with pytest.raises(ConsumedSendIntentBindingError, match="独立 Q29"):
        _check(replace(example, capture=alternate))


def test_independent_issuer_fields_and_request_must_rederive_original(example: _Example) -> None:
    """独立元组保留旧摘要却改变 binding 或发行请求指纹时不能复算。"""
    wrong_proof = replace(example.issuer, binding_fingerprint=_DIFFERENT_SHA)
    with pytest.raises(ConsumedSendIntentBindingError, match="独立 Q29"):
        _check(replace(example, issuer=wrong_proof))
    with pytest.raises(ConsumedSendIntentBindingError, match="独立 Q29"):
        _check(example, issuer_request_fingerprint=_DIFFERENT_SHA)
    with pytest.raises(ConsumedSendIntentBindingError, match="发行投影格式"):
        _check(example, issuer_request_fingerprint="")


def test_staged_issuer_requires_original_fence_one(example: _Example) -> None:
    """通用 FRAME 可编码非一 fence，staged O20 消费只接受原 fence 一。"""
    issuer = replace(example.issuer, send_authority_fence=2)
    issuer = replace(issuer, authority_fingerprint=sha256(_authority_frame(issuer, _REQUEST_SHA)).hexdigest())
    capture = _new_capture(example.original, example.history.entries[0], issuer)
    assert capture.event["send_authority_fingerprint"] == issuer.authority_fingerprint
    with pytest.raises(ConsumedSendIntentBindingError, match="独立 Q29"):
        _check(replace(example, capture=capture, issuer=issuer))


@pytest.mark.parametrize("column", ("send_authority_issued_at", "send_authority_expires_at"))
def test_q30_issuer_clock_must_match_original_utc_epoch(example: _Example, column: str) -> None:
    """拒绝把 UTC 微秒直接作为 PG epoch 微秒，连同内层时钟一起改也一样。"""
    capture = example.capture
    value = capture.event[column]
    assert type(value) is str
    wrong_clock = str(int(value) + _PG_EPOCH_US)
    issued_event = dict(capture.issued_event)
    if column == "send_authority_issued_at":
        issued_event["occurred_at"] = wrong_clock
    altered = replace(
        capture, issued_event=issued_event, event={**capture.event, column: wrong_clock},
        correlation={**capture.correlation, column: wrong_clock},
    )
    with pytest.raises(ConsumedSendIntentBindingError, match="独立 Q29"):
        _check(replace(example, capture=altered))


def test_matching_host_copies_still_require_receipt_ordinal_equal_post_epoch(example: _Example) -> None:
    """两份投影逐项相等时，仍拒绝与原 Host 表约束相悖的写后 epoch。"""
    invalid = replace(example.host, writer_epoch=example.host.operation_receipt_ordinal + 1)
    with pytest.raises(ConsumedSendIntentBindingError, match="写后 epoch"):
        _check(replace(example, host=invalid))


@pytest.mark.parametrize(("field", "value"), [
    ("attempt_id", "00000000-0000-0000-0000-000000000099"),
    ("idempotency_key", "synthetic.other.job"),
    ("invocation_authority_slot_active", False),
    ("invocation_authority_slot_fingerprint", _BINDING_SHA),
])
def test_q30_correlation_requires_original_b1_slot(example: _Example, field: str, value: JsonScalar) -> None:
    """拒绝只改变 ARC 当前 attempt、业务幂等键、slot 活跃位或 slot 摘要。"""
    assert example.capture.correlation["invocation_authority_slot_fingerprint"] != _BINDING_SHA
    capture = replace(example.capture, correlation={**example.capture.correlation, field: value})
    with pytest.raises(ConsumedSendIntentBindingError, match="原 C1 身份|原 B1 槽"):
        _check(replace(example, capture=capture))


@pytest.mark.parametrize(("field", "value"), [
    ("job_run_id", "00000000-0000-0000-0000-000000000099"),
    ("correlation_id", "00000000-0000-0000-0000-000000000099"),
    ("reserved_host_run_id", "synthetic-other"),
    ("original_invocation_attempt_id", "00000000-0000-0000-0000-000000000099"),
    ("original_invocation_attempt_fence", 77),
    ("original_invocation_attempt_token_sha256", _DIFFERENT_SHA),
    ("authority_sink_key_sha256", _DIFFERENT_SHA),
])
def test_q30_common_identity_must_match_original_c1(example: _Example, field: str, value: JsonScalar) -> None:
    """原 C1 不对应上述事件身份时拒绝，即使重算新的消费摘要。"""
    corrupt = replace(example.capture, event={**example.capture.event, field: value})
    with pytest.raises(ConsumedSendIntentBindingError, match="原 C1 身份|独立 Q29"):
        _check(replace(example, capture=corrupt))


def test_q30_nested_sources_and_consumed_authority_must_match(example: _Example) -> None:
    """拒绝挂入另一个 attempt、未消费 ARC 和错授权组。"""
    capture = example.capture
    candidates = (
        replace(capture, historical_lease={**capture.historical_lease, "token_sha256": _DIFFERENT_SHA}),
        replace(capture, correlation={**capture.correlation, "send_authority_state": "ISSUED"}),
        replace(capture, correlation={**capture.correlation, "send_authority_request_fingerprint": _DIFFERENT_SHA}),
    )
    for corrupt in candidates:
        with pytest.raises(ConsumedSendIntentBindingError):
            _check(replace(example, capture=corrupt))


def test_requires_binding_and_q30_exact_key_digest_kind(example: _Example) -> None:
    """验证缺行、绑定定位漂移、错事件摘要及错分支拒绝。"""
    raw = encode_q30_dispatch_v1(example.capture, max_bytes=_Q30_BUDGET)
    locator = _q30_inputs(example.original, raw)
    bad_hash = replace(locator, event_sha256=_DIFFERENT_SHA)
    wrong_kind = raw.replace(b'"DISPATCHED"', b'"NO_SEND"', 1)
    wrong_kind_locator = _q30_inputs(example.original, wrong_kind)
    for key, body, binding in (
        (locator, raw, None),
        (locator, raw, ConsumedSendIntentBindingV1(replace(locator, invocation_version=2), example.host)),
        (replace(locator, invocation_version=2), raw,
         ConsumedSendIntentBindingV1(replace(locator, invocation_version=2), example.host)),
        (bad_hash, raw, ConsumedSendIntentBindingV1(bad_hash, example.host)),
        (wrong_kind_locator, wrong_kind, ConsumedSendIntentBindingV1(wrong_kind_locator, example.host)),
    ):
        with pytest.raises(ConsumedSendIntentBindingError):
            verify_consumed_send_intent_binding_v1(
                key, body, binding, example.host, example.original, expected_issuer=example.issuer,
                issuer_request_fingerprint=_REQUEST_SHA, max_q30_bytes=_Q30_BUDGET,
            )


def test_requires_success_and_canonical_domain_hashed_leaf(example: _Example) -> None:
    """拒绝缺 SEND_INTENT 的原信封、非规范叶和裸 SHA。"""
    with pytest.raises(ConsumedSendIntentBindingError, match="首 SEND_INTENT"):
        _check(replace(example, original=_c2_native_record()))
    leaf = example.host.send_intent_receipt_bytes
    consumed = example.history.entries[1]
    assert consumed.receipt.lifecycle_state is contracts.ProviderLifecycleStateV1.LOGICAL_PONR_CONSUMED
    for host in (
        replace(example.host, send_intent_receipt_bytes=leaf + b" "),
        replace(
            example.host,
            send_intent_receipt_bytes=contracts.encode_run_provider_receipt_v1(consumed.receipt),
            send_intent_receipt_sha256=consumed.receipt_sha256,
        ),
        replace(example.host, send_intent_receipt_sha256=sha256(leaf).hexdigest()),
    ):
        with pytest.raises(ConsumedSendIntentBindingError, match="首 SEND_INTENT"):
            _check(replace(example, host=host))


def test_projection_rejects_bad_type_range_and_leaf_size(example: _Example) -> None:
    """投影构造拒绝 bool 伪整数、空 UUID、非小写摘要及越界叶。"""
    locator = _q30_inputs(example.original, b"synthetic")
    for change in (
        {"tenant_id": UUID(int=0)},
        {"invocation_version": True},
        {"invocation_version": 1 << 63},
        {"event_ordinal": 1},
        {"event_sha256": "A" * 64},
    ):
        with pytest.raises(ConsumedSendIntentBindingError):
            replace(locator, **change)
    for change in (
        {"operation_receipt_ordinal": True},
        {"writer_epoch": 1 << 63},
        {"request_ordinal": False},
        {"lifecycle_ordinal": 1},
        {"send_intent_receipt_bytes": b""},
        {"send_intent_receipt_bytes": b"a" * 8193},
    ):
        with pytest.raises(ConsumedSendIntentBindingError):
            replace(example.host, **change)


def test_domain_verifier_rejects_exact_valid_uncommitted_c1_request(example: _Example) -> None:
    """直接调用领域入口，验证合法成功请求也须有独立持久记录。"""
    original = example.original
    request = AgentRunOutcomeCommitRequestV1(
        tenant_id=original.tenant_id,
        sink_key_sha256=original.sink_key_sha256,
        job_run_id=original.job_run_id,
        correlation_id=original.correlation_id,
        reserved_host_run_id=original.reserved_host_run_id,
        original_invocation_attempt_id=original.original_invocation_attempt_id,
        original_invocation_attempt_fence=original.original_invocation_attempt_fence,
        original_invocation_attempt_token_sha256=original.original_invocation_attempt_token_sha256,
        completing_attempt_id=original.completing_attempt_id,
        completing_attempt_fence=original.completing_attempt_fence,
        completing_attempt_token_sha256=original.completing_attempt_token_sha256,
        host_outcome=original.host_outcome,
        envelope_bytes=original.envelope_bytes,
        envelope_sha256=original.envelope_sha256,
        result_schema_name=original.result_schema_name,
        result_schema_version=original.result_schema_version,
        result_document_bytes=original.result_document_bytes,
        result_document_sha256=original.result_document_sha256,
    )
    validate_agent_run_outcome_wire_v1(request)
    # 用运行时参数绑定刻意绕过静态签名，以覆盖领域入口本身的类型检查。
    bound = signature(verify_committed_c1_send_intent_v1).bind(
        request, receipt_bytes=example.host.send_intent_receipt_bytes,
        receipt_sha256=example.host.send_intent_receipt_sha256,
        request_fingerprint=example.host.provider_request_fingerprint,
    )
    with pytest.raises(ValueError, match="C1 首 SEND_INTENT 需要精确持久记录"):
        verify_committed_c1_send_intent_v1(*bound.args, **bound.kwargs)


@pytest.mark.parametrize("fault", ("none", "issued_bytes", "host_copy", "leaf_hash", "job", "attempt", "lease", "correlation", "expiry", "persisted_time"))
def test_verify_recovery_without_c1(example: _Example, fault: str) -> None:
    """恢复读取核独立原发行和 Host，且不依赖后继 C1。"""
    original = example.original
    slot = InvocationAuthoritySlotV1(
        schema_version=1, tenant_id=UUID(original.tenant_id.value), job_run_id=original.job_run_id,
        correlation_id=original.correlation_id, reserved_host_run_id=original.reserved_host_run_id,
        original_invocation_attempt_id=original.original_invocation_attempt_id,
        original_invocation_attempt_fence=original.original_invocation_attempt_fence,
        original_invocation_attempt_token_sha256=original.original_invocation_attempt_token_sha256,
    )
    capture = example.capture
    if fault == "job":
        capture = replace(capture, job={**capture.job, "id": str(UUID(int=99))})
    elif fault == "attempt":
        capture = replace(capture, original_attempt={**capture.original_attempt, "fence": 99})
    elif fault == "lease":
        capture = replace(capture, historical_lease={**capture.historical_lease, "token_sha256": "0" * 64})
    elif fault == "correlation":
        capture = replace(capture, correlation={**capture.correlation, "invocation_authority_slot_active": False})
    elif fault == "expiry":
        capture = replace(capture, event={**capture.event, "occurred_at": capture.event["send_authority_expires_at"]})
    raw = encode_q30_dispatch_v1(capture, max_bytes=_Q30_BUDGET)
    q30 = _q30_inputs(original, raw)
    issued = _authority_frame(example.issuer, _REQUEST_SHA)
    host = replace(example.host, send_intent_receipt_sha256="0" * 64) if fault == "leaf_hash" else example.host
    kept = replace(host, post_root_sha256="0" * 64) if fault == "host_copy" else replace(host)
    binding = ConsumedSendIntentBindingV1(q30, kept)

    occurred = capture.event["occurred_at"]
    assert type(occurred) is str

    def verify() -> None:
        verify_consumed_send_intent_recovery_v1(
            q30, raw, binding, host, issued_event_bytes=issued + b"x" if fault == "issued_bytes" else issued,
            expected_slot=slot, expected_issuer=example.issuer,
            dispatch_occurred_at_utc_us=int(occurred) + _PG_EPOCH_US + (1 if fault == "persisted_time" else 0),
            issuer_request_fingerprint=_REQUEST_SHA, max_q30_bytes=_Q30_BUDGET,
        )

    if fault == "none":
        verify()
    else:
        with pytest.raises(ConsumedSendIntentBindingError):
            verify()
