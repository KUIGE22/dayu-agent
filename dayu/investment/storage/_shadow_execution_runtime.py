"""应用 JobStore 的显式 v6 影子执行能力和同一 attempt 的回执恢复。"""

from dataclasses import dataclass
from hashlib import sha256
from json import loads
from re import fullmatch
from typing import Never
from uuid import UUID

from psycopg import Error as PsycopgError
from sqlalchemy import text
from sqlalchemy.engine import Connection, Engine, RowMapping
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.orm import Session

from dayu.investment.domain.identifiers import TenantScope
from dayu.investment.domain.jobs import (
    AttemptReceiptOutcome,
    AttemptState,
    CanonicalJobDocument,
    GenericAttemptReceiptReason,
    JobAttemptReceipt,
    JobClaim,
    JobCompletion,
    JobDeadlineExceededError,
    JobHandlerDescriptor,
    JobInputError,
    JobLeaseLostError,
    JobRepositoryFailureError,
    JobState,
    JobStateConflictError,
    JsonValue,
    LeaseReleaseReason,
    SafeJobErrorCode,
    build_canonical_document,
    build_generic_attempt_receipt,
    parse_canonical_document,
)
from dayu.investment.storage.db import PLATFORM_SCHEMA_NAME
from dayu.investment.storage.postgres_jobs import (
    _RECEIPT_COLS,
    PostgresJobStore,
    _prefixed_columns,
    _row_definition,
    _row_receipt,
)

_PAYLOAD_SCHEMA = "shadow_execution_request.v1"
_RESULT_SCHEMA = "shadow_execution_result.v1"
_PERSISTED_INVALID = "SHADOW_BUSINESS_PERSISTED_INVALID"
_REPOSITORY_FAILURE = "SHADOW_BUSINESS_REPOSITORY_FAILURE"
_MAX_BIGINT = (1 << 63) - 1
_EFFECT_KEYS = frozenset({
    "economic_operation_key_sha256", "economic_commit_ordinal", "economic_manifest_root_sha256",
    "economic_commit_sha256", "effect_id", "effect_version", "effect_sha256",
})
_TRANSACTION_KEYS = frozenset({
    "ledger_transaction_id", "transaction_version", "transaction_fingerprint",
    "economic_commit_ordinal", "economic_transaction_ordinal",
})
SHADOW_EXECUTION_JOB_DESCRIPTOR = JobHandlerDescriptor(
    "investment.shadow.simulation.execute.v1", _PAYLOAD_SCHEMA, 1, 3, 1, 5, 30,
)
_EXECUTE = text("""
    SELECT r.tenant_id,r.request_id,r.job_run_id,r.proposal_id,r.proposal_version,r.proposal_sha256,
           pg_catalog.array_to_json(r.effects)::text AS effects_json,
           pg_catalog.array_to_json(r.transactions)::text AS transactions_json,
           r.result_bytes,r.result_sha256,r.replayed
    FROM dayu_shadow_execution.execute_request_v1(
      CAST(:tenant AS uuid),CAST(:request AS uuid),CAST(:job AS uuid),
      CAST(:attempt AS uuid),CAST(:fence AS bigint),CAST(:lease_token AS text)
    ) AS r
""")
_EXECUTION_LIMITS = text("""
    SELECT pg_catalog.set_config('lock_timeout','2s',true),
           pg_catalog.set_config('statement_timeout','24s',true)
""")
_RECEIPT = text(f"""
    SELECT {_prefixed_columns("r", _RECEIPT_COLS)},
           d.job_type,d.payload_schema_name,d.payload_schema_version,d.max_attempts,d.retry_base_seconds,
           d.retry_max_seconds,d.lease_duration_seconds,
           (a.fence=:fence AND a.attempt_number=:attempt_number
            AND j.current_attempt_number=a.attempt_number
            AND j.definition_id=:definition AND j.request_payload_schema_name=d.payload_schema_name
            AND j.request_payload_schema_version=d.payload_schema_version
            AND j.payload_sha256=:payload_sha AND j.payload_bytes=:payload_bytes AND j.deadline_at=:deadline
            AND l.acquired_at=a.claimed_at AND l.token_sha256=a.lease_token_sha256 AND l.token_sha256=:token_sha
            AND j.completed_at=r.finalized_at AND a.finished_at=r.finalized_at
            AND l.released_at=r.finalized_at) AS matching_identity,
           (j.state=:job_succeeded AND a.state=:attempt_succeeded
            AND j.safe_failure_code IS NULL AND a.safe_failure_code IS NULL
            AND l.release_reason=:completion) AS matching_success,
           (j.state=:job_cancelled AND a.state=:attempt_cancelled
            AND j.cancel_requested_at<=r.finalized_at
            AND j.safe_failure_code=:cancelled AND a.safe_failure_code=:cancelled
            AND l.release_reason=:cancel_intent) AS matching_cancel
    FROM {PLATFORM_SCHEMA_NAME}.job_attempt_receipts AS r
    LEFT JOIN {PLATFORM_SCHEMA_NAME}.job_attempts AS a
      ON (a.tenant_id,a.job_run_id,a.id)=(r.tenant_id,r.job_run_id,r.attempt_id)
    LEFT JOIN {PLATFORM_SCHEMA_NAME}.job_runs AS j
      ON (j.tenant_id,j.id)=(r.tenant_id,r.job_run_id)
    LEFT JOIN {PLATFORM_SCHEMA_NAME}.job_definitions AS d
      ON (d.tenant_id,d.id)=(j.tenant_id,j.definition_id)
    LEFT JOIN {PLATFORM_SCHEMA_NAME}.job_leases AS l
      ON (l.tenant_id,l.job_run_id,l.attempt_id,l.fence)=(r.tenant_id,r.job_run_id,r.attempt_id,a.fence)
    WHERE (r.tenant_id,r.job_run_id,r.attempt_id)=(:tenant,:job,:attempt)
""")


