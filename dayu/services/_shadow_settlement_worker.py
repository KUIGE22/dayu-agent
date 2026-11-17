"""供显式装配的 shadow 结算 Worker 使用的受信 Job 网关。"""

import asyncio
from threading import Lock
from typing import Final
from uuid import UUID

from psycopg.errors import LockNotAvailable, ObjectNotInPrerequisiteState, SerializationFailure
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from dayu.investment.domain.identifiers import TenantId, TenantScope
from dayu.investment.domain.jobs import (
    AgentRunGovernanceCursor,
    AgentRunGovernancePage,
    JobAttemptReceipt,
    JobCancellationSignalProtocol,
    JobClaim,
    JobCompletion,
    JobCorrelationInvariantError,
    JobFailure,
    JobHeartbeatAction,
    JobHeartbeatResult,
    JobLeaseHandle,
    JobRecoveryResult,
    JobRepositoryFailureError,
    JobStateConflictError,
)
from dayu.investment.storage._settlement_job_confirmation import confirm_settlement_job
from dayu.investment.storage._settlement_job_enqueue import discover_pending_settlement_requests, enqueue_settlement_job
from dayu.investment.storage._settlement_job_dispatch import complete_settlement_job, settle_claimed_job
from dayu.investment.storage.postgres_jobs import PostgresJobStore

_RETRY_DELAY_SECONDS: Final = 0.1
_RETRY_WINDOW_SECONDS: Final = 4.0
_STOP_MESSAGES: Final = frozenset(("SETTLEMENT_CLAIM_LOST", "SETTLEMENT_DISPATCH_CANCELLED"))


async def _settle_in_owned_thread(store: PostgresJobStore, scope: TenantScope, claim: JobClaim) -> JobCompletion:
    """运行同步 O15，并在传播取消前等待数据库调用退出。

    Args:
        store: 专用结算仓储。
        scope: 当前租户。
        claim: 由该队列领取的原生句柄。
    Returns:
        原 O15 结果派生的 Job 完成文档。
    Raises:
        asyncio.CancelledError: 数据库调用结束后传播外层取消。
        Exception: 经济事务失败。
    """
    task = asyncio.create_task(asyncio.to_thread(settle_claimed_job, store, scope, claim))
    first_cancel: asyncio.CancelledError | None = None
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError as exc:
            if first_cancel is None:
                first_cancel = exc
        except Exception:
            if first_cancel is None:
                raise
    if first_cancel is not None:
        if not task.cancelled():
            task.exception()
        raise first_cancel
    return task.result()


