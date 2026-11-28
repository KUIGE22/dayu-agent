"""真人会话 authority 的最小 Service 层验证协议。

协议只接收 opaque assertion 和由 Service 构造的 exact challenge。真实 provider
adapter 必须验证后返回逐字段绑定的纯值；未装配时使用显式 unavailable 实现
fail closed，绝不回退到 synthetic 或普通 bearer。
"""

from typing import Protocol, runtime_checkable

from dayu.investment.domain.human_session import (
    HumanDecisionChallengeV1,
    VerifiedHumanSessionV1,
)

_UNAVAILABLE = "HUMAN_SESSION_AUTHORITY_UNAVAILABLE"


class HumanSessionAuthorityError(RuntimeError):
    """authority 验证失败且不携带 assertion 或 provider secret。"""


@runtime_checkable
class HumanSessionAuthorityProtocol(Protocol):
    """把 provider assertion 验证为 exact challenge 会话事实的协议。"""

    def verify(
        self,
        assertion: bytes,
        challenge: HumanDecisionChallengeV1,
    ) -> VerifiedHumanSessionV1:
        """验证 assertion 并返回与 challenge 精确一致的会话事实。

        Args:
            assertion: 只在 verifier 调用栈存在的 provider 原始断言。
            challenge: Service 为本次 shadow 动作生成的 exact challenge。

        Returns:
            不含原 assertion、token 或 raw subject 的已验证事实。

        Raises:
            HumanSessionAuthorityError: provider、策略、时效、撤销或绑定验证失败。
        """

        ...


class UnavailableHumanSessionAuthority:
    """未装配可信 provider 时的显式关闭实现。"""

    def verify(
        self,
        assertion: bytes,
        challenge: HumanDecisionChallengeV1,
    ) -> VerifiedHumanSessionV1:
        """拒绝所有 assertion，且不检查或回显其中内容。

        Args:
            assertion: 不可信且不会被读取的 provider 原始断言。
            challenge: 不可信 provider 未装配时不会被消费的 exact challenge。

        Returns:
            永不返回。

        Raises:
            HumanSessionAuthorityError: 恒以稳定 unavailable 代码拒绝。
        """

        raise HumanSessionAuthorityError(_UNAVAILABLE)


__all__ = [
    "HumanSessionAuthorityError",
    "HumanSessionAuthorityProtocol",
    "UnavailableHumanSessionAuthority",
]
