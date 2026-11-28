"""真人 shadow 决策编排，只持三个窄协议，不持 engine/session 或 owner 能力。"""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from dayu.investment.domain.human_decision import HumanDecisionReceiptV1
from dayu.investment.domain.human_session import (
    HumanDecisionAction, HumanDecisionChallengeV1, HumanDecisionTargetV1, VerifiedHumanSessionV1,
    human_decision_challenge_sha256_v1,
)
from dayu.investment.storage.human_session_protocols import (
    HumanDecisionEvidenceV1, HumanDecisionRepositoryProtocol, HumanSessionVerifierRepositoryProtocol,
)
from dayu.services.human_session_authority import HumanSessionAuthorityProtocol

HUMAN_DECISION_SERVICE_NAME = "human_decisions"
_CHALLENGE_LIFETIME_SECONDS = 300
_MISMATCH = "HUMAN_DECISION_EVIDENCE_MISMATCH"


class HumanDecisionServiceError(RuntimeError):
    """决策未启用或验证事实不符，不携带原断言、subject 或凭据。"""


def _receipt(challenge: HumanDecisionChallengeV1, evidence: HumanDecisionEvidenceV1) -> HumanDecisionReceiptV1:
    """参数为原挑战与存储证据；返回不泄漏仓储类型的公开回执；动作或摘要不符抛 Service 异常。"""
    if evidence.action is not challenge.action or evidence.challenge_sha256 != human_decision_challenge_sha256_v1(challenge):
        raise HumanDecisionServiceError(_MISMATCH)
    return HumanDecisionReceiptV1(challenge, evidence.actor_id, evidence.session_id, evidence.authority_id,
                                  evidence.policy_version, evidence.authenticated_at, evidence.verified_at,
                                  evidence.expires_at, evidence.evidence_reference, evidence.recorded_at,
                                  evidence.session_revoked_at, evidence.mapping_revoked_at)


class HumanDecisionService:
    """验证并登记与记录两阶段分开，精确重试始终携带原已登记事实，不重新签发会话。"""

    def __init__(self, authority: HumanSessionAuthorityProtocol, verifier: HumanSessionVerifierRepositoryProtocol,
                 decisions: HumanDecisionRepositoryProtocol) -> None:
        """参数为 authority、独立 verifier 仓储和原 app 仓储；绑定协议无返回或预期异常。"""
        self._authority = authority
        self._verifier = verifier
        self._decisions = decisions
        self._closed = False

    def close(self) -> None:
        """参数无；仅关闭 Service 能力，不拥有或释放 engine/session；无返回或预期异常。"""
        self._closed = True

    def _require_open(self) -> None:
        """参数无；开放时无返回；生命周期已结束时抛 HUMAN_DECISION_CLOSED。"""
        if self._closed:
            raise HumanDecisionServiceError("HUMAN_DECISION_CLOSED")

    @property
    def platform_service_name(self) -> str:
        """参数无；返回稳定的公开注册名；无预期异常。"""
        return HUMAN_DECISION_SERVICE_NAME

    def challenge(self, target: HumanDecisionTargetV1, action: HumanDecisionAction) -> HumanDecisionChallengeV1:
        """参数为完整原目标和闭集动作；返回新五分钟挑战；非法输入抛 HumanSessionContractError。"""
        self._require_open()
        now = datetime.now(UTC)
        return HumanDecisionChallengeV1(target, action, uuid4(), now, now + timedelta(seconds=_CHALLENGE_LIFETIME_SECONDS))

    def verify(self, assertion: bytes, challenge: HumanDecisionChallengeV1) -> VerifiedHumanSessionV1:
        """参数为原断言与 exact challenge；验证及独立登记后返回同一事实；失败原样传播稳定异常。"""
        self._require_open()
        verified = self._authority.verify(assertion, challenge)
        verified.__post_init__()
        if verified.challenge != challenge:
            raise HumanDecisionServiceError(_MISMATCH)
        return self._verifier.register(verified)

    def record(self, verified: VerifiedHumanSessionV1, bearer: bytes) -> HumanDecisionReceiptV1:
        """参数为原已登记事实和应用凭据；原子记录并返回原回执；未确认、漂移或授权失败抛稳定异常。"""
        self._require_open()
        verified.__post_init__()
        evidence = self._decisions.record(verified, bearer)
        if (evidence.session_id, evidence.authority_id, evidence.policy_version, evidence.authenticated_at,
            evidence.verified_at, evidence.expires_at, evidence.evidence_reference) != (
            verified.session_id, verified.authority_id, verified.policy_version, verified.authenticated_at,
            verified.verified_at, verified.expires_at, verified.evidence_reference,
        ):
            raise HumanDecisionServiceError(_MISMATCH)
        return _receipt(verified.challenge, evidence)

    def read(self, challenge: HumanDecisionChallengeV1, bearer: bytes) -> HumanDecisionReceiptV1:
        """参数为原挑战和应用凭据；只读返回持久原动作与后续撤销；错绑或读取失败抛稳定异常。"""
        self._require_open()
        challenge.__post_init__()
        return _receipt(challenge, self._decisions.read(challenge, bearer))


class UnavailableHumanDecisionService:
    """默认禁用，所有动作和读取都显式失败；没有普通 bearer 或合成会话兜底。"""

    @property
    def platform_service_name(self) -> str:
        """参数无；返回稳定注册名；无预期异常。"""
        return HUMAN_DECISION_SERVICE_NAME

    def challenge(self, target: HumanDecisionTargetV1, action: HumanDecisionAction) -> HumanDecisionChallengeV1:
        """参数为原目标和动作；不返回，恒抛 HUMAN_DECISION_DISABLED。"""
        raise HumanDecisionServiceError("HUMAN_DECISION_DISABLED")

    def verify(self, assertion: bytes, challenge: HumanDecisionChallengeV1) -> VerifiedHumanSessionV1:
        """参数为原断言和挑战；不返回，恒抛 HUMAN_DECISION_DISABLED。"""
        raise HumanDecisionServiceError("HUMAN_DECISION_DISABLED")

    def record(self, verified: VerifiedHumanSessionV1, bearer: bytes) -> HumanDecisionReceiptV1:
        """参数为原事实和凭据；不返回，恒抛 HUMAN_DECISION_DISABLED。"""
        raise HumanDecisionServiceError("HUMAN_DECISION_DISABLED")

    def read(self, challenge: HumanDecisionChallengeV1, bearer: bytes) -> HumanDecisionReceiptV1:
        """参数为原挑战和凭据；不返回，恒抛 HUMAN_DECISION_DISABLED。"""
        raise HumanDecisionServiceError("HUMAN_DECISION_DISABLED")
