"""在同一个 BUY/VETO 共同截点审批估值日历和正向收益报价。"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from json import loads
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, text

from dayu.investment.domain.portfolio_performance import (
    ArmCode,
    PortfolioMetricArmV1,
    PortfolioMetricFillContributionV1,
    PortfolioMetricInputsV1,
    PortfolioMetricValuedPointV1,
    compute_portfolio_metrics_v1,
)
from tests.integration.investment import test_b0_buy_fill_review_same_cut as buy
from tests.integration.investment import test_b0_common_forward_missing as forward
from tests.integration.investment import test_b0_common_forward_present as present
from tests.integration.investment import test_b0_common_outcome_calendar_grid as calendar
from tests.integration.investment import test_b0_common_outcome_held_valuation as held
from tests.integration.investment import test_b0_common_outcome_mark_grid as grid
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_outcome_ledger_cut_readback as ledger
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_same_cut_portfolio_metrics as metrics
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.protected_shared_cut_market_fixture import _HISTORY, _POLICY_WIRE

_ARMS = ("Q0", "A1", "A2")
_DAY = timedelta(days=1)
_BUY_PRICE_MINOR = 137
_BUY_QUANTITY = 2
_OPENING_CASH_MINOR = 1_000
_OPENING_QUANTITY = 10
_TARGET_PRICES = (_BUY_PRICE_MINOR, _BUY_PRICE_MINOR, 160, 151)
_BENCHMARK_PRICES = (100, 100, 105, 103)
_PORTFOLIO_METRICS = ("return_ppm", "drawdown_ppm", "turnover_ppm", "exposure_ppm", "fee_minor", "model_cost_minor")
_FILL_FEE_KEY = tuple(dict.fromkeys((
    *genesis._IDENTITY, *phase._UNIT_KEY, "execution_window_id",
    "order_id", "order_version", "order_sha256", "fill_id", "fill_ordinal", "fill_sha256",
    "bundle_effect_kind", "bundle_effect_ordinal", "execution_effect_bundle_id", "effect_bundle_version", "effect_bundle_sha256",
)))
_BUY_FILL = text(f"""
    SELECT e.economic_commit_ordinal, f.fill_side, f.security_id, f.quantity, f.price_minor,
           f.notional_minor, fee.incremental_fee_minor, f.occurred_at
    FROM dayu_platform.execution_effect_bundles e
    JOIN dayu_platform.shadow_fills f
      USING (tenant_id,execution_effect_bundle_id,effect_bundle_version,effect_bundle_sha256)
    LEFT JOIN dayu_platform.shadow_fee_accruals fee
      ON {" AND ".join(f"fee.{key}=f.{key}" for key in _FILL_FEE_KEY)}
    WHERE {" AND ".join(f"e.{key}=:{key}" for key in dict.fromkeys((*genesis._IDENTITY, *phase._UNIT_KEY)))}
      AND e.effect_kind='FILL'
