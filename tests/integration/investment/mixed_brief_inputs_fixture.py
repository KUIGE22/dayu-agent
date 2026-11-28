"""从已评估的混合结果封存原 O42 V2 简报输入。"""

from collections import Counter
from datetime import datetime, timedelta
from json import loads
from pathlib import Path
from typing import Literal

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_human_brief_assessment_claim_items as claims
from tests.integration.investment import test_b0_human_brief_incident_genesis as incident
from tests.integration.investment import test_b0_human_brief_input_seal as legacy
from tests.integration.investment import test_b0_human_brief_outcome_items as outcomes
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_p09_brief_input_seal as p09
from tests.integration.investment import test_b0_p09_brief_recovery_metrics as metrics
from tests.integration.investment import test_b0_p09_history_capacity as capacity
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.held_buy_veto_o42_fixture import _BRIEF, _EVENT, _observe_brief
from tests.integration.investment.o28_research_parent import Row

_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/mixed-brief-continuations.sql"
_PIN = "8f49bf4f015519058ad5f74cf9a881d620659c70c909e659c7f06577ec61812b"
_ACK = "synthetic mixed O42 COMMIT acknowledgement loss"
_KNOWLEDGE_COUNTS = text("""
    SELECT count(*),count(*) FILTER (WHERE event_kind='SETTLED')
    FROM dayu_platform.shadow_settlement_obligation_events
    WHERE (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
""")
_UNIT_OUTCOMES = text("""
    SELECT unit_id,arm_id,arm_code,outcome_sha256 FROM dayu_platform.unit_outcomes
    WHERE (tenant_id,outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
""")
_PORTFOLIO_OUTCOMES = text("""
    SELECT arm_id,arm_code,portfolio_id,outcome_sha256 FROM dayu_platform.portfolio_outcomes
    WHERE (tenant_id,outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
""")
_PAIR_DELTAS = text("""
    SELECT unit_id,left_arm_code,right_arm_code,comparison_state,comparison_sha256 FROM dayu_platform.pair_deltas
    WHERE (tenant_id,outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
""")
_CALIBRATION = text("""
    SELECT metric_sha256 FROM dayu_platform.assessment_calibration_metrics
    WHERE (tenant_id,outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
""")
_BILLING_SOURCES = text("""
    SELECT r.invocation_id,r.invocation_version,r.intent_sha256,r.cost_resolution_id,r.cost_resolution_version,
           r.cost_resolution_sha256,r.effective_cost_basis,r.billing_status,r.effective_charge_minor,r.adjustment_minor,
           b.bill_match_generation,b.match_id,b.match_version,b.match_sha256,b.source_kind,b.bill_line_sha256
    FROM dayu_platform.model_cost_set_entries x
    JOIN dayu_platform.model_invocation_cost_resolutions r USING
        (tenant_id,invocation_id,invocation_version,intent_sha256,cost_resolution_id,
         cost_resolution_version,cost_resolution_sha256,cost_knowledge_commit_ordinal,
         cost_knowledge_manifest_root_sha256,cost_knowledge_commit_sha256)
    JOIN dayu_platform.provider_bill_matches b
      ON (b.tenant_id,b.invocation_id,b.invocation_version,b.intent_sha256,b.bill_match_generation,
          b.match_id,b.match_version,b.match_sha256,b.billing_status)
       = (r.tenant_id,r.invocation_id,r.invocation_version,r.intent_sha256,r.billing_source_generation,
          r.billing_source_id,r.billing_source_version,r.billing_source_sha256,r.billing_status)
    WHERE (x.tenant_id,x.cost_set_id,x.cost_set_version,x.cost_set_sha256)
        =(:tenant_id,:cost_set_id,:cost_set_version,:cost_set_sha256)
""")
_PHYSICAL_ROWS = text("""
    SELECT b.xmin::text||'/'||b.ctid::text
    FROM dayu_platform.human_decision_brief_inputs b
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version)=(:tenant_id,:brief_input_id,:brief_input_version)
    UNION ALL
    SELECT i.xmin::text||'/'||i.ctid::text
    FROM dayu_platform.human_decision_brief_input_items i
    WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version)=(:tenant_id,:brief_input_id,:brief_input_version)
    ORDER BY 1
""")


