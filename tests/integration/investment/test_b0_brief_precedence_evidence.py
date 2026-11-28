"""交叉核对 PostgreSQL 优先级和已审阅的 E02 Python 内核。"""

from functools import partial
from itertools import product
from pathlib import Path

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.human_decision_precedence import BriefPrecedenceFacts, evaluate_brief_precedence
from tests.integration.investment import test_b0_brief_aggregate_thresholds as aggregate
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_common_outcome_publication as publication
from tests.integration.investment import test_b0_human_brief_external_gate as gate
from tests.integration.investment import test_b0_human_brief_incident_genesis as incident
from tests.integration.investment import test_b0_human_brief_input_seal as inputs
from tests.integration.investment import test_b0_human_brief_pause_trace as trace
from tests.integration.investment import test_b0_human_brief_policy as policy
from tests.integration.investment import test_b0_human_brief_threshold_pause_witness as threshold
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_p09_brief_input_seal as p09
from tests.integration.investment import test_b0_p09_brief_recovery_metrics as metrics
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.held_buy_veto_o42_fixture import approve_held_buy_veto_ledger_gate_fixture
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_pg as shadow_v6_pg

pytestmark = pytest.mark.integration
_SOURCE = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/p09-brief-precedence-evidence.sql"
_PIN = "a5efd70c9af25494dabff1dea07cc683306dcea602164c3660275ad897644ddf"
_COMPOSED_SQL = _SOURCE.with_name("p09-brief-composed-thresholds.sql")
_COMPOSED_PIN = "c39f39bcaad75ad65da25a50dab681a3af93860b0f749e357d2bb27ccddfbefa"
_FIELDS = (
    "pause_triggered", "open_continuation_overdue", "minimum_sample_met", "minimum_epoch_duration_met",
    "recovery_slo_met", "promotion_thresholds_met",
)
_SELECT = text("""
    SELECT * FROM dayu_platform._select_p09_brief_precedence_v1(
        :pause_triggered,:open_continuation_overdue,:minimum_sample_met,:minimum_epoch_duration_met,
        :recovery_slo_met,:promotion_thresholds_met)
""")
_READ = text("""
    SELECT * FROM dayu_platform._read_p09_brief_precedence_evidence_v2(
        :tenant_id,:brief_input_id,CAST(:brief_input_version AS bigint),CAST(:brief_input_sha256 AS char(64)))
""")


