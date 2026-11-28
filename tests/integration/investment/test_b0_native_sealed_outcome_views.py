"""在完整原生 P1 上复验冻结的六个封存视图。"""

from datetime import datetime
from hashlib import sha256
from uuid import uuid4

import pytest
from psycopg.errors import InsufficientPrivilege
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_buy_fill_review_same_cut as public_cut
from tests.integration.investment import test_b0_common_forward_missing as forward
from tests.integration.investment import test_b0_common_outcome_coverage as coverage
from tests.integration.investment import test_b0_common_outcome_cut as cut_owner
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_cut_sealed_metrics_persistence as single
from tests.integration.investment import test_b0_human_review_same_cut as review
from tests.integration.investment import test_b0_no_effect_observation as peer_observation
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_peer_no_effect as peer_owner
from tests.integration.investment import test_b0_provider_operation_c1_compat as billing
from tests.integration.investment import test_b0_same_unit_peer_veto as peer
from tests.integration.investment import test_b0_sealed_outcome_views as literal
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment import test_b0_three_arm_terminal_outcome as terminal
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_COUNTS = (3, 3, 3, 1, 3, 2)
_AUDIT_MODE = text("""
    SELECT r.rolbypassrls FROM pg_catalog.pg_roles r WHERE r.rolname=current_user
""")
_MEMBER_DIGESTS = (
    ("portfolio_snapshot", "shadow_portfolio_snapshots", "portfolio_snapshot_sha256"),
    ("portfolio_outcome", "portfolio_outcomes", "outcome_sha256"),
    ("unit_outcome", "unit_outcomes", "outcome_sha256"),
    ("label", "assessment_correctness_labels", "label_sha256"),
    ("pair_comparison", "pair_deltas", "comparison_sha256"),
    ("calibration_metric", "assessment_calibration_metrics", "metric_sha256"),
    ("forward_snapshot", "common_forward_return_snapshots", "forward_snapshot_sha256"),
)
_FILTER = "tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id"
_NATIVE_FORWARD = text(
    f"SELECT f.* FROM dayu_platform._seal_common_forward_return_snapshot_v1({forward._CALL_ARGS}) f"
)


def _install_literal_views(conn: Connection) -> None:
    """重用已采用且固定摘要的原视图、Q55 单列修订及同一 ACL。"""
    views_name, views_pin = literal._FILES[1]
    acl_name, acl_pin = literal._FILES[2]
    views = codec._pinned(literal._FIXTURE / views_name, views_pin)
    acl = codec._pinned(literal._FIXTURE / acl_name, acl_pin)
    corrected_q55 = views.split(b"\n\n")[1] + b"\n"
    assert sha256(corrected_q55).hexdigest() == "407376174520d9c13999bb2e5a2593f49799ca4ae4fe37ba4a88f3e040fbeeb7"
    original = (views + b"\n" + acl).replace(b",c.cost_set_state", b"", 1)
    assert sha256(original).hexdigest() == "414eb76c48e3acfad7697ddf42f5503c00d0370af97b53be4007143a47ca05f4"
    for sql in (views, acl):
        conn.exec_driver_sql(sql.decode(), execution_options=archive._NO_PARAMETERS)
    for child in literal._CHILDREN:
        literal._assert_view_acl(conn, child, f"dayu_platform.sealed_{child}_v1")


def _read_child_counts(conn: Connection, *, sealed_views: bool) -> tuple[int, ...]:
    """以当前角色扫描六个固定关系，不以测试查询自行加租户过滤。"""
    return tuple(
        conn.exec_driver_sql(
            f"SELECT count(*) FROM dayu_platform.{f'sealed_{child}_v1' if sealed_views else child}"
        ).scalar_one()
        for child in literal._CHILDREN
    )


