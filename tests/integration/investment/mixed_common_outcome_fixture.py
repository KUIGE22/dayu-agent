"""从同一合成混合实验的 QPOP、原生账本与 O43 封存共同截点。"""

from datetime import datetime, timezone
from json import loads
from pathlib import Path
from typing import Literal
from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text

from dayu.investment.domain.portfolio_performance import (
    ArmCode,
    FeeDirection,
    PortfolioMetricArmV1,
    PortfolioMetricFeeExpenseContributionV1,
    PortfolioMetricFillContributionV1,
    PortfolioMetricInputsV1,
    PortfolioMetricValuedPointV1,
    compute_portfolio_metrics_v1,
)
from tests.integration.investment import test_b0_common_outcome_calendar_grid as calendar
from tests.integration.investment import test_b0_common_forward_present as present
from tests.integration.investment import test_b0_common_outcome_cut as native
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_common_outcome_held_valuation as held_value
from tests.integration.investment import test_b0_common_outcome_mark_grid as grid
from tests.integration.investment import test_b0_common_outcome_pairs as pairs
from tests.integration.investment import test_b0_no_effect_observation as no_effect
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_outcome_ledger_cut_readback as ledger
from tests.integration.investment import test_b0_portfolio_outcome_held as held_outcome
from tests.integration.investment import test_b0_protected_shared_outcome_cut as shared
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment import test_b0_unit_outcome_ineligible as ineligible
from tests.integration.investment.mixed_billing_brief_fixture import (
    approve_mixed_billing_brief,
    approve_mixed_v9_brief,
    install_mixed_billing_brief,
)
from tests.integration.investment.mixed_unit_outcome_fixture import (
    approve_mixed_forward_sources,
    approve_mixed_research_policy,
    approve_mixed_unit_metric,
)
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.settled_observation_fixture import install_settled_observation_fixture

