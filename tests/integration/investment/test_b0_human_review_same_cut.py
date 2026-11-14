"""在隔离 P1 实库把原 O15 的结算截面接到可重放的人工确认。"""

from collections.abc import Callable, Mapping
from datetime import datetime
from hashlib import sha256
from secrets import token_urlsafe
from uuid import UUID, uuid4

import pytest
from psycopg.errors import ForeignKeyViolation
from sqlalchemy import Connection, Engine, PoolProxiedConnection, create_engine, event, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import NullPool

from dayu.investment.domain.evidence import JsonValue, canonical_json_bytes
from dayu.investment.domain.portfolio_performance import PortfolioMetricInputsV1, compute_portfolio_metrics_v1
from tests.integration.investment import test_b0_cut_sealed_metrics_persistence as single
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_planner_bytes as pins
from tests.integration.investment import test_b0_outcome_ledger_cut_readback as ledger
from tests.integration.investment import test_b0_same_cut_portfolio_metrics as metrics
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_shadow_human_review_action as review
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment import test_b0_three_arm_terminal_outcome as terminal
from tests.integration.investment.native_model_cost_set import empty_cost_set_rows, install_cost_set_guard, read_empty_cost_set
from tests.integration.investment.test_b0_o15_replay_runtime import (
    _assert_committed_settlement,
    _seed_obligation,
    _settle,
    normal_settlement_pg as normal_settlement_pg,
)
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar, _add_grant

pytestmark = pytest.mark.integration

_Row = dict[str, SqlScalar]
_ITEM = "human_decision_brief_input_items"
_SNAPSHOT = "common_outcome_snapshots"
_UNIT = terminal._UNIT
_PO_KEYS = (*terminal._ARM, *terminal._PORTFOLIO, "outcome_sha256")
_UO_KEYS = (*_UNIT[4:], *terminal._ARM, "outcome_sha256")
_POLICY_KEYS = ("policy_snapshot_id", "policy_snapshot_version", "policy_snapshot_sha256")
_POLICY_WINDOW = tuple(name for name in ledger._WINDOW if name not in {"observation_start_at", "observation_end_at"})
_COMMON = (*ledger._BOUNDARY, *_POLICY_WINDOW, "return_observation_start_at", "return_observation_end_at")
_FILTER = "tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id"
_FK = "fk_brief_item_portfolio_outcome"
_ACK_LOSS = "synthetic same-cut review acknowledgement loss"
_LOGIN = "shadow_cut_review_fixture"
_PASSWORD = "only-for-disposable-shadow-cut-postgres"
_ITEM_COUNTERS = (
    "portfolio_outcome", "unit_outcome", "pair_delta", "calibration", "cost_set", "continuation_incident",
    "open_continuation", "policy_snapshot", "assessment_claim", "safety_incident", "billing_status",
)


def _empty_cost_at_cut(conn: Connection, experiment: _Row, stamp: datetime, xid: int) -> _Row:
    """用原生创世和 Q70 守卫写入同一截面的零调用成本集，返回原生父键。"""
    cut, cost = empty_cost_set_rows(conn, experiment, stamp, xid)
    single._insert(conn, "model_cost_knowledge_cuts", cut)
    single._insert(conn, "model_cost_sets", cost)
    return terminal._fields(cost, (*single._COST_KEY, "cost_set_sha256"))


def _insert(conn: Connection, table: str, row: _Row) -> None:
    """向本用例固定的夹具表写入已绑定行；原生 FK 错误向外传播。"""
    assert table in {terminal._CHECKPOINT, terminal._OBSERVATION, terminal._OUTCOME, "pair_deltas", _ITEM}
    names = ", ".join(row)
    values = ", ".join(f":{key}" for key in row)
    conn.execute(text(f"INSERT INTO dayu_platform.{table} ({names}) VALUES ({values})"), row)


