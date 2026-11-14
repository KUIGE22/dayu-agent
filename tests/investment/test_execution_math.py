"""整数执行计算的手算、独立有理数 oracle、边界与累计费用性质验证。"""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from decimal import Decimal, localcontext
from fractions import Fraction
from math import ceil

import pytest

from dayu.investment.domain.execution_math import (
    FEE_FORMULA_V1,
    MAX_MINOR_UNITS,
    PPM_SCALE,
    CumulativeExecution,
    ExecutionMathOverflowError,
    ExecutionPrice,
    FeeComponent,
    FeeIncrement,
    FeeRate,
    FeeSchedule,
    PriceBand,
    buy_cash_ceiling,
    cumulative_fee,
    incremental_fee,
    price_band,
    round_lot_toward_zero,
    sell_fee_cash_ceiling,
)


class _IntegerSubclass(int):
    """用于验证禁止整数子类进入纯计算契约。"""


def _minimum_schedule() -> FeeSchedule:
    """提供显式千分之二、最低五个最小单位的测试策略。

    Args:
        无。
    Returns:
        仅用于合成测试的不可变策略。
    Raises:
        无。
    """
    return FeeSchedule("USD", (FeeComponent("commission", FeeRate(2, 1000), FeeRate(0, 1), 0, 5, None),))


def _oracle(schedule: FeeSchedule, quantity: int, notional: int) -> int:
    """使用标准库 Fraction 与 ceil 独立计算累计收费参考值。

    Args:
        schedule: 合成策略。
        quantity: 累计数量。
        notional: 累计成交额。
    Returns:
        独立有理数运算得到的费用。
    Raises:
        无；测试仅传入合法且不越界的参考域。
    """
    if quantity == 0:
        return 0
    values: list[int] = []
    for component in schedule.components:
        raw = component.fixed_minor + ceil(
            Fraction(notional * component.notional_rate.numerator, component.notional_rate.denominator)
        )
        raw += ceil(Fraction(quantity * component.quantity_rate.numerator, component.quantity_rate.denominator))
        bounded = max(raw, component.minimum_minor)
        values.append(bounded if component.maximum_minor is None else min(bounded, component.maximum_minor))
    return sum(values)


@pytest.mark.parametrize(
    ("delta", "lot", "expected"),
    [
        (5, 3, 3),
        (-5, 3, -3),
        (2, 3, 0),
        (-2, 3, 0),
        (0, 1, 0),
        (MAX_MINOR_UNITS, MAX_MINOR_UNITS, MAX_MINOR_UNITS),
        (-MAX_MINOR_UNITS, MAX_MINOR_UNITS, -MAX_MINOR_UNITS),
    ],
)
def test_signed_lot_rounding(delta: int, lot: int, expected: int) -> None:
    """正负数量按明确手算向零舍入。

    Args:
        delta: 用例带符号数量。
        lot: 用例整手单位。
        expected: 手算预期值。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    assert round_lot_toward_zero(delta, lot) == expected


@pytest.mark.parametrize("value", [False, True, 1.0, Decimal("1"), "1", None, _IntegerSubclass(1)])
def test_strict_integer_types(value: int) -> None:
    """pytest 故意注入违约值；按被测静态整数契约标注参数。

    Args:
        value: pytest 注入的被测参数，包含有意违反静态契约的负例。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises(TypeError):
        FeeRate(value, 1)
    with pytest.raises(TypeError):
        FeeRate(0, value)
    with pytest.raises(TypeError):
        round_lot_toward_zero(value, 1)
    with pytest.raises(TypeError):
        round_lot_toward_zero(1, value)
    with pytest.raises(TypeError):
        ExecutionPrice(value, "USD")
    with pytest.raises(TypeError):
        cumulative_fee(FeeSchedule("USD", ()), value, 0)
    with pytest.raises(TypeError):
        cumulative_fee(FeeSchedule("USD", ()), 1, value)
    for ceiling in (buy_cash_ceiling, sell_fee_cash_ceiling):
        with pytest.raises(TypeError):
            ceiling(FeeSchedule("USD", ()), value, ExecutionPrice(0, "USD"), 0)
        with pytest.raises(TypeError):
            ceiling(FeeSchedule("USD", ()), 0, ExecutionPrice(0, "USD"), value)


