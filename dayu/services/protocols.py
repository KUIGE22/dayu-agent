"""服务层协议定义。

``PlatformServiceProtocol`` 与 ``PlatformCompositionProviderProtocol``
是投资平台组合契约，真源定义在纯层 ``dayu.investment.composition``；
本模块只做稳定 re-export，避免 ``dayu.startup.platform`` 冷启动导入时
触发服务层包初始化。
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import AsyncIterator, Protocol, runtime_checkable

from dayu.contracts.events import PublishedRunEventProtocol
from dayu.fins.domain.document_models import FilingSummary
from dayu.fins.domain.evidence_locator import (
    CitationProjection,
    EvidenceLocatorProjection,
    EvidenceLocatorRequest,
)
from dayu.fins.domain.source_sync import FinsWorkerSyncRequest, FinsWorkerSyncResult
from dayu.host.protocols import ConversationSessionTurnExcerpt
from dayu.investment.composition import (
    PlatformCompositionProviderProtocol,
    PlatformIdentityServiceProtocol,
    PlatformHumanDecisionServiceProtocol,
    PlatformOwnedLifecycleProtocol,
    PlatformServiceProtocol,
    PlatformSourceSyncServiceProtocol,
)
from dayu.investment.domain.candidate_intake import CandidateIntakeContext, CandidateIntakeReceipt
from dayu.investment.domain.identifiers import TenantScope
from dayu.investment.domain.jobs import JobCancellationSignalProtocol
from dayu.services.contracts import (
    ChatPendingTurnView,
    ChatResumeRequest,
    ChatTurnRequest,
    ChatTurnSubmission,
    FinsSubmission,
    FinsSubmitRequest,
    HostCleanupResult,
    HostStatusView,
    PromptRequest,
    PromptSubmission,
    ReplyDeliveryFailureRequest,
    ReplyDeliverySubmitRequest,
    ReplyDeliveryView,
    RunAdminView,
    SessionAdminView,
    SessionTurnExcerptView,
    WritePreflightResult,
    WriteRequest,
)


@runtime_checkable
class BaseServiceProtocol(Protocol):
    """服务基础协议。"""


@runtime_checkable
class ChatServiceProtocol(BaseServiceProtocol, Protocol):
    """聊天服务协议。"""

    async def submit_turn(self, request: ChatTurnRequest) -> ChatTurnSubmission:
        """提交聊天单轮请求并返回会话句柄。

        Args:
            request: 聊天单轮请求。

        Returns:
            包含 `session_id` 与事件流句柄的提交结果。
        """
        ...

    async def resume_pending_turn(self, request: ChatResumeRequest) -> ChatTurnSubmission:
        """恢复指定 pending conversation turn 并返回事件流句柄。"""
        ...

    def list_resumable_pending_turns(
        self,
        *,
        session_id: str | None = None,
        scene_name: str | None = None,
    ) -> list[ChatPendingTurnView]:
        """列出可恢复的 pending conversation turn。"""
        ...

    def cleanup_stale_pending_turns(
        self,
        *,
        session_id: str | None = None,
    ) -> list[str]:
        """清理关联 run 已终态、且按调和规则应删除的 pending turn。

        Args:
            session_id: 若提供，仅扫描该 session 下的 pending turn；
                为 ``None`` 时全量扫描。

        Returns:
            被清理的 pending_turn_id 列表。

        Raises:
            无。
        """
        ...

    def list_conversation_session_turn_excerpts(
        self,
        session_id: str,
        *,
        limit: int,
    ) -> list[ConversationSessionTurnExcerpt]:
        """读取指定 session 的最近 conversation 单轮摘录。

        Args:
            session_id: 目标 session ID。
            limit: 最多返回的 turn 数量。

        Returns:
            最近单轮摘录列表，按时间从旧到新排列；archive 缺失或 history
            为空则返回空列表。

        Raises:
            无。
        """
        ...

    def clear_session_history(self, session_id: str) -> None:
        """清空指定 session 的对话历史与五真源。

        Args:
            session_id: 目标 session ID。

        Raises:
            KeyError: session 不存在。
            ConversationClearRejectedError: 预检命中拒绝条件。
            ConversationClearStaleError: archive 乐观锁冲突。
            ConversationClearPartiallyAppliedError: 部分生效。
        """
        ...


@runtime_checkable
class PromptServiceProtocol(BaseServiceProtocol, Protocol):
    """单轮 Prompt 服务协议。"""

    async def submit(self, request: PromptRequest) -> PromptSubmission:
        """提交单轮 Prompt 请求并返回会话句柄。

        Args:
            request: Prompt 请求。

        Returns:
            包含 `session_id` 与事件流句柄的提交结果。
        """
        ...


@runtime_checkable
class WriteServiceProtocol(BaseServiceProtocol, Protocol):
    """写作服务协议。"""

    def preflight(self, request: WriteRequest) -> WritePreflightResult:
        """在创建 Host session 前校验本次写作所需模型。"""
        ...

    def run(self, request: WriteRequest) -> int:
        """执行写作流程。"""
        ...

    @staticmethod
    def print_report(
        output_dir: str | Path,
        *,
        model_catalog: Mapping[str, Mapping[str, object]] | None = None,
        routing_history_root: str | Path | None = None,
        routing_proposal_input: str | Path | None = None,
        routing_proposal_output: str | Path | None = None,
        overwrite_routing_proposal: bool = False,
        routing_preflight_approval_request: str | Path | None = None,
        routing_preflight_approval_output: str | Path | None = None,
        challenger_promotion_proposal_input: str | Path | None = None,
        challenger_promotion_proposal_output: str | Path | None = None,
        challenger_config_change_request_input: str | Path | None = None,
        challenger_config_change_request_output: str | Path | None = None,
        challenger_config_change_approval_request: str | Path | None = None,
        challenger_config_change_approval_output: str | Path | None = None,
        challenger_config_change_approval_input: str | Path | None = None,
    ) -> int:
        """打印写作报告。"""
        ...


@runtime_checkable
class FinsServiceProtocol(BaseServiceProtocol, Protocol):
    """财报服务协议。"""

    def submit(self, request: FinsSubmitRequest) -> FinsSubmission:
        """提交财报命令并返回执行句柄。

        Args:
            request: 财报服务提交请求。

        Returns:
            包含 `session_id` 与执行句柄的提交结果。
        """
        ...

    async def sync_worker_source(
        self,
        request: FinsWorkerSyncRequest,
        cancellation: JobCancellationSignalProtocol,
    ) -> FinsWorkerSyncResult:
        """Synchronize one worker source request through the typed runtime seam."""

        ...

    def list_filings(self, ticker: str) -> list[FilingSummary]:
        """查询指定股票的已下载财报列表。

        Args:
            ticker: 股票代码。

        Returns:
            财报源文件摘要列表。
        """

        ...

    def resolve_evidence_locator(self, request: EvidenceLocatorRequest) -> EvidenceLocatorProjection:
        """解析并验证证据定位器请求。

        Args:
            request: 证据定位器请求。

        Returns:
            与当前 owner 状态一致的证据定位器投影。

        Raises:
            EvidenceLocatorError: identity/content 校验或读取中状态漂移不满足时抛出。
        """

        ...

    def validate_evidence_locator(self, locator: EvidenceLocatorProjection) -> None:
        """重算并逐字段验证持久化的证据定位器投影。

        Args:
            locator: 待验证的证据定位器投影。

        Returns:
            无。

        Raises:
            EvidenceLocatorError: 投影与当前 owner 状态不一致时抛出。
        """

        ...

    def read_citation_projection(self, locator: EvidenceLocatorProjection) -> CitationProjection:
        """验证定位器并读取 canonical citation 结果。

        Args:
            locator: 已验证的证据定位器投影。

        Returns:
            只读 citation 结果。

        Raises:
            EvidenceLocatorError: 投影验证失败或读取中状态漂移时抛出。
        """

        ...


@runtime_checkable
class InvestmentResearchServiceProtocol(BaseServiceProtocol, Protocol):
    """只接入候选，不批准或晋升权威 Fact/Claim 的 Service 契约。"""

    def ingest_candidate(
        self, scope: TenantScope, context: CandidateIntakeContext, raw_output: bytes,
    ) -> CandidateIntakeReceipt:
        """严格解析、Fins readback 后原子保存一次 intake 首结果。

        Args:
            scope: 可信租户。
            context: caller 提供的 immutable 身份。
            raw_output: 原始 Agent bytes。
        Returns:
            原 immutable receipt；历史重试不表示当前 source 仍有效。
        Raises:
            ResearchContextError: caller context 非法。
            ResearchDependencyError: Fins/identity 不可用，零写入。
            EvidenceRepositoryError: 原子事务或 operation 冲突。
        """
        ...


@runtime_checkable
class HostAdminServiceProtocol(BaseServiceProtocol, Protocol):
    """宿主管理服务协议。"""

    def create_session(self, *, source: str = "web", scene_name: str | None = None) -> SessionAdminView:
        """创建宿主会话。"""
        ...

    def list_sessions(
        self,
        *,
        state: str | None = None,
        source: str | None = None,
        scene: str | None = None,
    ) -> list[SessionAdminView]:
        """列出宿主会话摘要视图。"""
        ...

    def list_session_recent_turns(
        self,
        session_id: str,
        *,
        limit: int = 1,
    ) -> list[SessionTurnExcerptView]:
        """列出指定会话最近对话轮次。"""
        ...

    def get_session(self, session_id: str) -> SessionAdminView | None:
        """获取单个宿主会话。"""
        ...

    def close_session(self, session_id: str) -> tuple[SessionAdminView, list[str]]:
        """关闭宿主会话并取消其下活跃运行。"""
        ...

    def list_runs(
        self,
        *,
        session_id: str | None = None,
        state: str | None = None,
        service_type: str | None = None,
        active_only: bool = False,
    ) -> list[RunAdminView]:
        """列出宿主运行记录。"""
        ...

    def get_run(self, run_id: str) -> RunAdminView | None:
        """获取单个运行记录。"""
        ...

    def cancel_run(self, run_id: str) -> RunAdminView:
        """取消指定运行。"""
        ...

    def cancel_session_runs(self, session_id: str) -> list[str]:
        """取消指定会话下的所有活跃运行。"""
        ...

    def cleanup(self) -> HostCleanupResult:
        """执行宿主清理。"""
        ...

    def get_status(self) -> HostStatusView:
        """获取宿主状态快照。"""
        ...

    def subscribe_run_events(self, run_id: str) -> AsyncIterator[PublishedRunEventProtocol]:
        """订阅单个运行的事件流。"""
        ...

    def subscribe_session_events(self, session_id: str) -> AsyncIterator[PublishedRunEventProtocol]:
        """订阅单个会话下所有运行的事件流。"""
        ...


@runtime_checkable
class ReplyDeliveryServiceProtocol(BaseServiceProtocol, Protocol):
    """渠道层使用的 reply delivery 服务协议。"""

    def submit_reply_for_delivery(self, request: ReplyDeliverySubmitRequest) -> ReplyDeliveryView:
        """显式提交待交付回复。"""
        ...

    def get_delivery(self, delivery_id: str) -> ReplyDeliveryView | None:
        """按 ID 查询交付记录。"""
        ...

    def list_deliveries(
        self,
        *,
        session_id: str | None = None,
        scene_name: str | None = None,
        state: str | None = None,
    ) -> list[ReplyDeliveryView]:
        """列出交付记录。"""
        ...

    def claim_delivery(self, delivery_id: str) -> ReplyDeliveryView:
        """把交付记录推进到发送中状态。"""
        ...

    def mark_delivery_delivered(self, delivery_id: str, *, lease_id: str) -> ReplyDeliveryView:
        """标记交付完成。"""
        ...

    def mark_delivery_failed(self, request: ReplyDeliveryFailureRequest) -> ReplyDeliveryView:
        """标记交付失败。"""
        ...


__all__ = [
    "BaseServiceProtocol",
    "ChatServiceProtocol",
    "FinsServiceProtocol",
    "HostAdminServiceProtocol",
    "PlatformCompositionProviderProtocol",
    "PlatformIdentityServiceProtocol",
    "PlatformHumanDecisionServiceProtocol",
    "PlatformOwnedLifecycleProtocol",
    "PlatformServiceProtocol",
    "PlatformSourceSyncServiceProtocol",
    "PromptServiceProtocol",
    "ReplyDeliveryServiceProtocol",
    "WriteServiceProtocol",
]
