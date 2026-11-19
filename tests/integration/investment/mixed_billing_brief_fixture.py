"""发布同批原生模拟结果，并用应用入口验证人工确认。"""

from base64 import b64decode
from datetime import datetime
from hashlib import sha256
from json import loads
from typing import Literal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.human_decision_precedence import BriefPrecedenceFacts, evaluate_brief_precedence
from dayu.investment.storage.postgres_published_briefs import BriefDecisionAction
from tests.integration.investment import test_b0_brief_precedence_publication as v9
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
from tests.integration.investment.held_buy_veto_o42_fixture import (
    _SCOPE,
    approve_held_buy_veto_ledger_gate_fixture,
)
from tests.integration.investment.mixed_brief_inputs_fixture import _BILLING_SOURCES, install_mixed_brief_inputs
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


_EVALUATION_SCOPE = ("tenant_id", "experiment_id", "experiment_version", "experiment_config_sha256", "evaluation_version")
_OUTCOME_KEY = ("outcome_snapshot_id", "outcome_snapshot_version", "outcome_snapshot_sha256")
_BRIEF_INPUT_KEY = ("brief_input_id", "brief_input_version", "brief_input_sha256")
_BRIEF_KEY = ("brief_id", "brief_version", "brief_sha256")
_Q68_SCOPE = (*_SCOPE, *_BRIEF_INPUT_KEY)
_Q69_SCOPE = (*_Q68_SCOPE, *_BRIEF_KEY)
_PUBLISHED_ACKS = text(f"""
    SELECT a.operation_id,a.actor_id,x.token_id,sa.session_id,p.claim_sha256,
           proof.approval_id,proof.issuer_id,proof.issuer_login_oid::bigint,
           revoked.revoked_at,decision.action_code AS decision
    FROM dayu_platform.common_outcome_snapshots AS snapshot
    JOIN dayu_platform.human_decision_brief_inputs AS input USING ({",".join(_SCOPE)})
    JOIN dayu_platform.human_decision_briefs AS brief USING ({",".join(_Q68_SCOPE)})
    JOIN dayu_shadow_execution.published_brief_acknowledgements_v1 AS a USING ({",".join(_Q69_SCOPE)})
    JOIN dayu_shadow_execution.human_review_actions AS x USING ({",".join(_Q68_SCOPE)},actor_id,operation_id)
    LEFT JOIN dayu_shadow_execution.synthetic_brief_session_acks_v1 AS sa USING (tenant_id,actor_id,operation_id)
    LEFT JOIN dayu_shadow_execution.synthetic_brief_sessions_v1 AS p
        ON (p.tenant_id,p.session_id,p.actor_id,p.operation_id)=(sa.tenant_id,sa.session_id,sa.actor_id,sa.operation_id)
       AND (p.brief_id,p.brief_version,p.brief_sha256)=(a.brief_id,a.brief_version,a.brief_sha256)
    LEFT JOIN dayu_shadow_execution.synthetic_brief_subjects_v1 AS proof
        ON (proof.tenant_id,proof.approval_id,proof.actor_id)=(p.tenant_id,p.approval_id,p.actor_id)
    LEFT JOIN dayu_shadow_execution.synthetic_brief_session_revocations_v1 AS revoked
        ON (revoked.tenant_id,revoked.session_id)=(p.tenant_id,p.session_id)
    LEFT JOIN dayu_shadow_execution.synthetic_brief_decisions_v1 AS decision
        ON (decision.tenant_id,decision.session_id,decision.actor_id,decision.operation_id)
         =(p.tenant_id,p.session_id,p.actor_id,p.operation_id)
    WHERE {" AND ".join(f"a.{key}=:{key}" for key in _Q69_SCOPE)}
""")
_V9_FACTS = text("""
    SELECT facts,precedence_prefix,witnesses FROM dayu_platform._read_p09_brief_precedence_evidence_v2(
        :tenant_id,:brief_input_id,CAST(:brief_input_version AS bigint),CAST(:brief_input_sha256 AS char(64)))
""")


