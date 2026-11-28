"""在隔离 PostgreSQL 验证原 v6 claim 锁后的私有 BUY 读取。"""

from json import loads
from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine, text

from dayu.investment.domain.agent_assessment import AssessmentDecisionV1
from dayu.investment.domain.identifiers import Principal, TenantId
from dayu.investment.storage._shadow_buy_digests import read_and_verify_single_buy_digests
from dayu.investment.storage.db import create_platform_session_factory
from dayu.investment.storage.postgres_jobs import PostgresJobStore
from tests.integration.investment import test_b0_native_assessment_lineage as research
from tests.integration.investment import test_b0_native_treatment_lineage as treatment
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment.o28_research_parent import Row
from tests.integration.investment.test_b0_o44_planner_bytes import _pinned
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_candidate_pg as shadow_v6_candidate_pg

pytestmark = pytest.mark.integration

_SOURCE = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/post-lock-buy-preflight.sql"
_SHA = "4c15d313c535a823e1d6b2ed6bbebf9c37ccc194b2788d46f2de65acd048245d"
_CLAIM = "dayu_shadow_execution._admit_execution_claim_v1(uuid,uuid,uuid,uuid,bigint,text)"
_READER = "dayu_shadow_execution._read_admitted_single_buy_v1(uuid,uuid,uuid,uuid,bigint,text)"
_BRIDGE = "dayu_shadow_execution._fixture_admitted_single_buy"
_ARGS = ":tenant,:request,:job,:attempt,CAST(:fence AS bigint),:lease_token"
_BRIDGE_QUERY = text(f"""
    SELECT to_json(p)::text,to_json(l)::text,to_json(v)::text
    FROM {_BRIDGE}({_ARGS}) q
    CROSS JOIN LATERAL (SELECT (q.proposal).*) p
    CROSS JOIN LATERAL (SELECT (q.line).*) l
    CROSS JOIN LATERAL (SELECT (q.risk).*) v
""")
_INSTALL_BRIDGE = """
CREATE FUNCTION dayu_shadow_execution._fixture_admitted_single_buy(
  uuid,uuid,uuid,uuid,bigint,text
) RETURNS TABLE (
  proposal dayu_platform.trade_proposals,
  line dayu_platform.trade_proposal_lines,
  risk dayu_platform.risk_verdicts
)
LANGUAGE sql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform SET row_security=on SET TimeZone='UTC'
AS $$
  SELECT * FROM dayu_shadow_execution._read_admitted_single_buy_v1($1,$2,$3,$4,$5,$6)
$$;
ALTER FUNCTION dayu_shadow_execution._fixture_admitted_single_buy(uuid,uuid,uuid,uuid,bigint,text)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._fixture_admitted_single_buy(uuid,uuid,uuid,uuid,bigint,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION dayu_shadow_execution._fixture_admitted_single_buy(uuid,uuid,uuid,uuid,bigint,text)
TO dayu_platform_app;
"""


def _check_acl(conn: Connection, signature: str) -> None:
    """从原生目录核对新函数仅 owner 可执行且配置固定。"""
    assert conn.execute(text("""
        SELECT pg_catalog.pg_get_userbyid(p.proowner), p.prosecdef,
               p.provolatile, p.proisstrict, p.proconfig,
               ARRAY(SELECT g.grantee FROM pg_catalog.aclexplode(
                   COALESCE(p.proacl, pg_catalog.acldefault('f',p.proowner))) g
                   WHERE g.privilege_type='EXECUTE'),
               p.proowner
        FROM pg_catalog.pg_proc p WHERE p.oid=pg_catalog.to_regprocedure(:signature)
    """), {"signature": signature}).one() == (
        v6._OWNER, True, "v", False,
        ["search_path=pg_catalog, dayu_shadow_execution, dayu_platform", "row_security=on", "TimeZone=UTC"],
        [conn.execute(text("SELECT oid FROM pg_catalog.pg_roles WHERE rolname=:name"), {"name": v6._OWNER}).scalar_one()],
        conn.execute(text("SELECT oid FROM pg_catalog.pg_roles WHERE rolname=:name"), {"name": v6._OWNER}).scalar_one(),
    )


def _install(admin: Engine) -> None:
    """安装冻结 v6 后继，核对迁出的准入字节、保留的 producer 路径和新增私有 ACL。"""
    original = archive._archived_sql(f"{v6._V6}/005_execution.sql", v6._V6_PINS["005_execution.sql"]).decode()
    candidate = _pinned(_SOURCE, _SHA).decode()
    start, end = " PERFORM dayu_shadow_execution._assert_application_v1", " cap:="
    preamble = original[original.index(start):original.index(end)]
    old_tail = original[original.index(end):original.index("\nCREATE FUNCTION dayu_shadow_execution._validate_commit_v1")]
    assert candidate[candidate.index(start):candidate.index(" RETURN q;")] == preamble
    assert candidate[candidate.index(end):].strip() == old_tail.strip()
    with admin.begin() as conn:
        treatment._install_execution_fixtures(conn)
        conn.exec_driver_sql(candidate, execution_options=archive._NO_PARAMETERS)
        _check_acl(conn, _CLAIM)
        _check_acl(conn, _READER)
        assert conn.exec_driver_sql("""
            SELECT pg_catalog.to_regprocedure(
                'dayu_shadow_execution._produce_proposal_effects_v1(uuid,uuid,uuid,uuid,bigint)'
            ) IS NULL
        """).scalar_one() is True


