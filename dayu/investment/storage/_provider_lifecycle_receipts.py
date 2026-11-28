"""从已提交的 C1 成功结果导入完整 Q32 费用生命周期。"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from json import dumps
from re import fullmatch
from typing import Literal, TypeAlias
from uuid import UUID

from sqlalchemy import Connection, text
from sqlalchemy.exc import SQLAlchemyError

from dayu.investment.domain.agent_jobs import SuccessfulProviderLifecycleV1, project_success_provider_lifecycle_v1
from dayu.investment.domain.invocation_authority_slot import InvocationAuthoritySlotError, InvocationAuthoritySlotV1
from dayu.investment.domain.jobs import AgentRunOutcomeCommitRecordV1, JobRepositoryFailureError
from dayu.investment.storage._o20_consumed_send_intent_binding import (
    ConsumedSendIntentBindingError,
    ConsumedSendIntentHostCaptureV1,
    verify_consumed_send_intent_binding_v1,
)
from dayu.investment.storage._o20_recovery_reader import O20RecoveryEvidenceV1
from dayu.investment.storage.postgres_agent_outcomes import AGENT_RUN_OUTCOME_ROW_FIELDS, decode_agent_run_outcome_row
from dayu.investment.storage.protocols import ProviderSendAuthorityStoreResultV1, verify_provider_send_authority_fingerprint_v1

_ADAPTER_SHA256 = sha256(b"DAYU_O21_C1_SUCCESS_LIFECYCLE_IMPORT_CANDIDATE_V1").hexdigest()
_ERROR = "PROVIDER_LIFECYCLE_SOURCE_CONFLICT"
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_Field: TypeAlias = UUID | bytes | str | int | datetime | None
_LIFECYCLE_PROJECTION = text(f"""
    SELECT {', '.join('q.' + field for field in AGENT_RUN_OUTCOME_ROW_FIELDS)},
           i.binding_fingerprint, i.send_authority_fingerprint, r.usage_observation_sha256
    FROM dayu_platform.agent_research_invocations i
    JOIN dayu_platform.agent_research_invocation_results r USING (tenant_id, invocation_id, invocation_version, intent_sha256)
    JOIN dayu_platform.agent_run_outcome_commits q ON
        (q.tenant_id,q.sink_key_sha256)=(i.tenant_id,i.sink_key_sha256)
    WHERE i.tenant_id=:tenant AND i.invocation_id=:invocation
      AND i.invocation_version=:version AND i.intent_sha256=:intent
""")
_NATIVE_ISSUER = text("""
    SELECT * FROM dayu_platform.lock_q32_native_issuer_v1(:tenant,:invocation,:version,:intent)
""")
_INSERT_COLUMNS = """
    tenant_id, invocation_id, invocation_version, intent_sha256,
    request_ordinal, lifecycle_ordinal, host_lifecycle_state, normalized_lifecycle_code,
    usage_classification, adapter_version, adapter_sha256, host_manifest_root_sha256,
    sink_key_sha256, binding_fingerprint, authority_fingerprint, provider_operation_identity_state,
    provider_operation_id, provider_operation_identity_sha256, raw_receipt_bytes, receipt_sha256,
    occurred_at
"""
_IMPORT = text("""
    SELECT dayu_platform.import_provider_lifecycle_receipts_v1(
        :tenant,:invocation,:version,:intent_bytes,CAST(:rows AS jsonb)
    )
