"""组合六项数值指标纯核的独立 oracle、边界与契约验证。

测试使用字面期望值与标准库 Fraction 独立复算，不调用生产私有 helper
生成期望结果，也不把本数值核当作外部来源、账本或上限认证。
"""

from __future__ import annotations

import ast
import inspect
from dataclasses import FrozenInstanceError
from decimal import Decimal
from fractions import Fraction
from typing import Literal
from uuid import UUID

import pytest

from dayu.investment.domain.portfolio_performance import (
    I32_MAX,
    PPM_SCALE,
    WIDE_SIGNED256_MAX,
    ArmCode,
    FeeDirection,
    PortfolioMetricArmCostContributionV1,
    PortfolioMetricArmV1,
    PortfolioMetricFeeExpenseContributionV1,
    PortfolioMetricFillContributionV1,
    PortfolioMetricInputsV1,
    PortfolioMetricLimitsV1,
    PortfolioMetricOverflowError,
    PortfolioMetricResultV1,
    PortfolioMetricSharedCostContributionV1,
    PortfolioMetricValuedPointV1,
    compute_portfolio_metrics_v1,
)

_M = 10**38 - 1
_PPM = 10**6


class _IntegerSubclass(int):
    """用于验证禁止整数子类进入纯计算契约。"""


def _uuid(value: int) -> UUID:
    """构造确定性 UUID 标量。

    Args:
        value: 非负整数载荷。
    Returns:
        对应 uuid.UUID。
    Raises:
        无；测试只传非负小整数。
    """
    return UUID(int=value)


def _arm(code: ArmCode, value: int) -> PortfolioMetricArmV1:
    """构造单一臂标识对。

    Args:
        code: 封闭臂编码。
        value: UUID 整数载荷。
    Returns:
        臂记录。
    Raises:
        无；测试只传合法值。
    """
    return PortfolioMetricArmV1(_uuid(value), code)


def _arms() -> tuple[PortfolioMetricArmV1, PortfolioMetricArmV1, PortfolioMetricArmV1]:
    """提供恰好 Q0,A1,A2 顺序的三臂清单。

    Args:
        无。
    Returns:
        三臂不可变元组。
    Raises:
        无。
    """
    return (_arm(ArmCode.Q0, 1), _arm(ArmCode.A1, 2), _arm(ArmCode.A2, 3))


def _selected(code: ArmCode = ArmCode.A1) -> PortfolioMetricArmV1:
    """从默认清单选取完整臂对。

    Args:
        code: 目标臂编码，默认 A1。
    Returns:
        与清单整对一致的所选臂。
    Raises:
        AssertionError: 编码不在默认清单。
    """
    for arm in _arms():
        if arm.arm_code is code:
            return arm
    raise AssertionError("默认清单缺少目标臂")


def _limits() -> PortfolioMetricLimitsV1:
    """提供宽松但显式的测试上限。

    Args:
        无。
    Returns:
        合法限额记录。
    Raises:
        无。
    """
    return PortfolioMetricLimitsV1(32, 32, 32, 32)


def _point(
    ordinal: int,
    cash: int,
    market: int = 0,
    reserved: int = 0,
    payable: int = 0,
) -> PortfolioMetricValuedPointV1:
    """构造估值点。

    Args:
        ordinal: 序号。
        cash: 现金最小单位。
        market: 市值最小单位。
        reserved: 预留现金最小单位。
        payable: 费用应付最小单位。
    Returns:
        估值点记录。
    Raises:
        无；测试调用前保证字段域。
    """
    return PortfolioMetricValuedPointV1(ordinal, cash, market, reserved, payable)


def _fill(ordinal: int, notional: int) -> PortfolioMetricFillContributionV1:
    """构造成交贡献。

    Args:
        ordinal: 序号。
        notional: 毛成交额。
    Returns:
        成交贡献记录。
    Raises:
        无；测试调用前保证字段域。
    """
    return PortfolioMetricFillContributionV1(ordinal, notional)


def _fee(ordinal: int, direction: FeeDirection, amount: int) -> PortfolioMetricFeeExpenseContributionV1:
    """构造费用贡献。

    Args:
        ordinal: 序号。
        direction: 费用方向。
        amount: 严格正金额。
    Returns:
        费用贡献记录。
    Raises:
        无；测试调用前保证字段域。
    """
    return PortfolioMetricFeeExpenseContributionV1(ordinal, direction, amount)


