"""以真实 Job claim 驱动受保护的结算和原完成入口。"""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.identifiers import TenantScope
from dayu.investment.domain.jobs import (
    AttemptReceiptOutcome,
    CanonicalJobDocument,
    JobAttemptReceipt,
    JobClaim,
    JobCompletion,
    JobLeaseHandle,
    JobLeaseLostError,
    JobRepositoryFailureError,
    SafeJobErrorCode,
    build_canonical_document,
)
from dayu.investment.storage._settlement_job_enqueue import SHADOW_SETTLEMENT_JOB_DESCRIPTOR, SettlementJobIdentityError
from dayu.investment.storage._settlement_job_terminal_readback import read_completed_settlement_job
from dayu.investment.storage.postgres_jobs import (
    PostgresJobStore,
    _RowLike,
    _rv_bytes,
    _rv_dt,
    _rv_int,
    _rv_str,
    _rv_uuid,
)

_CONFLICT = "SETTLEMENT_CONTINUATION_CLAIM_INVALID"
_RESULT_SCHEMA = "investment.shadow-settlement-result"
_EXECUTION_LIMITS = text("""
    SELECT pg_catalog.set_config('lock_timeout','2s',true),
           pg_catalog.set_config('statement_timeout','8s',true)
""")
_LOCATOR = text("""
    SELECT obligation_id, continuation_request_identity_sha256, continuation_job_definition_id,
           continuation_payload_bytes, continuation_payload_sha256, deadline_at
    FROM dayu_platform.shadow_settlement_obligations
    WHERE tenant_id=:tenant_id AND continuation_job_run_id=:job_id
      AND continuation_generation=0 AND enqueue_state='CONFIRMED'
""")
_COMMIT = text("""
    SELECT x.economic_commit_ordinal, x.economic_manifest_root_sha256, x.economic_commit_sha256,
           x.ledger_transaction_id, x.transaction_fingerprint, x.event_ordinal, x.event_sha256,
           x.knowledge_commit_ordinal, x.knowledge_commit_sha256
    FROM dayu_platform.commit_settlement_continuation_v1(
        :tenant_id, :job_id, :attempt_id, :fence, :lease_token, :obligation_id,
        CAST(:request_identity AS char(64))
    ) AS x
""")


@dataclass(frozen=True, slots=True)
class _SettlementJobResult:
    """可传给原 Job 完成入口的结算身份，字段均来自受保护的原 O15。"""

    obligation_id: UUID
    economic_ordinal: int
    economic_manifest_sha256: str
    economic_commit_sha256: str
    ledger_transaction_id: UUID
    ledger_transaction_sha256: str
    settlement_event_ordinal: int
    settlement_event_sha256: str
    knowledge_ordinal: int
    knowledge_commit_sha256: str

    @classmethod
    def from_row(cls, obligation: UUID, row: _RowLike) -> "_SettlementJobResult":
        """从受保护 SQL 的结果行提取结算身份。

        Args:
            obligation: 已核对的原义务 UUID。
            row: 原 O15 写入或终态重放返回的持久身份。
        Returns:
            同一经济、知识和账本身份。
        Raises:
            JobRepositoryFailureError: 持久字段类型非法。
        """
        return cls(
            obligation, _rv_int(row, "economic_commit_ordinal"), _rv_str(row, "economic_manifest_root_sha256"),
            _rv_str(row, "economic_commit_sha256"), _rv_uuid(row, "ledger_transaction_id"),
            _rv_str(row, "transaction_fingerprint"), _rv_int(row, "event_ordinal"), _rv_str(row, "event_sha256"),
            _rv_int(row, "knowledge_commit_ordinal"), _rv_str(row, "knowledge_commit_sha256"),
        )

    def completion_document(self) -> CanonicalJobDocument:
        """生成稳定的原 Job 业务结果，避免将 claim 或授权字段写入结果。"""
        return build_canonical_document({
            "obligation_id": str(self.obligation_id),
            "economic_commit_ordinal": self.economic_ordinal,
            "economic_manifest_root_sha256": self.economic_manifest_sha256,
            "economic_commit_sha256": self.economic_commit_sha256,
            "ledger_transaction_id": str(self.ledger_transaction_id),
            "transaction_fingerprint": self.ledger_transaction_sha256,
            "event_ordinal": self.settlement_event_ordinal,
            "event_sha256": self.settlement_event_sha256,
            "knowledge_commit_ordinal": self.knowledge_ordinal,
            "knowledge_commit_sha256": self.knowledge_commit_sha256,
        }, schema_name=_RESULT_SCHEMA, schema_version=1)


