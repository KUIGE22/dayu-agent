"""发布同批原生模拟结果，并用应用入口验证人工确认。"""

from hashlib import sha256
from json import loads
from typing import Literal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_human_brief_bounded_pause as bounded
from tests.integration.investment import test_b0_human_brief_eligible_pause as publication
from tests.integration.investment import test_b0_human_brief_external_gate as gate
from tests.integration.investment import test_b0_human_brief_input_seal as inputs
from tests.integration.investment import test_b0_human_brief_pause_trace as trace
from tests.integration.investment import test_b0_human_brief_threshold_pause as threshold
from tests.integration.investment import test_b0_human_review_same_cut as human
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_p09_brief_recovery_metrics as metrics
from tests.integration.investment import test_b0_p09_human_brief_publication as incident
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.held_buy_veto_o42_fixture import approve_held_buy_veto_ledger_gate_fixture
from tests.integration.investment.mixed_brief_inputs_fixture import install_mixed_brief_inputs
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.synthetic_brief_session_fixture import verify_synthetic_session_ack
from tests.integration.investment.test_b0_brief_precedence_evidence import (
    assert_same_cut_precedence,
    install_precedence_evidence,
    install_precedence_thresholds,
)
from tests.integration.investment.test_b0_brief_precedence_publication import install_precedence_publication

LEDGER_GATE = gate._GATE
_SQL = incident._SOURCE.with_name("p09-mixed-billing-brief.sql")
_PIN = "867eb58cb834e15b9fd3fbed1aa95cf9527ae48b42001e773abd0f6e8641c4a4"
_ENTRY = "persist_p09_settled_billing_pause_v7"
_REVIEW_TABLE = "staged_p09_settled_billing_registry_reviews_v7"
_REVIEW = text(f"""
    INSERT INTO dayu_platform.{_REVIEW_TABLE} (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,profile_version,policy_bytes_sha256,
        registry_sha256,gate_review_id,review_id,review_sha256)
    VALUES (:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,7,:policy_bytes_sha256,
        :registry_sha256,:gate_review_id,:review_id,:review_sha256)
""")
_PUBLISH = text(f"""
    SELECT b.* FROM dayu_platform.{_ENTRY}(
        :tenant_id,:brief_input_id,CAST(:brief_input_version AS bigint),CAST(:brief_input_sha256 AS char(64))) b
""")
_ORPHAN = text("""
    INSERT INTO dayu_platform.human_decision_brief_precedence_traces
    SELECT (x.trace).* FROM dayu_platform.human_decision_brief_inputs b
    CROSS JOIN LATERAL dayu_platform._build_p09_settled_billing_pause_v7(b,clock_timestamp()) x
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version)
        =(:tenant_id,:brief_input_id,:brief_input_version)
""")
_TRACE = text("""
    SELECT t.precedence_ordinal,t.condition_code,t.matched,t.input_item_ordinal,t.input_item_sha256,t.trace_sha256,
           t.incident_id,t.incident_commit_ordinal,t.observed_value_bytes
    FROM dayu_platform.human_decision_brief_precedence_traces t
    WHERE (t.tenant_id,t.brief_input_id,t.brief_input_version,t.brief_input_sha256)
        =(:tenant_id,:brief_input_id,:brief_input_version,:brief_input_sha256)
""")


def install_mixed_billing_brief(conn: Connection) -> None:
    """装配原生封存、发布守卫和应用读写入口，固定来源失配时抛异常。"""
    install_mixed_brief_inputs(conn)
    for source, pin in (
        (gate._SOURCE, gate._PIN),
        (trace._PATH / "human-brief-pause-trace.sql", trace._PIN),
        (bounded._SOURCE, bounded._PIN),
    ):
        conn.exec_driver_sql(codec._pinned(source, pin).decode(), execution_options=archive._NO_PARAMETERS)
    bounded._install_eligible_successor(conn)
    threshold._install(conn)
    human._install_review(conn)
    for source, pin in (
        (incident._SOURCE, incident._PIN),
        (bounded._ACK_SOURCE, bounded._ACK_PIN),
        (publication._READ_SOURCE, publication._READ_PIN),
        (_SQL, _PIN),
    ):
        conn.exec_driver_sql(codec._pinned(source, pin).decode(), execution_options=archive._NO_PARAMETERS)
    install_precedence_thresholds(conn)
    install_precedence_evidence(conn)
    install_precedence_publication(conn)


def approve_mixed_billing_brief(admin: Engine, keys: Row, monkeypatch: pytest.MonkeyPatch) -> Row:
    """两种独立登录在 Q53 创建前分别批准原账本门槛和发布范围。"""
    ledger_gate = approve_held_buy_veto_ledger_gate_fixture(admin, keys)
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        manifest: JsonValue = conn.exec_driver_sql(
            "SELECT dayu_platform._p09_settled_billing_registry_manifest_v7()",
        ).scalar_one()
    assert isinstance(manifest, dict) and manifest["global_registry_ready"] is False
    approval = {
        **ledger_gate, "gate_review_id": ledger_gate["review_id"], "review_id": uuid4(),
        "registry_sha256": codec._domain_hash("DAYU_P09_SETTLED_BILLING_REGISTRY_V7", codec._canonical(manifest)),
        "review_sha256": sha256(b"synthetic settled mixed strict billing review").hexdigest(),
    }
    with gate._reviewer(admin) as reviewer:
        v6._assert_rejected(reviewer, _REVIEW, approval, "42501", f"permission denied for table {_REVIEW_TABLE}")
    with monkeypatch.context() as patch:
        patch.setattr(gate, "_ROLE", incident._REVIEWER)
        with gate._reviewer(admin) as reviewer:
            v6._assert_rejected(reviewer, _REVIEW, {**approval, "registry_sha256": "f" * 64},
                                "23514", "P09_SETTLED_BILLING_REVIEW_INVALID")
            with reviewer.begin() as conn:
                v6._tenant(conn, approval)
                assert conn.execute(_REVIEW, approval).rowcount == 1
    return approval


