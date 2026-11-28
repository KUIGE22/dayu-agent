"""在原 P1 保存同一合成窗口的三臂账本截面、零成本边界和指标。"""

from collections.abc import Callable
from dataclasses import asdict, replace
from datetime import datetime, timedelta
from decimal import Decimal
from json import dumps
from uuid import UUID, uuid4

import pytest
from psycopg.errors import ForeignKeyViolation
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import IntegrityError

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.domain.portfolio_performance import (
    ArmCode,
    PortfolioMetricArmCostContributionV1,
    PortfolioMetricArmV1,
    PortfolioMetricInputsV1,
    PortfolioMetricResultV1,
    PortfolioMetricValuedPointV1,
    compute_portfolio_metrics_v1,
)
from tests.integration.investment import test_b0_cut_sealed_metrics_persistence as single
from tests.integration.investment import test_b0_experiment_phase_guards as phase
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_outcome_ledger_cut_readback as ledger
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_same_cut_portfolio_metrics as metrics
from tests.integration.investment.o15_admission_history import seed_cash
from tests.integration.investment.o15_fill_manifest import seed_opening_cash_ledger
from tests.integration.investment.test_b0_o15_replay_runtime import (
    _assert_committed_settlement,
    _seed_obligation,
    _settle,
    normal_settlement_pg as normal_settlement_pg,
)
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration

_Row = dict[str, SqlScalar]
_EXPERIMENT = genesis._IDENTITY[:4]
_EXPERIMENT_FILTER = " AND ".join(f"{name}=:{name}" for name in _EXPERIMENT)
_PORTFOLIO_FILTER = " AND ".join(f"{name}=:{name}" for name in genesis._IDENTITY)
_ARM_ORDER = "array_position(ARRAY['Q0','A1','A2']::text[], arm_code::text)"
_RESOURCE_ORDER = (
    ("cash", "shadow_cash_accounts", "cash_account_id"),
    ("lot", "shadow_position_lots", "lot_id"),
    ("reservation", "shadow_reservations", "reservation_id"),
)
_WINDOW_START = phase._STAMP + timedelta(seconds=1)
_EXPECTED_METRICS = (
    PortfolioMetricResultV1(65822, 29535, 115611, 712589, 0, 0),
    PortfolioMetricResultV1(0, 0, 0, 0, 0, 0),
    PortfolioMetricResultV1(0, 0, 0, 0, 0, 0),
)


def _digest(label: str, value: str | bytes) -> str:
    """参数为夹具域及序列。返回域分隔摘要，编码失败时抛异常。"""
    return codec._domain_hash(f"FIXTURE_THREE_ARM_{label}_V1", value.encode() if isinstance(value, str) else value)


def _row_digest(label: str, row: _Row) -> str:
    """参数为夹具域及原生行。返回排序键摘要，编码失败时抛异常。"""
    return _digest(label, dumps(row, sort_keys=True, separators=(",", ":"), default=str))


def _seed_peer_portfolios(engine: Engine, q0: _Row) -> None:
    """参数为隔离引擎及原 Q0。为 A1/A2 创建原生创世及开仓账本，外键失配时抛异常。"""
    metrics._seed_arms(engine, q0)
    tenant = q0["tenant_id"]
    assert isinstance(tenant, UUID)
    with engine.begin() as conn:
        phase.snapshots._set_tenant(conn, tenant)
        original = conn.execute(genesis._READ_PORTFOLIO, q0).mappings().one()
        peers = conn.execute(metrics._ARMS, q0).mappings().all()[1:]
        assert tuple(peer["arm_code"] for peer in peers) == ("A1", "A2")
        for peer in peers:
            portfolio: _Row = {
                **original, **peer, **genesis._typed_artifact(conn, tenant, "funding"),
                **genesis._typed_artifact(conn, tenant, "opening"),
                "portfolio_id": uuid4(), "portfolio_sha256": _digest("PORTFOLIO", peer["arm_code"]),
                "opening_manifest_sha256": _digest("OPENING", peer["arm_code"]), "row_version": 0,
                **dict(zip(genesis._HEAD, (0, "0" * 64, "0" * 64), strict=True)),
            }
            genesis._insert(conn, genesis._PORTFOLIO, portfolio)
            planned = conn.execute(runtime._PLAN, {**portfolio, **runtime._GENESIS.params()}).mappings().one()
            portfolio.update({head: planned[field] for head, field in zip(genesis._HEAD, genesis._AUTHORITY, strict=True)})
            assert conn.execute(runtime._SET_HEAD, portfolio).rowcount == 1
            assert runtime._append(conn, portfolio, runtime._GENESIS) == dict(planned)
            opened, authority = runtime._advance(conn, portfolio, runtime._OPENING)
            seed_opening_cash_ledger(conn, authority, seed_cash(conn, opened))


