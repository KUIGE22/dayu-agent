"""在原生 P1/PostgreSQL 验证 O33 最终封存的完整集合与关闭门。"""

from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from pathlib import Path

import pytest
from psycopg import Error
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.portfolio_performance import (
    PortfolioMetricInputsV1,
    PortfolioMetricValuedPointV1,
    compute_portfolio_metrics_v1,
)
from tests.integration.investment import test_b0_buy_fill_review_same_cut as public_cut
from tests.integration.investment import test_b0_common_forward_missing as forward_owner
from tests.integration.investment import test_b0_common_outcome_cut as ingress
from tests.integration.investment import test_b0_cut_sealed_metrics_persistence as single
from tests.integration.investment import test_b0_human_review_same_cut as review
from tests.integration.investment import test_b0_no_effect_observation as peer_observation
from tests.integration.investment import test_b0_o15_replay_runtime as settlement
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_outcome_ledger_cut_readback as ledger
from tests.integration.investment import test_b0_peer_no_effect as peer_owner
from tests.integration.investment import test_b0_provider_operation_c1_compat as billing
from tests.integration.investment import test_b0_same_cut_portfolio_metrics as metrics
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
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/common-outcome-final.sql"
_PIN = "369f76c3b4fac2de342662520ad3daafbad53a9b60e28b0153aaf9f8078022a2"
_UNIT_OUTCOME_SOURCE = _SQL.with_name("unit-outcome-missing.sql")
_UNIT_OUTCOME_PIN = "8b9eadd4fc592e5e1cccee2bcb7e6b1d9eca0e1ba29223ebaed1d34ddcfa06d7"
_UNIT_OUTCOME = text(f"""
    SELECT o.* FROM dayu_platform.generate_unit_outcome_v1({forward_owner._CALL_ARGS},CAST(:arm_code AS text)) o
""")
_PAIR_SOURCE = _SQL.with_name("common-outcome-pairs.sql")
_PAIR_PIN = "d92603150b92ae8cb8d6a1c891253fa39837ec67b24e211d06e6c73c4a0e6570"
_PAIR = text(f"SELECT p.* FROM dayu_platform.generate_pair_delta_v1({forward_owner._CALL_ARGS}) p")
_LABEL_SOURCE = _SQL.with_name("assessment-correctness-label.sql")
_LABEL_PIN = "aa96fd9a5b5d5bd05005b329a311e1f83b7a3ae1f1cd67f10a5270e5079d0cea"
_COVERAGE_SOURCE = _SQL.with_name("common-outcome-coverage.sql")
_COVERAGE_PIN = "864ff75f081330eb74c16f0f79649a3878519735fe0965a99b746b017d3f592f"
_LABEL = text(f"SELECT l.* FROM dayu_platform.generate_assessment_correctness_label_v1({forward_owner._CALL_ARGS}) l")
_CALIBRATION = text(f"SELECT m.* FROM dayu_platform.generate_assessment_calibration_v1({ingress._CUT_ARGS}) m")
_LABEL_ACK = "synthetic O37 commit acknowledgement loss"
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
    peer_checkpoints: Mapping[str, dict[str, JsonValue]] | None = None,
    persist_fixture_unit_outcomes: bool = True,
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
    if peer_checkpoints is None:
        terminal._write_forward_absence(conn, boundary, unit, stamp)
    rows = []
    for cut in cuts:
        arm = cut["arm_code"]
        assert isinstance(arm, str)
        if arm == "Q0":
            checkpoint = terminal._lock_settled_checkpoint(conn, unit, cut)
            observation = (
                terminal._write_observation(conn, checkpoint, stamp) if peer_checkpoints is None
                else observe_settled_checkpoint(conn, cut, checkpoint)
            )
            state = "SETTLED"
        else:
            observation = (
                review._peer_missing_outcome(conn, boundary, unit, cut, stamp) if peer_checkpoints is None
                else peer_observation._observe(conn, cut, peer_checkpoints[arm])
            )
            state = "NO_EFFECT_CLOSED"
        if persist_fixture_unit_outcomes:
            rows.append(terminal._write_unit_outcome(conn, boundary, observation, eligibility, expected_state=state))
        else:
            assert observation["observed_checkpoint_state"] == state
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
        _install_label(conn)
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


def _install_label(conn: Connection) -> None:
    """安装原生 Q67 缺失分支和 Q57 候选，哈希或安装错误向上传递。"""
    forward_owner.install_forward_missing_fixture(conn)
    conn.exec_driver_sql(codec._pinned(_LABEL_SOURCE, _LABEL_PIN).decode(), execution_options=archive._NO_PARAMETERS)


