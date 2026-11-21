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
from dayu.investment.domain.jobs import AgentRunOutcomeCommitRecordV1, JobRepositoryFailureError
from dayu.investment.storage.postgres_agent_outcomes import _FIELDS, decode_agent_run_outcome_row
from dayu.investment.storage.protocols import ProviderSendAuthorityStoreResultV1, verify_provider_send_authority_fingerprint_v1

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
_OWNER_SCOPE = """
    current_user='dayu_platform_function_owner'
    AND pg_catalog.current_setting('app.tenant_id',true)=CAST(:tenant AS text)
    AND pg_catalog.current_setting('session_replication_role')='origin'
    AND pg_catalog.current_setting('transaction_read_only')='off'
    AND pg_catalog.current_setting('transaction_isolation')='read committed'
"""
_ADMIT = text(f"SELECT {_OWNER_SCOPE}")
_ARC_JOIN = """
    JOIN dayu_platform.agent_run_correlations a ON (
        a.tenant_id,a.job_run_id,a.id,a.reserved_host_run_id,a.original_invocation_attempt_id,
        a.original_invocation_attempt_fence,a.original_invocation_attempt_token_sha256,a.send_authority_id,
        a.send_authority_fence,a.send_authority_issued_at,a.send_authority_expires_at,a.send_authority_request_fingerprint,
        a.send_authority_fingerprint,a.sink_key_sha256,a.start_dispatch_version
    )=(i.tenant_id,i.job_run_id,i.correlation_id,i.reserved_host_run_id,i.original_invocation_attempt_id,
        i.original_invocation_attempt_fence,i.original_invocation_attempt_token_sha256,i.send_authority_id,
        i.send_authority_fence,i.send_authority_issued_at,i.send_authority_expires_at,i.send_authority_request_fingerprint,
        i.send_authority_fingerprint,i.authority_sink_key_sha256,i.start_dispatch_version)
"""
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
    {_ARC_JOIN}
    WHERE i.role='PRIMARY' AND i.state IN ('SEND_AUTHORITY_CONSUMED','OUTCOME_COMMITTED')
      AND a.send_authority_state='CONSUMED' AND i.authority_sink_key_sha256=i.sink_key_sha256
      AND r.original_invocation_attempt_id=i.original_invocation_attempt_id AND r.sink_key_sha256=i.sink_key_sha256
      AND r.host_outcome='RESULT_COMMITTED' AND q.host_outcome=r.host_outcome AND r.result_bytes=q.result_document_bytes
      AND r.consumption_disposition='USABLE' AND pg_catalog.pg_current_xact_id_if_assigned()::text=:transaction_id
      AND ({_OWNER_SCOPE})
""")
_NATIVE_ISSUER = text(f"""
    SELECT a.id AS correlation_id, a.reserved_host_run_id, a.send_authority_id, a.send_authority_fence,
           a.send_authority_issued_at, a.send_authority_expires_at, a.send_authority_request_fingerprint,
           a.start_dispatch_version, i.sink_key_sha256, i.binding_fingerprint, a.send_authority_fingerprint,
           e.event_sha256, e.occurred_at,
           CASE WHEN pg_catalog.octet_length(e.event_bytes)=pg_catalog.octet_length(f.expected_frame)
                THEN CASE WHEN e.event_bytes=f.expected_frame
                               AND pg_catalog.encode(pg_catalog.sha256(f.expected_frame),'hex')=e.event_sha256
                          THEN e.event_bytes END
           END AS event_bytes
    FROM (SELECT {', '.join(_INVOCATION_SOURCE_FIELDS)}, row_version
          FROM dayu_platform.agent_research_invocations WHERE {_KEY}) i
    {_ARC_JOIN}
    JOIN dayu_platform.agent_research_invocation_events e ON
        (e.tenant_id,e.invocation_id,e.invocation_version,e.intent_sha256)
        =(i.tenant_id,i.invocation_id,i.invocation_version,i.intent_sha256)
    CROSS JOIN LATERAL (
        SELECT dayu_platform.provider_send_authority_encoder_v1(
            a.send_authority_request_fingerprint::text,1,a.id,a.reserved_host_run_id,
            a.send_authority_id,a.send_authority_fence,
            (EXTRACT(EPOCH FROM a.send_authority_expires_at)*1000000)::bigint,a.start_dispatch_version,
            i.sink_key_sha256::text,i.binding_fingerprint::text,
            (EXTRACT(EPOCH FROM a.send_authority_issued_at)*1000000)::bigint
        ) AS expected_frame
    ) f
    WHERE i.role='PRIMARY' AND i.authority_sink_key_sha256=i.sink_key_sha256
      AND a.send_authority_fence=1 AND a.start_dispatch_version=0
      AND a.send_authority_issued_at>=timestamptz '1970-01-01 00:00:00+00'
      AND a.send_authority_issued_at<a.send_authority_expires_at
      AND a.send_authority_expires_at<=timestamptz '9999-12-31 23:59:59.999999+00'
      AND (
           (a.send_authority_state='ISSUED' AND i.state='SEND_AUTHORITY_ISSUED' AND i.row_version=1)
           OR (a.send_authority_state='CONSUMED' AND (
                (i.state='SEND_AUTHORITY_CONSUMED' AND i.row_version>=2)
                OR (i.state='OUTCOME_COMMITTED' AND i.row_version>=3)
           ))
      )
      AND e.event_ordinal=1 AND e.event_kind='SEND_AUTHORITY_ISSUED'
      AND e.event_sha256=a.send_authority_fingerprint AND e.occurred_at=a.send_authority_issued_at
      AND pg_catalog.pg_current_xact_id_if_assigned()::text=:transaction_id
      AND ({_OWNER_SCOPE})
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