def _lock_portfolios(conn: Connection, q0: _Row, *, ordinals: tuple[int, int, int] = (3, 1, 1)) -> list[_Row]:
    """参数为 RR 写事务和原 Q0。按固定臂序锁定 Q15，缺少任一臂时抛断言。"""
    arms = [dict(row) for row in conn.execute(text(f"""
        SELECT {', '.join((*genesis._IDENTITY, *genesis._HEAD))}
        FROM dayu_platform.shadow_portfolios WHERE {_EXPERIMENT_FILTER}
        ORDER BY {_ARM_ORDER}, portfolio_id, portfolio_version FOR UPDATE
    """), q0).mappings()]
    assert tuple(arm["arm_code"] for arm in arms) == ("Q0", "A1", "A2")
    assert tuple(arm[genesis._HEAD[0]] for arm in arms) == ordinals
    return arms


def _roots(conn: Connection, arm: _Row, ordinal: int) -> _Row:
    """参数为锁定臂和经济序号。从真实物理行计算夹具根，数据库失败时传播异常。"""
    roots: _Row = {}
    for label, table, identity in _RESOURCE_ORDER:
        content = conn.execute(text(f"""
            SELECT coalesce(jsonb_agg(to_jsonb(source) ORDER BY {identity}), '[]'::jsonb)::text
            FROM (SELECT * FROM dayu_platform.{table} WHERE {_PORTFOLIO_FILTER}
                  ORDER BY {identity} FOR UPDATE) AS source
        """), arm).scalar_one()
        roots[f"{label}_root_sha256"] = _digest(label.upper(), content)
    content = conn.execute(text(f"""
        SELECT coalesce(jsonb_agg(to_jsonb(tx) ORDER BY economic_commit_ordinal, economic_transaction_ordinal),
                        '[]'::jsonb)::text
        FROM dayu_platform.shadow_ledger_transactions AS tx
        WHERE {_PORTFOLIO_FILTER} AND economic_commit_ordinal <= :cut
    """), {**arm, "cut": ordinal}).scalar_one()
    roots["ledger_root_sha256"] = _digest("LEDGER", content)
    return roots


def _cut_row(conn: Connection, arm: _Row, observed_at: datetime, xid: int, *, tail_kind: str) -> _Row:
    """参数为已锁臂、观察时间和事务号。构建 Q85 的实际经济父键，失配时抛断言。"""
    ordinal = arm[genesis._HEAD[0]]
    assert isinstance(ordinal, int)
    roots = _roots(conn, arm, ordinal)
    tail = ledger._tail(conn, arm, ordinal)
    assert tail[:3] == tuple(arm[field] for field in genesis._HEAD)
    assert tail[-1] == tail_kind
    tail_key: _Row = dict(zip(single._TAIL_KEYS, tail[3:10], strict=True))
    return {
        **{key: arm[key] for key in genesis._IDENTITY}, **dict(zip(ledger._ECONOMIC, tail[:3], strict=True)),
        **tail_key, "last_ledger_transaction_sha256": _row_digest("TAIL", tail_key), **roots,
        "cut_transaction_snapshot_xid": xid, "cut_observed_at": observed_at, "created_at": observed_at,
    }


