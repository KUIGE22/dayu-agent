"""在同一混合 Q85 用原 O36/O38 持久化六臂合格结果及比较。"""

from datetime import datetime
from hashlib import sha256
from typing import Literal
from uuid import UUID, uuid4

import pytest
from psycopg.errors import CheckViolation
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_common_forward_missing as forward
from tests.integration.investment import test_b0_common_forward_present as present
from tests.integration.investment import test_b0_common_outcome_confidence as confidence
from tests.integration.investment import test_b0_common_outcome_empirical as empirical
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_common_outcome_pairs as pairs
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment import test_b0_unit_outcome_realized as realized
from tests.integration.investment.o28_research_parent import Row

_SQL = realized._SQL.with_name("mixed-unit-outcome-realized.sql")
_PIN = "20ec7248b9b1394342e475eac26947ef253e0ebafefc548753914f0254a6f91d"
_METHOD = codec._canonical({
    "schema": "investment.unit-realized-metric/v1",
    "method": "UNIT_SIGNED_MARK_VS_EXECUTION_PPM_V1",
    "trade_formula": (
        "trunc((side_sign * (terminal_mark_minor * fill_quantity - fill_notional_minor) "
        "- fee_minor) * 1000000 / fill_notional_minor)"
    ),
    "side_sign": {"BUY": 1, "SELL": -1},
    "no_trade_value_ppm": 0,
    "trade_source": "FULL_SETTLED_ZERO_FEE_BUY_OR_NATIVE_SELL_T0",
    "no_trade_source": "NATIVE_PEER_NO_EFFECT",
    "terminal_mark_source": "APPROVED_SAME_CUT_OFFICIAL_CLOSE_BASE_CURRENCY",
})
_REVIEW = UUID("52282800-0000-4000-8000-000000000156")
_ARMS = ("Q0", "A1", "A2")
_ACK = "synthetic mixed O36/O38 COMMIT acknowledgement loss"
_UNITS = text("""
    SELECT DISTINCT f.fill_side,f.unit_id,f.unit_version,f.unit_sha256
    FROM dayu_platform.shadow_fills f
    WHERE (f.tenant_id,f.experiment_id,f.experiment_version,f.experiment_config_sha256)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
    ORDER BY f.fill_side
""")
_OUTCOMES = text("""
    SELECT to_jsonb(o) FROM dayu_platform.unit_outcomes o
    WHERE (o.tenant_id,o.outcome_snapshot_id,o.outcome_snapshot_version,o.outcome_snapshot_sha256)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
      AND o.eligibility_result='ELIGIBLE'
    ORDER BY o.unit_id,array_position(ARRAY['Q0','A1','A2'],o.arm_code::text)
""")
_PAIRS = text("""
    SELECT p.* FROM dayu_platform.pair_deltas p
    JOIN dayu_platform.quant_experiment_units u USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id)
    WHERE (p.tenant_id,p.outcome_snapshot_id,p.outcome_snapshot_version,p.outcome_snapshot_sha256)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
      AND u.eligibility_result='ELIGIBLE'
    ORDER BY p.unit_id,p.left_arm_code,p.right_arm_code
""")
_RECEIPTS = text("""
    SELECT r.unit_id,r.arm_code,r.observation_receipt_id,r.observation_receipt_sha256,r.observed_checkpoint_state
    FROM dayu_platform.common_outcome_ledger_cuts c
    JOIN dayu_platform.unit_arm_checkpoint_observation_receipts r USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        arm_id,arm_code,portfolio_id,portfolio_version,portfolio_sha256)
    WHERE (c.tenant_id,c.outcome_snapshot_id,c.outcome_snapshot_version,c.outcome_snapshot_sha256)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
      AND r.observed_at=c.cut_observed_at AND r.created_at=c.cut_observed_at
""")
_POLICY = text("""
    SELECT p.*,encode(sha256(p.policy_bytes),'hex') AS policy_bytes_sha256
    FROM dayu_platform.quant_experiments e
    JOIN dayu_platform.quant_policy_snapshots p
      USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
""")
_FORWARDS = text("""
    SELECT f.* FROM dayu_platform.common_forward_return_snapshots f
    WHERE (f.tenant_id,f.outcome_snapshot_id,f.outcome_snapshot_version,f.outcome_snapshot_sha256)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
""")
_LABELS = text("""
    SELECT l.* FROM dayu_platform.assessment_correctness_labels l
    WHERE (l.tenant_id,l.outcome_snapshot_id,l.outcome_snapshot_version,l.outcome_snapshot_sha256)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
""")
_CONFIDENCE_GENESIS8_SHA256 = "1c95ac1b7cad0f2758932265f30895d835c91783188b47c32a990c9cb336bfe6"


