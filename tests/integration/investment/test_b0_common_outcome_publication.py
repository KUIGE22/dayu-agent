"""经实际原生三臂父链、七个派生根和客户端断线证明 O33 发布。"""

from collections.abc import Callable
from datetime import datetime, timedelta

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_common_outcome_cash_valuation as cash
from tests.integration.investment import test_b0_common_outcome_confidence as confidence
from tests.integration.investment import test_b0_common_outcome_cut as ingress
from tests.integration.investment import test_b0_common_outcome_empirical as empirical
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_common_outcome_mark_grid as grid
from tests.integration.investment import test_b0_common_outcome_pairs as pairs
from tests.integration.investment import test_b0_common_outcome_reject_avoided_loss as avoided
from tests.integration.investment import test_b0_common_outcome_held_valuation as held
from tests.integration.investment import test_b0_experiment_population_guards as population
from tests.integration.investment import test_b0_human_brief_outcome_items as brief
from tests.integration.investment import test_b0_ineligible_checkpoints as checkpoints
from tests.integration.investment import test_b0_ineligible_proposal_finalization as proposal
from tests.integration.investment import test_b0_ineligible_treatment_lines as treatment
from tests.integration.investment import test_b0_ineligible_unit_transitions as transitions
from tests.integration.investment import test_b0_native_sealed_outcome_views as views
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_portfolio_outcome_cash as cash_outcome
from tests.integration.investment import test_b0_portfolio_outcome_held as portfolio
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment import test_b0_unit_outcome_ineligible as unit_outcome
from tests.integration.investment.native_ineligible_opening import fund_ineligible_genesis_portfolios
from tests.integration.investment.native_model_cost_set import install_cost_set_guard
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_ACK = "synthetic O33 publication COMMIT ACK loss"
_METRIC_COUNT = 16
_ARMS = ("Q0", "A1", "A2")
_ROW = text("""
    SELECT * FROM dayu_platform.common_outcome_snapshots
    WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
""")
_UNIT_ORDER = "decision_batch_id,unit_id,unit_version"
_ROOTS = (
    ("portfolio_snapshot", "PORTFOLIO_SNAPSHOTS", "shadow_portfolio_snapshots", "CASE arm_code WHEN 'Q0' THEN 0 WHEN 'A1' THEN 1 ELSE 2 END"),
    ("portfolio_outcome", "PORTFOLIO_OUTCOMES", "portfolio_outcomes", "CASE arm_code WHEN 'Q0' THEN 0 WHEN 'A1' THEN 1 ELSE 2 END"),
    ("unit_outcome", "UNIT_OUTCOMES", "unit_outcomes",
     f"{_UNIT_ORDER},CASE arm_code WHEN 'Q0' THEN 0 WHEN 'A1' THEN 1 ELSE 2 END"),
    ("forward_snapshot", "FORWARD_SNAPSHOTS", "common_forward_return_snapshots",
     f"{_UNIT_ORDER},forward_snapshot_id,forward_snapshot_version"),
    ("label", "CORRECTNESS_LABELS", "assessment_correctness_labels", f"{_UNIT_ORDER},assessment_id,assessment_version"),
    ("pair_comparison", "PAIR_COMPARISONS", "pair_deltas",
     f"{_UNIT_ORDER},CASE left_arm_code WHEN 'Q0' THEN 0 ELSE 1 END,right_arm_code"),
    ("calibration_metric", "CALIBRATION_METRICS", "assessment_calibration_metrics",
     'metric_code COLLATE "C",decision_bucket COLLATE "C",confidence_lower_ppm,confidence_upper_ppm,bucket_key_sha256 COLLATE "C"'),
)