_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/held-settled-common-stage.sql"
_PIN = "8f4ea95f057dc189219f2f407448af66ff77a586f009347ca3ce73dafa24000b"
_INCEPTION_SQL = _SQL.with_name("held-portfolio-inception-mark.sql")
_INCEPTION_PIN = "c093dbd6c94e72836f747a62201dac5a5d22655ba46505c5983082e79de8f438"
_NO_EFFECT_CUT_SQL = _SQL.with_name("mixed-no-effect-cut.sql")
_NO_EFFECT_CUT_PIN = "b88fcfb0c0f2faf4db747eb8e33d6c93b35ed6e1967aaef8174f96165323f078"
_ARMS = ("Q0", "A1", "A2")
_SELL_PRICE = 137
_BUY_PRICE = 200
_BUY_CLOSE = 220
_HELD_PRICE = 200
_FEES = 207
_ACK = "synthetic mixed O33 COMMIT acknowledgement loss"
_CAP_SOURCE = text("""
    SELECT e.economic_commit_ordinal,e.economic_manifest_root_sha256,e.economic_commit_sha256,
           e.effect_kind,e.created_at,cp.closed_at,cp.checkpoint_sha256,
           t.treatment_reason,a.accepted_delta_quantity,a.ordered_quantity,
           e.expected_ledger_transaction_count,e.expected_ledger_posting_count
    FROM dayu_platform.unit_arm_continuation_checkpoints cp
    JOIN dayu_platform.execution_effect_bundles e
      USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
             decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,
             candidate_id,security_id,arm_id,arm_code,portfolio_id,portfolio_version,portfolio_sha256,execution_window_id)
    JOIN dayu_platform.shadow_admission_receipts a
      ON (a.tenant_id,a.execution_effect_bundle_id,a.effect_bundle_version,a.effect_bundle_sha256)
       = (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256)
    JOIN dayu_platform.risk_verdicts r
      ON (r.tenant_id,r.risk_verdict_id,r.verdict_sha256)=(a.tenant_id,a.risk_verdict_id,a.verdict_sha256)
    JOIN dayu_platform.treatment_lines t
      ON (t.tenant_id,t.treatment_line_id,t.treatment_line_version,t.treatment_line_sha256)
       = (r.tenant_id,r.treatment_line_id,r.treatment_line_version,r.treatment_line_sha256)
    WHERE (cp.tenant_id,cp.checkpoint_id,cp.checkpoint_version)=(:tenant_id,:checkpoint_id,:checkpoint_version)
      AND e.effect_kind='ADMISSION'
""")
_CANCELLED_SOURCE = text("""
    SELECT cp.checkpoint_sha256,cp.created_at,cp.closed_at,
           l.line_disposition,l.closed_reason,l.current_quantity,l.proposed_target_quantity,
           cp.consumption_disposition,t.consumption_disposition AS treatment_disposition,t.assessment_present,
           dayu_platform._staged_cancelled_effect_absent_v1(l,cp.execution_window_id) AS effects_absent
    FROM dayu_platform.unit_arm_continuation_checkpoints cp
    LEFT JOIN dayu_platform.trade_proposal_lines l
      ON (l.tenant_id,l.proposal_id,l.proposal_version,l.line_ordinal,l.line_sha256)
       = (cp.tenant_id,cp.proposal_id,cp.proposal_version,cp.proposal_line_ordinal,cp.proposal_line_sha256)
    LEFT JOIN dayu_platform.treatment_lines t
      ON (t.tenant_id,t.treatment_line_id,t.treatment_line_version,t.treatment_line_sha256)
       = (l.tenant_id,l.treatment_line_id,l.treatment_line_version,l.treatment_line_sha256)
    WHERE (cp.tenant_id,cp.checkpoint_id,cp.checkpoint_version)=(:tenant_id,:checkpoint_id,:checkpoint_version)
""")
_INELIGIBLE_UNIT = text("""
    SELECT unit_id,unit_version,unit_sha256,ineligible_reason FROM dayu_platform.quant_experiment_units
    WHERE (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
      AND eligibility_result='INELIGIBLE'
""")
_INELIGIBLE_PARENTS = text("""
    SELECT cp.arm_code,cp.portfolio_id,cp.checkpoint_id,cp.checkpoint_sha256,
           cp.ineligible_finalization_receipt_id,cp.ineligible_finalization_receipt_sha256,
           cp.ineligible_treatment_root_sha256,cp.ineligible_proposal_line_root_sha256,
           b.ineligible_finalization_receipt_id AS batch_receipt_id,b.ineligible_finalization_receipt_sha256 AS batch_receipt_hash
    FROM dayu_platform.unit_arm_continuation_checkpoints cp
    JOIN dayu_platform.quant_decision_batches b
      USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
             decision_batch_id,decision_batch_version,decision_batch_sha256)
    WHERE (cp.tenant_id,cp.experiment_id,cp.experiment_version,cp.experiment_config_sha256,
           cp.unit_id,cp.unit_version,cp.unit_sha256)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,
          :unit_id,:unit_version,:unit_sha256)
      AND cp.state='INELIGIBLE_NO_EFFECT_CLOSED' AND b.ineligible_finalization_state='SEALED'
""")
_CUT_PORTFOLIOS = text("""
    SELECT arm_code,portfolio_id FROM dayu_platform.common_outcome_ledger_cuts
    WHERE (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
           outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,
          :outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
""")


