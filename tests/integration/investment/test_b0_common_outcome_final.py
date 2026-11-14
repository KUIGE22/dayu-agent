"""在原生 P1/PostgreSQL 验证 O33 最终封存的完整集合与关闭门。"""

from datetime import datetime
from pathlib import Path
from uuid import uuid4

import pytest
from psycopg import Error
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.portfolio_performance import PortfolioMetricInputsV1, compute_portfolio_metrics_v1
from tests.integration.investment import test_b0_buy_fill_review_same_cut as public_cut
from tests.integration.investment import test_b0_common_outcome_cut as ingress
from tests.integration.investment import test_b0_cut_sealed_metrics_persistence as single
from tests.integration.investment import test_b0_human_review_same_cut as review
from tests.integration.investment import test_b0_o15_replay_runtime as settlement
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_outcome_ledger_cut_readback as ledger
from tests.integration.investment import test_b0_provider_operation_c1_compat as billing
from tests.integration.investment import test_b0_same_cut_portfolio_metrics as metrics
from tests.integration.investment import test_b0_same_unit_peer_veto as peer
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment import test_b0_three_arm_terminal_outcome as terminal
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/common-outcome-final.sql"
_PIN = "9e0d94411ada6e979f354beeb98f3d148d5a8a16db30b4bd4710f9c488d7d6ea"
_FINAL = text(f"SELECT f.* FROM dayu_platform.finalize_common_outcome_snapshot_v1({ingress._CUT_ARGS}) f")
_ROW = text("""
    SELECT pg_catalog.to_jsonb(s)::text FROM dayu_platform.common_outcome_snapshots s
    WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
""")
_Row = three._Row


def _install_final(conn: Connection) -> None:
    """安装独立且固定哈希的最终封存候选。"""
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def _reject(executor: Engine, keys: _Row, sqlstate: str, message: str) -> None:
    """以独立调用事务验证错误码、消息及事务退出。"""
    with pytest.raises(DBAPIError) as closed, executor.begin() as conn:
        v6._tenant(conn, keys)
        conn.execute(_FINAL, keys).all()
    error = closed.value.orig
    assert isinstance(error, Error)
    assert (error.sqlstate, error.diag.message_primary) == (sqlstate, message)


def _stage_without_pairs(
    conn: Connection, boundary: _Row, unit: _Row, cuts: list[_Row], stamp: datetime, *,
    valuations: tuple[PortfolioMetricInputsV1, ...] | None = None,
    point_times: tuple[datetime, ...] | None = None,
    valuation_end: datetime | None = None,
) -> list[_Row]:
    """保留全部三臂、原结算检查点及显式前瞻缺失，随后单独提交配对。"""
    points = three._valuations(conn, unit, cuts) if valuations is None else valuations
    for cut, inputs in zip(cuts, points, strict=True):
        result = compute_portfolio_metrics_v1(inputs, limits=metrics._LIMITS)
        three._write_metrics(
            conn, boundary, cut, inputs, result, valuation_end or stamp, foreign_cut=None, point_times=point_times,
        )
    eligibility = dict(conn.execute(text(f"""
        SELECT {', '.join(terminal._ELIGIBILITY)} FROM dayu_platform.quant_experiment_units
        WHERE {' AND '.join(f'{key}=:{key}' for key in terminal._UNIT)}
    """), unit).mappings().one())
    terminal._write_forward_absence(conn, boundary, unit, stamp)
    rows = []
    for cut in cuts:
        if cut["arm_code"] == "Q0":
            checkpoint = terminal._lock_settled_checkpoint(conn, unit, cut)
            observation = terminal._write_observation(conn, checkpoint, stamp)
            state = "SETTLED"
        else:
            observation = review._peer_missing_outcome(conn, boundary, unit, cut, stamp)
            state = "NO_EFFECT_CLOSED"
        rows.append(terminal._write_unit_outcome(conn, boundary, observation, eligibility, expected_state=state))
    return rows


