"""在隔离 PostgreSQL 验证 D.2 租户状态保护和经济写入锁顺序。"""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Queue
from time import monotonic, sleep
from uuid import UUID, uuid4

import pytest
from psycopg import Error as PostgresError
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.integration.investment.test_b0_shadow_execution_v6_boundary import (
    shadow_v6_candidate_pg as shadow_v6_candidate_pg,
)
from utils.install_shadow_research_staging import _NO_PARAMETERS

pytestmark = pytest.mark.integration

_ECONOMIC_SQL = (
    Path(__file__).resolve().parents[3]
    / "dayu/investment/storage/sql/shadow_o16/d2/economic-authority-v1.sql"
)
_TABLES = ("shadow_portfolios", "shadow_cash_accounts", "shadow_position_lots")
_APP_SCOPE = text("SELECT set_config('app.tenant_id',CAST(:tenant AS text),true)")
_GUARD = text("SELECT dayu_shadow_o16.test_d2_economic_lock(CAST(:tenant AS uuid))")
_STATUS = text("SELECT status FROM dayu_platform.organizations WHERE id=:tenant")
_SET_STATUS = text("UPDATE dayu_platform.organizations SET status=:status WHERE id=:tenant")
_WAIT_LIMIT_SECONDS = 5
_AUTHORIZATION_DENIED = "42501"


def _install_economic_overlay(admin: Engine, app: Engine, tenant: UUID) -> None:
    """在冻结原生基线上安装被测策略和独立于业务成交的锁调用探针。

    Args:
        admin: 隔离库真实管理引擎。
        app: 原 fixture 的实际受限 APP 登录。
        tenant: 合成租户标识。

    Returns:
        无。

    Raises:
        DBAPIError: 安装或初始化失败时抛出。
    """
    with app.begin() as connection:
        login = connection.exec_driver_sql("SELECT session_user").scalar_one()
        assert isinstance(login, str)
    with admin.begin() as connection:
        connection.execute(text("""
            INSERT INTO dayu_platform.organizations(id,slug,display_name,status)
            VALUES (:tenant,:slug,'synthetic D2 tenant','active')
        """), {"tenant": tenant, "slug": str(tenant)})
        connection.exec_driver_sql("""
            CREATE SCHEMA dayu_shadow_o16;
            GRANT USAGE ON SCHEMA dayu_shadow_o16 TO dayu_platform_function_owner,dayu_platform_app;
            CREATE TABLE dayu_shadow_o16.d2_installations_v1 (
                tenant_id uuid PRIMARY KEY,
                app_login_name name NOT NULL,
                app_login_oid oid NOT NULL,
                admin_login_name name NOT NULL,
                admin_login_oid oid NOT NULL
            );
            GRANT SELECT ON dayu_shadow_o16.d2_installations_v1 TO dayu_platform_function_owner;
            GRANT SELECT (id,status),UPDATE(id) ON dayu_platform.organizations TO dayu_platform_function_owner;
            ALTER POLICY tenant_isolation ON dayu_platform.organizations
                TO dayu_platform_app,dayu_platform_function_owner;
            CREATE POLICY test_d2_org_owner_select ON dayu_platform.organizations FOR SELECT
                TO dayu_platform_function_owner
                USING (id=NULLIF(current_setting('app.tenant_id',true),'')::uuid);
        """, execution_options=_NO_PARAMETERS)
        connection.execute(text("""
            INSERT INTO dayu_shadow_o16.d2_installations_v1
            SELECT :tenant,login.rolname,login.oid,session_user,session_user::regrole
            FROM pg_catalog.pg_roles login WHERE login.rolname=:login
        """), {"tenant": tenant, "login": login})
        for relation in _TABLES:
            connection.exec_driver_sql(f"""
                CREATE POLICY o16_opening_owner_lock_only_v1 ON dayu_platform.{relation}
                AS RESTRICTIVE FOR UPDATE TO dayu_platform_function_owner USING (true) WITH CHECK (false);
            """)
        connection.exec_driver_sql(_ECONOMIC_SQL.read_text(encoding="utf-8"), execution_options=_NO_PARAMETERS)
        connection.exec_driver_sql("""
            CREATE FUNCTION dayu_shadow_o16.test_d2_economic_lock(t uuid) RETURNS boolean
            LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET row_security=on AS $body$
                SELECT dayu_shadow_o16._require_d2_economic_writer_v1(t)
            $body$;
            ALTER FUNCTION dayu_shadow_o16.test_d2_economic_lock(uuid) OWNER TO dayu_platform_function_owner;
            REVOKE ALL ON FUNCTION dayu_shadow_o16.test_d2_economic_lock(uuid) FROM PUBLIC;
            GRANT EXECUTE ON FUNCTION dayu_shadow_o16.test_d2_economic_lock(uuid) TO dayu_platform_app;
        """, execution_options=_NO_PARAMETERS)


def _backend(connection: Connection) -> int:
    """读取当前物理连接的 PID。

    Args:
        connection: 实际 PostgreSQL 连接。

    Returns:
        当前连接的 PID。

    Raises:
        DBAPIError: 查询失败时抛出。
    """
    pid = connection.exec_driver_sql("SELECT pg_backend_pid()").scalar_one()
    assert type(pid) is int
    return pid


