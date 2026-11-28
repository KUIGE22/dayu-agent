"""沿普通 JobService 运行已提交研究结果的隔离续接。"""

import asyncio
from json import loads
from uuid import UUID

from dayu.investment.domain.identifiers import TenantScope
from dayu.investment.domain.jobs import (
    SHADOW_RESEARCH_CONTINUATION_DESCRIPTOR,
    CanonicalJobDocument,
    JobCancellationSignalProtocol,
    JobCompletion,
    JobEnqueueRequest,
    JobExecutionRequest,
    JobFailure,
    JobRepositoryFailureError,
    JsonValue,
    SafeJobErrorCode,
    build_canonical_document,
)
from dayu.investment.storage.postgres_research_assessments import (
    CommittedResearchAssessment,
    PendingResearchContinuation,
    PostgresResearchAssessments,
    RejectedResearchBinding,
    ResearchAssessmentReadError,
    ResearchAssessmentWriteError,
)

_DESCRIPTOR = SHADOW_RESEARCH_CONTINUATION_DESCRIPTOR


def research_continuation_payload(source_job_id: UUID) -> CanonicalJobDocument:
    """构造仅包含原研究 Job UUID 的规范载荷。UUID 非法时抛 ValueError。"""
    if type(source_job_id) is not UUID or source_job_id.int == 0:
        raise ValueError("SHADOW_RESEARCH_CONTINUATION_SOURCE_INVALID")
    return build_canonical_document(
        {"source_job_id": str(source_job_id)},
        schema_name=_DESCRIPTOR.payload_schema_name, schema_version=_DESCRIPTOR.payload_schema_version,
    )


def _continuation_request(source: PendingResearchContinuation) -> JobEnqueueRequest:
    """从持久时间和原 Job UUID 重建唯一入队请求。身份非法时抛 ValueError。"""
    return JobEnqueueRequest(
        _DESCRIPTOR, f"shadow-research-continuation:{source.source_job_id}",
        research_continuation_payload(source.source_job_id), source.available_at, source.deadline_at,
    )


class ShadowResearchContinuationSource:
    """从隔离 O01 来源生成有界 Job 派发批次。"""

    def __init__(self, repository: PostgresResearchAssessments) -> None:
        """保存受限仓储，构造过程无数据库调用。"""
        self._repository = repository

    def pending_requests(self, scope: TenantScope) -> tuple[JobEnqueueRequest, ...]:
        """读取已提交且尚未排队的源 Job。来源错误收窄为 JobRepositoryFailureError。"""
        try:
            return tuple(_continuation_request(source) for source in self._repository.pending_continuations(scope))
        except ResearchAssessmentReadError:
            raise JobRepositoryFailureError() from None


def _source_job(request: JobExecutionRequest) -> UUID:
    """读取并重建规范载荷。非闭合集、错误 schema 或 UUID 失配时抛 ValueError。"""
    body: JsonValue = loads(request.payload.canonical_bytes)
    if not isinstance(body, dict) or set(body) != {"source_job_id"} or not isinstance(raw := body["source_job_id"], str):
        raise ValueError("SHADOW_RESEARCH_CONTINUATION_SOURCE_INVALID")
    source = UUID(raw)
    if source == request.job_id or research_continuation_payload(source) != request.payload:
        raise ValueError("SHADOW_RESEARCH_CONTINUATION_SOURCE_INVALID")
    return source


def _completion(source_job_id: UUID, processed: CommittedResearchAssessment) -> JobCompletion:
    """用持久来源、结果和绑定身份生成 Job 完成文档。规范编码失败时抛异常。"""
    binding = processed.binding
    return JobCompletion(build_canonical_document({
        "source_job_id": str(source_job_id),
        "result_id": str(processed.result.result_id), "result_version": processed.result.result_version,
        "result_sha256": processed.result.result_sha256,
        "binding_id": str(binding.binding_id), "binding_sha256": binding.binding_sha256,
        "assessment_execution_evidence_id": str(binding.assessment_execution_evidence_id),
        "evidence_sha256": binding.evidence_sha256,
        "rejection_code": binding.failure_code.value if isinstance(binding, RejectedResearchBinding) else None,
    }, schema_name="investment.shadow.research-continuation-result", schema_version=1))


class ShadowResearchContinuationHandler:
    """由受限 SYSTEM 仓储执行受领并已持久化的隔离研究续接。"""

    def __init__(self, repository: PostgresResearchAssessments) -> None:
        """保存隔离仓储，构造阶段无 I/O。"""
        self._repository = repository

    @property
    def job_type(self) -> str:
        """返回固定续接 Job 类型。"""
        return _DESCRIPTOR.job_type

    async def execute(
        self, scope: TenantScope, request: JobExecutionRequest, cancellation: JobCancellationSignalProtocol,
    ) -> JobCompletion | JobFailure:
        """处理原 C1 已提交的续接领取，返回原生身份回执或安全失败。

        Worker 取消时等待当前数据库调用结束，再传播 asyncio.CancelledError。
        """
        if request.descriptor != _DESCRIPTOR or request.tenant_id != scope.tenant_id:
            return JobFailure(SafeJobErrorCode.HANDLER_REJECTED, retryable=False)
        try:
            source = _source_job(request)
        except ValueError:
            return JobFailure(SafeJobErrorCode.HANDLER_REJECTED, retryable=False)
        if cancellation.is_cancel_requested():
            return JobFailure(SafeJobErrorCode.SOURCE_INTERRUPTED, retryable=True)
        task = asyncio.create_task(asyncio.to_thread(
            self._repository.process_committed_job, scope, source, continuation_claim=request,
        ))
        first_cancel: asyncio.CancelledError | None = None
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError as error:
                first_cancel = first_cancel or error
            except (ResearchAssessmentReadError, ResearchAssessmentWriteError):
                break
        if first_cancel is not None:
            if not task.cancelled():
                task.exception()
            raise first_cancel
        try:
            return _completion(source, task.result())
        except (ResearchAssessmentReadError, ResearchAssessmentWriteError):
            return JobFailure(SafeJobErrorCode.REPOSITORY_FAILURE, retryable=True)
