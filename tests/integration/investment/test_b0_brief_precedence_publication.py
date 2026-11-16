"""验收原 Q69/Q60 优先级前缀发布和持久应用确认。"""

from base64 import b64decode, b64encode
from functools import partial
from hashlib import sha256
from json import loads
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_brief_aggregate_thresholds as aggregate
from tests.integration.investment import test_b0_brief_precedence_evidence as precedence
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_common_outcome_publication as outcome
from tests.integration.investment import test_b0_human_brief_bounded_pause as bounded
from tests.integration.investment import test_b0_human_brief_eligible_pause as publication
from tests.integration.investment import test_b0_human_brief_external_gate as gate
from tests.integration.investment import test_b0_human_brief_incident_genesis as incident
from tests.integration.investment import test_b0_human_brief_input_seal as inputs
from tests.integration.investment import test_b0_human_brief_pause_trace as trace
from tests.integration.investment import test_b0_human_brief_policy as policy
from tests.integration.investment import test_b0_human_brief_threshold_pause as adapter
from tests.integration.investment import test_b0_human_brief_threshold_pause_witness as threshold
from tests.integration.investment import test_b0_human_review_same_cut as human
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_p09_brief_input_seal as p09
from tests.integration.investment import test_b0_p09_brief_recovery_metrics as metrics
from tests.integration.investment import test_b0_p09_human_brief_publication as legacy
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.held_buy_veto_o42_fixture import approve_held_buy_veto_ledger_gate_fixture
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.synthetic_brief_session_fixture import verify_synthetic_session_ack
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/p09-brief-precedence-publication.sql"
_PIN = "018001d3bff1ed323be23f9258ee5db9276b9304361b499fdaedddf0728e3ea3"
_APPROVE = text("""
    INSERT INTO dayu_platform.staged_p09_precedence_registry_reviews_v9 (tenant_id,experiment_id,experiment_version,
        experiment_config_sha256,profile_version,policy_bytes_sha256,registry_sha256,gate_review_id,review_id,review_sha256)
    VALUES (:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256,9,:policy_bytes_sha256,
        :registry_sha256,:gate_review_id,:review_id,:review_sha256)
""")
_PUBLISH = text("""
    SELECT p.* FROM dayu_platform.persist_p09_brief_precedence_v9(
        :tenant_id,:brief_input_id,CAST(:brief_input_version AS bigint),CAST(:brief_input_sha256 AS char(64))) p
""")
_TRACES = text("""
    SELECT precedence_ordinal,condition_code,matched
    FROM dayu_platform.human_decision_brief_precedence_traces
    WHERE (tenant_id,brief_input_id,brief_input_version,brief_input_sha256)
        =(:tenant_id,:brief_input_id,:brief_input_version,:brief_input_sha256)
    ORDER BY precedence_ordinal
""")
_ORPHAN = text("""
    INSERT INTO dayu_platform.human_decision_brief_precedence_traces
    SELECT t.* FROM dayu_platform.human_decision_brief_inputs b
    CROSS JOIN LATERAL dayu_platform._build_p09_brief_precedence_v9(b,clock_timestamp()) built
    CROSS JOIN LATERAL unnest(built.traces) t
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version,b.brief_input_sha256)
        =(:tenant_id,:brief_input_id,:brief_input_version,:brief_input_sha256)
      AND t.precedence_ordinal=0
""")
_INCOMPLETE = text("""
    WITH selected AS MATERIALIZED (
        SELECT built.*
        FROM dayu_platform.human_decision_brief_inputs b
        CROSS JOIN LATERAL dayu_platform._build_p09_brief_precedence_v9(b,clock_timestamp()) built
        WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version,b.brief_input_sha256)
            =(:tenant_id,:brief_input_id,:brief_input_version,:brief_input_sha256)
    ), retained_trace AS (
        INSERT INTO dayu_platform.human_decision_brief_precedence_traces
        SELECT t.* FROM selected s CROSS JOIN LATERAL unnest(s.traces) t WHERE t.matched
        RETURNING trace_sha256
    )
    INSERT INTO dayu_platform.human_decision_briefs
    SELECT (s.brief).* FROM selected s JOIN retained_trace t ON t.trace_sha256=(s.brief).matched_trace_sha256
""")


