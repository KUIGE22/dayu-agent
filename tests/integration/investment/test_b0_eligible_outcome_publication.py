"""以实际 BUY、结算和跨臂 VETO 验证有资格结果的共同封存。"""

from collections.abc import Callable
from datetime import datetime, timedelta
from hashlib import sha256
from json import loads
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, text

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import test_b0_buy_fill_review_same_cut as execution
from tests.integration.investment import test_b0_common_forward_present as forward
from tests.integration.investment import test_b0_common_outcome_calendar_grid as calendar
from tests.integration.investment import test_b0_common_outcome_confidence as confidence
from tests.integration.investment import test_b0_common_outcome_cut as ingress
from tests.integration.investment import test_b0_common_outcome_empirical as empirical
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_common_outcome_held_valuation as valuation
from tests.integration.investment import test_b0_common_outcome_mark_grid as grid
from tests.integration.investment import test_b0_common_outcome_pairs as pairs
from tests.integration.investment import test_b0_common_outcome_publication as publication
from tests.integration.investment import test_b0_common_outcome_reject_avoided_loss as avoided
from tests.integration.investment import test_b0_cut_sealed_metrics_persistence as cost_rows
from tests.integration.investment import test_b0_decision_batch_storage_guard as batch_guard
from tests.integration.investment import test_b0_experiment_cas_storage_guards as cas
from tests.integration.investment import test_b0_experiment_population_guards as population
from tests.integration.investment import test_b0_no_effect_observation as peer_observation
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_peer_no_effect as effect
from tests.integration.investment import test_b0_portfolio_outcome_held as portfolio
from tests.integration.investment import test_b0_same_unit_peer_veto as peer
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_staged_o15_t1_confirmation as system
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment import test_b0_three_arm_terminal_outcome as terminal
from tests.integration.investment import test_b0_unit_outcome_realized as realized
from tests.integration.investment.settled_observation_fixture import observe_settled_checkpoint
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_Row = three._Row
_ARMS = ("Q0", "A1", "A2")
_COUNTS = (3, 3, 3, 1, 3, 16)
_QPOP_ROOT = text("""
    SELECT dayu_platform.experiment_frozen_unit_population_root_v1(:tenant_id,:experiment_id,:experiment_version)
""")
_FEE_FIELDS = ("buy_fees", "sell_fees", "slippage_ppm", "currency_unit", "fee_method",
               "unit_policy_manifest", "fee_tax_slippage_sha256")
_POLICY_BYTES = text("""
    SELECT policy_bytes FROM dayu_platform.quant_policy_snapshots WHERE tenant_id=:tenant_id
""")
_COST_BOUNDARY = (*three._EXPERIMENT, *cost_rows._COST_KEY, "cost_set_sha256")
_COST_KNOWLEDGE = (
    "cost_knowledge_cut_id", "cost_knowledge_cut_version", "cost_knowledge_cut_sha256",
    "cost_knowledge_commit_ordinal", "cost_knowledge_manifest_root_sha256", "cost_knowledge_commit_sha256",
)
_READ_SEALED_COST = text(f"""
    SELECT {', '.join(f's.{name}' for name in (*_COST_BOUNDARY, *_COST_KNOWLEDGE))}
    FROM dayu_platform.model_cost_sets s
    JOIN dayu_platform.model_cost_knowledge_cuts c USING (
        {', '.join((*three._EXPERIMENT, *cost_rows._COST_KEY, *_COST_KNOWLEDGE))},
        idempotency_request_id, request_identity_sha256
    )
    WHERE {' AND '.join(f's.{name}=:{name}' for name in _COST_BOUNDARY)} AND s.state='SEALED'
      AND c.cost_cutoff_at=c.cut_observed_at AND c.cost_cutoff_at=c.created_at
""")


