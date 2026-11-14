"""完整基线分配的独立数值 oracle、账户守恒及严格值契约测试。"""

from dataclasses import FrozenInstanceError, replace
from decimal import Decimal
from fractions import Fraction
from math import ceil
from uuid import UUID

import pytest

from dayu.investment.domain.baseline_allocation import (
    BASELINE_ALLOCATION_RULE_V1,
    AllocationConstraint,
    AllocationInput,
    AllocationLine,
    AllocationSide,
    AllocationTerms,
    BatchAllocation,
    CashBudget,
    EligibleAllocationInput,
    IneligibleAllocationInput,
    allocate_baseline_v1,
)
from dayu.investment.domain.execution_math import (
    MAX_MINOR_UNITS,
    PPM_SCALE,
    ExecutionMathOverflowError,
    ExecutionPrice,
    FeeComponent,
    FeeRate,
    FeeSchedule,
)

ACCOUNT_A = UUID(int=1)
ACCOUNT_B = UUID(int=2)
USD = "USD"
EUR = "EUR"
ZERO = FeeSchedule(USD, ())
FEE = FeeSchedule(USD, (FeeComponent("fee", FeeRate(1, 10), FeeRate(1, 3), 1, 2, 5),))


def _terms(
    available: int = 0,
    lot: int = 1,
    price: int = 1,
    fees: FeeSchedule = ZERO,
    account: UUID = ACCOUNT_A,
    slippage: int = 0,
) -> AllocationTerms:
    """构造显式测试执行参数，不访问真实来源。

    Args:
        available: 已扣除不可卖数量的余额。
        lot: 整手单位。
        price: 整数参考价格。
        fees: 双方共用的测试费用策略。
        account: 测试账户。
        slippage: 整数滑点。
    Returns:
        合法执行参数。
    Raises:
        TypeError: 参数类型非法。
        ValueError: 参数越界或不一致。
    """
    return AllocationTerms(account, available, lot, ExecutionPrice(price, fees.currency), fees, fees, slippage)


def _line(ordinal: int, current: int, target: int, terms: AllocationTerms) -> EligibleAllocationInput:
    """构造证券身份随序号变化的测试输入。

    Args:
        ordinal: 行序号。
        current: 当前数量。
        target: 请求目标。
        terms: 显式执行参数。
    Returns:
        可执行测试输入。
    Raises:
        TypeError: 字段类型非法。
        ValueError: 数量或可卖关系非法。
    """
    return EligibleAllocationInput(ordinal, UUID(int=100 + ordinal), current, target, terms)


def _oracle_cost(schedule: FeeSchedule, quantity: int, price: int, slip: int, side: AllocationSide) -> int:
    """使用独立 Fraction 舍入计算测试成本，不调用生产费用函数。

    Args:
        schedule: 测试费率。
        quantity: 已枚举的数量。
        price: 参考价。
        slip: 滑点。
        side: 买卖方向。
    Returns:
        无 M 截断的数学成本。
    Raises:
        ZeroDivisionError: 构造不合法的分母时由 Fraction 抛出。
    """
    if quantity == 0:
        return 0
    notional = quantity * ceil(Fraction(price * (PPM_SCALE + slip), PPM_SCALE))
    fee = 0
    for component in schedule.components:
        raw = component.fixed_minor
        raw += ceil(Fraction(notional * component.notional_rate.numerator, component.notional_rate.denominator))
        raw += ceil(Fraction(quantity * component.quantity_rate.numerator, component.quantity_rate.denominator))
        charge = max(component.minimum_minor, raw)
        if component.maximum_minor is not None:
            charge = min(charge, component.maximum_minor)
        fee += charge
    return fee + (notional if side is AllocationSide.BUY else 0)