def _wait_for_blocker(admin: Engine, blocked: int, blocker: int) -> None:
    """由单独连接核实实际阻塞关系。

    Args:
        admin: 观察引擎。
        blocked: 被阻塞的 PID。
        blocker: 应持有锁的 PID。

    Returns:
        无。

    Raises:
        AssertionError: 未在测试窗口内观察到指定锁时抛出。
    """
    deadline = monotonic() + _WAIT_LIMIT_SECONDS
    with admin.connect() as observer:
        while monotonic() < deadline:
            if observer.execute(text("""
                SELECT CAST(:blocker AS integer)=ANY(pg_blocking_pids(CAST(:blocked AS integer)))
            """), {"blocker": blocker, "blocked": blocked}).scalar_one() is True:
                return
            sleep(0.02)
    raise AssertionError("未观察到预期的 PostgreSQL 阻塞关系")


def _try_economic_lock(app: Engine, tenant: UUID, pid_ready: Queue[int]) -> str | None:
    """从实际 APP 连接尝试获取经济写入所需的租户锁。

    Args:
        app: 受限 APP 引擎。
        tenant: 合成租户。
        pid_ready: 通知观察者的物理 PID。

    Returns:
        拒绝的 SQLSTATE，成功时返回 None。

    Raises:
        AssertionError: 非 PostgreSQL 错误或保护函数返回错误结果时抛出。
    """
    try:
        with app.begin() as connection:
            connection.execute(_APP_SCOPE, {"tenant": tenant})
            pid_ready.put(_backend(connection))
            assert connection.execute(_GUARD, {"tenant": tenant}).scalar_one() is True
    except DBAPIError as error:
        assert isinstance(error.orig, PostgresError)
        return error.orig.sqlstate
    return None


def _admin_disables(admin: Engine, tenant: UUID, pid_ready: Queue[int]) -> None:
    """在独立管理事务内停用指定租户。

    Args:
        admin: 管理引擎。
        tenant: 合成租户。
        pid_ready: 通知观察者的物理 PID。

    Returns:
        无。

    Raises:
        DBAPIError: 状态更新失败时抛出。
    """
    with admin.begin() as connection:
        pid_ready.put(_backend(connection))
        connection.execute(_SET_STATUS, {"tenant": tenant, "status": "disabled"})


def test_d2_economic_tenant_gate_orders_status_changes(
    shadow_v6_candidate_pg: tuple[Engine, Engine],
) -> None:
    """验证两个锁顺序以及实际 APP 修改组织状态时的拒绝。

    Args:
        shadow_v6_candidate_pg: 冻结基线的独立管理和 APP 引擎。

    Returns:
        无。

    Raises:
        AssertionError: 身份、拒绝码或实际锁次序不符时抛出。
    """
    admin, app = shadow_v6_candidate_pg
    tenant = uuid4()
    _install_economic_overlay(admin, app, tenant)
    with app.begin() as application:
        application.execute(_APP_SCOPE, {"tenant": tenant})
        assert application.execute(_GUARD, {"tenant": tenant}).scalar_one() is True

    with ThreadPoolExecutor(max_workers=1) as executor, admin.connect() as administrator:
        try:
            administrator.execute(_SET_STATUS, {"tenant": tenant, "status": "disabled"})
            blocked = Queue[int]()
            result = executor.submit(_try_economic_lock, app, tenant, blocked)
            _wait_for_blocker(admin, blocked.get(timeout=_WAIT_LIMIT_SECONDS), _backend(administrator))
            administrator.commit()
        finally:
            administrator.rollback()
        assert result.result(timeout=_WAIT_LIMIT_SECONDS) == _AUTHORIZATION_DENIED

    with pytest.raises(DBAPIError) as denied, app.begin() as application:
        application.execute(_APP_SCOPE, {"tenant": tenant})
        application.execute(_SET_STATUS, {"tenant": tenant, "status": "active"})
    assert isinstance(denied.value.orig, PostgresError)
    assert denied.value.orig.sqlstate == _AUTHORIZATION_DENIED
    assert denied.value.orig.diag.message_primary == "SHADOW_O16_D2_TENANT_STATUS_DENIED"
    with admin.begin() as administrator:
        assert administrator.execute(_STATUS, {"tenant": tenant}).scalar_one() == "disabled"
        administrator.execute(_SET_STATUS, {"tenant": tenant, "status": "active"})

    with ThreadPoolExecutor(max_workers=1) as executor, app.connect() as application:
        try:
            application.execute(_APP_SCOPE, {"tenant": tenant})
            assert application.execute(_GUARD, {"tenant": tenant}).scalar_one() is True
            blocked = Queue[int]()
            result = executor.submit(_admin_disables, admin, tenant, blocked)
            _wait_for_blocker(admin, blocked.get(timeout=_WAIT_LIMIT_SECONDS), _backend(application))
            application.commit()
        finally:
            application.rollback()
        assert result.result(timeout=_WAIT_LIMIT_SECONDS) is None

    with admin.begin() as reader:
        assert reader.execute(_STATUS, {"tenant": tenant}).scalar_one() == "disabled"
