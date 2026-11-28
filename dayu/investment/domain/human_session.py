"""可信真人会话的 provider-neutral 纯值契约。

本模块只表达 exact shadow 决策目标、挑战和已经由外部 authority 验证的
会话事实。它不验证 token、不读取配置、不访问数据库，也不把公开可构造的
``Principal`` 当作认证证明。
"""

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from hashlib import sha256
import json
from re import fullmatch
from uuid import UUID

_SHA256_PATTERN = "[0-9a-f]{64}"
_BINDING_BYTES = 32
_EVIDENCE_REFERENCE_BYTES = 32


class HumanSessionContractError(ValueError):
    """真人会话纯值违反严格契约。"""


class HumanDecisionAction(str, Enum):
    """人工对既有 shadow 推荐可记录的闭集动作。"""

    ACCEPT_SHADOW_RECOMMENDATION = "ACCEPT_SHADOW_RECOMMENDATION"
    REJECT = "REJECT"
    DEFER = "DEFER"


def _require_uuid(value: UUID, field_name: str) -> None:
    """要求值是非零精确 UUID。

    Args:
        value: 待校验值。
        field_name: 稳定错误消息中的字段名。

    Returns:
        无。

    Raises:
        HumanSessionContractError: 值不是精确 UUID 或为零 UUID。
    """

    if type(value) is not UUID or value.int == 0:
        raise HumanSessionContractError(f"{field_name} 必须是非零 UUID")


def _require_positive_int(value: int, field_name: str) -> None:
    """要求值是非布尔正整数。

    Args:
        value: 待校验值。
        field_name: 稳定错误消息中的字段名。

    Returns:
        无。

    Raises:
        HumanSessionContractError: 值不是精确正整数。
    """

    if type(value) is not int or value < 1:
        raise HumanSessionContractError(f"{field_name} 必须是正整数")


def _require_sha256(value: str, field_name: str) -> None:
    """要求值是小写十六进制 SHA-256 文本。

    Args:
        value: 待校验值。
        field_name: 稳定错误消息中的字段名。

    Returns:
        无。

    Raises:
        HumanSessionContractError: 值不是规范 SHA-256 文本。
    """

    if type(value) is not str or fullmatch(_SHA256_PATTERN, value) is None:
        raise HumanSessionContractError(f"{field_name} 必须是小写 SHA-256")


def _require_utc(value: datetime, field_name: str) -> None:
    """要求值是时区明确且 UTC 偏移为零的精确 datetime。

    Args:
        value: 待校验值。
        field_name: 稳定错误消息中的字段名。

    Returns:
        无。

    Raises:
        HumanSessionContractError: 值不是明确 UTC 时间。
    """

    if type(value) is not datetime or value.tzinfo is None or value.utcoffset() != timedelta(0):
        raise HumanSessionContractError(f"{field_name} 必须是明确 UTC 时间")


def _require_secret_free_bytes(value: bytes, expected_length: int, field_name: str) -> None:
    """要求不透明摘要为固定长度精确 bytes。

    Args:
        value: 待校验摘要。
        expected_length: 唯一允许的字节数。
        field_name: 稳定错误消息中的字段名。

    Returns:
        无。

    Raises:
        HumanSessionContractError: 值类型或长度不符合契约。
    """

    if type(value) is not bytes or len(value) != expected_length:
        raise HumanSessionContractError(f"{field_name} 长度无效")


@dataclass(frozen=True, slots=True)
class HumanDecisionTargetV1:
    """绑定同租户完整 Q68/Q60 与语义操作键的 shadow 目标。"""

    tenant_id: UUID
    brief_input_id: UUID
    brief_input_version: int
    brief_input_sha256: str
    brief_id: UUID
    brief_version: int
    brief_sha256: str
    operation_id: UUID

    def __post_init__(self) -> None:
        """逐字段拒绝空标识、布尔版本和非规范摘要。

        Args:
            无。

        Returns:
            无。

        Raises:
            HumanSessionContractError: 任一目标字段违反严格契约。
        """

        _require_uuid(self.tenant_id, "tenant_id")
        _require_uuid(self.brief_input_id, "brief_input_id")
        _require_positive_int(self.brief_input_version, "brief_input_version")
        _require_sha256(self.brief_input_sha256, "brief_input_sha256")
        _require_uuid(self.brief_id, "brief_id")
        _require_positive_int(self.brief_version, "brief_version")
        _require_sha256(self.brief_sha256, "brief_sha256")
        _require_uuid(self.operation_id, "operation_id")


