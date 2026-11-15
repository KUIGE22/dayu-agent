"""用真实公开 BUY、原 O15 和合成审批标记验收 O34 原生持仓及重放。"""

from datetime import datetime, timedelta
from decimal import Decimal
from functools import partial
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_buy_fill_review_same_cut as execution
from tests.integration.investment import test_b0_buy_fill_settlement_chain as settlement
from tests.integration.investment import test_b0_common_outcome_cut as cuts
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_common_outcome_mark_grid as marks
from tests.integration.investment import test_b0_cut_sealed_metrics_persistence as costs
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_provider_operation_c1_compat as billing
from tests.integration.investment import test_b0_same_unit_peer_veto as peers
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SOURCE = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/common-outcome-held-valuation.sql"
_PIN = "4c6d39a084b21729e9a0e71f05bc2d80ae08392addfdcd61e18d062fb88c1f99"
_ENTRY = "_generate_held_lot_shadow_portfolio_snapshot_v1"
_CAPTURE = text(f"""
    SELECT q.* FROM dayu_platform.{_ENTRY}(
        {cuts._CUT_ARGS},CAST(:arm_code AS varchar),CAST(:ledger_cut_sha256 AS char(64))) q
""")
_EVIDENCE = text("""
    SELECT e.arm_code,e.cash_rows,e.lot_rows,e.reservation_rows,e.terminal_marks,e.portfolio_snapshot_sha256
    FROM dayu_outcome_held.valuation_evidence_v1 e
    WHERE (e.tenant_id,e.outcome_snapshot_id,e.outcome_snapshot_version)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version)
    ORDER BY e.arm_code
""")
_Q54 = text("""
    SELECT q.* FROM dayu_platform.shadow_portfolio_snapshots q
    WHERE (q.tenant_id,q.outcome_snapshot_id,q.outcome_snapshot_version)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version)
    ORDER BY q.arm_code
""")
_INVALID = "OUTCOME_HELD_VALUATION_SOURCE_INVALID"
_ACK = "synthetic O34 held valuation COMMIT ACK lost"
_Row = three._Row
_PRICE = 151