@pytest.mark.parametrize("value", [-1, MAX_MINOR_UNITS + 1])
def test_unsigned_range(value: int) -> None:
    """金额、数量、费率和费用字段都不能静默截断。

    Args:
        value: pytest 注入的被测参数，包含有意违反静态契约的负例。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises(ValueError):
        FeeRate(value, 1)
    with pytest.raises(ValueError):
        ExecutionPrice(value, "USD")
    with pytest.raises(ValueError):
        cumulative_fee(FeeSchedule("USD", ()), value, 0)
    with pytest.raises(ValueError):
        cumulative_fee(FeeSchedule("USD", ()), 1, value)
    with pytest.raises(ValueError):
        CumulativeExecution(1, 0, value)
    with pytest.raises(ValueError):
        FeeIncrement(value, 0)
    with pytest.raises(ValueError):
        FeeComponent("x", FeeRate(0, 1), FeeRate(0, 1), value, 0, None)


@pytest.mark.parametrize("value", [0, -1, MAX_MINOR_UNITS + 1])
def test_positive_denominator_and_lot(value: int) -> None:
    """分母与整手单位均必须为正且可表示。

    Args:
        value: pytest 注入的被测参数，包含有意违反静态契约的负例。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises(ValueError):
        FeeRate(0, value)
    with pytest.raises(ValueError):
        round_lot_toward_zero(1, value)


@pytest.mark.parametrize("value", [-MAX_MINOR_UNITS - 1, MAX_MINOR_UNITS + 1])
def test_signed_delta_range(value: int) -> None:
    """带符号变化量不越过对称 M 边界。

    Args:
        value: pytest 注入的被测参数，包含有意违反静态契约的负例。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises(ValueError):
        round_lot_toward_zero(value, 1)


@pytest.mark.parametrize("currency", ["usd", "US", "USDD", " USD", "USD\n", "人民币"])
def test_currency_syntax(currency: str) -> None:
    """币种仅接受明确三位 ASCII 大写语法。

    Args:
        currency: 用例币种，包含格式和类型负例。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises(ValueError):
        ExecutionPrice(0, currency)


@pytest.mark.parametrize("currency", [None, 1, False])
def test_currency_type(currency: str) -> None:
    """币种对象不得被隐式字符串化。

    Args:
        currency: 用例币种，包含格式和类型负例。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises(TypeError):
        FeeSchedule(currency, ())


@pytest.mark.parametrize("key", ["", "a" * 49, "税", "fée"])
def test_component_key_syntax(key: str) -> None:
    """费用组件键不接受重复身份的格式变体。

    Args:
        key: 用例费用标签，按原始字符验证。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises(ValueError):
        FeeComponent(key, FeeRate(0, 1), FeeRate(0, 1), 0, 0, None)


@pytest.mark.parametrize("key", ["stamp:tax", "fee key", "fee\n", "\x00", "\x7f", " " * 48, "x.y-1"])
def test_full_ascii_component_keys_are_preserved(key: str) -> None:
    """合法 ASCII 标签按原值保留，不增加计划之外的 token 限制。

    Args:
        key: 用例费用标签，按原始字符验证。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    component = FeeComponent(key, FeeRate(0, 1), FeeRate(0, 1), 0, 0, None)
    assert component.component_key == key
    assert cumulative_fee(FeeSchedule("USD", (component,)), 1, 0) == 0


@pytest.mark.parametrize("key", [None, 1])
def test_component_key_type(key: str) -> None:
    """非字符串费用键直接拒绝。

    Args:
        key: 用例费用标签，按原始字符验证。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises(TypeError):
        FeeComponent(key, FeeRate(0, 1), FeeRate(0, 1), 0, 0, None)


