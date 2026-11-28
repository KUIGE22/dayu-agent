"""真人映射、独立验证会话与原应用授权决策的持久边界。"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol
from uuid import UUID

from dayu.investment.domain.human_session import HumanDecisionAction, HumanDecisionChallengeV1, VerifiedHumanSessionV1


class HumanSessionRepositoryError(RuntimeError):
    """持久权威拒绝或提交无法确认，消息不含 token、subject 或 DSN。"""


@dataclass(frozen=True, slots=True)
class HumanSubjectMappingV1:
    """唯一 owner 预置的真实主体绑定；不持有原 subject。"""

    tenant_id: UUID
    mapping_id: UUID
    authority_id: UUID
    subject_binding: bytes = field(repr=False)
    actor_id: UUID
    audit_sha256: bytes = field(repr=False)


@dataclass(frozen=True, slots=True)
class HumanDecisionEvidenceV1:
    """不可变人工动作及当时认证策略、原证据引用和后续撤销时间。"""

    actor_id: UUID
    session_id: UUID
    action: HumanDecisionAction
    recorded_at: datetime
    authority_id: UUID
    policy_version: int
    authenticated_at: datetime
    verified_at: datetime
    expires_at: datetime
    evidence_reference: bytes = field(repr=False)
    challenge_sha256: bytes = field(repr=False)
    session_revoked_at: datetime | None
    mapping_revoked_at: datetime | None


class HumanSubjectMappingRepositoryProtocol(Protocol):
    """仅 owner 可提供的预置及撤销流程。"""

    def provision(self, mapping: HumanSubjectMappingV1) -> None:
        """预置唯一映射，精确重放不生成新身份。

        Args:
            mapping: owner 已审核的唯一绑定和审计摘要。
        Returns:
            无。
        Raises:
            HumanSessionRepositoryError: 权限、唯一性、审核或提交确认失败。
        """
        ...

    def revoke(self, tenant_id: UUID, mapping_id: UUID, audit_sha256: bytes) -> None:
        """追加映射撤销，不覆盖或改绑历史。

        Args:
            tenant_id: 原租户。
            mapping_id: 原映射。
            audit_sha256: owner 撤销审核摘要。
        Returns:
            无。
        Raises:
            HumanSessionRepositoryError: 撤销无法确认或原映射不符。
        """
        ...


class HumanSessionVerifierRepositoryProtocol(Protocol):
    """独立 verifier 登录可登记的已验证事实。"""

    def register(self, verified: VerifiedHumanSessionV1) -> VerifiedHumanSessionV1:
        """登记 verifier 已核验的原挑战和会话。

        Args:
            verified: 不含原 token/subject 的已验证事实。
        Returns:
            已持久化的原事实；重验同一断言返回原 verified_at，不延长有效期。
        Raises:
            HumanSessionRepositoryError: 映射、挑战、时效或登录不合法。
        """
        ...

    def revoke(self, tenant_id: UUID, session_id: UUID, audit_sha256: bytes) -> None:
        """串行追加指定会话的撤销。

        Args:
            tenant_id: 原租户。
            session_id: 原会话。
            audit_sha256: 撤销审计摘要。
        Returns:
            无。
        Raises:
            HumanSessionRepositoryError: 原会话失配或提交无法确认。
        """
        ...


class HumanDecisionRepositoryProtocol(Protocol):
    """保留原应用 bearer/RBAC 的原子 Q60 决策边界。"""

    def record(self, verified: VerifiedHumanSessionV1, bearer: bytes) -> HumanDecisionEvidenceV1:
        """将已登记会话与原应用授权、原 Q60 确认和动作一并提交。

        Args:
            verified: 独立 verifier 登记过的原会话和 exact challenge。
            bearer: 原应用认证凭据，只存在调用栈中。
        Returns:
            同一 operation 的已提交原动作证据。
        Raises:
            HumanSessionRepositoryError: 原授权、映射、撤销、目标或重试内容不符。
        """
        ...

    def read(self, challenge: HumanDecisionChallengeV1, bearer: bytes) -> HumanDecisionEvidenceV1:
        """只读核验原操作，后续撤销不删除历史证据。

        Args:
            challenge: 原精确目标、动作和挑战。
            bearer: 仍有效的同一应用主体认证。
        Returns:
            原动作及会话、映射撤销时间。
        Raises:
            HumanSessionRepositoryError: 无原动作、主体不同或历史绑定不符。
        """
        ...