def _peer_missing_outcome(conn: Connection, boundary: _Row, q0: _Row, cut: _Row, stamp: datetime) -> _Row:
    """为只有开仓的合成对照臂固定显式缺失，保留原生终态观察的物理父键。"""
    scope = {**terminal._fields(q0, _UNIT), **terminal._fields(cut, (*terminal._ARM, *terminal._PORTFOLIO))}
    window = conn.execute(text(f"""
        SELECT execution_window_id FROM dayu_platform.quant_decision_slots
        WHERE {' AND '.join(f'{key}=:{key}' for key in (*_UNIT, *terminal._ARM))}
    """), scope).scalar_one_or_none()
    checkpoint: _Row = {
        **scope, "checkpoint_id": uuid4(), "checkpoint_version": 1,
        "execution_window_id": q0["execution_window_id"] if window is None else window, "state": "NO_EFFECT_CLOSED",
        "supersession_version": 0, "row_version": 0, "created_at": stamp, "closed_at": stamp,
    }
    checkpoint["checkpoint_sha256"] = three._row_digest("REVIEW_FIXTURE_CHECKPOINT", checkpoint)
    _insert(conn, terminal._CHECKPOINT, checkpoint)
    return terminal._write_observation(conn, {**checkpoint, "failure_code": None}, stamp)


def _pair_rows(conn: Connection, boundary: _Row, units: list[_Row], stamp: datetime) -> list[_Row]:
    """从三个显式缺失的单位结果保留完整三组比较；原生父键失配时拒绝。"""
    pairs: list[_Row] = []
    assert all(row["itt_state"] == "OUTCOME_MISSING" and row["realized_metric_ppm"] is None for row in units)
    for left, right in ((units[0], units[1]), (units[0], units[2]), (units[1], units[2])):
        pair: _Row = {
            **terminal._fields(boundary, ledger._BOUNDARY), **terminal._fields(left, _UNIT),
            **terminal._fields(left, (*terminal._ARM, "outcome_sha256", "itt_state"), "left_"),
            **terminal._fields(right, (*terminal._ARM, "outcome_sha256", "itt_state"), "right_"),
            "algorithm_version": 1, "input_manifest_sha256": three._digest(
                "REVIEW_FIXTURE_PAIR_INPUT", canonical_json_bytes([str(left["outcome_sha256"]), str(right["outcome_sha256"])]),
            ),
            "metric_code": "REALIZED_METRIC_PPM", "comparison_state": "BOTH_MISSING",
            "missing_reason": "BOTH_MISSING", "created_at": stamp,
        }
        pair["comparison_sha256"] = three._row_digest("REVIEW_FIXTURE_PAIR", pair)
        _insert(conn, "pair_deltas", pair)
        pairs.append(pair)
    return pairs


