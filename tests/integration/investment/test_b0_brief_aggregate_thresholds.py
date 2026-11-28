"""验证封存 Q09 对同一 Q68/Q72 聚合门槛及缺失规则的控制。"""

from functools import partial
from pathlib import Path

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_common_outcome_publication as publication
from tests.integration.investment import test_b0_eligible_outcome_publication as eligible
from tests.integration.investment import test_b0_human_brief_incident_genesis as incident
from tests.integration.investment import test_b0_human_brief_input_seal as inputs
from tests.integration.investment import test_b0_human_brief_outcome_items as items
from tests.integration.investment import test_b0_human_brief_threshold_pause_witness as threshold
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_p09_brief_input_seal as p09
from tests.integration.investment import test_b0_p09_brief_recovery_metrics as metrics
from tests.integration.investment import test_b0_p09_o15_terminal_integration as terminal
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_unit_outcome_realized as realized
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/p09-brief-aggregate-thresholds.sql"
_PIN = "63ae3d5e464c1cc1140a2c8dba28b2ef3565281b390c27ded182fba0b765b33c"
_WITNESS = text("""
    SELECT r.* FROM dayu_platform.human_decision_brief_inputs b
    JOIN dayu_platform.common_outcome_snapshots s USING
       (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
    CROSS JOIN LATERAL dayu_platform._read_p09_aggregate_threshold_witness_v1(b,s,CAST(:selector AS jsonb)) r
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version,b.brief_input_sha256)
        =(:tenant_id,:brief_input_id,:brief_input_version,:brief_input_sha256)
""")
_READ = text("""
    SELECT w.* FROM dayu_platform._read_p09_aggregate_threshold_rules_v1(
        :tenant_id,:brief_input_id,CAST(:brief_input_version AS bigint),CAST(:brief_input_sha256 AS char(64))) w
    ORDER BY w.rule_ordinal
""")
_RULES: tuple[JsonValue, ...] = (
    {
        "ordinal": 0, "threshold_code": "PAIR_MIN", "purpose": "PROMOTION", "category": "PERFORMANCE",
        "selector": {"kind": "PAIR_MEAN_DELTA_PPM", "comparison": "Q0_A1", "metric_code": "REALIZED_METRIC_PPM",
                     "requires_all_materialized_comparable": True},
        "comparison": "AT_LEAST", "threshold": {"kind": "I64_PPM", "value": 0}, "missing_behavior": "NOT_MET",
    },
    {
        "ordinal": 1, "threshold_code": "COVERAGE_MIN", "purpose": "PROMOTION", "category": "CALIBRATION",
        "selector": {"kind": "CALIBRATION_METRIC", "metric_code": "COVERAGE_PPM", "decision_bucket": "ALL",
                     "confidence_lower_ppm": 0, "confidence_upper_ppm": 1000000},
        "comparison": "AT_LEAST", "threshold": {"kind": "I32_PPM", "value": 0}, "missing_behavior": "PAUSE",
    },
    {
        "ordinal": 2, "threshold_code": "INELIGIBLE_CAP", "purpose": "STOP", "category": "MISSINGNESS",
        "selector": {"kind": "COHORT_RATE", "arm_code": "A1", "states": ["INELIGIBLE_WITH_REASON"]},
        "comparison": "AT_MOST", "threshold": {"kind": "I32_PPM", "value": 999999}, "missing_behavior": "PAUSE",
    },
)