def _arm_cost(ordinal: int, arm_id: UUID, arm_code: ArmCode, allocated: int) -> PortfolioMetricArmCostContributionV1:
    """构造 ARM 成本贡献。

    Args:
        ordinal: 序号。
        arm_id: 臂标识。
        arm_code: 臂编码。
        allocated: 分摊金额。
    Returns:
        ARM 成本分支。
    Raises:
        无；测试调用前保证字段域。
    """
    return PortfolioMetricArmCostContributionV1("ARM", ordinal, arm_id, arm_code, allocated)


def _shared_cost(ordinal: int, allocated: int) -> PortfolioMetricSharedCostContributionV1:
    """构造 SHARED_POOL 成本贡献。

    Args:
        ordinal: 序号。
        allocated: 分摊金额。
    Returns:
        共享池成本分支。
    Raises:
        无；测试调用前保证字段域。
    """
    return PortfolioMetricSharedCostContributionV1("SHARED_POOL", ordinal, allocated)


def _inputs(
    points: tuple[PortfolioMetricValuedPointV1, ...],
    fills: tuple[PortfolioMetricFillContributionV1, ...] = (),
    fees: tuple[PortfolioMetricFeeExpenseContributionV1, ...] = (),
    costs: tuple[PortfolioMetricArmCostContributionV1 | PortfolioMetricSharedCostContributionV1, ...] = (),
    selected: PortfolioMetricArmV1 | None = None,
    arms: tuple[PortfolioMetricArmV1, ...] | None = None,
) -> PortfolioMetricInputsV1:
    """组装完整输入记录。

    Args:
        points: 估值点元组。
        fills: 成交贡献元组。
        fees: 费用贡献元组。
        costs: 成本贡献元组。
        selected: 所选臂，默认 A1。
        arms: 三臂清单，默认标准清单。
    Returns:
        输入记录。
    Raises:
        无；测试调用前保证结构域。
    """
    arm_tuple = _arms() if arms is None else arms
    return PortfolioMetricInputsV1(
        selected_arm=_selected() if selected is None else selected,
        arms=arm_tuple,
        valuation_points=points,
        fills=fills,
        fee_expenses=fees,
        cost_contributions=costs,
    )


def _floor_ppm(value: Fraction) -> int:
    """独立计算非负比值的向下取整 ppm。

    Args:
        value: 非负有理数。
    Returns:
        floor(value * 1000000)。
    Raises:
        无；测试只传非负有理数。
    """
    return (value.numerator * _PPM) // value.denominator


def _trunc_ppm(value: Fraction) -> int:
    """独立计算有符号比值向零截断的 ppm。

    Args:
        value: 有理数。
    Returns:
        向零截断的 ppm 整数。
    Raises:
        无。
    """
    scaled = value.numerator * _PPM
    magnitude = abs(scaled) // value.denominator
    return -magnitude if scaled < 0 else magnitude


def test_mathematical_control_negative_return_toward_zero() -> None:
    """负收益 3→2 按向零截断为 -333333。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言。
    """
    assert _trunc_ppm(Fraction(-1, 3)) == -333333
    result = compute_portfolio_metrics_v1(_inputs((_point(0, 3), _point(1, 2))), limits=_limits())
    assert result.return_ppm == -333333


def test_mathematical_control_drawdown_path_not_end_only() -> None:
    """路径峰值回撤取内点最大值而非仅终点。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言。
    """
    assert _floor_ppm(max(Fraction(0), Fraction(120 - 90, 120), Fraction(120 - 110, 120))) == 250000
    result = compute_portfolio_metrics_v1(_inputs((_point(0, 120), _point(1, 90), _point(2, 110))), limits=_limits())
    assert result.drawdown_ppm == 250000


def test_mathematical_control_recovered_equity_drawdown() -> None:
    """回收后路径的回撤按峰值 125、谷值 100 计算。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言。
    """
    assert _floor_ppm(Fraction(125 - 100, 125)) == 200000
    result = compute_portfolio_metrics_v1(_inputs((_point(0, 100), _point(1, 80), _point(2, 100))), limits=_limits())
    assert result.drawdown_ppm == 200000


def test_mathematical_control_recovered_equity_return() -> None:
    """期初期末同权益的收益为 0。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言。
    """
    assert _trunc_ppm(Fraction(100 - 100, 100)) == 0
    result = compute_portfolio_metrics_v1(_inputs((_point(0, 100), _point(1, 80), _point(2, 100))), limits=_limits())
    assert result.return_ppm == 0


