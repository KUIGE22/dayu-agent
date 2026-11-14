"""以隔离原生 Q56/Q76 和 Q39 验证经验成功率、空值和重放。"""

from collections.abc import Sequence
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_buy_fill_review_same_cut as public_cut
from tests.integration.investment import test_b0_calibration_interval_policy as intervals
from tests.integration.investment import test_b0_common_outcome_confidence as confidence
from tests.integration.investment import test_b0_common_outcome_coverage as coverage
from tests.integration.investment import test_b0_common_outcome_cut as ingress
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_cut_sealed_metrics_persistence as single
from tests.integration.investment import test_b0_human_review_same_cut as review
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_outcome_ledger_cut_readback as ledger
from tests.integration.investment import test_b0_provider_operation_c1_compat as billing
from tests.integration.investment import test_b0_same_unit_peer_veto as peer
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment import test_b0_three_arm_terminal_outcome as terminal
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/common-outcome-empirical.sql"
_PIN = "efef78d12ea889543432f30dbda678652ad06517bdb79ae6300111f2b992e6ab"
_CALL = text(f"SELECT pg_catalog.to_jsonb(m) FROM dayu_platform.generate_assessment_empirical_metrics_v1({ingress._CUT_ARGS}) m")
_ACK = "synthetic empirical metrics commit acknowledgement loss"
_INTERVALS = {"ABSTAIN": (-1, -1), "CAUTION": (-100, 100), "REJECT": (-70, 70), "SUPPORT": (50, 5500)}
_Row = three._Row


def install_outcome_empirical_fixture(conn: Connection) -> None:
    """在原 Q09 审批验证器及 O39 基础已安装时安装固定区间和经验度量。"""
    intervals.install_calibration_interval_policy_fixture(conn)
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def approve_empirical_intervals_fixture(conn: Connection, policy: _Row) -> tuple[str, datetime]:
    """用合成审批身份保存四个闭区间，返回数据库产生的身份和时刻。"""
    correct: list[JsonValue] = [
        intervals._member("REJECT", -2147483648, -501),
        intervals._member("CAUTION", -500, 500),
        intervals._member("SUPPORT", 501, 2147483647),
    ]
    empirical: list[JsonValue] = [intervals._member(decision, *_INTERVALS[decision])
                                 for decision in ("REJECT", "CAUTION", "SUPPORT", "ABSTAIN")]
    wire = intervals._document(correct, empirical)
    digest, observed = conn.execute(intervals._REGISTER, {
        **policy, "review_id": uuid4(), "review_sha256": sha256(b"synthetic interval review").hexdigest(),
        "interval_policy_bytes": wire, "interval_policy_sha256": "0" * 64,
    }).one()
    assert isinstance(digest, str) and isinstance(observed, datetime)
    assert digest == codec._domain_hash(intervals._DOMAIN, wire)
    return digest, observed


def _reject(executor: Engine, keys: _Row, state: str, primary: str) -> None:
    """通过独立受限事务核对拒绝和回滚。"""
    with pytest.raises(DBAPIError) as error, executor.begin() as conn:
        v6._tenant(conn, keys)
        conn.execute(_CALL, keys).all()
    coverage._assert_error(error.value, (state, primary))


def _stage_outcome(
    conn: Connection, boundary: _Row, observation: _Row, eligibility: _Row, realized: int | None,
) -> _Row:
    """保留真实 Q76 和资格父键。非空结果使用本测试合成值。"""
    outcome: _Row = {
        **terminal._fields(boundary, ledger._BOUNDARY),
        **terminal._fields(observation, (*terminal._UNIT, *terminal._ARM)),
        **eligibility,
        **terminal._fields(observation, (*terminal._OBS_KEYS, *terminal._CP_OBSERVED,
                                        "execution_window_id", "checkpoint_id", "checkpoint_version"), "eligible_"),
        **terminal._fields(observation, terminal._PORTFOLIO, "eligible_source_"),
        "algorithm_version": 1,
        "input_manifest_sha256": three._row_digest("EMPIRICAL_TEST_Q56_INPUT", observation),
        "itt_state": "OUTCOME_MISSING" if realized is None else (
            "ELIGIBLE_TRADE" if observation["arm_code"] == "Q0" else "ELIGIBLE_NO_TRADE"),
        "realized_metric_ppm": realized,
        "missing_reason": "FORWARD_SOURCE_ABSENT" if realized is None else None,
        "created_at": observation["observed_at"],
    }
    outcome["outcome_sha256"] = three._row_digest("EMPIRICAL_TEST_Q56", outcome)
    terminal._insert(conn, terminal._OUTCOME, outcome)
    return outcome