def install_held_valuation_fixture(conn: Connection) -> None:
    """在原 O33 阶段守卫和估值网格后安装固定摘要；漂移时抛出异常。"""
    conn.exec_driver_sql(codec._pinned(_SOURCE, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def _capture(conn: Connection, cut: _Row) -> _Row:
    """以 owner 的当前事务读取一条原 Q54，父键或估值内容漂移时抛出数据库异常。"""
    return dict(conn.execute(_CAPTURE, cut).mappings().one())


def _bind_mark(conn: Connection, keys: _Row, security: UUID, end: datetime) -> None:
    """在 DRAFT 上绑定同本位币合成审批标记，市场证明或物理父键不符时抛异常。"""
    marks.bind_daily_mark_grid_fixture(conn, keys, marks=((security, end, _PRICE),))


def _seal_cost(resolution: _Row, conn: Connection, experiment: _Row, stamp: datetime, xid: int) -> _Row:
    """将同一实际研究结果封存为共同截点 Q70；源实验偏差时抛断言。"""
    assert all(resolution[name] == experiment[name] for name in three._EXPERIMENT)
    cost = billing.seal_prepared_sent_cost_fixture(conn, resolution, stamp, xid)
    return {name: cost[name] for name in (*costs._COST_KEY, "cost_set_sha256")}


def _capture_cut_with_ack_loss(
    rr: Engine, keys: _Row, monkeypatch: pytest.MonkeyPatch,
) -> tuple[dict[str, _Row], dict[str, _Row], int]:
    """同事务保存 Q85 与两臂 Q54，真实提交后注入 ACK 丢失；返回原结果和后端键。"""
    first: dict[str, _Row] = {}
    captured: dict[str, _Row] = {}
    writer_pid: int | None = None
    commit = rr.dialect.do_commit
    with rr.connect() as writer:
        backend = writer.connection.driver_connection

        def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
            """首次实际提交后仅对当前后端抛出确认错误。"""
            commit(connection)
            if connection.driver_connection is backend:
                raise OSError(_ACK)

        with monkeypatch.context() as patch:
            patch.setattr(rr.dialect, "do_commit", commit_then_lose_ack)
            with pytest.raises(OSError, match=_ACK), writer.begin():
                writer_pid = writer.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
                v6._tenant(writer, keys)
                captured.update({str(row["arm_code"]): row for row in cuts.owner_cut_rows(writer, keys)})
                writer.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
                with pytest.raises(DBAPIError) as crossed, writer.begin_nested():
                    _capture(writer, {**captured["Q0"], "ledger_cut_sha256": captured["A1"]["ledger_cut_sha256"]})
                o44._assert_rejection(crossed.value, "23514", _INVALID)
                for arm in ("Q0", "A1"):
                    first[arm] = _capture(writer, captured[arm])
                    assert _capture(writer, captured[arm]) == first[arm]
        writer.invalidate()
    assert isinstance(writer_pid, int)
    return captured, first, writer_pid


def _assert_values(row: _Row, cut: _Row, cash: int, market_value: int) -> None:
    """验证原生截点根及三项估值，差异时抛断言。"""
    for key in ("ledger_cut_sha256", "economic_commit_ordinal", "economic_manifest_root_sha256", "economic_commit_sha256"):
        assert row[key] == cut[key]
    assert row["lots_sha256"] == cut["lot_root_sha256"]
    assert (row["cash_minor"], row["market_value_minor"], row["reserved_minor"]) == (
        Decimal(cash), Decimal(market_value), Decimal(0),
    )


def test_held_valuation_counts_pending_once_then_replays_after_actual_o15(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """原 Q0 FILL 到 O15 之间跨两个 Q53 截点，验证新旧证据及只读回读。"""
    admin, app = shadow_v6_candidate_pg
    execution._install_lanes(admin)
    monkeypatch.setattr(settlement, "_DUE_LEAD", timedelta(seconds=55))
    unit, claim = execution._fill_buy(admin, app, monkeypatch)
    security = unit["security_id"]
    assert isinstance(security, UUID)
    three._seed_peer_portfolios(admin, unit)
    ledger_source = {"tenant": unit["tenant_id"]}

    with admin.begin() as conn:
        v6._tenant(conn, ledger_source)
        peers._peer_opening(conn, unit, execution._durable_mark(conn, claim))
        final._install_final(conn)
        marks.install_outcome_mark_grid_fixture(conn)
        install_held_valuation_fixture(conn)
    resolution = execution._prepare_sent_cost(admin, app, unit)
    draft, stamp, _ = cuts.make_draft(admin, unit, cost_at_cut=partial(_seal_cost, resolution))
    boundary = {**draft, **ledger_source}
    with admin.begin() as conn:
        v6._tenant(conn, ledger_source)
        _bind_mark(conn, boundary, security, stamp)
    v6._assert_rejected(
        app, _CAPTURE, {**boundary, "arm_code": "Q0", "ledger_cut_sha256": "0" * 64},
        "42501", f"permission denied for function {_ENTRY}",
    )

    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    first_cuts, first, writer_pid = _capture_cut_with_ack_loss(rr, boundary, monkeypatch)
    assert first_cuts["Q0"]["economic_commit_ordinal"] == 3
    _assert_values(first["Q0"], first_cuts["Q0"], 726, 12 * _PRICE)
    _assert_values(first["A1"], first_cuts["A1"], 1000, 10 * _PRICE)

    execution._settle_buy(admin, app, unit, claim)
    with rr.begin() as observer:
        assert observer.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one() != writer_pid
        v6._tenant(observer, boundary)
        evidence_before = observer.execute(_EVIDENCE, boundary).all()
        q0 = {r.arm_code: r for r in evidence_before}["Q0"]
        assert sorted((int(lot["quantity"]), int(lot["settled_quantity"])) for lot in q0.lot_rows) == [(2, 0), (10, 10)]
        assert len(q0.reservation_rows) == 1 and int(q0.reservation_rows[0]["remaining_amount"]) == 0
        assert len(q0.terminal_marks) == 1 and int(q0.terminal_marks[0]["price_minor"]) == _PRICE
        assert q0.portfolio_snapshot_sha256 == first["Q0"]["portfolio_snapshot_sha256"]
        observer.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert _capture(observer, first_cuts["Q0"]) == first["Q0"]
        assert _capture(observer, first_cuts["A1"]) == first["A1"]
        with pytest.raises(DBAPIError) as late, observer.begin_nested():
            _capture(observer, first_cuts["A2"])
        o44._assert_rejection(late.value, "23514", "OUTCOME_HELD_VALUATION_REQUIRES_ORIGINAL_CUT_TRANSACTION")

    def retained_cost(_conn: Connection, experiment: _Row, _stamp: datetime, _xid: int) -> _Row:
        """第二次估值沿用同一已封存 Q70，实验键漂移时抛断言。"""
        assert all(experiment[name] == boundary[name] for name in three._EXPERIMENT)
        return {name: boundary[name] for name in (*costs._COST_KEY, "cost_set_sha256")}

    with rr.begin() as writer:
        second, end, _ = cuts.make_draft_in_transaction(writer, unit, cost_at_cut=retained_cost, forward_count=0)
        _bind_mark(writer, second, security, end)
        second_cuts = cuts.owner_cut_rows(writer, second)
        writer.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        second_rows = [_capture(writer, cut) for cut in second_cuts]
    assert [row["economic_commit_ordinal"] for row in second_rows] == [4, 1, 1]
    for row, cut, cash, quantity in zip(second_rows, second_cuts, (726, 1000, 1000), (12, 10, 10), strict=True):
        _assert_values(row, cut, cash, quantity * _PRICE)

    with rr.begin() as observer:
        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
        assert observer.execute(_EVIDENCE, boundary).all() == evidence_before
        assert [dict(row) for row in observer.execute(_Q54, boundary).mappings()] == [first["A1"], first["Q0"]]
        assert [dict(row) for row in observer.execute(_Q54, second).mappings()] == [*second_rows[1:], second_rows[0]]
        settled = {r.arm_code: r for r in observer.execute(_EVIDENCE, second)}["Q0"]
        assert sorted((int(lot["quantity"]), int(lot["settled_quantity"])) for lot in settled.lot_rows) == [(2, 2), (10, 10)]