def _seal_common(
    conn: Connection, boundary: _Row, unit: _Row, cuts: list[_Row], stamp: datetime, *,
    terminal_scopes: Mapping[str, _Row] | None = None,
    valuations: tuple[PortfolioMetricInputsV1, ...] | None = None,
    observe_settled: Callable[[Connection, _Row, _Row], _Row] | None = None,
    point_times: tuple[datetime, ...] | None = None,
    valuation_end: datetime | None = None,
) -> None:
    """封存共同截面，已结算臂使用原 O15 终态，其他臂使用显式缺失夹具。"""
    scopes = {"Q0": unit} if terminal_scopes is None else terminal_scopes
    points = three._valuations(conn, unit, cuts) if valuations is None else valuations
    for cut, inputs in zip(cuts, points, strict=True):
        result = compute_portfolio_metrics_v1(inputs, limits=metrics._LIMITS)
        three._write_metrics(
            conn, boundary, cut, inputs, result, valuation_end or stamp,
            foreign_cut=None, point_times=point_times,
        )
    eligibility = dict(conn.execute(text(f"""
        SELECT {', '.join(terminal._ELIGIBILITY)} FROM dayu_platform.quant_experiment_units
        WHERE {' AND '.join(f'{key}=:{key}' for key in _UNIT)} FOR UPDATE
    """), unit).mappings().one())
    assert eligibility["eligibility_result"] == "ELIGIBLE"
    terminal._write_forward_absence(conn, boundary, unit, stamp)
    units: list[_Row] = []
    for cut in cuts:
        arm = cut["arm_code"]
        assert isinstance(arm, str)
        if arm in scopes:
            checkpoint = terminal._lock_settled_checkpoint(conn, scopes[arm], cut)
            observation = (
                terminal._write_observation(conn, checkpoint, stamp)
                if observe_settled is None else observe_settled(conn, cut, checkpoint)
            )
            state = "SETTLED"
        else:
            # Each arm retains its own decision-slot window under the shared unit.
            observation = _peer_missing_outcome(conn, boundary, unit, cut, stamp)
            state = "NO_EFFECT_CLOSED"
        units.append(terminal._write_unit_outcome(conn, boundary, observation, eligibility, expected_state=state))
    _pair_rows(conn, boundary, units, stamp)
    manifests: _Row = {}
    for key, relation, digest, count in (
        ("portfolio_snapshot", "shadow_portfolio_snapshots", "portfolio_snapshot_sha256", 3),
        ("portfolio_outcome", "portfolio_outcomes", "outcome_sha256", 3),
        ("unit_outcome", "unit_outcomes", "outcome_sha256", 3),
        ("forward_snapshot", "common_forward_return_snapshots", "forward_snapshot_sha256", 1),
        ("pair_comparison", "pair_deltas", "comparison_sha256", 3),
        ("label", "assessment_correctness_labels", "label_sha256", 0),
        ("calibration_metric", "assessment_calibration_metrics", "metric_sha256", 0),
    ):
        rows = conn.execute(text(f"SELECT {digest} FROM dayu_platform.{relation} WHERE {_FILTER}"), boundary).scalars().all()
        assert len(rows) == count
        manifests[f"{key}_manifest_root_sha256"] = three._digest("REVIEW_FIXTURE_" + key, canonical_json_bytes(sorted(rows)))
    assignments = ", ".join(f"{key}=:{key}" for key in manifests)
    assert conn.execute(text(f"""
        UPDATE dayu_platform.{_SNAPSHOT} SET {assignments}, snapshot_state='SEALED', sealed_at=:stamp, row_version=2
        WHERE {_FILTER} AND snapshot_state='CUT_SEALED' AND row_version=1
    """), {**boundary, **manifests, "stamp": stamp}).rowcount == 1


def _brief_items(conn: Connection, common: _Row) -> list[_Row]:
    """从固定截面读三臂指标、显式缺失、比较、政策和成本，返回原生类型键。"""
    items: list[_Row] = []
    for relation, source, columns, prefix in (
        ("portfolio_outcomes", "PORTFOLIO_OUTCOME", _PO_KEYS, "po_"),
        ("unit_outcomes", "UNIT_OUTCOME", _UO_KEYS, "uo_"),
        ("pair_deltas", "PAIR_COMPARISON", (*_UNIT[4:], "left_arm_id", "left_arm_code", "right_arm_id",
            "right_arm_code", "metric_code", "comparison_state", "missing_reason", "comparison_sha256"), "pd_"),
    ):
        rows = conn.execute(text(f"""
            SELECT {', '.join(columns)} FROM dayu_platform.{relation} WHERE {_FILTER} ORDER BY {columns[-1]}
        """), common).mappings().all()
        assert len(rows) == 3
        for row in rows:
            items.append({"source_kind": source, "source_sha256": row[columns[-1]],
                          **{prefix + name: row[name] for name in columns}})
    items.append({"source_kind": "COST_SET", "source_sha256": common["cost_set_sha256"]})
    items.append({"source_kind": "POLICY_SNAPSHOT", "source_sha256": common["policy_snapshot_sha256"],
                  **terminal._fields(common, _POLICY_KEYS, "ps_")})
    items.extend(_billing_items(conn, common))
    return items