def install_aggregate_thresholds(conn: Connection) -> None:
    """在原生 Q68/Q72 来源读取器后安装私有门槛例程。

    Args:
        conn: 隔离数据库的安装连接。
    Returns:
        无。
    Raises:
        AssertionError: 固定 SQL 摘要失配。
    """
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def test_sealed_policy_aggregate_rules_distinguish_missing_and_failed(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """使用原生三条规则验证 NULL、真实计入总体和应用 ACL。

    Args:
        shadow_v6_candidate_pg: 临时 PostgreSQL 管理与应用连接。
    Returns:
        无。
    Raises:
        AssertionError: 封存、证据、判定或权限与预期不一致。
    """
    admin, app = shadow_v6_candidate_pg
    unit = publication._install_and_seed(
        admin, prepare_brief_policy=partial(threshold._prepare, rules=_RULES),
    )
    with admin.begin() as conn:
        v6._tenant(conn, unit)
        inputs.install_human_brief_input_seal_fixture(conn)
        p09.install_p09_brief_input_fixture(conn)
        metrics.install_p09_brief_recovery_metrics_fixture(conn)
        install_aggregate_thresholds(conn)
        head, _ = inputs.settlement.seed_settlement_knowledge_genesis(conn, unit)
        inputs.settlement._insert(conn, "settlement_knowledge_heads", head)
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
    scope = {**retained, "tenant": keys["tenant"]}
    v6._assert_rejected(app, _READ, scope, "42501", "permission denied for function _read_p09_aggregate_threshold_rules_v1")
    pair = {
        "kind": "PAIR_MEAN_DELTA_PPM", "comparison": "Q0_A1",
        "metric_code": "REALIZED_METRIC_PPM", "requires_all_materialized_comparable": True,
    }
    cohort = {"kind": "COHORT_RATE", "arm_code": "A1", "states": ["INELIGIBLE_WITH_REASON"]}
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, scope)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        rows = conn.execute(_READ, scope).all()
        assert [tuple(row[:3]) for row in rows] == [(0, False, False), (1, False, True), (2, False, True)]
        assert [row.witness["observed"] for row in rows] == [
            {"kind": "I64_PPM", "value": None, "missing_reason": "PAIR_POPULATION_NOT_ALL_COMPARABLE"},
            {"kind": "I32_PPM", "value": None, "missing_reason": "EMPTY_DENOMINATOR"},
            {"kind": "I32_PPM", "value": "1000000", "missing_reason": None},
        ]
        assert [row.witness["source_kind"] for row in rows] == ["PAIR_COMPARISON", "CALIBRATION", "UNIT_OUTCOME"]
        assert len({row.witness["input_item_sha256"] for row in rows}) == 3
        assert len({row.witness["roster_sha256"] for row in rows}) == 3
        assert [row.witness["threshold"]["brief_policy_sha256"] for row in rows] == [retained["brief_policy_sha256"]] * 3
        missing_pair = conn.execute(_WITNESS, {**scope, "selector": codec._canonical(pair).decode()}).one()
        assert tuple(missing_pair[:3]) == ("I64_PPM", None, "PAIR_POPULATION_NOT_ALL_COMPARABLE")
        assert (missing_pair.population_count, missing_pair.qualifying_count) == (1, 0)
        counted = conn.execute(_WITNESS, {**scope, "selector": codec._canonical(cohort).decode()}).one()
        assert tuple(counted[:3]) == ("I32_PPM", 1000000, None)
        assert (counted.population_count, counted.qualifying_count) == (1, 1)
        assert missing_pair.roster_sha256 != counted.roster_sha256
        assert missing_pair.primary_ordinal != counted.primary_ordinal
        calibration = {"kind": "CALIBRATION_METRIC", "metric_code": "COVERAGE_PPM", "decision_bucket": "ALL",
                       "confidence_lower_ppm": 0, "confidence_upper_ppm": 1000000}
        coverage = conn.execute(_WITNESS, {**scope, "selector": codec._canonical(calibration).decode()}).one()
        assert tuple(coverage[:3]) == ("I32_PPM", None, "EMPTY_DENOMINATOR")
        assert (coverage.population_count, coverage.qualifying_count) == (1, 0)
        no_rejects = {**calibration, "metric_code": "REJECT_AVOIDED_LOSS_PPM", "decision_bucket": "REJECT"}
        missing_calibration = conn.execute(
            _WITNESS, {**scope, "selector": codec._canonical(no_rejects).decode()}
        ).one()
        assert tuple(missing_calibration[:3]) == ("I32_PPM", None, "EMPTY_DENOMINATOR")
        assert (missing_calibration.population_count, missing_calibration.qualifying_count) == (1, 0)
        assert missing_calibration.primary_ordinal is not None
        assert coverage.roster_sha256 != missing_calibration.roster_sha256
        for invalid in (
            {**calibration, "confidence_lower_ppm": 1},
            {**pair, "comparison": "Q0_A1_EXTRA"},
            {**cohort, "states": ["NOT_A_REAL_STATE"]},
            {**cohort, "states": ["INELIGIBLE_WITH_REASON", "ELIGIBLE_TRADE"]},
        ):
            with pytest.raises(DBAPIError) as absent, conn.begin_nested():
                conn.execute(_WITNESS, {**scope, "selector": codec._canonical(invalid).decode()}).one()
            runtime._assert_rejection(absent.value, "23514", "P09_AGGREGATE_THRESHOLD_SOURCE_INVALID")

def test_fully_comparable_aggregate_rules_use_signed_oriented_native_delta(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """经过原 O15 模拟成交生成完整可比总体、校准和已封存的 Q68。

    Args:
        shadow_v6_candidate_pg: 临时 PostgreSQL 管理与应用连接。
        monkeypatch: 原 O15 夹具的合成持久观察窗口。
    Returns:
        无。
    Raises:
        AssertionError: 原生样本的数值、方向或完整性失配。
    """
    admin, app = shadow_v6_candidate_pg
    keys, sealed = eligible.publish_eligible_outcomes(
        admin, app, monkeypatch,
        prepare_brief_policy=partial(threshold._prepare, rules=_RULES),
        before_settlement=terminal.install_terminal_clock_fixture,
    )
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        conn.exec_driver_sql(codec._pinned(items._SQL, items._PIN).decode(), execution_options=archive._NO_PARAMETERS)
        inputs.install_human_brief_input_seal_fixture(conn)
        p09.install_p09_brief_input_fixture(conn)
        metrics.install_p09_brief_recovery_metrics_fixture(conn)
        install_aggregate_thresholds(conn)
        incident.seed_brief_incident_genesis_fixture(conn, keys)
    p09._approve_capacity(admin, keys)
    with system.staged_system_engine(admin) as executor:
        with executor.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
            v6._tenant(conn, keys)
            brief = dict(conn.execute(p09._SEAL, keys).mappings().one())
    assert brief["outcome_snapshot_sha256"] == sealed["outcome_snapshot_sha256"]

    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, keys)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        rows = conn.execute(_READ, {**keys, **brief}).all()
        assert [tuple(row[:3]) for row in rows] == [(0, True, False), (1, True, False), (2, True, False)]
        assert [row.witness["observed"] for row in rows] == [
            {"kind": "I64_PPM", "value": str(-realized._EXPECTED_PPM), "missing_reason": None},
            {"kind": "I32_PPM", "value": "1000000", "missing_reason": None},
            {"kind": "I32_PPM", "value": "0", "missing_reason": None},
        ]
        assert [(row.witness["population_count"], row.witness["qualifying_count"]) for row in rows] == [
            (1, 1), (1, 1), (1, 0),
        ]
