"""按 Host 冷读、relay 确认、原治理消费的顺序编排 O20；不持 SQL 或 DSN。"""

from hashlib import sha256
from re import fullmatch
from uuid import UUID

from dayu.host.host_send_projection import HostSendCommitCaptureReaderProtocol
from dayu.host.host_store_v3_operation_contracts import HostStoreFirstSendIntentRequestV1
from dayu.investment.domain.agent_jobs import O20ProjectionRegistrationV1
from dayu.investment.storage._o20_consumed_send_intent_binding import (
    ConsumedSendIntentBindingV1,
    ConsumedSendIntentHostCaptureV1,
)
from dayu.investment.storage.host_send_projection import (
    O20ConsumptionCommitUnknown,
    O20ConsumptionConfirmationV1,
    O20ConsumptionRepositoryProtocol,
    O20HostProjectionError,
    O20HostProjectionRepositoryProtocol,
    O20ProjectionKeyV1,
)

_WRITER_BINDING_DOMAIN = b"DAYU_O20_WRITER_BINDING_V1\0"
_SHA256_HEX_PATTERN = r"[0-9a-f]{64}"
_AUTHORITY_PARENT_FIELD_COUNT = 2


def _verify_binding(
    confirmation: O20ConsumptionConfirmationV1, key: O20ProjectionKeyV1,
    host: ConsumedSendIntentHostCaptureV1, f_transport_sha256: str, origin_sha256: str,
) -> None:
    """核对消费或恢复返回的原绑定，防止替换已确认投影。

    Args:
        confirmation: 原消费写员或恢复入口返回的绑定与原件摘要。
        key: 本次精确父键。
        host: relay 已确认的原 Host 投影。
        f_transport_sha256: 原 F 摘要。
        origin_sha256: 原来源摘要。
    Returns:
        无。
    Raises:
        O20HostProjectionError: 键、投影或原件摘要不相等。
    """
    binding = confirmation.binding
    locator = binding.q30
    if (
        (locator.tenant_id, locator.invocation_id, locator.invocation_version, locator.intent_sha256)
        != (key.tenant_id, key.invocation_id, key.invocation_version, key.intent_sha256.hex())
        or binding.host != host or confirmation.f_transport_sha256 != f_transport_sha256
        or confirmation.origin_sha256 != origin_sha256
    ):
        raise O20HostProjectionError("O20_CONSUMPTION_BINDING_MISMATCH")


class O20HostProjectionService:
    """跨存储顺序编排；依赖原 Host 和治理写员，不新建授权或操作标识。"""

    def __init__(
        self, host_reader: HostSendCommitCaptureReaderProtocol,
        projections: O20HostProjectionRepositoryProtocol, consumption: O20ConsumptionRepositoryProtocol,
    ) -> None:
        """绑定生命周期由上层负责的三个窄协议。

        Args:
            host_reader: 原 Host 提交后冷读边界。
            projections: 独立 relay 的确认边界。
            consumption: 原有治理消费和新连接精确恢复边界。
        Returns:
            无。
        Raises:
            无；不在构造阶段产生存储副作用。
        """
        self._host = host_reader
        self._projections = projections
        self._consumption = consumption

    def consume(
        self, request: HostStoreFirstSendIntentRequestV1, key: O20ProjectionKeyV1,
        registration: O20ProjectionRegistrationV1, *, f_transport_sha256: str, origin_sha256: str,
        deadline_monotonic_ns: int,
    ) -> ConsumedSendIntentBindingV1:
        """先确认独立提交事实，再允许原写员消费；未知提交只恢复原操作。

        Args:
            request: Host 原首 SEND 请求。
            key: 独立取得的 O20 业务父键。
            registration: 独立登记和原路由读回，禁止从 F 自报生成。
            f_transport_sha256: 本次原 F 摘要。
            origin_sha256: 本次原来源摘要。
            deadline_monotonic_ns: Host 冷读和健康退出的绝对截止。
        Returns:
            已提交或已精确恢复的原消费绑定。
        Raises:
            O20HostProjectionError: 身份、投影、消费或恢复未确认。
            ValueError: Host 冷读或投影值校验失败。
            OSError: Host 原物理读取失败。
        """
        if (
            (key.tenant_id, key.job_run_id) != request.authority[:_AUTHORITY_PARENT_FIELD_COUNT]
            or request.authority != registration.expected_authority
            or any(type(value) is not UUID or value.int == 0
                   for value in (registration.ledger_id, registration.admission_id))
        ):
            raise O20HostProjectionError("O20_HOST_REGISTRATION_MISMATCH")
        if any(type(value) is not str or fullmatch(_SHA256_HEX_PATTERN, value) is None
               for value in (f_transport_sha256, origin_sha256)):
            raise O20HostProjectionError("O20_HOST_PROVENANCE_INVALID")
        captured = self._host.capture(request, deadline_monotonic_ns=deadline_monotonic_ns)
        if captured.authority != registration.expected_authority:
            raise O20HostProjectionError("O20_HOST_CAPTURE_AUTHORITY_MISMATCH")
        writer_binding = sha256(
            _WRITER_BINDING_DOMAIN + registration.ledger_id.bytes + registration.admission_id.bytes
            + captured.scope.scope_sha256
        ).hexdigest()
        host = ConsumedSendIntentHostCaptureV1(
            writer_binding, captured.operation_receipt_ordinal, captured.operation_receipt_sha256,
            captured.request_sha256, captured.result_sha256, captured.writer_epoch, captured.post_root_sha256,
            captured.request_ordinal, captured.lifecycle_ordinal, captured.provider_request_fingerprint,
            captured.send_intent_receipt_bytes, captured.send_intent_receipt_sha256,
        )
        self._projections.record(key, host)
        try:
            confirmation = self._consumption.consume(
                key, host, f_transport_sha256=f_transport_sha256, origin_sha256=origin_sha256,
            )
        except O20ConsumptionCommitUnknown:
            recovered = self._consumption.recover_exact(
                key, host, f_transport_sha256=f_transport_sha256, origin_sha256=origin_sha256,
            )
            if recovered is None:
                raise O20HostProjectionError("O20_CONSUMPTION_COMMIT_UNCONFIRMED") from None
            confirmation = recovered
        _verify_binding(confirmation, key, host, f_transport_sha256, origin_sha256)
        return confirmation.binding