@dataclass(frozen=True, slots=True)
class ShadowExecutionResult:
    """原公开 v6 结果的规范业务文档与同一领取重放标志。"""

    document: CanonicalJobDocument
    replayed: bool


@dataclass(frozen=True, slots=True)
class _Request:
    """从实际领取的规范负载解析出的请求及建议身份。"""

    id: UUID
    proposal: UUID
    version: int
    sha256: str


class ShadowExecutionBusyError(JobRepositoryFailureError):
    """数据库确认本次事务被锁争用或序列化冲突终止。"""


class _CommitUnconfirmed(JobRepositoryFailureError):
    """收到有效结果后，未取得其事务的提交确认。"""

    def __init__(self, result: ShadowExecutionResult) -> None:
        """保留已校验的提交结果供同一领取恢复。"""
        super().__init__(_REPOSITORY_FAILURE)
        self.result = result


def _invalid() -> Never:
    """以固定安全错误拒绝不闭合的持久结果。"""
    raise JobRepositoryFailureError(_PERSISTED_INVALID) from None


def _uuid(value: JsonValue) -> UUID:
    """解析原 v6 的非零小写规范 UUID。"""
    if not isinstance(value, str):
        raise JobInputError("SHADOW_EXECUTION_INPUT_INVALID")
    parsed = UUID(value)
    if parsed.int == 0 or str(parsed) != value:
        raise JobInputError("SHADOW_EXECUTION_INPUT_INVALID")
    return parsed


def _integer(value: JsonValue, *, minimum: int = 1, maximum: int = _MAX_BIGINT) -> int:
    """验证原生有界整数并拒绝布尔值。"""
    if type(value) is not int or not minimum <= value <= maximum:
        raise JobInputError("SHADOW_EXECUTION_INPUT_INVALID")
    return value


def _sha256(value: JsonValue) -> str:
    """验证原 v6 小写十六进制 SHA-256。"""
    if not isinstance(value, str) or fullmatch(r"[0-9a-f]{64}", value) is None:
        raise JobInputError("SHADOW_EXECUTION_INPUT_INVALID")
    return value


def _request(scope: TenantScope, claim: JobClaim) -> _Request:
    """核对实际领取描述符、原五键 canonical payload 和字段边界。"""
    if type(claim) is not JobClaim or claim.tenant_id != scope.tenant_id:
        raise JobLeaseLostError("SHADOW_CLAIM_LOST")
    if claim.descriptor != SHADOW_EXECUTION_JOB_DESCRIPTOR:
        raise JobInputError("SHADOW_EXECUTION_INPUT_INVALID")
    payload = claim.payload
    try:
        wire = payload.canonical_bytes.decode("utf-8")
        if payload != parse_canonical_document(wire, schema_name=_PAYLOAD_SCHEMA, schema_version=1):
            raise JobInputError("SHADOW_EXECUTION_INPUT_INVALID")
        value: JsonValue = loads(wire)
        if (
            not isinstance(value, dict)
            or set(value) != {"proposal_id", "proposal_sha256", "proposal_version", "request_id", "schema_version"}
            or _integer(value["schema_version"]) != 1
        ):
            raise JobInputError("SHADOW_EXECUTION_INPUT_INVALID")
        return _Request(
            _uuid(value["request_id"]), _uuid(value["proposal_id"]),
            _integer(value["proposal_version"]), _sha256(value["proposal_sha256"]),
        )
    except (ValueError, UnicodeError):
        raise JobInputError("SHADOW_EXECUTION_INPUT_INVALID") from None


