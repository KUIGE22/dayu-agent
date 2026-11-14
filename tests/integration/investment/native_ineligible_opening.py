"""用原 O44 开仓权限为全 INELIGIBLE 的三个合成组合保留现金账本。"""

from datetime import datetime

from sqlalchemy import Connection, text

from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_portfolio_genesis_foreign_keys as genesis
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment.o15_admission_history import seed_cash
from tests.integration.investment.o15_fill_manifest import seed_opening_cash_ledger

_PORTFOLIOS = text(f"""
    SELECT p.* FROM dayu_platform.shadow_portfolios p WHERE {three._EXPERIMENT_FILTER}
    ORDER BY {three._ARM_ORDER},portfolio_id,portfolio_version FOR UPDATE
""")


def fund_ineligible_genesis_portfolios(
    conn: Connection, experiment: three._Row, opening_at: datetime,
) -> None:
    """用指定合成时点为现有 Q0/A1/A2 创世组合开仓，键或原账本约束失配时失败。"""
    portfolios = [dict(row) for row in conn.execute(_PORTFOLIOS, experiment).mappings()]
    assert tuple((row["arm_code"], row[genesis._HEAD[0]]) for row in portfolios) == (
        ("Q0", 0), ("A1", 0), ("A2", 0),
    )
    for portfolio in portfolios:
        authority = runtime._append(
            conn, portfolio, runtime._OPENING, overrides={"operation_time": opening_at},
        )
        opened = genesis._cas_head(conn, portfolio, authority)
        assert opened is not None and authority["economic_commit_ordinal"] == 1
        seed_opening_cash_ledger(conn, authority, seed_cash(conn, opened))