def _install_and_seed(
    admin: Engine, *, prepare_brief_policy: Callable[[Connection, final._Row], final._Row] | None = None,
) -> final._Row:
    """先安装源守卫和原生 O33、O49、O26、O10 与派生 owner，再保留合成输入。"""
    ingress.deployment._install(admin)
    system.install_staged_o15_confirmation_fixture(admin)
    with admin.begin() as conn:
        final._install_final(conn)
        ingress.install_common_outcome_cut_fixture(conn)
        install_cost_set_guard(conn)
        treatment.install_ineligible_treatment_fixture(conn)
        proposal.install_ineligible_proposals_fixture(conn)
        checkpoints.install_ineligible_checkpoints_fixture(conn)
        transitions.install_ineligible_unit_transitions_fixture(conn)
        unit_outcome.install_ineligible_unit_outcome_fixture(conn)
        final._install_label(conn)
        final._install_coverage(conn)
        pairs.install_pair_delta_fixture(conn)
        confidence.install_outcome_confidence_fixture(conn)
        empirical.install_outcome_empirical_fixture(conn)
        avoided.install_outcome_reject_avoided_loss_fixture(conn)
        grid.install_outcome_mark_grid_fixture(conn)
        held.install_held_valuation_fixture(conn)
        portfolio.install_held_portfolio_outcome_fixture(conn)
        views._install_literal_views(conn)
        conn.exec_driver_sql(codec._pinned(brief._SQL, brief._PIN).decode(), execution_options=archive._NO_PARAMETERS)
    unit, last = treatment._seed(admin, opening_quantities=(0, 0, 0))
    with admin.begin() as conn:
        v6._tenant(conn, unit)
        assert conn.execute(text("""
            UPDATE dayu_platform.baseline_allocation_batches SET state='SEALED',row_version=1,sealed_at=created_at
            WHERE tenant_id=:tenant_id AND baseline_allocation_batch_id=:baseline_allocation_batch_id
        """), last).rowcount == 1
        for name, pin in population._FILES:
            path = population._FIXTURE / name
            conn.exec_driver_sql(codec._pinned(path, pin).decode(), execution_options=archive._NO_PARAMETERS)
        now = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
        assert isinstance(now, datetime)
        fund_ineligible_genesis_portfolios(conn, unit, now - timedelta(seconds=5))
        policy = confidence.prepare_confidence_policy_fixture(conn, unit)
        if prepare_brief_policy is not None:
            policy = prepare_brief_policy(conn, unit)
        confidence.approve_confidence_fixture(conn, policy)
        empirical.approve_empirical_intervals_fixture(conn, policy)
    return unit


def _verify_roots(engine: Engine, keys: final._Row, receipt: final._Row) -> None:
    """独立用 Python 复算同截面七个封存根。过程不修改任何状态。"""
    with engine.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        conn.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
        v6._tenant(conn, keys)
        for column, domain, relation, ordering in _ROOTS:
            rows: list[JsonValue] = list(conn.execute(text(f"""
                SELECT dayu_platform._outcome_projection_json_v1(to_jsonb(c)) FROM dayu_platform.{relation} c
                WHERE (c.tenant_id,c.outcome_snapshot_id,c.outcome_snapshot_version,c.outcome_snapshot_sha256)
                    =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
                ORDER BY {ordering}
            """), keys).scalars())
            assert receipt[f"{column}_manifest_root_sha256"] == codec._domain_hash(
                f"DAYU_OUTCOME_{domain}_V1", codec._canonical(rows),
            ), column


def stage_all_ineligible_outcomes(admin: Engine, rr: Engine, unit: final._Row) -> final._Row:
    """从原生三臂开仓和冻结人口阶段化全部显式不合格的结果。"""
    with rr.begin() as conn:
        v6._tenant(conn, unit)
        assert len(conn.execute(treatment._CALL, unit).all()) == 3
        decided = dict(conn.execute(transitions._CALL, transitions._advance_params(unit)).mappings().one())
        assert len(conn.execute(proposal._CALL, unit).all()) == 3
        assert len(conn.execute(checkpoints._CALL, unit).all()) == 3
        pending = dict(conn.execute(transitions._CALL, transitions._advance_params(decided)).mappings().one())
    keys = unit_outcome._common_draft(admin, {**pending, "tenant": unit["tenant"]}, metric_count=_METRIC_COUNT)
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, keys)
        cuts = ingress.owner_cut_rows(conn, keys)
        assert [cut["economic_commit_ordinal"] for cut in cuts] == [1, 1, 1]
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        for cut in cuts:
            assert conn.execute(cash._CAPTURE, cut).mappings().one()["cash_minor"] == 1000
            assert conn.execute(cash_outcome._OUTCOME, cut).mappings().one()["return_ppm"] == 0
    with rr.begin() as conn:
        v6._tenant(conn, keys)
        for arm in _ARMS:
            result = conn.execute(unit_outcome._CALL, {**keys, "arm_code": arm}).mappings().one()
            assert result["itt_state"] == "INELIGIBLE_WITH_REASON" and result["realized_metric_ppm"] is None
        assert len(conn.execute(pairs._ENTRY, keys).all()) == 3
        assert len(conn.execute(final._CALIBRATION, keys).all()) == 2
        assert len(conn.execute(confidence._CALL, keys).all()) == 9
        assert len(conn.execute(empirical._CALL, keys).all()) == 4
        assert conn.execute(avoided._CALL, keys).scalar_one()["denominator_count"] == 0
    return keys


