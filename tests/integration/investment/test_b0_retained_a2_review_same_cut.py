"""将留存 A2 原结算、已发送费用和人工确认串在同一隔离截面。"""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

import pytest
from psycopg.errors import CheckViolation
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.portfolio_performance import PortfolioMetricInputsV1
from dayu.investment.storage._shadow_settlement_readback import read_shadow_settlement
from tests.integration.investment import test_b0_cut_sealed_metrics_persistence as single
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_human_review_same_cut as human
from tests.integration.investment import test_b0_native_cost_population as population
from tests.integration.investment import test_b0_outcome_ledger_cut_readback as ledger
from tests.integration.investment import test_b0_same_cut_portfolio_metrics as metrics
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment import test_b0_three_arm_terminal_outcome as terminal
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.settled_observation_fixture import (
    _SQL as _OBSERVE,
    install_settled_observation_fixture,
    observe_settled_checkpoint,
)
from tests.integration.investment.test_b0_native_treatment_lineage import seed_retained_a2_execution
from tests.integration.investment.test_b0_provider_operation_c1_compat import (
    install_sent_cost_fixture,
    prepare_sent_cost_fixture,
    seal_prepared_sent_cost_fixture,
)
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)
from tests.integration.investment.test_b0_staged_o14_t1_parent import (
    install_staged_o14_fixture,
    stage_t1_parent_with_mutation_checks,
)

pytestmark = pytest.mark.integration
_MARKS = (20, 18, 25, 25)


def _valuations(conn: Connection, boundary: Row, unit: Row, cuts: list[Row]) -> tuple[PortfolioMetricInputsV1, ...]:
    """让三臂共用同一组合价格网格，按各自经济截点读取成交和账本。"""
    points: list[PortfolioMetricInputsV1] = []
    for cut in cuts:
        ordinal = cut["economic_commit_ordinal"]
        assert isinstance(ordinal, int)
        _, charges = three._read_arm_cost(conn, boundary, cut)
        evidence = metrics._read_metric_evidence(conn, {**unit, **cut}, ordinal, charges, marks=_MARKS)
        assert evidence.cut_authority == tuple(cut[key] for key in ledger._ECONOMIC)
        points.append(evidence.inputs)
    return tuple(points)