def _bind_marks(conn: Connection, keys: Row, monkeypatch: pytest.MonkeyPatch) -> None:
    """从原 Q19/Q46 提取期初时点和证券，按真实日历封存合成收盘价；覆盖错误时抛异常。"""
    start, end = conn.execute(text("""
        SELECT return_observation_start_at,as_of_at FROM dayu_platform.common_outcome_snapshots
        WHERE (tenant_id,outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
            =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
    """), keys).one()
    opening = conn.execute(text("""
        SELECT DISTINCT created_at FROM dayu_platform.shadow_ledger_transactions
        WHERE (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
            =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
          AND transaction_kind='OPENING'
    """), keys).scalar_one()
    assert isinstance(start, datetime) and isinstance(end, datetime) and isinstance(opening, datetime)
    start, opening, end = (value.astimezone(timezone.utc) for value in (start, opening, end))
    assert start.date() < opening.date() <= end.date() and opening < end
    buy, sell = conn.execute(text("""
        SELECT DISTINCT fill_side,security_id FROM dayu_platform.shadow_fills
        WHERE (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
            =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
        ORDER BY fill_side
    """), keys).all()
    assert buy.fill_side == "BUY" and sell.fill_side == "SELL"
    held = conn.execute(text("""
        SELECT security_id FROM dayu_platform.quant_experiment_units
        WHERE (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
            =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
          AND eligibility_result='INELIGIBLE'
    """), keys).scalar_one()
    tenant = keys["tenant_id"]
    assert isinstance(tenant, UUID)
    benchmark = present.seed_forward_benchmark_fixture(conn, tenant)
    prices = ((buy.security_id, _BUY_PRICE, _BUY_CLOSE), (sell.security_id, _SELL_PRICE, _SELL_PRICE),
              (held, _HELD_PRICE, _HELD_PRICE), (benchmark, 100, 105))
    assert all(isinstance(security, UUID) for security, _, _ in prices)
    assert len({security for security, _, _ in prices}) == 4
    marks = tuple((security, point, final_price if point==end else initial_price)
                  for security, initial_price, final_price in prices for point in (start, end))
    approval = calendar.bind_complete_outcome_calendar_fixture(conn, keys, start, end, monkeypatch, marks=marks)
    assert isinstance(conn.execute(calendar._REGISTER, approval).scalar_one(), datetime)
    approve_mixed_forward_sources(conn, keys, benchmark)


def _assert_mixed_metrics(
    conn: Connection, keys: Row, cuts: list[Row], *, a2_bought: bool, cancelled_side: Literal["BUY", "SELL"] | None,
    actual_v9: bool = False,
) -> None:
    """用同一 Q20、批准标记与 Q71 独立核算 Q54/Q55，任一臂不一致时抛异常。"""
    valued, outcomes = shared._read_valuations_and_outcomes(conn, keys)
    arm_rows: list[PortfolioMetricArmV1] = []
    for cut in cuts:
        arm_id, arm_code = cut["arm_id"], cut["arm_code"]
        assert isinstance(arm_id, UUID) and isinstance(arm_code, str)
        arm_rows.append(PortfolioMetricArmV1(arm_id, ArmCode(arm_code)))
    arms = tuple(arm_rows)
    for arm, cut, valuation, outcome in zip(arms, cuts, valued, outcomes, strict=True):
        bought = arm.arm_code is ArmCode.Q0 or a2_bought or (arm.arm_code is ArmCode.A1 and cancelled_side != "BUY")
        sold = arm.arm_code is ArmCode.Q0 or cancelled_side != "SELL"
        opening_market = 10*_SELL_PRICE + 5*_HELD_PRICE
        close_market = 5*_HELD_PRICE + (2*_BUY_CLOSE if bought else 0) + (0 if sold else 10*_SELL_PRICE)
        close_cash = 1000 + (10*_SELL_PRICE - _FEES if sold else 0) - (2*_BUY_PRICE if bought else 0)
        accounts = [(kind, amounts) for kind, _, amounts, _ in conn.execute(shared._ACCOUNTING, cut)]
        assert [amounts for kind, amounts in accounts if kind == "CASH"] == [[close_cash, 0]]
        assert [amounts for kind, amounts in accounts if kind == "OBLIGATION"] == [[0]]
        assert sum(amounts[0] for kind, amounts in accounts if kind == "LOT") == 5 + (2 if bought else 0) + (0 if sold else 10)
        assert all(amounts[-1] == 0 for kind, amounts in accounts if kind == "RESERVATION")
        held_value._assert_values(valuation, cut, close_cash, close_market)
        assert outcome["portfolio_snapshot_sha256"] == valuation["portfolio_snapshot_sha256"]
        assert outcome["cost_set_sha256"] == keys["cost_set_sha256"]
        cost_summary, costs = three._read_arm_cost(conn, keys, cut)
        for field in ("arm_cost_allocation_state", "arm_cost_entry_count", "effective_cost_basis", "billing_status"):
            assert outcome[field] == cost_summary[field]
        points = (PortfolioMetricValuedPointV1(0, 1000, opening_market, 0, 0),
                  PortfolioMetricValuedPointV1(1, close_cash, close_market, 0, 0))
        notionals = ((2*_BUY_PRICE,) if bought else ()) + ((10*_SELL_PRICE,) if sold else ())
        fills = tuple(PortfolioMetricFillContributionV1(i, value) for i, value in enumerate(notionals))
        fees = (PortfolioMetricFeeExpenseContributionV1(0, FeeDirection.DEBIT, _FEES),) if sold else ()
        expected = compute_portfolio_metrics_v1(
            PortfolioMetricInputsV1(arm, arms, points, fills, fees, costs), limits=shared._METRIC_LIMITS,
        )
        assert (outcome["return_ppm"], outcome["drawdown_ppm"], outcome["turnover_ppm"], outcome["exposure_ppm"],
                outcome["fee_minor"], outcome["model_cost_minor"]) == (
            expected.return_ppm, expected.drawdown_ppm, expected.turnover_ppm, expected.exposure_ppm,
            expected.fee_minor, expected.model_cost_minor,
        )
        model_cost = 6 if actual_v9 else 100 if cancelled_side is not None else 200
        assert expected.model_cost_minor == (model_cost if arm.arm_code is ArmCode.Q0 else 0)