def publish_and_acknowledge_mixed_billing_brief(
    admin: Engine, app: Engine, brief_input: Row, approval: Row, monkeypatch: pytest.MonkeyPatch, *,
    fallback_side: Literal["BUY", "SELL"] | None, cancelled_side: Literal["BUY", "SELL"] | None = None,
    rejected_buy: bool = False,
) -> None:
    """验证 Q69/Q60 来源与原子发布，再经应用完成丢失确认后的持久重放。"""
    assert isinstance(tenant := brief_input["tenant_id"], UUID)
    scope = {**brief_input, "tenant": tenant}
    v6._assert_rejected(app, _PUBLISH, scope, "42501", f"permission denied for function {_ENTRY}")
    with pytest.raises(DBAPIError) as orphan, admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, scope)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert conn.execute(_ORPHAN, scope).rowcount == 1
    o44._assert_rejection(orphan.value, "23514", "BOUNDED_BRIEF_PAIR_INVALID")
    with admin.begin() as conn:
        v6._tenant(conn, scope)
        assert conn.execute(trace._NO_WRITES).one() == (0, 0)
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        v6._assert_rejected(rr, _PUBLISH, {**scope, "brief_input_sha256": "f" * 64},
                            "23514", "BOUNDED_BRIEF_PAIR_INVALID")
        written = publication._commit_replay(rr, _PUBLISH, scope, monkeypatch)

    assert (written["algorithm_version"], written["verdict"], written["review_status"]) == (
        7, "PAUSE_AND_INVESTIGATE", "REVIEW_REQUIRED",
    )
    assert tuple(written[key] for key in ("executable", "live_activation_allowed", "writes_broker")) == (False, False, False)
    assert isinstance(raw := written["brief_bytes"], bytes)
    document: JsonValue = loads(raw)
    assert isinstance(document, dict) and codec._canonical(document) == raw
    assert document["global_registry_ready"] is False and document["registry_sha256"] == approval["registry_sha256"]
    assert document["scope"] == "P09_SETTLED_BILLING_PAUSE_V7"
    assert isinstance(primary := document["primary_billing_pause"], dict)
    assert primary["predicate"] == "BILLING_ACTUAL_ALWAYS" and primary["billing_limitation_mode"] == "REQUIRE_ACTUAL_ALWAYS"
    assert isinstance(evidence := document["eligible_evidence"], dict) and isinstance(bills := evidence["billing"], list)
    assert isinstance(outcomes := evidence["outcomes"], dict)
    assert isinstance(units := outcomes["unit_outcomes"], list)
    fallback_units = [row for row in units if isinstance(row, dict) and row["itt_state"] == "FALLBACK"]
    returns = {"BUY": (220 - 200) * 1_000_000 // 200, "SELL": -((207 * 1_000_000) // (10 * 137))}
    assert sorted((str(row["arm_code"]), str(row["realized_metric_ppm"])) for row in fallback_units) == (
        [(arm, str(returns[fallback_side])) for arm in ("A1", "A2")] if fallback_side else []
    )
    cancellations = [row for row in units if isinstance(row, dict) and row["itt_state"] == "CANCELLED"]
    assert len(cancellations) == (2 if cancelled_side is not None else 0)
    assert {(row["arm_code"], row["realized_metric_ppm"]) for row in cancellations} == (
        {("A1", 0), ("A2", 0)} if cancelled_side is not None else set()
    )
    assert isinstance(cost := evidence["cost_set"], dict)
    assert (cost["entry_count"], cost["total_effective_minor"]) == (2, 100 if cancelled_side is not None else 200)
    assert len(bills) == (1 if cancelled_side is not None else 2) and primary["retained_bill"] == bills[0]
    billing_status = "PENDING" if rejected_buy or cancelled_side is not None else "UNAVAILABLE"
    assert all(isinstance(bill, dict) and (bill["effective_basis"], bill["billing_status"]) == ("MAX", billing_status)
               for bill in bills)
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, scope)
        assert conn.execute(trace._NO_WRITES).one() == (1, 1)
        first, *_ = [row for row in conn.execute(inputs._READ, scope).mappings() if row["source_kind"] == "BILLING_STATUS"]
        assert primary["source"] == {key: first[key] for key in (
            "input_item_ordinal", "source_kind", "input_item_sha256", "source_sha256",
        )}
        line = conn.execute(_TRACE, scope).one()
        assert tuple(line[:8]) == (
            0, "PAUSE_SAFETY_OR_INTEGRITY", True, first["input_item_ordinal"], first["input_item_sha256"],
            written["matched_trace_sha256"], None, None,
        )
        assert loads(line.observed_value_bytes)["primary_source"] == primary["source"]
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        recovery = metrics._read(conn, scope)
        assert document["p09_recovery_evidence_sha256"] == recovery["evidence_sha256"]
        assert codec._canonical(document["p09_recovery_evidence"]) == recovery["evidence_bytes"]
    with admin.begin() as conn:
        v6._tenant(conn, scope)
        actor, _ = human._review_actor(conn, tenant)
    threshold._verify_application_adapter(admin, app, written, actor, monkeypatch)
    assert_same_cut_precedence(
        admin, app, scope, written, billing_sources=(("MAX", billing_status),) * (1 if cancelled_side is not None else 2),
    )
    verify_synthetic_session_ack(admin, app, written, actor, monkeypatch)
