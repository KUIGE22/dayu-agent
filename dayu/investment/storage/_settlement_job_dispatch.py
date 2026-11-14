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
    JobLeaseLostError,
    JobRepositoryFailureError,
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
    store: PostgresJobStore, scope: TenantScope, claim: JobClaim,
) -> _SettlementJobResult:
    """通过 app 事务调用受保护的 O15。同一有效 claim 可重放未知提交。"""
    if claim.tenant_id != scope.tenant_id or claim.descriptor != SHADOW_SETTLEMENT_JOB_DESCRIPTOR:
        raise SettlementJobIdentityError(_CONFLICT)
    session, tenant = store._session(scope)
    keys = {"tenant_id": tenant.value, "job_id": claim.job_id}
    try:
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


def execute_claimed_settlement(store: PostgresJobStore, scope: TenantScope, claim: JobClaim) -> JobAttemptReceipt:
    """执行受保护的原 O15，再用其结果完成原 Job。

    锁竞争会返回 PostgreSQL 错误，调用方可在 lease 仍有效时重试同一 claim。
    若提交确认丢失，经济提交重放同一 claim，Job 完成读回精确回执。
    """
    try:
        settled = _commit_claimed_settlement(store, scope, claim)
    except JobRepositoryFailureError:
        settled = _commit_claimed_settlement(store, scope, claim)
    result = settled.completion_document()
    try:
        receipt = store.complete(scope, claim.lease, JobCompletion(result))
    except (JobRepositoryFailureError, JobLeaseLostError):
        recovered = read_completed_settlement_job(
            store, scope, job_id=claim.job_id, attempt_id=claim.attempt_id, fence=claim.lease.fence, result=result,
        )
        if recovered is None:
            raise
        return recovered
    if receipt.outcome is not AttemptReceiptOutcome.SUCCEEDED or receipt.result != result:
        raise SettlementJobIdentityError(_CONFLICT)
    return receipt
