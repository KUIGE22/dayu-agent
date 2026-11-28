"""在隔离 PostgreSQL 共装原 O15 时钟证明和 B5 公共截点候选。"""

from pathlib import Path

from sqlalchemy import Connection

from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive

_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114"
_SOURCES = (
    ("brief-o15-terminal-clock-proof.sql", "7f8433650725e6df62cd49cb3bf2cb7c192d5385f33d899e2290510142ea7c50"),
    ("settled-checkpoint-buy-evidence.sql", "fa2482e9c9d52b86323ba372c7bbd50ef6b2f50c240a002a4607ac33cc61ce3c"),
    ("settled-checkpoint-sell-evidence.sql", "d0db46a5f83aa9c403ed5f216129b667af673d7d81e1d1929c6ce0c856c4ed00"),
    ("held-settled-common-stage.sql", "8f4ea95f057dc189219f2f407448af66ff77a586f009347ca3ce73dafa24000b"),
)


def install_b5_settled_stage_fixture(conn: Connection) -> None:
    """参数为已安装原 O33、持仓估值及保护 SELL 的管理事务，摘要不符时抛断言。"""
    for name, fingerprint in _SOURCES:
        conn.exec_driver_sql(codec._pinned(_SQL / name, fingerprint).decode(), execution_options=archive._NO_PARAMETERS)