def test_review_replays_with_retained_a2_execution_and_sent_cost(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """验证原 A2 结算、同次研究成本和三臂原生父键都能经实际确认独立重放。"""
    admin, app = shadow_v6_candidate_pg
    install_staged_o14_fixture(admin)
    run = seed_retained_a2_execution(admin, app, stage_t1_parent=stage_t1_parent_with_mutation_checks)
    scope = run.chain.scope
    experiment = terminal._fields(scope, three._EXPERIMENT)
    tenant, obligation = run.obligation["tenant_id"], run.obligation["obligation_id"]
    assert isinstance(tenant, UUID) and isinstance(obligation, UUID)
    with admin.begin() as conn:
        install_sent_cost_fixture(conn)
        phase._set_batch_phase(conn, scope, "FROZEN")
        resolution = prepare_sent_cost_fixture(conn, scope)
        human._install_review(conn)
        install_settled_observation_fixture(conn)

    def cost_at_cut(conn: Connection, keys: Row, stamp: datetime, xid: int) -> Row:
        """固定同一次 Q52 知识追加，Q53 和 Q85 使用同一时间和事务号。"""
        assert terminal._fields(resolution, three._EXPERIMENT) == keys
        cost = seal_prepared_sent_cost_fixture(conn, resolution, stamp, xid)
        return terminal._fields(cost, (*single._COST_KEY, "cost_set_sha256"))

    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        phase.snapshots._set_tenant(conn, tenant)
        boundary, cuts, end = three._seal_fixture_cut(
            conn, experiment, scope, ordinals=(1, 1, 4), tail_kinds=("OPENING", "OPENING", "T1_RELEASE"),
            post_settlement=True, forward_count=1, cost_at_cut=cost_at_cut,
        )
        checkpoint = terminal._lock_settled_checkpoint(conn, run.obligation, cuts[2])
        for invalid in (cuts[0], {**cuts[2], "ledger_cut_sha256": "0" * 64}):
            with pytest.raises(DBAPIError, match="SHADOW_SETTLED_OBSERVATION_INVALID") as rejected, conn.begin_nested():
                observe_settled_checkpoint(conn, invalid, checkpoint)
            assert isinstance(rejected.value.orig, CheckViolation)
        with conn.begin_nested() as stage:
            observed = observe_settled_checkpoint(conn, cuts[2], checkpoint)
            assert observe_settled_checkpoint(conn, cuts[2], checkpoint) == observed
            stage.rollback()
        human._seal_common(
            conn, boundary, scope, cuts, end, terminal_scopes={"A2": run.obligation},
            valuations=_valuations(conn, boundary, scope, cuts), observe_settled=observe_settled_checkpoint,
        )
        target, draft = human._seal_brief_inputs(conn, boundary, end)
        actor, authority = human._review_actor(conn, tenant)

    observation_keys = {**cuts[2], **terminal._fields(checkpoint, ("checkpoint_id", "checkpoint_version"))}
    v6._assert_rejected(app, _OBSERVE, {**actor, **observation_keys}, "42501",
                        "permission denied for function _observe_settled_checkpoint_at_cut_v1")
    with admin.begin() as conn:
        phase.snapshots._set_tenant(conn, tenant)
        assert observe_settled_checkpoint(conn, cuts[2], checkpoint) == observed

    params = {**actor, **target}
    v6._assert_rejected(app, human.review._RECORD, {**params, **draft}, "23514", "SHADOW_REVIEW_TARGET_INVALID")
    replay = human._acknowledge_with_lost_commit(app, params, monkeypatch)

    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        retained = read_shadow_settlement(conn, tenant, obligation)
        assert (retained.arm_code, retained.ledger_transaction_id) == ("A2", cuts[2]["ledger_transaction_id"])
        linked = human._read_linked_metrics(conn, params, boundary)
        assert [row[11] for row in linked] == ["Q0", "A1", "A2"]
        assert [row[15:17] for row in linked] == [(1, 1), (1, 1), (4, 4)]
        assert all(row[:6] == authority and row[6] == "ACKNOWLEDGE" and row[9:11] == (12, 4) for row in linked)
        assert all(row[17:] == ("SEALED", boundary["cost_set_sha256"]) for row in linked)
        assert conn.execute(text(f"""
            SELECT pg_catalog.to_jsonb(a)::text FROM {human.review._ACTION} a WHERE operation_id=:operation
        """), params).scalar_one() == replay
        assert conn.execute(text("""
            SELECT o.arm_code, o.return_ppm, o.drawdown_ppm, o.turnover_ppm, o.exposure_ppm,
                   o.fee_minor, o.model_cost_minor, o.effective_cost_basis, o.billing_status,
                   o.arm_cost_allocation_state, o.arm_cost_entry_count
            FROM dayu_platform.portfolio_outcomes o
            WHERE o.tenant_id=:tenant_id AND o.outcome_snapshot_id=:outcome_snapshot_id
            ORDER BY array_position(ARRAY['Q0','A1','A2']::text[], o.arm_code::text)
        """), boundary).all() == [
            ("Q0", 41666, 16666, 0, 200000, 0, 100, "MAX", "UNAVAILABLE", "ARM_ALLOCATED", 1),
            ("A1", 41666, 16666, 0, 200000, 0, 0, None, None, "ARM_EMPTY_ZERO_WEIGHT", 0),
            ("A2", 50000, 16666, 33333, 238095, 0, 0, None, None, "ARM_EMPTY_ZERO_WEIGHT", 0),
        ]
        durable_cut = dict(conn.execute(text(f"""
            SELECT c.* FROM dayu_platform.model_cost_knowledge_cuts c
            JOIN dayu_platform.model_cost_sets s USING ({', '.join(
                (*three._EXPERIMENT, *single._COST_KEY, 'cost_knowledge_cut_id', 'cost_knowledge_cut_version',
                 'cost_knowledge_cut_sha256'))})
            WHERE s.tenant_id=:tenant_id AND s.cost_set_id=:cost_set_id AND s.cost_set_sha256=:cost_set_sha256
        """), boundary).mappings().one())
        _, charges = population._read_cost_population_at_cut(conn, durable_cut)
        assert charges == ((resolution["invocation_id"], Decimal(100)),)
        assert conn.execute(text(f"""
            SELECT i.bs_invocation_id, i.bs_cost_resolution_sha256, i.bs_match_sha256,
                   i.bs_effective_cost_basis, i.bs_billing_status
            FROM dayu_platform.human_decision_brief_input_items i
            JOIN {human.review._ACTION} a USING (
                tenant_id, brief_input_id, brief_input_version, brief_input_sha256
            )
            WHERE a.tenant_id=:tenant AND a.operation_id=:operation AND i.source_kind='BILLING_STATUS'
        """), params).one() == (
            resolution["invocation_id"], resolution["cost_resolution_sha256"],
            resolution["billing_source_sha256"], "MAX", "UNAVAILABLE",
        )
        unit_outcomes = terminal._read_terminal_outcomes(conn, boundary)
        assert [row[:2] for row in unit_outcomes] == [
            ("Q0", "NO_EFFECT_CLOSED"), ("A1", "NO_EFFECT_CLOSED"), ("A2", "SETTLED"),
        ]
        assert all(row[3] == "OUTCOME_MISSING" for row in unit_outcomes)
        assert conn.execute(text("""
            SELECT eligible_observation_receipt_id, eligible_observation_receipt_sha256
            FROM dayu_platform.unit_outcomes WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
              AND arm_code='A2'
        """), boundary).one() == (observed["observation_receipt_id"], observed["observation_receipt_sha256"])