def _assert_app_has_no_base_reads(conn: Connection) -> None:
    """实际尝试每个基础表和目录权限，保证应用权限全部收口到视图。"""
    for name in (literal._PARENT, *literal._CHILDREN):
        with pytest.raises(DBAPIError) as hidden, conn.begin_nested():
            conn.exec_driver_sql(f"SELECT tenant_id FROM dayu_platform.{name}")
        assert isinstance(hidden.value.orig, InsufficientPrivilege)
        assert conn.execute(text("""
            SELECT pg_catalog.has_any_column_privilege(current_user,:relation,'SELECT')
        """), {"relation": f"dayu_platform.{name}"}).scalar_one() is False


def _approve_fixture_visibility(conn: Connection, keys: Row) -> None:
    """测试专用 SEALED 正例，权限回归不调用尚未开放的最终业务封存。"""
    manifests: Row = {}
    for label, relation, column in _MEMBER_DIGESTS:
        hashes = conn.execute(
            text(f"SELECT {column} FROM dayu_platform.{relation} WHERE {_FILTER} ORDER BY {column}"), keys,
        ).scalars().all()
        manifests[f"{label}_manifest_root_sha256"] = three._digest(
            f"FIXTURE_NATIVE_VIEW_VISIBILITY_{label}", codec._canonical(list(hashes)),
        )
    conn.exec_driver_sql("ALTER TABLE dayu_platform.common_outcome_snapshots DISABLE TRIGGER outcome_snapshot_state_guard_v1")
    assignments = ", ".join(f"{name}=:{name}" for name in manifests)
    assert conn.execute(text(f"""
        UPDATE dayu_platform.common_outcome_snapshots
        SET {assignments}, snapshot_state='SEALED', sealed_at=pg_catalog.clock_timestamp(), row_version=2
        WHERE {_FILTER} AND snapshot_state='CUT_SEALED' AND row_version=1
    """), {**keys, **manifests}).rowcount == 1
    conn.exec_driver_sql("ALTER TABLE dayu_platform.common_outcome_snapshots ENABLE ALWAYS TRIGGER outcome_snapshot_state_guard_v1")


def _native_cut(admin: Engine, app: Engine, patch: pytest.MonkeyPatch) -> Row:
    """用真实 O33 创建 CUT_SEALED 并填充全部六种原生子表。"""
    unit, claim, assessment, peers = peer.prepare_peer_no_effect(admin, app, patch)
    public_cut._settle_buy(admin, app, unit, claim)
    with admin.begin() as conn:
        final._install_final(conn)
        final._install_label(conn)
        coverage.install_outcome_coverage_fixture(conn)
        peer_owner.install_peer_no_effect_fixture(conn)
        conn.exec_driver_sql(
            codec._pinned(peer_observation._SOURCE, peer_observation._SHA).decode(),
            execution_options=archive._NO_PARAMETERS,
        )
        peer_checkpoints = {}
        for source in peers:
            arm = source.scope["arm_code"]
            checkpoint = peer_owner.commit_peer_no_effect(conn, source.proposal)["checkpoint"]
            assert isinstance(arm, str) and isinstance(checkpoint, dict)
            peer_checkpoints[arm] = checkpoint

    def cost_at_cut(conn: Connection, experiment: Row, stamp: datetime, xid: int) -> Row:
        """复用同一原 PRIMARY 成本历史。"""
        assert terminal._fields(assessment.resolution, three._EXPERIMENT) == experiment
        return terminal._fields(
            billing.seal_prepared_sent_cost_fixture(conn, assessment.resolution, stamp, xid),
            (*single._COST_KEY, "cost_set_sha256"),
        )

    with admin.begin() as conn:
        boundary, window_end, _ = cut_owner.make_draft_in_transaction(
            conn, unit, cost_at_cut=cost_at_cut, forward_count=1,
        )
        assert conn.execute(text(f"""
            UPDATE dayu_platform.common_outcome_snapshots
            SET expected_label_count=1,expected_calibration_metric_count=2
            WHERE {_FILTER} AND snapshot_state='DRAFT'
        """), boundary).rowcount == 1
        forward.bind_forward_fixture(conn, {**boundary, **terminal._fields(unit, terminal._UNIT)})
    keys = {**boundary, **terminal._fields(unit, terminal._UNIT), "tenant": unit["tenant_id"]}
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, keys)
        cuts = cut_owner.owner_cut_rows(conn, keys)
        assert [cut["economic_commit_ordinal"] for cut in cuts] == [4, 2, 2]
        stamp = cuts[0]["cut_observed_at"]
        assert isinstance(stamp, datetime)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert conn.execute(_NATIVE_FORWARD, keys).mappings().one()["missing_reason"] == "FORWARD_SOURCE_ABSENT"
        conn.exec_driver_sql("RESET ROLE")
        marks = final._value_native_peers(conn, boundary, unit, cuts, public_cut._durable_mark(conn, claim))
        times = public_cut._actual_grid(conn, cuts[0], window_end)
        units = final._stage_without_pairs(
            conn, boundary, unit, cuts, stamp, valuations=marks, point_times=times, valuation_end=window_end,
            peer_checkpoints=peer_checkpoints,
        )
        review._pair_rows(conn, boundary, units, stamp)
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            assert conn.execute(final._LABEL, keys).mappings().one()["label"] == "MISSING"
            assert len(conn.execute(final._CALIBRATION, keys).all()) == 2
    return keys


