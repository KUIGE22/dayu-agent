"""核对 R21 的独立估值、原始目标和完整 R20 分配。"""

from dataclasses import replace
from datetime import date
from hashlib import sha256
from uuid import UUID

import pytest

from dayu.investment.domain.baseline_allocation import AllocationSide
from dayu.investment.domain.baseline_programme import (
    BaselineProgrammeResult,
    CapturedCashBalance,
    CapturedPendingOrders,
    CapturedPositionLot,
    ProgrammeExecutionTerms,
    ProgrammeUnit,
    ValuationMark,
    allocate_nav_weight_baseline_v1,
    weight_plan_sha256_v1,
)
from dayu.investment.domain.execution_math import (
    MAX_MINOR_UNITS,
    ExecutionMathOverflowError,
    ExecutionPrice,
    FeeComponent,
    FeeRate,
    FeeSchedule,
)

_BUY, _SELL, _HOLD, _OUTSIDE = (UUID(int=index) for index in range(1, 5))
_ACCOUNT, _OTHER_ACCOUNT = UUID(int=6), UUID(int=7)
_ORDINARY = FeeSchedule("USD", ())
_RATE_ZERO = FeeRate(0, 1)
_SELL_FEE = FeeSchedule("USD", (FeeComponent("sell-flat", _RATE_ZERO, _RATE_ZERO, 3, 0, None),))
_AMOUNTS = (CapturedCashBalance(_ACCOUNT, "USD", 1000, 200), CapturedCashBalance(_OTHER_ACCOUNT, "USD", 600, 100))
_FIRST = CapturedPositionLot(UUID(int=10), _SELL, "USD", date(2026, 10, 1), 6, 0, 2)
_LOTS = (
    CapturedPositionLot(UUID(int=11), _SELL, "USD", date(2026, 10, 1), 8, 0, 0),
    _FIRST,
    CapturedPositionLot(UUID(int=12), _BUY, "USD", date(2026, 9, 1), 5, 3, 1),
    CapturedPositionLot(UUID(int=13), _HOLD, "USD", date(2026, 9, 1), 2, 1, 0),
    CapturedPositionLot(UUID(int=14), _OUTSIDE, "USD", date(2026, 8, 1), 4, 0, 0),
)
_MARKS = tuple(ValuationMark(security, ExecutionPrice(price, "USD")) for security, price in (
    (_OUTSIDE, 0), (_HOLD, 10), (_SELL, 25), (_BUY, 40),
))
_PENDING = (CapturedPendingOrders(_BUY, 4, 1),)
_UNITS = (
    ProgrammeUnit(_BUY, 600_000, "ELIGIBLE", ProgrammeExecutionTerms(
        ExecutionPrice(100, "USD"), 1, _ORDINARY, _ORDINARY, 0,
    )),
    ProgrammeUnit(_SELL, 0, "ELIGIBLE", ProgrammeExecutionTerms(
        ExecutionPrice(20, "USD"), 2, _ORDINARY, _SELL_FEE, 0,
    )),
    ProgrammeUnit(_HOLD, 400_000, "INELIGIBLE", None),
)
_EXPECTED_WEIGHT_ROOT = sha256(
    b"DAYU_BASELINE_TARGET_WEIGHT_PLAN_V1\0"
    b'[{"security_id":"00000000-0000-0000-0000-000000000001","target_weight_ppm":600000},'
    b'{"security_id":"00000000-0000-0000-0000-000000000002","target_weight_ppm":0},'
    b'{"security_id":"00000000-0000-0000-0000-000000000003","target_weight_ppm":400000}]'
).hexdigest()


def _allocate(
    *,
    units: tuple[ProgrammeUnit, ...] = _UNITS,
    cash: tuple[CapturedCashBalance, ...] = _AMOUNTS,
    lots: tuple[CapturedPositionLot, ...] = _LOTS,
    marks: tuple[ValuationMark, ...] = _MARKS,
    pending: tuple[CapturedPendingOrders, ...] = _PENDING,
    account_id: UUID | None = _ACCOUNT,
) -> BaselineProgrammeResult:
    """将指定的合成截面交给 R21，返回完整结果或传播来源拒绝。"""
    return allocate_nav_weight_baseline_v1(
        units, cash, lots, marks, pending, currency="USD", settlement_cash_account_id=account_id,
        expected_weight_plan_sha256=_EXPECTED_WEIGHT_ROOT,
    )


def test_nav_and_pending_aware_targets_reach_original_allocation() -> None:
    """用独立价格和倒序批次复算 NAV、待成交数量及单批次卖限。"""
    result = _allocate()
    assert result.nav_minor == 2300
    assert result.weight_plan_sha256 == _EXPECTED_WEIGHT_ROOT
    buy, sell, hold = result.targets
    assert (buy.economic_target_quantity, buy.raw_settled_target_quantity, buy.sell_lot) == (13, 7, None)
    assert (sell.economic_target_quantity, sell.raw_settled_target_quantity, sell.sell_lot) == (0, 0, _FIRST)
    assert (hold.economic_target_quantity, hold.raw_settled_target_quantity, hold.sell_lot) == (None, None, None)
    assert [(line.input.security_id, line.input.current_quantity, line.target_quantity, line.side, line.cash_ceiling_minor)
            for line in result.allocation.lines] == [
        (_BUY, 5, 7, AllocationSide.BUY, 200),
        (_SELL, 14, 10, AllocationSide.SELL, 3),
        (_HOLD, 2, 2, AllocationSide.HOLD, 0),
    ]
    assert [(row.account_id, row.available_minor) for row in result.allocation.remaining_cash] == [
        (_ACCOUNT, 597), (_OTHER_ACCOUNT, 500),
    ]
    assert _allocate(lots=tuple(reversed(_LOTS)), marks=tuple(reversed(_MARKS))) == result


