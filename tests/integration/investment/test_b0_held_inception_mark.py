"""在原账本共同截点验证期初收盘来源和迟发报价的拒绝。"""

from datetime import datetime, timedelta
from typing import Literal

import pytest
from sqlalchemy import Connection, Engine
from sqlalchemy.exc import DBAPIError

from dayu.investment.domain.evidence import JsonValue
from tests.integration.investment import mixed_common_outcome_fixture as mixed
from tests.integration.investment import protected_shared_cut_market_fixture as market
from tests.integration.investment import test_b0_common_outcome_mark_grid as grid
from tests.integration.investment import test_b0_protected_shared_outcome_cut as shared
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("publication", ("exact", "prior", "late"))
def test_inception_mark_keeps_opening_and_rejects_late_publication(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
    publication: Literal["exact", "prior", "late"],
) -> None:
    """参数为隔离数据库、合成报价夹具和发布时间。结果、回执或回滚失配时抛异常。"""
    install_original = shared.install_b5_settled_stage_fixture
    bind_original = market.calendar.bind_complete_outcome_calendar_fixture
    quote_original = grid._source_quotes

    def install(conn: Connection) -> None:
        """参数为隔离安装连接；装入原有入口和固定候选，哈希失配时抛异常。"""
        install_original(conn)
        conn.exec_driver_sql(mixed.codec._pinned(mixed._INCEPTION_SQL, mixed._INCEPTION_PIN).decode(),
                             execution_options=mixed.archive._NO_PARAMETERS)

    def bind_prior(
        conn: Connection, keys: Row, start: datetime, end: datetime, patch: pytest.MonkeyPatch, *, marks: grid.Marks,
    ) -> Row:
        """从期初网格移除同期标记，保留更早收盘；原日历验证失败时抛异常。"""
        assert marks[1][1] == market._OPENING_AT
        return bind_original(conn, keys, start, end, patch, marks=(marks[0], *marks[2:]))

    def delayed_quotes(
        template: dict[str, JsonValue], marks: grid.Marks, instrument: dict[str, JsonValue],
        calendar: dict[str, JsonValue], *, mode: str,
    ) -> tuple[list[JsonValue], list[JsonValue]]:
        """让早于期初收盘的报价在期初后发布。返回原生输入；形状不符时抛断言。"""
        quotes, records = quote_original(template, marks, instrument, calendar, mode=mode)
        assert marks[0][1] < market._OPENING_AT and isinstance(first := quotes[0], dict)
        first["published_at"] = grid.sources._wire_timestamp(market._OPENING_AT + timedelta(seconds=1))
        return quotes, records

    monkeypatch.setattr(shared, "install_b5_settled_stage_fixture", install)
    if publication != "exact":
        monkeypatch.setattr(market.calendar, "bind_complete_outcome_calendar_fixture", bind_prior)
    if publication == "late":
        monkeypatch.setattr(grid, "_source_quotes", delayed_quotes)
        with pytest.raises(DBAPIError, match="HELD_PORTFOLIO_OUTCOME_SOURCE_INVALID"):
            shared.test_o33_seals_fixture_buy_o15_protected_sell_and_opening_controls(
                shadow_v6_candidate_pg, monkeypatch, 0, 0, 0, (1, "FILL_POSITION"), 10,
            )
        admin, _ = shadow_v6_candidate_pg
        with admin.begin() as conn:
            assert conn.exec_driver_sql("SELECT snapshot_state FROM dayu_platform.common_outcome_snapshots").scalar_one() == "DRAFT"
            for table in ("common_outcome_ledger_cuts", "shadow_portfolio_snapshots",
                          "portfolio_outcomes", "unit_arm_checkpoint_observation_receipts"):
                assert conn.exec_driver_sql(f"SELECT count(*) FROM dayu_platform.{table}").scalar_one() == 0
    else:
        shared.test_o33_seals_fixture_buy_o15_protected_sell_and_opening_controls(
            shadow_v6_candidate_pg, monkeypatch, 0, 0, 0, (1, "FILL_POSITION"), 10,
        )
