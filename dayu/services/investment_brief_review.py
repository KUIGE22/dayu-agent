"""核验合成身份提供者的签名声明，并编排原 Q60 应用确认。"""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from hashlib import sha256
from hmac import compare_digest, digest
from json import loads
from re import fullmatch
from uuid import UUID

from dayu.investment.domain.evidence import JsonValue, canonical_json_document
from dayu.investment.storage.postgres_published_briefs import (
    BriefDecisionAction,
    PostgresPublishedBriefs,
    PostgresSyntheticBriefSessionIssuer,
    PublishedBrief,
    PublishedBriefAcknowledgement,
    PublishedBriefError,
    SyntheticBriefSession,
)

_SIGNATURE_DOMAIN = b"dayu.synthetic-brief-provider.v1\0"
_AUDIENCE = "dayu-shadow-brief"
_MAX_CLAIM_BYTES = 4096
_FIELDS = frozenset({
    "issuer", "audience", "subject_sha256", "tenant", "session", "operation",
    "brief", "brief_version", "brief_sha256", "action", "issued_at", "expires_at",
})
_DENIED = "SYNTHETIC_BRIEF_PROVIDER_DENIED"


@dataclass(frozen=True, slots=True)
class SyntheticBriefProviderTrust:
    """隔离服务配置固定合成发行者、已审批映射及纯合成验证密钥。"""

    issuer: UUID
    approval: UUID
    key: bytes = field(repr=False)

    def __post_init__(self) -> None:
        """拒绝空发行或审批标识和不足 256 位的合成密钥。"""
        if (
            not isinstance(self.issuer, UUID) or self.issuer.int == 0
            or not isinstance(self.approval, UUID) or self.approval.int == 0
            or type(self.key) is not bytes or len(self.key) < 32
        ):
            raise PublishedBriefError(_DENIED)


def _verify_claim(
    trust: SyntheticBriefProviderTrust, raw: bytes, signature: bytes,
    target: PublishedBrief, operation: UUID, *, decision: BriefDecisionAction | None = None,
) -> SyntheticBriefSession:
    """先验签，再按固定模式对照同一租户、Q60 与操作键。

    Args:
        trust: 仅服务端持有的合成发行者配置。
        raw: 签名覆盖的原始规范 JSON 声明。
        signature: 分离的 32 字节 HMAC-SHA256。
        target: 应用从原读取入口获取的 Q60。
        operation: 由用户确认的精确操作键。
        decision: 需要签名绑定的影子动作。空值表示普通确认。
    Returns:
        包含证据摘要的签发数据。
    Raises:
        PublishedBriefError: 签名、时间、目标或来源失配。
    """
    if (type(raw) is not bytes or not 1 <= len(raw) <= _MAX_CLAIM_BYTES
            or type(signature) is not bytes or len(signature) != 32):
        raise PublishedBriefError(_DENIED)
    signed = _SIGNATURE_DOMAIN + raw
    if not compare_digest(digest(trust.key, signed, "sha256"), signature):
        raise PublishedBriefError(_DENIED)
    try:
        if canonical_json_document(raw, max_bytes=_MAX_CLAIM_BYTES) != raw:
            raise ValueError
        claim: JsonValue = loads(raw)
        if not isinstance(claim, dict) or claim.keys() != _FIELDS:
            raise ValueError
        if (
            claim["issuer"] != str(trust.issuer) or claim["audience"] != _AUDIENCE
            or claim["tenant"] != str(target.tenant_id) or claim["operation"] != str(operation)
            or claim["brief"] != str(target.brief_key.id) or type(claim["brief_version"]) is not int
            or claim["brief_version"] != target.brief_key.version or claim["brief_sha256"] != target.brief_key.sha256
            or claim["action"] != ("ACKNOWLEDGE" if decision is None else decision.value)
            or not isinstance(subject := claim["subject_sha256"], str) or fullmatch("[0-9a-f]{64}", subject) is None
            or not isinstance(raw_session := claim["session"], str)
            or type(issued_seconds := claim["issued_at"]) is not int
            or type(expiry_seconds := claim["expires_at"]) is not int
        ):
            raise ValueError
        session_id = UUID(raw_session)
        issued = datetime.fromtimestamp(issued_seconds, UTC)
        expires = datetime.fromtimestamp(expiry_seconds, UTC)
        if session_id.int == 0 or str(session_id) != raw_session or not issued <= datetime.now(UTC) < expires:
            raise ValueError
    except (ValueError, OverflowError, OSError, RecursionError):
        raise PublishedBriefError(_DENIED) from None
    return SyntheticBriefSession(
        target.tenant_id, trust.approval, trust.issuer, _AUDIENCE, subject, session_id, operation,
        target.brief_key, expires, sha256(signed + signature).hexdigest(), decision,
    )


class SyntheticBriefReviewService:
    """显式注入合成验证配置、发行方连接及应用确认连接。"""

    def __init__(
        self, trust: SyntheticBriefProviderTrust, issuer: PostgresSyntheticBriefSessionIssuer,
        briefs: PostgresPublishedBriefs,
    ) -> None:
        """绑定独立发行和应用仓储。

        Args:
            trust: 服务端固定的合成信任配置。
            issuer: 具备合成签发权限的仓储。
            briefs: 原应用角色简报仓储。
        Returns:
            无。
        Raises:
            无。
        """
        self._trust = trust
        self._issuer = issuer
        self._briefs = briefs

    def acknowledge(
        self, target: PublishedBrief, operation: UUID, bearer: bytes, claim: bytes, signature: bytes,
    ) -> PublishedBriefAcknowledgement:
        """核对签名并在原应用身份授权下提交会话确认。

        Args:
            target: 同一租户已读回的 Q60。
            operation: 绑定到声明的操作键。
            bearer: 原应用凭据。
            claim: 已签名的规范 JSON 声明。
            signature: 提供方分离签名。
        Returns:
            原持久 Q60 确认回执。
        Raises:
            PublishedBriefError: 声明或任一持久写入失败。
        """
        proof = _verify_claim(self._trust, claim, signature, target, operation)
        self._issuer.issue(proof)
        return self._briefs.acknowledge_session(target, operation, bearer, proof.session_id)

    def record_decision(
        self, target: PublishedBrief, operation: UUID, bearer: bytes, decision: BriefDecisionAction,
        claim: bytes, signature: bytes,
    ) -> PublishedBriefAcknowledgement:
        """验签后记录人类选择的影子动作。

        Args:
            target: 已读回的同一 Q60。
            operation: 声明绑定的语义操作键。
            bearer: 原应用凭据。
            decision: 需要与签名声明一致的影子动作。
            claim: 合成提供方的规范 JSON 声明。
            signature: 合成提供方分离签名。
        Returns:
            与影子动作一起提交的原确认回执。
        Raises:
            PublishedBriefError: 签名、动作、授权或持久提交失配。
        """
        if not isinstance(decision, BriefDecisionAction):
            raise PublishedBriefError(_DENIED)
        proof = _verify_claim(self._trust, claim, signature, target, operation, decision=decision)
        self._issuer.issue(proof)
        return self._briefs.record_decision(target, operation, bearer, proof.session_id, decision)