def _freeze_population(conn: Connection, unit: _Row) -> str:
    """以原 C10/C12/C13 和 QPOP 封存测试投影，来源或版本失配时失败。"""
    # 公开执行夹具为先前的研究准入已写 FROZEN；其 O11 投影在本测试补齐。
    assert conn.execute(text(f"""
        UPDATE dayu_platform.quant_decision_batches SET input_state='INPUT_COMPLETE',input_row_version=1,sealed_at=NULL
        WHERE {population._BATCH_KEY} AND input_state='FROZEN' AND execution_state='OPEN' AND input_row_version=0
    """), unit).rowcount == 1
    for name, digest in cas._SOURCES:
        conn.exec_driver_sql(codec._pinned(cas._FIXTURE / name, digest).decode(), execution_options=archive._NO_PARAMETERS)
    conn.exec_driver_sql(codec._pinned(batch_guard._SOURCE, batch_guard._SOURCE_SHA256).decode(),
                         execution_options=archive._NO_PARAMETERS)
    for name, digest in population._FILES:
        conn.exec_driver_sql(codec._pinned(population._FIXTURE / name, digest).decode(),
                             execution_options=archive._NO_PARAMETERS)
    before = cas._read(conn, cas._UNIT, unit)
    assert (before["unit_state"], before["row_version"], before["eligibility_result"]) == ("ELIGIBLE", 1, "ELIGIBLE")
    # 当前候选的原生 O10 专用于 INELIGIBLE；保留原 C12 前像/CAS 以装配 ELIGIBLE 测试状态。
    decided = cas._cas(conn, cas._UNIT, before, cas._unit_step("DECIDED", "ELIGIBLE_DECISION", 2))
    assert decided is not None
    pending = cas._cas(conn, cas._UNIT, decided, cas._unit_step("OUTCOME_PENDING", "CHECKPOINT_COMPLETION", 3))
    assert pending is not None
    batch = cas.population._read_batch_projection(conn, unit)
    closed = batch_guard._write_projection(conn, batch, batch_guard._execution_close(False))
    assert batch_guard._write_projection(conn, closed, batch_guard._FREEZE)["input_state"] == "FROZEN"
    experiment = terminal._fields(unit, three._EXPERIMENT)
    members = population._members(conn, experiment)
    assert len(members) == 1 and members[0]["unit_id"] == unit["unit_id"]
    root = conn.execute(_QPOP_ROOT, experiment).scalar_one()
    assert isinstance(root, str) and root == population._root(experiment, members)
    population._freeze(conn, experiment, 1, root)
    return root


def _install(conn: Connection, sources: tuple[peer.RetainedPeerProposal, ...]) -> list[dict[str, JsonValue]]:
    """安装共同封存的已固定候选并提交原生两臂 VETO，摘要或数据库不符时失败。"""
    final._install_final(conn)
    final._install_label(conn)
    final._install_coverage(conn)
    confidence.install_outcome_confidence_fixture(conn)
    empirical.install_outcome_empirical_fixture(conn)
    pairs.install_pair_delta_fixture(conn)
    grid.install_outcome_mark_grid_fixture(conn)
    forward.install_common_forward_present_fixture(conn)
    valuation.install_held_valuation_fixture(conn)
    portfolio.install_held_portfolio_outcome_fixture(conn)
    effect.install_peer_no_effect_fixture(conn)
    conn.exec_driver_sql(codec._pinned(peer_observation._SOURCE, peer_observation._SHA).decode(),
                         execution_options=archive._NO_PARAMETERS)
    avoided.install_outcome_reject_avoided_loss_fixture(conn)
    realized.install_unit_realized_outcome_fixture(conn)
    publication.views._install_literal_views(conn)
    return [effect.commit_peer_no_effect(conn, source.proposal) for source in sources]


