"""组合六项数值指标的纯计算核。

本模块只接受已归一到同一组合本位币最小单位的只读数值记录，并计算
inception 简单收益、冻结网格回撤、双边毛成交换手、多头毛资产占比、
净交易费用与所选 ARM 模型成本。它不做 FX、查询、来源选择、打点、
时钟读取、标识生成或持久化，也不认证限额签发方、账本完整性或风险
网格覆盖。完整来源/发行人/上限/网格/账本/消费者义务仍保持开放。
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Literal, TypeAlias
from uuid import UUID

__all__ = [
    "ArmCode",
    "FeeDirection",
    "I32_MAX",
    "MAX_MINOR_UNITS",
    "PPM_SCALE",
    "PortfolioMetricArmCostContributionV1",
    "PortfolioMetricArmV1",
    "PortfolioMetricCostContributionV1",
    "PortfolioMetricFeeExpenseContributionV1",
    "PortfolioMetricFillContributionV1",
    "PortfolioMetricInputsV1",
    "PortfolioMetricLimitsV1",
    "PortfolioMetricOverflowError",
    "PortfolioMetricResultV1",
    "PortfolioMetricSharedCostContributionV1",
    "PortfolioMetricValuedPointV1",
    "WIDE_SIGNED256_MAX",
    "compute_portfolio_metrics_v1",
]

MAX_MINOR_UNITS = 10**38 - 1
I32_MAX = 2147483647
WIDE_SIGNED256_MAX = 2**255 - 1
PPM_SCALE = 1_000_000


class PortfolioMetricOverflowError(ArithmeticError):
    """有符号宽整数中间值或最终原生结果越界时抛出的计算异常。"""


class ArmCode(str, Enum):
    """封闭的实验臂编码；只接受精确枚举成员，不做字符串强制转换。"""

    Q0 = "Q0"
    A1 = "A1"
    A2 = "A2"


class FeeDirection(str, Enum):
    """封闭的费用方向；DEBIT 计入费用，CREDIT 为冲销扣减。"""

    DEBIT = "DEBIT"
    CREDIT = "CREDIT"


def _i32_count(value: int, label: str) -> None:
    """检查 I32Count：内置 int 且落在闭区间 [0, 2147483647]。

    Args:
        value: 待检查计数或序号。
        label: 固定字段标签。
    Returns:
        合法时返回 None。
    Raises:
        TypeError: 输入不是严格内置 int。
        ValueError: 输入超出闭区间。
    """
    if type(value) is not int:
        raise TypeError(f"{label}必须是内置整数")
    if not 0 <= value <= I32_MAX:
        raise ValueError(f"{label}超出整数范围")


def _minor_nonnegative(value: int, label: str) -> None:
    """检查 MinorNonnegative：内置 int 且落在闭区间 [0, M]。

    Args:
        value: 待检查最小单位金额。
        label: 固定字段标签。
    Returns:
        合法时返回 None。
    Raises:
        TypeError: 输入不是严格内置 int。
        ValueError: 输入超出闭区间。
    """
    if type(value) is not int:
        raise TypeError(f"{label}必须是内置整数")
    if not 0 <= value <= MAX_MINOR_UNITS:
        raise ValueError(f"{label}超出整数最小单位范围")


def _minor_positive(value: int, label: str) -> None:
    """检查 MinorPositive：内置 int 且落在闭区间 [1, M]。

    Args:
        value: 待检查严格正最小单位金额。
        label: 固定字段标签。
    Returns:
        合法时返回 None。
    Raises:
        TypeError: 输入不是严格内置 int。
        ValueError: 输入超出闭区间。
    """
    if type(value) is not int:
        raise TypeError(f"{label}必须是内置整数")
    if not 1 <= value <= MAX_MINOR_UNITS:
        raise ValueError(f"{label}超出正整数最小单位范围")


def _wide(value: int, label: str) -> int:
    """检查有符号宽整数中间值是否落在对称 W=2^255-1 内。

    Args:
        value: 待检查有符号中间值。
        label: 固定计算步骤标签。
    Returns:
        范围内的原整数。
    Raises:
        PortfolioMetricOverflowError: 中间值超出对称宽整数范围。
    """
    if not -WIDE_SIGNED256_MAX <= value <= WIDE_SIGNED256_MAX:
        raise PortfolioMetricOverflowError(f"{label}超出有符号宽整数范围")
    return value


def _checked_add(left: int, right: int, label: str) -> int:
    """在对称宽整数范围内执行精确加法。

    Args:
        left: 已校验加数。
        right: 已校验加数。
        label: 固定计算步骤标签。
    Returns:
        精确和。
    Raises:
        PortfolioMetricOverflowError: 和超出对称宽整数范围。
    """
    return _wide(left + right, label)


def _checked_sub(left: int, right: int, label: str) -> int:
    """在对称宽整数范围内执行精确减法。

    Args:
        left: 被减数。
        right: 减数。
        label: 固定计算步骤标签。
    Returns:
        精确差。
    Raises:
        PortfolioMetricOverflowError: 差超出对称宽整数范围。
    """
    return _wide(left - right, label)


def _checked_mul(left: int, right: int, label: str) -> int:
    """在对称宽整数范围内执行精确乘法。

    Args:
        left: 因子。
        right: 因子。
        label: 固定计算步骤标签。
    Returns:
        精确积。
    Raises:
        PortfolioMetricOverflowError: 积超出对称宽整数范围。
    """
    return _wide(left * right, label)


def _uuid(value: UUID, label: str) -> None:
    """检查精确 uuid.UUID 标量，拒绝字符串或字节强制转换。

    Args:
        value: 待检查标识。
        label: 固定字段标签。
    Returns:
        合法时返回 None。
    Raises:
        TypeError: 输入不是精确 uuid.UUID。
    """
    if type(value) is not UUID:
        raise TypeError(f"{label}必须是 uuid.UUID")


def _arm_code(value: ArmCode, label: str) -> None:
    """检查精确 ArmCode 枚举成员。

    Args:
        value: 待检查臂编码。
        label: 固定字段标签。
    Returns:
        合法时返回 None。
    Raises:
        TypeError: 输入不是精确 ArmCode。
        ValueError: 枚举值不在封闭集合。
    """
    if type(value) is not ArmCode:
        raise TypeError(f"{label}必须是 ArmCode")
    if value not in (ArmCode.Q0, ArmCode.A1, ArmCode.A2):
        raise ValueError(f"{label}不是合法臂编码")


def _fee_direction(value: FeeDirection, label: str) -> None:
    """检查精确 FeeDirection 枚举成员。

    Args:
        value: 待检查费用方向。
        label: 固定字段标签。
    Returns:
        合法时返回 None。
    Raises:
        TypeError: 输入不是精确 FeeDirection。
        ValueError: 枚举值不在封闭集合。
    """
    if type(value) is not FeeDirection:
        raise TypeError(f"{label}必须是 FeeDirection")
    if value not in (FeeDirection.DEBIT, FeeDirection.CREDIT):
        raise ValueError(f"{label}不是合法费用方向")


@dataclass(frozen=True, slots=True)
class PortfolioMetricLimitsV1:
    """调用方提供的四个实际长度上限；无默认值且不可由本核放宽。

    max_valuation_points: 估值点数量上限，I32Count 且至少为 1。
    max_fill_contributions: 成交贡献数量上限，I32Count。
    max_fee_expense_contributions: 费用贡献数量上限，I32Count。
    max_cost_contributions: 成本贡献数量上限，I32Count。
    """

    max_valuation_points: int
    max_fill_contributions: int
    max_fee_expense_contributions: int
    max_cost_contributions: int

    def __post_init__(self) -> None:
        """校验四个上限的精确整数类型与范围。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段不是严格内置 int。
            ValueError: 字段越界或估值点上限小于 1。
        """
        _i32_count(self.max_valuation_points, "估值点上限")
        _i32_count(self.max_fill_contributions, "成交贡献上限")
        _i32_count(self.max_fee_expense_contributions, "费用贡献上限")
        _i32_count(self.max_cost_contributions, "成本贡献上限")
        if self.max_valuation_points < 1:
            raise ValueError("估值点上限必须至少为 1")


@dataclass(frozen=True, slots=True)
class PortfolioMetricArmV1:
    """完整清单中的单一实验臂标识对。

    arm_id: 精确 uuid.UUID，不接受字符串或字节。
    arm_code: 封闭 ArmCode 成员 Q0/A1/A2。
    """

    arm_id: UUID
    arm_code: ArmCode

    def __post_init__(self) -> None:
        """校验臂标识与臂编码的精确类型。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 标识或编码类型非法。
            ValueError: 臂编码不在封闭集合。
        """
        _uuid(self.arm_id, "臂标识")
        _arm_code(self.arm_code, "臂编码")


@dataclass(frozen=True, slots=True)
class PortfolioMetricValuedPointV1:
    """完整冻结风险网格上的单一估值点。

    ordinal: 序号 I32Count，必须连续为 0..N-1。
    cash_minor: 现金最小单位 MinorNonnegative，同一本位币。
    market_value_minor: 持仓市值最小单位 MinorNonnegative。
    reserved_minor: 信息性预留现金，0<=reserved<=cash，不再从净值扣减。
    fee_payable_minor: 未结 FEE_PAYABLE 负债，MinorNonnegative；期初必须为 0。
    """

    ordinal: int
    cash_minor: int
    market_value_minor: int
    reserved_minor: int
    fee_payable_minor: int

    def __post_init__(self) -> None:
        """校验序号、三类金额范围及预留不超过现金。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段类型非法。
            ValueError: 序号或金额越界，或预留超过现金。
        """
        _i32_count(self.ordinal, "估值点序号")
        _minor_nonnegative(self.cash_minor, "现金")
        _minor_nonnegative(self.market_value_minor, "市值")
        _minor_nonnegative(self.reserved_minor, "预留现金")
        _minor_nonnegative(self.fee_payable_minor, "费用应付")
        if self.reserved_minor > self.cash_minor:
            raise ValueError("预留现金不能超过现金")


@dataclass(frozen=True, slots=True)
class PortfolioMetricFillContributionV1:
    """同一截止口径下完整合格成交贡献之一。

    ordinal: 序号 I32Count，必须连续为 0..F-1。
    notional_minor: 双边毛成交额最小单位 MinorNonnegative；后续冲销不扣减。
    """

    ordinal: int
    notional_minor: int

    def __post_init__(self) -> None:
        """校验序号与成交额范围。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段类型非法。
            ValueError: 序号或成交额越界。
        """
        _i32_count(self.ordinal, "成交贡献序号")
        _minor_nonnegative(self.notional_minor, "成交额")


@dataclass(frozen=True, slots=True)
class PortfolioMetricFeeExpenseContributionV1:
    """同一截止口径下完整合格费用支出/冲销贡献之一。

    ordinal: 序号 I32Count，必须连续为 0..E-1。
    direction: 封闭 FeeDirection；DEBIT 加费用，CREDIT 减费用。
    amount_minor: 严格正最小单位金额 MinorPositive。
    """

    ordinal: int
    direction: FeeDirection
    amount_minor: int

    def __post_init__(self) -> None:
        """校验序号、费用方向与严格正金额。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段类型非法。
            ValueError: 序号、方向或金额非法。
        """
        _i32_count(self.ordinal, "费用贡献序号")
        _fee_direction(self.direction, "费用方向")
        _minor_positive(self.amount_minor, "费用金额")


@dataclass(frozen=True, slots=True)
class PortfolioMetricArmCostContributionV1:
    """归一化成本贡献的 ARM 分支。

    kind: 精确字符串标签 ARM。
    ordinal: 序号 I32Count，必须连续为 0..C-1。
    arm_id: 精确 uuid.UUID，须与清单中某一臂整对匹配。
    arm_code: 封闭 ArmCode，须与 arm_id 构成完整清单对。
    allocated_minor: 分摊最小单位金额 MinorNonnegative。
    """

    kind: Literal["ARM"]
    ordinal: int
    arm_id: UUID
    arm_code: ArmCode
    allocated_minor: int

    def __post_init__(self) -> None:
        """校验标签、序号、臂整对字段与分摊金额。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 标签类型、标识、编码或金额类型非法。
            ValueError: 标签值、序号、编码或金额越界。
        """
        if type(self.kind) is not str:
            raise TypeError("成本标签必须是字符串")
        if self.kind != "ARM":
            raise ValueError("成本标签必须是 ARM")
        _i32_count(self.ordinal, "成本贡献序号")
        _uuid(self.arm_id, "成本臂标识")
        _arm_code(self.arm_code, "成本臂编码")
        _minor_nonnegative(self.allocated_minor, "成本分摊")


@dataclass(frozen=True, slots=True)
class PortfolioMetricSharedCostContributionV1:
    """归一化成本贡献的 SHARED_POOL 分支。

    kind: 精确字符串标签 SHARED_POOL。
    ordinal: 序号 I32Count，必须连续为 0..C-1。
    allocated_minor: 分摊最小单位金额 MinorNonnegative，不进入所选臂合计。
    """

    kind: Literal["SHARED_POOL"]
    ordinal: int
    allocated_minor: int

    def __post_init__(self) -> None:
        """校验标签、序号与分摊金额。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 标签或金额类型非法。
            ValueError: 标签值、序号或金额越界。
        """
        if type(self.kind) is not str:
            raise TypeError("成本标签必须是字符串")
        if self.kind != "SHARED_POOL":
            raise ValueError("成本标签必须是 SHARED_POOL")
        _i32_count(self.ordinal, "成本贡献序号")
        _minor_nonnegative(self.allocated_minor, "成本分摊")


PortfolioMetricCostContributionV1: TypeAlias = (
    PortfolioMetricArmCostContributionV1 | PortfolioMetricSharedCostContributionV1
)


@dataclass(frozen=True, slots=True)
class PortfolioMetricInputsV1:
    """纯计算核的完整只读输入；不证明外部账本、来源或上限签发。

    selected_arm: 所选完整臂标识对。
    arms: 恰好 Q0,A1,A2 顺序的三臂清单，标识唯一。
    valuation_points: 非空完整估值点元组，序号 0..N-1。
    fills: 完整合格成交贡献元组，序号 0..F-1。
    fee_expenses: 完整合格费用贡献元组，序号 0..E-1。
    cost_contributions: 完整 ARM+SHARED 成本贡献元组，序号 0..C-1。
    """

    selected_arm: PortfolioMetricArmV1
    arms: tuple[PortfolioMetricArmV1, ...]
    valuation_points: tuple[PortfolioMetricValuedPointV1, ...]
    fills: tuple[PortfolioMetricFillContributionV1, ...]
    fee_expenses: tuple[PortfolioMetricFeeExpenseContributionV1, ...]
    cost_contributions: tuple[PortfolioMetricCostContributionV1, ...]

    def __post_init__(self) -> None:
        """构造期校验容器类型、臂清单、序号连续性与嵌套记录。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 顶层、容器、嵌套记录或标量类型非法。
            ValueError: 臂清单/选择、序号或嵌套标量非法。
        """
        _validate_inputs(self)


@dataclass(frozen=True, slots=True)
class PortfolioMetricResultV1:
    """六项原生整数结果；返回记录本身不构成认证或入库声明。

    return_ppm: 简单收益 ppm，截断向零，域 [-1000000, 2147483647]。
    drawdown_ppm: 冻结网格最大回撤 ppm，向下取整，域 [0, 1000000]。
    turnover_ppm: 毛成交换手 ppm，向下取整，域 [0, 2147483647]。
    exposure_ppm: 多头毛资产占比 ppm，向下取整，域 [0, 1000000]。
    fee_minor: 净交易费用最小单位，域 [0, M]。
    model_cost_minor: 所选臂模型成本最小单位，域 [0, M]。
    """

    return_ppm: int
    drawdown_ppm: int
    turnover_ppm: int
    exposure_ppm: int
    fee_minor: int
    model_cost_minor: int

    def __post_init__(self) -> None:
        """校验六项最终原生域。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段不是严格内置 int。
            ValueError: 字段超出对应原生域。
        """
        _i32_count_signed_return(self.return_ppm)
        _i32_count(self.drawdown_ppm, "回撤")
        if self.drawdown_ppm > PPM_SCALE:
            raise ValueError("回撤超出百万分比范围")
        _i32_count(self.turnover_ppm, "换手")
        _i32_count(self.exposure_ppm, "暴露")
        if self.exposure_ppm > PPM_SCALE:
            raise ValueError("暴露超出百万分比范围")
        _minor_nonnegative(self.fee_minor, "费用")
        _minor_nonnegative(self.model_cost_minor, "模型成本")


def _i32_count_signed_return(value: int) -> None:
    """检查 return_ppm 的闭区间 [-1000000, 2147483647]。

    Args:
        value: 待检查收益 ppm。
    Returns:
        合法时返回 None。
    Raises:
        TypeError: 输入不是严格内置 int。
        ValueError: 输入超出闭区间。
    """
    if type(value) is not int:
        raise TypeError("收益必须是内置整数")
    if not -PPM_SCALE <= value <= I32_MAX:
        raise ValueError("收益超出整数范围")


def _validate_limits(limits: PortfolioMetricLimitsV1) -> None:
    """在计算前复核限额记录的精确类型与四个上限。

    Args:
        limits: 调用方提供的有效限额。
    Returns:
        合法时返回 None。
    Raises:
        TypeError: 限额不是精确记录或字段类型非法。
        ValueError: 上限越界或估值点上限小于 1。
    """
    if type(limits) is not PortfolioMetricLimitsV1:
        raise TypeError("限额必须是 PortfolioMetricLimitsV1")
    limits.__post_init__()


def _validate_arm(arm: PortfolioMetricArmV1, label: str) -> None:
    """复核单个臂记录的精确类型与字段。

    Args:
        arm: 待复核臂记录。
        label: 固定字段标签。
    Returns:
        合法时返回 None。
    Raises:
        TypeError: 记录或字段类型非法。
        ValueError: 臂编码非法。
    """
    if type(arm) is not PortfolioMetricArmV1:
        raise TypeError(f"{label}必须是 PortfolioMetricArmV1")
    arm.__post_init__()


def _validate_inputs(inputs: PortfolioMetricInputsV1) -> None:
    """完整复核输入记录、容器、臂清单、序号连续性与全部嵌套分支。

    Args:
        inputs: 待复核输入记录。
    Returns:
        合法时返回 None。
    Raises:
        TypeError: 顶层、容器、嵌套记录、枚举、UUID、标签或整数类型非法。
        ValueError: 臂链接、序号、范围或标签值非法。
    """
    if type(inputs) is not PortfolioMetricInputsV1:
        raise TypeError("输入必须是 PortfolioMetricInputsV1")
    _validate_arm(inputs.selected_arm, "所选臂")
    if type(inputs.arms) is not tuple:
        raise TypeError("臂清单必须是元组")
    if len(inputs.arms) != 3:
        raise ValueError("臂清单必须恰好包含三个臂")
    expected_codes = (ArmCode.Q0, ArmCode.A1, ArmCode.A2)
    seen_ids: list[UUID] = []
    for index, arm in enumerate(inputs.arms):
        _validate_arm(arm, "臂清单")
        if arm.arm_code is not expected_codes[index]:
            raise ValueError("臂清单必须按 Q0,A1,A2 顺序排列")
        if arm.arm_id in seen_ids:
            raise ValueError("臂清单标识必须唯一")
        seen_ids.append(arm.arm_id)
    selected_matches = sum(
        1
        for arm in inputs.arms
        if arm.arm_id == inputs.selected_arm.arm_id and arm.arm_code is inputs.selected_arm.arm_code
    )
    if selected_matches != 1:
        raise ValueError("所选臂必须恰好匹配一个完整清单臂对")

    if type(inputs.valuation_points) is not tuple:
        raise TypeError("估值点必须是元组")
    if len(inputs.valuation_points) == 0:
        raise ValueError("估值点不能为空")
    for index, point in enumerate(inputs.valuation_points):
        if type(point) is not PortfolioMetricValuedPointV1:
            raise TypeError("估值点必须是 PortfolioMetricValuedPointV1")
        point.__post_init__()
        if point.ordinal != index:
            raise ValueError("估值点序号必须连续为 0..N-1")
        if index == 0 and point.fee_payable_minor != 0:
            raise ValueError("期初费用应付必须为 0")

    if type(inputs.fills) is not tuple:
        raise TypeError("成交贡献必须是元组")
    for index, fill in enumerate(inputs.fills):
        if type(fill) is not PortfolioMetricFillContributionV1:
            raise TypeError("成交贡献必须是 PortfolioMetricFillContributionV1")
        fill.__post_init__()
        if fill.ordinal != index:
            raise ValueError("成交贡献序号必须连续为 0..F-1")

    if type(inputs.fee_expenses) is not tuple:
        raise TypeError("费用贡献必须是元组")
    for index, fee in enumerate(inputs.fee_expenses):
        if type(fee) is not PortfolioMetricFeeExpenseContributionV1:
            raise TypeError("费用贡献必须是 PortfolioMetricFeeExpenseContributionV1")
        fee.__post_init__()
        if fee.ordinal != index:
            raise ValueError("费用贡献序号必须连续为 0..E-1")

    if type(inputs.cost_contributions) is not tuple:
        raise TypeError("成本贡献必须是元组")
    for index, contribution in enumerate(inputs.cost_contributions):
        if type(contribution) is PortfolioMetricArmCostContributionV1:
            contribution.__post_init__()
            pair_match = sum(
                1 for arm in inputs.arms if arm.arm_id == contribution.arm_id and arm.arm_code is contribution.arm_code
            )
            if pair_match != 1:
                raise ValueError("ARM 成本贡献必须匹配一个完整清单臂对")
        elif type(contribution) is PortfolioMetricSharedCostContributionV1:
            contribution.__post_init__()
        else:
            raise TypeError("成本贡献必须是 ARM 或 SHARED_POOL 分支")
        if contribution.ordinal != index:
            raise ValueError("成本贡献序号必须连续为 0..C-1")


def _check_lengths(inputs: PortfolioMetricInputsV1, limits: PortfolioMetricLimitsV1) -> None:
    """在任何归约前将各完整元组长度与调用方上限比较。

    Args:
        inputs: 已通过结构校验的输入。
        limits: 已通过结构校验的有效限额。
    Returns:
        合法时返回 None。
    Raises:
        ValueError: 任一实际长度超过对应上限。
    """
    if len(inputs.valuation_points) > limits.max_valuation_points:
        raise ValueError("估值点数量超过上限")
    if len(inputs.fills) > limits.max_fill_contributions:
        raise ValueError("成交贡献数量超过上限")
    if len(inputs.fee_expenses) > limits.max_fee_expense_contributions:
        raise ValueError("费用贡献数量超过上限")
    if len(inputs.cost_contributions) > limits.max_cost_contributions:
        raise ValueError("成本贡献数量超过上限")


def _fold_valuation(
    inputs: PortfolioMetricInputsV1,
) -> tuple[int, int, int, int, int, int]:
    """逐点校验并折入净值、回撤前缀峰值与最后总资产。

    Args:
        inputs: 已通过结构校验的输入。
    Returns:
        期初净值、期末净值、期末现金、期末市值、最大回撤分子、最大回撤分母。
    Raises:
        TypeError: 字段类型非法。
        ValueError: 负净值、期初应付非零或预留超现金。
        PortfolioMetricOverflowError: 中间值超出对称宽整数范围。
    """
    equity_0 = 0
    last_equity = 0
    last_cash = 0
    last_market = 0
    best_num = 0
    best_den = 1
    peak = 0
    for index, point in enumerate(inputs.valuation_points):
        _minor_nonnegative(point.cash_minor, "现金")
        _minor_nonnegative(point.market_value_minor, "市值")
        _minor_nonnegative(point.reserved_minor, "预留现金")
        _minor_nonnegative(point.fee_payable_minor, "费用应付")
        if point.reserved_minor > point.cash_minor:
            raise ValueError("预留现金不能超过现金")
        if index == 0 and point.fee_payable_minor != 0:
            raise ValueError("期初费用应付必须为 0")
        gross = _checked_add(point.cash_minor, point.market_value_minor, "总资产")
        equity = _checked_sub(gross, point.fee_payable_minor, "净值")
        if equity < 0:
            raise ValueError("净值不能为负")
        if index == 0:
            equity_0 = equity
        if equity > peak:
            peak = equity
        if peak > 0:
            num = _checked_sub(peak, equity, "回撤分子")
            den = peak
            left = _checked_mul(num, best_den, "回撤交叉积")
            right = _checked_mul(best_num, den, "回撤交叉积")
            if left > right:
                best_num = num
                best_den = den
        last_equity = equity
        last_cash = point.cash_minor
        last_market = point.market_value_minor
    return equity_0, last_equity, last_cash, last_market, best_num, best_den


def _fold_fills(inputs: PortfolioMetricInputsV1) -> int:
    """校验并累计完整双边毛成交额。

    Args:
        inputs: 已通过结构校验的输入。
    Returns:
        毛成交额合计。
    Raises:
        TypeError: 字段类型非法。
        ValueError: 成交额越界。
        PortfolioMetricOverflowError: 合计超出对称宽整数范围。
    """
    total = 0
    for fill in inputs.fills:
        _minor_nonnegative(fill.notional_minor, "成交额")
        total = _checked_add(total, fill.notional_minor, "成交额合计")
    return total


def _fold_fees(inputs: PortfolioMetricInputsV1) -> int:
    """校验并累计净交易费用，拒绝负净额。

    Args:
        inputs: 已通过结构校验的输入。
    Returns:
        DEBIT 合计减 CREDIT 合计的净费用。
    Raises:
        TypeError: 字段类型非法。
        ValueError: 金额越界或净费用为负。
        PortfolioMetricOverflowError: 合计超出对称宽整数范围。
    """
    debit = 0
    credit = 0
    for fee in inputs.fee_expenses:
        _fee_direction(fee.direction, "费用方向")
        _minor_positive(fee.amount_minor, "费用金额")
        if fee.direction is FeeDirection.DEBIT:
            debit = _checked_add(debit, fee.amount_minor, "费用借方合计")
        else:
            credit = _checked_add(credit, fee.amount_minor, "费用贷方合计")
    net = _checked_sub(debit, credit, "净费用")
    if net < 0:
        raise ValueError("净费用不能为负")
    return net


def _fold_model_cost(inputs: PortfolioMetricInputsV1) -> int:
    """校验全部成本分支并只累计所选完整臂对的 ARM 分摊。

    Args:
        inputs: 已通过结构校验的输入。
    Returns:
        所选臂模型成本合计。
    Raises:
        TypeError: 字段类型非法。
        ValueError: 标签、臂链接或金额非法。
        PortfolioMetricOverflowError: 合计超出对称宽整数范围。
    """
    total = 0
    for contribution in inputs.cost_contributions:
        if type(contribution) is PortfolioMetricArmCostContributionV1:
            if contribution.kind != "ARM":
                raise ValueError("成本标签必须是 ARM")
            _uuid(contribution.arm_id, "成本臂标识")
            _arm_code(contribution.arm_code, "成本臂编码")
            _minor_nonnegative(contribution.allocated_minor, "成本分摊")
            pair_match = sum(
                1 for arm in inputs.arms if arm.arm_id == contribution.arm_id and arm.arm_code is contribution.arm_code
            )
            if pair_match != 1:
                raise ValueError("ARM 成本贡献必须匹配一个完整清单臂对")
            if (
                contribution.arm_id == inputs.selected_arm.arm_id
                and contribution.arm_code is inputs.selected_arm.arm_code
            ):
                total = _checked_add(total, contribution.allocated_minor, "模型成本合计")
        elif type(contribution) is PortfolioMetricSharedCostContributionV1:
            if contribution.kind != "SHARED_POOL":
                raise ValueError("成本标签必须是 SHARED_POOL")
            _minor_nonnegative(contribution.allocated_minor, "成本分摊")
        else:
            raise TypeError("成本贡献必须是 ARM 或 SHARED_POOL 分支")
    return total


def _final_result(
    return_ppm: int,
    drawdown_ppm: int,
    turnover_ppm: int,
    exposure_ppm: int,
    fee_minor: int,
    model_cost_minor: int,
) -> PortfolioMetricResultV1:
    """在构造结果前独立检查六项最终原生域。

    Args:
        return_ppm: 已计算收益 ppm。
        drawdown_ppm: 已计算回撤 ppm。
        turnover_ppm: 已计算换手 ppm。
        exposure_ppm: 已计算暴露 ppm。
        fee_minor: 已计算净费用。
        model_cost_minor: 已计算所选臂模型成本。
    Returns:
        校验通过的六项结果记录。
    Raises:
        TypeError: 任一字段不是严格内置 int。
        PortfolioMetricOverflowError: 任一最终值超出原生域。
    """
    if type(return_ppm) is not int:
        raise TypeError("收益必须是内置整数")
    if type(drawdown_ppm) is not int:
        raise TypeError("回撤必须是内置整数")
    if type(turnover_ppm) is not int:
        raise TypeError("换手必须是内置整数")
    if type(exposure_ppm) is not int:
        raise TypeError("暴露必须是内置整数")
    if type(fee_minor) is not int:
        raise TypeError("费用必须是内置整数")
    if type(model_cost_minor) is not int:
        raise TypeError("模型成本必须是内置整数")
    if not -PPM_SCALE <= return_ppm <= I32_MAX:
        raise PortfolioMetricOverflowError("最终收益超出原生范围")
    if not 0 <= drawdown_ppm <= PPM_SCALE:
        raise PortfolioMetricOverflowError("最终回撤超出原生范围")
    if not 0 <= turnover_ppm <= I32_MAX:
        raise PortfolioMetricOverflowError("最终换手超出原生范围")
    if not 0 <= exposure_ppm <= PPM_SCALE:
        raise PortfolioMetricOverflowError("最终暴露超出原生范围")
    if not 0 <= fee_minor <= MAX_MINOR_UNITS:
        raise PortfolioMetricOverflowError("最终费用超出原生范围")
    if not 0 <= model_cost_minor <= MAX_MINOR_UNITS:
        raise PortfolioMetricOverflowError("最终模型成本超出原生范围")
    return PortfolioMetricResultV1(
        return_ppm=return_ppm,
        drawdown_ppm=drawdown_ppm,
        turnover_ppm=turnover_ppm,
        exposure_ppm=exposure_ppm,
        fee_minor=fee_minor,
        model_cost_minor=model_cost_minor,
    )


def compute_portfolio_metrics_v1(
    inputs: PortfolioMetricInputsV1, *, limits: PortfolioMetricLimitsV1
) -> PortfolioMetricResultV1:
    """计算六项组合数值指标；不认证来源、上限签发或结果入库。

    Args:
        inputs: 完整只读输入记录，含三臂清单、估值点与三类贡献元组。
        limits: 调用方提供的实际长度上限关键字参数，无默认值。
    Returns:
        六项原生整数结果记录；返回本身不构成认证或业务闭环。
    Raises:
        TypeError: 顶层、容器、嵌套记录、枚举、UUID、标签或整数类型非法。
        ValueError: 域内类型但范围、顺序、链接、负净值、零期初非平坦或负净费非法。
        PortfolioMetricOverflowError: 有符号宽整数中间值或最终原生域溢出。
    """
    _validate_limits(limits)
    _validate_inputs(inputs)
    _check_lengths(inputs, limits)
    equity_0, last_equity, last_cash, last_market, best_num, best_den = _fold_valuation(inputs)
    gross_notional = _fold_fills(inputs)
    fee_minor = _fold_fees(inputs)
    model_cost_minor = _fold_model_cost(inputs)

    if equity_0 == 0:
        for point in inputs.valuation_points:
            if (
                point.cash_minor != 0
                or point.market_value_minor != 0
                or point.reserved_minor != 0
                or point.fee_payable_minor != 0
            ):
                raise ValueError("零期初仅允许真正空平坦组合")
        for fill in inputs.fills:
            if fill.notional_minor != 0:
                raise ValueError("零期初组合不能含正成交额")
        if fee_minor != 0:
            raise ValueError("零期初组合净费用必须为 0")
        return _final_result(0, 0, 0, 0, 0, model_cost_minor)

    signed_num = _checked_mul(_checked_sub(last_equity, equity_0, "收益分子"), PPM_SCALE, "收益缩放")
    if signed_num < 0:
        return_ppm = -(abs(signed_num) // equity_0)
    else:
        return_ppm = signed_num // equity_0
    drawdown_ppm = _checked_mul(best_num, PPM_SCALE, "回撤缩放") // best_den
    turnover_ppm = _checked_mul(gross_notional, PPM_SCALE, "换手缩放") // equity_0
    gross_last = _checked_add(last_cash, last_market, "期末总资产")
    if gross_last > 0:
        exposure_ppm = _checked_mul(last_market, PPM_SCALE, "暴露缩放") // gross_last
    else:
        exposure_ppm = 0
    return _final_result(return_ppm, drawdown_ppm, turnover_ppm, exposure_ppm, fee_minor, model_cost_minor)
