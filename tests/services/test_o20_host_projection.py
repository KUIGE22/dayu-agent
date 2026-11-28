"""Host 已提交后的跨存储故障矩阵；仅使用合成原件和纯单元替身。"""

from dataclasses import replace
from uuid import UUID

import pytest

from dayu.host.host_send_projection import HostSendCommitCaptureV1, HostSendCommitScopeV1
from dayu.host.host_store_v3_operation_contracts import (
    HostStoreFirstSendIntentRequestV1,
    decode_host_store_first_send_intent_request_v1,
)
from dayu.investment.domain.agent_jobs import O20ProjectionRegistrationV1
from dayu.investment.storage._o20_consumed_send_intent_binding import (
    ConsumedSendIntentBindingV1,
    ConsumedSendIntentHostCaptureV1,
    ConsumedSendIntentQ30LocatorV1,
)
from dayu.investment.storage.host_send_projection import (
    HostProjectionDisposition,
    O20ConsumptionCommitUnknown,
    O20ConsumptionConfirmationV1,
    O20HostProjectionError,
    O20ProjectionKeyV1,
    PostgresO20HostProjectionRepository,
)
from dayu.services.o20_host_projection import O20HostProjectionService
from tests.investment.test_host_send_projection import _relay_engine
from tests.services.test_o20_f_candidate_loader import _candidate_fixture

pytestmark = pytest.mark.unit
_F_HASH = "ab" * 32
_ORIGIN_HASH = "cd" * 32


def _inputs() -> tuple[HostStoreFirstSendIntentRequestV1, O20ProjectionKeyV1, O20ProjectionRegistrationV1, HostSendCommitCaptureV1]:
    """参数无；返回同一合成原件的 Host 请求、父键、登记及冷读事实；模板无效传播原错误。"""
    parent, candidate, _ = _candidate_fixture()
    raw = candidate.send.receipt.body.fields[7]
    assert type(raw) is bytes
    request = decode_host_store_first_send_intent_request_v1(raw)
    key = O20ProjectionKeyV1(
        parent.tenant_id, parent.job_run_id, parent.invocation_id, parent.invocation_version, parent.intent_sha256,
    )
    registration = O20ProjectionRegistrationV1(candidate.route.ledger_id, candidate.route.admission_id, candidate.authority)
    scoped = candidate.scope
    final = candidate.definition[-1]
    scope = HostSendCommitScopeV1(
        scoped.scope_sha256, scoped.slot_sha256, scoped.database_observation_sha256,
        scoped.fence_device, scoped.fence_inode, scoped.schema_user_version,
        scoped.catalog_sha256, scoped.activation_manifest_sha256, scoped.transform_bitmap,
        final.segment_id, final.ordinal, final.receipt_sha256,
    )
    stable = candidate.stable_host_projection
    captured = HostSendCommitCaptureV1(
        scope, candidate.authority, stable.operation_receipt_ordinal, stable.operation_receipt_sha256,
        stable.request_sha256, stable.result_sha256, stable.writer_epoch, stable.post_root_sha256,
        stable.request_ordinal, stable.lifecycle_ordinal, stable.provider_request_fingerprint,
        stable.send_intent_receipt_bytes, stable.send_intent_receipt_sha256,
    )
    return request, key, registration, captured


class _Host:
    """已经提交、只读交付原件的 Host 替身。"""

    def __init__(self, captured: HostSendCommitCaptureV1, events: list[str]) -> None:
        """参数为冷读事实及事件账本；保存依赖，返回无，无预期异常。"""
        self.captured, self.events = captured, events

    def capture(self, request: HostStoreFirstSendIntentRequestV1, *, deadline_monotonic_ns: int) -> HostSendCommitCaptureV1:
        """参数为原请求与截止；记录只读捕获并返回原件；失配抛断言。"""
        assert type(request) is HostStoreFirstSendIntentRequestV1 and deadline_monotonic_ns > 0
        self.events.append("capture")
        return self.captured


class _Projections:
    """投影成功记录与受控失败，不能撤销已确认的事实。"""

    def __init__(self, events: list[str], fail: bool = False) -> None:
        """参数为账本及故障开关；初始化空记录，无返回或预期异常。"""
        self.events, self.fail = events, fail
        self.retained: list[ConsumedSendIntentHostCaptureV1] = []

    def record(self, key: O20ProjectionKeyV1, host: ConsumedSendIntentHostCaptureV1) -> HostProjectionDisposition:
        """参数为原父键与投影；确认并返回首次结果；指定故障抛投影错误。"""
        self.events.append("projection")
        if self.fail:
            raise O20HostProjectionError("synthetic projection failure")
        self.retained.append(host)
        return HostProjectionDisposition.INSERTED