def install_precedence_publication(conn: Connection) -> None:
    """在原发布守卫及 E02 证据读取器之后装配发布 SQL。

    Args:
        conn: 隔离管理连接。
    Returns:
        无。
    Raises:
        AssertionError: 发布 SQL 与固定摘要不符。
        DBAPIError: 原发布守卫或身份检查拒绝安装。
    """
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def _prepare_policy(conn: Connection, scope: Row, *, rules: tuple[JsonValue, ...], minimum_sample: int) -> Row:
    """在合成 Q09 首次使用前设置原生阈值和最低样本数。

    Args:
        conn: 独占数据库的策略准备连接。
        scope: 原实验及其策略定位。
        rules: 按原 Q09 序号封存的简报阈值规则。
        minimum_sample: Q09 声明的最低物化样本数。
    Returns:
        含原父键及更新后字节的策略行。
    Raises:
        AssertionError: 封套结构或原策略行失配。
        DBAPIError: 合成策略准备写入失败。
    """
    row = threshold._prepare(conn, scope, rules=rules)
    if minimum_sample == 1:
        return row
    assert isinstance(wire := row["policy_bytes"], bytes)
    document: JsonValue = loads(wire)
    assert isinstance(document, dict) and isinstance(envelope := document["brief_policy"], dict)
    assert isinstance(encoded := envelope["canonical_bytes_base64"], str)
    body: JsonValue = loads(b64decode(encoded, validate=True))
    assert isinstance(body, dict)
    body["minimum_materialized_unit_count"] = minimum_sample
    raw = codec._canonical(body)
    digest = sha256(raw).hexdigest()
    envelope.update(byte_length=len(raw), canonical_bytes_base64=b64encode(raw).decode(), raw_sha256=digest)
    document["brief_policy_sha256"] = digest
    updated = codec._canonical(document)
    assert conn.execute(text("""
        UPDATE dayu_platform.quant_policy_snapshots
        SET policy_bytes=:updated,brief_policy_sha256=:digest
        WHERE (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
            =(:tenant_id,:policy_snapshot_id,:policy_snapshot_version,:policy_snapshot_sha256)
          AND policy_bytes=:wire
    """), {**row, "updated": updated, "digest": digest, "wire": wire}).rowcount == 1
    return {**row, "policy_bytes": updated, "policy_bytes_sha256": sha256(updated).hexdigest(), "brief_policy_sha256": digest}


