"""从已提交的 C1 成功结果导入完整 Q32 费用生命周期。"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from json import dumps
from typing import Literal, TypeAlias
from uuid import UUID

from sqlalchemy import Connection, text

from dayu.investment.domain.agent_jobs import project_success_provider_lifecycle_v1
from dayu.investment.domain.jobs import JobRepositoryFailureError
from dayu.investment.storage.postgres_agent_outcomes import _FIELDS, decode_agent_run_outcome_row

_ADAPTER_SHA256 = sha256(b"DAYU_O21_C1_SUCCESS_LIFECYCLE_IMPORT_CANDIDATE_V1").hexdigest()
_ERROR = "PROVIDER_LIFECYCLE_SOURCE_CONFLICT"
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
_Field: TypeAlias = UUID | bytes | str | int | datetime | None
_KEY = "tenant_id=:tenant AND invocation_id=:invocation AND invocation_version=:version AND intent_sha256=:intent"
_INVOCATION_SOURCE_FIELDS = (
    "tenant_id", "invocation_id", "invocation_version", "intent_sha256", "role", "state", "job_run_id", "correlation_id",
    "reserved_host_run_id", "sink_key_sha256", "binding_fingerprint", "original_invocation_attempt_id",
    "original_invocation_attempt_fence", "original_invocation_attempt_token_sha256", "send_authority_id",
    "send_authority_fence", "send_authority_issued_at", "send_authority_expires_at", "send_authority_request_fingerprint",
    "send_authority_fingerprint", "authority_sink_key_sha256", "start_dispatch_version",
)
_ADMIT = text("""
    SELECT current_user='dayu_platform_function_owner'
       AND pg_catalog.current_setting('app.tenant_id',true)=CAST(:tenant AS text)
       AND pg_catalog.current_setting('session_replication_role')='origin'
       AND pg_catalog.current_setting('transaction_read_only')='off'
""")
_LOCK = text(f"""
    SELECT pg_catalog.pg_current_xact_id()::text
    FROM (SELECT i.invocation_id FROM dayu_platform.agent_research_invocations i WHERE {_KEY} FOR UPDATE) AS locked
""")
_SOURCE = text(f"""
    SELECT {', '.join('q.' + field for field in _FIELDS)}, i.binding_fingerprint, i.send_authority_fingerprint,
           r.usage_observation_sha256
    FROM (SELECT {', '.join(_INVOCATION_SOURCE_FIELDS)} FROM dayu_platform.agent_research_invocations WHERE {_KEY}) i
    JOIN dayu_platform.agent_research_invocation_results r USING (tenant_id, invocation_id, invocation_version, intent_sha256)
    JOIN dayu_platform.agent_run_outcome_commits q ON (
        q.tenant_id,q.job_run_id,q.correlation_id,q.reserved_host_run_id,q.sink_key_sha256,
        q.original_invocation_attempt_id,q.original_invocation_attempt_fence,q.original_invocation_attempt_token_sha256,
        q.completing_attempt_id,q.envelope_sha256,q.result_document_sha256
    )=(i.tenant_id,i.job_run_id,i.correlation_id,i.reserved_host_run_id,i.sink_key_sha256,
        i.original_invocation_attempt_id,i.original_invocation_attempt_fence,i.original_invocation_attempt_token_sha256,
        r.completing_attempt_id,r.generic_envelope_sha256,r.generic_result_document_sha256)
    JOIN dayu_platform.agent_run_correlations a ON (
        a.tenant_id,a.job_run_id,a.id,a.reserved_host_run_id,a.original_invocation_attempt_id,
        a.original_invocation_attempt_fence,a.original_invocation_attempt_token_sha256,a.send_authority_id,
        a.send_authority_fence,a.send_authority_issued_at,a.send_authority_expires_at,a.send_authority_request_fingerprint,
        a.send_authority_fingerprint,a.sink_key_sha256,a.start_dispatch_version
    )=(i.tenant_id,i.job_run_id,i.correlation_id,i.reserved_host_run_id,i.original_invocation_attempt_id,
        i.original_invocation_attempt_fence,i.original_invocation_attempt_token_sha256,i.send_authority_id,
        i.send_authority_fence,i.send_authority_issued_at,i.send_authority_expires_at,i.send_authority_request_fingerprint,
        i.send_authority_fingerprint,i.authority_sink_key_sha256,i.start_dispatch_version)
    WHERE i.role='PRIMARY' AND i.state IN ('SEND_AUTHORITY_CONSUMED','OUTCOME_COMMITTED')
      AND a.send_authority_state='CONSUMED' AND i.authority_sink_key_sha256=i.sink_key_sha256
      AND r.original_invocation_attempt_id=i.original_invocation_attempt_id AND r.sink_key_sha256=i.sink_key_sha256
      AND r.host_outcome='RESULT_COMMITTED' AND q.host_outcome=r.host_outcome AND r.result_bytes=q.result_document_bytes
      AND r.consumption_disposition='USABLE' AND pg_catalog.pg_current_xact_id_if_assigned()::text=:transaction_id