""")


@dataclass(frozen=True, slots=True)
class HeldBuyVetoMarket:
    """保留持仓与基准证券的合成审批时点、价格和前向收益预期。"""

    security_id: UUID
    benchmark_security_id: UUID
    start_at: datetime
    opening_at: datetime
    interior_at: datetime
    as_of_at: datetime
    opening_price_minor: int
    interior_price_minor: int
    close_price_minor: int
    benchmark_start_price_minor: int
    benchmark_close_price_minor: int
    forward_returns_ppm: tuple[int, int, int]


def held_buy_veto_return_window_seconds(conn: Connection) -> int:
    """以实际数据库日期和合成开仓前置时点计算首份策略的整数观察窗口。"""
    now = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
    assert isinstance(now, datetime)
    days = (now.astimezone(timezone.utc).date() - buy._OPENING_AT.date()).days + 2
    assert 3 <= days <= 365
    return days * 86_400


def install_held_buy_veto_market_fixture(conn: Connection) -> None:
    """安装已固定摘要的原生估值网格，摘要漂移时拒绝。"""
    grid.install_outcome_mark_grid_fixture(conn)


def _mark_inputs(conn: Connection, checkpoints: tuple[Row, ...], start: datetime, end: datetime) -> tuple[UUID, datetime, datetime]:
    """从 Q74、Q48 和 Q46 读取实际开仓和成交时钟；任一臂来源不符时拒绝。"""
    assert tuple(row["arm_code"] for row in checkpoints) == _ARMS
    assert tuple(row["state"] for row in checkpoints) == ("SETTLED", "NO_EFFECT_CLOSED", "NO_EFFECT_CLOSED")
    q0, a1, a2 = checkpoints
    history = conn.execute(_HISTORY, q0).all()
    assert [(ordinal, kind) for ordinal, kind, _ in history] == list(enumerate((
        "ECONOMIC_GENESIS", "OPENING", "ADMISSION", "FILL", "SETTLEMENT",
    )))
    _, opening, admitted, filled, settled = (row.created_at.astimezone(timezone.utc) for row in history)
    interior = opening + _DAY
    assert start < opening < interior < admitted <= filled <= settled <= end
    assert len({point.date() for point in (start, opening, interior, end)}) == 4
    assert (end.date() - start.date()).days <= 365
    for peer in (a1, a2):
        peer_history = conn.execute(_HISTORY, peer).all()
        assert [(ordinal, kind) for ordinal, kind, _ in peer_history] == [
            (0, "ECONOMIC_GENESIS"), (1, "OPENING"), (2, "ADMISSION"),
        ]
        assert peer_history[1].created_at == opening
        assert interior < peer_history[-1].created_at <= end
        assert conn.execute(_BUY_FILL, peer).first() is None
    fill = conn.execute(_BUY_FILL, q0).one()
    security = q0["security_id"]
    assert isinstance(security, UUID)
    assert fill == (3, "BUY", security, _BUY_QUANTITY, _BUY_PRICE_MINOR, _BUY_QUANTITY * _BUY_PRICE_MINOR, 0, filled)
    return security, opening, interior


def bind_held_buy_veto_market_fixture(
    conn: Connection, keys: Row, checkpoints: tuple[Row, ...], monkeypatch: pytest.MonkeyPatch,
) -> HeldBuyVetoMarket:
    """给已绑定原生 Q70 的 Q53 DRAFT 审批完整合成交易日历和同网格的 O41 端点。

    Args:
        conn: 独立合成审批的管理事务。
        keys: Q53 完整身份和租户别名，期望覆盖一个正向收益。
        checkpoints: 与该单元相关的 Q0/A1/A2 原生 Q48 依次排列。
        monkeypatch: 原格式报价和日历构造期间的局部夹具替换器。
    Returns:
        同日历的持仓及基准证券、四个采样时点和独立收益预期。
    Raises:
        AssertionError: 已封存策略、真实开仓时钟、共同截点或审批上下文失配。
        SQLAlchemyError: 原生日历、市场或回报审批拒绝。
    """
    phase.snapshots._set_tenant(conn, keys["tenant_id"])
    common = dict(conn.execute(forward._COMMON, keys).mappings().one())
    assert (common["snapshot_state"], common["row_version"], common["expected_forward_snapshot_count"]) == ("DRAFT", 0, 1)
    assert (common["return_anchor_kind"], common["return_anchor_timezone"], common["return_method_version"]) == (
        "OUTCOME_AS_OF", "UTC", 1,
    )
    assert common["outcome_snapshot_sha256"] == keys["outcome_snapshot_sha256"]
    assert all(common[field] == cp[field] for cp in checkpoints for field in genesis._IDENTITY[:4])
    start, end = (common[key] for key in ("return_observation_start_at", "as_of_at"))
    assert isinstance(start, datetime) and isinstance(end, datetime)
    start, end = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
    assert common["return_observation_end_at"] == end
    assert end - start == timedelta(seconds=common["return_window_seconds"])
    assert isinstance(common["cutoff_at"], datetime) and end <= common["cutoff_at"]
    policy_bytes = conn.execute(_POLICY_WIRE, common).scalar_one()
    assert isinstance(policy_bytes, bytes)
    policy = loads(policy_bytes)
    assert all(policy[name] == common[name] for name in forward._POLICY_NAMES)
    assert policy["currency_unit"] == {"currency": "USD", "minor_unit_exponent": 2}
    assert codec._canonical(policy) == policy_bytes

    security, opening, interior = _mark_inputs(conn, checkpoints, start, end)
    tenant = common["tenant_id"]
    assert isinstance(tenant, UUID)
    benchmark = present.seed_forward_benchmark_fixture(conn, tenant)
    times = (start, opening, interior, end)
    marks = tuple(
        (instrument, at, price)
        for instrument, prices in ((security, _TARGET_PRICES), (benchmark, _BENCHMARK_PRICES))
        for at, price in zip(times, prices, strict=True)
    )
    assert benchmark != security
    approval = calendar.bind_complete_outcome_calendar_fixture(conn, keys, start, end, monkeypatch, marks=marks)
    assert isinstance(conn.execute(calendar._REGISTER, approval).scalar_one(), datetime)
    mark_grid_hash = conn.execute(present._APPROVED, keys).scalar_one()
    assert isinstance(mark_grid_hash, str) and len(mark_grid_hash) == 64
    assert isinstance(conn.execute(present._REGISTER, {
        **keys, "benchmark_security_id": benchmark, "mark_grid_sha256": mark_grid_hash,
        "release_review_id": uuid4(), "release_review_sha256": sha256(b"synthetic held BUY and VETO forward review").hexdigest(),
    }).scalar_one(), datetime)
    assert conn.execute(_POLICY_WIRE, common).scalar_one() == policy_bytes
    current = dict(conn.execute(forward._COMMON, keys).mappings().one())
    assert (current["market_snapshot_sha256"], current["calendar_snapshot_sha256"], current["valuation_method"]) == (
        approval["market_event_snapshot_sha256"], approval["calendar_snapshot_sha256"], "REVIEWED_OFFICIAL_CLOSE_V1",
    )

    target = (_TARGET_PRICES[-1] - _TARGET_PRICES[0]) * 1_000_000 // _TARGET_PRICES[0]
    benchmark_return = (_BENCHMARK_PRICES[-1] - _BENCHMARK_PRICES[0]) * 1_000_000 // _BENCHMARK_PRICES[0]
    return HeldBuyVetoMarket(
        security, benchmark, start, opening, interior, end, *_TARGET_PRICES[1:],
        _BENCHMARK_PRICES[0], _BENCHMARK_PRICES[-1], (target, benchmark_return, target - benchmark_return),
    )


def assert_held_buy_veto_metrics(
    conn: Connection, keys: Row, cuts: list[Row], valuations: list[Row], outcomes: list[Row], market: HeldBuyVetoMarket,
) -> None:
    """用独立的合成开仓、价格和原 Q71 分摊计算审查后的三臂 Q54/Q55。"""
    arms: list[PortfolioMetricArmV1] = []
    for cut in cuts:
        arm_id, arm_code = cut["arm_id"], cut["arm_code"]
        assert isinstance(arm_id, UUID) and isinstance(arm_code, str)
        arms.append(PortfolioMetricArmV1(arm_id, ArmCode(arm_code)))
    assert tuple(arm.arm_code.value for arm in arms) == _ARMS
    assert keys["as_of_at"] == market.as_of_at
    fill_notional = _BUY_QUANTITY * _BUY_PRICE_MINOR
    for arm, cut, valuation, outcome in zip(arms, cuts, valuations, outcomes, strict=True):
        bought = arm.arm_code is ArmCode.Q0
        cash = _OPENING_CASH_MINOR - fill_notional if bought else _OPENING_CASH_MINOR
        quantity = _OPENING_QUANTITY + _BUY_QUANTITY if bought else _OPENING_QUANTITY
        market_value = quantity * market.close_price_minor
        held._assert_values(valuation, cut, cash, market_value)
        for key in (*genesis._IDENTITY, *ledger._BOUNDARY[4:]):
            assert outcome[key] == valuation[key] == cut[key]
        assert outcome["portfolio_snapshot_sha256"] == valuation["portfolio_snapshot_sha256"]
        assert all(outcome[key] == keys[key] for key in ledger._BOUNDARY)

        points = (
            PortfolioMetricValuedPointV1(0, _OPENING_CASH_MINOR, _OPENING_QUANTITY * market.opening_price_minor, 0, 0),
            PortfolioMetricValuedPointV1(1, _OPENING_CASH_MINOR, _OPENING_QUANTITY * market.interior_price_minor, 0, 0),
            PortfolioMetricValuedPointV1(2, cash, market_value, 0, 0),
        )
        fills = (PortfolioMetricFillContributionV1(0, fill_notional),) if bought else ()
        source_cost, contributions = three._read_arm_cost(conn, keys, cut)
        expected = compute_portfolio_metrics_v1(
            PortfolioMetricInputsV1(arm, tuple(arms), points, fills, (), contributions), limits=metrics._LIMITS,
        )
        assert (expected.fee_minor, expected.model_cost_minor) == (0, 3 if bought else 0)
        assert expected.return_ppm > 0 and expected.drawdown_ppm > 0
        assert (expected.turnover_ppm > 0) == bought
        assert tuple(outcome[name] for name in _PORTFOLIO_METRICS) == (
            expected.return_ppm, expected.drawdown_ppm, expected.turnover_ppm, expected.exposure_ppm,
            expected.fee_minor, expected.model_cost_minor,
        )
        assert source_cost["source_cost_set_expected_invocation_count"] == 1
        assert source_cost["arm_cost_entry_count"] == int(bought)
        for key in (
            "source_cost_set_expected_invocation_count", "source_cost_set_invocation_population_manifest_root_sha256",
            "arm_cost_allocation_state", "arm_cost_entry_count", "effective_cost_basis", "billing_status",
        ):
            assert outcome[key] == source_cost[key]
