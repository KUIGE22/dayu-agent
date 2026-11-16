"""在同一应用事务内完成原 v6 影子 Job 入队和请求签发。"""

from dataclasses import dataclass, replace
from datetime import timedelta
from hashlib import sha256
from json import dumps
from typing import Literal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Engine, RowMapping
from sqlalchemy.exc import DBAPIError, SQLAlchemyError

from dayu.investment.domain.identifiers import TenantScope
from dayu.investment.domain.jobs import (
    SHADOW_EXECUTION_JOB_DESCRIPTOR,
    CanonicalJobDocument,
    JobEnqueueRequest,
    JobIdempotencyConflictError,
    JobIdempotencyRecord,
    JobInputError,
    JobRepositoryFailureError,
    JobStateConflictError,
    build_canonical_document,
    job_enqueue_request_fingerprint,
)
from dayu.investment.storage._shadow_execution_runtime import (
    _EXECUTION_LIMITS,
    _REPOSITORY_FAILURE,
    _Request,
    _integer,
    _invalid,
    _pin_connection,
    _raise_database_error,
    _sha256,
)
from dayu.investment.storage.postgres_jobs import PostgresJobStore, _clock, _rv_dt, _rv_int, _rv_str, _rv_uuid

_DESCRIPTOR = SHADOW_EXECUTION_JOB_DESCRIPTOR
_MAX_DEADLINE_SECONDS = 120
_DEFAULT_DEADLINE_SECONDS = 119
_ISSUED_FIELDS = (
    "tenant_id", "request_id", "job_run_id", "definition_id", "proposal_id", "proposal_version", "proposal_sha256",
    "request_record_sha256", "job_payload_sha256", "job_request_fingerprint", "idempotency_key", "available_at", "deadline_at",
)
_COLUMNS = ",".join(f"r.{name}" for name in _ISSUED_FIELDS)
_LOOKUP = text(f"""
    SELECT {_COLUMNS}
    FROM dayu_shadow_execution.lookup_request_v1(
        CAST(:tenant AS uuid),CAST(:request AS uuid),CAST(:proposal AS uuid),CAST(:proposal_version AS bigint),
        CAST(:proposal_sha AS char(64)),CAST(:bearer AS bytea)
    ) AS r
""")
_ISSUE = text(f"""
    SELECT {_COLUMNS}
    FROM dayu_shadow_execution.issue_request_v1(
        CAST(:tenant AS uuid),CAST(:request AS uuid),CAST(:job AS uuid),CAST(:proposal AS uuid),
        CAST(:proposal_version AS bigint),CAST(:proposal_sha AS char(64)),CAST(:bearer AS bytea)
    ) AS r
""")
_MEMBER_ARGS = """
    CAST(:nonce AS uuid),CAST(:ordinal AS integer),CAST(:line_sha AS char(64)),
    CAST(:risk AS uuid),CAST(:risk_sha AS char(64)),CAST(:side AS text)
"""
_LOOKUP_MEMBER = text(f"""
    SELECT {_COLUMNS}
    FROM dayu_shadow_execution.lookup_member_request_v1(
        CAST(:tenant AS uuid),CAST(:request AS uuid),CAST(:proposal AS uuid),CAST(:proposal_version AS bigint),
        CAST(:proposal_sha AS char(64)),CAST(:bearer AS bytea),{_MEMBER_ARGS}
    ) AS r
""")
_ISSUE_MEMBER = text(f"""
    SELECT {_COLUMNS}
    FROM dayu_shadow_execution.issue_member_request_v1(
        CAST(:tenant AS uuid),CAST(:request AS uuid),CAST(:job AS uuid),CAST(:proposal AS uuid),
        CAST(:proposal_version AS bigint),CAST(:proposal_sha AS char(64)),CAST(:bearer AS bytea),{_MEMBER_ARGS}
    ) AS r
""")


@dataclass(frozen=True, slots=True)
class ShadowExecutionMember:
    """一个已封存的 Q41/Q42 成员及其执行方向。"""

    line_ordinal: int
    line_sha256: str
    risk_verdict_id: UUID
    verdict_sha256: str
    side: Literal["BUY", "SELL"]


@dataclass(frozen=True, slots=True)
class IssuedShadowExecution:
    """已确认原 v6 签发身份、原始 Job 请求和是否重放。"""

    request_id: UUID
    request_record_sha256: str
    job: JobIdempotencyRecord
    replayed: bool


class _IssuanceUnconfirmed(JobRepositoryFailureError):
    """已核对签发结果，尚未收到提交确认。"""

    def __init__(self, result: IssuedShadowExecution) -> None:
        """保存无凭据的结果，供下一事务核对，无额外返回值或异常。"""
        super().__init__(_REPOSITORY_FAILURE)
        self.result = result