@dataclass(frozen=True, slots=True)
class HumanDecisionChallengeV1:
    """由 Service 为一个 exact shadow 动作生成的短期挑战。"""

    target: HumanDecisionTargetV1
    action: HumanDecisionAction
    challenge_id: UUID
    issued_at: datetime
    expires_at: datetime

    def __post_init__(self) -> None:
        """验证 exact 目标、闭集动作、挑战标识和 UTC 时间顺序。

        Args:
            无。

        Returns:
            无。

        Raises:
            HumanSessionContractError: 字段类型、标识或时间顺序无效。
        """

        if type(self.target) is not HumanDecisionTargetV1:
            raise HumanSessionContractError("target 必须是 HumanDecisionTargetV1")
        if type(self.action) is not HumanDecisionAction:
            raise HumanSessionContractError("action 必须是 HumanDecisionAction")
        _require_uuid(self.challenge_id, "challenge_id")
        _require_utc(self.issued_at, "issued_at")
        _require_utc(self.expires_at, "expires_at")
        if self.expires_at <= self.issued_at:
            raise HumanSessionContractError("challenge 时间顺序无效")


@dataclass(frozen=True, slots=True)
class VerifiedHumanSessionV1:
    """外部 authority 已验证且不含 token/raw subject 的会话事实。"""

    authority_id: UUID
    policy_version: int
    subject_binding: bytes = field(repr=False)
    session_id: UUID
    authenticated_at: datetime
    verified_at: datetime
    expires_at: datetime
    evidence_reference: bytes = field(repr=False)
    challenge: HumanDecisionChallengeV1

    def __post_init__(self) -> None:
        """验证权威、opaque binding、证据引用与认证时间闭包。

        Args:
            无。

        Returns:
            无。

        Raises:
            HumanSessionContractError: 任一已验证事实违反严格契约。
        """

        _require_uuid(self.authority_id, "authority_id")
        _require_positive_int(self.policy_version, "policy_version")
        _require_secret_free_bytes(self.subject_binding, _BINDING_BYTES, "subject_binding")
        _require_uuid(self.session_id, "session_id")
        _require_utc(self.authenticated_at, "authenticated_at")
        _require_utc(self.verified_at, "verified_at")
        _require_utc(self.expires_at, "expires_at")
        _require_secret_free_bytes(
            self.evidence_reference,
            _EVIDENCE_REFERENCE_BYTES,
            "evidence_reference",
        )
        if type(self.challenge) is not HumanDecisionChallengeV1:
            raise HumanSessionContractError("challenge 必须是 HumanDecisionChallengeV1")
        if not (
            self.authenticated_at <= self.verified_at < self.expires_at
            and self.challenge.issued_at <= self.verified_at < self.challenge.expires_at
        ):
            raise HumanSessionContractError("verified session 时间顺序无效")


def human_decision_challenge_sha256_v1(challenge: HumanDecisionChallengeV1) -> bytes:
    """为完整 shadow 动作挑战生成域隔离摘要，供 nonce 与持久证据共同绑定。

    Args:
        challenge: 包含原 Q60/Q68、操作、动作及起止时间的挑战。
    Returns:
        32 字节 SHA-256，不包含 raw subject 或 token。
    Raises:
        HumanSessionContractError: 输入不是精确挑战类型或字段无效。
    """
    if type(challenge) is not HumanDecisionChallengeV1:
        raise HumanSessionContractError("challenge 类型无效")
    challenge.__post_init__()
    target = challenge.target
    document = {
        "tenant_id": str(target.tenant_id), "brief_input_id": str(target.brief_input_id),
        "brief_input_version": target.brief_input_version, "brief_input_sha256": target.brief_input_sha256,
        "brief_id": str(target.brief_id), "brief_version": target.brief_version, "brief_sha256": target.brief_sha256,
        "operation_id": str(target.operation_id), "action": challenge.action.value,
        "challenge_id": str(challenge.challenge_id),
        "issued_at": challenge.issued_at.isoformat(timespec="microseconds"),
        "expires_at": challenge.expires_at.isoformat(timespec="microseconds"),
    }
    raw = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    return sha256(b"DAYU_HUMAN_DECISION_CHALLENGE_V1\0" + raw).digest()


__all__ = [
    "human_decision_challenge_sha256_v1",
    "HumanDecisionAction",
    "HumanDecisionChallengeV1",
    "HumanDecisionTargetV1",
    "HumanSessionContractError",
    "VerifiedHumanSessionV1",
]