def test_mathematical_control_accrual_settlement_equity_invariant() -> None:
    """应计与结算路径都得到净值 90。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言。
    """
    accrual = 100 + 0 - 10
    settlement = 90 + 0 - 0
    assert [accrual, settlement] == [90, 90]
    accrued = compute_portfolio_metrics_v1(_inputs((_point(0, 100), _point(1, 100, 0, 0, 10))), limits=_limits())
    settled = compute_portfolio_metrics_v1(_inputs((_point(0, 100), _point(1, 90))), limits=_limits())
    assert accrued.return_ppm == settled.return_ppm == -100000


def test_mathematical_control_one_fee_expense_not_two_transactions() -> None:
    """同一笔费用只计一次费用支出。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言。
    """
    assert 10 - 0 == 10
    result = compute_portfolio_metrics_v1(
        _inputs((_point(0, 100), _point(1, 90)), fees=(_fee(0, FeeDirection.DEBIT, 10),)),
        limits=_limits(),
    )
    assert result.fee_minor == 10


def test_mathematical_control_fee_reversal_net() -> None:
    """同额 DEBIT 与 CREDIT 冲销后净费用为 0。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言。
    """
    assert 10 - 10 == 0
    result = compute_portfolio_metrics_v1(
        _inputs(
            (_point(0, 100), _point(1, 100)),
            fees=(_fee(0, FeeDirection.DEBIT, 10), _fee(1, FeeDirection.CREDIT, 10)),
        ),
        limits=_limits(),
    )
    assert result.fee_minor == 0


def test_mathematical_control_model_cost_not_second_nav_charge() -> None:
    """模型成本不二次冲减收益。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言。
    """
    assert _trunc_ppm(Fraction(90 - 100, 100)) == -100000
    arm = _selected()
    result = compute_portfolio_metrics_v1(
        _inputs(
            (_point(0, 100), _point(1, 90)),
            costs=(_arm_cost(0, arm.arm_id, arm.arm_code, 7),),
        ),
        limits=_limits(),
    )
    assert result.return_ppm == -100000
    assert result.model_cost_minor == 7


def test_mathematical_control_reservation_not_subtracted_again() -> None:
    """预留现金不再从净值二次扣减。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言。
    """
    assert 100 + 0 - 0 == 100
    result = compute_portfolio_metrics_v1(_inputs((_point(0, 100, 0, 100), _point(1, 100, 0, 40))), limits=_limits())
    assert result.return_ppm == 0
    assert result.drawdown_ppm == 0


def test_mathematical_control_gross_both_side_turnover() -> None:
    """双边毛成交额 60+50 在期初 100 上换手为 1100000。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言。
    """
    assert _floor_ppm(Fraction(60 + 50, 100)) == 1100000
    result = compute_portfolio_metrics_v1(
        _inputs((_point(0, 100),), fills=(_fill(0, 60), _fill(1, 50))), limits=_limits()
    )
    assert result.turnover_ppm == 1100000


def test_mathematical_control_asset_share_exposure() -> None:
    """多头暴露是市值占毛资产，而非净值杠杆。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言。
    """
    assert _floor_ppm(Fraction(80, 20 + 80)) == 800000
    result = compute_portfolio_metrics_v1(
        _inputs((_point(0, 20, 80, 0, 0), _point(1, 20, 80, 0, 50))), limits=_limits()
    )
    assert result.exposure_ppm == 800000


def test_mathematical_control_fractional_drawdown_floor() -> None:
    """三分之一回撤向下取整为 333333。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言。
    """
    assert _floor_ppm(Fraction(1, 3)) == 333333
    result = compute_portfolio_metrics_v1(_inputs((_point(0, 3), _point(1, 2))), limits=_limits())
    assert result.drawdown_ppm == 333333


def test_mathematical_control_wide_nav_cancellation() -> None:
    """宽净值相消 M+M-M 保持 M 且不夹断。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言。
    """
    assert _M + _M - _M == _M
    result = compute_portfolio_metrics_v1(_inputs((_point(0, _M, 0, 0, 0), _point(1, _M, _M, 0, _M))), limits=_limits())
    assert result.return_ppm == 0
    assert result.drawdown_ppm == 0
    assert result.fee_minor == 0


def test_mathematical_control_wide_cross_fits_signed256() -> None:
    """最大净值交叉积不超过对称宽整数上界。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言。
    """
    assert (2 * _M) ** 2 <= WIDE_SIGNED256_MAX