def test_sell_fees_precede_earlier_buyer_and_proceeds_are_not_funding() -> None:
    """验证后序卖出先扣独立费用，买入只能使用原预算余款。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 数量、费用优先级或账户守恒不成立。
    """
    fixed = FeeSchedule(USD, (FeeComponent("fixed", FeeRate(0, 1), FeeRate(0, 1), 3, 0, None),))
    buyer = _line(0, 0, 10, _terms(price=2))
    seller = _line(1, 10, 0, _terms(available=10, price=100, fees=fixed))
    excluded = IneligibleAllocationInput(2, UUID(int=102), 7)
    budget = CashBudget(ACCOUNT_A, USD, 10)
    result = allocate_baseline_v1((buyer, seller, excluded), (budget,))
    assert [line.target_quantity for line in result.lines] == [3, 0, 7]
    assert [line.cash_ceiling_minor for line in result.lines] == [6, 3, 0]
    assert [line.side for line in result.lines] == [AllocationSide.BUY, AllocationSide.SELL, AllocationSide.HOLD]
    assert result.lines[0].constraints == (AllocationConstraint.CASH_LIMIT,)
    assert result.lines[2].constraints == (AllocationConstraint.UNIT_INELIGIBLE,)
    assert result.remaining_cash == (CashBudget(ACCOUNT_A, USD, 1),)
    assert sum(line.cash_ceiling_minor for line in result.lines) + result.remaining_cash[0].available_minor == 10
    assert result == allocate_baseline_v1((buyer, seller, excluded), (budget,))
    assert budget.available_minor == 10
    assert BASELINE_ALLOCATION_RULE_V1 == "SELL_FEES_FIRST_FIXED_ACCOUNT_ORDINAL_V1"


def test_asymmetric_buy_sell_fee_routes_with_independent_expected_values() -> None:
    """以同币种非对称费用隔离买卖路由，错误交换任一策略均会失败。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 方向费率、最大可行数量、费用或账户余款不符。
    """
    buy_fees = FeeSchedule(USD, (FeeComponent("buy", FeeRate(0, 1), FeeRate(0, 1), 2, 0, None),))
    sell_fees = FeeSchedule(USD, (FeeComponent("sell", FeeRate(0, 1), FeeRate(0, 1), 5, 0, None),))
    buyer = _line(0, 0, 4, replace(_terms(price=2, fees=buy_fees), sell_fees=sell_fees))
    seller = _line(1, 4, 0, replace(_terms(available=4, price=7, fees=buy_fees), sell_fees=sell_fees))
    result = allocate_baseline_v1((buyer, seller), (CashBudget(ACCOUNT_A, USD, 10),))
    # SELL 先预留固定费5，剩5只允许 BUY 一单位：2*1+2=4。
    assert [line.target_quantity for line in result.lines] == [1, 0]
    assert [line.cash_ceiling_minor for line in result.lines] == [4, 5]
    assert result.lines[0].constraints == (AllocationConstraint.CASH_LIMIT,)
    assert result.lines[1].constraints == ()
    assert result.remaining_cash == (CashBudget(ACCOUNT_A, USD, 1),)
    assert _oracle_cost(buy_fees, 1, 2, 0, AllocationSide.BUY) == 4
    assert _oracle_cost(buy_fees, 2, 2, 0, AllocationSide.BUY) == 6
    assert _oracle_cost(sell_fees, 4, 7, 0, AllocationSide.SELL) == 5
    buy_only = allocate_baseline_v1((buyer,), (CashBudget(ACCOUNT_A, USD, 5),))
    assert (buy_only.lines[0].target_quantity, buy_only.lines[0].cash_ceiling_minor) == (1, 4)
    assert buy_only.remaining_cash[0].available_minor == 1
    sell_only = allocate_baseline_v1((replace(seller, line_ordinal=0),), (CashBudget(ACCOUNT_A, USD, 4),))
    assert (sell_only.lines[0].target_quantity, sell_only.lines[0].cash_ceiling_minor) == (4, 0)
    assert sell_only.lines[0].constraints == (AllocationConstraint.CASH_LIMIT,)
    assert sell_only.remaining_cash[0].available_minor == 4