@pytest.mark.parametrize("rate", [None, 1, (1, 2)])
def test_component_requires_typed_rates(rate: FeeRate) -> None:
    """两个费率字段都必须由明确值类型构造。

    Args:
        rate: 用例费率对象，包含有意违约输入。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises(TypeError):
        FeeComponent("x", rate, FeeRate(0, 1), 0, 0, None)
    with pytest.raises(TypeError):
        FeeComponent("x", FeeRate(0, 1), rate, 0, 0, None)


def test_component_and_schedule_constraints() -> None:
    """显式最低费、封顶、集合不可变与组件身份必须一致。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises(ValueError):
        FeeComponent("x", FeeRate(0, 1), FeeRate(0, 1), 0, 5, 4)
    component = FeeComponent("x", FeeRate(0, 1), FeeRate(0, 1), 0, 0, 0)
    with pytest.raises(ValueError):
        FeeSchedule("USD", (component, component))
    assert cumulative_fee(FeeSchedule("USD", (component,)), 1, 0) == 0
    with pytest.raises(FrozenInstanceError):
        setattr(component, "fixed_minor", 1)


@pytest.mark.parametrize("components", [[], None, "x"])
def test_schedule_requires_tuple(components: tuple[FeeComponent, ...]) -> None:
    """错误的可变集合或原始载荷不能进入不可变策略。

    Args:
        components: 用例组件集合，包含有意违约输入。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises(TypeError):
        FeeSchedule("USD", components)


@pytest.mark.parametrize("component", [None, 1, "x"])
def test_schedule_requires_components(component: FeeComponent) -> None:
    """元组内容也必须是校验过的费用组件。

    Args:
        component: 用例组件对象，包含有意违约输入。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises(TypeError):
        FeeSchedule("USD", (component,))


def test_public_result_value_constraints() -> None:
    """结果和历史值对象保持字段范围与组合约束。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises(ValueError):
        PriceBand(2, 1, "USD")
    with pytest.raises(ValueError):
        CumulativeExecution(0, 1, 0)
    with pytest.raises(ValueError):
        CumulativeExecution(0, 0, 1)
    with pytest.raises(ValueError):
        FeeIncrement(0, 1)
    assert PriceBand(0, MAX_MINOR_UNITS, "USD").upper_minor == MAX_MINOR_UNITS


@pytest.mark.parametrize(
    ("price", "slip", "lower", "upper"),
    [(101, 10000, 99, 103), (100, 10000, 99, 101), (7, 0, 7, 7), (3, PPM_SCALE, 0, 6), (0, PPM_SCALE, 0, 0)],
)
def test_price_band_vectors(price: int, slip: int, lower: int, upper: int) -> None:
    """向外舍入的两端使用手算向量。

    Args:
        price: 用例价格或价格对象。
        slip: 用例滑点参数。
        lower: 手算价格下界。
        upper: 手算价格上界。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    assert price_band(ExecutionPrice(price, "USD"), slip) == PriceBand(lower, upper, "USD")


@pytest.mark.parametrize("slip", [-1, PPM_SCALE + 1])
def test_slippage_range_and_zero_order_validation(slip: int) -> None:
    """无效果早退也不能掩盖非法滑点。

    Args:
        slip: 用例滑点参数。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises(ValueError):
        price_band(ExecutionPrice(1, "USD"), slip)
    for ceiling in (buy_cash_ceiling, sell_fee_cash_ceiling):
        with pytest.raises(ValueError):
            ceiling(FeeSchedule("USD", ()), 0, ExecutionPrice(1, "USD"), slip)


def test_price_band_overflow_is_not_zero_quantity_overflow() -> None:
    """Q0 不产生价格带，但直接价格带与正 Q 仍严格检查溢出。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    price = ExecutionPrice(MAX_MINOR_UNITS, "USD")
    schedule = FeeSchedule("USD", ())
    with pytest.raises(ExecutionMathOverflowError):
        price_band(price, PPM_SCALE)
    for ceiling in (buy_cash_ceiling, sell_fee_cash_ceiling):
        assert ceiling(schedule, 0, price, PPM_SCALE) == 0
        with pytest.raises(ExecutionMathOverflowError):
            ceiling(schedule, 1, price, PPM_SCALE)