def test_o33_exact_sets_and_stale_snapshot_reject_without_denominator_authority(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """真实 O15 + O33 截面覆盖角色、配对缺失、陈旧 RR 和 Q39 缺失。"""
    admin, app = shadow_v6_candidate_pg
    ingress.deployment._install(admin)
    system.install_staged_o15_confirmation_fixture(admin)
    with admin.begin() as conn:
        conn.exec_driver_sql(f"""
            GRANT UPDATE (economic_state,closed_at,continuation_sha256,{ingress.settlement._LAST_EFFECT})
                ON dayu_platform.shadow_settlement_obligations TO {v6._OWNER};
            GRANT UPDATE (settled_quantity,projection_sha256,{ingress.settlement._LAST_EFFECT})
                ON dayu_platform.shadow_position_lots TO {v6._OWNER};
            GRANT UPDATE (closed_at) ON dayu_platform.unit_arm_continuation_checkpoints TO {v6._OWNER};
        """)
        ingress.install_common_outcome_cut_fixture(conn)
    unit = settlement._seed_obligation(admin, full_history=True)
    three._seed_peer_portfolios(admin, unit)
    with admin.begin() as conn:
        settlement._settle(conn, unit)
        settlement._assert_committed_settlement(conn, unit)
        _install_final(conn)
    boundary, stamp, _ = ingress.make_draft(admin, unit, forward_count=1)
    keys = {**boundary, "tenant": unit["tenant_id"]}
    _reject(app, keys, "42501", "permission denied for function finalize_common_outcome_snapshot_v1")

    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        _reject(executor, keys, "25001", "COMMON_OUTCOME_FINAL_REQUIRES_REPEATABLE_READ")
        _reject(rr, keys, "23514", "COMMON_OUTCOME_FINAL_REQUIRES_CUT_SEALED")
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            cuts = ingress.conn_rows(conn, keys)
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            rows = _stage_without_pairs(conn, boundary, unit, cuts, stamp)
            frozen = conn.execute(_ROW, keys).scalar_one()
        _reject(rr, keys, "23514", "UNIT_OUTCOME_SOURCE_UNIVERSE_INVALID")
        with rr.begin() as stale:
            v6._tenant(stale, keys)
            stale.exec_driver_sql("SELECT pg_catalog.pg_current_snapshot()").scalar_one()
            with admin.begin() as conn:
                v6._tenant(conn, keys)
                review._pair_rows(conn, boundary, rows, stamp)
            with pytest.raises(DBAPIError) as conflict:
                stale.execute(_FINAL, keys).all()
            error = conflict.value.orig
            assert isinstance(error, Error)
            assert (error.sqlstate, error.diag.message_primary) == ("40001", "COMMON_OUTCOME_FINAL_RETRY")
        _reject(rr, keys, "23514", "ASSESSMENT_COVERAGE_BINDING_LINEAGE_INVALID")

        with admin.begin() as conn:
            v6._tenant(conn, keys)
            assert conn.execute(_ROW, keys).scalar_one() == frozen
            assert conn.execute(ingress._HEAD, keys).one()[:2] == ("CUT_SEALED", 1)
            settlement._assert_committed_settlement(conn, unit)
            with pytest.raises(DBAPIError) as immutable, conn.begin_nested():
                conn.execute(text("""
                    DELETE FROM dayu_platform.pair_deltas WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
                """), keys)
            error = immutable.value.orig
            assert isinstance(error, Error)
            assert (error.sqlstate, error.diag.message_primary) == ("55000", "SHADOW_REQUEST_IMMUTABLE")


def _stage_label(conn: Connection, keys: _Row, binding: _Row, stamp: datetime) -> None:
    """在显式缺失的合成 Q67 上保留一个原生全键标签。"""
    forward = dict(conn.execute(text("""
        SELECT f.* FROM dayu_platform.common_forward_return_snapshots f
        WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
    """), keys).mappings().one())
    model = dict(conn.execute(text("""
        SELECT a.decision,a.confidence_ppm FROM dayu_platform.agent_assessments a
        WHERE tenant_id=:tenant_id AND assessment_id=:assessment_id AND assessment_version=:assessment_version
          AND assessment_sha256=:assessment_sha256 AND a.state='SEALED'
    """), binding).mappings().one())
    row: _Row = {
        **terminal._fields(forward, (*ledger._BOUNDARY, *(
            name for name in ledger._WINDOW if name not in {
                "observation_start_at", "observation_end_at", "return_method_version",
            }
        ))),
        **terminal._fields(binding, (*terminal._UNIT, "evidence_bundle_id", "evidence_bundle_version",
            "evidence_bundle_sha256", "invocation_id", "invocation_version", "intent_sha256",
            "assessment_execution_evidence_id", "evidence_version", "evidence_sha256", "assessment_id",
            "assessment_version", "assessment_sha256")),
        **terminal._fields(forward, ("forward_snapshot_id", "forward_snapshot_version", "forward_snapshot_sha256")),
        **terminal._fields(forward, ("observation_start_at", "observation_end_at", "return_method_version"), "forward_"),
        **terminal._fields(binding, ("evidence_state", "consumption_disposition", "assessment_state"), "source_"),
        "label_id": uuid4(), "label_version": 1, "algorithm_version": 1,
        "assessment_decision": model["decision"], "confidence_ppm": model["confidence_ppm"],
        "label": "MISSING", "missing_reason": forward["missing_reason"], "created_at": stamp,
        "input_manifest_sha256": three._row_digest("FINAL_FIXTURE_LABEL_INPUT", forward),
    }
    row["label_identity_sha256"] = three._row_digest("FINAL_FIXTURE_LABEL_ID", row)
    row["label_sha256"] = three._row_digest("FINAL_FIXTURE_LABEL", row)
    _insert_derived(conn, "assessment_correctness_labels", row)


def _insert_derived(conn: Connection, relation: str, row: _Row) -> None:
    """测试仅写固定的原生 Q57/Q59 三方父键夹具。"""
    assert relation in {"assessment_correctness_labels", "assessment_calibration_metrics"}
    names = ", ".join(row)
    values = ", ".join(f":{key}" for key in row)
    conn.execute(text(f"INSERT INTO dayu_platform.{relation} ({names}) VALUES ({values})"), row)


def _stage_metrics(conn: Connection, keys: _Row, stamp: datetime, *, wrong_denominator: bool) -> None:
    """构造覆盖和弃权同分母样例，仅允许原生形状的错误数值过物理表。"""
    parent = dict(conn.execute(text("""
        SELECT s.* FROM dayu_platform.common_outcome_snapshots s
        WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
    """), keys).mappings().one())
    for code, numerator in (("COVERAGE_PPM", 1), ("ABSTENTION_PPM", 0)):
        denominator = 2 if wrong_denominator else 1
        row: _Row = {
            **terminal._fields(parent, (*ledger._BOUNDARY, *review._POLICY_WINDOW,
                "return_observation_start_at", "return_observation_end_at")),
            "algorithm_version": 1, "input_manifest_sha256": three._digest("FINAL_FIXTURE_INPUT", code),
            "metric_code": code, "decision_bucket": "ALL",
            "confidence_lower_ppm": 0, "confidence_upper_ppm": 1000000,
            "bucket_key_sha256": three._digest("FINAL_FIXTURE_BUCKET", "ALL"),
            "denominator_count": denominator, "numerator_count": numerator,
            "metric_value_ppm": numerator * 1000000 // denominator, "created_at": stamp,
        }
        row["metric_sha256"] = three._row_digest("FINAL_FIXTURE_METRIC", row)
        _insert_derived(conn, "assessment_calibration_metrics", row)


def test_o33_requires_exact_shared_label_and_calibration_sources(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """公开 BUY/O15 与实际 Q34/Q37/Q39 同库，校验适用标签、分母和冻结政策缺项。"""
    admin, app = shadow_v6_candidate_pg
    public_cut._install_lanes(admin)
    unit, claim = public_cut._fill_buy(admin, app, monkeypatch)
    three._seed_peer_portfolios(admin, unit)
    assessment = peer.seed_retained_peer_reject(admin, app, unit, unit)
    public_cut._settle_buy(admin, app, unit, claim)
    with admin.begin() as conn:
        _install_final(conn)

    def cost_at_cut(conn: Connection, experiment: _Row, stamp: datetime, xid: int) -> _Row:
        """沿已提交的 PRIMARY 账务来源保留同一时间边界。"""
        assert terminal._fields(assessment.resolution, three._EXPERIMENT) == experiment
        cost = billing.seal_prepared_sent_cost_fixture(conn, assessment.resolution, stamp, xid)
        return terminal._fields(cost, (*single._COST_KEY, "cost_set_sha256"))

    with admin.begin() as conn:
        boundary, end, _ = ingress.make_draft_in_transaction(
            conn, unit, cost_at_cut=cost_at_cut, forward_count=1,
        )
        assert conn.execute(text("""
            UPDATE dayu_platform.common_outcome_snapshots SET expected_label_count=1,expected_calibration_metric_count=2
            WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id AND snapshot_state='DRAFT'
        """), boundary).rowcount == 1
    keys = {**boundary, "tenant": unit["tenant_id"]}

    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            cuts = ingress.conn_rows(conn, keys)
        stamp = cuts[0]["cut_observed_at"]
        assert isinstance(stamp, datetime)
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            points = public_cut._value_same_cut(conn, boundary, unit, cuts, public_cut._durable_mark(conn, claim))
            times = public_cut._actual_grid(conn, cuts[0], end)
            units = _stage_without_pairs(
                conn, boundary, unit, cuts, stamp, valuations=points, point_times=times, valuation_end=end,
            )
            review._pair_rows(conn, boundary, units, stamp)
            frozen = conn.execute(_ROW, keys).scalar_one()
        _reject(rr, keys, "23514", "COMMON_OUTCOME_LABEL_UNIVERSE_INVALID")
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            _stage_label(conn, keys, assessment.binding, stamp)
        _reject(rr, keys, "23514", "ASSESSMENT_COVERAGE_DENOMINATOR_INVALID")
        # Use a throwaway stage transaction to prove the re-derivation against
        # a physical but arm-expanded denominator without retaining bad rows.
        with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, keys)
            candidate = conn.begin_nested()
            try:
                _stage_metrics(conn, keys, stamp, wrong_denominator=True)
                login = rr.url.username
                assert login is not None and login.isidentifier()
                with pytest.raises(DBAPIError) as wrong, conn.begin_nested():
                    conn.exec_driver_sql(f'SET LOCAL SESSION AUTHORIZATION "{login}"')
                    conn.execute(_FINAL, keys).all()
                error = wrong.value.orig
                assert isinstance(error, Error)
                assert (error.sqlstate, error.diag.message_primary) == (
                    "23514", "ASSESSMENT_COVERAGE_DENOMINATOR_INVALID",
                )
            finally:
                candidate.rollback()
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            _stage_metrics(conn, keys, stamp, wrong_denominator=False)
        _reject(rr, keys, "23514", "COMMON_OUTCOME_CALIBRATION_POLICY_UNAVAILABLE")
        with admin.begin() as conn:
            assert conn.execute(_ROW, keys).scalar_one() == frozen
