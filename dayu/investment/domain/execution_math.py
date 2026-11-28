"""确定性模拟执行的整数计算：整手、价格带、累计费用与现金上限。

所有金额均为显式币种的整数最小单位，数量为冻结单位策略下的整数。
本模块只接受参数并计算，不核验市场/策略来源，不选择仓位、现金账户或
可行数量，也不写订单、账本或授予执行权限。费用仅支持显式的
CUMULATIVE_AFFINE_CEILING_V1；真实策略解码须核验该公式及完整冻结来源。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MAX_MINOR_UNITS = 10**38 - 1
PPM_SCALE = 1_000_000
FEE_FORMULA_V1 = "CUMULATIVE_AFFINE_CEILING_V1"
_CURRENCY = re.compile(r"[A-Z]{3}")
_COMPONENT_KEY = re.compile(r"[\x00-\x7f]{1,48}")


class ExecutionMathOverflowError(ArithmeticError):
    """精确计算结果不能装入 NUMERIC(38,0) 时抛出的计算异常。"""


def _integer(value: int, lower: int, upper: int, label: str) -> None:
    """检查内置整数的封闭范围，拒绝 bool、子类与隐式转换。

    Args:
        value: 待检查值。
        lower: 包含的最小值。
        upper: 包含的最大值。
        label: 固定字段标签。
    Returns:
        校验成功返回 None。
    Raises:
        TypeError: 输入不是严格内置 int。
        ValueError: 输入超出包含边界。
    """
    if type(value) is not int:
        raise TypeError(f"{label}必须是内置整数")
    if not lower <= value <= upper:
        raise ValueError(f"{label}超出整数范围")


def _currency(value: str) -> None:
    """检查三位大写字母币种语法，不推断 ISO 成员或汇率。

    Args:
        value: 待校验币种。
    Returns:
        合法时返回 None。
    Raises:
        TypeError: 币种不是内置字符串。
        ValueError: 币种不满足三位 ASCII 大写字母语法。
    """
    if type(value) is not str:
        raise TypeError("币种必须是字符串")
    if _CURRENCY.fullmatch(value) is None:
        raise ValueError("币种必须是三位大写字母")


def _result(value: int) -> int:
    """限制计算完成后的非负最小单位结果。

    Args:
        value: 使用任意精度整数得到的最终值。
    Returns:
        范围内的原整数。
    Raises:
        ExecutionMathOverflowError: 结果不在非负 M 范围。
    """
    if not 0 <= value <= MAX_MINOR_UNITS:
        raise ExecutionMathOverflowError("计算结果超出整数最小单位范围")
    return value


@dataclass(frozen=True, slots=True)
class FeeRate:
    """非负有理费率，分子和正分母均为 M 范围内的显式整数。"""

    numerator: int
    denominator: int

    def __post_init__(self) -> None:
        """校验费率参数，不归约或隐式改写原值。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 参数不是内置整数。
            ValueError: 分子越界或分母不为范围内正数。
        """
        _integer(self.numerator, 0, MAX_MINOR_UNITS, "费率分子")
        _integer(self.denominator, 1, MAX_MINOR_UNITS, "费率分母")


@dataclass(frozen=True, slots=True)
class FeeComponent:
    """独立向上舍入、带最低费及可选封顶的单个累计收费组件。"""

    component_key: str
    notional_rate: FeeRate
    quantity_rate: FeeRate
    fixed_minor: int
    minimum_minor: int
    maximum_minor: int | None

    def __post_init__(self) -> None:
        """校验组件身份、费率和金额界限。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 身份、费率或金额类型非法。
            ValueError: 身份格式、金额范围或最低费/封顶关系非法。
        """
        if type(self.component_key) is not str:
            raise TypeError("费用组件键必须是字符串")
        if _COMPONENT_KEY.fullmatch(self.component_key) is None:
            raise ValueError("费用组件键格式非法")
        if type(self.notional_rate) is not FeeRate or type(self.quantity_rate) is not FeeRate:
            raise TypeError("费用组件必须使用显式 FeeRate")
        _integer(self.fixed_minor, 0, MAX_MINOR_UNITS, "固定费用")
        _integer(self.minimum_minor, 0, MAX_MINOR_UNITS, "最低费用")
        if self.maximum_minor is not None:
            _integer(self.maximum_minor, 0, MAX_MINOR_UNITS, "封顶费用")
            if self.maximum_minor < self.minimum_minor:
                raise ValueError("封顶费用不能低于最低费用")


@dataclass(frozen=True, slots=True)
class FeeSchedule:
    """单币种的显式累计费用策略；空组件元组明确表示零费用。"""

    currency: str
    components: tuple[FeeComponent, ...]

    def __post_init__(self) -> None:
        """检查不可变组件集合及组件键唯一性。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 币种、集合或组件类型不合法。
            ValueError: 币种格式非法或组件键重复。
        """
        _currency(self.currency)
        if type(self.components) is not tuple:
            raise TypeError("费用组件必须是不可变元组")
        keys: set[str] = set()
        for component in self.components:
            if type(component) is not FeeComponent:
                raise TypeError("费用策略包含非法组件")
            if component.component_key in keys:
                raise ValueError("费用组件键重复")
            keys.add(component.component_key)


@dataclass(frozen=True, slots=True)
class ExecutionPrice:
    """显式币种下的整数单位价格；数值零是合法价格而非缺失标记。"""

    price_minor: int
    currency: str

    def __post_init__(self) -> None:
        """校验价格范围及币种语法。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段类型非法。
            ValueError: 价格越界或币种格式非法。
        """
        _integer(self.price_minor, 0, MAX_MINOR_UNITS, "价格")
        _currency(self.currency)


@dataclass(frozen=True, slots=True)
class PriceBand:
    """同币种向外舍入的整数价格上下界。"""

    lower_minor: int
    upper_minor: int
    currency: str

    def __post_init__(self) -> None:
        """校验边界、顺序和币种。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段类型非法。
            ValueError: 边界越界、倒置或币种格式非法。
        """
        _integer(self.lower_minor, 0, MAX_MINOR_UNITS, "价格下界")
        _integer(self.upper_minor, 0, MAX_MINOR_UNITS, "价格上界")
        _currency(self.currency)
        if self.lower_minor > self.upper_minor:
            raise ValueError("价格上下界倒置")


@dataclass(frozen=True, slots=True)
class CumulativeExecution:
    """已记录的累计数量、成交额和已收费用；值对象不认证历史来源。"""

    quantity: int
    notional_minor: int
    paid_fee_minor: int

    def __post_init__(self) -> None:
        """检查累计字段及无成交原点。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段类型非法。
            ValueError: 字段越界或零数量携带成交额/费用。
        """
        _integer(self.quantity, 0, MAX_MINOR_UNITS, "累计数量")
        _integer(self.notional_minor, 0, MAX_MINOR_UNITS, "累计成交额")
        _integer(self.paid_fee_minor, 0, MAX_MINOR_UNITS, "累计已收费用")
        if self.quantity == 0 and (self.notional_minor != 0 or self.paid_fee_minor != 0):
            raise ValueError("无成交不能携带成交额或费用")


@dataclass(frozen=True, slots=True)
class FeeIncrement:
    """同一策略下的本次累计费用与非负增量。"""

    cumulative_fee_minor: int
    incremental_fee_minor: int

    def __post_init__(self) -> None:
        """校验增量不得大于累计费用。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段类型非法。
            ValueError: 字段越界或增量大于累计。
        """
        _integer(self.cumulative_fee_minor, 0, MAX_MINOR_UNITS, "累计费用")
        _integer(self.incremental_fee_minor, 0, MAX_MINOR_UNITS, "增量费用")
        if self.incremental_fee_minor > self.cumulative_fee_minor:
            raise ValueError("增量费用不能大于累计费用")


def round_lot_toward_zero(delta: int, lot_size: int) -> int:
    """将有符号整数变化量向零取整为整手倍数。

    Args:
        delta: 范围内的有符号变化量。
        lot_size: 范围内的正整数整手单位。
    Returns:
        绝对值不超过输入的有符号整手数量。
    Raises:
        TypeError: 参数不是内置整数。
        ValueError: 变化量或整手单位越界。
    """
    _integer(delta, -MAX_MINOR_UNITS, MAX_MINOR_UNITS, "数量变化")
    _integer(lot_size, 1, MAX_MINOR_UNITS, "整手单位")
    rounded = (abs(delta) // lot_size) * lot_size
    return -rounded if delta < 0 else rounded


def price_band(price: ExecutionPrice, slippage_ppm: int) -> PriceBand:
    """根据显式滑点上限计算向外舍入的价格带。

    Args:
        price: 合法整数参考价格及币种。
        slippage_ppm: 零至百万的整数滑点。
    Returns:
        下界向下、上界向上舍入的整数价格带。
    Raises:
        TypeError: 价格对象或滑点类型非法。
        ValueError: 滑点越界。
        ExecutionMathOverflowError: 计算所得上界超出 M。
    """
    if type(price) is not ExecutionPrice:
        raise TypeError("价格必须使用 ExecutionPrice")
    _integer(slippage_ppm, 0, PPM_SCALE, "滑点")
    lower = price.price_minor * (PPM_SCALE - slippage_ppm) // PPM_SCALE
    upper = (price.price_minor * (PPM_SCALE + slippage_ppm) + PPM_SCALE - 1) // PPM_SCALE
    return PriceBand(_result(lower), _result(upper), price.currency)


def _fee_inputs(schedule: FeeSchedule, quantity: int, notional_minor: int) -> None:
    """校验费用策略和累计成交的合法数值域。

    Args:
        schedule: 构造期已校验的不可变费用策略。
        quantity: 累计数量。
        notional_minor: 累计成交额。
    Returns:
        合法时返回 None。
    Raises:
        TypeError: 策略或数字类型非法。
        ValueError: 数字越界或零数量携带成交额。
    """
    if type(schedule) is not FeeSchedule:
        raise TypeError("费用策略必须使用 FeeSchedule")
    _integer(quantity, 0, MAX_MINOR_UNITS, "累计数量")
    _integer(notional_minor, 0, MAX_MINOR_UNITS, "累计成交额")
    if quantity == 0 and notional_minor != 0:
        raise ValueError("无成交不能携带成交额")


def cumulative_fee(schedule: FeeSchedule, quantity: int, notional_minor: int) -> int:
    """按显式 V1 累计公式计算费用，最低费只作用于累计点。

    Args:
        schedule: 组件分别舍入的不可变费用策略。
        quantity: 累计已成交整数数量。
        notional_minor: 同币种累计整数成交额。
    Returns:
        原点为零、其余点按组件汇总的累计费用。
    Raises:
        TypeError: 策略或数值类型非法。
        ValueError: 输入范围或无成交组合非法。
        ExecutionMathOverflowError: 封顶后费用之和超出 M。
    """
    _fee_inputs(schedule, quantity, notional_minor)
    if quantity == 0:
        return 0
    total = 0
    for component in schedule.components:
        notional = component.notional_rate
        unit = component.quantity_rate
        raw = component.fixed_minor
        raw += (notional_minor * notional.numerator + notional.denominator - 1) // notional.denominator
        raw += (quantity * unit.numerator + unit.denominator - 1) // unit.denominator
        charge = max(component.minimum_minor, raw)
        if component.maximum_minor is not None:
            charge = min(component.maximum_minor, charge)
        total += charge
    return _result(total)


def incremental_fee(
    schedule: FeeSchedule,
    previous: CumulativeExecution,
    quantity: int,
    notional_minor: int,
) -> FeeIncrement:
    """核对先前累计费用后计算新累计点的费用增量。

    Args:
        schedule: 同一冻结策略解码出的费用参数。
        previous: 原累计数量、成交额和已收费用。
        quantity: 新累计数量。
        notional_minor: 新累计成交额。
    Returns:
        新累计费和本次非负增量；同点重放增量为零。
    Raises:
        TypeError: 前态或其他参数类型非法。
        ValueError: 先前费用不符、数量/成交额回退或同数量改成交额。
        ExecutionMathOverflowError: 累计费用计算越界。
    """
    if type(previous) is not CumulativeExecution:
        raise TypeError("前态必须使用 CumulativeExecution")
    prior_fee = cumulative_fee(schedule, previous.quantity, previous.notional_minor)
    current_fee = cumulative_fee(schedule, quantity, notional_minor)
    if previous.paid_fee_minor != prior_fee:
        raise ValueError("先前已收费用与策略不符")
    if quantity < previous.quantity or notional_minor < previous.notional_minor:
        raise ValueError("累计成交不能回退")
    if quantity == previous.quantity and notional_minor != previous.notional_minor:
        raise ValueError("同一累计数量不能改变成交额")
    return FeeIncrement(current_fee, current_fee - prior_fee)


def _ceiling_inputs(
    schedule: FeeSchedule,
    quantity: int,
    price: ExecutionPrice,
    slippage_ppm: int,
) -> None:
    """在零数量短路之前校验双方现金上限接口的全部输入。

    Args:
        schedule: 不可变费用策略。
        quantity: 计划累计数量。
        price: 整数参考价和币种。
        slippage_ppm: 滑点整数上限。
    Returns:
        合法时返回 None。
    Raises:
        TypeError: 输入对象或数字类型非法。
        ValueError: 数值越界或币种不匹配。
    """
    _fee_inputs(schedule, quantity, 0)
    if type(price) is not ExecutionPrice:
        raise TypeError("价格必须使用 ExecutionPrice")
    _integer(slippage_ppm, 0, PPM_SCALE, "滑点")
    if price.currency != schedule.currency:
        raise ValueError("价格与费用策略币种不匹配")


def _positive_ceiling(
    schedule: FeeSchedule,
    quantity: int,
    price: ExecutionPrice,
    slippage_ppm: int,
) -> tuple[int, int]:
    """为已校验的正数量计算最高成交额及费用。

    Args:
        schedule: 合法费用策略。
        quantity: 已校验的正累计数量。
        price: 同币种合法参考价。
        slippage_ppm: 已校验滑点。
    Returns:
        最高成交额及该累计点的费用上界。
    Raises:
        ExecutionMathOverflowError: 价格带、成交额或费用超出 M。
    """
    band = price_band(price, slippage_ppm)
    notional = _result(quantity * band.upper_minor)
    return notional, cumulative_fee(schedule, quantity, notional)


def buy_cash_ceiling(
    schedule: FeeSchedule,
    quantity: int,
    price: ExecutionPrice,
    slippage_ppm: int,
) -> int:
    """计算买入的最高成交额加累计费用现金上限。

    Args:
        schedule: 明确费用参数，不代表来源已认证。
        quantity: 计划整数数量；零数量在完整校验后返回零。
        price: 与费用同币种的参考价。
        slippage_ppm: 冻结滑点上限；未来执行仍须验证价格带。
    Returns:
        非负整数现金上限；不预留资金或选择可行数量。
    Raises:
        TypeError: 参数类型非法。
        ValueError: 输入越界或币种不符。
        ExecutionMathOverflowError: 正数量对应的价格、成交额、费用或总额越界。
    """
    _ceiling_inputs(schedule, quantity, price, slippage_ppm)
    if quantity == 0:
        return 0
    notional, fee = _positive_ceiling(schedule, quantity, price, slippage_ppm)
    return _result(notional + fee)


def sell_fee_cash_ceiling(
    schedule: FeeSchedule,
    quantity: int,
    price: ExecutionPrice,
    slippage_ppm: int,
) -> int:
    """计算卖出的独立费用现金上限，不以卖出收入抵付。

    Args:
        schedule: 明确费用参数，不代表来源已认证。
        quantity: 已结算可卖整数数量；来源和余额仍由后续 owner 核验。
        price: 与费用同币种的参考价。
        slippage_ppm: 冻结滑点上限。
    Returns:
        仅费用现金上限；数量资源需要后续 owner 单独处理。
    Raises:
        TypeError: 参数类型非法。
        ValueError: 输入越界或币种不符。
        ExecutionMathOverflowError: 正数量对应的价格、成交额或费用越界。
    """
    _ceiling_inputs(schedule, quantity, price, slippage_ppm)
    if quantity == 0:
        return 0
    _, fee = _positive_ceiling(schedule, quantity, price, slippage_ppm)
    return fee