def approve_mixed_v9_brief(admin: Engine, app: Engine, keys: Row, monkeypatch: pytest.MonkeyPatch) -> Row:
    """用原账本批准与独立 V9 登记审核员批准同一已封存策略。"""
    ledger = approve_held_buy_veto_ledger_gate_fixture(admin, keys)
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        manifest: JsonValue = conn.exec_driver_sql(
            "SELECT dayu_platform._p09_precedence_registry_manifest_v9()",
        ).scalar_one()
    assert isinstance(manifest, dict) and manifest["global_registry_ready"] is False
    approval = {
        **ledger, "gate_review_id": ledger["review_id"], "review_id": uuid4(),
        "registry_sha256": codec._domain_hash("DAYU_P09_PRECEDENCE_REGISTRY_V9", codec._canonical(manifest)),
        "review_sha256": sha256(b"synthetic mixed actual precedence review").hexdigest(),
    }
    v6._assert_rejected(app, v9._APPROVE, approval, "42501",
                        "permission denied for table staged_p09_precedence_registry_reviews_v9")
    with monkeypatch.context() as patch:
        patch.setattr(gate, "_ROLE", incident._REVIEWER)
        with gate._reviewer(admin) as reviewer:
            v6._assert_rejected(reviewer, v9._APPROVE, {**approval, "registry_sha256": "f" * 64},
                                "23514", "P09_PRECEDENCE_REVIEW_INVALID")
            with reviewer.begin() as conn:
                v6._tenant(conn, approval)
                assert conn.execute(v9._APPROVE, approval).rowcount == 1
    return approval


def _assert_mixed_v9_trace_manifest(
    conn: Connection, scope: Row, written: Row, body: dict[str, JsonValue], prefix: list[JsonValue],
) -> None:
    """按完整 Q68 键逐条核对 Q69 的前缀、追踪摘要清单及末条匹配。"""
    where = " AND ".join(f"{key}=:{key}" for key in _Q68_SCOPE)
    traces = conn.execute(text(f"""
        SELECT precedence_ordinal,condition_code,matched,trace_sha256
        FROM dayu_platform.human_decision_brief_precedence_traces
        WHERE {where}
        ORDER BY precedence_ordinal
    """), scope).all()
    assert all(isinstance(step, dict) for step in prefix)
    assert [tuple(row[:3]) for row in traces] == [
        (step["precedence_ordinal"], step["condition_code"], step["matched"])
        for step in prefix if isinstance(step, dict)
    ]
    assert traces and body["precedence_trace_manifest"] == [[row.precedence_ordinal, row.trace_sha256] for row in traces]
    assert [row.matched for row in traces] == [False] * (len(traces) - 1) + [True]
    last = traces[-1]
    assert last.precedence_ordinal == written["matched_precedence_ordinal"]
    assert last.trace_sha256 == body["matched_trace_sha256"] == written["matched_trace_sha256"]


def _assert_mixed_v9_cost_source(conn: Connection, scope: Row, rule: dict[str, JsonValue]) -> int:
    """按完整 Q53/Q68 键独立复算 COST_SET 项并核对 V9 引用。"""
    cost_key = ",".join(key for key in _SCOPE if key not in _OUTCOME_KEY)
    item_key = " AND ".join(f"i.{key}=:{key}" for key in _Q68_SCOPE)
    source = conn.execute(text(f"""
        SELECT s.evaluation_policy_sha256,c.entry_manifest_root_sha256,c.total_effective_cost_minor,
               i.source_kind,i.source_sha256,i.input_item_ordinal,i.input_item_sha256
        FROM dayu_platform.common_outcome_snapshots s
        JOIN dayu_platform.model_cost_sets c USING ({cost_key})
        JOIN dayu_platform.human_decision_brief_input_items i USING ({",".join(_SCOPE)})
        WHERE {item_key} AND i.source_kind='COST_SET'
          AND s.snapshot_state='SEALED' AND s.row_version=2
          AND c.state='SEALED' AND isfinite(c.sealed_at) AND c.sealed_at<=s.cut_sealed_at
    """), scope).mappings().one()
    assert isinstance(cutoff := scope["cost_cutoff_at"], datetime)
    assert cutoff.tzinfo is not None
    # 冻结的 human-brief-outcome-items.sql 以 Q53 边界、Q70 摘要和分录清单为原像。
    preimage: list[JsonValue] = [
        *(codec._wire_value(scope[key]) for key in _SCOPE),
        source["evaluation_policy_sha256"], "COST_SET", codec._wire_value(scope["cost_set_sha256"]),
        source["entry_manifest_root_sha256"], {},
    ]
    digest = codec._domain_hash("DAYU_STAGED_OUTCOME_BRIEF_SOURCE_V1", codec._canonical(preimage))
    assert source["source_sha256"] == digest
    assert tuple(rule[key] for key in ("source_kind", "source_sha256", "input_item_ordinal", "input_item_sha256")) == (
        "COST_SET", digest, source["input_item_ordinal"], source["input_item_sha256"],
    )
    total = source["total_effective_cost_minor"]
    assert total == 6 and rule["observed"] == {"kind": "I38_MINOR", "value": str(total)}
    return int(total)