def _billing_items(conn: Connection, common: _Row) -> list[_Row]:
    """只披露共同成本集实际选中的已发送费用及精确账单代。"""
    return [dict(row) for row in conn.execute(text(f"""
        SELECT DISTINCT 'BILLING_STATUS' AS source_kind, b.match_sha256 AS source_sha256,
               b.invocation_id AS bs_invocation_id, b.invocation_version AS bs_invocation_version,
               b.intent_sha256 AS bs_invocation_intent_sha256,
               r.cost_resolution_id AS bs_cost_resolution_id, r.cost_resolution_version AS bs_cost_resolution_version,
               r.cost_resolution_sha256 AS bs_cost_resolution_sha256, r.effective_cost_basis AS bs_effective_cost_basis,
               b.billing_status AS bs_billing_status, b.bill_match_generation AS bs_bill_match_generation,
               b.match_id AS bs_match_id, b.match_version AS bs_match_version, b.match_sha256 AS bs_match_sha256
        FROM dayu_platform.common_outcome_snapshots q
        JOIN dayu_platform.model_cost_set_entries e USING ({', '.join((
            *three._EXPERIMENT, *single._COST_KEY, 'cost_set_sha256', 'cost_set_state',
        ))})
        JOIN dayu_platform.model_invocation_cost_resolutions r USING (
            tenant_id, experiment_id, experiment_version, experiment_config_sha256,
            invocation_id, invocation_version, intent_sha256,
            cost_resolution_id, cost_resolution_version, cost_resolution_sha256,
            cost_knowledge_commit_ordinal, cost_knowledge_manifest_root_sha256, cost_knowledge_commit_sha256
        )
        JOIN dayu_platform.provider_bill_matches b
          ON (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
              b.invocation_id,b.invocation_version,b.intent_sha256,
              b.bill_match_generation,b.match_id,b.match_version,b.match_sha256,b.billing_status)
           = (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,
              r.invocation_id,r.invocation_version,r.intent_sha256,
              r.billing_source_generation,r.billing_source_id,r.billing_source_version,
              r.billing_source_sha256,r.billing_status)
        WHERE q.tenant_id=:tenant_id AND q.outcome_snapshot_id=:outcome_snapshot_id
          AND q.outcome_snapshot_version=:outcome_snapshot_version AND q.outcome_snapshot_sha256=:outcome_snapshot_sha256
        ORDER BY bs_invocation_id, bs_invocation_version, bs_bill_match_generation
    """), common).mappings()]


