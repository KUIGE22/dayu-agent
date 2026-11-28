"""在原生 Q58/O28/O42 链上验证 REJECT 避损的零分母、数值和重放。"""

from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_buy_fill_review_same_cut as public_cut
from tests.integration.investment import test_b0_common_outcome_coverage as coverage
from tests.integration.investment import test_b0_common_outcome_cut as ingress
from tests.integration.investment import test_b0_common_outcome_empirical as empirical
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_common_outcome_pairs as pair_owner
from tests.integration.investment import test_b0_cut_sealed_metrics_persistence as single
from tests.integration.investment import test_b0_no_effect_observation as peer_observation
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_peer_no_effect as effect_owner
from tests.integration.investment import test_b0_provider_operation_c1_compat as billing
from tests.integration.investment import test_b0_same_unit_peer_veto as peer
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment import test_b0_three_arm_terminal_outcome as terminal
from tests.integration.investment.settled_observation_fixture import observe_settled_checkpoint
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/common-outcome-reject-avoided-loss.sql"
_PIN = "e2d60237e10f4801f62a2b98afc8859bf7a5cf9812d31f5f93f062576af9fa12"
_CALL = text(
    f"SELECT pg_catalog.to_jsonb(m) FROM dayu_platform.generate_assessment_reject_avoided_loss_v1({ingress._CUT_ARGS}) m"
)
_ACK = "synthetic REJECT avoided loss commit acknowledgement loss"
_Row = three._Row


def install_outcome_reject_avoided_loss_fixture(conn: Connection) -> None:
    """安装已固定的 O39 避损候选，依赖同库 O33/O38/O42 和共享分母。"""
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def _reject(executor: Engine, keys: _Row, state: str, primary: str) -> None:
    """经实际登录验证权限、SQLSTATE 和主消息。"""
    with pytest.raises(DBAPIError) as error, executor.begin() as conn:
        v6._tenant(conn, keys)
        conn.execute(_CALL, keys).one()
    coverage._assert_error(error.value, (state, primary))


def _assert_metric(row: dict[str, JsonValue], expected: tuple[int, int | None, int | None]) -> None:
    """独立校验度量形状、统计量和行摘要。"""
    assert (row["metric_code"], row["decision_bucket"], row["confidence_lower_ppm"], row["confidence_upper_ppm"]) == (
        "REJECT_AVOIDED_LOSS_PPM", "REJECT", 0, 1000000,
    )
    assert (row["denominator_count"], row["numerator_count"], row["metric_value_ppm"]) == expected
    assert row["weighted_error_sum_ppm"] is None
    assert row["bucket_key_sha256"] == codec._domain_hash(
        "DAYU_OUTCOME_REJECT_AVOIDED_LOSS_KEY_V1", codec._canonical(["REJECT", 0, 1000000]),
    )
    wire = coverage._row_wire({key: value for key, value in row.items() if key != "metric_sha256"})
    assert row["metric_sha256"] == codec._domain_hash("DAYU_OUTCOME_COVERAGE_METRIC_V1", codec._canonical(wire))


