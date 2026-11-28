"""在隔离 PG16 上核对原生费用投影与首笔 BUY 的现金上限。"""

from decimal import Decimal
from hashlib import sha256

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.execution_math import (
    CumulativeExecution,
    ExecutionPrice,
    FeeComponent,
    FeeRate,
    FeeSchedule,
    buy_cash_ceiling,
    cumulative_fee,
    incremental_fee,
    price_band,
)
from dayu.investment.domain.native_fill_cost import NativeBuyCostRuleV1, compute_native_buy_cost_basis_v1
from tests.integration.investment import o15_fill_history as fixture
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_o44_reservation_runtime as physical
from tests.integration.investment.test_b0_o15_replay_runtime import normal_settlement_pg as normal_settlement_pg

from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration

_CURRENCY = "USD"
_REFERENCE = ExecutionPrice(137, _CURRENCY)
_SLIPPAGE_PPM = 25_000
_COMPONENTS = (
    FeeComponent("commission", FeeRate(1, 100), FeeRate(0, 1), 1, 5, 17),
    FeeComponent("unit_charge", FeeRate(0, 1), FeeRate(3, 2), 0, 0, None),
)
_SCHEDULE = FeeSchedule(_CURRENCY, _COMPONENTS)
_DOMAIN = "DAYU_FEE_TAX_SLIPPAGE_POLICY_V1"
_FEE = text("""
    SELECT dayu_platform.fee_cumulative_v1(p, 'BUY', :quantity, :notional)
    FROM dayu_platform.quant_experiment_units u
    JOIN dayu_platform.quant_policy_snapshots p
      USING (tenant_id, policy_snapshot_id, policy_snapshot_version, policy_snapshot_sha256)
    WHERE u.tenant_id=:tenant_id AND u.unit_id=:unit_id AND u.unit_version=:unit_version AND u.unit_sha256=:unit_sha256
""")
_POLICY = text("""
    UPDATE dayu_platform.quant_policy_snapshots p
    SET policy_bytes=:policy_bytes, fee_tax_slippage_sha256=:policy_digest
    FROM dayu_platform.quant_experiment_units u
    WHERE (p.tenant_id, p.policy_snapshot_id, p.policy_snapshot_version, p.policy_snapshot_sha256) =
          (u.tenant_id, u.policy_snapshot_id, u.policy_snapshot_version, u.policy_snapshot_sha256)
      AND (u.tenant_id, u.unit_id, u.unit_version, u.unit_sha256) =
          (:tenant_id, :unit_id, :unit_version, :unit_sha256)
    RETURNING dayu_platform.fee_policy_projection_json_v1(p)
""")


def seed_nonzero_fee_projection(conn: Connection, scope: dict[str, SqlScalar]) -> None:
    """为固定合成单元写入非零费用投影。返回无，摘要或数据库校验失败时抛异常。"""
    fixture._seed_zero_fee_policy(conn, scope)
    document = conn.execute(text("""
        SELECT convert_from(p.policy_bytes, 'UTF8')::jsonb
        FROM dayu_platform.quant_experiment_units u
        JOIN dayu_platform.quant_policy_snapshots p
          USING (tenant_id, policy_snapshot_id, policy_snapshot_version, policy_snapshot_sha256)
        WHERE u.tenant_id=:tenant_id AND u.unit_id=:unit_id
    """), scope).scalar_one()
    document["buy_fees"] = [
        {
            "component_key": component.component_key,
            "notional_rate": {
                "numerator": component.notional_rate.numerator, "denominator": component.notional_rate.denominator,
            },
            "quantity_rate": {
                "numerator": component.quantity_rate.numerator, "denominator": component.quantity_rate.denominator,
            },
            "fixed_minor": component.fixed_minor, "minimum_minor": component.minimum_minor,
            "maximum_minor": (
                {"kind": "NONE"} if component.maximum_minor is None
                else {"kind": "VALUE", "value": component.maximum_minor}
            ),
        }
        for component in _COMPONENTS
    ]
    document["slippage_ppm"] = _SLIPPAGE_PPM
    fee_projection = {
        key: document[key] for key in (
            "buy_fees", "sell_fees", "slippage_ppm", "currency_unit", "fee_method", "unit_policy_manifest",
        )
    }
    projection = codec._canonical(fee_projection)
    digest = sha256(_DOMAIN.encode() + b"\x00" + projection).hexdigest()
    document["fee_tax_slippage_sha256"] = digest
    assert conn.execute(_POLICY, {
        **scope, "policy_bytes": codec._canonical(document), "policy_digest": digest,
    }).scalar_one().encode() == projection


def test_native_buy_fee_projection_matches_cash_ceiling_and_cost(normal_settlement_pg: Engine) -> None:
    """在原 P1 策略及 Q12 父键上比较非零累计费、增量、上限和成本拆分，失配抛断言。"""
    engine = normal_settlement_pg
    portfolio, _ = runtime._genesis(engine)
    with engine.begin() as conn:
        phase.snapshots._set_tenant(conn, portfolio["tenant_id"])
        opened, _ = runtime._advance(conn, portfolio, runtime._OPENING)
        scope = physical.seed_risk_chain(conn, opened, runtime._lot(conn, opened), side="BUY")
        seed_nonzero_fee_projection(conn, scope)

    with engine.begin() as conn:
        phase.snapshots._set_tenant(conn, scope["tenant_id"])
        upper = price_band(_REFERENCE, _SLIPPAGE_PPM).upper_minor
        assert upper == 141
        first = incremental_fee(_SCHEDULE, CumulativeExecution(0, 0, 0), 2, 2 * upper)
        assert first.incremental_fee_minor == first.cumulative_fee_minor == 8
        for quantity in (0, 1, 2, 20):
            notional = quantity * upper
            sql = conn.execute(_FEE, {**scope, "quantity": quantity, "notional": notional}).scalar_one()
            assert isinstance(sql, Decimal) and sql == cumulative_fee(_SCHEDULE, quantity, notional)
            assert buy_cash_ceiling(_SCHEDULE, quantity, _REFERENCE, _SLIPPAGE_PPM) == notional + sql
        final = incremental_fee(
            _SCHEDULE, CumulativeExecution(2, 2 * upper, first.cumulative_fee_minor), 20, 20 * upper,
        )
        assert (final.cumulative_fee_minor, final.incremental_fee_minor) == (47, 39)
        cost = compute_native_buy_cost_basis_v1(
            2, upper, 2 * upper, first.incremental_fee_minor, NativeBuyCostRuleV1.TRADE_PRICE_FEE_EXPENSE_V1,
        )
        assert (cost.acquisition_notional_minor, cost.fee_expense_minor) == (282, 8)
        assert buy_cash_ceiling(_SCHEDULE, 2, _REFERENCE, _SLIPPAGE_PPM) == 290

    with engine.connect() as conn, conn.begin() as tx:
        conn.execute(text("""
            UPDATE dayu_platform.quant_policy_snapshots SET fee_tax_slippage_sha256=repeat('0', 64)
            WHERE tenant_id=:tenant_id
        """), scope)
        with pytest.raises(DBAPIError) as rejected, conn.begin_nested():
            conn.execute(_FEE, {**scope, "quantity": 2, "notional": 282}).scalar_one()
        runtime._assert_rejection(rejected.value, "23514", "FEE_CHAIN_CONSTRAINT_VIOLATION")
        tx.rollback()
