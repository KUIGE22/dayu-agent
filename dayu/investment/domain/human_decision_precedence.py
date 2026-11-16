"""人工决策四级优先规则的纯确定性内核。

六个输入均是调用方显式给定的普通事实值，不证明其来源、阈值或冻结边界。
输出仅为选择结果及完整已求值前缀；它不是简报、持久追踪或任何执行权限。
完整来源、账本证据、结算与事件切点、策略和 billing 约束仍由实际 owner 验证。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

__all__ = [
    "ShadowBriefVerdict",
    "BriefConditionCode",
    "BriefPrecedenceFacts",
    "BriefConditionEvaluation",
    "BriefPrecedenceSelection",
    "evaluate_brief_precedence",
]


class ShadowBriefVerdict(str, Enum):
    """原简报的三种 shadow 结论；扩大 shadow 仍须人工审查。"""

    CONTINUE_SHADOW = "CONTINUE_SHADOW"
    PAUSE_AND_INVESTIGATE = "PAUSE_AND_INVESTIGATE"
    PROMOTE_MORE_SHADOW = "PROMOTE_MORE_SHADOW"


class BriefConditionCode(str, Enum):
    """原优先级追踪的四个封闭条件，顺序与 ordinal 一致。"""

    PAUSE_SAFETY_OR_INTEGRITY = "PAUSE_SAFETY_OR_INTEGRITY"
    CONTINUE_OPEN_OR_SAMPLE = "CONTINUE_OPEN_OR_SAMPLE"
    CONTINUE_PROMOTION_NOT_MET = "CONTINUE_PROMOTION_NOT_MET"
    PROMOTE_ALL_MET = "PROMOTE_ALL_MET"


_PAUSE_ORDINAL = 0
_OPEN_OR_SAMPLE_ORDINAL = 1
_PROMOTION_NOT_MET_ORDINAL = 2
_PROMOTE_ORDINAL = 3
_CONDITION_ORDER = (
    BriefConditionCode.PAUSE_SAFETY_OR_INTEGRITY,
    BriefConditionCode.CONTINUE_OPEN_OR_SAMPLE,
    BriefConditionCode.CONTINUE_PROMOTION_NOT_MET,
    BriefConditionCode.PROMOTE_ALL_MET,
)
_VERDICT_ORDER = (
    ShadowBriefVerdict.PAUSE_AND_INVESTIGATE,
    ShadowBriefVerdict.CONTINUE_SHADOW,
    ShadowBriefVerdict.CONTINUE_SHADOW,
    ShadowBriefVerdict.PROMOTE_MORE_SHADOW,
)


@dataclass(frozen=True, slots=True)
class BriefPrecedenceFacts:
    """六项必填精确布尔事实，不含生产默认值或已认证标记。"""

    pause_triggered: bool
    open_continuation_overdue: bool
    minimum_sample_met: bool
    minimum_epoch_duration_met: bool
    recovery_slo_met: bool
    promotion_thresholds_met: bool

    def __post_init__(self) -> None:
        """完整校验六项类型，暂停条件不能掩盖后续错误输入。

        Args:
            无。
        Returns:
            无。
        Raises:
            TypeError: 任一字段不是精确内置布尔值。
        """
        for value in (
            self.pause_triggered,
            self.open_continuation_overdue,
            self.minimum_sample_met,
            self.minimum_epoch_duration_met,
            self.recovery_slo_met,
            self.promotion_thresholds_met,
        ):
            if type(value) is not bool:
                raise TypeError("简报优先级事实必须为精确布尔值")


@dataclass(frozen=True, slots=True)
class BriefConditionEvaluation:
    """一个条件的纯布尔结果；不包含原持久 trace 所需的完整来源字段。"""

    precedence_ordinal: int
    condition_code: BriefConditionCode
    matched: bool

    def __post_init__(self) -> None:
        """核对精确类型、四个 ordinal 及其固定条件映射。

        Args:
            无。
        Returns:
            无。
        Raises:
            TypeError: ordinal、条件枚举或 matched 类型错误。
            ValueError: ordinal 越界或条件与 ordinal 不符。
        """
        if type(self.precedence_ordinal) is not int:
            raise TypeError("简报条件序号必须为精确整数")
        if type(self.condition_code) is not BriefConditionCode or type(self.matched) is not bool:
            raise TypeError("简报条件类型错误")
        if not _PAUSE_ORDINAL <= self.precedence_ordinal <= _PROMOTE_ORDINAL:
            raise ValueError("简报条件序号越界")
        if self.condition_code is not _CONDITION_ORDER[self.precedence_ordinal]:
            raise ValueError("简报条件与序号不符")


@dataclass(frozen=True, slots=True)
class BriefPrecedenceSelection:
    """完整首匹配前缀和对应结论；普通值不能作为已封存简报或授权。"""

    verdict: ShadowBriefVerdict
    evaluated_conditions: tuple[BriefConditionEvaluation, ...]

    def __post_init__(self) -> None:
        """要求完整连续前缀、唯一末项匹配及精确结论映射。

        Args:
            无。
        Returns:
            无。
        Raises:
            TypeError: 结论、容器或子项不是精确许可类型。
            ValueError: 前缀不完整、匹配位置或结论不正确。
        """
        if type(self.verdict) is not ShadowBriefVerdict or type(self.evaluated_conditions) is not tuple:
            raise TypeError("简报选择组件类型错误")
        count = len(self.evaluated_conditions)
        if not 1 <= count <= len(_CONDITION_ORDER):
            raise ValueError("简报条件前缀长度错误")
        for index, evaluation in enumerate(self.evaluated_conditions):
            if type(evaluation) is not BriefConditionEvaluation:
                raise TypeError("简报条件子项类型错误")
            if evaluation.precedence_ordinal != index:
                raise ValueError("简报条件前缀必须从零连续排列")
            if evaluation.matched is not (index == count - 1):
                raise ValueError("简报条件必须仅末项匹配")
        if self.verdict is not _VERDICT_ORDER[count - 1]:
            raise ValueError("简报结论与首匹配条件不符")


def evaluate_brief_precedence(facts: BriefPrecedenceFacts) -> BriefPrecedenceSelection:
    """按固定四级顺序选择首匹配条件，保留所有为假的前序。

    Args:
        facts: 已显式提供全部六个精确布尔值的普通事实；不是来源证明。
    Returns:
        原顺序的完整首匹配前缀及三种 shadow 结论之一。
        不生成简报、来源引用、持久 trace、billing 模式或真实执行权限。
    Raises:
        TypeError: facts 不是精确许可类型。
        ValueError: 内部结果违反固定前缀不变式。
    """
    if type(facts) is not BriefPrecedenceFacts:
        raise TypeError("简报优先级输入类型错误")
    evaluated: list[BriefConditionEvaluation] = []
    evaluated.append(
        BriefConditionEvaluation(_PAUSE_ORDINAL, BriefConditionCode.PAUSE_SAFETY_OR_INTEGRITY, facts.pause_triggered)
    )
    if facts.pause_triggered:
        return BriefPrecedenceSelection(ShadowBriefVerdict.PAUSE_AND_INVESTIGATE, tuple(evaluated))

    # 只有安全条件未匹配时，才求值未结清义务及最低样本、时长、恢复门槛。
    open_or_sample = (
        facts.open_continuation_overdue
        or not facts.minimum_sample_met
        or not facts.minimum_epoch_duration_met
        or not facts.recovery_slo_met
    )
    evaluated.append(
        BriefConditionEvaluation(_OPEN_OR_SAMPLE_ORDINAL, BriefConditionCode.CONTINUE_OPEN_OR_SAMPLE, open_or_sample)
    )
    if open_or_sample:
        return BriefPrecedenceSelection(ShadowBriefVerdict.CONTINUE_SHADOW, tuple(evaluated))

    promotion_not_met = not facts.promotion_thresholds_met
    evaluated.append(
        BriefConditionEvaluation(
            _PROMOTION_NOT_MET_ORDINAL, BriefConditionCode.CONTINUE_PROMOTION_NOT_MET, promotion_not_met
        )
    )
    if promotion_not_met:
        return BriefPrecedenceSelection(ShadowBriefVerdict.CONTINUE_SHADOW, tuple(evaluated))

    # 到达最终行时，所有前序均为假；只选择有界 shadow 扩展结论。
    evaluated.append(BriefConditionEvaluation(_PROMOTE_ORDINAL, BriefConditionCode.PROMOTE_ALL_MET, True))
    return BriefPrecedenceSelection(ShadowBriefVerdict.PROMOTE_MORE_SHADOW, tuple(evaluated))
