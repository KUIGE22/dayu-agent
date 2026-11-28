"""用同群体真实结算、实付费用与合成安全事件验收受保护简报和人工确认。"""

from json import loads
from uuid import UUID

import pytest
from sqlalchemy import Engine, text

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_human_brief_bounded_pause as bounded
from tests.integration.investment import test_b0_human_brief_eligible_evidence as evidence
from tests.integration.investment import test_b0_human_brief_eligible_pause as eligible
from tests.integration.investment import test_b0_human_brief_pause_trace as trace
from tests.integration.investment import test_b0_human_brief_threshold_pause as threshold
from tests.integration.investment import test_b0_human_review_same_cut as human
from tests.integration.investment import test_b0_ledger_integrity_t1_publication as q84
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_p09_human_brief_publication as publication
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_ledger_safety_incident as o45
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.synthetic_brief_session_fixture import verify_synthetic_session_ack

_SETTLED_PARENT = text("""
    SELECT t.* FROM dayu_platform.shadow_ledger_transactions t
    JOIN dayu_platform.common_outcome_ledger_cuts c USING
        (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
         arm_id,arm_code,portfolio_id,portfolio_version,portfolio_sha256)
    WHERE (c.tenant_id,c.outcome_snapshot_id,c.outcome_snapshot_version,c.outcome_snapshot_sha256)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,:outcome_snapshot_sha256)
      AND t.arm_code='Q0' AND t.transaction_kind='T1_RELEASE' AND t.effect_effect_kind='SETTLEMENT'
      AND t.economic_commit_ordinal<=c.economic_commit_ordinal AND t.created_at<=c.cut_observed_at
""")
_POSTINGS = text("""
    SELECT p.* FROM dayu_platform.shadow_ledger_postings p
    WHERE (p.tenant_id,p.ledger_transaction_id,p.transaction_version,p.transaction_fingerprint)
        =(:tenant_id,:ledger_transaction_id,:transaction_version,:transaction_fingerprint)
    ORDER BY p.posting_ordinal
""")
_ACTUAL_BILL = ("ACTUAL", "MATCHED", 3, -1, 2, None)
_BILL_FIELDS = (
    "effective_basis", "billing_status", "effective_minor", "resolution_delta_minor",
    "bill_match_generation", "billing_limitation",
)


def approve_held_buy_veto_human_publication_fixture(
    admin: Engine, unit: Row, monkeypatch: pytest.MonkeyPatch, gate_review: Row,
) -> Row:
    """在首份 Q53 前装配简报发布并通过独立登录审批。

    Args:
        admin: 已装配 O42 和原始人工动作入口的隔离管理引擎。
        unit: 与已提交 Q09 完整匹配的合成单元身份。
        monkeypatch: 用于切换独立审核登录的测试补丁。
        gate_review: 独立审核人已提交的同一政策账本门槛。
    Returns:
        与精确账本门槛和 V4 发布注册表绑定的审批。
    Raises:
        AssertionError: 固定摘要、登录权限或审批拒绝与预期不符。
        SQLAlchemyError: 前驱未装配、审批过迟或数据库约束拒绝。
    """
    params = {**unit, "tenant": unit["tenant_id"]}
    with admin.begin() as conn:
        v6._tenant(conn, params)
        # O42 已安装原生结果、V1/V2 封存和账本门；这里只装发布所需的后继。
        for source, digest in (
            (trace._PATH / "human-brief-thresholds.sql", trace._THRESHOLD_PIN),
            (trace._PATH / "human-brief-pause-trace.sql", trace._PIN),
            (evidence._SQL, evidence._PIN),
        ):
            conn.exec_driver_sql(codec._pinned(source, digest).decode(), execution_options=archive._NO_PARAMETERS)
        q84.install_ledger_integrity_t1_publication_fixture(conn)
        o45._install(conn)
        for source, digest in (
            (bounded._SOURCE, bounded._PIN),
            (eligible._SOURCE, eligible._PIN),
            (bounded._ACK_SOURCE, bounded._ACK_PIN),
            (eligible._READ_SOURCE, eligible._READ_PIN),
        ):
            conn.exec_driver_sql(codec._pinned(source, digest).decode(), execution_options=archive._NO_PARAMETERS)
        threshold._install(conn)
    return publication._approve_publication(
        admin, params, {**gate_review, "gate_review_id": gate_review["review_id"]}, monkeypatch, release=True,
    )