def _prepare_policy(conn: Connection, unit: _Row) -> _Row:
    """合并 Q09 评估与实际成交所用费用前像，两套原编解码器均验证。"""
    retained: JsonValue = loads(conn.execute(_POLICY_BYTES, unit).scalar_one())
    policy = confidence.prepare_confidence_policy_fixture(conn, unit)
    evaluation: JsonValue = loads(conn.execute(_POLICY_BYTES, unit).scalar_one())
    assert isinstance(retained, dict) and isinstance(evaluation, dict)
    assert set(retained) == set(evaluation)
    evaluation.update({key: retained[key] for key in _FEE_FIELDS})
    wire = codec._canonical(evaluation)
    assert conn.execute(text("""
        UPDATE dayu_platform.quant_policy_snapshots p SET policy_bytes=:wire WHERE tenant_id=:tenant_id
        RETURNING dayu_platform.fee_policy_projection_json_v1(p)
    """), {**unit, "wire": wire}).scalar_one()
    return {**policy, "policy_bytes_sha256": sha256(wire).hexdigest()}


def _prepare_evaluation_window(
    conn: Connection, unit: _Row,
    prepare_brief_policy: Callable[[Connection, _Row], _Row] | None,
    *, lead_seconds: int = 3,
) -> datetime:
    """封存合成政策和评估窗口，返回政策审批之后的截点。"""
    start = execution._OPENING_AT
    now = conn.exec_driver_sql("SELECT clock_timestamp()").scalar_one()
    assert isinstance(now, datetime)
    window = (now - start) // timedelta(seconds=1) + lead_seconds
    end = start + timedelta(seconds=window)
    assert conn.execute(text("""
        UPDATE dayu_platform.quant_policy_snapshots SET return_window_seconds=:window WHERE tenant_id=:tenant_id
    """), {**unit, "window": window}).rowcount == 1
    approved = _prepare_policy(conn, unit)
    if prepare_brief_policy is not None:
        approved = prepare_brief_policy(conn, unit)
    _, confidence_at = confidence.approve_confidence_fixture(conn, approved)
    _, empirical_at = empirical.approve_empirical_intervals_fixture(conn, approved)
    assert max(confidence_at, empirical_at) < end
    return end


