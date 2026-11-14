"""隔离运行固定 Q76 owner 候选的薄调用器。"""

from pathlib import Path

from sqlalchemy import Connection, text

from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment.test_b0_o44_planner_bytes import _pinned
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import _OWNER
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

Row = dict[str, SqlScalar]
_SOURCE = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/settled-checkpoint-observation.sql"
_SHA = "da80a9ea8e7e802d9ced3dbf7abd598ce54b4785364ea332e5747991ad4b17fb"
_SQL = text("""
    SELECT o.* FROM dayu_shadow_execution._observe_settled_checkpoint_at_cut_v1(
        :tenant_id, :outcome_snapshot_id, :outcome_snapshot_version, CAST(:outcome_snapshot_sha256 AS character(64)),
        CAST(:ledger_cut_sha256 AS character(64)), :checkpoint_id, :checkpoint_version
    ) AS o
""")


def install_settled_observation_fixture(conn: Connection) -> None:
    """在隔离库安装摘要固定的 Q76 候选。"""
    conn.exec_driver_sql(_pinned(_SOURCE, _SHA).decode(), execution_options=archive._NO_PARAMETERS)


def observe_settled_checkpoint(conn: Connection, cut: Row, checkpoint: Row) -> Row:
    """在同一根事务内用私有 owner 入口写入或恢复已存在回执。"""
    keys = {**cut, "checkpoint_id": checkpoint["checkpoint_id"], "checkpoint_version": checkpoint["checkpoint_version"]}
    conn.exec_driver_sql(f"SET LOCAL ROLE {_OWNER}")
    observed = dict(conn.execute(_SQL, keys).mappings().one())
    conn.exec_driver_sql("RESET ROLE")
    return observed