def append_held_buy_veto_incident_fixture(admin: Engine, executor: Engine, keys: Row) -> tuple[Row, Row]:
    """在现有 Q85 前缀观测合成失衡并独立提交原生事故。

    Args:
        admin: 独占合成数据库引擎，用于临时注入并检查分录恢复。
        executor: 独立 SYSTEM 登录，用于实际 O47 和 O45 写入。
        keys: 已封存 Q53 的准确定位，事故链起点由 O42 夹具准备。
    Returns:
        已提交的 Q80 事故及原生 Q84 观测回执。
    Raises:
        AssertionError: 结算父行、分录恢复或回执摘要不符。
        SQLAlchemyError: 任何原生入口或保护约束拒绝。
    """
    params = {**keys, "tenant": keys["tenant_id"]}
    with admin.begin() as conn:
        v6._tenant(conn, params)
        parent = dict(conn.execute(_SETTLED_PARENT, params).mappings().one())
        before = conn.execute(_POSTINGS, parent).all()
        assert before
    proof = q84.publish_staged_t1_imbalance_fixture(admin, executor, {**params, **parent})
    q84._assert_receipt_bytes(proof)
    assert proof["verification_kind"] == "POSTING_IMBALANCE"
    with admin.begin() as conn:
        v6._tenant(conn, params)
        assert conn.execute(_POSTINGS, parent).all() == before
    with executor.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, params)
        incident = dict(conn.execute(o45._APPEND, {**params, **proof}).mappings().one())
    assert incident["ledger_receipt_sha256"] == proof["ledger_receipt_sha256"]
    return incident, proof


def publish_and_ack_held_buy_veto_brief_fixture(
    admin: Engine, app: Engine, keys: Row, brief: Row, approval: Row, incident: Row, proof: Row,
    monkeypatch: pytest.MonkeyPatch,
) -> Row:
    """从已封存 Q68 发布准确 Q69/Q60，并经应用回执丢失恢复验证确认。

    Args:
        admin: 独占隔离数据库管理引擎。
        app: 正常受限影子应用引擎。
        keys: 同一原生 Q53 的完整定位。
        brief: 原生 O42 封存的 V2 输入回执。
        approval: 截点前独立提交的 V4 审批。
        incident: 已提交的真实来源合成事故。
        proof: 原始 O47 观测回执。
        monkeypatch: 仅注入两处真实提交后的确认丢失。
    Returns:
        已从另一物理连接准确重放的 Q60。
    Raises:
        AssertionError: 发布、审阅、实际费用或持久回执的验证失配。
        SQLAlchemyError: 发布或人工确认的事务与约束拒绝。
    """
    tenant = keys["tenant_id"]
    assert isinstance(tenant, UUID)
    params = {**keys, **brief, "tenant": tenant}
    assert brief["outcome_snapshot_sha256"] == keys["outcome_snapshot_sha256"]
    assert (brief["brief_input_version"], brief["safety_incident_item_count"],
            brief["open_continuation_item_count"]) == (2, 1, 0)
    recovery = publication._verify_sealed_evidence(admin, params)
    v6._assert_rejected(app, publication._PUBLISH, params, "42501", f"permission denied for function {publication._ENTRY}")
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        written = eligible._commit_replay(rr, publication._PUBLISH, params, monkeypatch)
    assert (written["algorithm_version"], written["verdict"], written["review_status"]) == (
        4, "PAUSE_AND_INVESTIGATE", "REVIEW_REQUIRED",
    )
    assert tuple(written[name] for name in ("executable", "live_activation_allowed", "writes_broker")) == (False,) * 3
    raw = written["brief_bytes"]
    assert isinstance(raw, bytes)
    body: JsonValue = loads(raw)
    assert isinstance(body, dict) and codec._canonical(body) == raw
    assert body["global_registry_ready"] is False and body["registry_sha256"] == approval["registry_sha256"]
    assert body["p09_recovery_evidence_sha256"] == recovery["evidence_sha256"]
    authority = body["native_incident_authority"]
    assert isinstance(authority, list)
    native, = authority
    assert isinstance(native, dict) and native["incident_sha256"] == incident["incident_sha256"]
    assert native["ledger_receipt_sha256"] == proof["ledger_receipt_sha256"]
    assert isinstance(evidence_body := body["eligible_evidence"], dict)
    assert isinstance(bills := evidence_body["billing"], list)
    bill, = bills
    assert isinstance(bill, dict) and tuple(bill[name] for name in _BILL_FIELDS) == _ACTUAL_BILL
    with admin.begin() as conn:
        v6._tenant(conn, params)
        assert conn.execute(eligible._TRACE, params).one() == (
            incident["incident_id"], incident["incident_sha256"], written["matched_trace_sha256"], 0, True,
        )
        assert conn.execute(trace._NO_WRITES).one() == (1, 1)
        actor, _ = human._review_actor(conn, tenant)
    v6._assert_rejected(app, bounded._HUMAN_ACK, {**written, **actor, "brief_sha256": "f" * 64},
                        "23514", "PUBLISHED_BRIEF_ACK_TARGET_INVALID")
    threshold._verify_application_adapter(admin, app, written, actor, monkeypatch)
    verify_synthetic_session_ack(admin, app, written, actor, monkeypatch)
    return written