def _install_coverage(conn: Connection) -> None:
    """安装固定摘要的 Q59 覆盖率与弃权率 owner。"""
    conn.exec_driver_sql(codec._pinned(_COVERAGE_SOURCE, _COVERAGE_PIN).decode(), execution_options=archive._NO_PARAMETERS)


def _insert_derived(conn: Connection, relation: str, row: _Row) -> None:
    """测试仅写固定的原生 Q57/Q59 三方父键夹具。"""
    assert relation in {"assessment_correctness_labels", "assessment_calibration_metrics"}
    names = ", ".join(row)
    values = ", ".join(f":{key}" for key in row)
    conn.execute(text(f"INSERT INTO dayu_platform.{relation} ({names}) VALUES ({values})"), row)


def _stage_metrics(conn: Connection, keys: _Row, stamp: datetime) -> None:
    """构造数值正确但输入清单失配的 Q59，数据库失败向上传递。"""
    parent = dict(conn.execute(text("""
        SELECT s.* FROM dayu_platform.common_outcome_snapshots s
        WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
    """), keys).mappings().one())
    for code, numerator in (("COVERAGE_PPM", 1), ("ABSTENTION_PPM", 0)):
        denominator = 1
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


def _value_native_peers(
    conn: Connection, boundary: _Row, unit: _Row, cuts: list[_Row], mark: int,
) -> tuple[PortfolioMetricInputsV1, ...]:
    """回读原账本和成本计算三臂估值；对照臂仅接受期初两笔交易和零增量。"""
    q0 = cuts[0]
    ordinal = q0["economic_commit_ordinal"]
    assert isinstance(ordinal, int)
    _, charges = three._read_arm_cost(conn, boundary, q0)
    evidence = metrics._read_metric_evidence(conn, unit, ordinal, charges, marks=(mark,) * ordinal)
    assert evidence.cut_authority == tuple(q0[key] for key in ledger._ECONOMIC)
    primary = evidence.inputs
    result = [primary]
    for arm, cut in zip(primary.arms[1:], cuts[1:], strict=True):
        assert (cut["arm_id"], cut["arm_code"]) == (arm.arm_id, arm.arm_code.value)
        _, cost = three._read_arm_cost(conn, boundary, cut)
        rows = conn.execute(metrics._LEDGER, {**cut, "cut": 2}).all()
        assert len(rows) == 4 and all(row[0] == 1 and row[2] == "OPENING" and row[4] == "USD" for row in rows)
        assert [row[5:10] for row in rows] == [
            (0, "CASH_AVAILABLE", None, Decimal(1000), Decimal(0)),
            (1, "SYSTEM_EQUITY", "OPENING_EQUITY", Decimal(0), Decimal(1000)),
            (0, "POSITION_AVAILABLE", None, Decimal(10), Decimal(0)),
            (1, "SYSTEM_EQUITY", "OPENING_EQUITY", Decimal(0), Decimal(10)),
        ]
        cash, quantity = metrics._minor(rows[0][8]), metrics._minor(rows[2][8])
        points = tuple(PortfolioMetricValuedPointV1(point.ordinal, cash, quantity * mark, 0, 0)
                       for point in primary.valuation_points)
        result.append(replace(primary, selected_arm=arm, valuation_points=points, fills=(), fee_expenses=(), cost_contributions=cost))
    return tuple(result)