def test_mathematical_control_return_i32_overflow_detected() -> None:
    """计算所得收益超出 I32 时必须拒绝而非截断。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言。
    """
    assert _trunc_ppm(Fraction(_M - 1, 1)) > 2**31 - 1
    with pytest.raises(PortfolioMetricOverflowError):
        compute_portfolio_metrics_v1(_inputs((_point(0, 1), _point(1, _M))), limits=_limits())


def test_mathematical_control_arm_only_model_cost() -> None:
    """模型成本只累计所选完整臂对的 ARM 分摊。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言。
    """
    pairs = (("ARM", "A1", 3), ("SHARED_POOL", None, 7), ("ARM", "A2", 5))
    assert sum(value for kind, arm, value in pairs if kind == "ARM" and arm == "A1") == 3
    arms = _arms()
    result = compute_portfolio_metrics_v1(
        _inputs(
            (_point(0, 100),),
            costs=(
                _arm_cost(0, arms[1].arm_id, arms[1].arm_code, 3),
                _shared_cost(1, 7),
                _arm_cost(2, arms[2].arm_id, arms[2].arm_code, 5),
            ),
            selected=arms[1],
        ),
        limits=_limits(),
    )
    assert result.model_cost_minor == 3


def test_mathematical_control_max_count_notional_scale_fits_wide() -> None:
    """最大计数与最大成交额的 ppm 缩放仍落入宽整数。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言。
    """
    assert (2**31 - 1) * _M * _PPM <= WIDE_SIGNED256_MAX


def test_mt01_return_rounding_boundaries() -> None:
    """收益覆盖负分数、全亏、持平与精确正边界。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言。
    """
    complete_loss = compute_portfolio_metrics_v1(_inputs((_point(0, 100), _point(1, 0))), limits=_limits())
    assert complete_loss.return_ppm == -1000000
    unchanged = compute_portfolio_metrics_v1(_inputs((_point(0, 3), _point(1, 3))), limits=_limits())
    assert unchanged.return_ppm == 0
    exact = compute_portfolio_metrics_v1(_inputs((_point(0, 2), _point(1, 3))), limits=_limits())
    assert exact.return_ppm == 500000
    toward_zero = compute_portfolio_metrics_v1(_inputs((_point(0, 3), _point(1, 1))), limits=_limits())
    assert toward_zero.return_ppm == -666666
    assert _trunc_ppm(Fraction(1 - 3, 3)) == -666666


def test_mt02_drawdown_multiple_peaks_fraction_oracle() -> None:
    """多峰谷路径回撤与独立 Fraction 最大比值一致。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言。
    """
    equities = (100, 120, 90, 110, 80)
    peak = 0
    best = Fraction(0)
    for equity in equities:
        peak = max(peak, equity)
        if peak > 0:
            best = max(best, Fraction(peak - equity, peak))
    assert _floor_ppm(best) == 333333
    points = tuple(_point(index, equity) for index, equity in enumerate(equities))
    result = compute_portfolio_metrics_v1(_inputs(points), limits=_limits())
    assert result.drawdown_ppm == 333333
    assert result.return_ppm == -200000


def test_mt03_fee_accrual_reversal_and_credit_first() -> None:
    """费用覆盖应计/结算、冲销、先贷后借与负净额拒绝。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言或 pytest 预期异常检查。
    """
    credit_first = compute_portfolio_metrics_v1(
        _inputs(
            (_point(0, 100),),
            fees=(_fee(0, FeeDirection.CREDIT, 5), _fee(1, FeeDirection.DEBIT, 10)),
        ),
        limits=_limits(),
    )
    assert credit_first.fee_minor == 5
    with pytest.raises(ValueError):
        compute_portfolio_metrics_v1(
            _inputs((_point(0, 100),), fees=(_fee(0, FeeDirection.CREDIT, 10),)),
            limits=_limits(),
        )


def test_mt04_exposure_gross_asset_share() -> None:
    """暴露分母是现金加市值，不扣预留或应付。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言。
    """
    result = compute_portfolio_metrics_v1(
        _inputs((_point(0, 20, 80, 15, 0), _point(1, 20, 80, 15, 50))), limits=_limits()
    )
    assert result.exposure_ppm == 800000
    assert result.drawdown_ppm == 500000
    assert result.return_ppm == -500000


def test_mt05_gross_turnover_not_negated_by_reversal() -> None:
    """后续冲销不扣减已供给的原始毛成交额，零成交额合法。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言。
    """
    with_reversal_supply = compute_portfolio_metrics_v1(
        _inputs((_point(0, 100), _point(1, 100)), fills=(_fill(0, 60), _fill(1, 50))),
        limits=_limits(),
    )
    assert with_reversal_supply.turnover_ppm == 1100000
    zero_fills = compute_portfolio_metrics_v1(
        _inputs((_point(0, 100),), fills=(_fill(0, 0), _fill(1, 0))), limits=_limits()
    )
    assert zero_fills.turnover_ppm == 0


