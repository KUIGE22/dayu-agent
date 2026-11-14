"""从隔离原生成本链核对同一简报截点的账单状态。"""

from datetime import datetime
from functools import partial
from pathlib import Path

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_buy_fill_review_same_cut as execution
from tests.integration.investment import test_b0_common_outcome_cut as cuts
from tests.integration.investment import test_b0_common_outcome_held_valuation as held
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_portfolio_outcome_cash as arm_cost
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/human-brief-billing-items.sql"
_PIN = "8c21cef0f1c613bd8e9ee1a315cd3d15b661a48bcc38a2a9f75fdfbe95dd26b1"
_ENTRY = "_read_brief_billing_items_v1"
_READ = text(f"SELECT b.* FROM dayu_platform.{_ENTRY}({cuts._CUT_ARGS}) b")
_INVALID = "OUTCOME_BRIEF_BILLING_SOURCE_INVALID"


def install_brief_billing_fixture(conn: Connection) -> None:
    """安装固定摘要，费用摘要和账单编解码器通过既有依赖提供。"""
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def test_billing_items_use_one_exact_sent_cost_resolution_and_unavailable_receipt(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """用合成已发送者和真实账本截点核对 Q51/Q52 后缀及只读重放。"""
    admin, app = shadow_v6_candidate_pg
    execution._install_lanes(admin)
    unit, _ = execution._fill_buy(admin, app, monkeypatch)
    three._seed_peer_portfolios(admin, unit)
    resolution = execution._prepare_sent_cost(admin, app, unit)
    with admin.begin() as conn:
        source_name, pin = arm_cost._SOURCES[0]
        conn.exec_driver_sql(codec._pinned(_SQL.with_name(source_name), pin).decode(),
                             execution_options=archive._NO_PARAMETERS)
        install_brief_billing_fixture(conn)
    draft, _, _ = cuts.make_draft(admin, unit, cost_at_cut=partial(held._seal_cost, resolution))
    keys = {**draft, "tenant": unit["tenant_id"]}
    v6._assert_rejected(app, _READ, keys, "42501", f"permission denied for function {_ENTRY}")

    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with rr.begin() as conn:
        v6._tenant(conn, keys)
        real_cuts = cuts.owner_cut_rows(conn, keys)
        assert len(real_cuts) == 3
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        with pytest.raises(DBAPIError) as staged, conn.begin_nested():
            conn.execute(_READ, keys).all()
        o44._assert_rejection(staged.value, "23514", _INVALID)
        conn.exec_driver_sql("RESET ROLE")
        # This test owns typed evidence only. It supplies a synthetic Q53 final seal.
        stamp = real_cuts[0]["cut_observed_at"]
        assert isinstance(stamp, datetime)
        assert conn.execute(text("""
            UPDATE dayu_platform.common_outcome_snapshots
            SET snapshot_state='SEALED',row_version=2,sealed_at=:stamp,
                portfolio_snapshot_manifest_root_sha256=:root,portfolio_outcome_manifest_root_sha256=:root,
                unit_outcome_manifest_root_sha256=:root,forward_snapshot_manifest_root_sha256=:root,
                label_manifest_root_sha256=:root,pair_comparison_manifest_root_sha256=:root,
                calibration_metric_manifest_root_sha256=:root
            WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
        """), {**keys, "stamp": stamp, "root": "a" * 64}).rowcount == 1
    with rr.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, keys)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        actual = dict(conn.execute(_READ, keys).mappings().one())
        assert actual["source_kind"] == "BILLING_STATUS"
        assert actual["bs_effective_cost_basis"] == "MAX" and actual["bs_billing_status"] == "UNAVAILABLE"
        for target, original in (
            ("bs_invocation_id", "invocation_id"), ("bs_cost_resolution_id", "cost_resolution_id"),
            ("bs_cost_resolution_sha256", "cost_resolution_sha256"), ("bs_match_sha256", "billing_source_sha256"),
            ("bs_bill_match_generation", "billing_source_generation"),
        ):
            assert actual[target] == resolution[original]
        assert actual["source_sha256"] != actual["bs_match_sha256"]
        assert all(actual[column] is None for column in ("brief_input_id", "input_item_ordinal", "input_item_sha256"))
        with pytest.raises(DBAPIError) as wrong, conn.begin_nested():
            conn.execute(_READ, {**keys, "outcome_snapshot_sha256": "0" * 64}).all()
        o44._assert_rejection(wrong.value, "23514", _INVALID)
    with rr.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, keys)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert dict(conn.execute(_READ, keys).mappings().one()) == actual