def install_mixed_brief_inputs(conn: Connection) -> None:
    """装配原 Q68/Q72 和同批验证器，来源字节失配时抛异常。"""
    conn.exec_driver_sql(codec._pinned(outcomes._SQL, outcomes._PIN).decode(), execution_options=archive._NO_PARAMETERS)
    legacy.install_human_brief_input_seal_fixture(conn)
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)
    p09.install_p09_brief_input_fixture(conn)
    metrics.install_p09_brief_recovery_metrics_fixture(conn)


def _prepare_knowledge(admin: Engine, keys: Row, *, settled_arms: tuple[str, ...]) -> None:
    """以原知识头和独立 P09 容量审批准备封存。"""
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        incident.seed_brief_incident_genesis_fixture(conn, keys)
        knowledge = list(conn.execute(_EVENT, keys).mappings())
        assert {event["arm_code"] for event in knowledge} == set(settled_arms)
        assert len(knowledge) == len(settled_arms) and all(event["authenticated"] is True for event in knowledge)
        event_count, terminal_count = conn.execute(_KNOWLEDGE_COUNTS, keys).one()
        assert (event_count, terminal_count) == (4 * len(settled_arms), len(settled_arms))
    capacity.approve_p09_capacity_fixture(admin, keys, limits=(event_count + 1, event_count, terminal_count, 0))