def _install_genesis8_confidence(conn: Connection) -> None:
    """复用已安装的 O08 八源策略解码，保留原置信度分区的目录、ACL 和语义摘要校验。"""
    source = codec._pinned(confidence.approval._SQL, confidence.approval._PIN).decode()
    changes = (
        ("afb3a395db924a38530dab87d33e4768f3f0d259e73d9f9e4c1db08598241646",
         "ab25b4a8d740d5862320bdecc227ac9b539aa5c538bb42f5e52fe22863bc8fbe"),
        ("        ) expected(signature,body_sha,is_definer)",
         """            ,('dayu_platform._check_staged_o08_full34_v1(json)',
             '9e53703a5ca8fc1a33a73136580ca55a91dd4a9e2d0b9675687e5f376d6e09c4',false)
            ,('dayu_o08_policy_source._check_threshold_v1(json)',
             '2a449faaa6039fb24c0938b51cbb8a41656a24d5496ab412e32897cdb7cb5830',false)
        ) expected(signature,body_sha,is_definer)"""),
        ("ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']",
         """(CASE expected.signature
              WHEN 'dayu_platform._check_staged_o08_full34_v1(json)'
                  THEN ARRAY['search_path=pg_catalog, pg_temp','row_security=on']
              WHEN 'dayu_o08_policy_source._check_threshold_v1(json)'
                  THEN ARRAY['search_path=pg_catalog, pg_temp']
              ELSE ARRAY['search_path=pg_catalog, dayu_platform','row_security=on'] END)"""),
        ("PERFORM dayu_platform._rr_t_executionpolicypayloadv1_416b918a(doc);",
         "PERFORM dayu_platform._check_staged_o08_full34_v1(doc);"),
    )
    for old, new in changes:
        assert source.count(old) == 1
        source = source.replace(old, new)
    assert sha256(source.encode()).hexdigest() == _CONFIDENCE_GENESIS8_SHA256
    conn.exec_driver_sql(source, execution_options=archive._NO_PARAMETERS)
    conn.exec_driver_sql(codec._pinned(confidence._SQL, confidence._PIN).decode(), execution_options=archive._NO_PARAMETERS)
    intervals = codec._pinned(empirical.intervals._SQL, empirical.intervals._PIN).decode()
    predecessor = "ab757d0b1eb3e30295d25661c45db1213f991852851603bc9fa9bfbcaa50247c"
    assert intervals.count(predecessor) == 1
    intervals = intervals.replace(predecessor, "45ef24da69d835d86ef20ffdb7f9fb5d9971662d5341f6a724ebb985075c320e")
    assert sha256(intervals.encode()).hexdigest() == "23cd361e4601a0b8d45857991dfe1fd5874cc59bd850d7703dc7ec8258eec001"
    conn.exec_driver_sql(intervals, execution_options=archive._NO_PARAMETERS)
    conn.exec_driver_sql(codec._pinned(empirical._SQL, empirical._PIN).decode(), execution_options=archive._NO_PARAMETERS)


def approve_mixed_research_policy(conn: Connection, experiment: Row) -> None:
    """用原生 Q09 记录早于 DRAFT 的区间和分区审批，安装或源身份失配时抛异常。"""
    v6._tenant(conn, experiment)
    final._install_label(conn)
    present.install_common_forward_present_fixture(conn)
    final._install_coverage(conn)
    _install_genesis8_confidence(conn)
    policy = dict(conn.execute(_POLICY, experiment).mappings().one())
    confidence.approve_confidence_fixture(conn, policy)
    empirical.approve_empirical_intervals_fixture(conn, policy)


def approve_mixed_forward_sources(conn: Connection, keys: Row, benchmark: UUID) -> None:
    """为同一 DRAFT 审批前瞻基准，网格或时序失配时抛异常。"""
    grid_sha = conn.execute(present._APPROVED, keys).scalar_one()
    approved = conn.execute(present._REGISTER, {
        **keys, "benchmark_security_id": benchmark, "mark_grid_sha256": grid_sha,
        "release_review_id": uuid4(), "release_review_sha256": sha256(b"synthetic mixed forward review").hexdigest(),
    }).scalar_one()
    assert isinstance(approved, datetime)


def approve_mixed_unit_metric(conn: Connection, keys: Row) -> None:
    """安装原 O36 与固定混合方法，绑定 DRAFT 和合成授权字节；安装或校验失败时抛异常。"""
    realized.install_unit_realized_outcome_fixture(conn)
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)
    approved_at = conn.execute(realized._APPROVE, {
        **keys, "policy_drift": False, "method_bytes": _METHOD, "review_id": _REVIEW,
        "review_sha256": sha256(b"synthetic same-cut mixed unit method review").hexdigest(),
    }).scalar_one()
    assert isinstance(approved_at, datetime)