def test_mark_population_and_currency_are_required_for_all_held_securities() -> None:
    """实际持有的计划外零估值可用，缺少、重复或外币估值均拒绝。"""
    for invalid in (_MARKS[1:], (*_MARKS, _MARKS[0])):
        with pytest.raises(ValueError, match="BASELINE_MARK_UNAVAILABLE"):
            _allocate(marks=invalid)
    with pytest.raises(ValueError, match="BASELINE_UNSUPPORTED_FX"):
        _allocate(marks=(replace(_MARKS[0], mark=ExecutionPrice(0, "CNY")), *_MARKS[1:]))


def test_weight_order_and_account_identity_are_bound() -> None:
    """交换计划顺序或传入非自有账户时，固定策略拒绝执行。"""
    assert weight_plan_sha256_v1(_UNITS) == _EXPECTED_WEIGHT_ROOT
    with pytest.raises(ValueError, match="BASELINE_WEIGHT_PLAN_INVALID"):
        _allocate(units=tuple(reversed(_UNITS)))
    with pytest.raises(ValueError, match="BASELINE_WEIGHT_PLAN_INVALID"):
        weight_plan_sha256_v1((*_UNITS, ProgrammeUnit(_OUTSIDE, 1, "INELIGIBLE", None)))
    for invalid in (None, _OUTSIDE):
        with pytest.raises(ValueError, match="BASELINE_SETTLEMENT_ACCOUNT_SOURCE_INVALID"):
            _allocate(account_id=invalid)


def test_unavailable_reference_and_zero_weight_are_distinct() -> None:
    """正权重零价格拒绝目标计算，零权重仍能按真实卖方费用缩仓。"""
    buy, sell, hold = _UNITS
    assert buy.execution is not None and sell.execution is not None
    zero = ExecutionPrice(0, "USD")
    with pytest.raises(ValueError, match="BASELINE_REFERENCE_UNAVAILABLE"):
        _allocate(units=(replace(buy, execution=replace(buy.execution, reference=zero)), sell, hold))
    with pytest.raises(ValueError, match="BASELINE_REFERENCE_UNAVAILABLE"):
        _allocate(units=(replace(buy, execution=None), sell, hold))
    with pytest.raises(ValueError, match="BASELINE_SOURCE_IDENTITY_CONFLICT"):
        _allocate(units=(buy, sell, replace(hold, execution=sell.execution)))
    result = _allocate(units=(buy, replace(sell, execution=replace(sell.execution, reference=zero)), hold))
    assert result.targets[1].economic_target_quantity == 0
    assert (result.allocation.lines[1].target_quantity, result.allocation.lines[1].cash_ceiling_minor) == (10, 3)


def test_reconciled_quantities_and_final_range_are_checked() -> None:
    """拒绝重复待成交或超额预留，并核对任意精度计算与最终 M 上界。"""
    with pytest.raises(ValueError, match="BASELINE_PENDING_ORDER_SOURCE_INVALID"):
        _allocate(pending=(*_PENDING, *_PENDING))
    with pytest.raises(ValueError, match="BASELINE_LEDGER_RECONCILIATION_FAILED"):
        _allocate(lots=(*_LOTS[1:], replace(_LOTS[0], reserved_quantity=9)))
    with pytest.raises(ExecutionMathOverflowError, match="BASELINE_TARGET_NUMERIC_OVERFLOW"):
        _allocate(cash=(CapturedCashBalance(_ACCOUNT, "USD", MAX_MINOR_UNITS, 0),))

    terms = ProgrammeExecutionTerms(ExecutionPrice(1, "USD"), 1, _ORDINARY, _ORDINARY, 0)
    units = (ProgrammeUnit(_BUY, 1_000_000, "ELIGIBLE", terms),)
    root = weight_plan_sha256_v1(units)
    args = (units, (CapturedCashBalance(_ACCOUNT, "USD", MAX_MINOR_UNITS, 0),), (), ())
    result = allocate_nav_weight_baseline_v1(*args, (), currency="USD", settlement_cash_account_id=_ACCOUNT,
                                            expected_weight_plan_sha256=root)
    assert result.targets[0].raw_settled_target_quantity == MAX_MINOR_UNITS
    with pytest.raises(ExecutionMathOverflowError, match="BASELINE_TARGET_NUMERIC_OVERFLOW"):
        allocate_nav_weight_baseline_v1(*args, (CapturedPendingOrders(_BUY, 0, 1),), currency="USD",
                                        settlement_cash_account_id=_ACCOUNT,
                                        expected_weight_plan_sha256=root)
