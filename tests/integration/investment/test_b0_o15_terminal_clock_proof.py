"""在隔离 PostgreSQL 证实原 O15 的结算时点与 P09 时间判定。"""

from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_buy_fill_review_same_cut as execution
from tests.integration.investment import test_b0_buy_fill_settlement_chain as settlement
from tests.integration.investment import test_b0_o15_replay_runtime as runtime
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/brief-o15-terminal-clock-proof.sql"
_SHA = "7f8433650725e6df62cd49cb3bf2cb7c192d5385f33d899e2290510142ea7c50"
_ENTRY = "_read_o15_settled_producer_clock_v1"
_NULL = text(f"""
    SELECT * FROM dayu_platform.{_ENTRY}(
        NULL::dayu_platform.shadow_settlement_obligation_events,NULL::dayu_platform.settlement_knowledge_commits)
""")
_READ = text(f"""
    SELECT p.*,e.created_at,e.business_effective_at,o.closed_at
    FROM dayu_platform.shadow_settlement_obligation_events e
    JOIN dayu_platform.settlement_knowledge_commits c USING
        (tenant_id,experiment_id,experiment_version,experiment_config_sha256,knowledge_commit_ordinal)
    JOIN dayu_platform.shadow_settlement_obligations o
        ON (e.tenant_id,e.obligation_id)=(o.tenant_id,o.obligation_id)
    CROSS JOIN LATERAL dayu_platform.{_ENTRY}(
        jsonb_populate_record(e,CAST(:mutate_event AS jsonb)),jsonb_populate_record(c,CAST(:mutate_commit AS jsonb))) p
    WHERE (e.tenant_id,e.obligation_id,e.event_kind)=(:tenant_id,:obligation_id,'SETTLED')
""")
_INVALID = "O15_SETTLED_PRODUCER_CLOCK_INVALID"


def test_original_o15_clock_is_verified_and_not_p09_terminal_equal(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """证明原 Q75/Q78 及结算账本时间一致，并保留不同的原经济时点。

    Args:
        shadow_v6_candidate_pg: 独占 PostgreSQL 的管理员与受限应用引擎。
        monkeypatch: 设置合成公开 BUY 结算窗口。
    Returns:
        无。
    Raises:
        AssertionError: 来源、时钟、权限或原持久状态偏离预期。
        DBAPIError: 发生未预期的数据库错误。
    """
    admin, app = shadow_v6_candidate_pg
    execution._install_lanes(admin)
    monkeypatch.setattr(settlement, "_DUE_LEAD", timedelta(seconds=30))
    unit, claim = execution._fill_buy(admin, app, monkeypatch)
    execution._settle_buy(admin, app, unit, claim)
    keys = {**unit, "tenant": unit["tenant_id"], "mutate_event": "{}", "mutate_commit": "{}"}
    with admin.begin() as conn:
        original = tuple(conn.execute(settlement._READ_ORIGINAL).scalars())
        conn.exec_driver_sql(codec._pinned(_SQL, _SHA).decode(), execution_options=archive._NO_PARAMETERS)
        persisted = runtime._snapshot(conn, unit)

    v6._assert_rejected(app, _NULL, keys, "42501", f"permission denied for function {_ENTRY}")
    with pytest.raises(DBAPIError) as mutable_snapshot, admin.begin() as conn:
        v6._tenant(conn, keys)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        conn.execute(_READ, keys).one()
    o44._assert_rejection(mutable_snapshot.value, "25001", "O15_CLOCK_PROOF_REQUIRES_STABLE_SNAPSHOT")

    with admin.execution_options(isolation_level="REPEATABLE READ").begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        v6._tenant(conn, keys)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        recorded, business, strict_equal, event_created, event_business, closed = conn.execute(_READ, keys).one()
        assert isinstance(recorded, datetime) and isinstance(business, datetime)
        assert recorded == event_created == closed
        assert business == event_business == unit["original_available_at"]
        assert business < recorded
        assert strict_equal is False
        for override in (
            {"mutate_event": '{"business_effective_at":"2000-01-01T00:00:00Z"}'},
            {"mutate_commit": '{"knowledge_commit_sha256":"' + "0" * 64 + '"}'},
        ):
            with pytest.raises(DBAPIError) as wrong_source, conn.begin_nested():
                conn.execute(_READ, {**keys, **override}).one()
            o44._assert_rejection(wrong_source.value, "23514", _INVALID)
        conn.exec_driver_sql("RESET ROLE")
        assert tuple(conn.execute(settlement._READ_ORIGINAL).scalars()) == original
        assert runtime._snapshot(conn, unit) == persisted
