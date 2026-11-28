"""核对 O42 读取的原生 Q09 嵌套简报政策、Q53 回显及受限角色。"""

from base64 import b64decode, b64encode
from datetime import datetime
from hashlib import sha256
from json import loads
from pathlib import Path

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_common_outcome_confidence as confidence
from tests.integration.investment import test_b0_common_outcome_cut as ingress
from tests.integration.investment import test_b0_cut_sealed_metrics_persistence as costs
from tests.integration.investment import test_b0_human_brief_outcome_items as sources
from tests.integration.investment import test_b0_human_review_same_cut as review
from tests.integration.investment import test_b0_o15_replay_runtime as settlement
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/human-brief-policy.sql"
_PIN = "e628b1e063a007fd0ac5d7e4a8b4fa5f5dd016773a71597b380a185386881166"
_THRESHOLD_PIN = "f0c76831ee862c39fb68b8b92248becdc83c3473ac2b6898b74357cf4caf2e3d"
_POLICY = text("""
    SELECT p.* FROM dayu_platform.quant_policy_snapshots p JOIN dayu_platform.quant_experiments e
    USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256)
""")
_READ = text("""
    SELECT r.* FROM dayu_platform.common_outcome_snapshots s
    CROSS JOIN LATERAL dayu_platform._read_brief_policy_authority_v1(s) r
    WHERE (s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version)
""")
_THRESHOLDS = text("""
    SELECT r.* FROM dayu_platform.common_outcome_snapshots s
    CROSS JOIN LATERAL dayu_platform._read_brief_threshold_observations_v1(s) r
    WHERE (s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version)
    ORDER BY r.rule_ordinal
""")
_RULES: tuple[JsonValue, ...] = (
    {"ordinal": 0, "threshold_code": "ABOVE_MIN_COST", "purpose": "STOP", "category": "COST",
     "selector": {"kind": "COST_SET_TOTAL_MINOR", "recipients": "ALL_ARM_AND_SHARED_POOL"},
     "comparison": "AT_LEAST", "threshold": {"kind": "I38_MINOR", "value": 1}, "missing_behavior": "PAUSE"},
    {"ordinal": 1, "threshold_code": "A1_RETURN_MIN", "purpose": "PROMOTION", "category": "PERFORMANCE",
     "selector": {"kind": "PORTFOLIO_METRIC", "arm_code": "A1", "metric": "RETURN_PPM"},
     "comparison": "AT_LEAST", "threshold": {"kind": "I32_PPM", "value": 0}, "missing_behavior": "NOT_MET"},
)
_UNSUPPORTED_RULE: JsonValue = {
    "ordinal": 0, "threshold_code": "PAIR_MIN", "purpose": "PROMOTION", "category": "PERFORMANCE",
    "selector": {"kind": "PAIR_MEAN_DELTA_PPM", "comparison": "Q0_A1", "metric_code": "REALIZED_METRIC_PPM",
                 "requires_all_materialized_comparable": True},
    "comparison": "AT_LEAST", "threshold": {"kind": "I64_PPM", "value": 0}, "missing_behavior": "NOT_MET",
}
_Row = three._Row


def install_human_brief_policy_fixture(conn: Connection) -> None:
    """安装依赖原 full34 和 O39 共同政策校验器的固定摘要 SQL，失配时失败。"""
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def prepare_brief_policy_fixture(
    conn: Connection, scope: _Row, *, threshold_rules: tuple[JsonValue, ...] = (),
    security_audit_required: bool = False,
) -> _Row:
    """基于已准备的合成 full34 政策绑定简报前像，保留其它全部字段。"""
    row = dict(conn.execute(_POLICY, scope).mappings().one())
    document: JsonValue = loads(row["policy_bytes"])
    assert isinstance(document, dict) and isinstance(envelope := document["brief_policy"], dict)
    encoded = envelope["canonical_bytes_base64"]
    assert isinstance(encoded, str)
    body: JsonValue = loads(b64decode(encoded, validate=True))
    assert isinstance(body, dict)
    body.update(threshold_rules=list(threshold_rules), security_audit_receipt_required=security_audit_required)
    raw = codec._canonical(body)
    digest = sha256(raw).hexdigest()
    envelope.update(byte_length=len(raw), canonical_bytes_base64=b64encode(raw).decode(), raw_sha256=digest)
    document["brief_policy_sha256"] = digest
    wire = codec._canonical(document)
    assert conn.execute(text("""
        UPDATE dayu_platform.quant_policy_snapshots SET policy_bytes=:wire,brief_policy_sha256=:digest
        WHERE (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
            =(:tenant_id,:policy_snapshot_id,:policy_snapshot_version,:policy_snapshot_sha256)
    """), {**row, "wire": wire, "digest": digest}).rowcount == 1
    return {**row, "policy_bytes": wire, "policy_bytes_sha256": sha256(wire).hexdigest(), "brief_policy_sha256": digest}


def _capture(conn: Connection, boundary: _Row) -> dict[str, JsonValue]:
    """按原同一截面读取权威承诺，权限或来源失配时传播异常。"""
    conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
    result = dict(conn.execute(_READ, boundary).mappings().one())
    conn.exec_driver_sql("RESET ROLE")
    return result


