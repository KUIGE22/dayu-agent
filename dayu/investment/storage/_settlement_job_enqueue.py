"""从受保护的 Q21 重建真实结算 Job 请求并核对持久身份。"""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import Row, text
from sqlalchemy.orm import Session

from dayu.investment.domain.identifiers import TenantId, TenantScope
from dayu.investment.domain.jobs import (
    SHADOW_SETTLEMENT_JOB_TYPE,
    JobEnqueueRequest,
    JobHandlerDescriptor,
    JobIdempotencyConflictError,
    JobIdempotencyRecord,
    JobInputError,
    job_enqueue_request_fingerprint,
    parse_canonical_document,
)
from dayu.investment.storage.postgres_jobs import (
    PostgresJobStore,
    _rv_bytes,
    _rv_dt,
    _rv_int,
    _rv_str,
    _rv_uuid,
)

SHADOW_SETTLEMENT_JOB_DESCRIPTOR = JobHandlerDescriptor(
    SHADOW_SETTLEMENT_JOB_TYPE, "investment.shadow-settlement-continuation", 1, 1, 30, 30, 900,
)
_CONFLICT = "SETTLEMENT_CONFIRMATION_CONVERGENCE_INVALID"
_SELECT = text("""
    SELECT continuation_job_definition_id, continuation_job_type, continuation_payload_schema_name,
           continuation_payload_schema_version, continuation_max_attempts, continuation_retry_base_seconds,
           continuation_retry_max_seconds, continuation_lease_duration_seconds,
           continuation_job_idempotency_key, continuation_payload_bytes, continuation_payload_sha256,
           continuation_request_fingerprint, original_available_at, deadline_at, enqueue_state,
           continuation_job_run_id
    FROM dayu_platform.shadow_settlement_obligations
    WHERE tenant_id=:tenant AND obligation_id=:obligation AND continuation_generation=:generation
      AND continuation_request_identity_sha256=:identity
      AND (enqueue_state='CONFIRMED' OR (enqueue_state='PENDING' AND economic_state='PENDING_T1'))
""")

_PENDING = text("""
    SELECT obligation_id, continuation_request_identity_sha256
    FROM dayu_platform.shadow_settlement_obligations
    WHERE tenant_id=:tenant AND continuation_generation=0
      AND enqueue_state='PENDING' AND economic_state='PENDING_T1'
      AND deadline_at > pg_catalog.statement_timestamp()
    ORDER BY deadline_at, original_available_at, obligation_id
    LIMIT :batch_limit
""")
_PENDING_BATCH_LIMIT = 8


@dataclass(frozen=True, slots=True)
class PendingSettlementRequest:
    """应用可见的待确认初代义务定位键。"""

    obligation_id: UUID
    request_identity_sha256: str


def discover_pending_settlement_requests(
    store: PostgresJobStore, scope: TenantScope,
) -> tuple[PendingSettlementRequest, ...]:
    """参数为专用应用仓储及租户。读回未到截止时点的待确认义务，读取失败时传播异常。"""
    session, tenant = store._session(scope)
    try:
        rows = session.execute(_PENDING, {"tenant": tenant.value, "batch_limit": _PENDING_BATCH_LIMIT})
        return tuple(PendingSettlementRequest(
            _rv_uuid(row, "obligation_id"), _rv_str(row, "continuation_request_identity_sha256"),
        ) for row in rows)
    finally:
        store._rollback_and_close(session)


class SettlementJobIdentityError(ValueError):
    """结算义务、实际 Job 或原入队身份不一致。"""