def _assert_cap_observation(conn: Connection, receipt: Row, cut: Row, *, expected_head: int) -> None:
    """独立核对 CAP 的原 ADMISSION 与 Q85 内历史序号，并重算原 Q76 身份和摘要。"""
    source = conn.execute(_CAP_SOURCE, receipt).mappings().one()
    assert (source["treatment_reason"], source["effect_kind"], source["economic_commit_ordinal"]) == (
        "CAP", "ADMISSION", 2,
    )
    assert tuple(source[key] for key in shared._ECONOMIC) == ledger._tail(conn, cut, 2)[:3]
    assert cut["economic_commit_ordinal"] == expected_head
    assert (source["accepted_delta_quantity"], source["ordered_quantity"],
            source["expected_ledger_transaction_count"], source["expected_ledger_posting_count"]) == (0, 0, 0, 0)
    assert source["created_at"] == source["closed_at"] <= receipt["observed_at"]
    assert source["checkpoint_sha256"] == receipt["observed_checkpoint_sha256"]


def _assert_cancelled_observation(
    conn: Connection, receipt: Row, cut: Row, *, cancelled_side: Literal["BUY", "SELL"] | None,
) -> bool:
    """按原 Q48→Q41/Q65 重验已取消槽及同臂 Q85。来源或经济效果缺失形状不符时抛异常。"""
    source = conn.execute(_CANCELLED_SOURCE, receipt).mappings().one()
    if source["consumption_disposition"] != "AUDIT_ONLY_CANCELLED":
        return False
    assert (source["line_disposition"], source["closed_reason"], source["treatment_disposition"],
            source["assessment_present"], source["effects_absent"]) == (
        "CANCELLED", "CANCEL_REQUESTED", "AUDIT_ONLY_CANCELLED", False, True,
    )
    assert cancelled_side is not None
    expected_quantity = 10 if cancelled_side == "SELL" else 0
    assert source["proposed_target_quantity"] == source["current_quantity"] == expected_quantity
    assert source["created_at"] == source["closed_at"] <= receipt["observed_at"]
    assert source["checkpoint_sha256"] == receipt["observed_checkpoint_sha256"]
    assert receipt["observed_failure_code"] is None
    ordinal = cut["economic_commit_ordinal"]
    assert isinstance(ordinal, int)
    assert tuple(cut[key] for key in shared._ECONOMIC) == ledger._tail(conn, cut, ordinal)[:3]
    return True