def _ordered_root(cuts: list[_Row]) -> str:
    """参数为按 Q0、A1、A2 排序的截面。计算夹具有序根，编码失败时抛异常。"""
    return _digest("CUTS", codec._canonical([
        [str(row["arm_code"]), str(row["ledger_cut_sha256"])] for row in cuts
    ]))


def _insert_draft(conn: Connection, experiment: _Row, policy: _Row, cost: _Row, start: datetime, end: datetime,
                  observed_at: datetime, *, forward_count: int = 0) -> _Row:
    """参数为公共父键及窗口。写入 Q53 DRAFT，数据库拒绝时传播异常。"""
    frozen_population = _digest("UNIT", str(experiment["experiment_id"]))
    assert conn.execute(text(f"""
        UPDATE dayu_platform.quant_experiments SET state='FROZEN', frozen_materialized_unit_count=1,
               frozen_materialized_unit_manifest_root_sha256=:population
        WHERE {_EXPERIMENT_FILTER}
    """), {**experiment, "population": frozen_population}).rowcount == 1
    snapshot_bytes = codec._canonical({"fixture": "three-arm-outcome", "start": start.isoformat(), "end": end.isoformat()})
    boundary = {
        **experiment, **cost, "outcome_snapshot_id": uuid4(), "outcome_snapshot_version": 1,
        "outcome_snapshot_sha256": _digest("SNAPSHOT", snapshot_bytes),
    }
    single._insert(conn, "common_outcome_snapshots", {
        **boundary, **policy, "as_of_at": end, "cutoff_at": end,
        "return_observation_start_at": start, "return_observation_end_at": end,
        "return_anchor_identity_sha256": _digest("ANCHOR", end.isoformat()),
        **{f"{key}_sha256": _digest("BOUNDARY", key) for key in (
            "evaluation_policy", "calendar_snapshot", "market_snapshot", "corporate_action_snapshot", "fx_snapshot",
        )},
        "valuation_method": "fixture.three-arm", "cost_set_state": "SEALED", "snapshot_state": "DRAFT",
        "expected_arm_cut_count": 3, "ledger_cut_manifest_root_sha256": _digest("CUTS", b"[]"),
        "materialized_unit_count": 1, "materialized_unit_manifest_root_sha256": frozen_population,
        "expected_portfolio_snapshot_count": 3, "expected_portfolio_outcome_count": 3,
        "expected_unit_outcome_count": 3, "expected_forward_snapshot_count": forward_count, "expected_label_count": 0,
        "expected_pair_comparison_count": 3, "expected_calibration_metric_count": 0,
        "row_version": 0, "snapshot_bytes": snapshot_bytes, "created_at": observed_at,
    })
    return boundary