@pytest.mark.parametrize("price", [None, 1, (1, "USD")])
def test_price_object_is_required(price: ExecutionPrice) -> None:
    """零数量也不允许错误的价格对象通过。

    Args:
        price: 用例价格或价格对象。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises(TypeError):
        price_band(price, 0)
    for ceiling in (buy_cash_ceiling, sell_fee_cash_ceiling):
        with pytest.raises(TypeError):
            ceiling(FeeSchedule("USD", ()), 0, price, 0)


@pytest.mark.parametrize("schedule", [None, 1, ()])
def test_schedule_object_is_required(schedule: FeeSchedule) -> None:
    """错误或未知策略对象不能退回零费用。

    Args:
        schedule: 用例显式参数。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises(TypeError):
        cumulative_fee(schedule, 0, 0)
    for ceiling in (buy_cash_ceiling, sell_fee_cash_ceiling):
        with pytest.raises(TypeError):
            ceiling(schedule, 0, ExecutionPrice(0, "USD"), 0)


def test_currency_mismatch_even_at_zero_quantity() -> None:
    """金额币种不符不能由 NO_EFFECT 或汇率假定掩盖。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    for ceiling in (buy_cash_ceiling, sell_fee_cash_ceiling):
        for quantity in (0, 1):
            with pytest.raises(ValueError):
                ceiling(FeeSchedule("CNY", ()), quantity, ExecutionPrice(1, "USD"), 0)


def test_cumulative_fee_literal_vectors() -> None:
    """最低费用只在累计基数计算，零价仍可能产生费用。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    schedule = _minimum_schedule()
    assert FEE_FORMULA_V1 == "CUMULATIVE_AFFINE_CEILING_V1"
    assert cumulative_fee(schedule, 0, 0) == 0
    assert cumulative_fee(schedule, 1, 0) == 5
    assert cumulative_fee(schedule, 1, 100) == 5
    assert cumulative_fee(schedule, 30, 3000) == 6
    assert cumulative_fee(FeeSchedule("USD", ()), MAX_MINOR_UNITS, MAX_MINOR_UNITS) == 0
    with pytest.raises(ValueError):
        cumulative_fee(schedule, 0, 1)


def test_component_rounding_and_caps_against_fraction() -> None:
    """两个有理数部分分别向上舍入，封顶后保持精确单调。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    schedule = FeeSchedule(
        "USD",
        (
            FeeComponent("commission", FeeRate(1, 3), FeeRate(1, 7), 2, 4, 10),
            FeeComponent("tax", FeeRate(1, 100), FeeRate(0, 1), 0, 0, None),
        ),
    )
    for quantity in range(1, 15):
        previous = 0
        for notional in range(40):
            fee = cumulative_fee(schedule, quantity, notional)
            assert fee == _oracle(schedule, quantity, notional)
            assert fee >= previous
            previous = fee
    assert cumulative_fee(FeeSchedule("USD", (schedule.components[0],)), 2, 1) == 4
    assert cumulative_fee(FeeSchedule("USD", (schedule.components[0],)), 8, 22) == 10


def test_partial_fill_fees_telescope_and_replay() -> None:
    """部分成交最低费只收一次，同累计点重放不增加收费。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    schedule = _minimum_schedule()
    previous = CumulativeExecution(0, 0, 0)
    increments: list[int] = []
    for quantity, notional, expected_increment in [(1, 100, 5), (2, 200, 0), (30, 3000, 1), (30, 3000, 0)]:
        result = incremental_fee(schedule, previous, quantity, notional)
        assert result.incremental_fee_minor == expected_increment
        increments.append(result.incremental_fee_minor)
        previous = CumulativeExecution(quantity, notional, result.cumulative_fee_minor)
    assert sum(increments) == cumulative_fee(schedule, 30, 3000) == 6
    assert incremental_fee(schedule, CumulativeExecution(1, 0, 5), 2, 0) == FeeIncrement(5, 0)


@pytest.mark.parametrize(
    ("previous", "quantity", "notional"),
    [
        (CumulativeExecution(1, 10, 0), 2, 20),
        (CumulativeExecution(2, 20, 5), 1, 20),
        (CumulativeExecution(2, 20, 5), 3, 19),
        (CumulativeExecution(2, 20, 5), 2, 21),
    ],
)
def test_incremental_rejects_bad_or_regressing_history(
    previous: CumulativeExecution, quantity: int, notional: int
) -> None:
    """累计收费校验拒绝损坏前态、回退与同数量改金额。

    Args:
        previous: 待核对的累计前态。
        quantity: 用例累计数量。
        notional: 用例累计成交额。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises(ValueError):
        incremental_fee(_minimum_schedule(), previous, quantity, notional)


@pytest.mark.parametrize("previous", [None, 1, ()])
def test_incremental_requires_previous_type(previous: CumulativeExecution) -> None:
    """原累计历史必须使用完整显式值对象。

    Args:
        previous: 待核对的累计前态。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises(TypeError):
        incremental_fee(_minimum_schedule(), previous, 1, 0)


