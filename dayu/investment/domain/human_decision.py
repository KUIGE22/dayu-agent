"""人工 shadow 动作的公开回执投影，不暴露数据库或验证凭据。"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from uuid import UUID

from dayu.investment.domain.human_session import HumanDecisionChallengeV1

_DIGEST_BYTES = 32


@dataclass(frozen=True, slots=True)
class HumanDecisionReceiptV1:
    """原动作、完整挑战和可追溯认证/撤销证据；构造本身不赋予任何授权。"""

    challenge: HumanDecisionChallengeV1
    actor_id: UUID
    session_id: UUID
    authority_id: UUID
    policy_version: int
    authenticated_at: datetime
    verified_at: datetime
    expires_at: datetime
    evidence_reference: bytes = field(repr=False)
    recorded_at: datetime
    session_revoked_at: datetime | None
    mapping_revoked_at: datetime | None

    def __post_init__(self) -> None:
        """参数为回执字段；验证完整挑战、类型与已提交时间闭包，无返回；失配抛 ValueError。"""
        if type(self.challenge) is not HumanDecisionChallengeV1:
            raise ValueError("HUMAN_DECISION_RECEIPT_INVALID")
        self.challenge.__post_init__()
        if (any(type(value) is not UUID or value.int == 0 for value in (self.actor_id, self.session_id, self.authority_id))
                or type(self.policy_version) is not int or self.policy_version < 1
                or type(self.evidence_reference) is not bytes or len(self.evidence_reference) != _DIGEST_BYTES):
            raise ValueError("HUMAN_DECISION_RECEIPT_INVALID")
        for value in (self.authenticated_at, self.verified_at, self.expires_at, self.recorded_at,
                      self.session_revoked_at, self.mapping_revoked_at):
            if value is not None and (type(value) is not datetime or value.utcoffset() != timedelta(0)):
                raise ValueError("HUMAN_DECISION_RECEIPT_INVALID")
        if not (self.authenticated_at <= self.verified_at <= self.recorded_at < self.expires_at
                and self.challenge.issued_at <= self.recorded_at < self.challenge.expires_at):
            raise ValueError("HUMAN_DECISION_RECEIPT_INVALID")
