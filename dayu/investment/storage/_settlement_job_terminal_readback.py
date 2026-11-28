"""按原租户和 fence 读回结算 Job 的持久完成回执。"""

from hashlib import sha256
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from dayu.investment.domain.identifiers import TenantScope
from dayu.investment.domain.jobs import (
    GENERIC_ATTEMPT_RECEIPT_SCHEMA_NAME,
    GENERIC_ATTEMPT_RECEIPT_SCHEMA_VERSION,
    AttemptReceiptOutcome,
    AttemptState,
    CanonicalJobDocument,
    GenericAttemptReceiptReason,
    JobAttemptReceipt,
    JobInputError,
    JobRepositoryFailureError,
    JobState,
    LeaseReleaseReason,
    SafeJobErrorCode,
    build_generic_attempt_receipt,
    parse_canonical_document,
    parse_generic_attempt_receipt,
)
from dayu.investment.storage._settlement_job_enqueue import SHADOW_SETTLEMENT_JOB_DESCRIPTOR
from dayu.investment.storage.db import PLATFORM_SCHEMA_NAME
from dayu.investment.storage.postgres_jobs import (
    _RECEIPT_COLS,
    PostgresJobStore,
    _prefixed_columns,
    _row_definition,
    _row_receipt,
    _rv,
    _rv_int,
)

_CONFLICT = "SETTLEMENT_JOB_COMPLETION_READBACK_CONFLICT"
_MAX_FENCE = (1 << 63) - 1
_SELECT = text(f"""
    SELECT {_prefixed_columns("r", _RECEIPT_COLS)}, a.fence,
           d.job_type, d.payload_schema_name, d.payload_schema_version,
           d.max_attempts, d.retry_base_seconds, d.retry_max_seconds, d.lease_duration_seconds,
           (j.current_attempt_number=a.attempt_number
            AND j.request_payload_schema_name=d.payload_schema_name
            AND j.request_payload_schema_version=d.payload_schema_version
            AND j.completed_at=r.finalized_at AND a.finished_at=r.finalized_at
            AND l.released_at=r.finalized_at) AS matching_terminal,
           (j.state=:job_succeeded AND a.state=:attempt_succeeded
            AND j.safe_failure_code IS NULL AND a.safe_failure_code IS NULL
            AND l.release_reason=:completion) AS matching_success,
           (j.state=:job_cancelled AND a.state=:attempt_cancelled
            AND j.cancel_requested_at<=r.finalized_at
            AND j.safe_failure_code=:cancelled_code AND a.safe_failure_code=:cancelled_code
            AND r.safe_error_code=:cancelled_code AND r.result_schema_name IS NULL
            AND r.result_schema_version IS NULL AND r.result_bytes IS NULL AND r.result_sha256 IS NULL
            AND l.release_reason=:cancel_intent AND l.acquired_at=a.claimed_at
            AND l.token_sha256=a.lease_token_sha256) AS matching_cancel
    FROM {PLATFORM_SCHEMA_NAME}.job_attempt_receipts AS r
    LEFT JOIN {PLATFORM_SCHEMA_NAME}.job_attempts AS a
      ON (a.tenant_id,a.job_run_id,a.id)=(r.tenant_id,r.job_run_id,r.attempt_id)
    LEFT JOIN {PLATFORM_SCHEMA_NAME}.job_runs AS j
      ON (j.tenant_id,j.id)=(r.tenant_id,r.job_run_id)
    LEFT JOIN {PLATFORM_SCHEMA_NAME}.job_definitions AS d
      ON (d.tenant_id,d.id)=(j.tenant_id,j.definition_id)
    LEFT JOIN {PLATFORM_SCHEMA_NAME}.job_leases AS l
      ON (l.tenant_id,l.job_run_id,l.attempt_id,l.fence)=(r.tenant_id,r.job_run_id,r.attempt_id,a.fence)
    WHERE r.tenant_id=:tenant AND r.job_run_id=:job_id AND r.attempt_id=:attempt_id
""")


class SettlementJobCompletionConflict(ValueError):
    """可见终态或调用方预期与同一结算完成身份不一致。"""


def _validate_result(result: CanonicalJobDocument) -> None:
    """验证调用方提供的结果确为 canonical 且摘要一致。

    Args:
        result: 调用方预期的精确结果。
    Returns:
        无。
    Raises:
        SettlementJobCompletionConflict: schema、字节或摘要非法。
    """
    if type(result) is not CanonicalJobDocument:
        raise SettlementJobCompletionConflict(_CONFLICT)
    try:
        validated = parse_canonical_document(
            result.canonical_bytes.decode("utf-8"),
            schema_name=result.schema_name,
            schema_version=result.schema_version,
        )
    except (JobInputError, UnicodeError):
        raise SettlementJobCompletionConflict(_CONFLICT) from None
    if validated != result:
        raise SettlementJobCompletionConflict(_CONFLICT)