""")
_READ = text(f"""
    SELECT * FROM dayu_platform.model_provider_request_receipts WHERE {_KEY}
    ORDER BY request_ordinal, lifecycle_ordinal
""")
_INSERT = text("""
    INSERT INTO dayu_platform.model_provider_request_receipts
    SELECT * FROM pg_catalog.jsonb_populate_recordset(NULL::dayu_platform.model_provider_request_receipts, CAST(:rows AS jsonb))
""")


class ProviderLifecycleSourceError(ValueError):
    """所有者事务、已消费发送授权、原结果或重放行不匹配。"""


@dataclass(frozen=True, slots=True)
class ProviderLifecycleReceiptImport:
    """同一事务的候选导入回执，由调用方决定提交。"""

    disposition: Literal["INSERTED", "REPLAYED"]
    sink_key_sha256: str
    envelope_sha256: str
    lifecycle_count: int


def import_success_provider_lifecycle_receipts(
    conn: Connection, tenant: UUID, invocation: UUID, version: int, intent_sha256: str,
) -> ProviderLifecycleReceiptImport:
    """以私有 owner 事务导入原 C1 成功结果。完整精确重放返回相同摘要，漂移时拒绝。

    本候选仅写 Q32。C1 解析器和数据库分别验证原结果和父键，调用方保持
    同一 READ COMMITTED 事务直到提交。适配器摘要标识本候选的固定转换规则。
    """
    if not conn.in_transaction() or conn.get_isolation_level() != "READ COMMITTED":
        raise ProviderLifecycleSourceError(_ERROR)
    keys = {"tenant": tenant, "invocation": invocation, "version": version, "intent": intent_sha256}
    if conn.execute(_ADMIT, {"tenant": tenant}).scalar_one() is not True:
        raise ProviderLifecycleSourceError(_ERROR)
    transaction_id = conn.execute(_LOCK, keys).scalar_one_or_none()
    if transaction_id is None:
        raise ProviderLifecycleSourceError(_ERROR)
    source = conn.execute(_SOURCE, {**keys, "transaction_id": transaction_id}).mappings().one_or_none()
    if source is None:
        raise ProviderLifecycleSourceError(_ERROR)
    try:
        original = decode_agent_run_outcome_row({key: source[key] for key in _FIELDS})
        lifecycle = project_success_provider_lifecycle_v1(original)
    except (JobRepositoryFailureError, ValueError):
        raise ProviderLifecycleSourceError(_ERROR) from None
    if lifecycle.terminal_usage_sha256 != source["usage_observation_sha256"]:
        raise ProviderLifecycleSourceError(_ERROR)
    expected: list[dict[str, _Field]] = []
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
            "sink_key_sha256": lifecycle.sink_key_sha256, "binding_fingerprint": source["binding_fingerprint"],
            "authority_fingerprint": source["send_authority_fingerprint"],
            "provider_operation_identity_state": entry.operation_state,
            "provider_operation_id": entry.operation_id,
            "provider_operation_identity_sha256": entry.operation_sha256,
            "raw_receipt_bytes": raw, "receipt_sha256": entry.receipt_sha256,
            "occurred_at": _EPOCH + timedelta(microseconds=entry.occurred_at_utc_us),
        }
        expected.append(row)
        insert_rows.append({**row, "raw_receipt_bytes": "\\x" + raw.hex()})
    existing = [dict(row) for row in conn.execute(_READ, keys).mappings()]
    if existing:
        if existing != expected:
            raise ProviderLifecycleSourceError(_ERROR)
        return ProviderLifecycleReceiptImport("REPLAYED", lifecycle.sink_key_sha256, lifecycle.envelope_sha256, len(expected))

    with conn.begin_nested():
        if conn.execute(_INSERT, {"rows": dumps(insert_rows, default=str)}).rowcount != len(expected):
            raise ProviderLifecycleSourceError(_ERROR)
        if [dict(row) for row in conn.execute(_READ, keys).mappings()] != expected:
            raise ProviderLifecycleSourceError(_ERROR)
    return ProviderLifecycleReceiptImport("INSERTED", lifecycle.sink_key_sha256, lifecycle.envelope_sha256, len(expected))