@dataclass(frozen=True, slots=True)
class _LockedProviderLifecycleSource:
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


def _lock_provider_invocation(
    conn: Connection, tenant: UUID, invocation: UUID, version: int, intent_sha256: str,
) -> str:
    """按精确 invocation 键取得原 owner 事务行锁，返回 PostgreSQL xact ID。

    Args:
        conn: 由调用方开启且保持至读回或写入结束的同一 owner 事务。
        tenant: 当前数据库会话声明的租户。
        invocation: 原调用 ID。
        version: 原调用版本。
        intent_sha256: 原意图摘要。
    Returns:
        获得行锁的 PostgreSQL xact ID。
    Raises:
        ProviderLifecycleSourceError: 事务、租户或原调用失配。
    """
    if not conn.in_transaction() or conn.get_isolation_level() != "READ COMMITTED":
        raise ProviderLifecycleSourceError(_ERROR)
    keys = {"tenant": tenant, "invocation": invocation, "version": version, "intent": intent_sha256}
    if conn.execute(_ADMIT, {"tenant": tenant}).scalar_one() is not True:
        raise ProviderLifecycleSourceError(_ERROR)
    transaction_id = conn.execute(_LOCK, keys).scalar_one_or_none()
    if type(transaction_id) is not str:
        raise ProviderLifecycleSourceError(_ERROR)
    return transaction_id


def _read_locked_success_provider_source(
    conn: Connection, tenant: UUID, invocation: UUID, version: int, intent_sha256: str,
) -> _LockedProviderLifecycleSource:
    """取得精确 invocation 锁后，在同一事务读取原 C1 和 Q32 投影。

    Args:
        conn: 持续到导入结束的原 owner 事务连接。
        tenant: 当前数据库会话声明的租户。
        invocation: 原调用 ID。
        version: 原调用版本。
        intent_sha256: 原意图摘要。
    Returns:
        经独立验证的 C1、成功生命周期投影和持久关联摘要。
    Raises:
        ProviderLifecycleSourceError: 原结果、投影、用量摘要或所有者事务失配。
    """
    keys = {"tenant": tenant, "invocation": invocation, "version": version, "intent": intent_sha256}
    transaction_id = _lock_provider_invocation(conn, tenant, invocation, version, intent_sha256)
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
    return _LockedProviderLifecycleSource(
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
        conn: 供原 owner 核验历史发行的同一可写事务。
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
        transaction_id = _lock_provider_invocation(conn, tenant, invocation, version, intent_sha256)
        # ARC/Q29/Q30 使用同一语句快照。原发行先锁 ARC，再锁 invocation。
        row = conn.execute(_NATIVE_ISSUER, {**keys, "transaction_id": transaction_id}).mappings().one_or_none()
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
    except (SQLAlchemyError, JobRepositoryFailureError, OverflowError):
        raise ProviderLifecycleSourceError(_ERROR) from None
    return _NativeProviderSendAuthority(result, request_fingerprint, raw, event_sha256, occurred)


def import_success_provider_lifecycle_receipts(
    conn: Connection, tenant: UUID, invocation: UUID, version: int, intent_sha256: str,
) -> ProviderLifecycleReceiptImport:
    """以私有 owner 事务导入原 C1 成功结果。完整精确重放返回相同摘要，漂移时拒绝。

    本候选仅写 Q32。C1 解析器和数据库分别验证原结果和父键，调用方保持
    同一 READ COMMITTED 事务直到提交。适配器摘要标识本候选的固定转换规则。
    """
    keys = {"tenant": tenant, "invocation": invocation, "version": version, "intent": intent_sha256}
    source = _read_locked_success_provider_source(conn, tenant, invocation, version, intent_sha256)
    lifecycle = source.lifecycle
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
            "sink_key_sha256": lifecycle.sink_key_sha256, "binding_fingerprint": source.binding_fingerprint,
            "authority_fingerprint": source.authority_fingerprint,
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
