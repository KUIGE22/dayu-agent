"""用同一 Q53 的获批官方收盘网格验证 O41 收益和 ACK 恢复。"""

from datetime import datetime, timedelta
from hashlib import sha256
from json import loads
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, PoolProxiedConnection, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_common_forward_missing as missing
from tests.integration.investment import test_b0_common_outcome_cut as cuts
from tests.integration.investment import test_b0_common_outcome_mark_grid as grid
from tests.integration.investment import test_b0_o44_planner_bytes as codec
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as o44
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment import test_b0_three_arm_outcome_persistence as three
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)

pytestmark = pytest.mark.integration
_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/common-forward-return-present.sql"
_PIN = "231726422db337a0af3efd6959ea78335e0c1e3e0dc4bb0ce3be0c2488d98e91"
_TABLE = "dayu_platform.staged_common_forward_return_approvals_v1"
_WRITE = text(f"SELECT f.* FROM dayu_platform._seal_common_forward_present_v1({missing._CALL_ARGS}) f")
_REGISTER = text(f"""
    INSERT INTO {_TABLE} (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256,
        benchmark_security_id,return_method_version,mark_grid_sha256,review_id,review_sha256
    ) VALUES ({cuts._CUT_ARGS},:benchmark_security_id,1,:mark_grid_sha256,:release_review_id,:release_review_sha256)
    RETURNING approved_at
""")
_APPROVED = text("""
    SELECT DISTINCT g.mark_grid_sha256
    FROM dayu_platform.common_outcome_snapshots s
    JOIN dayu_platform.staged_outcome_mark_grid_approvals_v1 a
    USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
           outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
    CROSS JOIN LATERAL dayu_platform._derive_approved_outcome_mark_grid_v1(s,a) g
    WHERE (s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version)
         =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version)
""")
_VERIFY = text("""
    SELECT v.* FROM dayu_platform.common_outcome_snapshots s
    JOIN dayu_platform.common_forward_return_snapshots f
    USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
           outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
    CROSS JOIN LATERAL dayu_platform._verify_common_forward_present_v1(s,f) v
    WHERE (s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version,f.unit_id)
         =(:tenant_id,:outcome_snapshot_id,:outcome_snapshot_version,:unit_id)
""")
_ACK = "synthetic O41 positive commit acknowledgement loss"


def install_common_forward_present_fixture(conn: Connection) -> None:
    """安装固定正向候选，摘要失配时抛异常。"""
    conn.exec_driver_sql(codec._pinned(_SQL, _PIN).decode(), execution_options=archive._NO_PARAMETERS)


def seed_forward_benchmark_fixture(conn: Connection, tenant: UUID) -> UUID:
    """为合成回归持久化独立本位币基准证券。"""
    company, benchmark = uuid4(), uuid4()
    params = {"tenant": tenant, "company": company, "benchmark": benchmark, "ticker": f"FWD-{benchmark.hex}"}
    conn.execute(text("INSERT INTO dayu_platform.companies (id,legal_name) VALUES (:company,'Synthetic forward')"), params)
    conn.execute(text("""
        INSERT INTO dayu_platform.securities (id,company_id,ticker,exchange_mic,security_type,currency)
        VALUES (:benchmark,:company,:ticker,'XNYS','equity','USD')
    """), params)
    return benchmark


def bind_common_forward_present_fixture(conn: Connection, keys: Row, *, marks: grid.Marks, benchmark: UUID) -> Row:
    """在共同 DRAFT 上审批同一市场网格与精确基准、方法。"""
    params = grid.bind_daily_mark_grid_fixture(conn, keys, marks=marks)
    params.update({
        "benchmark_security_id": benchmark,
        "mark_grid_sha256": conn.execute(_APPROVED, keys).scalar_one(),
        "release_review_id": uuid4(),
        "release_review_sha256": sha256(b"synthetic independent forward method review").hexdigest(),
    })
    assert isinstance(conn.execute(_REGISTER, params).scalar_one(), datetime)
    return params


def _daily_boundary(admin: Engine) -> tuple[Row, datetime, datetime]:
    """用原 O33 验收夹具建立两日网格边界，复用当次封存成本父链。"""
    unit, prior = cuts._install_and_seed(admin)
    end = prior["cost_cutoff_at"]
    assert isinstance(end, datetime)
    start = end - timedelta(days=1)
    with admin.begin() as conn:
        missing.install_forward_missing_fixture(conn)
        grid.install_outcome_mark_grid_fixture(conn)
        install_common_forward_present_fixture(conn)
        v6._tenant(conn, prior)
        assert conn.execute(text("""
            DELETE FROM dayu_platform.common_outcome_snapshots
            WHERE tenant_id=:tenant_id AND outcome_snapshot_id=:outcome_snapshot_id AND snapshot_state='DRAFT'
        """), prior).rowcount == 1
        assert conn.execute(text("""
            UPDATE dayu_platform.quant_policy_snapshots SET return_window_seconds=86400 WHERE tenant_id=:tenant_id
        """), prior).rowcount == 1
        scope = {k: unit[k] for k in three._EXPERIMENT}
        policy = dict(conn.execute(cuts._POLICY, scope).mappings().one())
        cost = {k: prior[k] for k in (
            "horizon_id", "cost_cutoff_at", "cost_set_id", "cost_set_version", "cost_set_sha256", "evaluation_version",
        )}
        draft = three._insert_draft(conn, scope, policy, cost, start, end, end, forward_count=1)
    return {**unit, **draft, "tenant": unit["tenant_id"]}, start, end