class ShadowSettlementWorkerGateway:
    """使用专用仓储承接原 PlatformWorker 协议的结算入口。"""

    def __init__(self, session_factory: sessionmaker[Session], *, system_engine: Engine | None = None) -> None:
        """固定此网关的专用结算范围。

        Args:
            session_factory: 已安装结算候选、进入事务时使用 app 角色的工厂。
            system_engine: 隔离 SYSTEM 引擎，配置时启用待结算扫描和独立确认。
        Returns:
            无。
        Raises:
            无。
        """
        self._store = PostgresJobStore(session_factory, settlement_only=True)
        self._system_engine = system_engine
        self._attempt_lock = Lock()
        self._active: tuple[TenantId, UUID, UUID, int] | None = None
        self._completion: JobCompletion | None = None

    def recover(self, scope: TenantScope) -> tuple[JobRecoveryResult, ...]:
        """用原仓储恢复专用结算队列中的过期 attempt。

        Args:
            scope: 当前租户。
        Returns:
            原 Job 恢复结果。
        Raises:
            RuntimeError: 原仓储无法恢复。
        """
        return self._store.recover(scope)

    def claim(self, scope: TenantScope, worker_id: str) -> JobClaim | None:
        """领取一个已确认且到期的结算 Job。

        Args:
            scope: 当前租户。
            worker_id: 当前 Worker。
        Returns:
            原 claim，或暂无可领取工作时的 None。
        Raises:
            RuntimeError: 原仓储无法领取。
        """
        if self._system_engine is not None:
            self._prepare_pending(scope, self._system_engine)
        claim = self._store.claim(scope, worker_id)
        with self._attempt_lock:
            self._active = None if claim is None else (
                claim.tenant_id, claim.job_id, claim.attempt_id, claim.lease.fence,
            )
            self._completion = None
        return claim

    def _prepare_pending(self, scope: TenantScope, system_engine: Engine) -> None:
        """参数为本租户与受限 SYSTEM 引擎。入队与确认分别提交，永久性失败向 Worker 传播。"""
        for pending in discover_pending_settlement_requests(self._store, scope):
            try:
                queued = enqueue_settlement_job(self._store, scope, pending.obligation_id, pending.request_identity_sha256)
            except JobRepositoryFailureError:
                # 应用提交响应不明时用完全相同的义务身份恢复原 Job。
                queued = enqueue_settlement_job(self._store, scope, pending.obligation_id, pending.request_identity_sha256)
            try:
                confirm_settlement_job(system_engine, pending, queued)
            except DBAPIError as error:
                if not isinstance(error.orig, (LockNotAvailable, SerializationFailure)):
                    raise
                # 保留已提交的应用 Job，下一轮扫描时按原身份重新确认。
                continue

    async def execute_claim(
        self, scope: TenantScope, claim: JobClaim, cancellation: JobCancellationSignalProtocol,
    ) -> JobCompletion:
        """执行经济事务，由 Worker 随后调用原 Job 完成入口。

        Args:
            scope: 当前租户。
            claim: 专用队列领取的原生句柄，仅传给存储层。
            cancellation: Worker 拥有的取消信号。
        Returns:
            从原 O15 推导的完成文档。
        Raises:
            asyncio.CancelledError: Worker 停止此 attempt。
            JobRepositoryFailureError: 数据库操作无法在当前 attempt 收敛。
            JobStateConflictError: 请求不属于本 Worker 当前 attempt。
        """
        with self._attempt_lock:
            self._assert_active(scope, claim.lease)
        loop = asyncio.get_running_loop()
        retry_until = loop.time() + _RETRY_WINDOW_SECONDS
        while not cancellation.is_cancel_requested():
            try:
                completion = await _settle_in_owned_thread(self._store, scope, claim)
            except DBAPIError as exc:
                if isinstance(exc.orig, ObjectNotInPrerequisiteState) and exc.orig.diag.message_primary in _STOP_MESSAGES:
                    # 等待原 heartbeat 发布 stop，由原 Job 状态机负责终结。
                    delay = retry_until - loop.time()
                elif isinstance(exc.orig, (LockNotAvailable, SerializationFailure)):
                    delay = min(_RETRY_DELAY_SECONDS, retry_until - loop.time())
                else:
                    raise JobRepositoryFailureError() from None
                if delay <= 0:
                    raise JobRepositoryFailureError() from None
                try:
                    await asyncio.wait_for(cancellation.wait_cancel_requested(), timeout=delay)
                except TimeoutError:
                    if loop.time() >= retry_until:
                        raise JobRepositoryFailureError() from None
            else:
                with self._attempt_lock:
                    self._assert_active(scope, claim.lease)
                    self._completion = completion
                return completion
        raise asyncio.CancelledError

    def _assert_active(self, scope: TenantScope, lease: JobLeaseHandle) -> None:
        """在调用方持有本地状态锁时检查 attempt 归属。

        Args:
            scope: 当前租户。
            lease: Worker 持有的句柄。
        Returns:
            无。
        Raises:
            JobStateConflictError: 租户或 attempt 身份不一致。
        """
        if lease.tenant_id != scope.tenant_id or self._active != (
            scope.tenant_id, lease.job_id, lease.attempt_id, lease.fence,
        ):
            raise JobStateConflictError()

    def heartbeat(self, scope: TenantScope, lease: JobLeaseHandle) -> JobHeartbeatResult:
        """通过原仓储续约当前结算 lease。

        Args:
            scope: 当前租户。
            lease: 当前有效句柄。
        Returns:
            原续约结果。
        Raises:
            JobCorrelationInvariantError: 结算 attempt 出现 Host correlation。
            RuntimeError: 原仓储拒绝续约。
        """
        with self._attempt_lock:
            self._assert_active(scope, lease)
        result = self._store.heartbeat(scope, lease)
        if result.action is JobHeartbeatAction.GOVERNANCE_REQUIRED:
            raise JobCorrelationInvariantError()
        return result

    def complete(self, scope: TenantScope, lease: JobLeaseHandle, completion: JobCompletion) -> JobAttemptReceipt:
        """完成 Job 并核对丢失 ACK 的原成功或取消回执。

        Args:
            scope: 当前租户。
            lease: Worker 持有的当前句柄。
            completion: 受保护 O15 返回的完成文档。
        Returns:
            原终态回执。
        Raises:
            RuntimeError: 仓储无法完成或恢复回执。
        """
        with self._attempt_lock:
            self._assert_active(scope, lease)
            if self._completion is None or self._completion != completion:
                raise JobStateConflictError()
        receipt = complete_settlement_job(self._store, scope, lease, completion)
        with self._attempt_lock:
            self._assert_active(scope, lease)
            self._completion = None
            self._active = None
        return receipt

    def fail(self, scope: TenantScope, lease: JobLeaseHandle, failure: JobFailure) -> JobRecoveryResult:
        """用原 Job 状态机处理显式失败。

        Args:
            scope: 当前租户。
            lease: Worker 持有的当前句柄。
            failure: 原 Worker 协议中的失败。
        Returns:
            原 Job 恢复结果。
        Raises:
            RuntimeError: 原仓储拒绝失败转换。
        """
        with self._attempt_lock:
            self._assert_active(scope, lease)
        result = self._store.fail(scope, lease, failure)
        with self._attempt_lock:
            self._assert_active(scope, lease)
            self._completion = None
            self._active = None
        return result

    def govern_agent_runs(
        self, scope: TenantScope, cursor: AgentRunGovernanceCursor | None, *, limit: int,
    ) -> AgentRunGovernancePage:
        """为独占结算队列返回空的 Host 治理页。

        Args:
            scope: 当前租户。
            cursor: Worker 传入的治理页游标。
            limit: Worker 页大小。
        Returns:
            空治理页。
        Raises:
            无。
        """
        return AgentRunGovernancePage((), None)