def _materialize(conn: Connection, keys: Row, units: list[Row]) -> tuple[list[dict[str, JsonValue]], list[Row]]:
    """用同一 SYSTEM 事务写入或重放六条 Q56/Q58，行数或来源错误时抛异常。"""
    v6._tenant(conn, keys)
    conn.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
    outcomes: list[dict[str, JsonValue]] = []
    comparisons: list[Row] = []
    for unit in units:
        scope = {**keys, **unit}
        outcomes.extend(realized._rows(conn, scope))
        comparisons.extend(dict(row) for row in conn.execute(pairs._ENTRY, scope).mappings())
    return outcomes, comparisons


def _materialize_research(
    conn: Connection, keys: Row, units: list[Row], *, no_assessment_side: Literal["BUY", "SELL"] | None,
) -> list[tuple[Row, Row | None]]:
    """为合格市场生成前瞻收益，为有评估的单元生成标签。原入口拒绝无 AS 的取消单元。"""
    v6._tenant(conn, keys)
    rows: list[tuple[Row, Row | None]] = []
    for unit in units:
        scope = {**keys, **unit}
        snapshot = dict(conn.execute(forward._CALL, scope).mappings().one())
        if unit["fill_side"] == no_assessment_side:
            with pytest.raises(DBAPIError) as refused, conn.begin_nested():
                conn.execute(final._LABEL, scope).mappings().one()
            assert isinstance(reason := refused.value.orig, CheckViolation)
            assert reason.diag.message_primary == "ASSESSMENT_LABEL_SOURCE_INVALID"
            rows.append((snapshot, None))
        else:
            rows.append((snapshot, dict(conn.execute(final._LABEL, scope).mappings().one())))
    return rows


def _assert_research_sources(
    conn: Connection, keys: Row, units: list[Row], expected: list[tuple[Row, Row | None]], *,
    fallback_side: Literal["BUY", "SELL"] | None, no_assessment_side: Literal["BUY", "SELL"] | None,
) -> None:
    """独立比对两套原生结果和基准差，拒绝给缺报价单位产生标签。"""
    snapshots = {row["unit_id"]: dict(row) for row in conn.execute(_FORWARDS, keys).mappings()}
    labels = {row["unit_id"]: dict(row) for row in conn.execute(_LABELS, keys).mappings()}
    assert len(snapshots) == len(expected) == 2
    assert snapshots.keys() == {unit["unit_id"] for unit in units}
    assert labels.keys() == {unit["unit_id"] for unit in units if unit["fill_side"] != no_assessment_side}
    reference = {"BUY": ("CAUTION", "INCORRECT", 100_000, 50_000), "SELL": ("REJECT", "CORRECT", 0, -50_000)}
    for unit, (snapshot, label) in zip(units, expected, strict=True):
        assert snapshots[unit["unit_id"]] == snapshot
        assert (snapshot["state"], snapshot["missing_reason"]) == ("SEALED", None)
        if label is None:
            assert unit["fill_side"] == no_assessment_side
            continue
        assert labels[unit["unit_id"]] == label
        if unit["fill_side"] == fallback_side:
            expected_label = ("ABSTAIN", "NOT_APPLICABLE", None, None, None)
        else:
            decision, correctness, security, excess = reference[str(unit["fill_side"])]
            expected_label = (decision, correctness, security, 50_000, excess)
        assert (label["assessment_decision"], label["label"], label["security_return_ppm"],
                label["benchmark_return_ppm"], label["excess_return_ppm"]) == expected_label
        assert label["missing_reason"] is None
        assert all(label[key] == snapshot[key] for key in (
            "forward_snapshot_id", "forward_snapshot_version", "forward_snapshot_sha256",
        ))