def _seal_brief_inputs(conn: Connection, boundary: _Row, stamp: datetime) -> tuple[_Row, _Row]:
    """构造 Q68/Q72 的合成封存夹具，逐条使用已提交的真实截面父键。"""
    common = dict(conn.execute(text(f"""
        SELECT {', '.join(_COMMON)} FROM dayu_platform.{_SNAPSHOT} WHERE {_FILTER} AND snapshot_state='SEALED'
    """), boundary).mappings().one())
    event_head = dict(conn.execute(text(f"""
        SELECT e.event_ordinal, e.event_sha256, e.knowledge_commit_ordinal,
               e.knowledge_manifest_root_sha256, e.knowledge_commit_sha256
        FROM dayu_platform.settlement_knowledge_heads h
        JOIN dayu_platform.shadow_settlement_obligation_events e USING ({', '.join(three._EXPERIMENT)})
        WHERE {three._EXPERIMENT_FILTER}
          AND ROW(e.knowledge_commit_ordinal, e.knowledge_manifest_root_sha256, e.knowledge_commit_sha256)
              = ROW(h.head_knowledge_commit_ordinal, h.head_knowledge_manifest_root_sha256, h.head_knowledge_commit_sha256)
    """), boundary).mappings().one())
    assert event_head["knowledge_commit_ordinal"] == 4 and event_head["event_ordinal"] == 3
    incident: _Row = {"incident_commit_ordinal": 0, "incident_manifest_root_sha256": review._digest("same-cut-incidents"),
                      "incident_commit_sha256": review._digest("same-cut-incident-genesis")}
    review._insert(conn, "human_decision_safety_incident_commits", {
        **terminal._fields(common, three._EXPERIMENT), **incident, "created_at": stamp,
    })
    items = _brief_items(conn, common)
    counts: dict[str, int] = dict.fromkeys(_ITEM_COUNTERS, 0)
    for item in items:
        kind = item["source_kind"]
        assert isinstance(kind, str)
        counter = "pair_delta" if kind == "PAIR_COMPARISON" else kind.lower()
        counts[counter] += 1
    item_hashes: list[JsonValue] = [three._row_digest("REVIEW_FIXTURE_ITEM", item) for item in items]
    base: _Row = {
        **common, **incident, **terminal._fields(event_head, ("knowledge_commit_ordinal", "knowledge_manifest_root_sha256",
                                                            "knowledge_commit_sha256")),
        "last_observed_event_ordinal": event_head["event_ordinal"],
        "last_observed_event_manifest_root_sha256": three._digest("REVIEW_FIXTURE_EVENTS", str(event_head["event_sha256"])),
        "settlement_observation_cutoff_at": stamp,
        **{f"{name}_item_count": count for name, count in counts.items()},
        "expected_item_count": len(items), "created_at": stamp,
        "item_manifest_root_sha256": three._digest("REVIEW_FIXTURE_ITEMS", canonical_json_bytes(item_hashes)),
    }
    target = {"brief_input_id": uuid4(), "brief_input_version": 1, "brief_input_sha256": three._row_digest("REVIEW_FIXTURE", base)}
    draft = {"brief_input_id": uuid4(), "brief_input_version": 2, "brief_input_sha256": review._digest("same-cut-draft")}
    for brief in (target, draft):
        review._insert(conn, review._REVIEW_TARGET, {**base, **brief, "state": "DRAFT", "row_version": 0})
    for ordinal, (item, digest) in enumerate(zip(items, item_hashes, strict=True)):
        row = {**common, **target, **item, "input_item_ordinal": ordinal, "input_item_sha256": digest,
               "cost_set_state": "SEALED", "created_at": stamp}
        if ordinal == 0:
            with pytest.raises(IntegrityError) as rejected, conn.begin_nested():
                _insert(conn, _ITEM, {**row, "po_outcome_sha256": review._digest("another-cut-portfolio-outcome")})
            assert isinstance(rejected.value.orig, ForeignKeyViolation)
            assert rejected.value.orig.diag.constraint_name == _FK
        _insert(conn, _ITEM, row)
    assert conn.execute(text(f"""
        UPDATE dayu_platform.{review._REVIEW_TARGET} SET state='SEALED', row_version=1, sealed_at=:stamp
        WHERE tenant_id=:tenant_id AND brief_input_id=:brief_input_id AND state='DRAFT'
    """), {**common, **target, "stamp": stamp}).rowcount == 1
    return target, draft


def _review_actor(conn: Connection, tenant: UUID) -> tuple[_Row, tuple[UUID, ...]]:
    """为独占数据库建立合成 IAM 授权，返回动作参数与其实际身份键。"""
    actor, token, operation = uuid4(), uuid4(), uuid4()
    bearer = token_urlsafe(32).encode()
    keys: _Row = {"tenant": tenant, "actor": actor, "token": token, "operation": operation, "bearer": bearer}
    conn.execute(text("""
        INSERT INTO dayu_platform.users (id, tenant_id, subject, display_name, status)
        VALUES (:actor, :tenant, 'synthetic-same-cut-review', 'Synthetic reviewer', 'active')
    """), keys)
    conn.execute(text("""
        INSERT INTO dayu_platform.api_tokens (id, tenant_id, user_id, name, token_hash, status, expires_at)
        VALUES (:token, :tenant, :actor, 'Synthetic bearer', :digest, 'active', clock_timestamp()+interval '1 hour')
    """), {**keys, "digest": sha256(bearer).hexdigest()})
    grant = _add_grant(conn, tenant, actor, review._ACTION_PERMISSION, 6200)
    return keys, (actor, token, grant.user_role, grant.role, grant.role_permission, grant.permission)