def _validate_receipt(receipt: JobAttemptReceipt, result: CanonicalJobDocument) -> None:
    """校验持久回执的原始字节与预期完成内容。

    Args:
        receipt: 从数据库读出的原回执。
        result: 已验证的精确预期结果。
    Returns:
        无。
    Raises:
        SettlementJobCompletionConflict: 回执绑定不一致。
    """
    document = receipt.receipt
    if (
        receipt.outcome is not AttemptReceiptOutcome.SUCCEEDED
        or receipt.result != result
        or receipt.safe_error_code is not None
        or document.schema_name != GENERIC_ATTEMPT_RECEIPT_SCHEMA_NAME
        or document.schema_version != GENERIC_ATTEMPT_RECEIPT_SCHEMA_VERSION
        or sha256(document.canonical_bytes).hexdigest() != document.sha256
    ):
        raise SettlementJobCompletionConflict(_CONFLICT)
    parsed = parse_generic_attempt_receipt(document.canonical_bytes.decode("utf-8"))
    if (
        parsed["job_id"] != str(receipt.job_id)
        or parsed["attempt_id"] != str(receipt.attempt_id)
        or parsed["outcome"] != AttemptReceiptOutcome.SUCCEEDED.value
        or parsed["reason"] != GenericAttemptReceiptReason.COMPLETION.value
        or parsed["result"] != {
            "schema_name": result.schema_name,
            "schema_version": result.schema_version,
            "sha256": result.sha256,
        }
    ):
        raise SettlementJobCompletionConflict(_CONFLICT)


def _validate_cancelled_receipt(receipt: JobAttemptReceipt) -> None:
    """核对原 JobStore 写入的取消回执字节。

    Args:
        receipt: 由同一 Job、attempt 和 lease 关联读出的取消回执。
    Returns:
        无。
    Raises:
        SettlementJobCompletionConflict: 取消回执字段或字节不一致。
    """
    expected = build_generic_attempt_receipt(
        job_id=receipt.job_id, attempt_id=receipt.attempt_id, outcome=AttemptReceiptOutcome.CANCELLED,
        reason=GenericAttemptReceiptReason.CANCEL_INTENT, safe_error_code=SafeJobErrorCode.CANCELLED, result_ref=None,
    )
    if (
        receipt.outcome is not AttemptReceiptOutcome.CANCELLED
        or receipt.safe_error_code is not SafeJobErrorCode.CANCELLED
        or receipt.result is not None
        or receipt.receipt != expected
    ):
        raise SettlementJobCompletionConflict(_CONFLICT)


def read_completed_settlement_job(
    store: PostgresJobStore,
    scope: TenantScope,
    *,
    job_id: UUID,
    attempt_id: UUID,
    fence: int,
    result: CanonicalJobDocument,
    allow_cancelled: bool = False,
) -> JobAttemptReceipt | None:
    """从独立应用事务读取同一结算 Job 的持久完成回执。

    Args:
        store: 应用角色使用的 generic Job 仓储。
        scope: 要求可见回执的租户范围。
        job_id: 实际结算 Job UUID。
        attempt_id: 实际领取的 attempt UUID。
        fence: 实际领取的正整数 fence。
        result: 成功分支待核对的精确 canonical 结果。
        allow_cancelled: 同时允许原 JobStore 的取消意图回执。
    Returns:
        原始 immutable 回执。没有可见回执时返回 None。
    Raises:
        SettlementJobCompletionConflict: 身份、结果或持久终态不一致。
        JobInputError: 租户 scope 无效。
        JobRepositoryFailureError: 应用事务、租户上下文或查询失败。
    """
    if (
        type(job_id) is not UUID or job_id.int == 0
        or type(attempt_id) is not UUID or attempt_id.int == 0
        or type(fence) is not int or not 0 < fence <= _MAX_FENCE
        or type(allow_cancelled) is not bool
    ):
        raise SettlementJobCompletionConflict(_CONFLICT)
    _validate_result(result)
    session, tenant = store._session(scope)
    try:
        row = session.execute(_SELECT, {
            "tenant": tenant.value,
            "job_id": job_id,
            "attempt_id": attempt_id,
            "job_succeeded": JobState.SUCCEEDED.value,
            "attempt_succeeded": AttemptState.SUCCEEDED.value,
            "completion": LeaseReleaseReason.COMPLETION.value,
            "job_cancelled": JobState.CANCELLED.value,
            "attempt_cancelled": AttemptState.CANCELLED.value,
            "cancelled_code": SafeJobErrorCode.CANCELLED.value,
            "cancel_intent": LeaseReleaseReason.CANCEL_INTENT.value,
        }).one_or_none()
        if row is None:
            return None
        if (
            _rv(row, "matching_terminal") is not True
            or _rv_int(row, "fence") != fence
            or _row_definition(row) != SHADOW_SETTLEMENT_JOB_DESCRIPTOR
        ):
            raise SettlementJobCompletionConflict(_CONFLICT)
        receipt = _row_receipt(row)
        if (receipt.tenant_id, receipt.job_id, receipt.attempt_id) != (tenant, job_id, attempt_id):
            raise SettlementJobCompletionConflict(_CONFLICT)
        if _rv(row, "matching_success") is True:
            _validate_receipt(receipt, result)
        elif allow_cancelled and _rv(row, "matching_cancel") is True:
            _validate_cancelled_receipt(receipt)
        else:
            raise SettlementJobCompletionConflict(_CONFLICT)
        return receipt
    except (JobInputError, UnicodeError):
        raise SettlementJobCompletionConflict(_CONFLICT) from None
    except SQLAlchemyError:
        raise JobRepositoryFailureError() from None
    finally:
        store._rollback_and_close(session)