@pytest.mark.parametrize("unsupported", [False, True], ids=["native", "unsupported-selector"])
def test_o42_reads_only_exact_nested_policy_from_sealed_q53(
    shadow_v6_candidate_pg: tuple[Engine, Engine], unsupported: bool,
) -> None:
    """真实数据库验证截面和嵌套字节绑定，伪造金标摘要保持关闭。"""
    admin, _ = shadow_v6_candidate_pg
    unit, previous = ingress._install_and_seed(admin)
    with admin.begin() as conn:
        v6._tenant(conn, previous)
        confidence.install_outcome_confidence_fixture(conn)
        install_human_brief_policy_fixture(conn)
        assert conn.execute(text("""
            DELETE FROM dayu_platform.common_outcome_snapshots
            WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id AND snapshot_state='DRAFT'
        """), previous).rowcount == 1
        assert settlement._settle(conn, unit)
        confidence.prepare_confidence_policy_fixture(conn, unit)
        rules = (_UNSUPPORTED_RULE,) if unsupported else _RULES
        policy = prepare_brief_policy_fixture(conn, unit, threshold_rules=rules, security_audit_required=True)
        conn.exec_driver_sql(codec._pinned(sources._SQL, sources._PIN).decode(), execution_options=archive._NO_PARAMETERS)
        conn.exec_driver_sql(codec._pinned(_SQL.with_name("human-brief-thresholds.sql"), _THRESHOLD_PIN).decode(),
                             execution_options=archive._NO_PARAMETERS)
        exposure = conn.execute(text("""
            SELECT has_function_privilege(role_name,p.oid,'EXECUTE') FROM pg_catalog.pg_proc p
            CROSS JOIN unnest(ARRAY['dayu_platform_app','dayu_platform_audit','dayu_platform_system_executor']) role_name
            WHERE p.oid=to_regprocedure(
                'dayu_platform._read_brief_policy_authority_v1(dayu_platform.common_outcome_snapshots)')
        """)).scalars().all()
        assert exposure == [False, False, False]
    def retained_cost(_conn: Connection, _experiment: _Row, _stamp: datetime, _xid: int) -> _Row:
        """复用已经提交的精确成本边界，避免重复写入原创世。"""
        return {key: previous[key] for key in (*costs._COST_KEY, "cost_set_sha256")}

    boundary, _, _ = ingress.make_draft(admin, unit, cost_at_cut=retained_cost, forward_count=1)
    keys = {**boundary, "tenant": unit["tenant_id"]}
    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with rr.begin() as conn:
        v6._tenant(conn, keys)
        with pytest.raises(DBAPIError) as draft, conn.begin_nested():
            _capture(conn, keys)
        o44._assert_rejection(draft.value, "23514", "BRIEF_EVALUATION_POLICY_CONFLICT")
        cuts = ingress.owner_cut_rows(conn, keys)
        cut_at = cuts[0]["cut_observed_at"]
        assert isinstance(cut_at, datetime) and len(cuts) == 3
        review._seal_common(conn, boundary, unit, cuts, cut_at)
        first = _capture(conn, keys)
        assert first["policy_bytes_sha256"] == policy["policy_bytes_sha256"]
        assert first["brief_policy_sha256"] == policy["brief_policy_sha256"]
        body = first["brief_policy_body"]
        assert isinstance(body, dict) and body["security_audit_receipt_required"] is True
        assert body["required_external_gate_codes"] == []
        assert body["threshold_rules"] == list(rules)
        if unsupported:
            with pytest.raises(DBAPIError) as unavailable, conn.begin_nested():
                conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
                conn.execute(_THRESHOLDS, keys).all()
            o44._assert_rejection(unavailable.value, "55000", "BRIEF_THRESHOLD_SELECTOR_UNAVAILABLE")
            return
        typed_sources = sources._capture(conn, keys)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        results = conn.execute(_THRESHOLDS, keys).mappings().all()
        conn.exec_driver_sql("RESET ROLE")
        assert [(r["threshold_code"], r["requirement_met"], r["pause_required"], r["source_kind"]) for r in results] == [
            ("ABOVE_MIN_COST", False, True, "COST_SET"), ("A1_RETURN_MIN", True, False, "PORTFOLIO_OUTCOME"),
        ]
        assert [r["source_sha256"] for r in results] == [
            next(s["source_sha256"] for s in typed_sources if s["source_kind"] == "COST_SET"),
            next(s["source_sha256"] for s in typed_sources if s["po_arm_code"] == "A1"),
        ]
        assert results[0]["observed_value_bytes"] == codec._canonical({"kind": "I38_MINOR", "value": "0"})
        assert results[1]["observed_value_bytes"] == codec._canonical({"kind": "I32_PPM", "value": "0"})
        assert conn.execute(sources._COUNT, keys).scalar_one() == 0
        with pytest.raises(DBAPIError) as tampered, conn.begin_nested():
            assert conn.execute(text("""
                UPDATE dayu_platform.quant_policy_snapshots
                SET policy_bytes=convert_to(replace(convert_from(policy_bytes,'UTF8'),
                    '"brief_policy_sha256":"'||brief_policy_sha256||'"','"brief_policy_sha256":"'||repeat('a',64)||'"'),'UTF8')
                WHERE tenant_id=:tenant_id
            """), keys).rowcount == 1
            _capture(conn, keys)
        o44._assert_rejection(tampered.value, "23514", "BRIEF_EVALUATION_POLICY_CONFLICT")
    with rr.begin() as conn:
        v6._tenant(conn, keys)
        assert _capture(conn, keys) == first