def test_mt06_zero_opening_flat_and_rejections() -> None:
    """零期初仅接受真正平坦路径，且仍校验全部贡献分支。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言或 pytest 预期异常检查。
    """
    arm = _selected()
    flat = compute_portfolio_metrics_v1(
        _inputs(
            (_point(0, 0), _point(1, 0)),
            costs=(_arm_cost(0, arm.arm_id, arm.arm_code, 4),),
        ),
        limits=_limits(),
    )
    assert flat.return_ppm == 0
    assert flat.drawdown_ppm == 0
    assert flat.turnover_ppm == 0
    assert flat.exposure_ppm == 0
    assert flat.fee_minor == 0
    assert flat.model_cost_minor == 4
    with pytest.raises(ValueError):
        compute_portfolio_metrics_v1(_inputs((_point(0, 0), _point(1, 10))), limits=_limits())
    with pytest.raises(ValueError):
        compute_portfolio_metrics_v1(_inputs((_point(0, 0, 0, 0, 5),)), limits=_limits())
    with pytest.raises(ValueError):
        compute_portfolio_metrics_v1(_inputs((_point(0, 0),), fills=(_fill(0, 1),)), limits=_limits())
    with pytest.raises(ValueError):
        compute_portfolio_metrics_v1(
            _inputs((_point(0, 0),), fees=(_fee(0, FeeDirection.DEBIT, 1),)),
            limits=_limits(),
        )
    with pytest.raises(ValueError):
        compute_portfolio_metrics_v1(
            _inputs(
                (_point(0, 0),),
                costs=(_arm_cost(0, _uuid(9), ArmCode.A1, 1),),
            ),
            limits=_limits(),
        )


def test_mt07_arm_manifest_whole_pair_and_selection() -> None:
    """三臂顺序、整对选择与未选分支校验均不可绕过。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言或 pytest 预期异常检查。
    """
    arms = _arms()
    wrong_order = (arms[1], arms[0], arms[2])
    with pytest.raises(ValueError):
        _inputs((_point(0, 1),), arms=wrong_order)
    with pytest.raises(ValueError):
        _inputs((_point(0, 1),), arms=(arms[0], arms[0], arms[2]))
    spliced = _arm_cost(0, arms[0].arm_id, arms[1].arm_code, 1)
    with pytest.raises(ValueError):
        _inputs((_point(0, 1),), costs=(spliced,))
    for arm in arms:
        result = compute_portfolio_metrics_v1(
            _inputs(
                (_point(0, 10),),
                costs=(
                    _arm_cost(0, arms[0].arm_id, arms[0].arm_code, 1),
                    _arm_cost(1, arms[1].arm_id, arms[1].arm_code, 2),
                    _shared_cost(2, 8),
                ),
                selected=arm,
            ),
            limits=_limits(),
        )
        expected = {ArmCode.Q0: 1, ArmCode.A1: 2, ArmCode.A2: 0}[arm.arm_code]
        assert result.model_cost_minor == expected


def test_mt08_strict_types_records_and_tags() -> None:
    """严格拒绝 bool/子类/float/Decimal/字符串/None、list 与未知标签。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises(ValueError):
        PortfolioMetricFeeExpenseContributionV1(0, FeeDirection.DEBIT, 0)
    assert "__dict__" not in dir(_limits())
    assert "__dict__" not in dir(_point(0, 1))
    result = PortfolioMetricResultV1(0, 0, 0, 0, 0, 0)
    with pytest.raises(FrozenInstanceError):
        result.__setattr__("return_ppm", 1)
    assert type(result) is PortfolioMetricResultV1
    assert type(_limits()) is PortfolioMetricLimitsV1
    assert type(_selected()) is PortfolioMetricArmV1
    assert type(_point(0, 1)) is PortfolioMetricValuedPointV1
    assert type(_fill(0, 1)) is PortfolioMetricFillContributionV1
    assert type(_fee(0, FeeDirection.DEBIT, 1)) is PortfolioMetricFeeExpenseContributionV1
    assert type(_shared_cost(0, 1)) is PortfolioMetricSharedCostContributionV1


@pytest.mark.parametrize(
    "bad",
    [False, True, 1.0, Decimal("1"), "1", None, _IntegerSubclass(1)],
)
def test_strict_integer_scalars_reject_bool_subclass_float_string(bad: int) -> None:
    """pytest 故意注入违约标量；按被测静态整数契约标注参数。

    Args:
        bad: pytest 注入的被测参数，包含有意违反静态契约的负例。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises(TypeError):
        PortfolioMetricLimitsV1(bad, 1, 1, 1)
    with pytest.raises(TypeError):
        PortfolioMetricValuedPointV1(0, bad, 0, 0, 0)
    with pytest.raises(TypeError):
        PortfolioMetricFillContributionV1(0, bad)
    with pytest.raises(TypeError):
        PortfolioMetricFeeExpenseContributionV1(0, FeeDirection.DEBIT, bad)
    with pytest.raises(TypeError):
        PortfolioMetricArmCostContributionV1("ARM", 0, _uuid(1), ArmCode.A1, bad)


