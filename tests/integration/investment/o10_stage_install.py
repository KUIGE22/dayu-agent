"""在已装 O11 的隔离 PostgreSQL 安装原 C10/C12/QPOP 和两段受限入口。"""

from pathlib import Path

from sqlalchemy import Connection

from tests.integration.investment import test_b0_experiment_cas_storage_guards as cas
from tests.integration.investment import test_b0_experiment_population_guards as population
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive

_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114"
_SOURCES = (
    ("staged-o10-buy-veto-unit.sql", "5fe923995689ef322fd1cded4e44f9256768d3d6c9dfc288366a1f5ec6a4d35a"),
    ("staged-o09-buy-veto-population.sql", "05e642044c8ec0e8996692b0ac6365c751f830d9a2ff80d7eeb12b8908db77cc"),
)


def install_o10_buy_veto_population_fixture(conn: Connection) -> None:
    """参数为有原 C13、O11 的管理事务。按固定顺序安装，摘要漂移或数据库拒绝时传播异常。"""
    for path, sha in (
        *((cas._FIXTURE / name, pin) for name, pin in cas._SOURCES),
        *((population._FIXTURE / name, pin) for name, pin in population._FILES),
        *((_SQL / name, pin) for name, pin in _SOURCES),
    ):
        conn.exec_driver_sql(codec._pinned(path, sha).decode(), execution_options=archive._NO_PARAMETERS)