def test_o39_reject_avoided_loss_requires_native_veto_and_replays_ack(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """原生 O28/O42/O38，同一 REJECT 的实际 Q39，以及三项合成 Q56 指标。"""
    admin, app = shadow_v6_candidate_pg
    unit, claim, assessment, sources = peer.prepare_peer_no_effect(admin, app, monkeypatch)
    public_cut._settle_buy(admin, app, unit, claim)
    with admin.begin() as conn:
        final._install_final(conn)
        final._install_coverage(conn)
        pair_owner.install_pair_delta_fixture(conn)
        effect_owner.install_peer_no_effect_fixture(conn)
        conn.exec_driver_sql(codec._pinned(peer_observation._SOURCE, peer_observation._SHA).decode(),
                             execution_options=archive._NO_PARAMETERS)
        install_outcome_reject_avoided_loss_fixture(conn)
        checkpoints = [effect_owner.commit_peer_no_effect(conn, source.proposal)["checkpoint"] for source in sources]
        assert all(isinstance(checkpoint, dict) for checkpoint in checkpoints)

    def cost_at_cut(conn: Connection, experiment: _Row, stamp: datetime, xid: int) -> _Row:
        """封存实际 PRIMARY 费用集及同一截面。"""
        assert terminal._fields(assessment.resolution, three._EXPERIMENT) == experiment
        cost = billing.seal_prepared_sent_cost_fixture(conn, assessment.resolution, stamp, xid)
        return terminal._fields(cost, (*single._COST_KEY, "cost_set_sha256"))

    with admin.begin() as conn:
        boundary, _, _ = ingress.make_draft_in_transaction(conn, unit, cost_at_cut=cost_at_cut, forward_count=1)
        assert conn.execute(text("""
            UPDATE dayu_platform.common_outcome_snapshots SET expected_label_count=1,expected_calibration_metric_count=3
            WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id AND snapshot_state='DRAFT'
        """), boundary).rowcount == 1
    keys = {**boundary, **terminal._fields(unit, terminal._UNIT), "tenant": unit["tenant_id"]}
    _reject(app, keys, "42501", "permission denied for function generate_assessment_reject_avoided_loss_v1")

    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        login = rr.url.username
        assert login is not None and login.isidentifier()
        _reject(executor, keys, "25001", "ASSESSMENT_REJECT_REQUIRES_REPEATABLE_READ")
        _reject(rr, keys, "23514", "ASSESSMENT_REJECT_BOUNDARY_INVALID")
        with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, keys)
            cuts = ingress.owner_cut_rows(conn, keys)
            assert [cut["economic_commit_ordinal"] for cut in cuts] == [4, 2, 2]
            checkpoint = terminal._lock_settled_checkpoint(conn, unit, cuts[0])
            observations = [observe_settled_checkpoint(conn, cuts[0], checkpoint)]
            for cut, peer_checkpoint in zip(cuts[1:], checkpoints, strict=True):
                assert isinstance(peer_checkpoint, dict)
                observations.append(peer_observation._observe(conn, cut, peer_checkpoint))
            eligibility = dict(conn.execute(text(f"""
                SELECT {', '.join(terminal._ELIGIBILITY)} FROM dayu_platform.quant_experiment_units
                WHERE {' AND '.join(f'{name}=:{name}' for name in terminal._UNIT)}
            """), unit).mappings().one())
            for realized, expected in (
                ((None, None, None), (0, None, None)),
                ((100, 100, 99), (2, 1, 500000)),
            ):
                trial = conn.begin_nested()
                try:
                    for observation, value in zip(observations, realized, strict=True):
                        empirical._stage_outcome(conn, boundary, observation, eligibility, value)
                    conn.exec_driver_sql(f'SET LOCAL SESSION AUTHORIZATION "{login}"')
                    if realized[0] is None:
                        with pytest.raises(DBAPIError) as missing, conn.begin_nested():
                            conn.execute(_CALL, keys).one()
                        coverage._assert_error(missing.value, ("23514", "ASSESSMENT_REJECT_PAIR_UNIVERSE_INVALID"))
                    pairs = conn.execute(pair_owner._ENTRY, keys).mappings().all()
                    assert len(pairs) == 3
                    if realized[0] is None:
                        _assert_metric(conn.execute(_CALL, keys).scalar_one(), expected)
                        trial.rollback()
                    else:
                        assert {(p["right_arm_code"], int(p["delta_value"])) for p in pairs
                                if p["left_arm_code"] == "Q0"} == {("A1", 0), ("A2", -1)}
                        conn.exec_driver_sql("RESET SESSION AUTHORIZATION")
                        trial.commit()
                except BaseException:
                    if trial.is_active:
                        trial.rollback()
                    raise

        # A physically legal VETO row with altered source bytes must not
        # keep qualifying merely because the retained Q43 still says zero buy.
        with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, keys)
            changed_source = conn.begin_nested()
            try:
                assert conn.execute(text("""
                    UPDATE dayu_platform.treatment_lines SET created_at=created_at+interval '1 microsecond'
                    WHERE tenant_id=:tenant_id AND unit_id=:unit_id AND arm_code='A1'
                """), keys).rowcount == 1
                with pytest.raises(DBAPIError) as bad_source, conn.begin_nested():
                    conn.exec_driver_sql(f'SET LOCAL SESSION AUTHORIZATION "{login}"')
                    conn.execute(_CALL, keys).one()
                coverage._assert_error(bad_source.value, ("23514", "ASSESSMENT_REJECT_VETO_LINEAGE_UNAVAILABLE"))
            finally:
                changed_source.rollback()

        first: dict[str, JsonValue] = {}
        real_commit = rr.dialect.do_commit
        with rr.connect() as writer:
            backend = writer.connection.driver_connection

            def commit_then_lose_ack(conn: PoolProxiedConnection) -> None:
                """只在目标连接已实际提交后丢弃确认。"""
                real_commit(conn)
                if conn.driver_connection is backend:
                    raise OSError(_ACK)

            with monkeypatch.context() as patch:
                patch.setattr(rr.dialect, "do_commit", commit_then_lose_ack)
                with pytest.raises(OSError, match=_ACK), writer.begin():
                    v6._tenant(writer, keys)
                    first.update(writer.execute(_CALL, keys).scalar_one())
            writer.invalidate()
        _assert_metric(first, (2, 1, 500000))
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            assert conn.connection.driver_connection is not backend
            assert conn.execute(_CALL, keys).scalar_one() == first
        with admin.begin() as conn:
            assert conn.execute(ingress._HEAD, keys).one()[:2] == ("CUT_SEALED", 1)
            assert conn.execute(text("""
                SELECT count(*) FROM dayu_platform.assessment_calibration_metrics
                WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
            """), keys).scalar_one() == 1