def _draft(
    conn: Connection, unit: _Row, resolution: _Row, root: str, monkeypatch: pytest.MonkeyPatch,
    prepare_brief_policy: Callable[[Connection, _Row], _Row] | None, *, prepared_end: datetime | None = None,
    cost_set: _Row | None = None, benchmark_security_id: UUID | None = None,
) -> _Row:
    """绑定真实 QPOP、成本、开仓时点及完整收盘日历，来源校验失败时传播异常。"""
    start = execution._OPENING_AT
    end = prepared_end if prepared_end is not None else _prepare_evaluation_window(conn, unit, prepare_brief_policy)
    experiment = terminal._fields(unit, three._EXPERIMENT)
    raw_input: dict[str, JsonValue] = {"fixture": "eligible publication", "start": start.isoformat(), "end": end.isoformat()}
    retained: _Row | None = None
    if cost_set is not None:
        assert all(cost_set[name] == experiment[name] for name in three._EXPERIMENT)
        retained = dict(conn.execute(_READ_SEALED_COST, cost_set).mappings().one())
        cutoff = retained["cost_cutoff_at"]
        assert isinstance(cutoff, datetime) and cutoff <= end
        identity: dict[str, JsonValue] = {}
        for name, value in retained.items():
            if isinstance(value, (datetime, UUID)):
                value = value.isoformat() if isinstance(value, datetime) else str(value)
            assert isinstance(value, (str, int))
            identity[name] = value
        raw_input["cost_set"] = identity
    stamp, xid = conn.execute(text("""
        SELECT clock_timestamp(),pg_current_xact_id()::text::bigint
        FROM pg_sleep(greatest(extract(epoch FROM CAST(:end AS timestamptz)-clock_timestamp()),0)::double precision)
    """), {"end": end}).one()
    assert isinstance(stamp, datetime) and isinstance(xid, int) and stamp >= end
    if retained is None:
        cost = valuation._seal_cost(resolution, conn, experiment, end, xid)
    else:
        cost = terminal._fields(retained, (*cost_rows._COST_KEY, "cost_set_sha256"))
    policy = dict(conn.execute(ingress._POLICY, experiment).mappings().one())
    raw = codec._canonical(raw_input)
    boundary = {
        **experiment, **cost, "outcome_snapshot_id": uuid4(), "outcome_snapshot_version": 1,
        "outcome_snapshot_sha256": three._digest("ELIGIBLE_PUBLICATION", raw),
    }
    cost_rows._insert(conn, "common_outcome_snapshots", {
        **boundary, **policy, "as_of_at": end, "cutoff_at": end, "return_observation_start_at": start,
        "return_observation_end_at": end, "return_anchor_identity_sha256": three._digest("ANCHOR", end.isoformat()),
        **{f"{name}_sha256": three._digest("ELIGIBLE_PUBLICATION_BOUNDARY", name) for name in (
            "evaluation_policy", "calendar_snapshot", "market_snapshot", "corporate_action_snapshot", "fx_snapshot",
        )},
        "valuation_method": "fixture.eligible", "cost_set_state": "SEALED", "snapshot_state": "DRAFT",
        "expected_arm_cut_count": 3, "ledger_cut_manifest_root_sha256": three._digest("CUTS", b"[]"),
        "materialized_unit_count": 1, "materialized_unit_manifest_root_sha256": root,
        "expected_portfolio_snapshot_count": 3, "expected_portfolio_outcome_count": 3,
        "expected_unit_outcome_count": 3, "expected_forward_snapshot_count": 1, "expected_label_count": 1,
        "expected_pair_comparison_count": 3, "expected_calibration_metric_count": 16,
        "row_version": 0, "snapshot_bytes": raw, "created_at": stamp,
    })
    keys = {**unit, **boundary, "tenant": unit["tenant_id"]}
    tenant, security = keys["tenant_id"], keys["security_id"]
    assert isinstance(tenant, UUID) and isinstance(security, UUID)
    benchmark = benchmark_security_id or forward.seed_forward_benchmark_fixture(conn, tenant)
    assert benchmark != security
    mid = start + timedelta(days=1)
    marks = ((security, start, 176), (security, mid, 200), (security, end, realized._CLOSE_MINOR),
             (benchmark, start, 100), (benchmark, mid, 100), (benchmark, end, 100))
    calendar_approval = calendar.bind_complete_outcome_calendar_fixture(conn, keys, start, end, monkeypatch, marks=marks)
    assert isinstance(conn.execute(calendar._REGISTER, calendar_approval).scalar_one(), datetime)
    assert isinstance(conn.execute(forward._REGISTER, {
        **keys, "benchmark_security_id": benchmark, "mark_grid_sha256": conn.execute(forward._APPROVED, keys).scalar_one(),
        "release_review_id": realized._REVIEW, "release_review_sha256": realized._REVIEW_SHA,
    }).scalar_one(), datetime)
    assert isinstance(conn.execute(realized._APPROVE, {
        **keys, "method_bytes": realized._METHOD, "policy_drift": False, "review_id": realized._REVIEW,
        "review_sha256": realized._REVIEW_SHA,
    }).scalar_one(), datetime)
    return {**keys, "benchmark_security_id": benchmark}