def _assert_metrics(
    rows: Sequence[dict[str, JsonValue]], policy_hash: str, *, positive: bool,
) -> None:
    """核对四个键、两端点、失败成员、空分母和独立输出摘要。"""
    assert len(rows) == 4
    assert {str(row["decision_bucket"]) for row in rows} == set(_INTERVALS)
    assert len({str(row["created_at"]) for row in rows}) == 1
    for row in rows:
        decision = row["decision_bucket"]
        assert isinstance(decision, str)
        assert row["metric_code"] == "EMPIRICAL_OUTCOME_PPM"
        assert (row["confidence_lower_ppm"], row["confidence_upper_ppm"]) == (0, 1000000)
        expected = (3, 2, 666666) if positive and decision == "REJECT" else (0, None, None)
        assert (row["denominator_count"], row["numerator_count"], row["metric_value_ppm"]) == expected
        assert row["weighted_error_sum_ppm"] is None
        bucket = codec._canonical([policy_hash, decision, *_INTERVALS[decision]])
        assert row["bucket_key_sha256"] == codec._domain_hash("DAYU_OUTCOME_EMPIRICAL_KEY_V1", bucket)
        digested = coverage._row_wire({name: value for name, value in row.items() if name != "metric_sha256"})
        assert row["metric_sha256"] == codec._domain_hash("DAYU_OUTCOME_COVERAGE_METRIC_V1", codec._canonical(digested))