def _verify_sources(
    admin: Engine, sealed: Row, retained: Row, *, settled_count: int, cancelled_side: Literal["BUY", "SELL"] | None, rejected_buy: bool,
    actual_v9: bool = False,
) -> tuple[str, ...]:
    """独立核对 Q72 原生人口和封存摘要，返回 Q68/Q72 的物理版本供重放比较。"""
    scopes = (
        "tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "outcome_snapshot_id",
        "outcome_snapshot_version", "outcome_snapshot_sha256", "cost_set_id", "cost_set_version", "cost_set_sha256",
        "cost_cutoff_at", "evaluation_version", "horizon_id",
    )
    assert all(retained[field] == sealed[field] for field in scopes)
    assert (retained["state"], retained["row_version"], retained["brief_input_version"]) == ("SEALED", 1, 2)
    assert (retained["knowledge_commit_ordinal"], retained["open_continuation_item_count"],
            retained["continuation_incident_item_count"], retained["safety_incident_item_count"]) == (4 * settled_count, 0, 0, 0)
    at, sealed_at = retained["settlement_observation_cutoff_at"], sealed["sealed_at"]
    assert isinstance(at, datetime) and isinstance(sealed_at, datetime) and at >= sealed_at
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, {**retained, "tenant": retained["tenant_id"]})
        assert dict(conn.execute(_BRIEF, retained).mappings().one()) == retained
        items = [dict(row) for row in conn.execute(legacy._READ, retained).mappings()]
        assert [row["input_item_ordinal"] for row in items] == list(range(len(items)))
        assert all(row["brief_input_sha256"] == retained["brief_input_sha256"] for row in items)
        assert len(items) == retained["expected_item_count"] == len({row["input_item_sha256"] for row in items})
        claim_keys = ("assessment_id", "assessment_version", "assessment_sha256", "claim_id", "claim_sha256")
        claims_at_cut = {tuple(row[key] for key in claim_keys) for row in conn.execute(claims._CLAIMS, retained).mappings()}
        assert {tuple(item[f"ac_{key}"] for key in claim_keys) for item in items
                if item["source_kind"] == "ASSESSMENT_CLAIM"} == claims_at_cut
        bill_count = 1 if cancelled_side is not None else 2
        assert Counter(row["source_kind"] for row in items) == Counter({
            "PORTFOLIO_OUTCOME": 3, "UNIT_OUTCOME": 9, "PAIR_COMPARISON": 9, "CALIBRATION": 16,
            "COST_SET": 1, "POLICY_SNAPSHOT": 1, "ASSESSMENT_CLAIM": len(claims_at_cut), "BILLING_STATUS": bill_count,
        })
        assert {(row["po_arm_id"], row["po_arm_code"], row["po_portfolio_id"], row["po_outcome_sha256"]) for row in items
                if row["source_kind"] == "PORTFOLIO_OUTCOME"} == set(conn.execute(_PORTFOLIO_OUTCOMES, retained).tuples())
        assert {(row["uo_unit_id"], row["uo_arm_id"], row["uo_arm_code"], row["uo_outcome_sha256"]) for row in items
                if row["source_kind"] == "UNIT_OUTCOME"} == set(conn.execute(_UNIT_OUTCOMES, retained).tuples())
        assert {
            (row["pd_unit_id"], row["pd_left_arm_code"], row["pd_right_arm_code"],
             row["pd_comparison_state"], row["pd_comparison_sha256"])
            for row in items if row["source_kind"] == "PAIR_COMPARISON"
        } == set(conn.execute(_PAIR_DELTAS, retained).tuples())
        assert {row["cal_metric_sha256"] for row in items if row["source_kind"] == "CALIBRATION"} == set(
            conn.execute(_CALIBRATION, retained).scalars(),
        )
        bills = [dict(row) for row in conn.execute(_BILLING_SOURCES, retained).mappings()]
        billing_status, billing_source = ("PENDING", "PENDING_RECEIPT") if rejected_buy or cancelled_side is not None else ("UNAVAILABLE", "NO_BILL_CAPABILITY")
        expected_bill = ("ACTUAL", "MATCHED", 3, 2, "BILL_LINE") if actual_v9 else (
            "MAX", billing_status, 100, 1, billing_source,
        )
        assert len(bills) == bill_count and all(
            (bill["effective_cost_basis"], bill["billing_status"], bill["effective_charge_minor"],
             bill["bill_match_generation"], bill["source_kind"]) == expected_bill
            for bill in bills
        )
        if actual_v9:
            assert all((bill["cost_resolution_version"], bill["adjustment_minor"]) == (2, -1)
                       and bill["bill_line_sha256"] for bill in bills)
        bill_keys = ("invocation_id", "cost_resolution_sha256", "match_sha256", "billing_status", "effective_cost_basis")
        assert {tuple(row[f"bs_{key}"] for key in bill_keys) for row in items if row["source_kind"] == "BILLING_STATUS"} == {
            tuple(bill[key] for key in bill_keys) for bill in bills
        }
        p09._verify_staged_hashes(conn, retained)
        physical: tuple[str, ...] = tuple(conn.execute(_PHYSICAL_ROWS, retained).scalars())
        assert len(physical) == len(items) + 1
        return physical


