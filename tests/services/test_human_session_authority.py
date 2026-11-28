"""真人会话 authority 协议及 unavailable 实现测试。"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from dayu.investment.domain.human_session import (
    HumanDecisionAction,
    HumanDecisionChallengeV1,
    HumanDecisionTargetV1,
)
from dayu.services.human_session_authority import (
    HumanSessionAuthorityError,
    HumanSessionAuthorityProtocol,
    UnavailableHumanSessionAuthority,
)


def _challenge() -> HumanDecisionChallengeV1:
    """构造协议测试使用的 exact shadow challenge。

    Args:
        无。

    Returns:
        有效挑战。

    Raises:
        无。
    """

    start = datetime(2026, 11, 25, 1, 0, tzinfo=UTC)
    return HumanDecisionChallengeV1(
        HumanDecisionTargetV1(
            UUID("10000000-0000-0000-0000-000000000001"),
            UUID("20000000-0000-0000-0000-000000000001"),
            1,
            "a" * 64,
            UUID("30000000-0000-0000-0000-000000000001"),
            1,
            "b" * 64,
            UUID("40000000-0000-0000-0000-000000000001"),
        ),
        HumanDecisionAction.REJECT,
        UUID("50000000-0000-0000-0000-000000000001"),
        start,
        start + timedelta(minutes=5),
    )


@pytest.mark.unit
def test_unavailable_authority_satisfies_protocol_and_fails_closed() -> None:
    """未装配实现满足协议但恒定拒绝，不产生降级路径。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: 实现不满足协议或未稳定拒绝。
    """

    authority = UnavailableHumanSessionAuthority()
    assert isinstance(authority, HumanSessionAuthorityProtocol)
    with pytest.raises(HumanSessionAuthorityError, match="^HUMAN_SESSION_AUTHORITY_UNAVAILABLE$"):
        authority.verify(b"opaque-provider-assertion", _challenge())


@pytest.mark.unit
def test_unavailable_error_never_echoes_assertion() -> None:
    """失败消息和实现 repr 均不得泄漏 assertion 字节。

    Args:
        无。

    Returns:
        无。

    Raises:
        AssertionError: assertion 出现在错误或对象表示中。
    """

    secret = b"provider-secret-assertion"
    authority = UnavailableHumanSessionAuthority()
    with pytest.raises(HumanSessionAuthorityError) as captured:
        authority.verify(secret, _challenge())
    assert secret.decode("ascii") not in str(captured.value)
    assert secret.decode("ascii") not in repr(authority)
