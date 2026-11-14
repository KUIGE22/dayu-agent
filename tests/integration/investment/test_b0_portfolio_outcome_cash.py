"""在原 P1 验证现金组合 Q55 和同截面原始 Q70/Q71 归因。"""

from collections.abc import Callable
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_buy_fill_review_same_cut as public_cut
from tests.integration.investment import test_b0_common_outcome_cash_valuation as cash
from tests.integration.investment import test_b0_common_outcome_cut as ingress
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_cut_sealed_metrics_persistence as single
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_provider_operation_c1_compat as billing
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment import test_b0_three_arm_terminal_outcome as terminal
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_PATH = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114"
_SOURCES = (
    ("portfolio-outcome-arm-cost.sql", "1798544a124e1ba014782b8792fc7bfb20b67e6482ae4500c444bb82e6948803"),
    ("portfolio-outcome-cash.sql", "e5f1470ea663a1c4489f3ae211d137a2575a33fa8f69829fde1ab270597e9556"),
)
_ARGS = ingress._CUT_ARGS + ",CAST(:arm_code AS varchar),CAST(:ledger_cut_sha256 AS char(64))"
_OUTCOME = text(f"SELECT o.* FROM dayu_platform._generate_cash_only_portfolio_outcome_v1({_ARGS}) o")
_COST = text("""
    SELECT m.* FROM dayu_platform.common_outcome_snapshots s
    JOIN dayu_platform.common_outcome_ledger_cuts c USING (tenant_id,outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
    CROSS JOIN LATERAL dayu_platform._portfolio_outcome_arm_cost_v1(s,c) m
    WHERE s.tenant_id=:tenant_id AND s.outcome_snapshot_id=:outcome_snapshot_id AND c.arm_code=:arm_code
""")
_PERSISTED_COUNT = text("""
    SELECT count(*) FROM dayu_platform.portfolio_outcomes
    WHERE (tenant_id,outcome_snapshot_id,outcome_snapshot_version)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version)
""")
_ENDPOINTS = text("""
    SELECT t.created_at,q.return_observation_start_at,q.as_of_at,t.transaction_fingerprint,
           q.return_anchor_identity_sha256,q.evaluation_policy_sha256,q.cost_set_sha256
    FROM dayu_platform.common_outcome_ledger_cuts c
    JOIN dayu_platform.common_outcome_snapshots q USING (tenant_id,outcome_snapshot_id,outcome_snapshot_version)
    JOIN dayu_platform.shadow_ledger_transactions t USING (tenant_id,ledger_transaction_id,transaction_version,transaction_fingerprint)
    WHERE (c.tenant_id,c.outcome_snapshot_id,c.outcome_snapshot_version,c.arm_code)
        =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,:arm_code)
""")
_ACK = "synthetic O35 cash outcome commit acknowledgement loss"
_Row = three._Row


def install_portfolio_arm_cost_fixture(conn: Connection) -> None:
    """安装固定摘要的原 Q70/Q71 读取器，摘要失配时抛异常。"""
    source, digest = _SOURCES[0]
    conn.exec_driver_sql(codec._pinned(_PATH / source, digest).decode(), execution_options=archive._NO_PARAMETERS)


def _assert_late_window_rejected(
    rr: Engine, unit: _Row, cost_at_cut: Callable[[Connection, _Row, datetime, int], _Row],
) -> None:
    """持久开仓早于合法截点窗口时，验证真实 Q54 保留并且没有 Q55。"""
    with rr.begin() as conn, conn.begin_nested() as scratch:
        v6._tenant(conn, {"tenant": unit["tenant_id"]})
        assert conn.execute(text("""
            UPDATE dayu_platform.quant_policy_snapshots SET return_window_seconds=60
            WHERE tenant_id=:tenant_id
        """), unit).rowcount == 1
        boundary, _, _ = ingress.make_draft_in_transaction(conn, unit, cost_at_cut=cost_at_cut, forward_count=0)
        cuts = ingress.owner_cut_rows(conn, boundary)
        a1 = cuts[1]
        opening, window_start, terminal_at, *_ = conn.execute(_ENDPOINTS, a1).one()
        assert isinstance(opening, datetime) and isinstance(window_start, datetime) and isinstance(terminal_at, datetime)
        assert opening < window_start == terminal_at - timedelta(seconds=60)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert conn.execute(cash._CAPTURE, a1).mappings().one()["cash_minor"] == Decimal(1000)
        with pytest.raises(DBAPIError) as late, conn.begin_nested():
            conn.execute(_OUTCOME, a1).one()
        o44._assert_rejection(late.value, "23514", "CASH_PORTFOLIO_OUTCOME_INCEPTION_UNAVAILABLE")
        assert conn.execute(_PERSISTED_COUNT, a1).scalar_one() == 0
        scratch.rollback()