@pytest.mark.parametrize(("rule_index", "limit", "minimum_sample", "ordinal", "verdict", "missing_behavior"), [
    pytest.param(0, 1, 2, 0, "PAUSE_AND_INVESTIGATE", None, id="stop-before-sample"),
    pytest.param(1, 1, 2, 1, "CONTINUE_SHADOW", None, id="sample-before-promotion"),
    pytest.param(1, 1, 1, 2, "CONTINUE_SHADOW", None, id="promotion-unmet"),
    pytest.param(1, 0, 1, 3, "PROMOTE_MORE_SHADOW", None, id="promotion-met"),
    pytest.param(0, 0, 1, 0, "PAUSE_AND_INVESTIGATE", "PAUSE", id="aggregate-missing-pause"),
    pytest.param(0, 0, 1, 2, "CONTINUE_SHADOW", "NOT_MET", id="aggregate-missing-not-met"),
])
def test_native_precedence_publication_and_application_ack(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
    rule_index: int, limit: int, minimum_sample: int, ordinal: int, verdict: str, missing_behavior: str | None,
) -> None:
    """用合成原生 Q68 和实际应用连接验证四级持久判定。

    Args:
        shadow_v6_candidate_pg: 隔离 PostgreSQL 管理与应用引擎。
        monkeypatch: 注入真实提交后的客户端响应丢失。
        rule_index: 选用已有成本暂停或 A1 收益规则。
        limit: 在原 Q09 首次使用前设置的合成下限。
        minimum_sample: 原 Q09 声明的最低物化样本数。
        ordinal: 按原顺序计算的首匹配序号。
        verdict: 应持久化并通过应用读回的原 shadow 结论。
        missing_behavior: 校准选择器的缺失处理。空值覆盖单一原标量规则。
    Returns:
        无。
    Raises:
        AssertionError: 发布、回滚、来源、ACK 重放与证据失配。
        DBAPIError: PostgreSQL 拒绝预期合法的封存或发布事务。
    """
    admin, app = shadow_v6_candidate_pg
    template = policy._RULES[rule_index]
    assert isinstance(template, dict) and isinstance(scalar := template["threshold"], dict)
    rule = {**template, "ordinal": 0, "threshold": {**scalar, "value": limit}}
    rules: tuple[JsonValue, ...] = (rule,)
    if missing_behavior is not None:
        pair, calibration, cohort = aggregate._RULES
        assert isinstance(pair, dict) and isinstance(calibration, dict) and isinstance(cohort, dict)
        rules += (
            {**pair, "ordinal": 1},
            {**calibration, "ordinal": 2, "missing_behavior": missing_behavior},
            {**cohort, "ordinal": 3, "threshold": {"kind": "I32_PPM", "value": 1000000}},
        )
    unit = outcome._install_and_seed(
        admin, prepare_brief_policy=partial(_prepare_policy, rules=rules, minimum_sample=minimum_sample),
    )
    with admin.begin() as conn:
        v6._tenant(conn, unit)
        inputs.install_human_brief_input_seal_fixture(conn)
        for source, pin in ((gate._SOURCE, gate._PIN), (trace._PATH / "human-brief-pause-trace.sql", trace._PIN),
                            (bounded._SOURCE, bounded._PIN)):
            conn.exec_driver_sql(codec._pinned(source, pin).decode(), execution_options=archive._NO_PARAMETERS)
        bounded._install_eligible_successor(conn)
        adapter._install(conn)
        human._install_review(conn)
        p09.install_p09_brief_input_fixture(conn)
        metrics.install_p09_brief_recovery_metrics_fixture(conn)
        precedence.install_precedence_thresholds(conn)
        precedence.install_precedence_evidence(conn)
        for source, pin in ((legacy._SOURCE, legacy._PIN), (bounded._ACK_SOURCE, bounded._ACK_PIN),
                            (publication._READ_SOURCE, publication._READ_PIN)):
            conn.exec_driver_sql(codec._pinned(source, pin).decode(), execution_options=archive._NO_PARAMETERS)
        install_precedence_publication(conn)
        manifest = conn.exec_driver_sql("SELECT dayu_platform._p09_precedence_registry_manifest_v9()").scalar_one()
        head, _ = inputs.settlement.seed_settlement_knowledge_genesis(conn, unit)
        inputs.settlement._insert(conn, "settlement_knowledge_heads", head)
    ledger = approve_held_buy_veto_ledger_gate_fixture(admin, {**unit, "tenant": unit["tenant_id"]})
    approval = {**ledger, "gate_review_id": ledger["review_id"], "review_id": uuid4(),
                "registry_sha256": codec._domain_hash("DAYU_P09_PRECEDENCE_REGISTRY_V9", codec._canonical(manifest)),
                "review_sha256": sha256(b"synthetic independent precedence review").hexdigest()}
    with monkeypatch.context() as patch:
        patch.setattr(gate, "_ROLE", legacy._REVIEWER)
        with gate._reviewer(admin) as account, account.begin() as conn:
            v6._tenant(conn, approval)
            assert conn.execute(_APPROVE, approval).rowcount == 1
    p09._approve_capacity(admin, unit, settlement_events=0)
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        keys = outcome.stage_all_ineligible_outcomes(admin, rr, unit)
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            conn.execute(final._FINAL, keys).one()
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            incident.seed_brief_incident_genesis_fixture(conn, keys)
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            retained = dict(conn.execute(p09._SEAL, keys).mappings().one())
        scope = {**retained, "tenant": keys["tenant"]}
        v6._assert_rejected(app, _PUBLISH, scope, "42501", "permission denied for function persist_p09_brief_precedence_v9")
        for invalid_write in (_ORPHAN, _INCOMPLETE) if ordinal > 0 else (_ORPHAN,):
            inserted = False
            with pytest.raises(DBAPIError) as invalid, admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
                v6._tenant(conn, scope)
                conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
                assert conn.execute(invalid_write, scope).rowcount == 1
                inserted = True
            assert inserted
            runtime._assert_rejection(invalid.value, "23514", "BOUNDED_BRIEF_PAIR_INVALID")
        with admin.begin() as conn:
            v6._tenant(conn, scope)
            assert conn.execute(trace._NO_WRITES).one() == (0, 0)
        written = publication._commit_replay(rr, _PUBLISH, scope, monkeypatch)
    assert (written["matched_precedence_ordinal"], written["verdict"], written["review_status"]) == (
        ordinal, verdict, "REVIEW_REQUIRED",
    )
    assert tuple(written[key] for key in ("executable", "live_activation_allowed", "writes_broker")) == (False, False, False)
    assert isinstance(raw := written["brief_bytes"], bytes)
    body: JsonValue = loads(raw)
    assert isinstance(body, dict) and codec._canonical(body) == raw
    assert body["scope"] == "P09_NATIVE_PRECEDENCE_V9" and body["registry_sha256"] == approval["registry_sha256"]
    assert isinstance(prefix := body["precedence_prefix"], list) and len(prefix) == ordinal + 1
    assert isinstance(witnesses := body["precedence_witnesses"], dict)
    assert witnesses["brief_input_sha256"] == retained["brief_input_sha256"]
    assert witnesses["minimum_materialized_unit_count"] == minimum_sample
    assert isinstance(last := prefix[-1], dict) and last["precedence_ordinal"] == ordinal and last["verdict"] == verdict
    assert written["algorithm_version"] == 9
    if missing_behavior is not None:
        assert isinstance(rule_witnesses := witnesses["threshold_rules"], list)
        assert all(isinstance(witness, dict) for witness in rule_witnesses)
        assert [witness["threshold_code"] for witness in rule_witnesses if isinstance(witness, dict)] == [
            "ABOVE_MIN_COST", "PAIR_MIN", "COVERAGE_MIN", "INELIGIBLE_CAP",
        ]
        assert isinstance(calibration_witness := rule_witnesses[2], dict)
        assert calibration_witness["pause_required"] is (missing_behavior == "PAUSE")
        assert calibration_witness["observed"] == {
            "kind": "I32_PPM", "value": None, "missing_reason": "EMPTY_DENOMINATOR",
        }
        expected_source = calibration_witness if ordinal == 0 else rule_witnesses[1]
        assert isinstance(expected_source, dict)
        with admin.begin() as conn:
            v6._tenant(conn, scope)
            assert conn.execute(text("""
                SELECT t.input_item_ordinal,t.input_item_sha256
                FROM dayu_platform.human_decision_brief_precedence_traces t
                WHERE (t.tenant_id,t.brief_input_id,t.brief_input_version,t.brief_input_sha256,t.matched)
                   =(:tenant_id,:brief_input_id,:brief_input_version,:brief_input_sha256,true)
            """), scope).one() == (expected_source["input_item_ordinal"], expected_source["input_item_sha256"])
    if ordinal == 3:
        assert isinstance(envelope := body["next_shadow_envelope"], dict)
        assert envelope["live_activation_allowed"] is False and envelope["writes_broker"] is False
    else:
        assert body["next_shadow_envelope"] is None
    with admin.begin() as conn:
        v6._tenant(conn, scope)
        assert [tuple(row) for row in conn.execute(_TRACES, scope)] == [
            (index, condition, index == ordinal)
            for index, condition in enumerate(
                ("PAUSE_SAFETY_OR_INTEGRITY", "CONTINUE_OPEN_OR_SAMPLE", "CONTINUE_PROMOTION_NOT_MET", "PROMOTE_ALL_MET")
            ) if index <= ordinal
        ]
        tenant = keys["tenant"]
        assert isinstance(tenant, UUID)
        actor, _ = human._review_actor(conn, tenant)
    adapter._verify_application_adapter(admin, app, written, actor, monkeypatch)
    if ordinal == 3:
        verify_synthetic_session_ack(admin, app, written, actor, monkeypatch)
