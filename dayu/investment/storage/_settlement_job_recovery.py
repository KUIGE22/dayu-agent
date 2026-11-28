"""在 lease 结束后并列核对已提交的经济结算和原 Job 终态。"""

from dataclasses import dataclass
from re import fullmatch
from uuid import UUID

from psycopg.errors import CheckViolation
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.identifiers import TenantScope
from dayu.investment.domain.jobs import (
    AttemptReceiptOutcome,
    AttemptState,
    CanonicalJobDocument,
    GenericAttemptReceiptReason,
    JobAttemptReceipt,
    JobRepositoryFailureError,
    JobState,
    SafeJobErrorCode,
    build_generic_attempt_receipt,
)
from dayu.investment.storage._settlement_job_dispatch import _SettlementJobResult
from dayu.investment.storage._settlement_job_enqueue import SHADOW_SETTLEMENT_JOB_DESCRIPTOR
from dayu.investment.storage.postgres_jobs import (
    _RECEIPT_COLS,
    PostgresJobStore,
    _RowLike,
    _prefixed_columns,
    _row_definition,
    _row_receipt,
    _rv,
    _rv_dt,
    _rv_int,
    _rv_str,
)

_CONFLICT = "SETTLEMENT_JOB_RECOVERY_CONFLICT"
_MAX_FENCE = (1 << 63) - 1
_JOB = text(f"""
    SELECT {_prefixed_columns("r", _RECEIPT_COLS)}, a.fence, a.state AS attempt_state,
           j.state AS job_state, l.release_reason,
           d.job_type,d.payload_schema_name,d.payload_schema_version,
           d.max_attempts,d.retry_base_seconds,d.retry_max_seconds,d.lease_duration_seconds,
           (j.completed_at=r.finalized_at AND a.finished_at=r.finalized_at
            AND l.released_at=r.finalized_at AND l.acquired_at=a.claimed_at
            AND (l.release_reason<>'lease_expired' OR a.lease_expires_at<=r.finalized_at)
            AND (l.release_reason<>'cancel_intent' OR j.cancel_requested_at<=r.finalized_at)
            AND j.safe_failure_code IS NOT DISTINCT FROM r.safe_error_code
            AND a.safe_failure_code IS NOT DISTINCT FROM r.safe_error_code) AS terminal_links
    FROM dayu_platform.job_runs j
    JOIN dayu_platform.job_definitions d ON (d.tenant_id,d.id)=(j.tenant_id,j.definition_id)
    LEFT JOIN dayu_platform.job_attempts a
      ON (a.tenant_id,a.job_run_id,a.attempt_number)=(j.tenant_id,j.id,j.current_attempt_number)
     AND a.id=:attempt
    LEFT JOIN dayu_platform.job_leases l
      ON (l.tenant_id,l.job_run_id,l.attempt_id,l.fence,l.token_sha256)
       = (a.tenant_id,a.job_run_id,a.id,a.fence,a.lease_token_sha256)
    LEFT JOIN dayu_platform.job_attempt_receipts r
      ON (r.tenant_id,r.job_run_id,r.attempt_id)=(a.tenant_id,a.job_run_id,a.id)
    WHERE (j.tenant_id,j.id)=(:tenant,:job) AND j.state IN ('succeeded','failed','cancelled')
""")
_ECONOMICS = text("""
    SELECT * FROM dayu_platform.read_committed_settlement_continuation_v1(
        :tenant,:job,:obligation,CAST(:identity AS char(64))
    )
""")


class SettlementJobRecoveryConflict(ValueError):
    """结算与终态 Job 的持久父链或原回执不闭合。"""


@dataclass(frozen=True, slots=True)
class SettledJobOutcome:
    """同一初代请求的结算结果和原 Job 回执，各自保留持久事实。"""

    settlement: CanonicalJobDocument
    receipt: JobAttemptReceipt
    job_state: JobState