def verify_mixed_eligible_outcomes(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, keys: Row, *,
    fallback_side: Literal["BUY", "SELL"] | None, cancelled_side: Literal["BUY", "SELL"] | None = None,
    rejected_buy: bool = False,
) -> None:
    """按原生成交逐臂验算指标，复核 Q76/Q56 双侧比较和真实提交确认丢失；失配时抛异常。"""
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        units = [dict(row) for row in conn.execute(_UNITS, keys).mappings()]
        assert [row["fill_side"] for row in units] == ["BUY", "SELL"]
    no_assessment_side = "BUY" if rejected_buy else cancelled_side
    refusal = {**keys, **units[0], "arm_code": "Q0"}
    v6._assert_rejected(app, realized._CALL, refusal, "42501",
                        "permission denied for function generate_realized_unit_outcome_v1")

    original: tuple[list[dict[str, JsonValue]], list[Row]] | None = None
    research: list[tuple[Row, Row | None]] = []
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        commit = rr.dialect.do_commit
        with rr.connect() as writer:
            backend = writer.connection.driver_connection

            def lose_ack(connection: PoolProxiedConnection) -> None:
                """目标连接真实提交后丢弃确认。"""
                commit(connection)
                if connection.driver_connection is backend:
                    raise OSError(_ACK)

            with monkeypatch.context() as patch:
                patch.setattr(rr.dialect, "do_commit", lose_ack)
                with pytest.raises(OSError, match=_ACK), writer.begin():
                    original = _materialize(writer, keys, units)
                    research = _materialize_research(writer, keys, units, no_assessment_side=no_assessment_side)
                    with admin.begin() as independent:
                        independent.exec_driver_sql("SET TRANSACTION READ ONLY")
                        v6._tenant(independent, keys)
                        assert not independent.execute(_OUTCOMES, keys).all()
                        assert not independent.execute(_PAIRS, keys).all()
                        assert not independent.execute(_FORWARDS, keys).all()
                        assert not independent.execute(_LABELS, keys).all()
            writer.invalidate()
        assert original is not None
        with rr.begin() as replay:
            assert replay.connection.driver_connection is not backend
            assert _materialize(replay, keys, units) == original
            assert _materialize_research(replay, keys, units, no_assessment_side=no_assessment_side) == research

    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        conn.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
        v6._tenant(conn, keys)
        _assert_research_sources(conn, keys, units, research, fallback_side=fallback_side, no_assessment_side=no_assessment_side)
        outcomes = {(row["unit_id"], row["arm_code"]): row for row in conn.execute(_OUTCOMES, keys).scalars()}
        receipts = {(str(row["unit_id"]), row["arm_code"]): row for row in conn.execute(_RECEIPTS, keys).mappings()}
        expected = {(row["unit_id"], row["arm_code"]): row for row in original[0]}
        assert len(outcomes) == len(receipts) == len(expected) == 6
        assert outcomes == expected and outcomes.keys() == receipts.keys()
        buy_return = (220 - 200) * 1_000_000 // 200
        sell_return = -((207 * 1_000_000) // (10 * 137))
        values = {
            "BUY": (buy_return, 0 if cancelled_side == "BUY" else buy_return, buy_return if fallback_side == "BUY" else 0),
            "SELL": (sell_return, 0, 0) if cancelled_side == "SELL" else (sell_return,) * 3,
        }
        for unit in units:
            side = unit["fill_side"]
            assert isinstance(side, str)
            for arm, metric in zip(_ARMS, values[side], strict=True):
                identity = (str(unit["unit_id"]), arm)
                row, receipt = outcomes[identity], receipts[identity]
                cancelled = side == cancelled_side and arm in ("A1", "A2")
                no_trade = cancelled or (side == "BUY" and arm == "A2" and fallback_side != "BUY")
                state = "ELIGIBLE_NO_TRADE" if no_trade else "ELIGIBLE_TRADE"
                if cancelled:
                    state = "CANCELLED"
                elif side == fallback_side and arm != "Q0":
                    state = "FALLBACK"
                assert (row["itt_state"], row["realized_metric_ppm"], row["algorithm_version"]) == (state, metric, 2)
                assert (row["eligible_observed_checkpoint_state"], row["missing_reason"]) == (
                    "NO_EFFECT_CLOSED" if no_trade else "SETTLED", None,
                )
                assert row["eligible_observation_receipt_id"] == str(receipt["observation_receipt_id"])
                assert row["eligible_observation_receipt_sha256"] == receipt["observation_receipt_sha256"]
        compared = [dict(row) for row in conn.execute(_PAIRS, keys).mappings()]
        assert {row["comparison_sha256"]: row for row in compared} == {
            row["comparison_sha256"]: row for row in original[1]
        }
        assert len(compared) == 6
        for row in compared:
            left = outcomes[str(row["unit_id"]), row["left_arm_code"]]
            right = outcomes[str(row["unit_id"]), row["right_arm_code"]]
            a, b = left["realized_metric_ppm"], right["realized_metric_ppm"]
            assert isinstance(a, int) and isinstance(b, int)
            assert (row["left_outcome_sha256"], row["right_outcome_sha256"]) == (
                left["outcome_sha256"], right["outcome_sha256"],
            )
            assert (row["left_itt_state"], row["right_itt_state"]) == (left["itt_state"], right["itt_state"])
            assert (row["comparison_state"], row["delta_value"]) == ("COMPARABLE", b - a)
