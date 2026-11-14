"""提供纯算术的 BUY 成本拆分，不读取或认证任何来源。"""

from dataclasses import dataclass
from enum import Enum


_MAX_NATIVE_MINOR: int = 10**38 - 1


class NativeBuyCostInputError(ValueError):
    """表示 BUY 成本算术收到不符合版本化规则的显式输入。"""


class NativeBuyCostRuleV1(Enum):
    """可显式选择的 BUY 成本规则版本。"""

    TRADE_PRICE_FEE_EXPENSE_V1 = "TRADE_PRICE_FEE_EXPENSE_V1"


@dataclass(frozen=True, slots=True)
class UnverifiedNativeBuyCostBasisV1:
    """保存未验证的算术结果，不代表来源授权、原生可信或数据库接受。

    Attributes:
        quantity: 正整数成交数量。
        unit_cost_minor: 每单位成交价格，费用不资本化。
        acquisition_notional_minor: 已校验的成交金额。
        fee_expense_minor: 单独保留的费用金额，不重复扣减。
    """

    quantity: int
    unit_cost_minor: int
    acquisition_notional_minor: int
    fee_expense_minor: int


def compute_native_buy_cost_basis_v1(
    quantity: int,
    price_minor: int,
    notional_minor: int,
    fee_minor: int,
    rule: NativeBuyCostRuleV1,
) -> UnverifiedNativeBuyCostBasisV1:
    """按显式规则校验并拆分 BUY 成交金额与费用。

    Args:
        quantity: 成交数量，必须为 1 至 10**38-1 的精确 int。
        price_minor: 每单位成交价格，必须为 1 至 10**38-1 的精确 int。
        notional_minor: 成交金额，必须为 0 至 10**38-1 且等于数量乘价格。
        fee_minor: 独立费用，必须为 0 至 10**38-1；不会资本化或再次扣减。
        rule: 必须显式传入唯一支持的 NativeBuyCostRuleV1 成员。

    Returns:
        含原数量、成交价单位成本、成交金额及独立费用的冻结算术结果。

    Raises:
        TypeError: 调用时缺少任一必需参数，由 Python 参数绑定器抛出。
        NativeBuyCostInputError: 规则或已提供数值不符合本版本合同。
    """
    if type(rule) is not NativeBuyCostRuleV1 or rule is not NativeBuyCostRuleV1.TRADE_PRICE_FEE_EXPENSE_V1:
        raise NativeBuyCostInputError("必须显式选择受支持的 NativeBuyCostRuleV1 规则")

    values: tuple[tuple[str, int], ...] = (
        ("quantity", quantity),
        ("price_minor", price_minor),
        ("notional_minor", notional_minor),
        ("fee_minor", fee_minor),
    )
    for name, value in values:
        if type(value) is not int:
            raise NativeBuyCostInputError(f"{name} 必须是精确 int")
        if value < 0 or value > _MAX_NATIVE_MINOR:
            raise NativeBuyCostInputError(f"{name} 超出 numeric(38,0) 非负范围")

    if quantity == 0:
        raise NativeBuyCostInputError("quantity 必须为正数")
    if price_minor == 0:
        raise NativeBuyCostInputError("price_minor 必须为正数")

    product: int = quantity * price_minor
    if product > _MAX_NATIVE_MINOR:
        raise NativeBuyCostInputError("quantity 与 price_minor 的乘积超出 numeric(38,0) 范围")
    if notional_minor != product:
        raise NativeBuyCostInputError("notional_minor 必须精确等于 quantity * price_minor")

    return UnverifiedNativeBuyCostBasisV1(
        quantity=quantity,
        unit_cost_minor=price_minor,
        acquisition_notional_minor=notional_minor,
        fee_expense_minor=fee_minor,
    )
