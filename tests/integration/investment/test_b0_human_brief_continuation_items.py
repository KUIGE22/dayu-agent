"""在原 BUY/O15、三臂 O33 封存后验证 O42 的确证空续办集合。"""

from pathlib import Path

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_brief_settlement_knowledge_cut as knowledge
from tests.integration.investment import test_b0_common_outcome_coverage as coverage
from tests.integration.investment import test_b0_common_outcome_final as final
from tests.integration.investment import test_b0_eligible_outcome_publication as native_seal
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/human-brief-continuation-items.sql"
_PIN = "c02095b084eb321891b5f5db6fa29ad5efa88c386043f43b09d22706edd468d0"
_READ = text("""
    SELECT i.* FROM dayu_platform.common_outcome_snapshots s
    JOIN dayu_platform.settlement_knowledge_commits k
      USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
    CROSS JOIN LATERAL dayu_platform._read_brief_continuation_items_v1(
        s,k,s.as_of_at+CAST(:observation_drift_us AS integer)*interval '1 microsecond') i
    WHERE s.tenant_id=:tenant_id AND s.outcome_snapshot_id=:outcome_snapshot_id AND k.knowledge_commit_ordinal=:ordinal
""")
_PRIVATE = text("""
    SELECT * FROM dayu_platform._read_brief_continuation_items_v1(
        NULL::dayu_platform.common_outcome_snapshots,NULL::dayu_platform.settlement_knowledge_commits,NULL::timestamptz)
""")


def install_human_brief_continuation_items_fixture(conn: Connection) -> None:
    """安装固定字节的私有 Q72 续办来源，SQL 或摘要失配时报错。"""
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def test_o42_authenticates_empty_continuations_after_native_o33_publication(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """独立会话读取真实封存、终态 Q78 与非终态旧 Q78；错误不得静默空集。"""
    admin, app = shadow_v6_candidate_pg
    # 复用整条真实公开写入链，且让准备过程经原测试的业务断言。
    native_seal.test_o33_publishes_eligible_realized_and_forward_outcomes_from_original_buy(
        shadow_v6_candidate_pg, monkeypatch,
    )
    with admin.begin() as conn:
        knowledge.install_brief_settlement_cut_fixture(conn)
        install_human_brief_continuation_items_fixture(conn)
        common: final._Row = dict(conn.execute(text("""
            SELECT s.* FROM dayu_platform.common_outcome_snapshots s WHERE (s.snapshot_state,s.row_version)=('SEALED',2)
        """)).mappings().one())
    keys = {**common, "tenant": common["tenant_id"], "observation_drift_us": 0}
    v6._assert_rejected(app, _PRIVATE, keys, "42501", "permission denied for function _read_brief_continuation_items_v1")
    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    # 竞争事务模拟原 O15 已取得 Q48、尚未等待 Q79 的时刻。
    with admin.begin() as competing:
        v6._tenant(competing, keys)
        checkpoint_locks = competing.execute(text("""
            SELECT checkpoint_id FROM dayu_platform.unit_arm_continuation_checkpoints
            WHERE (tenant_id,experiment_id) = (:tenant_id,:experiment_id)
            ORDER BY checkpoint_id FOR UPDATE
        """), keys).all()
        assert len(checkpoint_locks) == 3
        with rr.begin() as conn:
            conn.exec_driver_sql("SET LOCAL lock_timeout='600ms'")
            v6._tenant(conn, keys)
            cut = knowledge._capture(conn, keys)
            assert cut["knowledge_commit_ordinal"] == 4
            conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
            assert conn.execute(_READ, {**keys, "ordinal": 4}).all() == []
            for changes, expected in (
                ({"ordinal": 2}, ("55000", "BRIEF_OPEN_CONTINUATION_SOURCE_UNAVAILABLE")),
                ({"ordinal": 0}, ("23514", "OUTCOME_BRIEF_CONTINUATION_SOURCE_INVALID")),
                ({"ordinal": 4, "observation_drift_us": 1}, ("23514", "OUTCOME_BRIEF_CONTINUATION_SOURCE_INVALID")),
            ):
                with pytest.raises(DBAPIError) as rejected, conn.begin_nested():
                    conn.execute(_READ, {**keys, **changes}).all()
                coverage._assert_error(rejected.value, expected)

    # Q10 的后续生命周期合法保留原 frozen tuple，旧 Q53/Q78 证据仍可读回。
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        assert conn.execute(text("""
            UPDATE dayu_platform.quant_experiments SET state='EVALUATED',row_version=row_version+1
            WHERE (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
                =(:tenant_id,:experiment_id,:experiment_version,:experiment_config_sha256) AND state='FROZEN'
        """), keys).rowcount == 1
    with rr.begin() as conn:
        v6._tenant(conn, keys)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert conn.execute(_READ, {**keys, "ordinal": 4}).all() == []