def _verify_recovery(admin: Engine, app: Engine, input_row: Row, *, settled_count: int) -> None:
    """用原 P09 私有入口计算恢复指标，并独立从同截点 O15 事件验证。"""
    scope = {**input_row, "tenant": input_row["tenant_id"]}
    name = "_read_brief_p09_recovery_metrics_v1"
    v6._assert_rejected(app, metrics._READ, scope, "42501", f"permission denied for function {name}")
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, scope)
        terminal = {str(event["obligation_id"]): dict(event) for event in conn.execute(_EVENT, scope).mappings()}
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        result = metrics._read(conn, scope)
    wire = result["evidence_bytes"]
    assert isinstance(wire, bytes)
    payload: JsonValue = loads(wire)
    assert isinstance(payload, dict) and codec._canonical(payload) == wire
    assert result["evidence_sha256"] == codec._domain_hash("DAYU_STAGED_BRIEF_P09_RECOVERY_METRICS_V1", wire)
    assert isinstance(policy := payload["policy"], dict) and isinstance(limits := policy["limits"], dict)
    assert type(slo := limits["recovery_slo_us"]) is int
    assert isinstance(observed_at := input_row["settlement_observation_cutoff_at"], datetime)
    assert isinstance(members := payload["members"], list)
    assert len(terminal) == len(members) == payload["complete_obligation_count"] == settled_count
    member_events = set()
    successful = 0
    microsecond = timedelta(microseconds=1)
    for member in members:
        assert isinstance(member, dict) and isinstance(obligation := member["obligation_id"], str)
        event = terminal[obligation]
        assert (member["event_count"], member["first_terminal_state"], member["latest_state"]) == (4, "SETTLED", "SETTLED")
        assert member["first_terminal_event_sha256"] == member["latest_event_sha256"] == event["event_sha256"]
        due, deadline, settled_at = (event[key] for key in ("original_available_at", "deadline_at", "business_effective_at"))
        assert isinstance(due, datetime) and isinstance(deadline, datetime) and isinstance(settled_at, datetime)
        in_slo = due <= settled_at < deadline and settled_at - due <= timedelta(microseconds=slo)
        successful += in_slo
        assert isinstance(member_metrics := member["metrics"], dict)
        assert member_metrics == {
            "in_epoch": True, "matured": True, "is_open": False, "overdue": False, "successful": in_slo,
            "age_us": (observed_at - due) // microsecond,
            "first_terminal_age_us": (settled_at - due) // microsecond,
        }
        member_events.add(obligation)
    assert member_events == set(terminal)
    assert (result["expected_count"], result["matured_count"], result["successful_count"], result["success_rate_ppm"],
            result["open_continuation_overdue"]) == (settled_count, settled_count, successful, successful * 1_000_000 // settled_count, False)


def seal_mixed_brief_inputs(
    admin: Engine, app: Engine, keys: Row, sealed: Row, monkeypatch: pytest.MonkeyPatch, *,
    a2_bought: bool, cancelled_side: Literal["BUY", "SELL"] | None = None, rejected_buy: bool = False,
    actual_v9: bool = False,
) -> Row:
    """以原 SYSTEM O42 生成同批 Q68/Q72，验证真实提交确认丢失及精确重放。"""
    settled_arms = ("Q0",) if cancelled_side == "BUY" else ("Q0", "A1", "A2") if a2_bought else ("Q0", "A1")
    settled_count = len(settled_arms)
    _prepare_knowledge(admin, keys, settled_arms=settled_arms)
    v6._assert_rejected(app, p09._SEAL, keys, "42501", f"permission denied for function {p09._ENTRY}")
    written: Row = {}
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        commit = rr.dialect.do_commit
        with rr.connect() as writer:
            backend = writer.connection.driver_connection

            def lose_ack(connection: PoolProxiedConnection) -> None:
                """目标连接实际提交后丢弃确认。"""
                commit(connection)
                if connection.driver_connection is backend:
                    raise OSError(_ACK)

            with monkeypatch.context() as patch:
                patch.setattr(rr.dialect, "do_commit", lose_ack)
                with pytest.raises(OSError, match=_ACK), writer.begin():
                    v6._tenant(writer, keys)
                    writer_pid = writer.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
                    assert isinstance(writer_pid, int)
                    written.update(writer.execute(p09._SEAL, keys).mappings().one())
                    assert _observe_brief(admin, keys, writer_pid) == []
            writer.invalidate()
        assert written
        physical = _verify_sources(admin, sealed, written, settled_count=settled_count, cancelled_side=cancelled_side, rejected_buy=rejected_buy, actual_v9=actual_v9)
        with rr.begin() as replay:
            v6._tenant(replay, keys)
            assert replay.connection.driver_connection is not backend
            assert dict(replay.execute(p09._SEAL, keys).mappings().one()) == written
    assert _verify_sources(admin, sealed, written, settled_count=settled_count, cancelled_side=cancelled_side, rejected_buy=rejected_buy, actual_v9=actual_v9) == physical
    _verify_recovery(admin, app, written, settled_count=settled_count)
    return written
