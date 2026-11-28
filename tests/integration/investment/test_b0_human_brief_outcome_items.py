"""验证已封存 Q53 到原 Q72 六类只读类型投影。"""

from collections import Counter
from hashlib import sha256
from pathlib import Path

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_common_outcome_cut as ingress
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_human_review_same_cut as review
from tests.integration.investment import test_b0_o15_replay_runtime as settlement
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/human-brief-outcome-items.sql"
_PIN = "1ce777da8adf66a1526309756d45f4f32d462be5191eb0c9877b83fa67f39cb5"
_ENTRY = "_read_outcome_brief_typed_items_v1"
_CALL = text(f"SELECT i.* FROM dayu_platform.{_ENTRY}({ingress._CUT_ARGS}) i")
_STATE = text("""
    SELECT s.snapshot_state,s.row_version FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version)
         =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version)
""")
_COUNT = text("""
    SELECT count(*) FROM dayu_platform.human_decision_brief_input_items i
    WHERE (i.tenant_id,i.outcome_snapshot_id,i.outcome_snapshot_version)
         =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version)
""")
_INVALID = "OUTCOME_BRIEF_SOURCE_UNIVERSE_INVALID"


def _capture(conn: Connection, keys: Row) -> list[Row]:
    """读取 owner 私有源投影并交还当前隔离管理员。"""
    conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
    result = [dict(r) for r in conn.execute(_CALL, keys).mappings()]
    conn.exec_driver_sql("RESET ROLE")
    return result


def test_review_typed_sources_require_exact_sealed_common_and_leave_q72_untouched(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """真实 O15 父链与合成 Q53 封存测试隔离投影、空写入与缺集回滚。"""
    admin, app = shadow_v6_candidate_pg
    ingress.deployment._install(admin)
    unit = settlement._seed_obligation(admin, full_history=True)
    three._seed_peer_portfolios(admin, unit)
    tenant = {"tenant": unit["tenant_id"]}
    with admin.begin() as conn:
        v6._tenant(conn, tenant)
        ingress.install_common_outcome_cut_fixture(conn)
        conn.exec_driver_sql(f"""
            GRANT UPDATE (economic_state,closed_at,continuation_sha256,{ingress.settlement._LAST_EFFECT})
                ON dayu_platform.shadow_settlement_obligations TO {v6._OWNER};
            GRANT UPDATE (settled_quantity,projection_sha256,{ingress.settlement._LAST_EFFECT})
                ON dayu_platform.shadow_position_lots TO {v6._OWNER};
            GRANT UPDATE (closed_at) ON dayu_platform.unit_arm_continuation_checkpoints TO {v6._OWNER};
        """)
        source = codec._pinned(_SQL, _PIN)
        assert sha256(source).hexdigest() == _PIN
        conn.exec_driver_sql(source.decode(), execution_options=archive._NO_PARAMETERS)
        assert settlement._settle(conn, unit)

    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with rr.begin() as conn:
        v6._tenant(conn, tenant)
        experiment = {key: unit[key] for key in three._EXPERIMENT}
        boundary, arms, stamp = three._seal_fixture_cut(
            conn, experiment, unit, ordinals=(4, 1, 1), tail_kinds=("T1_RELEASE", "OPENING", "OPENING"),
            post_settlement=True, forward_count=1,
        )
        keys = {**boundary, "tenant": unit["tenant_id"]}
        with pytest.raises(DBAPIError) as unsealed, conn.begin_nested():
            _capture(conn, keys)
        o44._assert_rejection(unsealed.value, "23514", _INVALID)
        review._seal_common(conn, boundary, unit, arms, stamp)
        # Add valid typed Q59 fixture rows before invoking the source-reader test.
        final._stage_metrics(conn, keys, stamp)
        assert conn.execute(text("""
            UPDATE dayu_platform.common_outcome_snapshots
            SET expected_calibration_metric_count=2,calibration_metric_manifest_root_sha256=:root
            WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
        """), {**keys, "root": sha256(b"synthetic Q59 fixture population").hexdigest()}).rowcount == 1
        assert conn.execute(_STATE, keys).one() == ("SEALED", 2)
        retained = _capture(conn, keys)
        assert conn.execute(_COUNT, keys).scalar_one() == 0

    v6._assert_rejected(app, _CALL, keys, "42501", f"permission denied for function {_ENTRY}")
    assert Counter(row["source_kind"] for row in retained) == {
        "PORTFOLIO_OUTCOME": 3, "UNIT_OUTCOME": 3, "PAIR_COMPARISON": 3, "CALIBRATION": 2,
        "COST_SET": 1, "POLICY_SNAPSHOT": 1,
    }
    assert len({row["source_sha256"] for row in retained}) == len(retained)
    assert [row["po_arm_code"] for row in retained if row["source_kind"] == "PORTFOLIO_OUTCOME"] == ["Q0", "A1", "A2"]
    assert [row["cal_metric_code"] for row in retained if row["source_kind"] == "CALIBRATION"] == [
        "ABSTENTION_PPM", "COVERAGE_PPM",
    ]
    families = {
        "PORTFOLIO_OUTCOME": "po_", "UNIT_OUTCOME": "uo_", "PAIR_COMPARISON": "pd_",
        "CALIBRATION": "cal_", "COST_SET": "", "POLICY_SNAPSHOT": "ps_",
    }
    for row in retained:
        assert all(row[name] is None for name in (
            "brief_input_id", "brief_input_version", "brief_input_sha256", "input_item_ordinal",
            "input_item_sha256", "created_at",
        ))
        selected = families[str(row["source_kind"])]
        for prefix in ("po_", "uo_", "pd_", "cal_", "ci_", "oc_", "ps_", "ac_", "si_", "bs_"):
            assert any(value is not None for key, value in row.items() if key.startswith(prefix)) == (prefix == selected)
    with rr.begin() as conn:
        v6._tenant(conn, keys)
        assert _capture(conn, keys) == retained
        with pytest.raises(DBAPIError) as foreign, conn.begin_nested():
            _capture(conn, {**keys, "outcome_snapshot_sha256": "0" * 64})
        o44._assert_rejection(foreign.value, "23514", _INVALID)
        with conn.begin_nested() as incomplete:
            assert conn.execute(text("""
                DELETE FROM dayu_platform.pair_deltas WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
            """), keys).rowcount == 3
            with pytest.raises(DBAPIError) as missing, conn.begin_nested():
                _capture(conn, keys)
            o44._assert_rejection(missing.value, "23514", _INVALID)
            incomplete.rollback()
        assert _capture(conn, keys) == retained
        assert conn.execute(_COUNT, keys).scalar_one() == 0