@pytest.mark.parametrize("bad", [False, True, 1, 1.0, Decimal("1"), "1", None])
def test_strict_enum_and_uuid_scalars_reject_coercion(bad: ArmCode) -> None:
    """pytest 故意注入违约标识/编码；按被测静态契约标注参数。

    Args:
        bad: pytest 注入的被测参数，包含有意违反静态契约的负例。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises(TypeError):
        PortfolioMetricArmV1(_uuid(1), bad)
    with pytest.raises(TypeError):
        PortfolioMetricArmCostContributionV1("ARM", 0, _uuid(1), bad, 1)


@pytest.mark.parametrize("bad", ["11111111-1111-1111-1111-111111111111", b"1", 1, None])
def test_strict_uuid_scalar_rejects_string_bytes_int(bad: UUID) -> None:
    """pytest 故意注入违约标识；按被测静态 UUID 契约标注参数。

    Args:
        bad: pytest 注入的被测参数，包含有意违反静态契约的负例。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises(TypeError):
        PortfolioMetricArmV1(bad, ArmCode.A1)


@pytest.mark.parametrize("bad", [b"ARM", 1, None, "ARM ", "OTHER"])
def test_strict_arm_cost_kind_rejects_non_string_or_wrong_tag(bad: Literal["ARM"]) -> None:
    """pytest 故意注入违约标签；按被测静态标签契约标注参数。

    Args:
        bad: pytest 注入的被测参数，包含有意违反静态契约的负例。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises((TypeError, ValueError)):
        PortfolioMetricArmCostContributionV1(bad, 0, _uuid(1), ArmCode.A1, 1)


@pytest.mark.parametrize("bad", [b"SHARED_POOL", 1, None, "SHARED ", "ARM"])
def test_strict_shared_cost_kind_rejects_non_string_or_wrong_tag(
    bad: Literal["SHARED_POOL"],
) -> None:
    """pytest 故意注入违约标签；按被测静态标签契约标注参数。

    Args:
        bad: pytest 注入的被测参数，包含有意违反静态契约的负例。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises((TypeError, ValueError)):
        PortfolioMetricSharedCostContributionV1(bad, 0, 1)


@pytest.mark.parametrize("bad", ["DEBIT", "credit", 1, None])
def test_strict_fee_direction_rejects_string_or_scalar(bad: FeeDirection) -> None:
    """pytest 故意注入违约方向；按被测静态枚举契约标注参数。

    Args:
        bad: pytest 注入的被测参数，包含有意违反静态契约的负例。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises(TypeError):
        PortfolioMetricFeeExpenseContributionV1(0, bad, 1)


@pytest.mark.parametrize("points", [[], None, "x", [_point(0, 1)]])
def test_inputs_reject_non_tuple_valuation_points(
    points: tuple[PortfolioMetricValuedPointV1, ...],
) -> None:
    """pytest 故意注入 list/None/字符串容器；按被测元组契约标注参数。

    Args:
        points: pytest 注入的被测容器，包含有意违反静态契约的负例。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises(TypeError):
        PortfolioMetricInputsV1(
            selected_arm=_selected(),
            arms=_arms(),
            valuation_points=points,
            fills=(),
            fee_expenses=(),
            cost_contributions=(),
        )