def test_frozen_sealed_views_on_native_o33_cut_and_derived_rows(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """原生表下覆盖 app 正负读取、真实 CUT 边界、审计 BYPASSRLS。"""
    admin, app = shadow_v6_candidate_pg
    keys = _native_cut(admin, app, monkeypatch)
    with admin.begin() as conn:
        _install_literal_views(conn)
        state = conn.execute(cut_owner._HEAD, keys).one()
        assert state[:2] == ("CUT_SEALED", 1)
        assert _read_child_counts(conn, sealed_views=False) == _COUNTS
        conn.exec_driver_sql("SET LOCAL ROLE dayu_platform_audit")
        assert conn.execute(_AUDIT_MODE).scalar_one() is True
        assert _read_child_counts(conn, sealed_views=False) == _COUNTS
        assert conn.execute(cut_owner._HEAD, keys).one() == state
        conn.exec_driver_sql("RESET ROLE")

    with app.begin() as conn:
        assert conn.exec_driver_sql("SELECT NULLIF(current_setting('app.tenant_id',true),'')").scalar_one() is None
        _assert_app_has_no_base_reads(conn)
        v6._tenant(conn, keys)
        assert _read_child_counts(conn, sealed_views=True) == (0,) * 6
    with admin.begin() as conn:
        _approve_fixture_visibility(conn, keys)
        assert conn.execute(cut_owner._HEAD, keys).one()[:2] == ("SEALED", 2)
    app.dispose()
    with app.begin() as conn:
        assert conn.exec_driver_sql("SELECT NULLIF(current_setting('app.tenant_id',true),'')").scalar_one() is None
        assert _read_child_counts(conn, sealed_views=True) == (0,) * 6
        v6._tenant(conn, {**keys, "tenant": uuid4()})
        assert _read_child_counts(conn, sealed_views=True) == (0,) * 6
        v6._tenant(conn, keys)
        assert _read_child_counts(conn, sealed_views=True) == _COUNTS
        _assert_app_has_no_base_reads(conn)
        for child in literal._CHILDREN:
            tenant_snapshot = conn.exec_driver_sql(f"""
                SELECT DISTINCT tenant_id,outcome_snapshot_id FROM dayu_platform.sealed_{child}_v1
            """).one()
            assert tuple(tenant_snapshot) == (keys["tenant_id"], keys["outcome_snapshot_id"])
        assert conn.exec_driver_sql("""
            SELECT DISTINCT cost_set_state FROM dayu_platform.sealed_portfolio_outcomes_v1
        """).scalar_one() == "SEALED"
