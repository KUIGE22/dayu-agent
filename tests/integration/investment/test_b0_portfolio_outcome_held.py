"""在原 P1 同截面验证有持仓 O35 与纯核逐项一致及 ACK 恢复。"""

from datetime import datetime, timedelta
from functools import partial
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.portfolio_performance import (
    PortfolioMetricArmV1,
    PortfolioMetricFillContributionV1,
    PortfolioMetricInputsV1,
    PortfolioMetricResultV1,
    PortfolioMetricValuedPointV1,
    compute_portfolio_metrics_v1,
)
from tests.integration.investment import test_b0_buy_fill_review_same_cut as execution
from tests.integration.investment import test_b0_buy_fill_settlement_chain as settlement
from tests.integration.investment import test_b0_common_outcome_cut as ingress
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_common_outcome_held_valuation as held
from tests.integration.investment import test_b0_common_outcome_mark_grid as grid
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_portfolio_outcome_cash as arm_cost
from tests.integration.investment import test_b0_same_cut_portfolio_metrics as metrics
from tests.integration.investment import test_b0_same_unit_peer_veto as peers
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_PATH = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114"
_PIN = "28740c0e8221fe4d60908a4460e426c57dadeea100a218534ec35336f70d3ecc"
_ENTRY = "_generate_held_lot_portfolio_outcome_v1"
_CALL = text(f"SELECT o.* FROM dayu_platform.{_ENTRY}({arm_cost._ARGS}) o")
_ROWS = text("""
    SELECT o.* FROM dayu_platform.portfolio_outcomes o
    WHERE (o.tenant_id,o.outcome_snapshot_id,o.outcome_snapshot_version)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version)
    ORDER BY array_position(ARRAY['Q0','A1','A2'],o.arm_code::text)
""")
_START_PRICE = 176
_PEAK_PRICE = 200
_CLOSE_PRICE = 151
_ACK = "synthetic O35 held portfolio COMMIT ACK lost"
_INVALID = "HELD_PORTFOLIO_OUTCOME_SOURCE_INVALID"
_Row = three._Row


def install_held_portfolio_outcome_fixture(conn: Connection) -> None:
    """按固定摘要安装费用读取器和 O35 持仓函数；漂移时抛出异常。"""
    arm_cost.install_portfolio_arm_cost_fixture(conn)
    conn.exec_driver_sql(
        codec._pinned(_PATH / "portfolio-outcome-held.sql", _PIN).decode(), execution_options=archive._NO_PARAMETERS,
    )


def _oracle(conn: Connection, boundary: _Row, cuts: list[_Row]) -> list[PortfolioMetricResultV1]:
    """独立以原 Q71 账单和明确原账本事实调用 Python 核，父键异常时抛断言。"""
    arms = tuple(PortfolioMetricArmV1(arm_id, metrics.ArmCode(arm_code))
                 for arm_id, arm_code in conn.execute(metrics._ARMS, boundary))
    result: list[PortfolioMetricResultV1] = []
    for arm, cut in zip(arms, cuts, strict=True):
        assert arm.arm_code.value == cut["arm_code"]
        _, costs = three._read_arm_cost(conn, boundary, cut)
        q0 = arm.arm_code.value == "Q0"
        opening = PortfolioMetricValuedPointV1(0, 1000, 10 * _START_PRICE, 0, 0)
        peak = PortfolioMetricValuedPointV1(1, 1000, 10 * _PEAK_PRICE, 0, 0)
        closing = PortfolioMetricValuedPointV1(2, 726 if q0 else 1000, (12 if q0 else 10) * _CLOSE_PRICE, 0, 0)
        fills = (PortfolioMetricFillContributionV1(0, 274),) if q0 else ()
        result.append(compute_portfolio_metrics_v1(
            PortfolioMetricInputsV1(arm, arms, (opening, peak, closing), fills, (), costs), limits=metrics._LIMITS,
        ))
    return result


def _assert_late_window_rejected(rr: Engine, unit: _Row, resolution: _Row, security: UUID) -> None:
    """建立有完整获批标记及 Q54 的晚起点截面，证明 O35 拒绝重设期初。"""
    with rr.begin() as conn, conn.begin_nested() as scratch:
        v6._tenant(conn, {"tenant": unit["tenant_id"]})
        target_start = execution._OPENING_AT + timedelta(days=1)
        now = conn.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
        assert isinstance(now, datetime) and now - target_start > timedelta(days=1)
        window = (now - target_start) // timedelta(seconds=1)
        assert conn.execute(text("""
            UPDATE dayu_platform.quant_policy_snapshots SET return_window_seconds=:window
            WHERE tenant_id=:tenant_id
        """), {**unit, "window": window}).rowcount == 1
        draft, end, _ = ingress.make_draft_in_transaction(
            conn, unit, cost_at_cut=partial(held._seal_cost, resolution), forward_count=0,
        )
        start = end - timedelta(seconds=window)
        assert start > execution._OPENING_AT
        grid.bind_daily_mark_grid_fixture(
            conn, draft, marks=((security, start, _PEAK_PRICE), (security, end, _CLOSE_PRICE)),
        )
        q0, *_ = ingress.owner_cut_rows(conn, draft)
        assert q0["economic_commit_ordinal"] == 4 and q0["arm_code"] == "Q0"
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert held._capture(conn, q0)["market_value_minor"] == 12 * _CLOSE_PRICE
        with pytest.raises(DBAPIError) as late, conn.begin_nested():
            conn.execute(_CALL, q0).one()
        o44._assert_rejection(late.value, "23514", "HELD_PORTFOLIO_OUTCOME_INCEPTION_UNAVAILABLE")
        assert conn.execute(_ROWS, draft).all() == []
        scratch.rollback()