def _references(values: JsonValue, *, effects: bool) -> list[JsonValue]:
    """验证完整引用字段、原生身份唯一性和原 SQL 的固定顺序。"""
    if not isinstance(values, list):
        _invalid()
    identities: set[tuple[UUID, int]] = set()
    positions: set[tuple[int, int]] = set()
    order: list[tuple[int, ...]] = []
    for entry in values:
        if not isinstance(entry, dict) or set(entry) != (_EFFECT_KEYS if effects else _TRANSACTION_KEYS):
            _invalid()
        ordinal = _integer(entry["economic_commit_ordinal"], minimum=0)
        if effects:
            identity = (_uuid(entry["effect_id"]), _integer(entry["effect_version"]))
            for name in (
                "economic_operation_key_sha256", "economic_manifest_root_sha256", "economic_commit_sha256",
                "effect_sha256",
            ):
                _sha256(entry[name])
            order.append((ordinal, identity[0].int, identity[1]))
        else:
            identity = (_uuid(entry["ledger_transaction_id"]), _integer(entry["transaction_version"]))
            _sha256(entry["transaction_fingerprint"])
            position = (ordinal, _integer(entry["economic_transaction_ordinal"], minimum=0, maximum=(1 << 31) - 1))
            if position in positions:
                _invalid()
            positions.add(position)
            order.append((*position, identity[0].int, identity[1]))
        if identity in identities:
            _invalid()
        identities.add(identity)
    if order != sorted(order):
        _invalid()
    return values


def _decode_result(row: RowMapping, claim: JobClaim, request: _Request) -> ShadowExecutionResult:
    """以原 v6 typed refs 重建 canonical 结果并逐字节比对。"""
    expected = (UUID(claim.tenant_id.value), request.id, claim.job_id, request.proposal, request.version, request.sha256)
    if tuple(row[key] for key in (
        "tenant_id", "request_id", "job_run_id", "proposal_id", "proposal_version", "proposal_sha256",
    )) != expected:
        _invalid()
    effects, transactions = row["effects_json"], row["transactions_json"]
    raw, replayed = row["result_bytes"], row["replayed"]
    if not isinstance(effects, str) or not isinstance(transactions, str):
        _invalid()
    if not isinstance(raw, (bytes, memoryview)) or type(replayed) is not bool:
        _invalid()
    effect_values: JsonValue = loads(effects)
    transaction_values: JsonValue = loads(transactions)
    document = build_canonical_document(
        {
            "schema_name": _RESULT_SCHEMA, "schema_version": 1, "tenant_id": claim.tenant_id.value,
            "request_id": str(request.id), "job_run_id": str(claim.job_id), "proposal_id": str(request.proposal),
            "proposal_version": request.version, "proposal_sha256": request.sha256,
            "effects": _references(effect_values, effects=True),
            "transactions": _references(transaction_values, effects=False),
        },
        schema_name=_RESULT_SCHEMA, schema_version=1,
    )
    if document.canonical_bytes != bytes(raw) or document.sha256 != row["result_sha256"]:
        _invalid()
    return ShadowExecutionResult(document, replayed)


def _pin_connection(session: Session) -> Connection:
    """将敏感语句固定到原事务连接，并拒绝可记录参数或变更隔离的 bind。"""
    if not session.in_transaction():
        raise JobRepositoryFailureError("SHADOW_BUSINESS_TRANSACTION_REQUIRED")
    bind = session.get_bind(clause=_EXECUTE)
    engine = bind.engine if isinstance(bind, Connection) else bind
    if not isinstance(engine, Engine) or engine.hide_parameters is not True or engine.echo:
        raise JobRepositoryFailureError("SHADOW_BUSINESS_UNSAFE_SQL_LOGGING")
    connection = session.connection()
    if engine is not connection.engine or (isinstance(bind, Connection) and bind is not connection):
        _invalid()
    if connection.exec_driver_sql("SHOW transaction_isolation").scalar_one() != "read committed":
        raise JobRepositoryFailureError("SHADOW_BUSINESS_ISOLATION_UNSUPPORTED")
    connection.exec_driver_sql("SET LOCAL ROLE dayu_platform_app")
    return connection