def _assert_mixed_v9_precedence(conn: Connection, scope: Row, written: Row, approval: Row, policy: Row) -> None:
    """从已封存计量和原始恢复读数复算 V9 条件及持久首匹配。"""
    facts, prefix, witnesses = conn.execute(_V9_FACTS, scope).one()
    recovery = metrics._read(conn, scope)
    assert isinstance(raw := written["brief_bytes"], bytes)
    document: JsonValue = loads(raw)
    assert isinstance(document, dict) and codec._canonical(document) == raw
    assert document["scope"] == "P09_NATIVE_PRECEDENCE_V9" and document["registry_sha256"] == approval["registry_sha256"]
    assert document["precedence_prefix"] == prefix and document["precedence_witnesses"] == witnesses
    assert isinstance(witnesses, dict)
    assert witnesses["recovery_evidence_sha256"] == recovery["evidence_sha256"]
    assert witnesses["policy_bytes_sha256"] == approval["policy_bytes_sha256"]
    assert witnesses["brief_input_sha256"] == scope["brief_input_sha256"]
    assert witnesses["billing_limitation_mode"] == "REQUIRE_ACTUAL_ALWAYS"
    assert isinstance(rule_list := witnesses["threshold_rules"], list)
    rule, = rule_list
    assert isinstance(rule, dict) and isinstance(limit := rule["threshold"], dict)
    assert limit == {
        "kind": "I38_MINOR", "value": "1", "comparison": "AT_LEAST",
        "brief_policy_sha256": scope["brief_policy_sha256"], "rule_ordinal": 0, "threshold_code": "ABOVE_MIN_COST",
    }
    total = _assert_mixed_v9_cost_source(conn, scope, rule)
    requirement_met = total >= 1
    assert (rule["rule_ordinal"], rule["threshold_code"], rule["purpose"],
            rule["requirement_met"], rule["pause_required"]) == (
        0, "ABOVE_MIN_COST", "STOP", requirement_met, not requirement_met,
    )
    items = witnesses["items"]
    assert isinstance(items, list) and len(items) == 2
    assert all(isinstance(item, dict) and (item["source_kind"], item["effective_basis"], item["billing_status"])
               == ("BILLING_STATUS", "ACTUAL", "MATCHED") for item in items)
    sample, = conn.execute(text("""
        SELECT materialized_unit_count FROM dayu_platform.common_outcome_snapshots
        WHERE (tenant_id,outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
            =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
    """), scope).one()
    assert sample == witnesses["materialized_unit_count"]
    assert isinstance(policy_raw := policy["policy_bytes"], bytes)
    policy_document: JsonValue = loads(policy_raw)
    assert isinstance(policy_document, dict) and isinstance(envelope := policy_document["brief_policy"], dict)
    assert isinstance(encoded := envelope["canonical_bytes_base64"], str)
    brief_policy: JsonValue = loads(b64decode(encoded, validate=True))
    assert isinstance(brief_policy, dict) and isinstance(minimum := brief_policy["minimum_materialized_unit_count"], int)
    assert type(sample) is int and minimum > 0 and minimum == witnesses["minimum_materialized_unit_count"]
    assert isinstance(overdue := recovery["open_continuation_overdue"], bool)
    assert isinstance(duration := recovery["minimum_epoch_duration_met"], bool)
    assert isinstance(slo := recovery["recovery_slo_met"], bool)
    expected = BriefPrecedenceFacts(not requirement_met, overdue, sample >= minimum, duration, slo, True)
    assert facts == {
        "pause_triggered": expected.pause_triggered, "open_continuation_overdue": expected.open_continuation_overdue,
        "minimum_sample_met": expected.minimum_sample_met, "minimum_epoch_duration_met": expected.minimum_epoch_duration_met,
        "recovery_slo_met": expected.recovery_slo_met, "promotion_thresholds_met": expected.promotion_thresholds_met,
    }
    selection = evaluate_brief_precedence(expected)
    conditions = [(step.precedence_ordinal, step.condition_code.value, step.matched)
                  for step in selection.evaluated_conditions]
    assert isinstance(prefix, list)
    assert [
        (step["precedence_ordinal"], step["condition_code"], step["matched"]) for step in prefix
    ] == conditions
    _assert_mixed_v9_trace_manifest(conn, scope, written, document, prefix)
    assert written["matched_precedence_ordinal"] == conditions[-1][0] and written["verdict"] == selection.verdict.value


