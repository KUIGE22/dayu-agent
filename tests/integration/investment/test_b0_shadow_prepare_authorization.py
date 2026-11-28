"""在独占 PG16.14 核对 v6 提案准备权限与现有执行权限的边界。"""

from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment import test_b0_o44_planner_bytes as pins
from tests.integration.investment import test_b0_o44_replay as archive
from tests.integration.investment import test_b0_o44_replay_runtime as runtime
from tests.integration.investment import test_b0_shadow_execution_v6_boundary as v6
from tests.integration.investment.test_b0_shadow_execution_v6_boundary import shadow_v6_pg as shadow_v6_pg
from tests.integration.investment.test_postgres_candidate_promotion_auth import _add_grant

pytestmark = pytest.mark.integration

_SQL = Path(__file__).resolve().parents[3] / "docs/plans/shadow-execution-owner-20261114/prepare-authorization.sql"
_SQL_SHA = "5b6904aa9ee7a2fff77ec3621be10a8f70a5191e7e85acd40b117ce9ebbe56f7"
_PREPARE_PERMISSION = "investment.shadow.proposal.prepare"
_DENIED = "SHADOW_AUTHORIZATION_DENIED"
_KERNEL = "dayu_shadow_execution._authorize_prepare_bearer_v1"
_WRAPPER = "dayu_shadow_execution.test_prepare_authorization_v1"
_PROBE = text(f"SELECT * FROM {_WRAPPER}(:tenant, :bearer)")
_DIRECT = text(f"SELECT * FROM {_KERNEL}(:tenant, :bearer)")
_SOURCE_TABLES = (
    "trade_proposals", "trade_proposal_lines", "treatment_lines", "risk_verdicts",
)
_WRAPPER_STATEMENTS = (
    f"""CREATE FUNCTION {_WRAPPER}(p_tenant uuid, p_bearer bytea)
        RETURNS TABLE(tenant_id uuid,actor_id uuid,token_id uuid,checked_at timestamptz,user_role_id uuid,
                      role_id uuid,role_permission_id uuid,permission_id uuid,token_expires_at timestamptz)
        LANGUAGE sql VOLATILE CALLED ON NULL INPUT SECURITY DEFINER
        SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform SET row_security=on SET TimeZone='UTC'
        AS $test$ SELECT * FROM {_KERNEL}(p_tenant, p_bearer) $test$""",
    f"ALTER FUNCTION {_WRAPPER}(uuid,bytea) OWNER TO dayu_platform_function_owner",
    f"REVOKE ALL ON FUNCTION {_WRAPPER}(uuid,bytea) FROM PUBLIC",
    f"GRANT EXECUTE ON FUNCTION {_WRAPPER}(uuid,bytea) TO dayu_platform_app",
)


def _functions(conn: Connection) -> dict[str, str]:
    """参数为隔离数据库连接。读取当前 schema 例程身份和定义，目录漂移时抛断言。"""
    records: dict[str, str] = {}
    for identity, snapshot in conn.exec_driver_sql("""
        SELECT p.oid::regprocedure::text,
               pg_catalog.jsonb_build_array(p.oid,p.proowner,p.proacl::text,p.proconfig,
                                            pg_catalog.pg_get_functiondef(p.oid))::text
        FROM pg_catalog.pg_proc AS p
        JOIN pg_catalog.pg_namespace AS n ON n.oid=p.pronamespace
        WHERE n.nspname='dayu_shadow_execution'
    """):
        assert isinstance(identity, str) and isinstance(snapshot, str)
        records[identity] = snapshot
    return records


def _source_rows(admin: Engine) -> dict[str, tuple[str, ...]]:
    """参数为独占管理引擎。返回四张原生提案来源表的全行快照，读取失败时传播异常。"""
    with admin.connect() as conn:
        return {
            table: tuple(conn.exec_driver_sql(
                f"SELECT pg_catalog.to_jsonb(t)::text FROM dayu_platform.{table} AS t ORDER BY 1"
            ).scalars())
            for table in _SOURCE_TABLES
        }


