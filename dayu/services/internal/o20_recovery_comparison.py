"""O20 暂存读取与独立 F 原件的一致性比较。"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import Connection, Engine

from dayu.investment.storage._o20_consumed_send_intent_binding import (
    ConsumedSendIntentBindingError,
    ConsumedSendIntentHostCaptureV1,
    verify_consumed_send_intent_recovery_v1,
)
from dayu.investment.storage._o20_recovery_reader import (
    O20RecoveryEvidenceV1,
    O20RecoveryProfileV1,
    read_o20_recovery_on_connection_v1,
    read_o20_recovery_v1,
)

from .o20_f_candidate_loader import ObservedCanonicalFCandidateV1, load_observed_canonical_f_candidate_v1
from .o20_f_ipc_codec import BusinessParentV1


def compare_o20_recovery_f_v1(
    evidence: O20RecoveryEvidenceV1, observed: ObservedCanonicalFCandidateV1,
) -> ConsumedSendIntentHostCaptureV1:
    """将同一父键下的 F 原件和稳定投影与数据库绑定比较。"""
    parent = observed.observation.parent
    candidate = observed.candidate
    locator = evidence.binding.q30
    if (locator.tenant_id, locator.invocation_id, locator.invocation_version, locator.intent_sha256) != (
        parent.tenant_id, parent.invocation_id, parent.invocation_version, parent.intent_sha256.hex(),
    ):
        raise ConsumedSendIntentBindingError("恢复 F 与数据库父键失配")
    if (
        candidate.raw_bytes != observed.observation.f_bytes
        or candidate.transport_bytes_sha256 != observed.observation.f_transport_sha256.hex()
        or candidate.transport_bytes_sha256 != evidence.f_transport_sha256
        or observed.observation.origin_sha256.hex() != evidence.origin_sha256
    ):
        raise ConsumedSendIntentBindingError("恢复 F 或来源清单原摘要失配")
    route, registration = candidate.route, evidence.registration
    if (
        route.installation_id, route.ledger_id, route.admission_id, observed.registration.generation,
        route.actual_database_oid, route.relay_oid,
    ) != (
        registration.installation_id, registration.ledger_id, registration.admission_id, registration.generation,
        registration.database_oid, registration.relay_oid,
    ):
        raise ConsumedSendIntentBindingError("恢复 F 与授权登记失配")
    projection = candidate.stable_host_projection
    host = ConsumedSendIntentHostCaptureV1(
        projection.writer_binding_sha256, projection.operation_receipt_ordinal,
        projection.operation_receipt_sha256, projection.request_sha256, projection.result_sha256,
        projection.writer_epoch, projection.post_root_sha256, projection.request_ordinal,
        projection.lifecycle_ordinal, projection.provider_request_fingerprint,
        projection.send_intent_receipt_bytes, projection.send_intent_receipt_sha256,
    )
    if host != evidence.binding.host:
        raise ConsumedSendIntentBindingError("恢复 F 与持久 Host 投影失配")
    return host


def verify_observed_o20_recovery_v1(
    root_fd: int,
    parent: BusinessParentV1,
    evidence: O20RecoveryEvidenceV1,
    *,
    max_event_bytes: int,
) -> ConsumedSendIntentHostCaptureV1:
    """按独立业务父键打开 F，校验本次证据并返回实际 Host 投影。"""
    observed = load_observed_canonical_f_candidate_v1(root_fd, parent)
    host = compare_o20_recovery_f_v1(evidence, observed)
    expected_slot, expected_issuer = evidence.original_slot, evidence.issuer
    if (expected_slot.tenant_id, expected_slot.job_run_id) != (parent.tenant_id, parent.job_run_id):
        raise ConsumedSendIntentBindingError("恢复原槽与业务父键失配")
    authority = observed.candidate.authority
    if authority != (
        expected_slot.tenant_id, expected_slot.job_run_id, expected_issuer.correlation_id,
        expected_issuer.reserved_host_run_id, expected_slot.original_invocation_attempt_id,
        expected_issuer.send_authority_id, expected_issuer.send_authority_fence,
        expected_issuer.transaction_now_utc_us, expected_issuer.send_authority_expires_at_utc_us,
        expected_issuer.start_dispatch_version, expected_issuer.sink_key_sha256,
        expected_issuer.binding_fingerprint, expected_issuer.authority_fingerprint,
    ):
        raise ConsumedSendIntentBindingError("恢复 F 与原发行授权失配")
    verify_consumed_send_intent_recovery_v1(
        evidence.binding.q30, evidence.dispatch_event_bytes, evidence.binding, host,
        issued_event_bytes=evidence.issued_event_bytes, expected_slot=expected_slot,
        dispatch_occurred_at_utc_us=(
            evidence.dispatch_occurred_at - datetime(1970, 1, 1, tzinfo=timezone.utc)
        ) // timedelta(microseconds=1),
        expected_issuer=expected_issuer, issuer_request_fingerprint=evidence.issuer_request_fingerprint,
        max_q30_bytes=max_event_bytes,
    )
    return host

def read_verified_o20_recovery_v1(
    connection: Connection, root_fd: int, parent: BusinessParentV1, *,
    profile: O20RecoveryProfileV1, max_event_bytes: int,
) -> tuple[O20RecoveryEvidenceV1, ConsumedSendIntentHostCaptureV1] | None:
    """在已绑定租户的只读事务中按配置读取父键，并核对独立持有的 F 目录。

    参数中的目录描述符由调用方独立取得。返回匹配的数据库证据和 Host 投影，
    未消费时返回空值。数据库拒绝或文件完整性失配时传播异常。
    """
    evidence = read_o20_recovery_on_connection_v1(
        connection, profile=profile, tenant_id=parent.tenant_id, job_run_id=parent.job_run_id,
        invocation_id=parent.invocation_id, invocation_version=parent.invocation_version,
        intent_sha256=parent.intent_sha256, max_event_bytes=max_event_bytes,
    )
    if evidence is None:
        return None
    host = verify_observed_o20_recovery_v1(root_fd, parent, evidence, max_event_bytes=max_event_bytes)
    return evidence, host

def recover_o20_v1(
    reader: Engine, root_fd: int, parent: BusinessParentV1, *,
    profile: O20RecoveryProfileV1, max_event_bytes: int,
) -> tuple[O20RecoveryEvidenceV1, ConsumedSendIntentHostCaptureV1] | None:
    """读取已绑定租户的数据库证据，事务关闭后再比对 F，返回经比对的证据或空值。

    Args:
        reader: 已绑定租户上下文的恢复引擎。
        root_fd: 调用方独立取得的 F 目录描述符。
        parent: 独立业务父键。
        profile: 固定的恢复 SQL 命名空间。
        max_event_bytes: 单个事件字节上限。
    Returns:
        匹配的数据库证据与 Host 投影；调用未消费时返回空值。
    Raises:
        ConsumedSendIntentBindingError: 数据库拒绝或 F 与证据失配。
    """
    evidence = read_o20_recovery_v1(
        reader, profile=profile, tenant_id=parent.tenant_id, job_run_id=parent.job_run_id,
        invocation_id=parent.invocation_id, invocation_version=parent.invocation_version,
        intent_sha256=parent.intent_sha256, max_event_bytes=max_event_bytes,
    )
    if evidence is None:
        return None
    host = verify_observed_o20_recovery_v1(root_fd, parent, evidence, max_event_bytes=max_event_bytes)
    return evidence, host