def publish_eligible_outcomes(
    admin: Engine, app: Engine, monkeypatch: pytest.MonkeyPatch, *,
    prepare_brief_policy: Callable[[Connection, _Row], _Row] | None = None,
    approve_committed_policy: Callable[[Engine, _Row], None] | None = None,
    before_settlement: Callable[[Connection], None] | None = None,
) -> tuple[_Row, _Row]:
    """从实际 BUY、原 O15、两臂 VETO 和前瞻回报发布封存结果。"""
    monkeypatch.setattr(execution.settlement, "_DUE_LEAD", timedelta(seconds=15))
    unit, claim, assessment, sources = peer.prepare_peer_no_effect(admin, app, monkeypatch)
    if before_settlement is not None:
        with admin.begin() as conn:
            v6._tenant(conn, {**unit, "tenant": unit["tenant_id"]})
            before_settlement(conn)
    execution._settle_buy(admin, app, unit, claim)
    prepared_end: datetime | None = None
    keys: _Row | None = None
    with admin.begin() as conn:
        v6._tenant(conn, {**unit, "tenant": unit["tenant_id"]})
        committed = _install(conn, sources)
        root = _freeze_population(conn, unit)
        for source, receipt in zip(sources, committed, strict=True):
            before = effect._snapshot(conn, source.scope)
            assert effect.commit_peer_no_effect(conn, source.proposal) == receipt
            assert effect._snapshot(conn, source.scope) == before
        if approve_committed_policy is None:
            keys = _draft(conn, unit, assessment.resolution, root, monkeypatch, prepare_brief_policy)
        else:
            prepared_end = _prepare_evaluation_window(conn, unit, prepare_brief_policy, lead_seconds=10)
    if approve_committed_policy is not None:
        assert prepared_end is not None
        approve_committed_policy(admin, {**unit, "tenant": unit["tenant_id"]})
        with admin.begin() as conn:
            v6._tenant(conn, {**unit, "tenant": unit["tenant_id"]})
            keys = _draft(conn, unit, assessment.resolution, root, monkeypatch, None, prepared_end=prepared_end)
    assert keys is not None
    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        v6._tenant(conn, keys)
        cuts = ingress.owner_cut_rows(conn, keys)
        assert [cut["economic_commit_ordinal"] for cut in cuts] == [4, 2, 2]
        observe_settled_checkpoint(conn, cuts[0], terminal._lock_settled_checkpoint(conn, unit, cuts[0]))
        for cut, receipt in zip(cuts[1:], committed, strict=True):
            checkpoint = receipt["checkpoint"]
            assert isinstance(checkpoint, dict)
            peer_observation._observe(conn, cut, checkpoint)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        retained = conn.execute(forward._WRITE, keys).mappings().one()
        assert retained["missing_reason"] is None
        for cut in cuts:
            valuation._capture(conn, cut)
            assert conn.execute(portfolio._CALL, cut).mappings().one()["outcome_sha256"]
    with system.staged_system_engine(admin) as executor:
        rr = executor.execution_options(isolation_level="REPEATABLE READ")
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            assert [(row["itt_state"], row["realized_metric_ppm"]) for row in realized._rows(conn, keys)] == [
                ("ELIGIBLE_TRADE", realized._EXPECTED_PPM), ("ELIGIBLE_NO_TRADE", 0), ("ELIGIBLE_NO_TRADE", 0),
            ]
            comparisons = conn.execute(pairs._ENTRY, keys).mappings().all()
            assert len(comparisons) == 3 and all(row["comparison_state"] == "COMPARABLE" for row in comparisons)
            label = conn.execute(final._LABEL, keys).mappings().one()
            assert label["label"] == "CORRECT" and label["forward_snapshot_sha256"] == retained["forward_snapshot_sha256"]
            assert len(conn.execute(final._CALIBRATION, keys).all()) == 2
            assert len(conn.execute(confidence._CALL, keys).all()) == 9
            assert len(conn.execute(empirical._CALL, keys).all()) == 4
            assert conn.execute(avoided._CALL, keys).scalar_one()["denominator_count"] == 2
        with app.begin() as conn:
            v6._tenant(conn, keys)
            assert publication.views._read_child_counts(conn, sealed_views=True) == (0,) * len(_COUNTS)
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            receipt = dict(conn.execute(final._FINAL, keys).mappings().one())
            assert (receipt["snapshot_state"], receipt["row_version"]) == ("SEALED", 2)
            assert receipt["materialized_unit_manifest_root_sha256"] == root
        with rr.begin() as conn:
            v6._tenant(conn, keys)
            assert dict(conn.execute(final._FINAL, keys).mappings().one()) == receipt
    return keys, receipt


def test_o33_publishes_eligible_realized_and_forward_outcomes_from_original_buy(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """通过真实 O15 和正向结果封存七根，再由受限连接逐项读取。"""
    admin, app = shadow_v6_candidate_pg
    keys, receipt = publish_eligible_outcomes(admin, app, monkeypatch)
    publication._verify_roots(admin, keys, receipt)
    with app.begin() as conn:
        v6._tenant(conn, keys)
        assert publication.views._read_child_counts(conn, sealed_views=True) == _COUNTS
