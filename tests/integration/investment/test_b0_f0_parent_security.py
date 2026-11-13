"""在隔离 PostgreSQL 验证 F0 父表策略、授权边界与事务回滚。"""

from uuid import UUID

import pytest
from sqlalchemy import Connection, Engine, event, text
from sqlalchemy.engine import ExecutionContext
from sqlalchemy.engine.interfaces import DBAPICursor

from dayu.investment.storage.db import DEFAULT_ORGANIZATION_ID, PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_parent_security import install_f0_parent_security
from dayu.investment.storage.migrations._f0_predecessor import assert_f0_predecessor_lineage
from tests.integration.investment.conftest import query_all
from tests.integration.investment.test_b0_f0_predecessor_lineage import (
    _Correlation,
    _seed,
    original_pg as original_pg,
)

from tests.integration.investment.test_postgres_candidate_promotion_auth import SqlParameters

pytestmark = pytest.mark.integration

_OWNER = "dayu_platform_function_owner"
_APP = "dayu_platform_app"
_OTHER_TENANT = UUID("942f9b9f-d9c9-4080-98c1-e7f11cdbb3a1")
_PARENTS = ("agent_run_correlations", "job_attempts", "job_leases", "job_runs", "organizations")
_PARENTS_SQL = ", ".join(f"'{table}'" for table in _PARENTS)
_POLICY = "((NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid = {})"
_OWNER_COLUMNS = {
    "job_attempts": (
        ("id", "tenant_id", "job_run_id", "attempt_number", "state", "fence", "lease_token_sha256", "lease_expires_at"),
        "version",
    ),
    "job_leases": (
        ("id", "tenant_id", "job_run_id", "attempt_id", "fence", "token_sha256", "acquired_at", "expires_at",
         "released_at", "release_reason"),
        "version",
    ),
    "job_runs": (
        ("id", "tenant_id", "idempotency_key", "state", "deadline_at", "current_attempt_number", "cancel_requested_at"),
        "version",
    ),
    "organizations": (("id",), "id"),
}
_RELATION_CATALOG = f"""
SELECT c.relname::text, c.relowner::bigint, c.relowner = n.nspowner,
       c.relrowsecurity, c.relforcerowsecurity, c.relacl::text
FROM pg_catalog.pg_class AS c JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
WHERE n.nspname = 'dayu_platform' AND c.relkind = 'r' AND c.relname IN ({_PARENTS_SQL})
ORDER BY c.relname
"""
_COLUMN_ACL = f"""
SELECT c.relname::text, a.attname::text, coalesce(r.rolname::text, 'PUBLIC'),
       g.privilege_type, g.is_grantable, g.grantor = c.relowner
FROM pg_catalog.pg_class AS c JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
JOIN pg_catalog.pg_attribute AS a ON a.attrelid = c.oid
CROSS JOIN LATERAL pg_catalog.aclexplode(a.attacl) AS g
LEFT JOIN pg_catalog.pg_roles AS r ON r.oid = g.grantee
WHERE n.nspname = 'dayu_platform' AND c.relkind = 'r' AND c.relname IN ({_PARENTS_SQL})
  AND a.attnum > 0 AND NOT a.attisdropped
ORDER BY 1, 2, 3, 4, 5, 6
"""
_POLICIES = f"""
SELECT tablename::text, policyname::text, permissive, roles::text, cmd, qual, with_check
FROM pg_catalog.pg_policies
WHERE schemaname = 'dayu_platform' AND tablename IN ({_PARENTS_SQL})
ORDER BY tablename, policyname
"""
_OWNER_ROLE = """
SELECT r.rolcanlogin, r.rolinherit, r.rolsuper, r.rolcreatedb, r.rolcreaterole,
       r.rolreplication, r.rolbypassrls,
       EXISTS (SELECT FROM pg_catalog.pg_auth_members AS m WHERE r.oid IN (m.roleid, m.member)),
       pg_catalog.has_schema_privilege(r.oid, n.oid, 'USAGE'),
       pg_catalog.has_schema_privilege(r.oid, n.oid, 'CREATE')
FROM pg_catalog.pg_roles AS r CROSS JOIN pg_catalog.pg_namespace AS n
WHERE r.rolname = 'dayu_platform_function_owner' AND n.nspname = 'dayu_platform'
"""
_ADMISSION = "F0 parent security admission failed"
_DRIFT = "F0 parent security catalog drift"