def _install_review(conn: Connection) -> None:
    """安装冻结人工确认入口，并验证其精确父外键。"""
    source = pins._pinned(review._CANDIDATE, review._CANDIDATE_SHA)
    conn.exec_driver_sql(source.decode(), execution_options=archive._NO_PARAMETERS)
    review._assert_target_fk(conn)


def _make_application(admin: Engine) -> Engine:
    """安装冻结鉴权和确认动作，返回非 superuser 的独立应用引擎。"""
    with admin.begin() as conn:
        for name, pin in v6._V6_PINS.items():
            source = archive._archived_sql(f"{v6._V6}/{name}", pin)
            conn.exec_driver_sql(source.decode(), execution_options=archive._NO_PARAMETERS)
        _install_review(conn)
        conn.exec_driver_sql(f"CREATE ROLE {_LOGIN} LOGIN NOINHERIT NOBYPASSRLS PASSWORD '{_PASSWORD}'")
        conn.exec_driver_sql(f"GRANT dayu_platform_app TO {_LOGIN} WITH INHERIT FALSE, SET TRUE, ADMIN FALSE")
    app = create_engine(admin.url.set(username=_LOGIN, password=_PASSWORD), hide_parameters=True, poolclass=NullPool)
    event.listen(app, "begin", v6._assume_app_role)
    return app


def _read_linked_metrics(conn: Connection, params: _Row, boundary: _Row) -> list[tuple[SqlScalar, ...]]:
    """从持久动作经 Q68/Q72 找回同一 Q55、Q85 与 Q53 截面。"""
    boundary_keys = ", ".join(ledger._BOUNDARY)
    return [tuple(row) for row in conn.execute(text(f"""
        SELECT a.actor_id, a.token_id, a.user_role_id, a.role_id, a.role_permission_id, a.permission_id,
               a.action_code, a.recorded_at, b.sealed_at, b.expected_item_count, b.knowledge_commit_ordinal,
               p.arm_code, p.outcome_sha256, p.return_ppm, p.drawdown_ppm,
               c.economic_commit_ordinal, c.last_transaction_economic_commit_ordinal,
               q.snapshot_state, q.cost_set_sha256
        FROM {review._ACTION} a
        JOIN dayu_platform.{review._REVIEW_TARGET} b USING ({', '.join(review._TARGET_KEY)})
        JOIN dayu_platform.{_ITEM} i USING ({', '.join(review._TARGET_KEY)})
        JOIN dayu_platform.{_SNAPSHOT} q USING ({boundary_keys})
        JOIN dayu_platform.portfolio_outcomes p USING ({boundary_keys})
        JOIN dayu_platform.common_outcome_ledger_cuts c USING ({boundary_keys}, {', '.join((*terminal._ARM, *terminal._PORTFOLIO))})
        WHERE a.tenant_id=:tenant AND a.operation_id=:operation AND q.outcome_snapshot_id=:outcome_snapshot_id
          AND i.source_kind='PORTFOLIO_OUTCOME'
          AND ROW(i.po_arm_id, i.po_arm_code, i.po_portfolio_id, i.po_portfolio_version, i.po_portfolio_sha256,
                  i.po_outcome_sha256) = ROW(p.arm_id, p.arm_code, p.portfolio_id, p.portfolio_version,
                                            p.portfolio_sha256, p.outcome_sha256)
        ORDER BY CASE p.arm_code WHEN 'Q0' THEN 0 WHEN 'A1' THEN 1 ELSE 2 END
    """), {**boundary, **params}).all()]