def _raise_database_error(error: DBAPIError) -> Never:
    """只映射固定 SQLSTATE 和已知安全消息，避免记录原始参数。"""
    original = error.orig
    if isinstance(original, PsycopgError):
        state = original.sqlstate
        key = (state, original.diag.message_primary)
        if key == ("55000", "SHADOW_CLAIM_LOST"):
            raise JobLeaseLostError("SHADOW_CLAIM_LOST") from None
        if key == ("55000", "SHADOW_EXECUTION_DEADLINE"):
            raise JobDeadlineExceededError("SHADOW_EXECUTION_DEADLINE") from None
        if key in {
            ("42501", "SHADOW_AUTHORIZATION_DENIED"), ("23505", "SHADOW_REQUEST_CONFLICT"),
            ("23505", "LEDGER_IDEMPOTENCY_CONFLICT"), ("55000", "SHADOW_EXECUTION_CANCELLED"),
            ("55000", "SHADOW_PRODUCER_UNAVAILABLE"), ("55000", "SHADOW_BUY_PRODUCER_DEPLOYMENT_INVALID"),
        }:
            raise JobStateConflictError(key[1]) from None
        if key == ("22023", "SHADOW_EXECUTION_INPUT_INVALID"):
            raise JobInputError("SHADOW_EXECUTION_INPUT_INVALID") from None
        if state in {"55P03", "40001"} or key == ("57014", "canceling statement due to statement timeout"):
            raise ShadowExecutionBusyError("SHADOW_EXECUTION_BUSY") from None
        if state in {"23502", "23503", "23505", "23514", "22023"}:
            _invalid()
    raise JobRepositoryFailureError(_REPOSITORY_FAILURE) from None


def _execute(
    store: PostgresJobStore, scope: TenantScope, claim: JobClaim, request: _Request,
    *, unconfirmed: ShadowExecutionResult | None = None,
) -> ShadowExecutionResult:
    """用原 JobStore 拥有一次经济事务，验证结果后才提交。"""
    session, tenant = store._session(scope)
    try:
        connection = _pin_connection(session)
        connection.execute(_EXECUTION_LIMITS).one()
        row = connection.execute(_EXECUTE, {
            "tenant": tenant.value, "request": request.id, "job": claim.job_id,
            "attempt": claim.attempt_id, "fence": claim.lease.fence, "lease_token": claim.lease.raw_token,
        }).mappings().one()
        result = _decode_result(row, claim, request)
        # A real rollback can return a fresh first commit with a new database operation time.
        if unconfirmed is not None and (unconfirmed.replayed or result.replayed) and (
            not result.replayed or result.document != unconfirmed.document
        ):
            _invalid()
    except DBAPIError as error:
        store._rollback_and_close(session)
        _raise_database_error(error)
    except (ValueError, UnicodeError):
        store._rollback_and_close(session)
        _invalid()
    except SQLAlchemyError:
        store._rollback_and_close(session)
        raise JobRepositoryFailureError(_REPOSITORY_FAILURE) from None
    except BaseException:
        store._rollback_and_close(session)
        raise
    try:
        store._commit_and_close(session)
    except (JobRepositoryFailureError, SQLAlchemyError, OSError):
        raise _CommitUnconfirmed(result) from None
    return result


def execute_claimed_shadow_request(
    store: PostgresJobStore, scope: TenantScope, claim: JobClaim,
) -> ShadowExecutionResult:
    """执行实际 v6 领取，仅在提交确认缺失时重用同一有效领取。"""
    request = _request(scope, claim)
    try:
        return _execute(store, scope, claim, request)
    except _CommitUnconfirmed as error:
        return _execute(store, scope, claim, request, unconfirmed=error.result)