class _Consumption:
    """原消费写员及其独立新连接恢复行为的单元替身。"""

    def __init__(self, events: list[str], fault: str = "") -> None:
        """参数为账本和故障分类；初始化原操作结果，返回无，无预期异常。"""
        self.events, self.fault = events, fault
        self.retained: O20ConsumptionConfirmationV1 | None = None

    def consume(
        self, key: O20ProjectionKeyV1, host: ConsumedSendIntentHostCaptureV1, *,
        f_transport_sha256: str, origin_sha256: str,
    ) -> O20ConsumptionConfirmationV1:
        """参数为精确原件；返回确认结果，指定故障抛消费拒绝或提交未知。"""
        self.events.append("consume")
        if self.fault == "failure":
            raise O20HostProjectionError("synthetic consume failure")
        self.retained = O20ConsumptionConfirmationV1(ConsumedSendIntentBindingV1(
            ConsumedSendIntentQ30LocatorV1(
                key.tenant_id, key.invocation_id, key.invocation_version, key.intent_sha256.hex(), 2, "ef" * 32,
            ), host,
        ), f_transport_sha256, origin_sha256)
        if self.fault in ("unknown", "unconfirmed"):
            raise O20ConsumptionCommitUnknown("synthetic ACK lost")
        if self.fault == "drift":
            return replace(self.retained, origin_sha256="00" * 32)
        return self.retained

    def recover_exact(
        self, key: O20ProjectionKeyV1, host: ConsumedSendIntentHostCaptureV1, *,
        f_transport_sha256: str, origin_sha256: str,
    ) -> O20ConsumptionConfirmationV1 | None:
        """参数必须复用原件；以独立恢复返回旧结果或空，参数失配抛断言。"""
        self.events.append("recover-new-connection")
        assert self.retained is not None and self.retained.binding.host == host
        assert self.retained.binding.q30.invocation_id == key.invocation_id
        assert (self.retained.f_transport_sha256, self.retained.origin_sha256) == (f_transport_sha256, origin_sha256)
        return None if self.fault == "unconfirmed" else self.retained


@pytest.mark.parametrize("fault", ["projection", "failure", "unknown", "unconfirmed", "drift", ""])
def test_cross_storage_failure_matrix(fault: str) -> None:
    """参数为跨存储故障；验证停止、保留与只读恢复次序，错误分支或重复操作抛断言。"""
    request, key, registration, captured = _inputs()
    events: list[str] = []
    projections = _Projections(events, fail=fault == "projection")
    consumer = _Consumption(events, fault)
    service = O20HostProjectionService(_Host(captured, events), projections, consumer)
    if fault in ("projection", "failure", "unconfirmed", "drift"):
        with pytest.raises(O20HostProjectionError):
            service.consume(request, key, registration, f_transport_sha256=_F_HASH,
                            origin_sha256=_ORIGIN_HASH, deadline_monotonic_ns=1)
    else:
        result = service.consume(request, key, registration, f_transport_sha256=_F_HASH,
                                 origin_sha256=_ORIGIN_HASH, deadline_monotonic_ns=1)
        assert consumer.retained is not None
        assert result == consumer.retained.binding
    assert events[:2] == ["capture", "projection"]
    if fault == "projection":
        assert events == ["capture", "projection"] and not projections.retained
    else:
        assert len(projections.retained) == 1 and events[2] == "consume"
        assert events[3:] == (["recover-new-connection"] if fault in ("unknown", "unconfirmed") else [])


def test_projection_ack_unknown_is_confirmed_before_consumption() -> None:
    """参数无；验证投影提交未知使用两条连接确认后才消费；次序或重放失配抛断言。"""
    request, key, registration, captured = _inputs()
    engine, mocked, first, second = _relay_engine()
    first.begin.return_value.commit.side_effect = OSError("synthetic projection ACK lost")
    events: list[str] = []
    consumer = _Consumption(events)
    service = O20HostProjectionService(_Host(captured, events), PostgresO20HostProjectionRepository(engine), consumer)
    service.consume(request, key, registration, f_transport_sha256=_F_HASH,
                    origin_sha256=_ORIGIN_HASH, deadline_monotonic_ns=1)
    assert events == ["capture", "consume"] and mocked.connect.call_count == 2
    assert first.execute.call_args_list == second.execute.call_args_list
    second.begin.return_value.commit.assert_called_once()


@pytest.mark.parametrize("fault", ["registration", "key", "provenance", "capture"])
def test_scope_and_provenance_drift_never_publish(fault: str) -> None:
    """参数为漂移位置；验证错误身份不触投影或消费；未拒绝或残留写入抛断言。"""
    request, key, registration, captured = _inputs()
    events: list[str] = []
    if fault == "registration":
        registration = replace(registration, ledger_id=UUID(int=0))
    elif fault == "key":
        key = replace(key, job_run_id=UUID(int=1))
    elif fault == "capture":
        captured = replace(captured, authority=(*captured.authority[:2], UUID(int=999), *captured.authority[3:]))
    host = _Host(captured, events)
    service = O20HostProjectionService(host, _Projections(events), _Consumption(events))
    with pytest.raises(O20HostProjectionError):
        service.consume(request, key, registration, f_transport_sha256="bad" if fault == "provenance" else _F_HASH,
                        origin_sha256=_ORIGIN_HASH, deadline_monotonic_ns=1)
    assert "projection" not in events and "consume" not in events