def _acknowledge_with_lost_commit(app: Engine, params: _Row, monkeypatch: pytest.MonkeyPatch) -> str:
    """原入口实际提交后丢失 ACK，第二物理连接重放。"""
    original_commit = app.dialect.do_commit
    with app.connect() as first, app.connect() as independent:
        driver = first.connection.driver_connection
        assert driver is not independent.connection.driver_connection

        def lose_ack(conn: PoolProxiedConnection) -> None:
            """让首次应用写者真实提交后丢失 ACK，其他物理连接照常提交。"""
            original_commit(conn)
            if conn.driver_connection is driver:
                raise OSError(_ACK_LOSS)

        with monkeypatch.context() as patch:
            patch.setattr(app.dialect, "do_commit", lose_ack)
            with pytest.raises(OSError, match=f"^{_ACK_LOSS}$"), first.begin():
                v6._tenant(first, params)
                first.execute(review._RECORD, params).scalar_one()
        first.invalidate()
        with independent.begin():
            v6._tenant(independent, params)
            replay = independent.execute(review._RECORD, params).scalar_one()
    assert isinstance(replay, str)
    return replay


def test_human_review_replays_against_same_settled_metric_cut(
    normal_settlement_pg: Engine, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """实库验证原 O15、同截面指标、原生成本和合成 IAM 人工确认的完整关联键。"""
    admin = normal_settlement_pg
    q0 = _seed_obligation(admin, full_history=True)
    three._seed_peer_portfolios(admin, q0)
    experiment = terminal._fields(q0, three._EXPERIMENT)
    tenant = experiment["tenant_id"]
    assert isinstance(tenant, UUID)
    with admin.begin() as conn:
        _settle(conn, q0)
        install_cost_set_guard(conn)
    with admin.begin() as conn:
        _assert_committed_settlement(conn, q0)
        boundary, cuts, end = three._seal_fixture_cut(
            conn, experiment, q0, ordinals=(4, 1, 1), tail_kinds=("T1_RELEASE", "OPENING", "OPENING"),
            post_settlement=True, forward_count=1, cost_at_cut=_empty_cost_at_cut,
        )
        _seal_common(conn, boundary, q0, cuts, end)
    with admin.begin() as conn:
        target, draft = _seal_brief_inputs(conn, boundary, end)
        actor, authority = _review_actor(conn, tenant)
    params = {**actor, **target}
    app = _make_application(admin)
    try:
        v6._assert_rejected(app, review._RECORD, {**params, **draft}, "23514", "SHADOW_REVIEW_TARGET_INVALID")
        replay = _acknowledge_with_lost_commit(app, params, monkeypatch)
        with admin.begin() as conn:
            conn.exec_driver_sql("SET TRANSACTION READ ONLY")
            _assert_committed_settlement(conn, q0)
            assert conn.execute(text(f"""
                SELECT pg_catalog.to_jsonb(a)::text FROM {review._ACTION} a WHERE operation_id=:operation
            """), params).scalar_one() == replay
            linked = _read_linked_metrics(conn, params, boundary)
            assert [row[11] for row in linked] == ["Q0", "A1", "A2"]
            assert [row[13:15] for row in linked] == [(65822, 29535), (0, 0), (0, 0)]
            assert [row[15:17] for row in linked] == [(4, 4), (1, 1), (1, 1)]
            assert all(row[:6] == authority and row[6] == "ACKNOWLEDGE" for row in linked)
            for row in linked:
                recorded, sealed = row[7:9]
                assert isinstance(recorded, datetime) and isinstance(sealed, datetime)
                assert end <= sealed <= recorded and row[9:11] == (11, 4)
            assert all(row[17:] == ("SEALED", boundary["cost_set_sha256"]) for row in linked)
            assert read_empty_cost_set(conn, boundary)[-1] == boundary["cost_set_sha256"]
            assert conn.execute(text(f"""
                SELECT count(*) FROM dayu_platform.{_ITEM} WHERE brief_input_id=:brief_input_id
            """), target).scalar_one() == 11
    finally:
        app.dispose()