def test_o33_requires_exact_shared_label_and_calibration_sources(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """公开 BUY/O15 与实际 Q34/Q37/Q39 同库，校验结果、标签、共享分母和置信度。"""
    # 置信度回归复用本模块的 O33 安装器，推迟导入避免测试收集循环。
    from tests.integration.investment import test_b0_common_outcome_confidence as confidence
    from tests.integration.investment import test_b0_common_outcome_empirical as empirical
    from tests.integration.investment import test_b0_common_outcome_reject_avoided_loss as avoided_loss

    admin, app = shadow_v6_candidate_pg
    unit, claim, assessment, peer_sources = peer.prepare_peer_no_effect(admin, app, monkeypatch)
    public_cut._settle_buy(admin, app, unit, claim)
    with admin.begin() as conn:
        _install_final(conn)
        _install_label(conn)
        _install_coverage(conn)
        confidence.install_outcome_confidence_fixture(conn)
        policy = confidence.prepare_confidence_policy_fixture(conn, unit)
        _, confidence_approved_at = confidence.approve_confidence_fixture(conn, policy)
        empirical.install_outcome_empirical_fixture(conn)
        _, empirical_approved_at = empirical.approve_empirical_intervals_fixture(conn, policy)
        conn.exec_driver_sql(codec._pinned(_UNIT_OUTCOME_SOURCE, _UNIT_OUTCOME_PIN).decode(),
                             execution_options=archive._NO_PARAMETERS)
        conn.exec_driver_sql(codec._pinned(_PAIR_SOURCE, _PAIR_PIN).decode(), execution_options=archive._NO_PARAMETERS)
        peer_owner.install_peer_no_effect_fixture(conn)
        observation_sql = codec._pinned(peer_observation._SOURCE, peer_observation._SHA).decode()
        conn.exec_driver_sql(observation_sql, execution_options=archive._NO_PARAMETERS)
        avoided_loss.install_outcome_reject_avoided_loss_fixture(conn)
        peer_checkpoints: dict[str, dict[str, JsonValue]] = {}
        for source in peer_sources:
            checkpoint = peer_owner.commit_peer_no_effect(conn, source.proposal)["checkpoint"]
            arm = source.scope["arm_code"]
            assert isinstance(arm, str) and isinstance(checkpoint, dict)
            peer_checkpoints[arm] = checkpoint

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
            UPDATE dayu_platform.common_outcome_snapshots SET expected_label_count=1,expected_calibration_metric_count=16
            WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id AND snapshot_state='DRAFT'
        """), boundary).rowcount == 1
        forward_owner.bind_forward_fixture(conn, {**boundary, **terminal._fields(unit, terminal._UNIT)})
    assert max(confidence_approved_at, empirical_approved_at) < end
    keys = {**boundary, **terminal._fields(unit, terminal._UNIT), "tenant": unit["tenant_id"]}
    v6._assert_rejected(app, _LABEL, keys, "42501", "permission denied for function generate_assessment_correctness_label_v1")
    v6._assert_rejected(app, _UNIT_OUTCOME, {**keys, "arm_code": "Q0"}, "42501",
                        "permission denied for function generate_unit_outcome_v1")

    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, keys)
        cuts = ingress.owner_cut_rows(conn, keys)
        stamp = cuts[0]["cut_observed_at"]
        assert isinstance(stamp, datetime)
        assert [cut["economic_commit_ordinal"] for cut in cuts] == [4, 2, 2]
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        native_forward = text(f"SELECT f.* FROM dayu_platform._seal_common_forward_return_snapshot_v1({forward_owner._CALL_ARGS}) f")
        forward = dict(conn.execute(native_forward, keys).mappings().one())
        conn.exec_driver_sql("RESET ROLE")
        assert forward["missing_reason"] == "FORWARD_SOURCE_ABSENT"
        points = _value_native_peers(conn, boundary, unit, cuts, public_cut._durable_mark(conn, claim))
        times = public_cut._actual_grid(conn, cuts[0], end)
        assert _stage_without_pairs(
            conn, boundary, unit, cuts, stamp, valuations=points, point_times=times, valuation_end=end,
            peer_checkpoints=peer_checkpoints, persist_fixture_unit_outcomes=False,
        ) == []
        frozen = conn.execute(_ROW, keys).scalar_one()

    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            with pytest.raises(DBAPIError) as invalid_arm, conn.begin_nested():
                conn.execute(_UNIT_OUTCOME, {**keys, "arm_code": "A3"}).one()
            o44._assert_rejection(invalid_arm.value, "23514", "UNIT_MISSING_OUTCOME_SOURCE_INVALID")
            units = [dict(conn.execute(_UNIT_OUTCOME, {**keys, "arm_code": arm}).mappings().one())
                     for arm in ("Q0", "A1", "A2")]
        assert [r["eligible_observed_checkpoint_state"] for r in units] == ["SETTLED", "NO_EFFECT_CLOSED", "NO_EFFECT_CLOSED"]
        assert all((r["itt_state"], r["missing_reason"], r["realized_metric_ppm"])
                   == ("OUTCOME_MISSING", "FORWARD_SOURCE_ABSENT", None) for r in units)
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            pairs = [dict(row) for row in conn.execute(_PAIR, keys).mappings()]
        assert [(p["left_arm_code"], p["right_arm_code"], p["comparison_state"]) for p in pairs] == [
            ("Q0", "A1", "BOTH_MISSING"), ("Q0", "A2", "BOTH_MISSING"), ("A1", "A2", "BOTH_MISSING"),
        ]
        _reject(rr, keys, "23514", "COMMON_OUTCOME_LABEL_UNIVERSE_INVALID")
        label: _Row = {}
        real_commit = rr.dialect.do_commit
        with rr.connect() as writer:
            physical = writer.connection.driver_connection

            def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
                """数据库实际提交后，仅向指定连接注入 ACK 丢失。"""
                real_commit(connection)
                if connection.driver_connection is physical:
                    raise OSError(_LABEL_ACK)

            with monkeypatch.context() as patch:
                patch.setattr(rr.dialect, "do_commit", commit_then_lose_ack)
                with pytest.raises(OSError, match=_LABEL_ACK), writer.begin():
                    v6._tenant(writer, keys)
                    with pytest.raises(DBAPIError) as wrong, writer.begin_nested():
                        writer.execute(_LABEL, {**keys, "unit_sha256": "0" * 64}).one()
                    o44._assert_rejection(wrong.value, "23514", "ASSESSMENT_LABEL_SOURCE_INVALID")
                    label.update(writer.execute(_LABEL, keys).mappings().one())
            writer.invalidate()
        assert (label["label"], label["assessment_sha256"], label["forward_snapshot_sha256"]) == (
            "MISSING", assessment.binding["assessment_sha256"], forward["forward_snapshot_sha256"],
        )
        assert label["missing_reason"] == forward["missing_reason"]
        assert all(label[key] is None for key in ("security_return_ppm", "benchmark_return_ppm", "excess_return_ppm"))
        _reject(rr, keys, "23514", "ASSESSMENT_COVERAGE_DENOMINATOR_INVALID")
        # 数值正确的 Q59 也必须提供同源输入清单。
        with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, keys)
            candidate = conn.begin_nested()
            try:
                _stage_metrics(conn, keys, stamp)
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
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            assert conn.connection.driver_connection is not physical
            assert dict(conn.execute(_LABEL, keys).mappings().one()) == label
            assert [dict(conn.execute(_UNIT_OUTCOME, {**keys, "arm_code": arm}).mappings().one())
                    for arm in ("Q0", "A1", "A2")] == units
            assert [dict(row) for row in conn.execute(_PAIR, keys).mappings()] == pairs
            calibration = [dict(row) for row in conn.execute(_CALIBRATION, keys).mappings()]
            assert {m["metric_code"]: (m["denominator_count"], m["metric_value_ppm"]) for m in calibration} == {
                "COVERAGE_PPM": (1, 1000000), "ABSTENTION_PPM": (1, 0),
            }
            assert len({m["input_manifest_sha256"] for m in calibration}) == 1
            confidence_rows = conn.execute(confidence._CALL, keys).scalars().all()
            assert len(confidence_rows) == 9 and all(row["denominator_count"] == 0 for row in confidence_rows)
            empirical_rows = conn.execute(empirical._CALL, keys).scalars().all()
            assert len(empirical_rows) == 4 and all(row["denominator_count"] == 0 for row in empirical_rows)
            avoided = conn.execute(avoided_loss._CALL, keys).scalar_one()
            assert (avoided["decision_bucket"], avoided["denominator_count"], avoided["metric_value_ppm"]) == ("REJECT", 0, None)
        _reject(rr, keys, "55000", "COMMON_OUTCOME_PORTFOLIO_VERIFIER_UNAVAILABLE")
        with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, keys)
            trial = conn.begin_nested()
            try:
                conn.exec_driver_sql("""
                    ALTER TABLE dayu_platform.assessment_calibration_metrics DISABLE TRIGGER outcome_final_no_change_v1
                """)
                assert conn.execute(text("""
                    UPDATE dayu_platform.assessment_calibration_metrics SET input_manifest_sha256=repeat('0',64)
                    WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
                      AND metric_code='CALIBRATION_ERROR_PPM'
                """), keys).rowcount == 1
                login = rr.url.username
                assert login is not None and login.isidentifier()
                with pytest.raises(DBAPIError) as drift, conn.begin_nested():
                    conn.exec_driver_sql(f'SET LOCAL SESSION AUTHORIZATION "{login}"')
                    conn.execute(_FINAL, keys).all()
                o44._assert_rejection(drift.value, "23514", "ASSESSMENT_CONFIDENCE_METRIC_UNIVERSE_INVALID")
            finally:
                trial.rollback()
            trial = conn.begin_nested()
            try:
                conn.exec_driver_sql("""
                    ALTER TABLE dayu_platform.assessment_calibration_metrics DISABLE TRIGGER outcome_final_no_change_v1
                """)
                assert conn.execute(text("""
                    DELETE FROM dayu_platform.assessment_calibration_metrics
                    WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
                      AND metric_code='EMPIRICAL_OUTCOME_PPM'
                """), keys).rowcount == 4
                with pytest.raises(DBAPIError) as omitted, conn.begin_nested():
                    conn.exec_driver_sql(f'SET LOCAL SESSION AUTHORIZATION "{login}"')
                    conn.execute(_FINAL, keys).all()
                o44._assert_rejection(omitted.value, "23514", "ASSESSMENT_EMPIRICAL_METRIC_UNIVERSE_INVALID")
            finally:
                trial.rollback()
        with admin.begin() as conn:
            assert conn.execute(_ROW, keys).scalar_one() == frozen