def test_cash_portfolio_outcome_uses_original_cost_set_and_replays(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """参数为隔离引擎和注入器。验证原账本、非零费用归属和恢复，遇失配抛断言。"""
    from tests.integration.investment import test_b0_common_outcome_held_valuation as held_value
    from tests.integration.investment import test_b0_common_outcome_mark_grid as grid
    from tests.integration.investment import test_b0_portfolio_outcome_held as held_outcomes

    admin, app = shadow_v6_candidate_pg
    public_cut._install_lanes(admin)
    unit, claim = public_cut._fill_buy(admin, app, monkeypatch)
    three._seed_peer_portfolios(admin, unit)
    resolution = public_cut._prepare_sent_cost(admin, app, unit)
    public_cut._settle_buy(admin, app, unit, claim)
    with admin.begin() as conn:
        final._install_final(conn)
        grid.install_outcome_mark_grid_fixture(conn)
        held_value.install_held_valuation_fixture(conn)
        held_outcomes.install_held_portfolio_outcome_fixture(conn)

    def cost_at_cut(conn: Connection, keys: _Row, stamp: datetime, xid: int) -> _Row:
        """参数为同截面键和时钟。封存原生 Q70/Q71，父链失配时抛异常。"""
        assert terminal._fields(resolution, three._EXPERIMENT) == keys
        cost = billing.seal_prepared_sent_cost_fixture(conn, resolution, stamp, xid)
        return terminal._fields(cost, (*single._COST_KEY, "cost_set_sha256"))

    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    _assert_late_window_rejected(rr, unit, cost_at_cut)
    boundary, _, _ = ingress.make_draft(admin, unit, cost_at_cut=cost_at_cut)
    with rr.begin() as conn:
        v6._tenant(conn, {"tenant": unit["tenant_id"]})
        cuts = ingress.owner_cut_rows(conn, boundary)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        snapshot = dict(conn.execute(cash._CAPTURE, cuts[1]).mappings().one())
        assert snapshot["cash_minor"] == Decimal(1000)
        owned = conn.execute(_COST, cuts[0]).mappings().one()
        assert (owned["invocation_count"], owned["entry_count"], owned["amount_minor"],
                owned["cost_basis"], owned["bill_state"]) == (1, 1, Decimal(100), "MAX", "UNAVAILABLE")
        assert owned["allocation_state"] == "ARM_ALLOCATED"

    request = {**cuts[1], "tenant": unit["tenant_id"]}
    v6._assert_rejected(app, _OUTCOME, request, "42501", "permission denied for function _generate_cash_only_portfolio_outcome_v1")
    retained: _Row = {}
    commit = rr.dialect.do_commit
    with rr.connect() as writer:
        backend = writer.connection.driver_connection

        def lose_ack(connection: PoolProxiedConnection) -> None:
            """参数为指定连接。先实际提交再模拟 ACK 丢失，提交失败向上传递。"""
            commit(connection)
            if connection.driver_connection is backend:
                raise OSError(_ACK)

        with monkeypatch.context() as patch:
            patch.setattr(rr.dialect, "do_commit", lose_ack)
            with pytest.raises(OSError, match=_ACK), writer.begin():
                v6._tenant(writer, request)
                writer.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
                with pytest.raises(DBAPIError) as wrong, writer.begin_nested():
                    writer.execute(_OUTCOME, {**request, "ledger_cut_sha256": cuts[2]["ledger_cut_sha256"]}).one()
                o44._assert_rejection(wrong.value, "23514", "CASH_PORTFOLIO_OUTCOME_SOURCE_INVALID")
                retained.update(writer.execute(_OUTCOME, request).mappings().one())
        writer.invalidate()

    assert retained["portfolio_snapshot_sha256"] == snapshot["portfolio_snapshot_sha256"]
    assert retained["source_cost_set_expected_invocation_count"] == 1
    assert (retained["arm_cost_allocation_state"], retained["arm_cost_entry_count"],
            retained["effective_cost_basis"], retained["billing_status"]) == ("ARM_EMPTY_ZERO_WEIGHT", 0, None, None)
    assert all(retained[key] == 0 for key in (
        "return_ppm", "drawdown_ppm", "turnover_ppm", "exposure_ppm", "fee_minor", "model_cost_minor",
    ))
    with rr.begin() as reader:
        assert reader.connection.driver_connection is not backend
        opening, window_start, terminal_at, fingerprint, anchor, policy, cost_set = reader.execute(_ENDPOINTS, request).one()
        assert isinstance(opening, datetime) and isinstance(window_start, datetime) and isinstance(terminal_at, datetime)
        assert window_start <= opening < terminal_at
        assert retained["input_manifest_sha256"] == codec._domain_hash(
            "DAYU_OUTCOME_CASH_PORTFOLIO_INPUT_V1",
            codec._canonical([
                str(snapshot["portfolio_snapshot_sha256"]), str(snapshot["input_manifest_sha256"]),
                str(request["ledger_cut_sha256"]), anchor, fingerprint,
                codec._epoch_microseconds(opening), codec._epoch_microseconds(terminal_at),
                policy, cost_set, str(retained["arm_cost_entry_manifest_root_sha256"]), 1,
            ]),
        )
        assert reader.execute(_PERSISTED_COUNT, request).scalar_one() == 1
        v6._tenant(reader, request)
        reader.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert dict(reader.execute(held_outcomes._VERIFY, request).mappings().one()) == retained
        with pytest.raises(DBAPIError) as missing, reader.begin_nested():
            reader.execute(_OUTCOME, cuts[2]).one()
        o44._assert_rejection(missing.value, "23514", "CASH_PORTFOLIO_OUTCOME_SOURCE_INVALID")