def _request_from_obligation(row: Row) -> JobEnqueueRequest:
    """按实际 Q21 逐字段重建 generic Job 请求，并重算摘要。"""
    descriptor = JobHandlerDescriptor(
        _rv_str(row, "continuation_job_type"),
        _rv_str(row, "continuation_payload_schema_name"),
        _rv_int(row, "continuation_payload_schema_version"),
        _rv_int(row, "continuation_max_attempts"),
        _rv_int(row, "continuation_retry_base_seconds"),
        _rv_int(row, "continuation_retry_max_seconds"),
        _rv_int(row, "continuation_lease_duration_seconds"),
    )
    if descriptor != SHADOW_SETTLEMENT_JOB_DESCRIPTOR:
        raise SettlementJobIdentityError(_CONFLICT)
    raw = _rv_bytes(row, "continuation_payload_bytes")
    payload = parse_canonical_document(
        raw.decode("utf-8"), schema_name=descriptor.payload_schema_name,
        schema_version=descriptor.payload_schema_version,
    )
    request = JobEnqueueRequest(
        descriptor, _rv_str(row, "continuation_job_idempotency_key"), payload,
        _rv_dt(row, "original_available_at"), _rv_dt(row, "deadline_at"),
    )
    if (
        payload.canonical_bytes != raw or payload.sha256 != _rv_str(row, "continuation_payload_sha256")
        or job_enqueue_request_fingerprint(request) != _rv_str(row, "continuation_request_fingerprint")
    ):
        raise SettlementJobIdentityError(_CONFLICT)
    return request


def _assert_exact_job(
    record: JobIdempotencyRecord | None, tenant: TenantId, obligation: Row, request: JobEnqueueRequest,
) -> JobIdempotencyRecord:
    """比较完整的持久化原请求与 Q21，忽略可变的 Job 投影。"""
    if (
        record is None or record.tenant_id != tenant
        or record.definition_id != _rv_uuid(obligation, "continuation_job_definition_id")
        or record.descriptor != request.descriptor or record.idempotency_key != request.idempotency_key
        or record.payload != request.payload or record.payload_sha256 != request.payload.sha256
        or record.request_fingerprint != job_enqueue_request_fingerprint(request)
        or (record.original_available_at, record.deadline_at) != (request.available_at, request.deadline_at)
        or (_rv_str(obligation, "enqueue_state") == "CONFIRMED"
            and record.job_id != _rv_uuid(obligation, "continuation_job_run_id"))
    ):
        raise SettlementJobIdentityError(_CONFLICT)
    return record


def _enqueue_and_read(
    store: PostgresJobStore, session: Session, tenant: TenantId, obligation: Row,
) -> JobIdempotencyRecord:
    """同一 application 会话中复用原 enqueue 和精确读回。"""
    request = _request_from_obligation(obligation)
    record = store._read_enqueue_identity(session, tenant, request.descriptor, request.idempotency_key)
    if record is not None or _rv_str(obligation, "enqueue_state") == "CONFIRMED":
        return _assert_exact_job(record, tenant, obligation, request)
    receipt = store._enqueue_in_session(session, tenant, request, request.payload)
    record = _assert_exact_job(
        store._read_enqueue_identity(session, tenant, request.descriptor, request.idempotency_key),
        tenant, obligation, request,
    )
    if record.job_id != receipt.job_id or record.definition_id != receipt.definition_id:
        raise SettlementJobIdentityError(_CONFLICT)
    return record


def enqueue_settlement_job(
    store: PostgresJobStore, scope: TenantScope, obligation_id: UUID, request_identity_sha256: str,
) -> JobIdempotencyRecord:
    """用隔离 app 事务入队 generation 0 并精确读回，提交后才返回。

    调用方使用实际 app store，随后以独立 SYSTEM 事务确认。调用失败后可以
    用相同键重试。Q21 已确认而 Job 身份缺失时拒绝重新入队。
    """
    if type(obligation_id) is not UUID or obligation_id.int == 0:
        raise SettlementJobIdentityError(_CONFLICT)
    if (
        type(request_identity_sha256) is not str or len(request_identity_sha256) != 64
        or any(character not in "0123456789abcdef" for character in request_identity_sha256)
    ):
        raise SettlementJobIdentityError(_CONFLICT)
    session, tenant = store._session(scope)
    try:
        obligation = session.execute(_SELECT, {
            "tenant": tenant.value, "obligation": obligation_id, "generation": 0,
            "identity": request_identity_sha256,
        }).one_or_none()
        if obligation is None:
            raise SettlementJobIdentityError(_CONFLICT)
        result = _enqueue_and_read(store, session, tenant, obligation)
        store._commit_and_close(session)
        return result
    except (JobInputError, JobIdempotencyConflictError, UnicodeError):
        store._rollback_and_close(session)
        raise SettlementJobIdentityError(_CONFLICT) from None
    except BaseException:
        store._rollback_and_close(session)
        raise