def _validate_issuance(
    issued: RowMapping, request: _Request, job: JobIdempotencyRecord, payload: CanonicalJobDocument, replayed: bool,
) -> IssuedShadowExecution:
    """按签发回执及原 Job 核对范围和线协议，返回安全身份，漂移时抛持久状态错误。"""
    row = {name: issued[name] for name in _ISSUED_FIELDS}
    if (
        (
            _rv_uuid(row, "tenant_id"), _rv_uuid(row, "request_id"), _rv_uuid(row, "job_run_id"),
            _rv_uuid(row, "definition_id"), _rv_uuid(row, "proposal_id"), _rv_int(row, "proposal_version"),
            _rv_str(row, "proposal_sha256"), _rv_str(row, "job_payload_sha256"),
            _rv_str(row, "job_request_fingerprint"), _rv_str(row, "idempotency_key"),
            _rv_dt(row, "available_at"), _rv_dt(row, "deadline_at"),
        ) != (
            UUID(job.tenant_id.value), request.id, job.job_id, job.definition_id,
            request.proposal, request.version, request.sha256, job.payload_sha256, job.request_fingerprint,
            job.idempotency_key, job.original_available_at, job.deadline_at,
        )
        or job.payload != payload
    ):
        _invalid()
    try:
        request_sha = _sha256(_rv_str(row, "request_record_sha256"))
    except JobInputError:
        _invalid()
    return IssuedShadowExecution(request.id, request_sha, job, replayed)


def _issue_once(
    store: PostgresJobStore, scope: TenantScope, request: _Request, payload: CanonicalJobDocument,
    raw_bearer: bytes, duration: timedelta, *, member: ShadowExecutionMember | None = None,
    nonce: UUID | None = None, unconfirmed: IssuedShadowExecution | None = None,
) -> IssuedShadowExecution:
    """用独立应用事务签发或回读；失败回滚，提交确认不明时携安全结果抛出。"""
    session, tenant = store._session(scope, require_owned_transaction=True)
    try:
        engine = session.get_bind()
        lookup, issue = (_LOOKUP, _ISSUE) if member is None else (_LOOKUP_MEMBER, _ISSUE_MEMBER)
        if (
            not isinstance(engine, Engine) or session.get_bind(clause=lookup) is not engine
            or session.get_bind(clause=issue) is not engine
        ):
            raise JobRepositoryFailureError("JOB_OWNED_TRANSACTION_REQUIRED")
        conn = _pin_connection(session)
        if conn.engine is not engine:
            raise JobRepositoryFailureError("JOB_OWNED_TRANSACTION_REQUIRED")
        conn.execute(_EXECUTION_LIMITS).one()
        params = {
            "tenant": tenant.value, "request": request.id, "proposal": request.proposal,
            "proposal_version": request.version, "proposal_sha": request.sha256, "bearer": raw_bearer,
        }
        if member is not None:
            params.update(nonce=nonce, ordinal=member.line_ordinal, line_sha=member.line_sha256,
                          risk=member.risk_verdict_id, risk_sha=member.verdict_sha256, side=member.side)
        key = f"shadow-execution/v1/{request.id}"
        # 原 lookup 鉴权后取得同一请求事务锁；无回执行时也持锁直至提交。
        row = conn.execute(lookup, params).mappings().one_or_none()
        replayed = row is not None
        inserted_identity: tuple[UUID, UUID, str] | None = None
        if row is None:
            if unconfirmed is not None and unconfirmed.replayed:
                _invalid()
            available_at, _ = _clock(session)
            enqueue = JobEnqueueRequest(_DESCRIPTOR, key, payload, available_at, available_at + duration)
            receipt = store._enqueue_in_session(session, tenant, enqueue, payload)
            if receipt.idempotency_reused:
                # 旧独立入队留下的未签发 Job 不应由当前请求认领。
                raise JobStateConflictError("SHADOW_REQUEST_CONFLICT")
            inserted_identity = receipt.job_id, receipt.definition_id, job_enqueue_request_fingerprint(enqueue)
            row = conn.execute(issue, {**params, "job": receipt.job_id}).mappings().one()

        # 原 JobIdempotencyRecord 以持久原始时间和截止时间重算完整指纹。
        job = store._read_enqueue_identity(session, tenant, _DESCRIPTOR, key)
        if job is None:
            _invalid()
        if inserted_identity is not None and (job.job_id, job.definition_id, job.request_fingerprint) != inserted_identity:
            _invalid()
        if job.deadline_at - job.original_available_at != duration:
            raise JobStateConflictError("SHADOW_REQUEST_CONFLICT")
        result = _validate_issuance(row, request, job, payload, replayed)
        if unconfirmed is not None and replayed and replace(result, replayed=unconfirmed.replayed) != unconfirmed:
            _invalid()
    except JobIdempotencyConflictError:
        store._rollback_and_close(session)
        raise JobStateConflictError("SHADOW_REQUEST_CONFLICT") from None
    except DBAPIError as error:
        store._rollback_and_close(session)
        _raise_database_error(error)
    except SQLAlchemyError:
        store._rollback_and_close(session)
        raise JobRepositoryFailureError(_REPOSITORY_FAILURE) from None
    except BaseException:
        store._rollback_and_close(session)
        raise
    try:
        store._commit_and_close(session)
    except (JobRepositoryFailureError, SQLAlchemyError, OSError):
        raise _IssuanceUnconfirmed(result) from None
    return result