def _seal_fixture_cut(
    conn: Connection, experiment: _Row, q0: _Row, *, ordinals: tuple[int, int, int] = (3, 1, 1),
    tail_kinds: tuple[str, str, str] = ("T1_CREATE", "OPENING", "OPENING"),
    post_settlement: bool = False, forward_count: int = 0,
    cost_at_cut: Callable[[Connection, _Row, datetime, int], _Row] | None = None,
) -> tuple[_Row, list[_Row], datetime]:
    """参数为 RR 连接与实验。锁定真实父链，提交前推进合成 Q53 至 CUT_SEALED，失配时抛异常。"""
    policy = dict(conn.execute(text(f"""
        SELECT q.policy_snapshot_id, q.policy_snapshot_version, q.policy_snapshot_sha256,
               q.threshold_policy_version, q.threshold_policy_sha256, q.return_method_version,
               q.return_window_seconds, q.return_anchor_kind, q.return_anchor_timezone,
               q.brief_policy_version, q.brief_policy_sha256, q.billing_limitation_mode
        FROM (SELECT * FROM dayu_platform.quant_experiments WHERE {_EXPERIMENT_FILTER} FOR UPDATE) AS e
        JOIN dayu_platform.quant_policy_snapshots AS q USING (
            tenant_id, policy_snapshot_id, policy_snapshot_version, policy_snapshot_sha256
        )
    """), experiment).mappings().one())
    window = policy["return_window_seconds"]
    assert isinstance(window, int) and window > 2
    arms = _lock_portfolios(conn, q0, ordinals=ordinals)
    # Q85 保存 bigint 类型的写事务 XID。它不是 pg_current_snapshot() 的可见性集合。
    observed_at, xid = conn.exec_driver_sql(
        "SELECT pg_catalog.clock_timestamp(), pg_catalog.pg_current_xact_id()::text::bigint"
    ).one()
    assert isinstance(observed_at, datetime) and isinstance(xid, int)
    window_end = observed_at if post_settlement else _WINDOW_START + timedelta(seconds=window)
    window_start = window_end - timedelta(seconds=window)
    # 估值和零成本边界属于同一个显式合成历史窗口。Q85 另存本次数据库观察时刻。
    cost = (single._empty_cost_set if cost_at_cut is None else cost_at_cut)(conn, experiment, window_end, xid)
    if cost_at_cut is None:
        conn.execute(text(f"""
        INSERT INTO dayu_platform.cost_resolution_knowledge_heads (
            {', '.join(_EXPERIMENT)}, head_cost_knowledge_commit_ordinal,
            head_cost_knowledge_manifest_root_sha256, head_cost_knowledge_commit_sha256, row_version, updated_at
        )
        SELECT {', '.join(_EXPERIMENT)}, cost_knowledge_commit_ordinal,
               cost_knowledge_manifest_root_sha256, cost_knowledge_commit_sha256, 0, created_at
        FROM dayu_platform.cost_resolution_knowledge_commits
        WHERE {_EXPERIMENT_FILTER} AND cost_knowledge_commit_ordinal=0
        """), experiment)
    boundary = _insert_draft(conn, experiment, policy, cost, window_start, window_end, observed_at,
                             forward_count=forward_count)
    cuts: list[_Row] = []
    for arm, tail_kind in zip(arms, tail_kinds, strict=True):
        preimage = {**boundary, **_cut_row(conn, arm, observed_at, xid, tail_kind=tail_kind)}
        cut = {**preimage, "ledger_cut_sha256": _row_digest("CUT", preimage)}
        single._insert(conn, "common_outcome_ledger_cuts", cut)
        cuts.append(cut)
    assert conn.execute(text(f"""
        UPDATE dayu_platform.common_outcome_snapshots
        SET snapshot_state='CUT_SEALED', ledger_cut_manifest_root_sha256=:root, cut_sealed_at=:stamp, row_version=1
        WHERE {_EXPERIMENT_FILTER} AND outcome_snapshot_id=:outcome_snapshot_id
          AND snapshot_state='DRAFT' AND row_version=0
          AND expected_arm_cut_count=(SELECT count(*) FROM dayu_platform.common_outcome_ledger_cuts
                                      WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id)
    """), {**boundary, "root": _ordered_root(cuts), "stamp": observed_at}).rowcount == 1
    return boundary, cuts, window_end


def _valuations(conn: Connection, q0: _Row, cuts: list[_Row]) -> tuple[PortfolioMetricInputsV1, ...]:
    """参数为同一截面及三个父键。以原账本映射指标输入，缺失或失配时抛断言。"""
    ordinal = cuts[0]["economic_commit_ordinal"]
    assert isinstance(ordinal, int)
    evidence = metrics._read_metric_evidence(conn, q0, ordinal)
    primary = replace(evidence.inputs, cost_contributions=())
    assert evidence.cut_authority == tuple(cuts[0][key] for key in ledger._ECONOMIC)
    inputs = [primary]
    for cut, arm in zip(cuts[1:], primary.arms[1:], strict=True):
        assert isinstance(arm, PortfolioMetricArmV1) and cut["arm_id"] == arm.arm_id
        assert cut["arm_code"] == arm.arm_code.value and arm.arm_code in (ArmCode.A1, ArmCode.A2)
        debit, credit = conn.execute(metrics._LEDGER, {**cut, "cut": 1}).all()
        assert debit[2:4] == credit[2:4] == ("OPENING", Decimal(1000))
        assert debit[5:10] == (0, "CASH_AVAILABLE", None, Decimal(1000), Decimal(0))
        assert credit[5:10] == (1, "SYSTEM_EQUITY", "OPENING_EQUITY", Decimal(0), Decimal(1000))
        cash = metrics._minor(debit[8])
        points = tuple(PortfolioMetricValuedPointV1(point.ordinal, cash, 0, 0, 0) for point in primary.valuation_points)
        inputs.append(PortfolioMetricInputsV1(arm, primary.arms, points, (), (), ()))
    return tuple(inputs)