def publish_and_acknowledge_mixed_v9_brief(
    admin: Engine, app: Engine, brief_input: Row, approval: Row, monkeypatch: pytest.MonkeyPatch, *, policy: Row,
) -> Row:
    """通过真实 SYSTEM 发布和应用会话确认恢复同一 V9 简报。"""
    assert isinstance(tenant := brief_input["tenant_id"], UUID)
    scope = {**brief_input, "tenant": tenant}
    v6._assert_rejected(app, v9._PUBLISH, scope, "42501", "permission denied for function persist_p09_brief_precedence_v9")
    inserted = False
    with pytest.raises(DBAPIError) as orphan, admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, scope)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert conn.execute(v9._ORPHAN, scope).rowcount == 1
        inserted = True
    assert inserted
    o44._assert_rejection(orphan.value, "23514", "BOUNDED_BRIEF_PAIR_INVALID")
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        v6._assert_rejected(rr, v9._PUBLISH, {**scope, "brief_input_sha256": "f" * 64},
                            "23514", "BOUNDED_BRIEF_PAIR_INVALID")
        with admin.begin() as conn:
            v6._tenant(conn, scope)
            assert conn.execute(trace._NO_WRITES).one() == (0, 0)
        written = publication._commit_replay(rr, v9._PUBLISH, scope, monkeypatch)
    assert (written["algorithm_version"], written["review_status"], written["executable"],
            written["live_activation_allowed"], written["writes_broker"]) == (9, "REVIEW_REQUIRED", False, False, False)
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, scope)
        actor, _ = human._review_actor(conn, tenant)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        _assert_mixed_v9_precedence(conn, scope, written, approval, policy)
    threshold._verify_application_adapter(admin, app, written, actor, monkeypatch)
    verify_synthetic_session_ack(admin, app, written, actor, monkeypatch)
    return written


