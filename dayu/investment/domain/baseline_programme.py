"""R21 固定权重目标与 R20 可行分配，消费同一组合截点的已核验来源。"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from typing import Literal
from uuid import UUID

from dayu.investment.domain.baseline_allocation import (
    AllocationInput,
    AllocationTerms,
    BatchAllocation,
    CashBudget,
    EligibleAllocationInput,
    IneligibleAllocationInput,
    allocate_baseline_v1,
)
from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.domain.execution_math import (
    MAX_MINOR_UNITS,
    PPM_SCALE,
    ExecutionMathOverflowError,
    ExecutionPrice,
    FeeSchedule,
)

_WEIGHT_DOMAIN = b"DAYU_BASELINE_TARGET_WEIGHT_PLAN_V1\0"


@dataclass(frozen=True, slots=True)
class CapturedCashBalance:
    """一个实际组合现金账户，余额含已预留金额。"""

    account_id: UUID
    currency: str
    balance_minor: int
    reserved_minor: int


@dataclass(frozen=True, slots=True)
class CapturedPositionLot:
    """在经济截点对账后的批次持仓，未结算部分计入 NAV。"""

    lot_id: UUID
    security_id: UUID
    currency: str
    acquired_market_date: date
    settled_quantity: int
    unsettled_quantity: int
    reserved_quantity: int


@dataclass(frozen=True, slots=True)
class CapturedPendingOrders:
    """同证券全部有效未完订单的买卖剩余量。"""

    security_id: UUID
    buy_remaining: int
    sell_remaining: int


@dataclass(frozen=True, slots=True)
class ValuationMark:
    """已选定的当前持仓估值，独立于交易参考价。"""

    security_id: UUID
    mark: ExecutionPrice


@dataclass(frozen=True, slots=True)
class ProgrammeExecutionTerms:
    """已封存的参考价、整手及费用，不接收已算目标或可卖量。"""

    reference: ExecutionPrice
    lot_size: int
    buy_fees: FeeSchedule
    sell_fees: FeeSchedule
    slippage_ppm: int


@dataclass(frozen=True, slots=True)
class ProgrammeUnit:
    """计划中的证券、权重和原资格。执行参数取决于已封存资格。"""

    security_id: UUID
    target_weight_ppm: int
    eligibility_result: Literal["ELIGIBLE", "INELIGIBLE"]
    execution: ProgrammeExecutionTerms | None


@dataclass(frozen=True, slots=True)
class ProgrammeTarget:
    """原始目标和 R20 使用的唯一可卖批次。无资格行的两个目标为空。"""

    security_id: UUID
    economic_target_quantity: int | None
    raw_settled_target_quantity: int | None
    sell_lot: CapturedPositionLot | None


@dataclass(frozen=True, slots=True)
class BaselineProgrammeResult:
    """同一截点的 NAV、完整权重根、原始目标及可行基线。"""

    nav_minor: int
    weight_plan_sha256: str
    targets: tuple[ProgrammeTarget, ...]
    allocation: BatchAllocation


def weight_plan_sha256_v1(units: tuple[ProgrammeUnit, ...]) -> str:
    """计算原 R21 权重承诺。

    Args:
        units: 全部已封存计划单位，保留原声明顺序和不合格单位。
    Returns:
        域分隔的规范权重清单 SHA-256。
    Raises:
        ValueError: 单位为空、证券重复、或权重越界。
    """
    if not units or len({unit.security_id for unit in units}) != len(units):
        raise ValueError("BASELINE_WEIGHT_PLAN_INVALID")
    if any(type(unit.security_id) is not UUID or type(unit.target_weight_ppm) is not int
           or not 0 <= unit.target_weight_ppm <= PPM_SCALE for unit in units):
        raise ValueError("BASELINE_WEIGHT_PLAN_INVALID")
    if sum(unit.target_weight_ppm for unit in units) > PPM_SCALE:
        raise ValueError("BASELINE_WEIGHT_PLAN_INVALID")
    plan: list[JsonValue] = [
        {"security_id": str(unit.security_id), "target_weight_ppm": unit.target_weight_ppm}
        for unit in units
    ]
    return sha256(_WEIGHT_DOMAIN + canonical_json_bytes(plan)).hexdigest()


def _amount(value: int) -> int:
    """核验数量或金额为 M 域整数，返回原数，非法类型或越界时抛异常。"""
    if type(value) is not int:
        raise TypeError("基线来源数量与金额必须为整数")
    if not 0 <= value <= MAX_MINOR_UNITS:
        raise ExecutionMathOverflowError("BASELINE_TARGET_NUMERIC_OVERFLOW")
    return value


def _capture_nav(
    currency: str,
    balances: tuple[CapturedCashBalance, ...],
    lots: tuple[CapturedPositionLot, ...],
    marks: tuple[ValuationMark, ...],
) -> tuple[int, tuple[CashBudget, ...], dict[UUID, list[CapturedPositionLot]]]:
    """核验组合资源人口并返回精确 NAV、预算及逐证券批次，持仓或报价失配时抛异常。"""
    budgets: list[CashBudget] = []
    by_security: dict[UUID, list[CapturedPositionLot]] = defaultdict(list)
    held: dict[UUID, int] = defaultdict(int)
    nav = 0
    if len({row.account_id for row in balances}) != len(balances) or len({lot.lot_id for lot in lots}) != len(lots):
        raise ValueError("BASELINE_LEDGER_RECONCILIATION_FAILED")
    for row in balances:
        if row.currency != currency:
            raise ValueError("BASELINE_UNSUPPORTED_FX")
        if _amount(row.reserved_minor) > _amount(row.balance_minor):
            raise ValueError("BASELINE_LEDGER_RECONCILIATION_FAILED")
        nav += row.balance_minor
        budgets.append(CashBudget(row.account_id, currency, row.balance_minor - row.reserved_minor))
    for lot in lots:
        if lot.currency != currency:
            raise ValueError("BASELINE_UNSUPPORTED_FX")
        if (type(lot.lot_id) is not UUID or type(lot.security_id) is not UUID
                or type(lot.acquired_market_date) is not date
                or _amount(lot.reserved_quantity) > _amount(lot.settled_quantity)):
            raise ValueError("BASELINE_LEDGER_RECONCILIATION_FAILED")
        held[lot.security_id] += lot.settled_quantity + _amount(lot.unsettled_quantity)
        by_security[lot.security_id].append(lot)

    mark_by_security = {item.security_id: item.mark for item in marks}
    if len(mark_by_security) != len(marks) or mark_by_security.keys() != {key for key in held if held[key]}:
        raise ValueError("BASELINE_MARK_UNAVAILABLE")
    for security_id, mark in mark_by_security.items():
        if mark.currency != currency:
            raise ValueError("BASELINE_UNSUPPORTED_FX")
        nav += _amount(held[security_id]) * mark.price_minor
    return _amount(nav), tuple(budgets), by_security


def _target(
    unit: ProgrammeUnit,
    ordinal: int,
    nav: int,
    lots: list[CapturedPositionLot],
    pending: CapturedPendingOrders,
    account_id: UUID | None,
    currency: str,
) -> tuple[ProgrammeTarget, AllocationInput]:
    """从同截点截面推导原始目标、单一可卖批次与 R20 输入，失配时抛异常。"""
    current = _amount(sum(lot.settled_quantity for lot in lots))
    execution = unit.execution
    if unit.eligibility_result == "INELIGIBLE":
        if execution is not None:
            raise ValueError("BASELINE_SOURCE_IDENTITY_CONFLICT")
        return ProgrammeTarget(unit.security_id, None, None, None), IneligibleAllocationInput(
            ordinal, unit.security_id, current,
        )
    if unit.eligibility_result != "ELIGIBLE":
        raise ValueError("BASELINE_SOURCE_IDENTITY_CONFLICT")
    if execution is None:
        raise ValueError("BASELINE_REFERENCE_UNAVAILABLE")
    if account_id is None:
        raise ValueError("BASELINE_SETTLEMENT_ACCOUNT_SOURCE_INVALID")
    if execution.reference.currency != currency:
        raise ValueError("BASELINE_UNSUPPORTED_FX")
    price = execution.reference.price_minor
    if unit.target_weight_ppm and price == 0:
        raise ValueError("BASELINE_REFERENCE_UNAVAILABLE")
    economic = _amount((nav * unit.target_weight_ppm) // (PPM_SCALE * price) if unit.target_weight_ppm else 0)
    unsettled = _amount(sum(lot.unsettled_quantity for lot in lots))
    raw = _amount(max(0, economic - unsettled - pending.buy_remaining + pending.sell_remaining))
    sell_lot = None
    if raw < current:
        sell_lot = min(
            (lot for lot in lots if lot.settled_quantity - lot.reserved_quantity >= execution.lot_size),
            key=lambda lot: (lot.acquired_market_date, lot.lot_id.bytes),
            default=None,
        )
    sellable = 0 if sell_lot is None else sell_lot.settled_quantity - sell_lot.reserved_quantity
    terms = AllocationTerms(
        account_id, sellable, execution.lot_size, execution.reference,
        execution.buy_fees, execution.sell_fees, execution.slippage_ppm,
    )
    return ProgrammeTarget(unit.security_id, economic, raw, sell_lot), EligibleAllocationInput(
        ordinal, unit.security_id, current, raw, terms,
    )


def allocate_nav_weight_baseline_v1(
    units: tuple[ProgrammeUnit, ...],
    balances: tuple[CapturedCashBalance, ...],
    lots: tuple[CapturedPositionLot, ...],
    marks: tuple[ValuationMark, ...],
    pending: tuple[CapturedPendingOrders, ...],
    *,
    currency: str,
    settlement_cash_account_id: UUID | None,
    expected_weight_plan_sha256: str,
) -> BaselineProgrammeResult:
    """对已核验截面运行 R21/R20。调用者负责来源签发、锁和持久化。

    Args:
        units: 与封存计划根同序的完整证券和资格集合。
        balances: 组合全部现金账户的已对账余额和预留。
        lots: 已对账的全部持仓，包含计划外证券和未结算持仓。
        marks: 每个实际持有证券的一条同币种估值。
        pending: 所有未完成订单按证券汇总的剩余数量。
        currency: 开仓和策略确定的组合币种。
        settlement_cash_account_id: 由原开仓资金序号映射解析的自有结算账户。
        expected_weight_plan_sha256: 原 R21 规范权重承诺。
    Returns:
        NAV、原始数量目标和按原顺序完成的可行分配。
    Raises:
        ValueError: 计划、来源人口、结算账户、估值或参考价不符合规则。
        TypeError: 实际数量字段不是整数。
        ExecutionMathOverflowError: 受 M 域约束的数值越界。
    """
    actual_weight_plan = weight_plan_sha256_v1(units)
    if expected_weight_plan_sha256 != actual_weight_plan:
        raise ValueError("BASELINE_WEIGHT_PLAN_INVALID")
    nav, budgets, by_security = _capture_nav(currency, balances, lots, marks)
    if settlement_cash_account_id is not None and settlement_cash_account_id not in {row.account_id for row in budgets}:
        raise ValueError("BASELINE_SETTLEMENT_ACCOUNT_SOURCE_INVALID")
    pending_by_security = {row.security_id: row for row in pending}
    if len(pending_by_security) != len(pending) or any(type(row.security_id) is not UUID for row in pending):
        raise ValueError("BASELINE_PENDING_ORDER_SOURCE_INVALID")
    for row in pending:
        _amount(row.buy_remaining)
        _amount(row.sell_remaining)

    targets: list[ProgrammeTarget] = []
    inputs: list[AllocationInput] = []
    for ordinal, unit in enumerate(units):
        empty_orders = CapturedPendingOrders(unit.security_id, 0, 0)
        target, line = _target(
            unit, ordinal, nav, by_security.get(unit.security_id, []),
            pending_by_security.get(unit.security_id, empty_orders), settlement_cash_account_id, currency,
        )
        targets.append(target)
        inputs.append(line)
    return BaselineProgrammeResult(
        nav, actual_weight_plan, tuple(targets), allocate_baseline_v1(tuple(inputs), budgets),
    )