def _commit_claimed_settlement(
    store: PostgresJobStore, scope: TenantScope, claim: JobClaim, *, bounded: bool = False,
) -> _SettlementJobResult:
    """通过应用事务调用受保护的 O15，同一有效 claim 可重放未知提交。

    Args:
        store: 使用受限应用连接的 Job 仓储。
        scope: 已验证的租户范围。
        claim: 对应初代结算 Job 的实际领取记录。
        bounded: 为内置 worker 设置事务内锁等待和语句时间上限。
    Returns:
        从原 O15 读出的精确持久结果。
    Raises:
        SettlementJobIdentityError: 结算 Job 与原请求身份不一致。
        JobRepositoryFailureError: 仓储、连接或提交失败。
        DBAPIError: PostgreSQL 拒绝领取或经济操作。
    """
    if claim.tenant_id != scope.tenant_id or claim.descriptor != SHADOW_SETTLEMENT_JOB_DESCRIPTOR:
        raise SettlementJobIdentityError(_CONFLICT)
    session, tenant = store._session(scope)
    keys = {"tenant_id": tenant.value, "job_id": claim.job_id}
    try:
        if bounded:
            session.execute(_EXECUTION_LIMITS).one()
        locators = session.execute(_LOCATOR, keys).fetchmany(2)
        if len(locators) != 1:
            raise SettlementJobIdentityError(_CONFLICT)
        (locator,) = locators
        obligation = _rv_uuid(locator, "obligation_id")
        if (
            claim.definition_id != _rv_uuid(locator, "continuation_job_definition_id")
            or claim.payload.canonical_bytes != _rv_bytes(locator, "continuation_payload_bytes")
            or claim.payload.sha256 != _rv_str(locator, "continuation_payload_sha256")
            or claim.deadline_at != _rv_dt(locator, "deadline_at")
        ):
            raise SettlementJobIdentityError(_CONFLICT)
        row = session.execute(_COMMIT, {
            **keys, "attempt_id": claim.attempt_id, "fence": claim.lease.fence, "lease_token": claim.lease.raw_token,
            "obligation_id": obligation, "request_identity": _rv_str(locator, "continuation_request_identity_sha256"),
        }).one()
        settled = _SettlementJobResult.from_row(obligation, row)
        store._commit_and_close(session)
        return settled
    except DBAPIError as exc:
        store._rollback_and_close(session)
        if exc.connection_invalidated:
            raise JobRepositoryFailureError() from None
        raise
    except BaseException:
        store._rollback_and_close(session)
        raise


def settle_claimed_job(
    store: PostgresJobStore, scope: TenantScope, claim: JobClaim,
) -> JobCompletion:
    """以实际 claim 提交受保护的原 O15 并返回业务完成内容。

    Args:
        store: 使用受限应用连接的 Job 仓储。
        scope: 已验证的租户范围。
        claim: 对应初代结算 Job 的实际领取记录。
    Returns:
        只含原结算持久身份的完成内容。
    Raises:
        SettlementJobIdentityError: 结算 Job 与原请求身份不一致。
        JobRepositoryFailureError: 仓储失败且同一 claim 重放仍未收敛。
        DBAPIError: PostgreSQL 拒绝领取或经济操作。
    """
    try:
        settled = _commit_claimed_settlement(store, scope, claim, bounded=True)
    except JobRepositoryFailureError:
        settled = _commit_claimed_settlement(store, scope, claim, bounded=True)
    return JobCompletion(settled.completion_document())


def complete_settlement_job(
    store: PostgresJobStore, scope: TenantScope, lease: JobLeaseHandle, completion: JobCompletion,
) -> JobAttemptReceipt:
    """通过原 JobStore 收口结算 Job，提交不明时核验原完成或取消回执。

    Args:
        store: 使用受限应用连接的 Job 仓储。
        scope: 已验证的租户范围。
        lease: 结算 Job 当前 attempt 的实际 lease。
        completion: 从受保护的原 O15 持久结果派生的完成内容。
    Returns:
        原 JobStore 成功或取消回执，包含提交不明后独立核验的原回执。
    Raises:
        SettlementJobIdentityError: 原完成回执与 lease 或业务结果不一致。
        SettlementJobCompletionConflict: 可见原回执与预期身份不一致。
        JobRepositoryFailureError: 仓储失败且未读回同一原回执。
        JobLeaseLostError: lease 已失效且未读回同一原回执。
        JobDeadlineExceededError: 原 JobStore 已按截止时间收口。
        JobGovernanceRequiredError: 原 JobStore 发现此 attempt 由治理收口。
    """
    try:
        receipt = store.complete(scope, lease, completion)
    except (JobRepositoryFailureError, JobLeaseLostError):
        recovered = read_completed_settlement_job(
            store, scope, job_id=lease.job_id, attempt_id=lease.attempt_id,
            fence=lease.fence, result=completion.result, allow_cancelled=True,
        )
        if recovered is None:
            raise
        return recovered
    if (receipt.tenant_id, receipt.job_id, receipt.attempt_id) != (scope.tenant_id, lease.job_id, lease.attempt_id):
        raise SettlementJobIdentityError(_CONFLICT)
    if (
        receipt.outcome is AttemptReceiptOutcome.SUCCEEDED
        and receipt.result == completion.result
        and receipt.safe_error_code is None
    ) or (
        receipt.outcome is AttemptReceiptOutcome.CANCELLED
        and receipt.result is None
        and receipt.safe_error_code is SafeJobErrorCode.CANCELLED
    ):
        return receipt
    raise SettlementJobIdentityError(_CONFLICT)


def execute_claimed_settlement(store: PostgresJobStore, scope: TenantScope, claim: JobClaim) -> JobAttemptReceipt:
    """按现有顺序执行原经济结算和独立的 Job 完成。

    Args:
        store: 使用受限应用连接的 Job 仓储。
        scope: 已验证的租户范围。
        claim: 对应初代结算 Job 的实际领取记录。
    Returns:
        原 JobStore 的持久 attempt 回执。
    Raises:
        SettlementJobIdentityError: 原结算或完成回执身份不一致。
        SettlementJobCompletionConflict: 独立读回回执与预期身份不一致。
        JobRepositoryFailureError: 仓储提交或独立读回失败。
        JobLeaseLostError: lease 已失效且未读回同一原成功回执。
        JobDeadlineExceededError: 原 JobStore 已按截止时间收口。
        JobGovernanceRequiredError: 原 JobStore 发现此 attempt 由治理收口。
        DBAPIError: PostgreSQL 拒绝经济操作。
    """
    completion = settle_claimed_job(store, scope, claim)
    return complete_settlement_job(store, scope, claim.lease, completion)