def test_fixed_accounts_and_ordinal_cash_priority() -> None:
    """验证同币种不同账户隔离、买入原序与所有余款保留。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 出现合并账户、重排或丢失预算。
    """
    lines = (
        _line(0, 0, 10, _terms(price=2)),
        _line(1, 0, 10, _terms(price=2)),
        _line(2, 0, 10, _terms(price=1, account=ACCOUNT_B)),
    )
    budgets = (CashBudget(ACCOUNT_B, USD, 3), CashBudget(ACCOUNT_A, USD, 5), CashBudget(UUID(int=3), EUR, 4))
    result = allocate_baseline_v1(lines, budgets)
    assert [line.target_quantity for line in result.lines] == [2, 0, 3]
    assert [budget.available_minor for budget in result.remaining_cash] == [0, 1, 4]
    assert [budget.account_id for budget in result.remaining_cash] == [budget.account_id for budget in budgets]
    assert all(result.lines[index].input is lines[index] for index in range(len(lines)))


def test_tiny_grid_against_independent_brute_force_oracle() -> None:
    """枚举小整数域，用 Fraction 暴力最大值核对生产二分结果。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 整手、最大性、费用、方向或守恒不成立。
    """
    for current in (0, 5):
        for target in range(7):
            for available in (0, current):
                for lot in (1, 2, 3):
                    for price in (0, 1, 3):
                        for fee in (ZERO, FEE):
                            for slip in (0, 250_000):
                                for cash in (0, 1, 3, 7, 12):
                                    request = _line(
                                        0, current, target, _terms(available, lot, price, fee, slippage=slip)
                                    )
                                    result = allocate_baseline_v1((request,), (CashBudget(ACCOUNT_A, USD, cash),))
                                    selected = result.lines[0]
                                    side = AllocationSide.BUY if target > current else AllocationSide.SELL
                                    cap = abs(target - current) // lot * lot
                                    if target < current:
                                        cap = min(cap, available // lot * lot)
                                    feasible = [
                                        q
                                        for q in range(0, cap + 1, lot)
                                        if _oracle_cost(fee, q, price, slip, side) <= cash
                                    ]
                                    expected_q = max(feasible)
                                    expected_target = current + expected_q if target > current else current - expected_q
                                    assert selected.target_quantity == expected_target
                                    assert selected.cash_ceiling_minor == _oracle_cost(
                                        fee, expected_q, price, slip, side
                                    )
                                    assert (
                                        selected.cash_ceiling_minor + result.remaining_cash[0].available_minor == cash
                                    )
                                    assert abs(selected.delta_quantity) % lot == 0
                                    if expected_q < cap:
                                        assert _oracle_cost(fee, expected_q + lot, price, slip, side) > cash


@pytest.mark.parametrize(
    ("current", "target", "available", "lot", "expected", "limits"),
    [
        (101, 0, 100, 100, 1, (AllocationConstraint.LOT_ROUNDING,)),
        (101, 0, 99, 100, 101, (AllocationConstraint.LOT_ROUNDING, AllocationConstraint.SETTLED_LIMIT)),
        (10, 0, 4, 2, 6, (AllocationConstraint.SETTLED_LIMIT,)),
        (0, 1, 0, 2, 0, (AllocationConstraint.LOT_ROUNDING,)),
        (3, 3, 3, 2, 3, (AllocationConstraint.UNCHANGED,)),
    ],
)
def test_lot_settled_and_unchanged_reasons(
    current: int,
    target: int,
    available: int,
    lot: int,
    expected: int,
    limits: tuple[AllocationConstraint, ...],
) -> None:
    """核对整手残余、不可卖余额及零变化的准确原因。

    Args:
        current: 当前数量。
        target: 请求目标。
        available: 可卖数量。
        lot: 整手单位。
        expected: 预期可行目标。
        limits: 预期规范约束元组。
    Returns:
        无。
    Raises:
        AssertionError: 目标或原因不符。
    """
    result = allocate_baseline_v1(
        (_line(0, current, target, _terms(available, lot, price=0)),), (CashBudget(ACCOUNT_A, USD, 0),)
    )
    assert result.lines[0].target_quantity == expected
    assert result.lines[0].constraints == limits


def test_zero_price_minimum_and_max_quantity() -> None:
    """验证零价仍需费用、零费可在零现金下分配最大数量。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 零价被当缺失、除零或大数量未正确分配。
    """
    free = _line(0, 0, MAX_MINOR_UNITS, _terms(price=0))
    assert allocate_baseline_v1((free,), (CashBudget(ACCOUNT_A, USD, 0),)).lines[0].target_quantity == MAX_MINOR_UNITS
    charged = _line(0, 0, 10, _terms(price=0, fees=FEE))
    assert allocate_baseline_v1((charged,), (CashBudget(ACCOUNT_A, USD, 1),)).lines[0].side is AllocationSide.HOLD
    assert allocate_baseline_v1((charged,), (CashBudget(ACCOUNT_A, USD, 5),)).lines[0].target_quantity == 10


@pytest.mark.parametrize("selling", [False, True])
def test_quantity_dependent_overflow_is_distinct_from_cash(selling: bool) -> None:
    """验证不可信用的大额成交值成为数量上界而非现金不足。

    Args:
        selling: 是否使用卖出费用上限。
    Returns:
        无。
    Raises:
        AssertionError: 最大整手数量或原因不符。
    """
    current, target = (MAX_MINOR_UNITS, 0) if selling else (0, MAX_MINOR_UNITS)
    request = _line(0, current, target, _terms(available=current, price=2))
    result = allocate_baseline_v1((request,), (CashBudget(ACCOUNT_A, USD, MAX_MINOR_UNITS),))
    assert abs(result.lines[0].delta_quantity) == MAX_MINOR_UNITS // 2
    assert result.lines[0].constraints == (AllocationConstraint.EXECUTION_VALUE_LIMIT,)
    assert result.lines[0].cash_ceiling_minor == (0 if selling else MAX_MINOR_UNITS - 1)


def test_positive_cap_bad_band_raises_but_zero_cap_does_not_compute_band() -> None:
    """验证价格带错误优先于现金搜索，零上界保留已验收短路顺序。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 非零错误被吞掉或零上界误算价格带。
    """
    terms = _terms(price=MAX_MINOR_UNITS, slippage=PPM_SCALE)
    with pytest.raises(ExecutionMathOverflowError):
        allocate_baseline_v1((_line(0, 0, 1, terms),), (CashBudget(ACCOUNT_A, USD, 0),))
    for request in (_line(0, 0, 0, terms), _line(0, 0, 1, replace(terms, lot_size=2)), _line(0, 1, 0, terms)):
        assert allocate_baseline_v1((request,), (CashBudget(ACCOUNT_A, USD, 0),)).lines[0].delta_quantity == 0


def test_empty_and_ineligible_universe_retains_budgets() -> None:
    """验证空集合、无资格成员和未使用预算不会被过滤。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 集合或预算缺失。
    """
    budgets = (CashBudget(ACCOUNT_A, USD, 8),)
    assert allocate_baseline_v1((), budgets) == BatchAllocation((), budgets)
    excluded = IneligibleAllocationInput(0, UUID(int=100), 9)
    result = allocate_baseline_v1((excluded,), ())
    assert result.lines == (AllocationLine(excluded, 9, 0, (AllocationConstraint.UNIT_INELIGIBLE,)),)


@pytest.mark.parametrize("value", [True, 1.0, Decimal(1), "1", None])
def test_strict_integer_fields(value: int) -> None:
    """拒绝隐式数值转换，覆盖输入和输出数值入口。

    Args:
        value: pytest 注入的非法数值类型。
    Returns:
        无。
    Raises:
        AssertionError: 入口未抛出 TypeError。
    """
    request = _line(0, 0, 1, _terms())
    with pytest.raises(TypeError):
        CashBudget(ACCOUNT_A, USD, value)
    with pytest.raises(TypeError):
        _line(value, 0, 1, _terms())
    with pytest.raises(TypeError):
        _line(0, value, 1, _terms())
    with pytest.raises(TypeError):
        IneligibleAllocationInput(0, UUID(int=100), value)
    with pytest.raises(TypeError):
        replace(_terms(), lot_size=value)
    with pytest.raises(TypeError):
        AllocationLine(request, value, 1, ())
    with pytest.raises(TypeError):
        AllocationLine(request, 1, value, ())


@pytest.mark.parametrize("value", [-1, MAX_MINOR_UNITS + 1])
def test_numeric_range_fields(value: int) -> None:
    """拒绝 M 范围外的输入输出，不采用饱和或截断。

    Args:
        value: 越界数值。
    Returns:
        无。
    Raises:
        AssertionError: 入口未抛出 ValueError。
    """
    with pytest.raises(ValueError):
        CashBudget(ACCOUNT_A, USD, value)
    with pytest.raises(ValueError):
        _line(0, 0, value, _terms())
    with pytest.raises(ValueError):
        replace(_terms(), settled_available_quantity=value)
    with pytest.raises(ValueError):
        IneligibleAllocationInput(value, UUID(int=100), 0)


@pytest.mark.parametrize("currency", ["usd", "US", "ＵＳＤ", " USD", "USD\n"])
def test_budget_currency_syntax(currency: str) -> None:
    """严格检查币种语法，不修剪或规范化。

    Args:
        currency: 非法币种字符串。
    Returns:
        无。
    Raises:
        AssertionError: 非法币种未被拒绝。
    """
    with pytest.raises(ValueError):
        CashBudget(ACCOUNT_A, currency, 0)


@pytest.mark.parametrize("identity", ["account", 1, None])
def test_uuid_types(identity: UUID) -> None:
    """拒绝原始字符串或其他身份类型。

    Args:
        identity: pytest 注入的非 UUID。
    Returns:
        无。
    Raises:
        AssertionError: 非法身份未被拒绝。
    """
    with pytest.raises(TypeError):
        CashBudget(identity, USD, 0)
    with pytest.raises(TypeError):
        replace(_terms(), cash_account_id=identity)
    with pytest.raises(TypeError):
        EligibleAllocationInput(0, identity, 0, 0, _terms())


def test_nested_contracts_and_availability_relationship() -> None:
    """验证双方费用和报价币种、滑点、整手及可卖余额约束。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 非法局部值未被拒绝。
    """
    with pytest.raises(ValueError):
        _terms(lot=0)
    with pytest.raises(ValueError):
        _terms(slippage=PPM_SCALE + 1)
    with pytest.raises(ValueError):
        _line(0, 0, 0, _terms(available=1))
    with pytest.raises(ValueError):
        replace(_terms(), sell_fees=FeeSchedule(EUR, ()))
    with pytest.raises(ValueError):
        replace(_terms(), buy_fees=FeeSchedule(EUR, ()))


@pytest.mark.parametrize("terms", [None, 0, "terms"])
def test_exact_nested_terms_type(terms: AllocationTerms) -> None:
    """可执行输入不能通过缺失 terms 绕过执行参数校验。

    Args:
        terms: pytest 注入的非法参数对象。
    Returns:
        无。
    Raises:
        AssertionError: 非法 terms 未被拒绝。
    """
    with pytest.raises(TypeError):
        EligibleAllocationInput(0, UUID(int=100), 0, 0, terms)


@pytest.mark.parametrize("price", [None, 1, "price"])
def test_exact_price_type(price: ExecutionPrice) -> None:
    """报价必须使用显式值对象。

    Args:
        price: pytest 注入的非法报价。
    Returns:
        无。
    Raises:
        AssertionError: 非法报价未被拒绝。
    """
    with pytest.raises(TypeError):
        replace(_terms(), price=price)


@pytest.mark.parametrize("fees", [None, 1, "fees"])
def test_exact_fee_type(fees: FeeSchedule) -> None:
    """双方费用不能以裸值或缺失参数代替。

    Args:
        fees: pytest 注入的非法费用参数。
    Returns:
        无。
    Raises:
        AssertionError: 非法费用未被拒绝。
    """
    with pytest.raises(TypeError):
        replace(_terms(), buy_fees=fees)
    with pytest.raises(TypeError):
        replace(_terms(), sell_fees=fees)


@pytest.mark.parametrize("lines", [[], (None,), ("line",)])
def test_strict_batch_line_collection(lines: tuple[AllocationInput, ...]) -> None:
    """拒绝可变集合和非显式资格分支。

    Args:
        lines: pytest 注入的非法输入集合。
    Returns:
        无。
    Raises:
        AssertionError: 非法集合未被拒绝。
    """
    with pytest.raises(TypeError):
        allocate_baseline_v1(lines, ())


@pytest.mark.parametrize("budgets", [[], (None,), ("budget",)])
def test_strict_budget_collection(budgets: tuple[CashBudget, ...]) -> None:
    """拒绝可变预算集合和非法元素。

    Args:
        budgets: pytest 注入的非法预算集合。
    Returns:
        无。
    Raises:
        AssertionError: 非法预算未被拒绝。
    """
    with pytest.raises(TypeError):
        allocate_baseline_v1((), budgets)


def test_full_order_security_and_account_integrity_even_for_no_effect() -> None:
    """整批先验关系必须检查，零效果不能掩盖后行损坏。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 缺账户、重复或乱序未被拒绝。
    """
    zero = _line(0, 0, 0, _terms())
    budget = CashBudget(ACCOUNT_A, USD, 0)
    for budgets in ((), (CashBudget(ACCOUNT_A, EUR, 0),), (budget, budget)):
        with pytest.raises(ValueError):
            allocate_baseline_v1((zero,), budgets)
    for lines in (
        (replace(zero, line_ordinal=1),),
        (zero, replace(zero, line_ordinal=1)),
        (_line(1, 0, 0, _terms()), zero),
    ):
        with pytest.raises(ValueError):
            allocate_baseline_v1(lines, (budget,))
    with pytest.raises(ValueError):
        allocate_baseline_v1((zero, IneligibleAllocationInput(1, zero.security_id, 0)), (budget,))


def test_result_local_invariants_and_immutability() -> None:
    """直接构造结果也必须满足局部数量、费用与规范原因约束。

    Args:
        无。
    Returns:
        无。
    Raises:
        AssertionError: 非法输出被接受或不可变值被修改。
    """
    request = _line(0, 2, 6, _terms(available=2, lot=2))
    valid = AllocationLine(request, 6, 4, ())
    for target, cash, limits in (
        (7, 5, ()),
        (0, 2, ()),
        (4, 2, ()),
        (6, 3, ()),
        (4, 2, (AllocationConstraint.CASH_LIMIT, AllocationConstraint.CASH_LIMIT)),
        (6, 4, (AllocationConstraint.CASH_LIMIT,)),
        (2, 1, (AllocationConstraint.CASH_LIMIT,)),
    ):
        with pytest.raises(ValueError):
            AllocationLine(request, target, cash, limits)
    excluded = IneligibleAllocationInput(0, UUID(int=100), 3)
    with pytest.raises(ValueError):
        AllocationLine(excluded, 2, 0, (AllocationConstraint.UNIT_INELIGIBLE,))
    with pytest.raises(ValueError):
        AllocationLine(excluded, 3, 0, ())
    with pytest.raises(ValueError):
        BatchAllocation((valid,), (CashBudget(ACCOUNT_A, USD, MAX_MINOR_UNITS),))
    with pytest.raises(FrozenInstanceError):
        setattr(valid, "target_quantity", 0)


@pytest.mark.parametrize("input_line", [None, 1, "line"])
def test_result_input_types(input_line: AllocationInput) -> None:
    """结果必须保留显式输入分支。

    Args:
        input_line: pytest 注入的非法输入。
    Returns:
        无。
    Raises:
        AssertionError: 非法输入未被拒绝。
    """
    with pytest.raises(TypeError):
        AllocationLine(input_line, 0, 0, ())


@pytest.mark.parametrize("limits", [[], ("CASH_LIMIT",), (None,)])
def test_result_constraint_types(limits: tuple[AllocationConstraint, ...]) -> None:
    """结果约束只接受封闭枚举元组。

    Args:
        limits: pytest 注入的非法约束集合。
    Returns:
        无。
    Raises:
        AssertionError: 非法约束未被拒绝。
    """
    with pytest.raises(TypeError):
        AllocationLine(_line(0, 0, 0, _terms()), 0, 0, limits)


@pytest.mark.parametrize("lines", [[], (None,), ("line",)])
def test_result_collection_types(lines: tuple[AllocationLine, ...]) -> None:
    """批结果不得携带可变集合或未知行类型。

    Args:
        lines: pytest 注入的非法结果集合。
    Returns:
        无。
    Raises:
        AssertionError: 非法结果集合未被拒绝。
    """
    with pytest.raises(TypeError):
        BatchAllocation(lines, ())