def install_precedence_evidence(conn: Connection) -> None:
    """在合成管理事务中安装固定 SQL。

    Args:
        conn: 独占 PostgreSQL 的管理连接。
    Returns:
        无。
    Raises:
        AssertionError: SQL 字节与冻结摘要不符。
        DBAPIError: PostgreSQL 拒绝创建或授予例程。
    """
    conn.exec_driver_sql(codec._pinned(_SOURCE, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def install_precedence_thresholds(conn: Connection) -> None:
    """装入组合策略的标量和聚合读取器。

    Args:
        conn: 已装入原标量读取器的隔离管理连接。
    Returns:
        无。
    Raises:
        AssertionError: 安装 SQL 与固定摘要不符。
        DBAPIError: 原标量读取器身份校验失败。
    """
    aggregate.install_aggregate_thresholds(conn)
    conn.exec_driver_sql(codec._pinned(_COMPOSED_SQL, _COMPOSED_PIN).decode(), execution_options=archive._NO_PARAMETERS)


def _expected(facts: BriefPrecedenceFacts) -> list[tuple[int, str, bool, str | None]]:
    """从原 E02 内核生成 PostgreSQL 对照前缀。

    Args:
        facts: 完整六项 E02 事实。
    Returns:
        连续条件元组，只有首匹配项标记结论。
    Raises:
        TypeError: 事实字段类型违反原 E02 合约。
    """
    oracle = evaluate_brief_precedence(facts)
    return [
        (item.precedence_ordinal, item.condition_code.value, item.matched, oracle.verdict.value if item.matched else None)
        for item in oracle.evaluated_conditions
    ]


def test_postgres_precedence_matches_original_e02_truth_matrix(shadow_v6_pg: tuple[Engine, Engine]) -> None:
    """用原 E02 内核检查 64 个真值组合，以及缺项和应用越权拒绝。

    Args:
        shadow_v6_pg: 隔离 PostgreSQL 管理与应用引擎。
    Returns:
        无。
    Raises:
        AssertionError: 优先级、权限或缺项错误行为失配。
    """
    admin, app = shadow_v6_pg
    with admin.begin() as conn:
        install_precedence_evidence(conn)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        params: Row = {}
        for vector in product((False, True), repeat=len(_FIELDS)):
            facts = BriefPrecedenceFacts(*vector)
            params = dict(zip(_FIELDS, vector, strict=True))
            assert [tuple(row) for row in conn.execute(_SELECT, params)] == _expected(facts)
        for field in _FIELDS:
            with pytest.raises(DBAPIError) as missing, conn.begin_nested():
                conn.execute(_SELECT, {**params, field: None}).all()
            runtime._assert_rejection(missing.value, "22004", "P09_PRECEDENCE_FACT_MISSING")
    with pytest.raises(DBAPIError) as blocked, app.begin() as conn:
        conn.execute(_SELECT, params).all()
    runtime._assert_rejection(blocked.value, "42501", "permission denied for function _select_p09_brief_precedence_v1")


@pytest.mark.parametrize(("limit", "expected_ordinal"), [(1, 2), (0, 3), (None, 2)],
                         ids=["promotion-unmet", "promotion-met", "incomparable-pair"])
def test_original_q68_selects_precedence_from_native_promotion_witness(
    shadow_v6_candidate_pg: tuple[Engine, Engine], limit: int | None, expected_ordinal: int,
) -> None:
    """用封存 Q09 的收益和配对规则验证晋级选择及原生缺失处理。

    Args:
        shadow_v6_candidate_pg: 隔离 PostgreSQL 管理与应用引擎。
        limit: Q09 合成收益下限，空值用于选择缺少可比观测的配对规则。
        expected_ordinal: 成功时的首匹配序号。
    Returns:
        无。
    Raises:
        AssertionError: 业务前缀、规则来源或缺失判定失配。
        DBAPIError: 原生封存或独立审批失败。
    """
    admin, _ = shadow_v6_candidate_pg
    rule = policy._RULES[1]
    assert isinstance(rule, dict)
    rules = (policy._UNSUPPORTED_RULE,) if limit is None else (
        {**rule, "ordinal": 0, "threshold": {"kind": "I32_PPM", "value": limit}},
    )
    unit = publication._install_and_seed(admin, prepare_brief_policy=partial(threshold._prepare, rules=rules))
    with admin.begin() as conn:
        v6._tenant(conn, unit)
        inputs.install_human_brief_input_seal_fixture(conn)
        for source, pin in ((trace._PATH / "human-brief-thresholds.sql", trace._THRESHOLD_PIN), (gate._SOURCE, gate._PIN)):
            conn.exec_driver_sql(codec._pinned(source, pin).decode(), execution_options=archive._NO_PARAMETERS)
        p09.install_p09_brief_input_fixture(conn)
        metrics.install_p09_brief_recovery_metrics_fixture(conn)
        install_precedence_thresholds(conn)
        install_precedence_evidence(conn)
        head, _ = inputs.settlement.seed_settlement_knowledge_genesis(conn, unit)
        inputs.settlement._insert(conn, "settlement_knowledge_heads", head)
    approve_held_buy_veto_ledger_gate_fixture(admin, {**unit, "tenant": unit["tenant_id"]})
    p09._approve_capacity(admin, unit, settlement_events=0)
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        keys = publication.stage_all_ineligible_outcomes(admin, rr, unit)
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            conn.execute(final._FINAL, keys).one()
        with admin.begin() as conn:
            v6._tenant(conn, keys)
            incident.seed_brief_incident_genesis_fixture(conn, keys)
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            retained = dict(conn.execute(p09._SEAL, keys).mappings().one())
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, keys)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        evidence = conn.execute(_READ, retained).one()
        expected = _expected(BriefPrecedenceFacts(False, False, True, True, True, limit == 0))
        assert expected[-1][0] == expected_ordinal
        assert [(row["precedence_ordinal"], row["condition_code"], row["matched"], row["verdict"])
                for row in evidence.precedence_prefix] == expected
        [witness] = evidence.witnesses["threshold_rules"]
        if limit is None:
            assert witness["threshold_code"] == "PAIR_MIN" and witness["source_kind"] == "PAIR_COMPARISON"
            assert witness["observed"]["missing_reason"] == "PAIR_POPULATION_NOT_ALL_COMPARABLE"
            assert witness["observed"]["value"] is None and witness["pause_required"] is False
            return
        assert witness["threshold_code"] == "A1_RETURN_MIN" and witness["source_kind"] == "PORTFOLIO_OUTCOME"
        assert witness["observed"]["value"] == "0" and witness["threshold"]["value"] == str(limit)
        source = next(item for item in conn.execute(inputs._READ, retained).mappings()
                      if item["input_item_ordinal"] == witness["input_item_ordinal"])
        assert (source["input_item_sha256"], source["source_sha256"], source["po_arm_code"]) == (
            witness["input_item_sha256"], witness["source_sha256"], "A1",
        )


def assert_same_cut_precedence(
    admin: Engine, app: Engine, scope: Row, published: Row, *, billing_sources: tuple[tuple[str, str], ...],
) -> None:
    """把封存 Q68 的原生事实和已经落盘的 Q69 对齐。

    Args:
        admin: 独占数据库管理引擎。
        app: 原应用角色引擎。
        scope: 已核实的 Q68 完整键和租户范围。
        published: 同一截点发布的 Q60。
        billing_sources: 本用例按原 Q51/Q52 确定的计费依据和状态。
    Returns:
        无。
    Raises:
        AssertionError: 原生证据、E02 前缀、应用权限或 Q69 物理行失配。
    """
    v6._assert_rejected(app, _READ, scope, "42501", "permission denied for function _read_p09_brief_precedence_evidence_v2")
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, scope)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        row = conn.execute(_READ, scope).one()
        assert set(row.facts) == set(_FIELDS)
        expected = _expected(BriefPrecedenceFacts(*(row.facts[field] for field in _FIELDS)))
        assert [(t["precedence_ordinal"], t["condition_code"], t["matched"], t["verdict"])
                for t in row.precedence_prefix] == expected
        assert row.witnesses["brief_input_sha256"] == scope["brief_input_sha256"]
        assert row.witnesses["item_manifest_root_sha256"] == scope["item_manifest_root_sha256"]
        assert row.witnesses["materialized_unit_count"] == 3
        assert row.witnesses["billing_limitation_mode"] == "REQUIRE_ACTUAL_ALWAYS"
        assert [(item["source_kind"], item["effective_basis"], item["billing_status"]) for item in row.witnesses["items"]] == [
            ("BILLING_STATUS", basis, status) for basis, status in billing_sources
        ]
        assert published["verdict"] == expected[-1][3] == "PAUSE_AND_INVESTIGATE"
        assert [
            tuple(trace) for trace in conn.execute(text("""
                SELECT precedence_ordinal,condition_code,matched
                FROM dayu_platform.human_decision_brief_precedence_traces
                WHERE (tenant_id,brief_input_id,brief_input_version,brief_input_sha256)
                    =(:tenant_id,:brief_input_id,:brief_input_version,:brief_input_sha256)
                ORDER BY precedence_ordinal
            """), scope)
        ] == [item[:3] for item in expected]