""")
_INSERTED = 1
_REPLAYED = 0


class ProviderLifecycleSourceError(ValueError):
    """所有者事务、已消费发送授权、原结果或重放行不匹配。"""


@dataclass(frozen=True, slots=True)
class ProviderLifecycleReceiptImport:
    """同一事务的候选导入回执，由调用方决定提交。"""

    disposition: Literal["INSERTED", "REPLAYED"]
    sink_key_sha256: str
    envelope_sha256: str
    lifecycle_count: int


@dataclass(frozen=True, slots=True)
class _ProviderLifecycleProjection:
    """原 invocation 锁下验证的 C1 提交、成功投影及持久关联摘要。"""

    original: AgentRunOutcomeCommitRecordV1
    lifecycle: SuccessfulProviderLifecycleV1
    binding_fingerprint: str
    authority_fingerprint: str
    usage_observation_sha256: str


@dataclass(frozen=True, slots=True)
class _NativeProviderSendAuthority:
    """原 PostgreSQL 发行返回值、请求摘要及 ordinal 1 持久前像。"""

    result: ProviderSendAuthorityStoreResultV1
    request_fingerprint: str
    event_bytes: bytes
    event_sha256: str
    event_occurred_at: datetime
    original_slot: InvocationAuthoritySlotV1


def _read_success_provider_projection(
    conn: Connection, tenant: UUID, invocation: UUID, version: int, intent_sha256: str,
) -> _ProviderLifecycleProjection:
    """在调用方事务中读取原 C1 和 Q32 解码输入，源准入与取锁由 SQL 导入函数负责。

    Args:
        conn: 持续到导入结束的应用事务连接。
        tenant: 当前数据库会话声明的租户。
        invocation: 原调用 ID。
        version: 原调用版本。
        intent_sha256: 原意图摘要。
    Returns:
        经独立验证的 C1、成功生命周期投影和持久关联摘要。
    Raises:
        ProviderLifecycleSourceError: 原结果、解码投影或用量摘要失配。
    """
    keys = {"tenant": tenant, "invocation": invocation, "version": version, "intent": intent_sha256}
    source = conn.execute(_LIFECYCLE_PROJECTION, keys).mappings().one_or_none()
    if source is None:
        raise ProviderLifecycleSourceError(_ERROR)
    try:
        original = decode_agent_run_outcome_row({key: source[key] for key in AGENT_RUN_OUTCOME_ROW_FIELDS})
        lifecycle = project_success_provider_lifecycle_v1(original)
    except (JobRepositoryFailureError, ValueError):
        raise ProviderLifecycleSourceError(_ERROR) from None
    if lifecycle.terminal_usage_sha256 != source["usage_observation_sha256"]:
        raise ProviderLifecycleSourceError(_ERROR)
    return _ProviderLifecycleProjection(
        original, lifecycle, source["binding_fingerprint"], source["send_authority_fingerprint"],
        source["usage_observation_sha256"],
    )


def _utc_microseconds(value: datetime) -> int:
    """将原 PostgreSQL 带时区时间精确换算为 UTC 微秒。

    Args:
        value: PostgreSQL 返回的原时间。
    Returns:
        从 Unix 纪元起的整数微秒。
    Raises:
        ProviderLifecycleSourceError: 时间类型不符或缺时区。
        OverflowError: 时间超出 Python 可表示范围。
    """
    if type(value) is not datetime or value.utcoffset() is None:
        raise ProviderLifecycleSourceError(_ERROR)
    delta = value - _EPOCH
    return (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds


def _read_native_provider_send_authority(
    conn: Connection, tenant: UUID, invocation: UUID, version: int, intent_sha256: str,
) -> _NativeProviderSendAuthority:
    """按精确 invocation 键锁下读取原 Q29/ARC 发行及 Q30 ordinal 1。

    Args:
        conn: 通过受限函数核验历史发行的同一可写事务。
        tenant: 当前数据库会话声明的租户。
        invocation: 原调用 ID。
        version: 原调用版本。
        intent_sha256: 原意图摘要。
    Returns:
        通过原 SQL 编码器及 Python 指纹复核的完整发行前像。
    Raises:
        ProviderLifecycleSourceError: 事务、发行身份、时钟或 FRAME 失配。
    """
    if (
        type(tenant) is not UUID or tenant.int == 0 or type(invocation) is not UUID or invocation.int == 0
        or type(version) is not int or not 1 <= version < 1 << 63
        or type(intent_sha256) is not str or fullmatch(r"[0-9a-f]{64}", intent_sha256) is None
    ):
        raise ProviderLifecycleSourceError(_ERROR)
    keys = {"tenant": tenant, "invocation": invocation, "version": version, "intent": intent_sha256}
    try:
        # ARC/Q29/Q30 使用同一语句快照。原发行先锁 ARC，再锁 invocation。
        row = conn.execute(_NATIVE_ISSUER, keys).mappings().one_or_none()
        if row is None:
            raise ProviderLifecycleSourceError(_ERROR)
        result = ProviderSendAuthorityStoreResultV1(
            schema_version=1, correlation_id=row["correlation_id"], reserved_host_run_id=row["reserved_host_run_id"],
            send_authority_id=row["send_authority_id"], send_authority_fence=row["send_authority_fence"],
            send_authority_expires_at_utc_us=_utc_microseconds(row["send_authority_expires_at"]),
            start_dispatch_version=row["start_dispatch_version"], sink_key_sha256=row["sink_key_sha256"],
            binding_fingerprint=row["binding_fingerprint"], authority_fingerprint=row["send_authority_fingerprint"],
            transaction_now_utc_us=_utc_microseconds(row["send_authority_issued_at"]),
        )
        original_slot = InvocationAuthoritySlotV1(
            schema_version=1,
            tenant_id=row["tenant_id"],
            job_run_id=row["job_run_id"],
            correlation_id=result.correlation_id,
            reserved_host_run_id=result.reserved_host_run_id,
            original_invocation_attempt_id=row["original_invocation_attempt_id"],
            original_invocation_attempt_fence=row["original_invocation_attempt_fence"],
            original_invocation_attempt_token_sha256=row["original_invocation_attempt_token_sha256"],
        )
        request_fingerprint = row["send_authority_request_fingerprint"]
        raw = row["event_bytes"]
        event_sha256 = row["event_sha256"]
        occurred = row["occurred_at"]
        if (
            verify_provider_send_authority_fingerprint_v1(request_fingerprint, result) != result.authority_fingerprint
            or type(raw) is not bytes or type(event_sha256) is not str
            or sha256(raw).hexdigest() != event_sha256 or event_sha256 != result.authority_fingerprint
            or _utc_microseconds(occurred) != result.transaction_now_utc_us
        ):
            raise ProviderLifecycleSourceError(_ERROR)
    except (SQLAlchemyError, JobRepositoryFailureError, InvocationAuthoritySlotError, OverflowError):
        raise ProviderLifecycleSourceError(_ERROR) from None
    return _NativeProviderSendAuthority(result, request_fingerprint, raw, event_sha256, occurred, original_slot)


_CONSUMED_BINDING_SOURCE = text("""
    SELECT *
    FROM dayu_o20_api.read_consumed_send_intent_binding_v1(
        :tenant, :invocation, :version, :intent
    ) AS binding
    WHERE pg_catalog.octet_length(binding.event_bytes) BETWEEN 1 AND :budget