def issue_shadow_execution_request(
    store: PostgresJobStore, scope: TenantScope, *, request_id: UUID, proposal_id: UUID,
    proposal_version: int, proposal_sha256: str, raw_bearer: bytes,
    deadline_seconds: int = _DEFAULT_DEADLINE_SECONDS, member: ShadowExecutionMember | None = None,
) -> IssuedShadowExecution:
    """以原应用登录、租户和 bearer 为确切提案签发原 v6 请求。

    Args:
        store: 使用原应用数据库登录的 JobStore。
        scope: 与原 bearer 绑定的租户范围。
        request_id: 首次调用与原义重试共用的非零 UUID。显式提供成员时用作请求 nonce。
        proposal_id: 被签发的提案 UUID。
        proposal_version: 提案原生版本。
        proposal_sha256: 提案原生摘要。
        raw_bearer: 仅向原数据库签发、查询入口提交的原始凭据。
        deadline_seconds: 首次事务数据库时钟起算的有效期，范围 1 至 120 秒。重试用原有效期。
        member: 混合提案中要执行的单个确切 Q41/Q42 成员。返回的 Job 请求 UUID 承诺该成员。

    Returns:
        已确认提交的请求和原始 Job 身份。

    Raises:
        JobInputError: 请求身份或有效期非法。
        JobStateConflictError: 原权限校验失败，或请求同键不同身份。
        JobRepositoryFailureError: 持久化身份无效或无法确认数据库事务。
    """
    if (
        type(request_id) is not UUID or request_id.int == 0 or type(proposal_id) is not UUID or proposal_id.int == 0
        or type(raw_bearer) is not bytes
    ):
        raise JobInputError("SHADOW_EXECUTION_INPUT_INVALID")
    duration = timedelta(seconds=_integer(deadline_seconds, maximum=_MAX_DEADLINE_SECONDS))
    request = _Request(request_id, proposal_id, _integer(proposal_version), _sha256(proposal_sha256))
    if member is not None:
        if (type(member.risk_verdict_id) is not UUID or member.risk_verdict_id.int == 0
            or member.side not in ("BUY", "SELL")):
            raise JobInputError("SHADOW_EXECUTION_INPUT_INVALID")
        member_bytes = dumps(
            ["DAYU_SHADOW_MEMBER_REQUEST_V1", str(UUID(scope.tenant_id.value)), str(request_id), str(proposal_id),
             request.version, request.sha256, _integer(member.line_ordinal, minimum=0, maximum=2**31-1),
             _sha256(member.line_sha256), str(member.risk_verdict_id), _sha256(member.verdict_sha256), member.side],
            separators=(",", ":"),
        ).encode("ascii")
        request = replace(request, id=UUID(bytes=sha256(member_bytes).digest()[:16]))
    payload = build_canonical_document(
        {
            "schema_version": _DESCRIPTOR.payload_schema_version, "request_id": str(request.id),
            "proposal_id": str(request.proposal), "proposal_version": request.version, "proposal_sha256": request.sha256,
        },
        schema_name=_DESCRIPTOR.payload_schema_name, schema_version=_DESCRIPTOR.payload_schema_version,
    )
    try:
        return _issue_once(store, scope, request, payload, raw_bearer, duration, member=member, nonce=request_id)
    except _IssuanceUnconfirmed as error:
        try:
            return _issue_once(store, scope, request, payload, raw_bearer, duration,
                               member=member, nonce=request_id, unconfirmed=error.result)
        except _IssuanceUnconfirmed:
            raise JobRepositoryFailureError(_REPOSITORY_FAILURE) from None