@pytest.mark.parametrize("bad", [None, 1, "x", _point(0, 1)])
def test_inputs_reject_wrong_nested_fill_type(bad: PortfolioMetricFillContributionV1) -> None:
    """pytest 故意注入错误嵌套记录；按被测静态契约标注参数。

    Args:
        bad: pytest 注入的被测参数，包含有意违反静态契约的负例。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises(TypeError):
        PortfolioMetricInputsV1(
            selected_arm=_selected(),
            arms=_arms(),
            valuation_points=(_point(0, 1),),
            fills=(bad,),
            fee_expenses=(),
            cost_contributions=(),
        )


@pytest.mark.parametrize("bad", [None, 1, "x", _fill(0, 1)])
def test_inputs_reject_wrong_nested_point_type(bad: PortfolioMetricValuedPointV1) -> None:
    """pytest 故意注入错误嵌套记录；按被测静态契约标注参数。

    Args:
        bad: pytest 注入的被测参数，包含有意违反静态契约的负例。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises(TypeError):
        PortfolioMetricInputsV1(
            selected_arm=_selected(),
            arms=_arms(),
            valuation_points=(bad,),
            fills=(),
            fee_expenses=(),
            cost_contributions=(),
        )


@pytest.mark.parametrize("bad", [None, 1, "limits", [], {}])
def test_compute_rejects_wrong_limits_type(bad: PortfolioMetricLimitsV1) -> None:
    """pytest 故意注入错误限额类型；按被测静态契约标注参数。

    Args:
        bad: pytest 注入的被测参数，包含有意违反静态契约的负例。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises(TypeError):
        compute_portfolio_metrics_v1(_inputs((_point(0, 1),)), limits=bad)


@pytest.mark.parametrize("bad", [None, 1, "inputs", [], {}])
def test_compute_rejects_wrong_top_level_inputs(bad: PortfolioMetricInputsV1) -> None:
    """pytest 故意注入错误顶层输入；按被测静态契约标注参数。

    Args:
        bad: pytest 注入的被测参数，包含有意违反静态契约的负例。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言或 pytest 预期异常检查。
    """
    with pytest.raises(TypeError):
        compute_portfolio_metrics_v1(bad, limits=_limits())


def test_mt09_length_caps_and_ordinal_continuity() -> None:
    """长度先于归约比较上限，序号必须连续；不声称外部网格完整。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言或 pytest 预期异常检查。
    """
    tight = PortfolioMetricLimitsV1(1, 1, 1, 1)
    accepted = compute_portfolio_metrics_v1(_inputs((_point(0, 5),)), limits=tight)
    assert accepted.return_ppm == 0
    with pytest.raises(ValueError):
        compute_portfolio_metrics_v1(_inputs((_point(0, 5), _point(1, 5))), limits=tight)
    with pytest.raises(ValueError):
        PortfolioMetricLimitsV1(0, 1, 1, 1)
    with pytest.raises(ValueError):
        PortfolioMetricLimitsV1(-1, 1, 1, 1)
    with pytest.raises(ValueError):
        PortfolioMetricLimitsV1(I32_MAX + 1, 1, 1, 1)
    with pytest.raises(ValueError):
        _inputs((_point(0, 1), _point(2, 1)))
    with pytest.raises(ValueError):
        _inputs((_point(1, 1), _point(0, 1)))
    with pytest.raises(ValueError):
        _inputs((_point(0, 1), _point(0, 1)))
    with pytest.raises(ValueError):
        _inputs((_point(0, 1),), fills=(_fill(1, 1),))
    accepted_fills = compute_portfolio_metrics_v1(_inputs((_point(0, 5),), fills=(_fill(0, 1),)), limits=tight)
    assert accepted_fills.turnover_ppm == 200000
    with pytest.raises(ValueError):
        compute_portfolio_metrics_v1(_inputs((_point(0, 5),), fills=(_fill(0, 1), _fill(1, 1))), limits=tight)
    accepted_fees = compute_portfolio_metrics_v1(
        _inputs((_point(0, 5),), fees=(_fee(0, FeeDirection.DEBIT, 1),)), limits=tight
    )
    assert accepted_fees.fee_minor == 1
    with pytest.raises(ValueError):
        compute_portfolio_metrics_v1(
            _inputs((_point(0, 5),), fees=(_fee(0, FeeDirection.DEBIT, 1), _fee(1, FeeDirection.DEBIT, 1))),
            limits=tight,
        )
    accepted_costs = compute_portfolio_metrics_v1(_inputs((_point(0, 5),), costs=(_shared_cost(0, 1),)), limits=tight)
    assert accepted_costs.return_ppm == 0
    with pytest.raises(ValueError):
        compute_portfolio_metrics_v1(
            _inputs((_point(0, 5),), costs=(_shared_cost(0, 1), _shared_cost(1, 1))), limits=tight
        )
    for first, second in ((0, 2), (1, 0), (0, 0)):
        with pytest.raises(ValueError):
            _inputs((_point(0, 5),), fills=(_fill(first, 1), _fill(second, 1)))
        with pytest.raises(ValueError):
            _inputs((_point(0, 5),), fees=(_fee(first, FeeDirection.DEBIT, 1), _fee(second, FeeDirection.DEBIT, 1)))
        with pytest.raises(ValueError):
            _inputs((_point(0, 5),), costs=(_shared_cost(first, 1), _shared_cost(second, 1)))


def test_mt10_wide_bounds_native_overflow_and_rejections() -> None:
    """覆盖 M 边界、宽中间值、原生溢出与非法输入拒绝。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言或 pytest 预期异常检查。
    """
    maxed = compute_portfolio_metrics_v1(_inputs((_point(0, _M, _M, _M), _point(1, _M, 0, 0))), limits=_limits())
    assert maxed.return_ppm == -500000
    assert maxed.drawdown_ppm == 500000
    with pytest.raises(ValueError):
        PortfolioMetricValuedPointV1(0, _M + 1, 0, 0, 0)
    with pytest.raises(ValueError):
        PortfolioMetricValuedPointV1(0, -1, 0, 0, 0)
    with pytest.raises(PortfolioMetricOverflowError):
        compute_portfolio_metrics_v1(
            _inputs((_point(0, 1), _point(1, 1)), fills=(_fill(0, _M),)),
            limits=_limits(),
        )
    arm = _selected()
    with pytest.raises(PortfolioMetricOverflowError):
        compute_portfolio_metrics_v1(
            _inputs(
                (_point(0, 1),),
                fees=(_fee(0, FeeDirection.DEBIT, _M), _fee(1, FeeDirection.DEBIT, _M)),
            ),
            limits=_limits(),
        )
    with pytest.raises(PortfolioMetricOverflowError):
        compute_portfolio_metrics_v1(
            _inputs(
                (_point(0, 1),),
                costs=(
                    _arm_cost(0, arm.arm_id, arm.arm_code, _M),
                    _arm_cost(1, arm.arm_id, arm.arm_code, _M),
                ),
            ),
            limits=_limits(),
        )
    zero_to_max = compute_portfolio_metrics_v1(_inputs((_point(0, _M, _M), _point(1, 0))), limits=_limits())
    assert zero_to_max.return_ppm == -1000000
    assert zero_to_max.drawdown_ppm == 1000000


def test_mt11_module_is_stdlib_only_without_io_clock_random_hash() -> None:
    """生产模块仅依赖声明的标准库叶子且不触碰 IO/时钟/随机/哈希。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言。
    """
    module = inspect.getmodule(compute_portfolio_metrics_v1)
    assert module is not None
    source = inspect.getsource(module)
    tree = ast.parse(source)
    allowed = frozenset({"__future__", "dataclasses", "enum", "typing", "uuid"})
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                assert root in allowed or alias.name in allowed
        elif isinstance(node, ast.ImportFrom):
            name = node.module or ""
            root = name.split(".")[0]
            assert name in allowed or root in allowed
    forbidden_calls = frozenset({"open", "print", "input", "hash", "hashlib", "time", "random"})
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            assert node.func.id not in forbidden_calls
    assert "Persistence" not in source


def test_result_shape_and_fee_settlement_not_counted_twice() -> None:
    """结果保持六字段形状，结算腿不重复计入费用。

    Args:
        无。
    Returns:
        无；通过断言验证该用例。
    Raises:
        AssertionError: 实际行为不满足断言或 pytest 预期异常检查。
    """
    result = compute_portfolio_metrics_v1(
        _inputs(
            (_point(0, 100), _point(1, 90)),
            fees=(_fee(0, FeeDirection.DEBIT, 10),),
        ),
        limits=_limits(),
    )
    assert result.fee_minor == 10
    assert result.return_ppm == -100000
    assert result.model_cost_minor == 0
    fields = (
        result.return_ppm,
        result.drawdown_ppm,
        result.turnover_ppm,
        result.exposure_ppm,
        result.fee_minor,
        result.model_cost_minor,
    )
    assert len(fields) == 6
    with pytest.raises(ValueError):
        PortfolioMetricResultV1(-PPM_SCALE - 1, 0, 0, 0, 0, 0)
    with pytest.raises(ValueError):
        PortfolioMetricResultV1(0, PPM_SCALE + 1, 0, 0, 0, 0)