def _assert_private_kernel(conn: Connection) -> None:
    """参数为管理连接。核对原生函数标志、参数、返回字段和私有授权，漂移时抛断言。"""
    row = conn.exec_driver_sql(f"""
        SELECT pg_catalog.pg_get_userbyid(p.proowner)::text, l.lanname::text, p.provolatile::text,
               p.prosecdef, p.proisstrict, p.proretset, p.proconfig, p.proargnames,
               p.proargmodes::text,
               ARRAY(SELECT pg_catalog.format_type(t, NULL) FROM pg_catalog.unnest(p.proallargtypes) AS t),
               ARRAY(SELECT a.grantee FROM pg_catalog.aclexplode(p.proacl) AS a
                     WHERE a.privilege_type='EXECUTE'), p.proowner,
               ARRAY(SELECT pg_catalog.has_function_privilege(r.oid,p.oid,'EXECUTE')
                     FROM pg_catalog.pg_roles AS r
                     WHERE r.rolname IN ('dayu_platform_app','dayu_platform_audit','dayu_platform_system_executor')
                     ORDER BY r.rolname)
        FROM pg_catalog.pg_proc AS p JOIN pg_catalog.pg_language AS l ON l.oid=p.prolang
        WHERE p.oid='{_KERNEL}(uuid,bytea)'::pg_catalog.regprocedure
    """).one()
    assert tuple(row[:6]) == ("dayu_platform_function_owner", "plpgsql", "v", True, False, True)
    assert row[6] == ["search_path=pg_catalog, dayu_shadow_execution, dayu_platform", "row_security=on", "TimeZone=UTC"]
    assert row[7] == [
        "p_tenant", "p_raw_bearer", "tenant_id", "actor_id", "token_id", "checked_at", "user_role_id",
        "role_id", "role_permission_id", "permission_id", "token_expires_at",
    ]
    assert row[8] == "{i,i,t,t,t,t,t,t,t,t,t}"
    assert row[9] == [
        "uuid", "bytea", "uuid", "uuid", "uuid", "timestamp with time zone", "uuid", "uuid", "uuid", "uuid",
        "timestamp with time zone",
    ]
    assert row[10] == [row[11]] and row[12] == [False, False, False]


def test_v6_prepare_auth_is_private_fresh_and_has_no_business_writes(shadow_v6_pg: tuple[Engine, Engine]) -> None:
    """参数为隔离管理和真实应用引擎。检查准备权限授权、拒绝和撤销，失配时抛断言。"""
    admin, app = shadow_v6_pg
    params, execute_grant = v6._seed_request(admin)
    tenant, actor = params["tenant"], params["actor"]
    assert isinstance(tenant, UUID) and isinstance(actor, UUID)
    before = v6._snapshot(admin)
    source_before = _source_rows(admin)
    with admin.begin() as installer:
        prior = _functions(installer)
        assert len(prior) == 14
        installer.exec_driver_sql(pins._pinned(_SQL, _SQL_SHA).decode(), execution_options=archive._NO_PARAMETERS)
        _assert_private_kernel(installer)
        expected = _functions(installer)
        assert set(expected) - set(prior) == {f"{_KERNEL}(uuid,bytea)"}
        assert all(expected[name] == definition for name, definition in prior.items())
        for statement in _WRAPPER_STATEMENTS:
            installer.exec_driver_sql(statement)

    try:
        v6._assert_rejected(app, _DIRECT, params, "42501", "permission denied for function _authorize_prepare_bearer_v1")
        with app.begin() as application:
            v6._tenant(application, params)
            assert application.execute(v6._LOOKUP, params).one_or_none() is None
        v6._assert_rejected(app, _PROBE, params, "42501", _DENIED)

        v6._revoke_permission(admin, execute_grant)
        with admin.begin() as operator:
            grant = _add_grant(operator, tenant, actor, _PREPARE_PERMISSION, 5400)
            token_expires_at = operator.execute(text("""
                SELECT expires_at FROM dayu_platform.api_tokens WHERE tenant_id=:tenant AND id=:token
            """), params).scalar_one()
        v6._assert_rejected(app, v6._LOOKUP, params, "42501", _DENIED)
        with app.begin() as application:
            v6._tenant(application, params)
            lower = application.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
            observed = application.execute(_PROBE, params).one()
            upper = application.exec_driver_sql("SELECT pg_catalog.clock_timestamp()").scalar_one()
            checked_at = observed[3]
            assert all(isinstance(stamp, datetime) for stamp in (lower, checked_at, upper, token_expires_at))
            assert lower <= checked_at <= upper < token_expires_at
            assert tuple(observed) == (
                tenant, actor, params["token"], checked_at, grant.user_role, grant.role,
                grant.role_permission, grant.permission, token_expires_at,
            )
            with pytest.raises(DBAPIError) as wrong_tenant, application.begin_nested():
                application.execute(_PROBE, {**params, "tenant": uuid4()}).one()
            runtime._assert_rejection(wrong_tenant.value, "42501", _DENIED)

            v6._revoke_permission(admin, grant.role_permission)
            with pytest.raises(DBAPIError) as revoked, application.begin_nested():
                application.execute(_PROBE, params).one()
            runtime._assert_rejection(revoked.value, "42501", _DENIED)
    finally:
        with admin.begin() as installer:
            installer.exec_driver_sql(f"REVOKE EXECUTE ON FUNCTION {_WRAPPER}(uuid,bytea) FROM dayu_platform_app")
            installer.exec_driver_sql(f"DROP FUNCTION {_WRAPPER}(uuid,bytea) RESTRICT")
            assert _functions(installer) == expected

    assert v6._snapshot(admin) == before
    assert _source_rows(admin) == source_before