def _read_arm_cost(
    conn: Connection, boundary: _Row, arm: _Row,
) -> tuple[_Row, tuple[PortfolioMetricArmCostContributionV1, ...]]:
    """从共同 Q70 的 Q71 中只读取本臂分摊，保留来源总体和计费状态。"""
    keys = ", ".join((*_EXPERIMENT, *single._COST_KEY, "cost_set_sha256"))
    identity = {**boundary, **{name: arm[name] for name in genesis._IDENTITY[4:6]}}
    expected, root, weight = conn.execute(text(f"""
        SELECT s.expected_invocation_count, s.invocation_population_manifest_root_sha256,
               a.cost_allocation_weight_ppm
        FROM dayu_platform.common_outcome_snapshots q
        JOIN dayu_platform.model_cost_sets s USING ({keys})
        JOIN dayu_platform.quant_experiment_arms a USING ({", ".join(_EXPERIMENT)})
        WHERE q.tenant_id=:tenant_id AND q.outcome_snapshot_id=:outcome_snapshot_id
          AND q.cost_set_state='SEALED' AND s.state='SEALED' AND a.arm_id=:arm_id AND a.arm_code=:arm_code
    """), identity).one()
    rows = conn.execute(text(f"""
        SELECT e.entry_ordinal, e.entry_sha256, e.arm_allocated_minor, e.effective_cost_basis, e.billing_status
        FROM dayu_platform.common_outcome_snapshots q
        JOIN dayu_platform.model_cost_set_entries e USING ({keys})
        WHERE q.tenant_id=:tenant_id AND q.outcome_snapshot_id=:outcome_snapshot_id
          AND e.recipient_kind='ARM' AND e.arm_recipient_arm_id=:arm_id AND e.arm_recipient_arm_code=:arm_code
        ORDER BY e.entry_ordinal
    """), identity).all()
    basis = status = None
    if rows:
        assert weight > 0 and expected > 0
        basis_precedence = ("MAX", "ESTIMATE", "ACTUAL", "NO_SEND")
        billing_precedence = ("CONFLICT", "UNAVAILABLE", "PENDING", "MATCHED")
        basis = min((row.effective_cost_basis for row in rows), key=basis_precedence.index)
        status = min((row.billing_status for row in rows), key=billing_precedence.index)
        state = "ARM_ALLOCATED"
    else:
        assert weight == 0 or expected == 0
        state = "ARM_EMPTY_ZERO_WEIGHT" if weight == 0 else "ARM_EMPTY_NO_APPLICABLE_INVOCATIONS"
    manifest: list[JsonValue] = [[row.entry_ordinal, row.entry_sha256] for row in rows]
    arm_id, arm_code = arm["arm_id"], arm["arm_code"]
    assert isinstance(arm_id, UUID) and isinstance(arm_code, str)
    contributions = tuple(
        PortfolioMetricArmCostContributionV1("ARM", index, arm_id, ArmCode(arm_code), metrics._minor(row.arm_allocated_minor))
        for index, row in enumerate(rows)
    )
    return {
        "cost_set_state": "SEALED", "source_cost_set_expected_invocation_count": expected,
        "source_cost_set_invocation_population_manifest_root_sha256": root,
        "arm_cost_allocation_state": state, "arm_cost_entry_count": len(rows),
        "arm_cost_entry_manifest_root_sha256": _digest("ARM_COST", codec._canonical(manifest)),
        "effective_cost_basis": basis, "billing_status": status,
    }, contributions