def _create_owner_role(connection: Connection) -> None:
    """在隔离事务创建 P 角色和原合同的 schema 使用权。

    Args:
        connection: 原 0008 测试事务连接。

    Returns:
        无。

    Raises:
        DBAPIError: 角色创建或授权失败时传播。
    """

    connection.exec_driver_sql(
        "CREATE ROLE dayu_platform_function_owner NOLOGIN NOINHERIT NOSUPERUSER "
        "NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS"
    )
    connection.exec_driver_sql("GRANT USAGE ON SCHEMA dayu_platform TO dayu_platform_function_owner")


def _assert_policies(connection: Connection, roles: str) -> None:
    """核对五张表上唯一策略的精确角色、谓词与类型。

    Args:
        connection: 原 0008 测试事务连接。
        roles: PostgreSQL 目录中预期的策略角色数组文本。

    Returns:
        无。

    Raises:
        AssertionError: 实际目录与预期策略不一致。
    """

    assert query_all(connection, _POLICIES) == [
        (table, "tenant_isolation", "PERMISSIVE", roles, "ALL", expression, expression)
        for table in _PARENTS
        for expression in [_POLICY.format("id" if table == "organizations" else "tenant_id")]
    ]


def _assert_tenant_reads(connection: Connection) -> None:
    """由真实受限 P 角色读取和锁定四张父表的合成数据。

    Args:
        connection: 安装后仍持有迁移根事务的测试连接。

    Returns:
        无。

    Raises:
        AssertionError: 租户隔离、行锁或旧 app 的 ARC 读取异常。
        DBAPIError: 角色切换或读锁失败时传播。
    """

    connection.exec_driver_sql("SET LOCAL ROLE dayu_platform_function_owner")
    assert connection.exec_driver_sql("SELECT current_user").scalar_one() == _OWNER
    assert connection.exec_driver_sql(
        "SELECT NULLIF(current_setting('app.tenant_id', true), '')",
    ).scalar_one() is None
    for tenant, expected in (
        (None, (0, 0, 0, 0)),
        ("", (0, 0, 0, 0)),
        (str(DEFAULT_ORGANIZATION_ID), (1, 1, 2, 1)),
        (str(_OTHER_TENANT), (0, 0, 0, 1)),
    ):
        if tenant is not None:
            connection.execute(text("SELECT set_config('app.tenant_id', :tenant, true)"), {"tenant": tenant})
        assert tuple(
            len(connection.exec_driver_sql(f"SELECT id FROM dayu_platform.{table} FOR UPDATE").all())
            for table in _OWNER_COLUMNS
        ) == expected
        if tenant:
            assert connection.exec_driver_sql(
                "SELECT id FROM dayu_platform.organizations",
            ).scalars().all() == [UUID(tenant)]
    connection.exec_driver_sql("RESET ROLE")

    connection.exec_driver_sql("SET LOCAL ROLE dayu_platform_app")
    connection.execute(
        text("SELECT set_config('app.tenant_id', :tenant, true)"),
        {"tenant": str(DEFAULT_ORGANIZATION_ID)},
    )
    assert connection.exec_driver_sql("SELECT count(*) FROM dayu_platform.agent_run_correlations").scalar_one() == 1
    connection.exec_driver_sql("RESET ROLE")


def test_f0_parent_security_catalog_rls_and_rollback(original_pg: Engine) -> None:
    """验证精确 ACL 增量、真实租户隔离及外层回滚恢复。

    Args:
        original_pg: 已装原 0008 的独占 PostgreSQL engine。

    Returns:
        无。

    Raises:
        AssertionError: 安装边界、RLS 行为或回滚结果与预期不一致。
    """

    with original_pg.connect() as connection:
        with connection.begin() as transaction:
            before_relations = query_all(connection, _RELATION_CATALOG)
            before_columns = query_all(connection, _COLUMN_ACL)
            _assert_policies(connection, f"{{{_APP}}}")
            _create_owner_role(connection)
            _seed(connection, (_Correlation("reserved"),))
            connection.execute(text("""
                INSERT INTO dayu_platform.organizations (id, slug, display_name, status)
                VALUES (:tenant, 'f0-security-other', 'F0 security fixture', 'active')
            """), {"tenant": _OTHER_TENANT})
            assert_f0_predecessor_lineage(connection)

            install_f0_parent_security(connection)

            _assert_policies(connection, f"{{{_APP},{_OWNER}}}")
            assert query_all(connection, _RELATION_CATALOG) == before_relations
            assert query_all(connection, _OWNER_ROLE) == [(False,) * 8 + (True, False)]
            assert set(query_all(connection, _COLUMN_ACL)) == set(before_columns) | {
                (table, column, _OWNER, privilege, False, True)
                for table, (select_columns, update_column) in _OWNER_COLUMNS.items()
                for privilege, columns in (("SELECT", select_columns), ("UPDATE", (update_column,)))
                for column in columns
            }
            _assert_tenant_reads(connection)
            assert connection.exec_driver_sql("SELECT version_num FROM public.alembic_version").scalar_one() == (
                "0008_candidate_intake"
            )
            transaction.rollback()

        with connection.begin():
            _assert_policies(connection, f"{{{_APP}}}")
            assert query_all(connection, _RELATION_CATALOG) == before_relations
            assert query_all(connection, _COLUMN_ACL) == before_columns
            assert query_all(connection, _OWNER_ROLE) == []