""")


def _read_verified_q32_consumption_source(
    conn: Connection,
    evidence: O20RecoveryEvidenceV1,
    expected_host: ConsumedSendIntentHostCaptureV1,
    max_q30_bytes: int,
) -> _ProviderLifecycleProjection:
    """在原调用锁下核对消费前驱并返回本次锁下原 C1。"""
    q30 = evidence.binding.q30
    source = _read_success_provider_projection(
        conn, q30.tenant_id, q30.invocation_id, q30.invocation_version, q30.intent_sha256,
    )
    issuer = _read_native_provider_send_authority(
        conn, q30.tenant_id, q30.invocation_id, q30.invocation_version, q30.intent_sha256,
    )
    if (
        issuer.event_bytes != evidence.issued_event_bytes
        or issuer.result != evidence.issuer
        or issuer.request_fingerprint != evidence.issuer_request_fingerprint
        or issuer.original_slot != evidence.original_slot
    ):
        raise ProviderLifecycleSourceError(_ERROR)
    current = conn.execute(_CONSUMED_BINDING_SOURCE, {
        "tenant": q30.tenant_id,
        "invocation": q30.invocation_id,
        "version": q30.invocation_version,
        "intent": q30.intent_sha256,
        "budget": max_q30_bytes,
    }).one_or_none()
    host = evidence.binding.host
    if current is None or tuple(current) != (
        evidence.dispatch_event_bytes, q30.event_sha256, evidence.dispatch_occurred_at,
        evidence.f_transport_sha256, evidence.origin_sha256,
        host.writer_binding_sha256, host.operation_receipt_ordinal, host.operation_receipt_sha256,
        host.request_sha256, host.result_sha256, host.writer_epoch, host.post_root_sha256,
        host.request_ordinal, host.lifecycle_ordinal, host.provider_request_fingerprint,
        host.send_intent_receipt_bytes, host.send_intent_receipt_sha256,
    ):
        raise ProviderLifecycleSourceError(_ERROR)
    try:
        verify_consumed_send_intent_binding_v1(
            q30, evidence.dispatch_event_bytes, evidence.binding, expected_host, source.original,
            expected_issuer=issuer.result, issuer_request_fingerprint=issuer.request_fingerprint,
            max_q30_bytes=max_q30_bytes,
        )
    except ConsumedSendIntentBindingError as error:
        raise ProviderLifecycleSourceError(_ERROR) from error
    return source


def verify_locked_q32_consumption_source_v1(
    conn: Connection,
    evidence: O20RecoveryEvidenceV1,
    expected_host: ConsumedSendIntentHostCaptureV1,
    *,
    max_q30_bytes: int,
) -> None:
    """在原调用锁下核对持久消费证据和独立 Host 投影。"""
    _read_verified_q32_consumption_source(conn, evidence, expected_host, max_q30_bytes)


def import_verified_o20_provider_lifecycle_receipts_v1(
    conn: Connection,
    evidence: O20RecoveryEvidenceV1,
    expected_host: ConsumedSendIntentHostCaptureV1,
    *,
    max_q30_bytes: int,
) -> ProviderLifecycleReceiptImport:
    """同一应用事务中核验 O20 并导入 Q32。调用方负责 F 来源认证。"""
    source = _read_verified_q32_consumption_source(conn, evidence, expected_host, max_q30_bytes)
    q30 = evidence.binding.q30
    return _write_locked_provider_lifecycle_receipts(
        conn, q30.tenant_id, q30.invocation_id, q30.invocation_version, q30.intent_sha256, source,
    )


_O20_BINDING_INSTALLATION = text("""
    SELECT
        pg_catalog.to_regclass('dayu_platform.staged_o20_consumed_send_intent_bindings_v1') IS NOT NULL,
        pg_catalog.to_regprocedure(
            'dayu_o20_api.read_consumed_send_intent_binding_v1(uuid,uuid,bigint,text)'
        ) IS NOT NULL