def _write_metrics(conn: Connection, boundary: _Row, cut: _Row, inputs: PortfolioMetricInputsV1,
                   result: PortfolioMetricResultV1, window_end: datetime, *, foreign_cut: SqlScalar,
                   point_times: tuple[datetime, ...] | None = None) -> None:
    """参数为原生截面和核结果。验证跨臂拒绝并写入 Q54/Q55，失配时抛异常。"""
    keys = {**boundary, **{key: cut[key] for key in genesis._IDENTITY}}
    point = inputs.valuation_points[-1]
    cut_input = {key: cut[key] for key in (*ledger._ECONOMIC, "ledger_cut_sha256")}
    start, = conn.execute(text("""
        SELECT return_observation_start_at FROM dayu_platform.common_outcome_snapshots
        WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id
    """), boundary).one()
    count = len(inputs.valuation_points)
    if point_times is None:
        timestamps = (*[start + timedelta(seconds=index) for index in range(count - 1)], window_end)
    else:
        assert len(point_times) == count and point_times[-1] == window_end
        assert start <= point_times[0] and all(left < right for left, right in zip(point_times, point_times[1:]))
        timestamps = point_times
    points: list[JsonValue] = [
        [when.isoformat(), asdict(value)] for when, value in zip(timestamps, inputs.valuation_points, strict=True)
    ]
    snapshot = {
        **keys, **cut_input, "cash_minor": point.cash_minor, "market_value_minor": point.market_value_minor,
        "reserved_minor": point.reserved_minor, "lots_sha256": cut["lot_root_sha256"], "algorithm_version": 1,
        "input_manifest_sha256": _digest("POINTS", codec._canonical(points)), "created_at": cut["cut_observed_at"],
    }
    snapshot["portfolio_snapshot_sha256"] = _row_digest("VALUATION", snapshot)
    if foreign_cut is not None:
        with pytest.raises(IntegrityError) as rejected, conn.begin_nested():
            single._insert(conn, "shadow_portfolio_snapshots", {**snapshot, "ledger_cut_sha256": foreign_cut})
        assert isinstance(rejected.value.orig, ForeignKeyViolation)
        assert rejected.value.orig.diag.constraint_name == "fk_portfolio_snapshot_ledger_cut"
    single._insert(conn, "shadow_portfolio_snapshots", snapshot)
    cost, contributions = _read_arm_cost(conn, boundary, cut)
    assert contributions == inputs.cost_contributions
    outcome = {
        **keys, **asdict(result), **cost, "algorithm_version": 1,
        "input_manifest_sha256": snapshot["input_manifest_sha256"],
        "portfolio_snapshot_sha256": snapshot["portfolio_snapshot_sha256"],
        "created_at": cut["cut_observed_at"],
    }
    single._insert(conn, "portfolio_outcomes", {**outcome, "outcome_sha256": _row_digest("METRICS", outcome)})