def assert_mixed_v9_cold_read(conn: Connection, scope: Row, written: Row, paid: tuple[Row, ...], policy: Row) -> None:
    """在独立只读事务核对原 Q53/Q68/Q69、两条实付来源与同键签名。"""
    v6._tenant(conn, scope)
    where = " AND ".join(f"{name}=:{name}" for name in _EVALUATION_SCOPE)
    outcome_tables = (
        ("common_outcome_snapshots", _OUTCOME_KEY),
        ("human_decision_brief_inputs", _BRIEF_INPUT_KEY),
        ("human_decision_briefs", _BRIEF_KEY),
    )
    snapshot, sealed, brief = retained = tuple(
        conn.execute(text(f"SELECT * FROM dayu_platform.{table} WHERE {where}"), scope).mappings().one()
        for table, _ in outcome_tables
    )
    for row, (_, identity) in zip(retained, outcome_tables, strict=True):
        assert all(row[key] == scope[key] for key in _SCOPE)
        assert all(row[key] == written[key] for key in identity)
    assert all(sealed[key] == brief[key] == scope[key] for key in _BRIEF_INPUT_KEY)
    assert (snapshot["snapshot_state"], sealed["state"]) == ("SEALED", "SEALED")
    assert dict(brief) == written
    assert isinstance(raw := brief["brief_bytes"], bytes)
    body: JsonValue = loads(raw)
    assert isinstance(body, dict) and isinstance(prefix := body["precedence_prefix"], list)
    assert isinstance(witnesses := body["precedence_witnesses"], dict)
    assert isinstance(rules := witnesses["threshold_rules"], list)
    cost_rule, = rules
    assert isinstance(cost_rule, dict)
    _assert_mixed_v9_cost_source(conn, scope, cost_rule)
    policy_keys = (
        "policy_snapshot_id", "policy_snapshot_version", "policy_snapshot_sha256",
        "threshold_policy_version", "threshold_policy_sha256", "brief_policy_version", "brief_policy_sha256",
    )
    assert all(snapshot[key] == sealed[key] == policy[key] for key in policy_keys)
    retained_policy = conn.execute(text("""
        SELECT p.* FROM dayu_platform.quant_experiments e
        JOIN dayu_platform.quant_policy_snapshots p
            USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
        WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
            =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
    """), scope).mappings().one()
    assert dict(retained_policy) == policy
    assert isinstance(policy_wire := policy["policy_bytes"], bytes)
    assert retained_policy["policy_bytes"] == policy_wire
    assert witnesses["policy_bytes_sha256"] == sha256(policy_wire).hexdigest()
    document: JsonValue = loads(policy_wire)
    assert isinstance(document, dict) and codec._canonical(document) == policy_wire
    for name in ("threshold_policy", "brief_policy"):
        assert isinstance(envelope := document[name], dict)
        assert isinstance(encoded := envelope["canonical_bytes_base64"], str)
        nested = b64decode(encoded, validate=True)
        assert codec._canonical(loads(nested)) == nested
        raw_sha = sha256(nested).hexdigest()
        assert (envelope["byte_length"], envelope["raw_sha256"]) == (len(nested), raw_sha)
        digest = codec._domain_hash("DAYU_SHADOW_THRESHOLD_POLICY_SEMANTIC_V1", nested) if name == "threshold_policy" else raw_sha
        key = f"{name}_sha256"
        assert document[key] == retained_policy[key] == policy[key] == digest
    assert brief["brief_policy_version"] == sealed["brief_policy_version"]
    assert brief["brief_policy_sha256"] == sealed["brief_policy_sha256"]
    _assert_mixed_v9_trace_manifest(conn, scope, written, body, prefix)

    bills = conn.execute(_BILLING_SOURCES, scope).mappings().all()
    exact = ("invocation_id", "invocation_version", "intent_sha256", "cost_resolution_id", "cost_resolution_version",
             "cost_resolution_sha256")
    assert len(bills) == len(paid) == 2 and {tuple(row[key] for key in exact) for row in bills} == {
        tuple(row[key] for key in exact) for row in paid
    }
    assert all((bill["effective_cost_basis"], bill["billing_status"], bill["effective_charge_minor"], bill["adjustment_minor"],
                bill["bill_match_generation"], bill["source_kind"]) == ("ACTUAL", "MATCHED", 3, -1, 2, "BILL_LINE")
               and bill["bill_line_sha256"] for bill in bills)
    assert {(bill["match_id"], bill["match_version"], bill["match_sha256"]) for bill in bills} == {
        (row["billing_source_id"], row["billing_source_version"], row["billing_source_sha256"]) for row in paid
    }

    bill_items = [item for item in conn.execute(inputs._READ, scope).mappings() if item["source_kind"] == "BILLING_STATUS"]
    item_keys = ("invocation_id", "cost_resolution_sha256", "match_sha256", "billing_status", "effective_cost_basis")
    assert len(bill_items) == 2 and {tuple(row[f"bs_{key}"] for key in item_keys) for row in bill_items} == {
        tuple(bill[key] for key in item_keys) for bill in bills
    }

    acknowledgements = conn.execute(_PUBLISHED_ACKS, {**scope, **written}).mappings().all()
    ordinary, = (ack for ack in acknowledgements if ack["session_id"] is None)
    assert ordinary["claim_sha256"] is None and ordinary["decision"] is None
    sessions = [ack for ack in acknowledgements if ack["session_id"] is not None]
    assert len(sessions) == 5
    assert len({ack["operation_id"] for ack in acknowledgements}) == len(acknowledgements)
    assert len({ack["session_id"] for ack in sessions}) == len(sessions)
    assert len({ack["claim_sha256"] for ack in sessions}) == len(sessions)
    assert all(ack["actor_id"] == ordinary["actor_id"] and ack["token_id"] == ordinary["token_id"] for ack in sessions)
    assert all(ack["claim_sha256"] and ack["approval_id"] and ack["issuer_id"] and ack["issuer_login_oid"] > 0
               for ack in sessions)
    direct_claim = sha256(b"synthetic direct issuer claim").hexdigest()
    direct, = (ack for ack in sessions if ack["claim_sha256"] == direct_claim)
    signed, = (ack for ack in sessions if ack["revoked_at"] is not None)
    assert direct["decision"] is None and direct["revoked_at"] is None
    assert signed["claim_sha256"] != direct_claim and signed["decision"] is None
    decisions = [ack for ack in sessions if ack["decision"] is not None]
    assert len(decisions) == 3 and {ack["decision"] for ack in decisions} == {action.value for action in BriefDecisionAction}
