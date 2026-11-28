"""供显式装配的原 v6 影子执行 PlatformWorker 网关。"""

import asyncio
from dataclasses import replace
from threading import Lock

from sqlalchemy.orm import Session, sessionmaker

from dayu.investment.domain.identifiers import TenantScope
from dayu.investment.domain.jobs import (
    AgentRunGovernanceCursor,
    AgentRunGovernancePage,
    JobAttemptReceipt,
    JobCancellationSignalProtocol,
    JobClaim,
    JobCompletion,
    JobCorrelationInvariantError,
    JobDeadlineExceededError,
    JobFailure,
    JobGovernanceRequiredError,
    JobHeartbeatAction,
    JobHeartbeatResult,
    JobInputError,
    JobLeaseHandle,
    JobLeaseLostError,
    JobRecoveryResult,
    JobRepositoryFailureError,
    JobStateConflictError,
    SafeJobErrorCode,
)
from dayu.investment.storage._shadow_execution_runtime import (
    ShadowExecutionBusyError,
    ShadowExecutionResult,
    complete_shadow_execution_job,
    execute_claimed_shadow_request,
)
from dayu.investment.storage.postgres_jobs import PostgresJobStore

_RETRY_DELAY_SECONDS = 0.1
_RETRY_WINDOW_SECONDS = 4.0


async def _execute_in_owned_thread(
    store: PostgresJobStore, scope: TenantScope, claim: JobClaim,
) -> ShadowExecutionResult:
    """持有本次 SQL 调用直至退出，再传播外层取消以完成 Worker drain。"""
    task = asyncio.create_task(asyncio.to_thread(execute_claimed_shadow_request, store, scope, claim))
    first_cancel: asyncio.CancelledError | None = None
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError as error:
            if first_cancel is None:
                first_cancel = error
        except Exception:
            if first_cancel is None:
                raise
    if first_cancel is not None:
        if not task.cancelled():
            task.exception()
        raise first_cancel
    return task.result()


class ShadowExecutionWorkerGateway:
    """只领取 v6 工作，以原 JobStore 和公开执行入口完成单个当前 attempt。"""

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        """固定专用队列和当前领取状态，供一个 PlatformWorker 使用。"""
        self._store = PostgresJobStore(session_factory, shadow_execution_only=True)
        self._lock = Lock()
        self._claim: JobClaim | None = None
        self._result: ShadowExecutionResult | None = None

    def recover(self, scope: TenantScope) -> tuple[JobRecoveryResult, ...]:
        """通过原仓储收敛专用队列的过期 attempt。"""
        return self._store.recover(scope)

    def claim(self, scope: TenantScope, worker_id: str) -> JobClaim | None:
        """按原 lease 协议领取一个具有原 v6 定义的 Job。"""
        claim = self._store.claim(scope, worker_id)
        with self._lock:
            self._claim, self._result = claim, None
        return claim

    def _require_claim(self, scope: TenantScope, lease: JobLeaseHandle) -> JobClaim:
        """在调用方持锁时验证当前 attempt 和原始领取凭据。"""
        claim = self._claim
        if (
            claim is None
            or claim.tenant_id != scope.tenant_id
            or replace(lease, expires_at=claim.lease.expires_at) != claim.lease
        ):
            raise JobStateConflictError()
        return claim

    async def execute_claim(
        self, scope: TenantScope, claim: JobClaim, cancellation: JobCancellationSignalProtocol,
    ) -> JobCompletion | JobFailure:
        """执行公开 v6 能力并持有实际结果，供 Worker 随后终结。"""
        with self._lock:
            if self._require_claim(scope, claim.lease) != claim:
                raise JobStateConflictError()
        loop = asyncio.get_running_loop()
        retry_until = loop.time() + _RETRY_WINDOW_SECONDS
        while not cancellation.is_cancel_requested():
            try:
                result = await _execute_in_owned_thread(self._store, scope, claim)
            except ShadowExecutionBusyError:
                remaining = retry_until - loop.time()
                if remaining <= 0:
                    return JobFailure(SafeJobErrorCode.SOURCE_OPERATION_BUSY, retryable=True)
                try:
                    await asyncio.wait_for(cancellation.wait_cancel_requested(), min(_RETRY_DELAY_SECONDS, remaining))
                except TimeoutError:
                    if loop.time() >= retry_until:
                        return JobFailure(SafeJobErrorCode.SOURCE_OPERATION_BUSY, retryable=True)
            except JobLeaseLostError:
                # The original fail rejects this lease without a write if it is already lost.
                return JobFailure(SafeJobErrorCode.SOURCE_INTERRUPTED, retryable=True)
            except JobDeadlineExceededError:
                return JobFailure(SafeJobErrorCode.DEADLINE_EXCEEDED, retryable=False)
            except JobStateConflictError as error:
                if error.args == ("SHADOW_EXECUTION_CANCELLED",):
                    return JobFailure(SafeJobErrorCode.CANCELLED, retryable=False)
                return JobFailure(SafeJobErrorCode.SOURCE_INVALID, retryable=False)
            except JobInputError:
                return JobFailure(SafeJobErrorCode.SOURCE_INVALID, retryable=False)
            except JobRepositoryFailureError as error:
                if error.args == ("SHADOW_BUSINESS_PERSISTED_INVALID",):
                    return JobFailure(SafeJobErrorCode.SOURCE_INVALID, retryable=False)
                return JobFailure(SafeJobErrorCode.REPOSITORY_FAILURE, retryable=True)
            else:
                with self._lock:
                    self._require_claim(scope, claim.lease)
                    self._result = result
                return JobCompletion(result.document)
        raise asyncio.CancelledError

    def heartbeat(self, scope: TenantScope, lease: JobLeaseHandle) -> JobHeartbeatResult:
        """由原 JobStore 续约并保持取消、截止时间及失效语义。"""
        with self._lock:
            self._require_claim(scope, lease)
        result = self._store.heartbeat(scope, lease)
        if result.action is JobHeartbeatAction.GOVERNANCE_REQUIRED:
            raise JobCorrelationInvariantError()
        return result

    def complete(self, scope: TenantScope, lease: JobLeaseHandle, completion: JobCompletion) -> JobAttemptReceipt:
        """只完成此网关已验证的结果，并恢复原成功或取消回执。"""
        with self._lock:
            claim = self._require_claim(scope, lease)
            result = self._result
            if result is None or result.document != completion.result:
                raise JobStateConflictError()
        try:
            receipt = complete_shadow_execution_job(self._store, scope, replace(claim, lease=lease), result)
        except JobGovernanceRequiredError:
            raise JobCorrelationInvariantError() from None
        with self._lock:
            self._require_claim(scope, lease)
            self._claim, self._result = None, None
        return receipt

    def fail(self, scope: TenantScope, lease: JobLeaseHandle, failure: JobFailure) -> JobRecoveryResult:
        """以原 Job 状态机记录闭合失败、取消或重试。"""
        with self._lock:
            self._require_claim(scope, lease)
        try:
            result = self._store.fail(scope, lease, failure)
        except JobGovernanceRequiredError:
            raise JobCorrelationInvariantError() from None
        with self._lock:
            self._require_claim(scope, lease)
            self._claim, self._result = None, None
        return result

    def govern_agent_runs(
        self, scope: TenantScope, cursor: AgentRunGovernanceCursor | None, *, limit: int,
    ) -> AgentRunGovernancePage:
        """返回专用影子队列的空 Host 治理页。"""
        return AgentRunGovernancePage((), None)