def _terminal_receipt(row: _RowLike, fence: int) -> tuple[JobState, JobAttemptReceipt]:
    """核对原 Job 终态、lease 释放原因与原回执的规范字节。

    Args:
        row: 同一租户的 Job 终态查询行。
        fence: 请求核验的原 attempt fence。
    Returns:
        原 Job 状态和不可变回执。
    Raises:
        SettlementJobRecoveryConflict: 任一原终态父键、原因或回执不匹配。
    """
    if _rv(row, "terminal_links") is not True or _rv_int(row, "fence") != fence:
        raise SettlementJobRecoveryConflict(_CONFLICT)
    try:
        state = JobState(_rv_str(row, "job_state"))
        attempt = AttemptState(_rv_str(row, "attempt_state"))
        reason = GenericAttemptReceiptReason(_rv_str(row, "release_reason"))
        receipt = _row_receipt(row)
        expected = build_generic_attempt_receipt(
            job_id=receipt.job_id, attempt_id=receipt.attempt_id, outcome=receipt.outcome,
            reason=reason, safe_error_code=receipt.safe_error_code, result_ref=receipt.result,
        )
    except ValueError:
        raise SettlementJobRecoveryConflict(_CONFLICT) from None
    actual = (state, attempt, receipt.outcome)
    if reason is GenericAttemptReceiptReason.COMPLETION:
        valid = actual == (JobState.SUCCEEDED, AttemptState.SUCCEEDED, AttemptReceiptOutcome.SUCCEEDED)
    elif reason is GenericAttemptReceiptReason.CANCEL_INTENT:
        valid = actual == (JobState.CANCELLED, AttemptState.CANCELLED, AttemptReceiptOutcome.CANCELLED)
    elif reason is GenericAttemptReceiptReason.LEASE_EXPIRED:
        valid = (
            actual == (JobState.FAILED, AttemptState.ABANDONED, AttemptReceiptOutcome.FAILED)
            and receipt.safe_error_code in (SafeJobErrorCode.RETRY_EXHAUSTED, SafeJobErrorCode.DEADLINE_EXCEEDED)
        )
    else:
        valid = actual == (JobState.FAILED, AttemptState.FAILED, AttemptReceiptOutcome.FAILED)
    if not valid or receipt.receipt != expected:
        raise SettlementJobRecoveryConflict(_CONFLICT)
    return state, receipt


def read_settled_job_outcome(
    store: PostgresJobStore, scope: TenantScope, *, obligation_id: UUID, job_id: UUID,
    attempt_id: UUID, fence: int, request_identity: str,
) -> SettledJobOutcome | None:
    """按原请求读回已经提交的经济结算和同一终态 Job。

    Args:
        store: 使用受限 app 连接的原 Job 仓储。
        scope: 应用租户范围。
        obligation_id: 原初代义务。
        job_id: Q77 的原 Job。
        attempt_id: 当前终态 attempt。
        fence: 同一 attempt 的正整数 fence。
        request_identity: 原 Q77 请求身份。
    Returns:
        两份原持久结果。没有可见终态或经济尚未结算时返回 None。
    Raises:
        SettlementJobRecoveryConflict: 可见持久证据或请求身份冲突。
        JobRepositoryFailureError: 原仓储读回失败。
        DBAPIError: PostgreSQL 连接、锁竞争或其他数据库错误。
    """
    if (
        any(type(value) is not UUID or value.int == 0 for value in (obligation_id, job_id, attempt_id))
        or type(fence) is not int or not 0 < fence <= _MAX_FENCE
        or type(request_identity) is not str or fullmatch(r"[0-9a-f]{64}", request_identity) is None
    ):
        raise SettlementJobRecoveryConflict(_CONFLICT)
    session, tenant = store._session(scope)
    try:
        keys = {"tenant": tenant.value, "job": job_id}
        # SQL 先锁定原 Job，保留锁直到读取并核对 generic 终态。
        economic = session.execute(
            _ECONOMICS, {**keys, "obligation": obligation_id, "identity": request_identity},
        ).one_or_none()
        if economic is None:
            return None
        row = session.execute(_JOB, {**keys, "attempt": attempt_id}).one_or_none()
        if row is None or _row_definition(row) != SHADOW_SETTLEMENT_JOB_DESCRIPTOR:
            raise SettlementJobRecoveryConflict(_CONFLICT)
        state, receipt = _terminal_receipt(row, fence)
        if (receipt.tenant_id, receipt.job_id, receipt.attempt_id) != (tenant, job_id, attempt_id):
            raise SettlementJobRecoveryConflict(_CONFLICT)
        result = _SettlementJobResult.from_row(obligation_id, economic).completion_document()
        if (
            _rv_dt(economic, "settled_at") > receipt.finalized_at
            or (state is JobState.SUCCEEDED and receipt.result != result)
        ):
            raise SettlementJobRecoveryConflict(_CONFLICT)
        return SettledJobOutcome(result, receipt, state)
    except DBAPIError as exc:
        if isinstance(exc.orig, CheckViolation):
            raise SettlementJobRecoveryConflict(_CONFLICT) from None
        if exc.connection_invalidated:
            raise JobRepositoryFailureError() from None
        raise
    finally:
        store._rollback_and_close(session)
