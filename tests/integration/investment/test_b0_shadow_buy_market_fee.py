"""在同一只读 PostgreSQL 截面串接合成 BUY 市场参考与原 R19 费用。"""

from dataclasses import asdict
from decimal import Decimal
from json import loads

import pytest
from sqlalchemy import Connection, Engine, text

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.execution_math import ExecutionPrice, FeeComponent, FeeRate, FeeSchedule, buy_cash_ceiling, price_band
from tests.integration.investment import o15_fill_history as fill
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_buy_market_reference as market
from tests.integration.investment import test_b0_shadow_buy_population as population
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment.test_b0_shadow_buy_fee_math import _DOMAIN, _SCHEDULE, _SLIPPAGE_PPM
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration

_UNIT_KEY = ", ".join(phase._UNIT_KEY)
_POLICY_KEYS = (
    "buy_fees", "sell_fees", "slippage_ppm", "currency_unit", "fee_method", "unit_policy_manifest",
)
_SOURCE = f"""
FROM dayu_shadow_execution._read_single_buy_population_v1(:tenant, :request) AS population
CROSS JOIN LATERAL (SELECT (population.line).*) AS l
JOIN dayu_platform.quant_experiment_units AS u USING ({_UNIT_KEY})
JOIN dayu_platform.quant_policy_snapshots AS p
  USING (tenant_id, policy_snapshot_id, policy_snapshot_version, policy_snapshot_sha256)
"""
_READ_R19 = text(f"""
SELECT (population.risk).accepted_delta_quantity, p.currency,
       dayu_platform.fee_policy_projection_json_v1(p)
{_SOURCE}
""")
_FEE_R19 = text(f"""
SELECT dayu_platform.fee_cumulative_v1(p, 'BUY', (population.risk).accepted_delta_quantity, :notional)
{_SOURCE}
""")
_POLICY = text(f"""
SELECT convert_from(p.policy_bytes, 'UTF8')::jsonb
FROM dayu_platform.quant_experiment_units AS u
JOIN dayu_platform.quant_policy_snapshots AS p
  USING (tenant_id, policy_snapshot_id, policy_snapshot_version, policy_snapshot_sha256)
WHERE {' AND '.join(f'u.{column}=:{column}' for column in phase._UNIT_KEY)}
""")


def _seed_market_fee(conn: Connection, scope: dict[str, SqlScalar]) -> str:
    """以已有夹具写入市场和非零 R19 费率，返回请求提案摘要；失败时传播数据库异常。"""
    proposal = market._seed_market(conn, scope, deviation="none")
    fill._seed_zero_fee_policy(conn, scope)
    document: JsonValue = conn.execute(_POLICY, scope).scalar_one()
    assert isinstance(document, dict)
    components: list[JsonValue] = []
    for component in _SCHEDULE.components:
        fields = asdict(component)
        fields["maximum_minor"] = (
            {"kind": "NONE"} if component.maximum_minor is None
            else {"kind": "VALUE", "value": component.maximum_minor}
        )
        components.append(fields)
    document["buy_fees"] = components
    document["slippage_ppm"] = _SLIPPAGE_PPM
    projection = codec._canonical({key: document[key] for key in _POLICY_KEYS})
    digest = codec._domain_hash(_DOMAIN, projection)
    document["fee_tax_slippage_sha256"] = digest
    params = {**scope, "policy_bytes": codec._canonical(document), "policy_digest": digest}
    observed = conn.execute(text(f"""
        UPDATE dayu_platform.quant_policy_snapshots AS p
        SET policy_bytes=:policy_bytes, fee_tax_slippage_sha256=:policy_digest
        FROM dayu_platform.quant_experiment_units AS u
        WHERE (p.tenant_id, p.policy_snapshot_id, p.policy_snapshot_version, p.policy_snapshot_sha256) =
              (u.tenant_id, u.policy_snapshot_id, u.policy_snapshot_version, u.policy_snapshot_sha256)
          AND {' AND '.join(f'u.{column}=:{column}' for column in phase._UNIT_KEY)}
        RETURNING dayu_platform.fee_policy_projection_json_v1(p)
    """), params).scalar_one()
    assert isinstance(observed, str) and observed.encode() == projection
    return proposal


def test_native_r19_cash_ceiling_from_retained_market_reference(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """同一原生请求定位报价、Q42 数量与 Q09 费用；写入或费用失配时抛断言。"""
    admin, app = shadow_v6_candidate_pg
    with admin.begin() as conn:
        population._install(conn)
        conn.exec_driver_sql(codec._pinned(market._SQL, market._SQL_SHA).decode(), execution_options=archive._NO_PARAMETERS)
        # 仅给测试所有者读取原 fee_cumulative 所需的 Q09 复合参数，保留原 FORCE RLS。
        conn.exec_driver_sql(f"GRANT SELECT ON dayu_platform.quant_policy_snapshots TO {v6._OWNER}")
    params, _ = v6._seed_request(admin, seal_fixture=_seed_market_fee)
    with app.begin() as conn:
        v6._tenant(conn, params)
        assert conn.execute(v6._ISSUE, params).scalar_one() == params["request"]

    admin.dispose()
    reader = admin.execution_options(isolation_level="REPEATABLE READ")
    with reader.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, params)
        expected_artifact = conn.execute(market._EXPECTED_ARTIFACT, params).scalar_one()
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert tuple(conn.exec_driver_sql(population._WRITE_COUNTS).one()) == (0, 0, 0)
        digest, quote, event = conn.execute(market._READ, params).one()
        assert digest == expected_artifact and event == market._TIMESTAMP
        assert isinstance(quote, Decimal) and quote == 137
        quantity, currency, policy_wire = conn.execute(_READ_R19, params).one()
        assert isinstance(quantity, Decimal) and quantity == 2 and currency == _SCHEDULE.currency
        assert isinstance(policy_wire, str)
        policy = loads(policy_wire)
        slippage = policy["slippage_ppm"]
        assert slippage == _SLIPPAGE_PPM and policy["currency_unit"]["currency"] == currency
        components = tuple(
            FeeComponent(
                component["component_key"], FeeRate(**component["notional_rate"]), FeeRate(**component["quantity_rate"]),
                component["fixed_minor"], component["minimum_minor"], component["maximum_minor"].get("value"),
            )
            for component in policy["buy_fees"]
        )
        schedule = FeeSchedule(currency, components)
        assert schedule == _SCHEDULE and policy["sell_fees"] == []
        reference = ExecutionPrice(int(quote), currency)
        upper = price_band(reference, slippage).upper_minor
        notional = upper * int(quantity)
        native_fee = conn.execute(_FEE_R19, {**params, "notional": notional}).scalar_one()
        assert (upper, notional, native_fee) == (141, 282, 8)
        assert buy_cash_ceiling(schedule, int(quantity), reference, slippage) == notional + native_fee == 290
        assert tuple(conn.exec_driver_sql(population._WRITE_COUNTS).one()) == (0, 0, 0)