def _assert_no_effect_receipt(receipt: Row, cut: Row) -> None:
    """重算同一截点与终态下的原 Q76 身份和摘要。不匹配时抛异常。"""
    version, cp_version = cut["outcome_snapshot_version"], receipt["checkpoint_version"]
    raw = receipt["receipt_wire"]
    assert isinstance(version, int) and isinstance(cp_version, int) and isinstance(raw, str)
    seed = [
        "DAYU_NO_EFFECT_CHECKPOINT_CUT_ID_V1", str(receipt["tenant_id"]), str(cut["outcome_snapshot_id"]),
        version, str(cut["outcome_snapshot_sha256"]), str(cut["ledger_cut_sha256"]),
        str(receipt["checkpoint_id"]), cp_version,
    ]
    digest = bytearray.fromhex(codec._domain_hash("DAYU_ECONOMIC_UUID8_V1", codec._canonical(seed))[:32])
    digest[6] = (digest[6] & 0x0F) | 0x80
    digest[8] = (digest[8] & 0x3F) | 0x80
    assert receipt["observation_receipt_id"] == UUID(bytes=bytes(digest))
    wire = loads(raw)
    assert wire.pop("observation_receipt_sha256") == receipt["observation_receipt_sha256"]
    assert codec._domain_hash("DAYU_SETTLED_CHECKPOINT_OBSERVATION_V1", codec._canonical(wire)) == (
        receipt["observation_receipt_sha256"]
    )


def verify_mixed_ineligible_outcomes(admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, snapshot: Row) -> None:
    """用同一混合 Q85 生成不合格臂的原生 Q56/Q58，检查 ACK 重放及 Q48/Q13 来源。"""
    with admin.begin() as conn:
        v6._tenant(conn, snapshot)
        unit = dict(conn.execute(_INELIGIBLE_UNIT, snapshot).mappings().one())
        keys = {**snapshot, **unit}
        ineligible.install_ineligible_unit_outcome_fixture(conn)
        pairs.install_pair_delta_fixture(conn)
    ineligible._reject(app, {**keys, "arm_code": "Q0"}, "42501",
                       "permission denied for function generate_ineligible_unit_outcome_v1")
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        original, pid = ineligible._write_three_after_ack_loss(rr, keys, monkeypatch)
        with rr.begin() as replay:
            v6._tenant(replay, keys)
            assert replay.exec_driver_sql("SELECT pg_backend_pid()").scalar_one() != pid
            assert [dict(replay.execute(ineligible._CALL, {**keys, "arm_code": arm}).mappings().one())
                    for arm in _ARMS] == original
            comparisons = [dict(row) for row in replay.execute(pairs._ENTRY, keys).mappings()]
        with rr.begin() as replay:
            v6._tenant(replay, keys)
            assert [dict(row) for row in replay.execute(pairs._ENTRY, keys).mappings()] == comparisons
    with admin.begin() as reader:
        reader.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(reader, keys)
        assert [dict(row) for row in reader.execute(ineligible._ROWS, keys).mappings()] == original
        assert [dict(row) for row in reader.execute(pairs._PERSISTED, keys).mappings()] == comparisons
        parents = {row["arm_code"]: row for row in reader.execute(_INELIGIBLE_PARENTS, keys).mappings()}
        cut_portfolios = {arm: portfolio for arm, portfolio in reader.execute(_CUT_PORTFOLIOS, keys)}
        assert set(parents) == set(cut_portfolios) == set(_ARMS)
        outcomes = {row["arm_code"]: row for row in original}
        for arm, outcome in outcomes.items():
            parent = parents[arm]
            assert outcome["ineligible_source_portfolio_id"] == parent["portfolio_id"] == cut_portfolios[arm]
            for field in ("checkpoint_id", "checkpoint_sha256"):
                assert outcome[f"ineligible_{field}"] == parent[field]
            for field in ("ineligible_finalization_receipt_id", "ineligible_finalization_receipt_sha256",
                          "ineligible_treatment_root_sha256", "ineligible_proposal_line_root_sha256"):
                assert outcome[field] == parent[field]
            assert parent["ineligible_finalization_receipt_id"] == parent["batch_receipt_id"]
            assert parent["ineligible_finalization_receipt_sha256"] == parent["batch_receipt_hash"]
            assert (outcome["itt_state"], outcome["missing_reason"], outcome["realized_metric_ppm"]) == (
                "INELIGIBLE_WITH_REASON", "REFERENCE_QUOTE_MISSING", None,
            )
            assert all(value is None for field, value in outcome.items() if field.startswith("eligible_"))
        assert {(row["left_arm_code"], row["right_arm_code"]) for row in comparisons} == {
            ("Q0", "A1"), ("Q0", "A2"), ("A1", "A2"),
        }
        for row in comparisons:
            assert (row["comparison_state"], row["missing_reason"], row["delta_value"]) == (
                "BOTH_MISSING", "BOTH_MISSING", None,
            )
            assert row["left_outcome_sha256"] == outcomes[row["left_arm_code"]]["outcome_sha256"]
            assert row["right_outcome_sha256"] == outcomes[row["right_arm_code"]]["outcome_sha256"]