""")
_O20_BINDING_PRESENT = text("""
    SELECT EXISTS (
        SELECT 1 FROM dayu_o20_api.read_consumed_send_intent_binding_v1(
            :tenant, :invocation, :version, :intent
        )
    )
""")


def import_success_provider_lifecycle_receipts(
    conn: Connection, tenant: UUID, invocation: UUID, version: int, intent_sha256: str,
) -> ProviderLifecycleReceiptImport:
    """以应用事务解码 C1，并经受限函数完成 Q32 首写或精确重放。

    Args:
        conn: 调用方负责提交的 READ COMMITTED 事务连接。
        tenant: 宿主注入会话的租户。
        invocation: 原调用 ID。
        version: 原调用版本。
        intent_sha256: 原意图的十六进制摘要。
    Returns:
        未提交的候选回执；完整历史相同则返回 REPLAYED。
    Raises:
        ProviderLifecycleSourceError: 解码、SQL 准入、写入或历史比对失败，或已存在 O20 绑定。
    """
    try:
        with conn.begin_nested():
            source = _read_success_provider_projection(conn, tenant, invocation, version, intent_sha256)
            receipt = _write_locked_provider_lifecycle_receipts(conn, tenant, invocation, version, intent_sha256, source)
            # SQL 函数持有 Q29 行锁至外层事务结束，消费绑定此时不能并发出现。
            binding_table_installed, binding_reader_installed = conn.execute(_O20_BINDING_INSTALLATION).one()
            if binding_table_installed != binding_reader_installed:
                raise ProviderLifecycleSourceError(_ERROR)
            if binding_reader_installed and conn.execute(_O20_BINDING_PRESENT, {
                "tenant": tenant, "invocation": invocation, "version": version, "intent": intent_sha256,
            }).scalar_one():
                raise ProviderLifecycleSourceError(_ERROR)
            return receipt
    except SQLAlchemyError as error:
        raise ProviderLifecycleSourceError(_ERROR) from error


def _write_locked_provider_lifecycle_receipts(
    conn: Connection, tenant: UUID, invocation: UUID, version: int, intent_sha256: str,
    source: _ProviderLifecycleProjection,
) -> ProviderLifecycleReceiptImport:
    """将 C1 投影编码为 JSONB，交给 SQL 唯一真源取锁、准入、写入和回读。

    Args:
        conn: 调用方负责提交的原事务连接。
        tenant: 当前租户。
        invocation: 原调用 ID。
        version: 原调用版本。
        intent_sha256: 原意图摘要。
        source: 由 C1 解码器核对的生命周期投影。
    Returns:
        INSERTED 或 REPLAYED 的候选回执，不代表已提交。
    Raises:
        ProviderLifecycleSourceError: JSONB 调用、数据库准入或返回码失配。
    """
    keys = {"tenant": tenant, "invocation": invocation, "version": version, "intent": intent_sha256}
    lifecycle = source.lifecycle
    insert_rows: list[dict[str, _Field]] = []
    for entry in lifecycle.entries:
        raw = entry.raw_receipt_bytes
        row: dict[str, _Field] = {
            "tenant_id": tenant, "invocation_id": invocation, "invocation_version": version, "intent_sha256": intent_sha256,
            "request_ordinal": entry.request_ordinal, "lifecycle_ordinal": entry.lifecycle_ordinal,
            "host_lifecycle_state": entry.lifecycle_state, "normalized_lifecycle_code": entry.lifecycle_state,
            "usage_classification": entry.usage_classification,
            "adapter_version": 1, "adapter_sha256": _ADAPTER_SHA256,
            "host_manifest_root_sha256": lifecycle.manifest_sha256,
            "sink_key_sha256": lifecycle.sink_key_sha256, "binding_fingerprint": source.binding_fingerprint,
            "authority_fingerprint": source.authority_fingerprint,
            "provider_operation_identity_state": entry.operation_state,
            "provider_operation_id": entry.operation_id,
            "provider_operation_identity_sha256": entry.operation_sha256,
            "raw_receipt_bytes": raw, "receipt_sha256": entry.receipt_sha256,
            "occurred_at": _EPOCH + timedelta(microseconds=entry.occurred_at_utc_us),
        }
        insert_rows.append({**row, "raw_receipt_bytes": "\\x" + raw.hex()})
    try:
        with conn.begin_nested():
            result = conn.execute(_IMPORT, {
                **keys, "intent_bytes": bytes.fromhex(intent_sha256), "rows": dumps(insert_rows, default=str),
            }).scalar_one()
    except (SQLAlchemyError, ValueError) as error:
        raise ProviderLifecycleSourceError(_ERROR) from error
    if result not in (_INSERTED, _REPLAYED):
        raise ProviderLifecycleSourceError(_ERROR)
    return ProviderLifecycleReceiptImport(
        "INSERTED" if result == _INSERTED else "REPLAYED",
        lifecycle.sink_key_sha256, lifecycle.envelope_sha256, len(insert_rows),
    )