def _commit_outcomes(
    rr: Engine, boundary: _Row, arms: list[_Row], monkeypatch: pytest.MonkeyPatch,
) -> tuple[list[_Row], int]:
    """通过真实事务提交三臂 Q55 并丢弃 ACK，返回原生行以及首次后端 PID。"""
    result: list[_Row] = []
    pid: int | None = None
    commit = rr.dialect.do_commit
    with rr.connect() as writer:
        first_backend = writer.connection.driver_connection

        def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
            """对一个后端先真实提交再丢 ACK；其余连接正常提交。"""
            commit(connection)
            if connection.driver_connection is first_backend:
                raise OSError(_ACK)

        with monkeypatch.context() as patch:
            patch.setattr(rr.dialect, "do_commit", commit_then_lose_ack)
            with pytest.raises(OSError, match=_ACK), writer.begin():
                pid = writer.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one()
                v6._tenant(writer, boundary)
                writer.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
                for arm in arms:
                    result.append(dict(writer.execute(_CALL, arm).mappings().one()))
        writer.invalidate()
    assert isinstance(pid, int)
    return result, pid


def test_held_o35_uses_actual_buy_and_o15_ledger_ordered_mark_curve_and_same_costs(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """原结算后用首末原生报价和实际费用计算三臂，验证负收益、回撤和可靠重放。"""
    admin, app = shadow_v6_candidate_pg
    execution._install_lanes(admin)
    monkeypatch.setattr(settlement, "_DUE_LEAD", timedelta(seconds=35))
    unit, claim = execution._fill_buy(admin, app, monkeypatch)
    security = unit["security_id"]
    assert isinstance(security, UUID)
    three._seed_peer_portfolios(admin, unit)
    tenant = {"tenant": unit["tenant_id"]}
    with admin.begin() as conn:
        v6._tenant(conn, tenant)
        peers._peer_opening(conn, unit, execution._durable_mark(conn, claim))
        final._install_final(conn)
        grid.install_outcome_mark_grid_fixture(conn)
        held.install_held_valuation_fixture(conn)
        install_held_portfolio_outcome_fixture(conn)
    resolution = execution._prepare_sent_cost(admin, app, unit)
    execution._settle_buy(admin, app, unit, claim)
    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    _assert_late_window_rejected(rr, unit, resolution, security)
    draft, end, _ = ingress.make_draft(admin, unit, cost_at_cut=partial(held._seal_cost, resolution))
    boundary = {**draft, **tenant}
    with admin.begin() as conn:
        v6._tenant(conn, boundary)
        grid.bind_daily_mark_grid_fixture(
            conn, boundary, marks=(
                (security, execution._OPENING_AT, _START_PRICE),
                (security, execution._OPENING_AT + timedelta(days=1), _PEAK_PRICE),
                (security, end, _CLOSE_PRICE),
            ),
        )

    with rr.begin() as writer:
        v6._tenant(writer, boundary)
        arms = ingress.owner_cut_rows(writer, boundary)
        assert [arm["economic_commit_ordinal"] for arm in arms] == [4, 1, 1]
        writer.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        with pytest.raises(DBAPIError) as absent, writer.begin_nested():
            writer.execute(_CALL, arms[0]).one()
        o44._assert_rejection(absent.value, "23514", _INVALID)
        valuations = [held._capture(writer, arm) for arm in arms]
        assert writer.execute(_ROWS, boundary).all() == []
    v6._assert_rejected(
        app, _CALL, {**arms[0], **tenant}, "42501", f"permission denied for function {_ENTRY}",
    )
    with rr.begin() as writer:
        v6._tenant(writer, boundary)
        writer.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        with pytest.raises(DBAPIError) as foreign, writer.begin_nested():
            writer.execute(_CALL, {**arms[0], "ledger_cut_sha256": arms[1]["ledger_cut_sha256"]}).one()
        o44._assert_rejection(foreign.value, "23514", _INVALID)

    first, writer_pid = _commit_outcomes(rr, boundary, arms, monkeypatch)
    with rr.begin() as observer:
        observer.exec_driver_sql("SET TRANSACTION READ ONLY")
        expected = _oracle(observer, boundary, arms)
        assert [dict(row) for row in observer.execute(_ROWS, boundary).mappings()] == first
        assert [dict(row) for row in observer.execute(held._Q54, boundary).mappings()] == [*valuations[1:], valuations[0]]
    assert (expected[0].return_ppm, expected[0].drawdown_ppm, expected[0].turnover_ppm) == (-80434, 154000, 99275)
    assert expected[0].drawdown_ppm > -expected[0].return_ppm
    assert expected[0].model_cost_minor > 0
    assert expected[1].turnover_ppm == expected[2].turnover_ppm == 0
    for source, stored, result in zip(valuations, first, expected, strict=True):
        assert stored["portfolio_snapshot_sha256"] == source["portfolio_snapshot_sha256"]
        assert tuple(stored[name] for name in (
            "return_ppm", "drawdown_ppm", "turnover_ppm", "exposure_ppm", "fee_minor", "model_cost_minor",
        )) == (result.return_ppm, result.drawdown_ppm, result.turnover_ppm, result.exposure_ppm,
                result.fee_minor, result.model_cost_minor)
    with rr.begin() as observer:
        assert observer.exec_driver_sql("SELECT pg_catalog.pg_backend_pid()").scalar_one() != writer_pid
        v6._tenant(observer, boundary)
        observer.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert [dict(observer.execute(_CALL, arm).mappings().one()) for arm in arms] == first
