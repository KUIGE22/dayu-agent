"""用实际首笔准入、完整原单位政策和合成市场读取锁后 BUY 成交计划。"""

from datetime import datetime, timedelta
from functools import partial

import pytest
from sqlalchemy import Engine, text

from tests.integration.investment import test_b0_buy_admission_write as admission
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_buy_locked_capture as locked
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_fill_source_selection as sources
from tests.integration.investment import test_b0_shadow_post_lock_buy_preflight as preflight
from tests.integration.investment.buy_fill_economic_fixture import seed_buy_fill_unit_policy
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg

pytestmark = pytest.mark.integration
_PATH = locked.funding._PLAN / "buy-fill-economic-source.sql"
_SHA = "bf5be3d62075bada12803aff88370aeafd27665c8d35ed61e0609aa2c6f3ee26"
_FUNCTION = "dayu_shadow_execution._plan_locked_initial_buy_fill_v1"
_BRIDGE = "dayu_shadow_execution._fixture_buy_fill_economics"
_CALL = text(f"SELECT * FROM {_BRIDGE}({preflight._ARGS})")


def _install(admin: Engine) -> None:
    """安装原 BUY 写入及私有成交计划。SQL 与 PostgreSQL 拒绝直接传播。"""
    admission._install(admin)
    with admin.begin() as conn:
        conn.exec_driver_sql(codec._pinned(_PATH, _SHA).decode(), execution_options=archive._NO_PARAMETERS)
        conn.exec_driver_sql(f"""
            CREATE FUNCTION {_BRIDGE}{sources._BRIDGE_ARGS} RETURNS SETOF jsonb
            LANGUAGE plpgsql VOLATILE SECURITY DEFINER
            SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp
            SET row_security=on SET TimeZone='UTC'
            AS $$
            BEGIN
                PERFORM dayu_shadow_execution._admit_execution_claim_v1($1,$2,$3,$4,$5,$6);
                RETURN QUERY SELECT to_jsonb(p) FROM {_FUNCTION}($1,$2,$3,$4,$5) p;
            END;
            $$;
            ALTER FUNCTION {_BRIDGE}{sources._BRIDGE_ARGS} OWNER TO {v6._OWNER};
            REVOKE ALL ON FUNCTION {_BRIDGE}{sources._BRIDGE_ARGS} FROM PUBLIC;
            GRANT EXECUTE ON FUNCTION {_BRIDGE}{sources._BRIDGE_ARGS} TO dayu_platform_app;
        """, execution_options=archive._NO_PARAMETERS)


@pytest.mark.parametrize("case", ["valid", "fees", "cap", "expired"])
def test_first_buy_fill_requires_real_unit_policy_reservation_and_future_settlement(
    shadow_v6_candidate_pg: tuple[Engine, Engine], case: str,
) -> None:
    """真实准入后证明成交金额，拒绝超单位政策或已过开盘。"""
    admin, app = shadow_v6_candidate_pg
    _install(admin)
    with admin.begin() as conn:
        clock = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
    assert isinstance(clock, datetime)
    next_open = sources._NEXT_OPEN if case == "expired" else clock + timedelta(days=1)
    claim, captures, digest = locked._issued_locked_capture(
        admin, app, next_open=next_open,
        source_callback=partial(seed_buy_fill_unit_policy, limit=1 if case == "cap" else 100, nonzero_fees=case == "fees"),
    )
    v6._assert_rejected(app, _CALL, claim, "55000", "SHADOW_INITIAL_BUY_ADMISSION_REQUIRED")
    with app.begin() as conn:
        v6._tenant(conn, claim)
        assert conn.execute(admission._CALL, claim).scalar_one()["replayed"] is False
    before = admission._snapshot(admin)
    if case == "cap":
        v6._assert_rejected(app, _CALL, claim, "23514", "SHADOW_INITIAL_BUY_FILL_AMOUNT_INVALID")
    elif case == "expired":
        v6._assert_rejected(app, _CALL, claim, "23514", "SHADOW_INITIAL_BUY_FILL_TIME_INVALID")
    else:
        with app.begin() as conn:
            v6._tenant(conn, claim)
            planned = conn.execute(_CALL, claim).scalar_one()
        assert (planned["fill_ordinal"], planned["quantity"], planned["price_minor"], planned["notional_minor"]) == (
            0, 2, 137, 274,
        )
        fees_and_cash = (8, 282, 8, 0) if case == "fees" else (0, 274, 0, 0)
        assert (planned["incremental_fee_minor"], planned["reservation_consumed_minor"],
                planned["reservation_released_minor"], planned["reservation_remaining_minor"]) == fees_and_cash
        assert planned["reservation_before"]["remaining_amount"] == (290 if case == "fees" else 274)
        assert planned["checkpoint_before"]["state"] == "PROPOSAL_INCLUDED"
        assert planned["market_snapshot_sha256"] != planned["simulation"]["artifact_content_sha256"]
        assert planned["unit_policy_artifact"] == captures["unit_policy_artifact"]
        assert planned["simulation_policy_sha256"] == digest
        assert len(planned["lots_before"]) == 1 and len(planned["order_events_before"]) == 2
        assert datetime.fromisoformat(planned["next_open_at"]) == next_open
        assert datetime.fromisoformat(planned["settlement_deadline_at"]) == next_open + timedelta(seconds=30)
    assert admission._snapshot(admin) == before