def _seed_a2(admin: Engine, app: Engine) -> Row:
    """生成同一留存 CAUTION→A2 CAP 来源，并沿真实 native 父键持久化。"""
    chain = research.seed_assessment_chain(admin, app, AssessmentDecisionV1.CAUTION)
    with admin.begin() as conn:
        treatment.phase.snapshots._set_tenant(conn, chain.scope["tenant_id"])
        keys = treatment._seed_portfolio(conn, chain, "A2")
        treatment._seed_baseline(conn, chain, keys)
    with admin.begin() as conn:
        source = treatment._assessment(conn, chain.binding)
        baseline = treatment._baseline(conn, keys)
        retained = treatment._project(baseline, source, treatment._calculate(conn, baseline, source))
        assert (retained["treated_target_quantity"], retained["treatment_reason"]) == (12, "CAP")
        treatment._insert(conn, retained)
        return treatment._seal_proposal(conn, baseline, retained)


def _issued_claim(admin: Engine, app: Engine, proposal: Row) -> tuple[Row, UUID]:
    """从真实应用角色签发已封存提案，并由原 JobStore 领取。"""
    params, role_permission = v6._seed_request(admin, retained_proposal=proposal)
    with app.begin() as conn:
        v6._tenant(conn, params)
        assert conn.execute(v6._ISSUE, params).scalar_one() == params["request"]
    assert isinstance(params["tenant"], UUID)
    scope = Principal(tenant_id=TenantId(str(params["tenant"])), user_id="synthetic-post-lock-buy").to_scope()
    claim = PostgresJobStore(create_platform_session_factory(app), shadow_execution_only=True).claim(scope, "synthetic-post-lock-buy")
    assert claim is not None and claim.job_id == params["job"] and claim.descriptor == v6._DESCRIPTOR
    return {
        **params, "attempt": claim.attempt_id, "fence": claim.lease.fence, "lease_token": claim.lease.raw_token,
    }, role_permission


def test_v6_post_lock_buy_preflight_does_not_install_producer(shadow_v6_candidate_pg: tuple[Engine, Engine]) -> None:
    """验证真实 claim 的私有读取、应用拒绝、C0 重算及经济表未写。"""
    admin, app = shadow_v6_candidate_pg
    _install(admin)
    proposal = _seed_a2(admin, app)
    params, role_permission = _issued_claim(admin, app, proposal)
    before = v6._snapshot(admin)
    assert isinstance(params["tenant"], UUID) and isinstance(params["request"], UUID)
    for name in ("_admit_execution_claim_v1", "_read_admitted_single_buy_v1"):
        v6._assert_rejected(
            app, text(f"SELECT dayu_shadow_execution.{name}({_ARGS})"), params, "42501",
            f"permission denied for function {name}",
        )
    v6._assert_rejected(app, v6._EXECUTE, params, "55000", "SHADOW_PRODUCER_UNAVAILABLE")
    wrong_token = ("1" if str(params["lease_token"]).startswith("0") else "0") + str(params["lease_token"])[1:]
    v6._assert_rejected(app, v6._EXECUTE, {**params, "lease_token": wrong_token}, "55000", "SHADOW_CLAIM_LOST")

    # 夹具桥接器仅用于以真实应用认证调用私有读候选。交付 SQL 无此 ACL。
    with admin.begin() as conn:
        conn.exec_driver_sql(_INSTALL_BRIDGE, execution_options=archive._NO_PARAMETERS)
    try:
        with app.begin() as conn:
            v6._tenant(conn, params)
            native = tuple(conn.execute(_BRIDGE_QUERY, params).one())
            assert [(loads(row)["arm_code"]) for row in native] == ["A2", "A2", "A2"]
            assert loads(native[2])["accepted_delta_quantity"] == 2
            with admin.begin() as verifier:
                v6._tenant(verifier, params)
                verifier.exec_driver_sql(f"SET LOCAL ROLE {v6._OWNER}")
                checked = read_and_verify_single_buy_digests(verifier, params["tenant"], params["request"])
                assert native == (checked.proposal, checked.line, checked.risk)
        v6._assert_rejected(app, _BRIDGE_QUERY, {**params, "lease_token": wrong_token}, "55000", "SHADOW_CLAIM_LOST")
        v6._assert_revoke_during_lock_wait(admin, app, params, role_permission)
        v6._assert_rejected(app, _BRIDGE_QUERY, params, "42501", "SHADOW_AUTHORIZATION_DENIED")
    finally:
        with admin.begin() as conn:
            conn.exec_driver_sql(f"DROP FUNCTION {_BRIDGE}(uuid,uuid,uuid,uuid,bigint,text) RESTRICT")
            _check_acl(conn, _CLAIM)
            _check_acl(conn, _READER)
    assert v6._snapshot(admin) == before
