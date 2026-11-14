"""在隔离 PostgreSQL 验证首笔 BUY 的原生 Q40/Q41/Q42 人口读取。"""

from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_o44_planner_bytes as frozen
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)
from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlScalar

pytestmark = pytest.mark.integration

_CANDIDATE = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/buy-source-population.sql"
_CANDIDATE_SHA = "54e7a2c738414975203939834c04b564a4443dcccfb19291d2781815f110617a"
_READ = text("""
    SELECT to_jsonb(result.proposal)::text, to_jsonb(result.line)::text, to_jsonb(result.risk)::text
    FROM dayu_shadow_execution._read_single_buy_population_v1(:tenant, :request) AS result
""")
_NATIVE = text("""
    SELECT to_jsonb(p)::text, to_jsonb(l)::text, to_jsonb(v)::text
    FROM dayu_platform.trade_proposals p
    JOIN dayu_platform.trade_proposal_lines l USING (tenant_id, proposal_id, proposal_version)
    JOIN dayu_platform.risk_verdicts v USING (tenant_id, proposal_id, proposal_version)
    WHERE p.tenant_id=:tenant AND p.proposal_id=:proposal AND p.proposal_version=:proposal_version
""")
_SCOPE = "tenant_id=:tenant AND proposal_id=:proposal AND proposal_version=:proposal_version"
_DEVIATIONS = {
    "draft": f"""
        UPDATE dayu_platform.trade_proposals SET state='DRAFT', sealed_at=NULL, row_version=0 WHERE {_SCOPE}
    """,
    "declared-population": f"""
        UPDATE dayu_platform.trade_proposals SET expected_line_count=2 WHERE {_SCOPE}
    """,
    "no-risk": f"DELETE FROM dayu_platform.risk_verdicts WHERE {_SCOPE}",
    "risk-quantity": f"""
        UPDATE dayu_platform.risk_verdicts
        SET current_quantity=current_quantity+1, accepted_target_quantity=accepted_target_quantity+1
        WHERE {_SCOPE}
    """,
}
_ACL = """
    SELECT owner.rolname::text, p.prosecdef, p.provolatile::text,
           ARRAY(SELECT DISTINCT g.grantee FROM pg_catalog.aclexplode(p.proacl) AS g)
    FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_roles owner ON owner.oid=p.proowner
    WHERE p.oid='dayu_shadow_execution._read_single_buy_population_v1(uuid,uuid)'::regprocedure
"""
_WRITE_COUNTS = """
    SELECT coalesce(sum(n_tup_ins),0), coalesce(sum(n_tup_upd),0), coalesce(sum(n_tup_del),0)
    FROM pg_catalog.pg_stat_xact_all_tables
    WHERE schemaname IN ('dayu_platform','dayu_shadow_execution')
"""


def _install(conn: Connection) -> None:
    """在独占连接安装已核验人口读取候选，摘要或数据库失配时抛异常。"""
    payload = frozen._pinned(_CANDIDATE, _CANDIDATE_SHA)
    conn.exec_driver_sql(payload.decode(), execution_options=archive._NO_PARAMETERS)


def _read_as_owner(conn: Connection, params: dict[str, SqlScalar]) -> tuple[str, str, str]:
    """以既有非登录 owner 读取绑定请求的三张原生行，拒绝时由调用方回滚事务。"""
    v6._tenant(conn, params)
    conn.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
    result = conn.execute(_READ, params).one()
    conn.exec_driver_sql("RESET ROLE")
    return result[0], result[1], result[2]


def test_shadow_buy_reader_uses_persisted_request_and_native_population(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """核对真实请求、只读原生复合行、私有权限及原生人口偏离，失配时抛断言。"""
    admin, app = shadow_v6_candidate_pg
    with admin.begin() as conn:
        _install(conn)
        role_oid = conn.execute(text("SELECT oid FROM pg_catalog.pg_roles WHERE rolname=:role"),
                                {"role": v6._OWNER}).scalar_one()
        assert tuple(conn.exec_driver_sql(_ACL).one()) == (v6._OWNER, True, "s", [role_oid])
    params, _ = v6._seed_request(admin)
    with app.begin() as conn:
        v6._tenant(conn, params)
        assert conn.execute(v6._ISSUE, params).scalar_one() == params["request"]
    with pytest.raises(DBAPIError) as denied, app.begin() as conn:
        v6._tenant(conn, params)
        conn.execute(_READ, params)
    runtime._assert_rejection(denied.value, "42501", "permission denied for function _read_single_buy_population_v1")

    before = v6._snapshot(admin)
    admin.dispose()
    with admin.begin() as conn:
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
        assert tuple(conn.exec_driver_sql(_WRITE_COUNTS).one()) == (0, 0, 0)
        expected = conn.execute(_NATIVE, params).one()
        assert _read_as_owner(conn, params) == tuple(expected)
        assert tuple(conn.exec_driver_sql(_WRITE_COUNTS).one()) == (0, 0, 0)
    assert v6._snapshot(admin) == before

    for deviations in _DEVIATIONS.values():
        with admin.connect() as conn, conn.begin() as transaction:
            assert conn.execute(text(deviations), params).rowcount == 1
            with pytest.raises(DBAPIError) as rejected, conn.begin_nested():
                _read_as_owner(conn, params)
            runtime._assert_rejection(rejected.value, "23514", "SHADOW_BUY_POPULATION_INVALID")
            transaction.rollback()
    with pytest.raises(DBAPIError) as absent, admin.begin() as conn:
        _read_as_owner(conn, {**params, "request": uuid4()})
    runtime._assert_rejection(absent.value, "23514", "SHADOW_BUY_POPULATION_INVALID")
    assert v6._snapshot(admin) == before


def test_shadow_buy_reader_rejects_request_with_other_proposal_digest(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """用原签发入口持久化错配摘要，证明只靠请求哈希和三列 FK 无法准入。"""
    admin, app = shadow_v6_candidate_pg
    with admin.begin() as conn:
        _install(conn)
    params, _ = v6._seed_request(admin, request_proposal_sha="af" * 32)
    with app.begin() as conn:
        v6._tenant(conn, params)
        assert conn.execute(v6._ISSUE, params).scalar_one() == params["request"]
    before = v6._snapshot(admin)
    with pytest.raises(DBAPIError) as mismatch, admin.begin() as conn:
        _read_as_owner(conn, params)
    runtime._assert_rejection(mismatch.value, "23514", "SHADOW_BUY_POPULATION_INVALID")
    assert v6._snapshot(admin) == before
