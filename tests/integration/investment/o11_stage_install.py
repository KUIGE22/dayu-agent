"""固定隔离 O11 候选及其原生 BUY 时钟和 VETO 证据依赖。"""

from pathlib import Path

from sqlalchemy import Connection

from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive

_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114"
_SOURCES = (
    ("brief-o15-terminal-clock-proof.sql", "7f8433650725e6df62cd49cb3bf2cb7c192d5385f33d899e2290510142ea7c50"),
    ("settled-checkpoint-buy-evidence.sql", "fa2482e9c9d52b86323ba372c7bbd50ef6b2f50c240a002a4607ac33cc61ce3c"),
    ("staged-o11-buy-veto-evidence.sql", "169cc2d89a695f970b79847021f22d6953d14a9a4650faaeb3247f6733f15661"),
    ("staged-o11-buy-veto-batch.sql", "2db20bacc92bfdb4b730f907c97a5a42840451d073ec8506caa2d8b0903549cf"),
)


def install_o11_buy_veto_fixture(conn: Connection) -> None:
    """参数为已安装原 C13 和受保护 BUY/peer 的管理事务，源摘要不符时抛断言。"""
    for name, sha in _SOURCES:
        conn.exec_driver_sql(codec._pinned(_SQL / name, sha).decode(), execution_options=archive._NO_PARAMETERS)
