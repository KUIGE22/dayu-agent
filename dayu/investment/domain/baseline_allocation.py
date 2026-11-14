"""完整证券集合的确定性基线可行分配。

固定规则先按序预留卖出费用，再按序分配买入现金；不信用卖出收入，
不跨显式账户调资。输入是已捕获值，模块不认证源、选择策略目标、
创建持久化 BaselineAllocationBatch、预留资源或授予交易权限。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import TypeAlias
from uuid import UUID

from dayu.investment.domain.execution_math import (
    MAX_MINOR_UNITS,
    PPM_SCALE,
    ExecutionMathOverflowError,
    ExecutionPrice,
    FeeSchedule,
    buy_cash_ceiling,
    price_band,
    round_lot_toward_zero,
    sell_fee_cash_ceiling,
)

BASELINE_ALLOCATION_RULE_V1 = "SELL_FEES_FIRST_FIXED_ACCOUNT_ORDINAL_V1"
_CURRENCY = re.compile(r"[A-Z]{3}")


class AllocationSide(str, Enum):
    """分配后的数量变化方向；HOLD 不产生数量或现金资源。"""

    HOLD = "HOLD"
    BUY = "BUY"
    SELL = "SELL"


class AllocationConstraint(str, Enum):
    """封闭的分配约束；集合按整手、持仓、现金、数值顺序返回。"""

    UNIT_INELIGIBLE = "UNIT_INELIGIBLE"
    UNCHANGED = "UNCHANGED"
    LOT_ROUNDING = "LOT_ROUNDING"
    SETTLED_LIMIT = "SETTLED_LIMIT"
    CASH_LIMIT = "CASH_LIMIT"
    EXECUTION_VALUE_LIMIT = "EXECUTION_VALUE_LIMIT"


def _integer(value: int, lower: int, upper: int) -> None:
    """检查严格内置整数及包含边界。

    Args:
        value: 待检查整数。
        lower: 包含的下界。
        upper: 包含的上界。
    Returns:
        合法时返回 None。
    Raises:
        TypeError: 输入不是内置整数。
        ValueError: 输入越界。
    """
    if type(value) is not int:
        raise TypeError("分配数值必须是内置整数")
    if not lower <= value <= upper:
        raise ValueError("分配数值超出范围")


def _uuid(value: UUID) -> None:
    """检查 UUID 值类型，不认证其业务来源。

    Args:
        value: 待检查身份值。
    Returns:
        合法时返回 None。
    Raises:
        TypeError: 输入不是严格 UUID。
    """
    if type(value) is not UUID:
        raise TypeError("分配身份必须是 UUID")


@dataclass(frozen=True, slots=True)
class CashBudget:
    """一个显式账户的可支用现金；来源须已扣除现有预留和义务。"""

    account_id: UUID
    currency: str
    available_minor: int

    def __post_init__(self) -> None:
        """校验账户、币种语法与现金范围。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段类型非法。
            ValueError: 币种语法非法或现金越界。
        """
        _uuid(self.account_id)
        _integer(self.available_minor, 0, MAX_MINOR_UNITS)
        if type(self.currency) is not str:
            raise TypeError("预算币种必须是字符串")
        if _CURRENCY.fullmatch(self.currency) is None:
            raise ValueError("预算币种必须是三位大写字母")


@dataclass(frozen=True, slots=True)
class AllocationTerms:
    """某证券行显式冻结的执行参数，不选择账户或解码市场策略。"""

    cash_account_id: UUID
    settled_available_quantity: int
    lot_size: int
    price: ExecutionPrice
    buy_fees: FeeSchedule
    sell_fees: FeeSchedule
    slippage_ppm: int

    def __post_init__(self) -> None:
        """校验执行参数类型、范围及报价和双方费用币种。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 身份、数值或嵌套值类型非法。
            ValueError: 数值越界或币种不一致。
        """
        _uuid(self.cash_account_id)
        _integer(self.settled_available_quantity, 0, MAX_MINOR_UNITS)
        _integer(self.lot_size, 1, MAX_MINOR_UNITS)
        _integer(self.slippage_ppm, 0, PPM_SCALE)
        if type(self.price) is not ExecutionPrice:
            raise TypeError("分配报价必须是 ExecutionPrice")
        if type(self.buy_fees) is not FeeSchedule or type(self.sell_fees) is not FeeSchedule:
            raise TypeError("双方费用必须是 FeeSchedule")
        if self.price.currency != self.buy_fees.currency or self.price.currency != self.sell_fees.currency:
            raise ValueError("分配报价与双方费用币种不一致")


@dataclass(frozen=True, slots=True)
class EligibleAllocationInput:
    """可执行证券行的当前已结算数量、策略目标与执行参数。"""

    line_ordinal: int
    security_id: UUID
    current_quantity: int
    requested_target_quantity: int
    terms: AllocationTerms

    def __post_init__(self) -> None:
        """校验数量及可卖余额不超过当前已结算数量。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 身份、数量或参数类型非法。
            ValueError: 数值越界或可卖余额大于当前数量。
        """
        _integer(self.line_ordinal, 0, MAX_MINOR_UNITS)
        _uuid(self.security_id)
        _integer(self.current_quantity, 0, MAX_MINOR_UNITS)
        _integer(self.requested_target_quantity, 0, MAX_MINOR_UNITS)
        if type(self.terms) is not AllocationTerms:
            raise TypeError("可执行行必须有 AllocationTerms")
        if self.terms.settled_available_quantity > self.current_quantity:
            raise ValueError("可卖余额不能超过当前已结算数量")


@dataclass(frozen=True, slots=True)
class IneligibleAllocationInput:
    """不具资格的完整集合成员；无目标、账户、报价或模型输入。"""

    line_ordinal: int
    security_id: UUID
    current_quantity: int

    def __post_init__(self) -> None:
        """校验序号、证券与当前数量，资格来源由外部 owner 核验。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 字段类型非法。
            ValueError: 序号或数量越界。
        """
        _integer(self.line_ordinal, 0, MAX_MINOR_UNITS)
        _uuid(self.security_id)
        _integer(self.current_quantity, 0, MAX_MINOR_UNITS)


AllocationInput: TypeAlias = EligibleAllocationInput | IneligibleAllocationInput


def _quantity_cap(
    line: EligibleAllocationInput,
) -> tuple[int, AllocationSide, tuple[AllocationConstraint, ...]]:
    """从显式目标计算整手及可卖数量约束。

    Args:
        line: 已校验可执行输入。
    Returns:
        现金分配前数量上界、请求方向及已有约束。
    Raises:
        ValueError: 下层整手函数发现非法数量。
    """
    delta = line.requested_target_quantity - line.current_quantity
    if delta == 0:
        return 0, AllocationSide.HOLD, (AllocationConstraint.UNCHANGED,)
    quantity = abs(round_lot_toward_zero(delta, line.terms.lot_size))
    limits: tuple[AllocationConstraint, ...] = ()
    if quantity < abs(delta):
        limits += (AllocationConstraint.LOT_ROUNDING,)
    side = AllocationSide.BUY if delta > 0 else AllocationSide.SELL
    if side is AllocationSide.SELL:
        available = round_lot_toward_zero(line.terms.settled_available_quantity, line.terms.lot_size)
        if available < quantity:
            quantity = available
            limits += (AllocationConstraint.SETTLED_LIMIT,)
    return quantity, side, limits


def _cash_ceiling(terms: AllocationTerms, quantity: int, side: AllocationSide) -> int:
    """计算已选方向的精确现金上限，不捕获计算错误。

    Args:
        terms: 已校验执行参数。
        quantity: 待计算的非负数量。
        side: BUY 或 SELL 方向。
    Returns:
        BUY 成交额加费用或 SELL 单独费用现金上限。
    Raises:
        ValueError: 方向或下层参数非法。
        ExecutionMathOverflowError: 执行数值不能表示为 M。
    """
    if side is AllocationSide.BUY:
        return buy_cash_ceiling(terms.buy_fees, quantity, terms.price, terms.slippage_ppm)
    if side is AllocationSide.SELL:
        return sell_fee_cash_ceiling(terms.sell_fees, quantity, terms.price, terms.slippage_ppm)
    raise ValueError("现金上限需要买卖方向")


@dataclass(frozen=True, slots=True)
class AllocationLine:
    """保留原输入的不可变分配结果；不是持久化行或执行凭证。"""

    input: AllocationInput
    target_quantity: int
    cash_ceiling_minor: int
    constraints: tuple[AllocationConstraint, ...]

    def __post_init__(self) -> None:
        """校验局部方向、整手、持仓、现金计算和约束顺序。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 输入、数量、现金或约束类型非法。
            ValueError: 输出超界、跨目标、非整手或局部关系不成立。
            ExecutionMathOverflowError: 非零输出的执行数值越界。
        """
        if type(self.input) not in (EligibleAllocationInput, IneligibleAllocationInput):
            raise TypeError("分配结果必须保留显式输入")
        _integer(self.target_quantity, 0, MAX_MINOR_UNITS)
        _integer(self.cash_ceiling_minor, 0, MAX_MINOR_UNITS)
        if type(self.constraints) is not tuple or any(
            type(item) is not AllocationConstraint for item in self.constraints
        ):
            raise TypeError("分配约束必须是封闭枚举元组")
        if isinstance(self.input, IneligibleAllocationInput):
            if self.target_quantity != self.input.current_quantity or self.cash_ceiling_minor != 0:
                raise ValueError("不具资格行不能产生新效果")
            if self.constraints != (AllocationConstraint.UNIT_INELIGIBLE,):
                raise ValueError("不具资格行必须具有唯一资格原因")
            return
        cap, requested_side, base = _quantity_cap(self.input)
        delta = self.delta_quantity
        quantity = abs(delta)
        if quantity > cap or quantity % self.input.terms.lot_size != 0:
            raise ValueError("分配数量超过整手或可卖上界")
        if (delta > 0 and requested_side is not AllocationSide.BUY) or (
            delta < 0 and requested_side is not AllocationSide.SELL
        ):
            raise ValueError("分配方向不能跨越请求目标")
        if quantity == cap:
            if self.constraints != base:
                raise ValueError("达到数量上界时约束不匹配")
        elif self.constraints not in (
            base + (AllocationConstraint.CASH_LIMIT,),
            base + (AllocationConstraint.EXECUTION_VALUE_LIMIT,),
        ):
            raise ValueError("部分分配必须具有唯一现金或数值原因")
        expected_cash = _cash_ceiling(self.input.terms, quantity, requested_side) if quantity else 0
        if self.cash_ceiling_minor != expected_cash:
            raise ValueError("分配现金与执行上限不一致")

    @property
    def delta_quantity(self) -> int:
        """返回相对原输入当前数量的有符号变化量。

        Args:
            无。
        Returns:
            目标减当前数量的整数。
        Raises:
            无；构造期已校验字段。
        """
        return self.target_quantity - self.input.current_quantity

    @property
    def side(self) -> AllocationSide:
        """由实际变化量派生方向，零变化为 HOLD。

        Args:
            无。
        Returns:
            封闭方向枚举。
        Raises:
            无；构造期已校验字段。
        """
        if self.delta_quantity > 0:
            return AllocationSide.BUY
        if self.delta_quantity < 0:
            return AllocationSide.SELL
        return AllocationSide.HOLD


def _validate_batch(
    lines: tuple[AllocationInput, ...],
    budgets: tuple[CashBudget, ...],
) -> dict[UUID, CashBudget]:
    """在分配前核对完整输入顺序、唯一性和所有账户币种关系。

    Args:
        lines: 已冻结顺序的完整输入元组。
        budgets: 显式账户预算元组。
    Returns:
        按账户身份索引的预算，不修改输入。
    Raises:
        TypeError: 集合或元素类型非法。
        ValueError: 序号、证券、账户唯一性或币种关系不成立。
    """
    if type(lines) is not tuple or type(budgets) is not tuple:
        raise TypeError("分配输入和预算必须是元组")
    accounts: dict[UUID, CashBudget] = {}
    for budget in budgets:
        if type(budget) is not CashBudget:
            raise TypeError("预算元素必须是 CashBudget")
        if budget.account_id in accounts:
            raise ValueError("分配账户重复")
        accounts[budget.account_id] = budget
    securities: set[UUID] = set()
    for ordinal, line in enumerate(lines):
        if type(line) not in (EligibleAllocationInput, IneligibleAllocationInput):
            raise TypeError("分配行必须使用显式资格分支")
        if line.line_ordinal != ordinal or line.security_id in securities:
            raise ValueError("分配行序号不连续或证券重复")
        securities.add(line.security_id)
        if isinstance(line, EligibleAllocationInput):
            account = accounts.get(line.terms.cash_account_id)
            if account is None or account.currency != line.terms.price.currency:
                raise ValueError("可执行行缺少同币种显式账户")
    return accounts


@dataclass(frozen=True, slots=True)
class BatchAllocation:
    """完整有序分配结果与全部账户余款；值构造不认证原始预算。"""

    lines: tuple[AllocationLine, ...]
    remaining_cash: tuple[CashBudget, ...]

    def __post_init__(self) -> None:
        """校验结果集合及每账户已分配加余款的数值范围。

        Args:
            无；使用构造字段。
        Returns:
            合法时返回 None。
        Raises:
            TypeError: 集合或元素类型非法。
            ValueError: 集合、账户关系或总额范围非法。
        """
        if type(self.lines) is not tuple:
            raise TypeError("分配结果必须是元组")
        if any(type(line) is not AllocationLine for line in self.lines):
            raise TypeError("分配结果元素必须是 AllocationLine")
        accounts = _validate_batch(tuple(line.input for line in self.lines), self.remaining_cash)
        totals = {key: value.available_minor for key, value in accounts.items()}
        for line in self.lines:
            if isinstance(line.input, EligibleAllocationInput):
                key = line.input.terms.cash_account_id
                totals[key] += line.cash_ceiling_minor
                if totals[key] > MAX_MINOR_UNITS:
                    raise ValueError("账户分配总额加余款超出范围")


def _candidate_cost(terms: AllocationTerms, quantity: int, side: AllocationSide) -> int | None:
    """仅将数量相关的执行数值溢出映射为不可行候选。

    Args:
        terms: 已预先验证有效价格带的执行参数。
        quantity: 候选整手数量。
        side: 请求买卖方向。
    Returns:
        可表示的现金上限，或计算越界时的 None。
    Raises:
        TypeError: 下层发现非法类型。
        ValueError: 下层发现非法值；不吞掉此类错误。
    """
    try:
        return _cash_ceiling(terms, quantity, side)
    except ExecutionMathOverflowError:
        return None


def _maximum_affordable(
    terms: AllocationTerms,
    side: AllocationSide,
    cap: int,
    cash: int,
) -> tuple[int, int, AllocationConstraint | None]:
    """二分选择给定账户余额可承担的最大整手数量。

    Args:
        terms: 已校验执行参数。
        side: BUY 或 SELL。
        cap: 整手和可卖余额约束后的数量上界。
        cash: 当前行可用的账户现金。
    Returns:
        所选数量、现金上限及可选的唯一现金或数值原因。
    Raises:
        ExecutionMathOverflowError: 正数量上界的价格带本身越界。
        ArithmeticError: 内部二分最大性不成立。
    """
    if cap == 0:
        return 0, 0, None
    # 价格带错误独立于候选数量，不能被二分当成现金不足吞掉。
    price_band(terms.price, terms.slippage_ppm)
    low, high = 0, cap // terms.lot_size
    while low < high:
        middle = (low + high + 1) // 2
        cost = _candidate_cost(terms, middle * terms.lot_size, side)
        if cost is not None and cost <= cash:
            low = middle
        else:
            high = middle - 1
    quantity = low * terms.lot_size
    selected_cash = _cash_ceiling(terms, quantity, side)
    if quantity == cap:
        return quantity, selected_cash, None
    successor = _candidate_cost(terms, quantity + terms.lot_size, side)
    if successor is None:
        return quantity, selected_cash, AllocationConstraint.EXECUTION_VALUE_LIMIT
    if successor <= cash:
        raise ArithmeticError("二分分配未取得最大可行数量")
    return quantity, selected_cash, AllocationConstraint.CASH_LIMIT


def _allocate_line(line: EligibleAllocationInput, cash: int) -> AllocationLine:
    """对已确定请求方向的一行选择数量并构造结果。

    Args:
        line: 可执行输入。
        cash: 显式账户当前可用预算。
    Returns:
        保留原输入与全部约束的结果。
    Raises:
        ExecutionMathOverflowError: 价格带本身非法。
        ValueError: 内部结果违反值不变量。
    """
    cap, side, limits = _quantity_cap(line)
    quantity, cost, limit = _maximum_affordable(line.terms, side, cap, cash)
    if limit is not None:
        limits += (limit,)
    target = line.current_quantity + quantity if side is AllocationSide.BUY else line.current_quantity - quantity
    return AllocationLine(line, target, cost, limits)


def allocate_baseline_v1(
    lines: tuple[AllocationInput, ...],
    cash_budgets: tuple[CashBudget, ...],
) -> BatchAllocation:
    """按完整冻结序列先卖出费用、后买入现金进行确定性分配。

    Args:
        lines: 完整连续且证券唯一的输入元组，不能提前过滤不具资格行。
        cash_budgets: 各显式账户独立的可支用现金，不能包含未来卖出收入。
    Returns:
        原序完整结果与原序全部账户余款；逐账户精确守恒。
    Raises:
        TypeError: 集合、元素或嵌套参数类型非法。
        ValueError: 顺序、账户、币种或输入关系非法。
        ExecutionMathOverflowError: 正数量上界的价格带本身越界。
        ArithmeticError: 内部最大性不成立。
    """
    accounts = _validate_batch(lines, cash_budgets)
    remaining = {key: value.available_minor for key, value in accounts.items()}
    results: dict[int, AllocationLine] = {}
    for line in lines:
        if isinstance(line, IneligibleAllocationInput):
            results[line.line_ordinal] = AllocationLine(
                line,
                line.current_quantity,
                0,
                (AllocationConstraint.UNIT_INELIGIBLE,),
            )
        elif line.requested_target_quantity == line.current_quantity:
            results[line.line_ordinal] = AllocationLine(
                line,
                line.current_quantity,
                0,
                (AllocationConstraint.UNCHANGED,),
            )
    # 所有卖出先占用独立费用现金；未来成交收入绝不回填 remaining。
    for side in (AllocationSide.SELL, AllocationSide.BUY):
        for line in lines:
            if not isinstance(line, EligibleAllocationInput):
                continue
            delta = line.requested_target_quantity - line.current_quantity
            if (side is AllocationSide.SELL and delta < 0) or (side is AllocationSide.BUY and delta > 0):
                account_id = line.terms.cash_account_id
                result = _allocate_line(line, remaining[account_id])
                remaining[account_id] -= result.cash_ceiling_minor
                results[line.line_ordinal] = result
    return BatchAllocation(
        tuple(results[ordinal] for ordinal in range(len(lines))),
        tuple(CashBudget(budget.account_id, budget.currency, remaining[budget.account_id]) for budget in cash_budgets),
    )