def test_o39_empirical_uses_once_per_arm_exact_q56_and_shared_q39(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """实际 BUY/O15/Q39 父链上的 Q56，验证完整空集合与实际写入后的 ACK 恢复。"""
    admin, app = shadow_v6_candidate_pg
    public_cut._install_lanes(admin)
    unit, claim = public_cut._fill_buy(admin, app, monkeypatch)
    three._seed_peer_portfolios(admin, unit)
    assessment = peer.seed_retained_peer_reject(admin, app, unit, unit)
    public_cut._settle_buy(admin, app, unit, claim)
    with admin.begin() as conn:
        final._install_final(conn)
        final._install_coverage(conn)
        confidence.install_outcome_confidence_fixture(conn)
        install_outcome_empirical_fixture(conn)
        policy = confidence.prepare_confidence_policy_fixture(conn, unit)
        approved_digest, approved_at = approve_empirical_intervals_fixture(conn, policy)

    def cost_at_cut(conn: Connection, experiment: _Row, stamp: datetime, xid: int) -> _Row:
        """保留同一真实 PRIMARY 的原生成本截面。"""
        assert terminal._fields(assessment.resolution, three._EXPERIMENT) == experiment
        cost = billing.seal_prepared_sent_cost_fixture(conn, assessment.resolution, stamp, xid)
        return terminal._fields(cost, (*single._COST_KEY, "cost_set_sha256"))

    with admin.begin() as conn:
        boundary, window_end, _ = ingress.make_draft_in_transaction(
            conn, unit, cost_at_cut=cost_at_cut, forward_count=1,
        )
        assert approved_at < window_end
        assert conn.execute(text("""
            UPDATE dayu_platform.common_outcome_snapshots SET expected_label_count=1,expected_calibration_metric_count=6
            WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id AND snapshot_state='DRAFT'
        """), boundary).rowcount == 1
    keys = {**boundary, **terminal._fields(unit, terminal._UNIT), "tenant": unit["tenant_id"]}
    _reject(app, keys, "42501", "permission denied for function generate_assessment_empirical_metrics_v1")
    with system.staged_system_engine(admin) as executor:
        _reject(executor, keys, "25001", "ASSESSMENT_EMPIRICAL_REQUIRES_REPEATABLE_READ")
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        _reject(rr, keys, "23514", "ASSESSMENT_EMPIRICAL_BOUNDARY_INVALID")
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            cuts = ingress.conn_rows(conn, keys)
        _reject(rr, keys, "23514", "ASSESSMENT_EMPIRICAL_OUTCOME_UNIVERSE_INVALID")
        stamp = cuts[0]["cut_observed_at"]
        assert isinstance(stamp, datetime)

        with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, keys)
            eligibility = dict(conn.execute(text(f"""
                SELECT {', '.join(terminal._ELIGIBILITY)} FROM dayu_platform.quant_experiment_units
                WHERE {' AND '.join(f'{name}=:{name}' for name in terminal._UNIT)}
            """), unit).mappings().one())
            checkpoint = terminal._lock_settled_checkpoint(conn, unit, cuts[0])
            observations = [terminal._write_observation(conn, checkpoint, stamp)]
            observations.extend(review._peer_missing_outcome(conn, boundary, unit, cut, stamp) for cut in cuts[1:])

            empty_trial = conn.begin_nested()
            try:
                for observation in observations:
                    _stage_outcome(conn, boundary, observation, eligibility, None)
                login = rr.url.username
                assert login is not None and login.isidentifier()
                conn.exec_driver_sql(f'SET LOCAL SESSION AUTHORIZATION "{login}"')
                empty = conn.execute(_CALL, keys).scalars().all()
                _assert_metrics(empty, approved_digest, positive=False)
            finally:
                empty_trial.rollback()
            for observation, value in zip(observations, (-70, 70, 71), strict=True):
                _stage_outcome(conn, boundary, observation, eligibility, value)

            late_trial = conn.begin_nested()
            try:
                assert conn.execute(text("""
                    UPDATE dayu_platform.unit_primary_treatment_bindings SET created_at=:late
                    WHERE tenant_id=:tenant_id AND binding_id=:binding_id
                """), {**assessment.binding, "late": conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()}).rowcount == 1
                assert login is not None and login.isidentifier()
                with pytest.raises(DBAPIError) as late, conn.begin_nested():
                    conn.exec_driver_sql(f'SET LOCAL SESSION AUTHORIZATION "{login}"')
                    conn.execute(_CALL, keys).all()
                coverage._assert_error(late.value, ("23514", "ASSESSMENT_EMPIRICAL_DECISION_SOURCE_INVALID"))
            finally:
                late_trial.rollback()

        first: list[dict[str, JsonValue]] = []
        real_commit = rr.dialect.do_commit
        with rr.connect() as writer:
            backend = writer.connection.driver_connection

            def commit_then_lose_ack(conn: PoolProxiedConnection) -> None:
                """数据库实际提交后仅丢失当前连接上的确认。"""
                real_commit(conn)
                if conn.driver_connection is backend:
                    raise OSError(_ACK)

            with monkeypatch.context() as patch:
                patch.setattr(rr.dialect, "do_commit", commit_then_lose_ack)
                with pytest.raises(OSError, match=_ACK), writer.begin():
                    v6._tenant(writer, keys)
                    first.extend(writer.execute(_CALL, keys).scalars().all())
            writer.invalidate()
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            assert conn.connection.driver_connection is not backend
            assert conn.execute(_CALL, keys).scalars().all() == first
        _assert_metrics(first, approved_digest, positive=True)
        with admin.begin() as conn:
            assert conn.execute(ingress._HEAD, keys).one()[:2] == ("CUT_SEALED", 1)
            assert conn.execute(text("""
                SELECT count(*) FROM dayu_platform.assessment_calibration_metrics
                WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
            """), keys).scalar_one() == 4
