"""可信真人会话纯值契约的正负例。"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from dayu.investment.domain.human_session import (
    HumanDecisionAction,
    HumanDecisionChallengeV1,
    HumanDecisionTargetV1,
    HumanSessionContractError,
    VerifiedHumanSessionV1,
)

_TENANT = UUID("10000000-0000-0000-0000-000000000001")
_INPUT = UUID("20000000-0000-0000-0000-000000000001")
_BRIEF = UUID("30000000-0000-0000-0000-000000000001")
_OPERATION = UUID("40000000-0000-0000-0000-000000000001")
_CHALLENGE = UUID("50000000-0000-0000-0000-000000000001")
_AUTHORITY = UUID("60000000-0000-0000-0000-000000000001")
_SESSION = UUID("70000000-0000-0000-0000-000000000001")
_SHA_A = "a" * 64
_SHA_B = "b" * 64
_START = datetime(2026, 11, 25, 1, 0, tzinfo=UTC)


def _target() -> HumanDecisionTargetV1:
    """构造一份完整 exact Q68/Q60 目标。

    Args:
        无。

    Returns:
        严格有效的目标。

    Raises:
        无。
    """

    return HumanDecisionTargetV1(
        _TENANT,
        _INPUT,
        2,
        _SHA_A,
        _BRIEF,
        3,
        _SHA_B,
        _OPERATION,
    )


def _challenge(
    action: HumanDecisionAction = HumanDecisionAction.ACCEPT_SHADOW_RECOMMENDATION,
) -> HumanDecisionChallengeV1:
    """构造绑定 exact 目标的有效挑战。

    Args:
        action: 需要绑定的闭集动作。

    Returns:
        严格有效的挑战。

    Raises:
        无。
    """

    return HumanDecisionChallengeV1(
        _target(),
        action,
        _CHALLENGE,
        _START,
        _START + timedelta(minutes=5),
    )


def _verified() -> VerifiedHumanSessionV1:
    """构造不含原始身份材料的有效验证事实。

    Args:
        无。

    Returns:
        严格有效的验证事实。

    Raises:
        无。
    """

    challenge = _challenge()
    return VerifiedHumanSessionV1(
        _AUTHORITY,
        1,
        b"s" * 32,
        _SESSION,
        _START,
        _START + timedelta(seconds=1),
        _START + timedelta(minutes=10),
        b"e" * 32,
        challenge,
    )


@pytest.mark.unit
def test_human_decision_action_is_exact_shadow_only_closed_set() -> None:
    """动作集合必须只有三种 shadow 选择。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: 动作集合扩张或字节值漂移。
    """

    assert {action.value for action in HumanDecisionAction} == {
        "ACCEPT_SHADOW_RECOMMENDATION",
        "REJECT",
        "DEFER",
    }
    with pytest.raises(ValueError):
        HumanDecisionAction("EXECUTE")


@pytest.mark.unit
def test_target_rejects_zero_uuid_bool_version_and_noncanonical_hash() -> None:
    """目标不得接受空身份、布尔版本或非规范摘要。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: 任一非法目标未被拒绝。
    """

    target = _target()
    with pytest.raises(HumanSessionContractError, match="tenant_id"):
        replace(target, tenant_id=UUID(int=0))
    with pytest.raises(HumanSessionContractError, match="brief_version"):
        replace(target, brief_version=True)
    with pytest.raises(HumanSessionContractError, match="brief_sha256"):
        replace(target, brief_sha256="A" * 64)


@pytest.mark.unit
def test_challenge_accepts_all_actions_and_rejects_time_or_type_drift() -> None:
    """挑战绑定三动作并拒绝 naive、逆序时间和裸字符串动作。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: 合法动作被拒或非法挑战被接受。
    """

    assert {_challenge(action).action for action in HumanDecisionAction} == set(HumanDecisionAction)
    challenge = _challenge()
    with pytest.raises(HumanSessionContractError, match="issued_at"):
        replace(challenge, issued_at=_START.replace(tzinfo=None))
    with pytest.raises(HumanSessionContractError, match="时间顺序"):
        replace(challenge, expires_at=challenge.issued_at)


@pytest.mark.unit
def test_verified_session_rejects_binding_lengths_and_time_drift() -> None:
    """已验证事实拒绝错误摘要长度及 challenge/session 时间漂移。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: 任一非法验证事实未被拒绝。
    """

    verified = _verified()
    with pytest.raises(HumanSessionContractError, match="subject_binding"):
        replace(verified, subject_binding=b"s" * 31)
    with pytest.raises(HumanSessionContractError, match="evidence_reference"):
        replace(verified, evidence_reference=b"e" * 33)
    with pytest.raises(HumanSessionContractError, match="时间顺序"):
        replace(verified, verified_at=verified.challenge.expires_at)
    with pytest.raises(HumanSessionContractError, match="authenticated_at"):
        replace(verified, authenticated_at=_START.replace(tzinfo=None))


@pytest.mark.unit
def test_verified_session_repr_excludes_private_bindings() -> None:
    """验证事实 repr 不得暴露 subject binding 或证据摘要。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: repr 含不透明认证证据。
    """

    rendered = repr(_verified())
    assert "subject_binding" not in rendered
    assert "evidence_reference" not in rendered
    assert "ssss" not in rendered
    assert "eeee" not in rendered