def _read_all(conn: Connection, boundary: _Row, cuts: list[_Row], window_end: datetime) -> tuple[tuple[SqlScalar, ...], ...]:
    """参数为独立连接和共同边界。复核三臂根、窗口及持久指标，失配时抛断言。"""
    rows = conn.execute(text(f"""
        SELECT c.arm_code, c.ledger_cut_sha256, c.cut_transaction_snapshot_xid, c.cut_observed_at,
               q.ledger_cut_manifest_root_sha256, q.return_observation_start_at, q.return_observation_end_at,
               q.as_of_at, q.cutoff_at, q.cost_cutoff_at, q.snapshot_state, q.sealed_at,
               k.cost_knowledge_commit_ordinal, h.head_cost_knowledge_commit_ordinal,
               s.invocation_population_manifest_root_sha256, o.source_cost_set_invocation_population_manifest_root_sha256,
               k.cut_transaction_snapshot_xid AS cost_cut_xid
        FROM dayu_platform.common_outcome_snapshots q
        JOIN dayu_platform.common_outcome_ledger_cuts c USING ({', '.join(ledger._BOUNDARY)})
        JOIN dayu_platform.model_cost_sets s USING ({', '.join((*_EXPERIMENT, *single._COST_KEY, 'cost_set_sha256'))})
        JOIN dayu_platform.model_cost_knowledge_cuts k USING (
            {', '.join((*_EXPERIMENT, *single._COST_KEY, 'cost_knowledge_cut_id', 'cost_knowledge_cut_version',
                        'cost_knowledge_cut_sha256'))}
        )
        JOIN dayu_platform.cost_resolution_knowledge_heads h USING ({', '.join(_EXPERIMENT)})
        JOIN dayu_platform.portfolio_outcomes o USING ({', '.join((*ledger._BOUNDARY, *genesis._IDENTITY[4:]))})
        WHERE q.tenant_id=:tenant_id AND q.outcome_snapshot_id=:outcome_snapshot_id
        ORDER BY {_ARM_ORDER}
    """), boundary).all()
    observed = [dict(row._mapping) for row in rows]
    assert _ordered_root(observed) == _ordered_root(cuts)
    assert [row[:4] for row in rows] == [
        (cut["arm_code"], cut["ledger_cut_sha256"], cut["cut_transaction_snapshot_xid"], cut["cut_observed_at"])
        for cut in cuts
    ]
    empty_cost_root = codec._domain_hash("FIXTURE_M3_EMPTY_COST_POPULATION_V1", b"[]")
    assert {row.cut_transaction_snapshot_xid for row in rows} == {cuts[0]["cut_transaction_snapshot_xid"]}
    for row in rows:
        assert row[4:] == (_ordered_root(cuts), _WINDOW_START, window_end, window_end, window_end, window_end,
                           "CUT_SEALED", None, 0, 0, empty_cost_root, empty_cost_root,
                           cuts[0]["cut_transaction_snapshot_xid"])
    return tuple(single._read_stored(conn, cut) for cut in cuts)


def test_three_arm_common_cut_persists_original_o15_metrics(normal_settlement_pg: Engine) -> None:
    """参数为原 P1 隔离引擎。验证同一合成窗口三臂的原生父链、实算和后续结算隔离。"""
    engine = normal_settlement_pg
    q0 = _seed_obligation(engine, full_history=True)
    _seed_peer_portfolios(engine, q0)
    experiment = {key: q0[key] for key in _EXPERIMENT}
    with engine.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        boundary, cuts, window_end = _seal_fixture_cut(conn, experiment, q0)
        for index, (cut, inputs, expected) in enumerate(zip(cuts, _valuations(conn, q0, cuts), _EXPECTED_METRICS, strict=True)):
            result = compute_portfolio_metrics_v1(inputs, limits=metrics._LIMITS)
            assert result == expected
            _write_metrics(conn, boundary, cut, inputs, result, window_end,
                           foreign_cut=cuts[1]["ledger_cut_sha256"] if index == 0 else None)

    engine.dispose()
    reader = engine.execution_options(isolation_level="REPEATABLE READ")
    with reader.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        before = _read_all(conn, boundary, cuts, window_end)
        assert tuple(row[1] for row in before) == (3, 1, 1)
        assert tuple(row[5:8] for row in before) == ((726, 1800, 0), (1000, 0, 0), (1000, 0, 0))
        assert tuple(row[8:14] for row in before) == tuple(tuple(asdict(result).values()) for result in _EXPECTED_METRICS)
    with engine.begin() as conn:
        _settle(conn, q0)
    with reader.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        _assert_committed_settlement(conn, q0)
        assert ledger._tail(conn, q0, 4)[-1] == "T1_RELEASE"
        assert _read_all(conn, boundary, cuts, window_end) == before