def test_positive_forward_row_and_cross_owner_returns_replay_exactly_after_commit_ack_loss(
    shadow_v6_candidate_pg: tuple[Engine, Engine], monkeypatch: pytest.MonkeyPatch,
) -> None:
    """从四个原生收盘价写入 Q67，并在独立后端重新验证整数收益。"""
    admin, app = shadow_v6_candidate_pg
    keys, start, end = _daily_boundary(admin)
    tenant, security = keys["tenant_id"], keys["security_id"]
    assert isinstance(tenant, UUID) and isinstance(security, UUID)
    with admin.begin() as conn:
        v6._tenant(conn, keys)
        benchmark = seed_forward_benchmark_fixture(conn, tenant)
        marks = ((security, start, 137), (security, end, 154), (benchmark, start, 103), (benchmark, end, 100))
        approved = bind_common_forward_present_fixture(conn, keys, marks=marks, benchmark=benchmark)
        with pytest.raises(DBAPIError) as immutable, conn.begin_nested():
            conn.exec_driver_sql(f"UPDATE {_TABLE} SET review_sha256=repeat('a',64)")
        o44._assert_rejection(immutable.value, "55000", "SHADOW_REQUEST_IMMUTABLE")
    v6._assert_rejected(app, _WRITE, keys, "42501", "permission denied for function _seal_common_forward_present_v1")

    rr = admin.execution_options(isolation_level="REPEATABLE READ")
    with rr.begin() as conn:
        v6._tenant(conn, keys)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        with pytest.raises(DBAPIError) as draft, conn.begin_nested():
            conn.execute(_WRITE, keys).one()
        o44._assert_rejection(draft.value, "23514", "COMMON_FORWARD_PRESENT_SOURCE_INVALID")
        conn.exec_driver_sql("RESET ROLE")
        assert len(cuts.owner_cut_rows(conn, keys)) == 3
        with pytest.raises(DBAPIError) as late, conn.begin_nested():
            conn.execute(_REGISTER, approved).one()
        o44._assert_rejection(late.value, "23514", "COMMON_FORWARD_RETURN_APPROVAL_REQUIRES_DRAFT_GRID")

    actual: Row = {}
    commit = admin.dialect.do_commit
    with rr.connect() as writer:
        first_backend = writer.connection.driver_connection

        def commit_then_lose_ack(connection: PoolProxiedConnection) -> None:
            """在实际提交之后注入首个连接的 ACK 丢失。"""
            commit(connection)
            if connection.driver_connection is first_backend:
                raise OSError(_ACK)

        with monkeypatch.context() as patch:
            patch.setattr(admin.dialect, "do_commit", commit_then_lose_ack)
            with pytest.raises(OSError, match=_ACK), writer.begin():
                v6._tenant(writer, keys)
                writer.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
                actual.update(writer.execute(_WRITE, keys).mappings().one())
        writer.invalidate()

    assert actual["state"] == "SEALED" and actual["missing_reason"] is None
    assert actual["benchmark_security_id"] == benchmark and actual["source_item_count"] == 5
    source = actual["source_manifest_bytes"]
    assert isinstance(source, bytes)
    evidence = loads(source)
    assert [item["role"] for item in evidence] == [
        "TARGET_START", "TARGET_END", "BENCHMARK_START", "BENCHMARK_END", "REPLAYABLE_RETURN",
    ]
    expected = (124087, -29126, 153213, actual["source_manifest_root_sha256"])
    with rr.begin() as conn:
        assert conn.connection.driver_connection is not first_backend
        v6._tenant(conn, keys)
        conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
        assert dict(conn.execute(_WRITE, keys).mappings().one()) == actual
        assert tuple(conn.execute(_VERIFY, keys).one()) == expected
        assert conn.execute(missing._COUNT, keys).scalar_one() == 1
        with pytest.raises(DBAPIError) as overflow, conn.begin_nested():
            conn.exec_driver_sql("SELECT dayu_platform._staged_forward_return_ppm_v1(1,9223372036854775807)")
        o44._assert_rejection(overflow.value, "22003", "COMMON_FORWARD_RETURN_PPM_OVERFLOW")
