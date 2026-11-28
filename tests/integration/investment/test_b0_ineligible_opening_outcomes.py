"""以原 O44 开仓和同事务 Q85 验证全不合格批次的现金 Q54/Q55。"""

from datetime import datetime
from decimal import Decimal

import pytest
from sqlalchemy import Engine

from tests.integration.investment import test_b0_common_outcome_cash_valuation as cash
from tests.integration.investment import test_b0_common_outcome_cut as ingress
from tests.integration.investment import test_b0_ineligible_checkpoints as checkpoints
from tests.integration.investment import test_b0_ineligible_proposal_finalization as proposals
from tests.integration.investment import test_b0_ineligible_treatment_lines as treatment
from tests.integration.investment import test_b0_ineligible_unit_transitions as transitions
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_portfolio_outcome_cash as outcomes
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment import test_b0_unit_outcome_ineligible as unit_outcomes
from tests.integration.investment.native_ineligible_opening import fund_ineligible_genesis_portfolios
from tests.integration.investment.native_model_cost_set import install_cost_set_guard
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration


def test_all_ineligible_portfolios_have_real_opening_tails_and_cash_outcomes(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """保留三臂原开仓与现金结果，原始键、时间或成本失配时失败。"""
    admin, _ = shadow_v6_candidate_pg
    ingress.deployment._install(admin)
    system.install_staged_o15_confirmation_fixture(admin)
    with admin.begin() as conn:
        treatment.install_ineligible_treatment_fixture(conn)
        proposals.install_ineligible_proposals_fixture(conn)
        checkpoints.install_ineligible_checkpoints_fixture(conn)
        transitions.install_ineligible_unit_transitions_fixture(conn)
        ingress.install_common_outcome_cut_fixture(conn)
        install_cost_set_guard(conn)
        cash._install(conn)
        for filename, digest in outcomes._SOURCES:
            conn.exec_driver_sql(codec._pinned(outcomes._PATH / filename, digest).decode(),
                                 execution_options=archive._NO_PARAMETERS)
    unit, last = treatment._seed(admin, opening_quantities=(0, 0, 0))
    with admin.begin() as conn:
        v6._tenant(conn, unit)
        opening_at = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
        assert isinstance(opening_at, datetime)
        fund_ineligible_genesis_portfolios(conn, unit, opening_at)
        assert conn.exec_driver_sql("""
            UPDATE dayu_platform.baseline_allocation_batches SET state='SEALED',row_version=1,sealed_at=created_at
            WHERE tenant_id=%(tenant_id)s AND baseline_allocation_batch_id=%(baseline_allocation_batch_id)s
        """, last).rowcount == 1
        for name, digest in unit_outcomes.population._FILES:
            conn.exec_driver_sql(codec._pinned(unit_outcomes.population._FIXTURE / name, digest).decode(),
                                 execution_options=archive._NO_PARAMETERS)
    with system.staged_system_engine(admin) as executor:
        with executor.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, unit)
            assert len(conn.execute(treatment._CALL, unit).all()) == 3
            decided = dict(conn.execute(transitions._CALL, transitions._advance_params(unit)).mappings().one())
            assert len(conn.execute(proposals._CALL, unit).all()) == 3
            assert len(conn.execute(checkpoints._CALL, unit).all()) == 3
            pending = dict(conn.execute(transitions._CALL, transitions._advance_params(decided)).mappings().one())
    keys = unit_outcomes._common_draft(admin, {**pending, "tenant": unit["tenant"]})
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, keys)
        cuts = ingress.owner_cut_rows(conn, keys)
        assert [(row["arm_code"], row["economic_commit_ordinal"], row["last_transaction_economic_commit_ordinal"],
                 row["last_economic_transaction_ordinal"]) for row in cuts] == [
            ("Q0", 1, 1, 0), ("A1", 1, 1, 0), ("A2", 1, 1, 0),
        ]
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        for cut in cuts:
            snap = conn.execute(cash._CAPTURE, cut).mappings().one()
            summary = conn.execute(outcomes._OUTCOME, cut).mappings().one()
            assert snap["portfolio_snapshot_sha256"] == summary["portfolio_snapshot_sha256"]
            assert (snap["cash_minor"], snap["market_value_minor"], snap["reserved_minor"]) == (
                Decimal(1000), Decimal(0), Decimal(0),
            )
            assert (summary["return_ppm"], summary["fee_minor"], summary["model_cost_minor"]) == (
                0, Decimal(0), Decimal(0),
            )