def test_intermediate_precision_and_final_overflow() -> None:
    """巨大中间整数可由封顶收回，最终金额越界不能截断。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    component = FeeComponent("capped", FeeRate(MAX_MINOR_UNITS, 1), FeeRate(MAX_MINOR_UNITS, 1), MAX_MINOR_UNITS, 0, 10)
    with localcontext() as context:
        context.prec = 2
        assert cumulative_fee(FeeSchedule("USD", (component,)), MAX_MINOR_UNITS, MAX_MINOR_UNITS) == 10
    huge = FeeComponent("first", FeeRate(0, 1), FeeRate(0, 1), MAX_MINOR_UNITS, 0, None)
    other = FeeComponent("second", FeeRate(0, 1), FeeRate(0, 1), 1, 0, None)
    with pytest.raises(ExecutionMathOverflowError):
        cumulative_fee(FeeSchedule("USD", (huge, other)), 1, 0)
    assert buy_cash_ceiling(FeeSchedule("USD", ()), 1, ExecutionPrice(MAX_MINOR_UNITS, "USD"), 0) == MAX_MINOR_UNITS
    fee_one = FeeSchedule("USD", (other,))
    with pytest.raises(ExecutionMathOverflowError):
        buy_cash_ceiling(fee_one, 1, ExecutionPrice(MAX_MINOR_UNITS, "USD"), 0)
    assert sell_fee_cash_ceiling(fee_one, 1, ExecutionPrice(MAX_MINOR_UNITS, "USD"), 0) == 1
    for ceiling in (buy_cash_ceiling, sell_fee_cash_ceiling):
        with pytest.raises(ExecutionMathOverflowError):
            ceiling(FeeSchedule("USD", ()), 2, ExecutionPrice(MAX_MINOR_UNITS, "USD"), 0)


def test_buy_and_sell_resource_ceiling_vectors() -> None:
    """BUY覆盖最高成交额及费用；SELL仅计算独立费用现金。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    schedule = _minimum_schedule()
    price = ExecutionPrice(100, "USD")
    assert buy_cash_ceiling(schedule, 10, price, 10000) == 1015
    assert sell_fee_cash_ceiling(schedule, 10, price, 10000) == 5
    for ceiling in (buy_cash_ceiling, sell_fee_cash_ceiling):
        assert ceiling(schedule, 0, price, 10000) == 0
        assert ceiling(schedule, 10, ExecutionPrice(0, "USD"), 10000) == 5


def test_cumulative_fee_ceiling_property_grid() -> None:
    """独立价格带参考值和累计子集网格验证费用与现金上界。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        BaseException: 实际行为不满足断言或 pytest 预期异常检查。
    """
    schedule = FeeSchedule("USD", (FeeComponent("fee", FeeRate(7, 100), FeeRate(1, 3), 1, 2, 30),))
    for reference in (0, 1, 11, 101):
        for slip in (0, 1, 12345, PPM_SCALE):
            upper = ceil(Fraction(reference * (PPM_SCALE + slip), PPM_SCALE))
            for ordered in (1, 2, 5):
                fee_ceiling = sell_fee_cash_ceiling(schedule, ordered, ExecutionPrice(reference, "USD"), slip)
                cash_ceiling = buy_cash_ceiling(schedule, ordered, ExecutionPrice(reference, "USD"), slip)
                assert fee_ceiling == _oracle(schedule, ordered, ordered * upper)
                for quantity in range(ordered + 1):
                    for notional in {0, quantity * upper // 2, quantity * upper}:
                        actual_fee = _oracle(schedule, quantity, notional)
                        assert cumulative_fee(schedule, quantity, notional) == actual_fee
                        assert actual_fee <= fee_ceiling
                        assert notional + actual_fee <= cash_ceiling