@pytest.mark.parametrize(("change", "take_locks", "diagnostic"), (
    pytest.param(None, False, _ADMISSION, id="missing-predecessor-locks"),
    pytest.param("ALTER ROLE dayu_platform_function_owner BYPASSRLS", True, _ADMISSION, id="bypassrls-role"),
    pytest.param("ALTER POLICY tenant_isolation ON dayu_platform.job_leases USING (false)",
                 True, _DRIFT, id="wrong-policy"),
    pytest.param("GRANT SELECT (id) ON dayu_platform.job_runs TO dayu_platform_function_owner",
                 True, _DRIFT, id="premature-column-acl"),
))
def test_f0_parent_security_rejects_drift_before_changes(
    original_pg: Engine, change: str | None, take_locks: bool, diagnostic: str,
) -> None:
    """验证安装器在锁、角色、旧策略或 ACL 偏离时不修改其他目录项。

    Args:
        original_pg: 已装原 0008 的独占 PostgreSQL engine。
        change: 单项角色或目录偏离的固定测试 SQL。
        take_locks: 是否先获取前驱锁。
        diagnostic: 预期的稳定准入诊断。

    Returns:
        无。

    Raises:
        AssertionError: 偏离被接受、诊断错误或目录发生其他改变。
    """

    with original_pg.connect() as connection, connection.begin() as transaction:
        _create_owner_role(connection)
        if take_locks:
            assert_f0_predecessor_lineage(connection)
        if change is not None:
            connection.exec_driver_sql(change)
        policies = query_all(connection, _POLICIES)
        column_acl = query_all(connection, _COLUMN_ACL)
        relations = query_all(connection, _RELATION_CATALOG)

        with pytest.raises(PlatformMigrationAdmissionError, match=f"^{diagnostic}$"):
            install_f0_parent_security(connection)

        assert query_all(connection, _POLICIES) == policies
        assert query_all(connection, _COLUMN_ACL) == column_acl
        assert query_all(connection, _RELATION_CATALOG) == relations
        transaction.rollback()

def test_f0_organization_lock_origin_is_policy_ddl(original_pg: Engine) -> None:
    """从已提交 0008 观察组织表排他锁的实际来源和寿命。

    Args:
        original_pg: 已装原 0008 的独占 PostgreSQL engine。

    Returns:
        无。

    Raises:
        AssertionError: 锁提前取得、策略执行后缺失或回滚后残留。
    """

    with original_pg.connect() as owner, original_pg.connect() as observer:
        with owner.begin() as transaction:
            _create_owner_role(owner)
            assert_f0_predecessor_lineage(owner)
            pid, relation = owner.exec_driver_sql("""
                SELECT pg_backend_pid(), 'dayu_platform.organizations'::regclass::oid
            """).one()
            locked = text("""
                SELECT EXISTS (
                    SELECT 1 FROM pg_catalog.pg_locks
                    WHERE pid = :pid AND relation = :relation AND locktype = 'relation'
                      AND granted AND mode = 'AccessExclusiveLock'
                )
            """)
            parameters = {"pid": pid, "relation": relation}
            statement_seen: list[bool] = []

            def capture_policy_lock(
                connection: Connection, cursor: DBAPICursor, statement: str,
                bound: SqlParameters, context: ExecutionContext, executemany: bool,
            ) -> None:
                """由另一连接核对每条迁移语句之后的已授予关系锁。"""
                del connection, cursor, bound, context, executemany
                if not statement_seen:
                    observed = observer.execute(locked, parameters).scalar_one()
                    if observed is True:
                        assert statement.strip() == "DROP POLICY tenant_isolation ON dayu_platform.organizations"
                        statement_seen.append(True)

            assert observer.execute(locked, parameters).scalar_one() is False
            event.listen(owner, "after_cursor_execute", capture_policy_lock)
            try:
                install_f0_parent_security(owner)
            finally:
                event.remove(owner, "after_cursor_execute", capture_policy_lock)
            assert statement_seen == [True]
            assert observer.execute(locked, parameters).scalar_one() is True
            transaction.rollback()
        assert observer.execute(locked, parameters).scalar_one() is False