def test_o33_publishes_native_all_ineligible_outcomes_and_replays_seven_roots_after_ack_loss(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """以原生开仓、O49/O26/O10、Q54–Q59 验证最终 CAS 与断线恢复。"""
    admin, app = shadow_v6_candidate_pg
    unit = _install_and_seed(admin)
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        keys = stage_all_ineligible_outcomes(admin, rr, unit)
        with app.begin() as conn:
            v6._tenant(conn, keys)
            assert views._read_child_counts(conn, sealed_views=True) == (0, 0, 0, 0, 0, 0)

        receipt: final._Row = {}
        commit = rr.dialect.do_commit
        with rr.connect() as writer, rr.begin() as stale:
            v6._tenant(stale, keys)
            stale.exec_driver_sql("SELECT pg_current_snapshot()").scalar_one()
            backend = writer.connection.driver_connection

            def lose_ack(connection: PoolProxiedConnection) -> None:
                """提交真实最终 CAS 后向客户端模拟丢失确认。"""
                commit(connection)
                if connection.driver_connection is backend:
                    raise OSError(_ACK)

            with monkeypatch.context() as patch:
                patch.setattr(rr.dialect, "do_commit", lose_ack)
                with pytest.raises(OSError, match=_ACK), writer.begin():
                    v6._tenant(writer, keys)
                    receipt.update(writer.execute(final._FINAL, keys).mappings().one())
            writer.invalidate()
            with pytest.raises(DBAPIError) as conflicted, stale.begin_nested():
                stale.execute(final._FINAL, keys).one()
            o44._assert_rejection(conflicted.value, "40001", "COMMON_OUTCOME_FINAL_RETRY")
        assert (receipt["snapshot_state"], receipt["row_version"]) == ("SEALED", 2)
        with rr.begin() as recovery:
            assert recovery.connection.driver_connection is not backend
            v6._tenant(recovery, keys)
            assert dict(recovery.execute(final._FINAL, keys).mappings().one()) == receipt
        with admin.begin() as after:
            v6._tenant(after, keys)
            assert dict(after.execute(_ROW, keys).mappings().one()) == receipt
    _verify_roots(admin, keys, receipt)
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, keys)
        items = brief._capture(conn, keys)
        assert {name: sum(item["source_kind"] == name for item in items) for name in (
            "PORTFOLIO_OUTCOME", "UNIT_OUTCOME", "PAIR_COMPARISON", "CALIBRATION", "COST_SET", "POLICY_SNAPSHOT",
        )} == {"PORTFOLIO_OUTCOME": 3, "UNIT_OUTCOME": 3, "PAIR_COMPARISON": 3,
               "CALIBRATION": 16, "COST_SET": 1, "POLICY_SNAPSHOT": 1}
        assert conn.execute(brief._COUNT, keys).scalar_one() == 0
    with app.begin() as conn:
        v6._tenant(conn, keys)
        assert views._read_child_counts(conn, sealed_views=True) == (3, 3, 3, 0, 3, 16)
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        with pytest.raises(DBAPIError) as changed, conn.begin_nested():
            conn.execute(text("""
                UPDATE dayu_platform.common_outcome_snapshots SET label_manifest_root_sha256=repeat('a',64)
                WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
            """), keys)
        o44._assert_rejection(changed.value, "23514", "COMMON_OUTCOME_SNAPSHOT_TRANSITION_INVALID")
        conn.exec_driver_sql("RESET ROLE")
        with pytest.raises(DBAPIError) as post_seal, conn.begin_nested():
            conn.execute(text("""
                INSERT INTO dayu_platform.portfolio_outcomes SELECT * FROM dayu_platform.portfolio_outcomes
                WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id AND arm_code='Q0'
            """), keys)
        o44._assert_rejection(post_seal.value, "23514", "COMMON_OUTCOME_STAGING_REQUIRES_CUT_SEALED")