def _validate_completion(
    receipt: JobAttemptReceipt, claim: JobClaim, result: CanonicalJobDocument,
) -> JobAttemptReceipt:
    """校验原 generic 成功或取消回执的完整字节与绑定。"""
    if (receipt.tenant_id, receipt.job_id, receipt.attempt_id) != (claim.tenant_id, claim.job_id, claim.attempt_id):
        _invalid()
    if receipt.outcome is AttemptReceiptOutcome.SUCCEEDED:
        reason, code, expected_result = GenericAttemptReceiptReason.COMPLETION, None, result
    elif receipt.outcome is AttemptReceiptOutcome.CANCELLED:
        reason, code, expected_result = GenericAttemptReceiptReason.CANCEL_INTENT, SafeJobErrorCode.CANCELLED, None
    else:
        _invalid()
    expected = build_generic_attempt_receipt(
        job_id=claim.job_id, attempt_id=claim.attempt_id, outcome=receipt.outcome, reason=reason,
        safe_error_code=code, result_ref=expected_result,
    )
    if receipt.safe_error_code != code or receipt.result != expected_result or receipt.receipt != expected:
        _invalid()
    return receipt


def _read_completed(
    store: PostgresJobStore, scope: TenantScope, claim: JobClaim, result: CanonicalJobDocument,
) -> JobAttemptReceipt | None:
    """从独立事务读回同一租户、Job、attempt、fence 和原回执。"""
    session, tenant = store._session(scope)
    try:
        row = session.execute(_RECEIPT, {
            "tenant": tenant.value, "job": claim.job_id, "attempt": claim.attempt_id,
            "fence": claim.lease.fence, "attempt_number": claim.attempt_number, "definition": claim.definition_id,
            "payload_sha": claim.payload.sha256, "payload_bytes": claim.payload.canonical_bytes,
            "token_sha": sha256(claim.lease.raw_token.encode("ascii")).hexdigest(),
            "deadline": claim.deadline_at, "job_succeeded": JobState.SUCCEEDED.value,
            "attempt_succeeded": AttemptState.SUCCEEDED.value, "completion": LeaseReleaseReason.COMPLETION.value,
            "job_cancelled": JobState.CANCELLED.value, "attempt_cancelled": AttemptState.CANCELLED.value,
            "cancelled": SafeJobErrorCode.CANCELLED.value, "cancel_intent": LeaseReleaseReason.CANCEL_INTENT.value,
        }).one_or_none()
        if row is None:
            return None
        if row.matching_identity is not True or _row_definition(row) != SHADOW_EXECUTION_JOB_DESCRIPTOR:
            _invalid()
        receipt = _validate_completion(_row_receipt(row), claim, result)
        if receipt.outcome is AttemptReceiptOutcome.SUCCEEDED and row.matching_success is True:
            return receipt
        if receipt.outcome is AttemptReceiptOutcome.CANCELLED and row.matching_cancel is True:
            return receipt
        _invalid()
    except (SQLAlchemyError, JobInputError):
        raise JobRepositoryFailureError(_REPOSITORY_FAILURE) from None
    finally:
        store._rollback_and_close(session)


def complete_shadow_execution_job(
    store: PostgresJobStore, scope: TenantScope, claim: JobClaim, result: ShadowExecutionResult,
) -> JobAttemptReceipt:
    """由可信调用方用已返回的执行结果完成原 Job，独立恢复同一原回执。"""
    request = _request(scope, claim)
    if type(result) is not ShadowExecutionResult or type(result.replayed) is not bool:
        _invalid()
    document = result.document
    try:
        wire = document.canonical_bytes.decode("utf-8")
        value: JsonValue = loads(wire)
        if (
            document != parse_canonical_document(wire, schema_name=_RESULT_SCHEMA, schema_version=1)
            or not isinstance(value, dict)
            or set(value) != {
                "schema_name", "schema_version", "tenant_id", "request_id", "job_run_id",
                "proposal_id", "proposal_version", "proposal_sha256", "effects", "transactions",
            }
            or value["schema_name"] != _RESULT_SCHEMA or _integer(value["schema_version"]) != 1
            or _integer(value["proposal_version"]) != request.version
            or (value.get("tenant_id"), value.get("request_id"), value.get("job_run_id"), value.get("proposal_id"),
                value.get("proposal_version"), value.get("proposal_sha256"))
            != (claim.tenant_id.value, str(request.id), str(claim.job_id), str(request.proposal),
                request.version, request.sha256)
        ):
            _invalid()
        _references(value["effects"], effects=True)
        _references(value["transactions"], effects=False)
    except (ValueError, UnicodeError):
        _invalid()
    try:
        receipt = store.complete(scope, claim.lease, JobCompletion(document))
    except (JobRepositoryFailureError, JobLeaseLostError):
        recovered = _read_completed(store, scope, claim, document)
        if recovered is None:
            raise
        return recovered
    return _validate_completion(receipt, claim, document)