def verify_mixed_common_outcome(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, frozen: Row, cost: Row, *,
    a2_bought: bool, cancelled_side: Literal["BUY", "SELL"] | None = None, rejected_buy: bool = False,
    actual_v9: bool = False,
) -> tuple[Row, Row]:
    """提交 Q85/Q54/Q55/Q76 并恢复确认丢失，返回 Q53 键及预先批准的简报身份。"""
    population = {
        "materialized_unit_count": frozen["frozen_materialized_unit_count"],
        "materialized_unit_manifest_root_sha256": frozen["frozen_materialized_unit_manifest_root_sha256"],
    }
    with admin.begin() as conn:
        final._install_final(conn)
        grid.install_outcome_mark_grid_fixture(conn)
        held_value.install_held_valuation_fixture(conn)
        held_outcome.install_held_portfolio_outcome_fixture(conn)
        conn.exec_driver_sql(codec._pinned(_INCEPTION_SQL, _INCEPTION_PIN).decode(), execution_options=archive._NO_PARAMETERS)
        # BUY/SELL 终态证据已由 C13 安装；装配既有 Q76 原子截点阶段。
        conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)
        install_settled_observation_fixture(conn)
        conn.exec_driver_sql(codec._pinned(no_effect._SOURCE, no_effect._SHA).decode(), execution_options=archive._NO_PARAMETERS)
        conn.exec_driver_sql(codec._pinned(_NO_EFFECT_CUT_SQL, _NO_EFFECT_CUT_PIN).decode(),
                             execution_options=archive._NO_PARAMETERS)
        install_mixed_billing_brief(conn)
    experiment = {name: frozen[name] for name in three._EXPERIMENT}
    approval_scope = {**experiment, "tenant": experiment["tenant_id"]}
    if actual_v9:
        approval = approve_mixed_v9_brief(admin, app, approval_scope, monkeypatch)
    else:
        approval = approve_mixed_billing_brief(admin, approval_scope, monkeypatch)
    with admin.begin() as conn:
        approve_mixed_research_policy(conn, {**experiment, "tenant": experiment["tenant_id"]})
        keys = shared._make_draft(
            conn, experiment, population, cost, forward_count=2, label_count=1 if rejected_buy or cancelled_side is not None else 2, calibration_count=16,
        )
        _bind_marks(conn, keys, monkeypatch)
        approve_mixed_unit_metric(conn, keys)

    v6._assert_rejected(app, shared._STAGE, keys, "42501", "permission denied for function stage_held_common_outcome_v2")
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        before: list[Row] = []
        commit = rr.dialect.do_commit
        with rr.connect() as writer:
            first = writer.connection.driver_connection

            def lose_ack(connection: PoolProxiedConnection) -> None:
                """目标连接实际提交后丢弃确认。"""
                commit(connection)
                if connection.driver_connection is first:
                    raise OSError(_ACK)

            with monkeypatch.context() as patch:
                patch.setattr(rr.dialect, "do_commit", lose_ack)
                with pytest.raises(OSError, match=_ACK), writer.begin():
                    v6._tenant(writer, keys)
                    before.extend(shared._stage_rows(writer, keys))
                    xid = writer.exec_driver_sql("SELECT pg_current_xact_id()::text::bigint").scalar_one()
                    expected_heads = {"BUY": (6, 3, 3), "SELL": (6, 4, 2)}
                    expected_ordinals = expected_heads[cancelled_side] if cancelled_side is not None else (6, 6, 6 if a2_bought else 4)
                    assert tuple(cut["economic_commit_ordinal"] for cut in before) == expected_ordinals
                    assert {cut["cut_transaction_snapshot_xid"] for cut in before} == {xid}
                    with admin.begin() as observer:
                        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
                        v6._tenant(observer, keys)
                        shared._assert_uncommitted_stage_absent(observer, keys)
            writer.invalidate()
        with admin.begin() as observer:
            observer.exec_driver_sql("SET TRANSACTION READ ONLY")
            observer.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
            v6._tenant(observer, keys)
            committed = [dict(row) for row in observer.execute(shared._TERMINAL_RECEIPTS, keys).mappings()]
        with rr.begin() as replay:
            v6._tenant(replay, keys)
            assert replay.connection.driver_connection is not first
            assert shared._stage_rows(replay, keys) == before
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as reader:
        reader.exec_driver_sql("SET TRANSACTION READ ONLY")
        reader.exec_driver_sql("SET LOCAL TIME ZONE 'UTC'")
        v6._tenant(reader, keys)
        state, version, root, sealed_at = reader.execute(native._HEAD, keys).one()
        assert (state, version) == ("CUT_SEALED", 1)
        assert tuple(cut["arm_code"] for cut in before) == _ARMS
        stored = [loads(raw) for raw in reader.execute(shared._STORED, keys).scalars()]
        assert len(stored) == 3
        for row, cut in zip(stored, before, strict=True):
            assert row.pop("ledger_cut_sha256") == cut["ledger_cut_sha256"]
            assert cut["ledger_cut_sha256"] == codec._domain_hash("DAYU_OUTCOME_ARM_LEDGER_CUT_V1", codec._canonical(row))
            assert cut["cut_observed_at"] == sealed_at
        assert root == codec._domain_hash("DAYU_OUTCOME_ORDERED_LEDGER_CUTS_V1", codec._canonical([
            [str(row["arm_code"]), str(row["ledger_cut_sha256"])] for row in before
        ]))
        _assert_mixed_metrics(reader, keys, before, a2_bought=a2_bought, cancelled_side=cancelled_side, actual_v9=actual_v9)
        terminal = [dict(row) for row in reader.execute(shared._TERMINAL_RECEIPTS, keys).mappings()]
        assert terminal == committed
        assert len(terminal) == 6 and len({row["observation_receipt_id"] for row in terminal}) == 6
        stage_root, count, checkpoint_ids = reader.execute(shared._STAGE_EVIDENCE, keys).one()
        assert (stage_root, count) == (root, 6)
        assert set(checkpoint_ids) == {row["checkpoint_id"] for row in terminal}
        no_effect_observations = [row for row in terminal if row["observed_checkpoint_state"] == "NO_EFFECT_CLOSED"]
        expected_arms = (["A1", "A2"] if cancelled_side is not None else []) + ([] if a2_bought or cancelled_side == "BUY" else ["A2"])
        assert sorted(row["arm_code"] for row in no_effect_observations) == sorted(expected_arms)
        cuts_by_arm = {cut["arm_code"]: cut for cut in before}
        cancelled_arms = set()
        for receipt in no_effect_observations:
            cut = cuts_by_arm[receipt["arm_code"]]
            if cancelled_side is not None and _assert_cancelled_observation(reader, receipt, cut, cancelled_side=cancelled_side):
                cancelled_arms.add(receipt["arm_code"])
            else:
                _assert_cap_observation(reader, receipt, cut, expected_head=2 if cancelled_side == "SELL" else 4)
            _assert_no_effect_receipt(receipt, cut)
        assert cancelled_arms == ({"A1", "A2"} if cancelled_side is not None else set())
        for receipt in terminal:
            assert receipt["created_at"] == receipt["observed_at"] == sealed_at
            if receipt in no_effect_observations:
                continue
            source = reader.execute(shared._TERMINAL_SOURCE, receipt).mappings().one()
            assert source["checkpoint_sha256"] == receipt["observed_checkpoint_sha256"]
            assert source["effect_kind"] in ("FILL", "SETTLEMENT")
    return keys, approval
