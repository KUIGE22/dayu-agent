"""同一迁移事务内安装封存 B1 函数并切换 ARC 写权限。"""

from sqlalchemy import text
from sqlalchemy.engine import Connection

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_baseline_acl import RUNTIME_ROLES_SQL, read_f0_baseline_runtime_roles
from dayu.investment.storage.migrations._f0_correlation_guard import _BODY, _ADMISSION
from dayu.investment.storage.migrations._f0_correlation_schema import _read_correlation_guard_identity
from dayu.investment.storage.migrations._f0_correlation_v2_sql import _CORRELATION_ACL, _CREATE, _FUNCTION_ACL
from dayu.investment.storage.migrations._f0_outcome_catalog import read_f0_outcome_role_dependencies
from dayu.investment.storage.migrations._f0_parent_security import _ARC_COLUMNS, _assert_security_catalog
from dayu.investment.storage.migrations._migration_authority_roles import RoleCatalog, read_migration_authority_roles
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_CONFLICT = "F0_CORRELATION_V2_CATALOG_CONFLICT"
_FUNCTIONS = {
    "reserve_agent_run_correlation_v2": (
        "uuid, uuid, uuid, bigint, text",
        "TABLE(correlation dayu_platform.agent_run_correlations, result_kind text, "
        "transaction_now timestamp with time zone, database_now timestamp with time zone)",
        "3c3beb551fd3babafb584fd6214a13fe3bb46f448410327d8bb80231ad0d13f3",
        ("p_tenant_id", "p_job_run_id", "p_attempt_id", "p_fence", "p_token_sha256",
         "correlation", "result_kind", "transaction_now", "database_now"),
        ("i", "i", "i", "i", "i", "t", "t", "t", "t"),
    ),
    "read_agent_run_correlation_v2": (
        "uuid, uuid, uuid, uuid", "SETOF dayu_platform.agent_run_correlations",
        "9e4e72254325615438654a0d52802f458b0c9883f6154531c80611dfd32453a1",
        ("p_tenant_id", "p_job_run_id", "p_attempt_id", "p_correlation_id"), (),
    ),
    "append_agent_run_observation_v2": (
        "uuid, uuid, uuid, integer, text, text, timestamp with time zone, text",
        "TABLE(correlation dayu_platform.agent_run_correlations, result_kind text)",
        "45ca68dc235aad9df8f9c09a9c21979e778c6bfe0506d23b8ed14645dad3d443",
        ("p_tenant_id", "p_job_run_id", "p_correlation_id", "p_expected_version", "p_host_run_id",
         "p_host_state", "p_host_completed_at", "p_observation_sha256", "correlation", "result_kind"),
        ("i", "i", "i", "i", "i", "i", "i", "i", "t", "t"),
    ),
    "reconcile_agent_run_correlation_v2": (
        "uuid, uuid", "SETOF dayu_platform.agent_run_correlations",
        "8f724ea803d17d2dc89faf12ba073614257e78a4b5cd8b2f71a85bd05688c5cf",
        ("p_tenant_id", "p_job_run_id"), (),
    ),
}
_PARENT_TABLES = ("organizations", "job_runs", "job_attempts", "job_leases", "agent_run_correlations")
_OUTCOME_ABSENT = """
SELECT pg_catalog.to_regclass('dayu_platform.agent_run_outcome_commits') IS NULL
   AND NOT EXISTS (
       SELECT 1 FROM pg_catalog.pg_proc AS p
       JOIN pg_catalog.pg_namespace AS n ON n.oid = p.pronamespace
       WHERE n.nspname = 'dayu_platform' AND p.proname IN (
           'guard_q001_storage_v1', 'commit_agent_run_outcome_v1', 'read_agent_run_outcome_v1'
       )
   )
"""
_PREREQUISITES = """
SELECT NOT EXISTS (
    SELECT 1 FROM pg_catalog.pg_default_acl AS d
    JOIN pg_catalog.pg_namespace AS n ON n.nspname = 'dayu_platform'
    JOIN pg_catalog.pg_roles AS r ON r.rolname = current_user
    WHERE d.defaclnamespace = n.oid OR (d.defaclnamespace = 0::oid AND d.defaclrole = r.oid)
)
AND EXISTS (
    SELECT 1 FROM pg_catalog.pg_namespace AS n
    JOIN pg_catalog.pg_roles AS r ON r.rolname = current_user AND r.oid = n.nspowner
    WHERE n.nspname = 'dayu_platform'
)
"""
_FUNCTION_CATALOG = text("""
SELECT p.oid, p.proname::text, pg_catalog.oidvectortypes(p.proargtypes),
       pg_catalog.pg_get_function_result(p.oid),
       pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc, 'UTF8')), 'hex'),
       p.proargnames, COALESCE(p.proargmodes::text[], ARRAY[]::text[]),
       p.proowner = :owner_oid AND p.prokind = 'f' AND l.lanname = 'plpgsql'
       AND p.prosecdef AND p.proretset AND NOT (p.proleakproof OR p.proisstrict)
       AND p.provolatile = 'v' AND p.proparallel = 'u'
       AND p.procost = 100 AND p.prorows = 1000
       AND p.pronargdefaults = 0 AND p.proargdefaults IS NULL
       AND p.provariadic = 0::oid AND p.prosupport = 0::oid
       AND p.probin IS NULL AND p.prosqlbody IS NULL AND p.protrftypes IS NULL
       AND p.proconfig = ARRAY['search_path=pg_catalog, dayu_platform','row_security=on'],
       p.proacl IS NOT NULL AND ARRAY(
           SELECT CASE WHEN grant_row.grantor = p.proowner
                        AND grant_row.privilege_type = 'EXECUTE' AND NOT grant_row.is_grantable
                       THEN CASE WHEN grant_row.grantee = p.proowner THEN 'owner'
                                 WHEN r.rolname = 'dayu_platform_app' THEN 'app' END END AS grant_kind
           FROM pg_catalog.aclexplode(p.proacl) AS grant_row
           LEFT JOIN pg_catalog.pg_roles AS r ON r.oid = grant_row.grantee
           ORDER BY grant_kind
       ) = ARRAY['app','owner']
FROM pg_catalog.pg_proc AS p
JOIN pg_catalog.pg_namespace AS n ON n.oid = p.pronamespace
JOIN pg_catalog.pg_language AS l ON l.oid = p.prolang
WHERE n.nspname = 'dayu_platform' AND p.proname::text = ANY(:names)
""")
_SCHEMA_OWNER_ACL = text("""
SELECT n.nspacl IS NOT NULL AND ARRAY(
    SELECT CASE WHEN a.grantor = n.nspowner AND NOT a.is_grantable THEN
        CASE WHEN a.grantee = n.nspowner THEN 'owner:' || a.privilege_type
             WHEN a.grantee = :owner_oid THEN 'function:' || a.privilege_type
             WHEN r.rolname = 'dayu_platform_app' THEN 'app:' || a.privilege_type
             WHEN r.rolname = 'dayu_platform_audit' THEN 'audit:' || a.privilege_type END END AS item
    FROM pg_catalog.aclexplode(n.nspacl) AS a
    LEFT JOIN pg_catalog.pg_roles AS r ON r.oid = a.grantee
    ORDER BY item
) = ARRAY['app:USAGE','audit:USAGE','function:USAGE','owner:CREATE','owner:USAGE']
FROM pg_catalog.pg_namespace AS n WHERE n.nspname = 'dayu_platform'
""")
_ARC_COLUMNS_SQL = """
SELECT a.attname::text
FROM pg_catalog.pg_attribute AS a
WHERE a.attrelid = 'dayu_platform.agent_run_correlations'::regclass AND a.attnum > 0 AND NOT a.attisdropped
ORDER BY a.attnum
"""
_OWNER_PRIVILEGES_SQL = text("""
SELECT c.relname::text, pg_catalog.array_agg(
    CASE WHEN a.grantor = c.relowner AND NOT a.is_grantable THEN a.privilege_type END
    ORDER BY a.privilege_type COLLATE pg_catalog."C"
)
FROM pg_catalog.pg_class AS c
CROSS JOIN LATERAL pg_catalog.aclexplode(c.relacl) AS a
WHERE c.oid IN (
    'dayu_platform.organizations'::regclass, 'dayu_platform.job_runs'::regclass,
    'dayu_platform.job_attempts'::regclass, 'dayu_platform.job_leases'::regclass,
    'dayu_platform.agent_run_correlations'::regclass
) AND a.grantee = c.relowner
GROUP BY c.relname
""")
_TABLE_OWNER_GRANTS = ["DELETE", "INSERT", "REFERENCES", "SELECT", "TRIGGER", "TRUNCATE", "UPDATE"]


def _check_role_dependencies(
    owner: RoleCatalog, executor: RoleCatalog, database_oid: int, routines: set[int],
    outcome_dependencies: set[tuple[int, int, int, str]],
) -> None:
    """核对两个新角色的已知目录依赖。未知依赖或外库引用时拒绝。"""
    if executor["shared_dependencies"]:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    actual_routines: set[int] = set()
    unmatched_outcome = outcome_dependencies.copy()
    for dep in owner["shared_dependencies"]:
        identity = dep["local_identity"]
        if dep["database_oid"] != database_oid or identity is None or identity["schema_name"] != "dayu_platform":
            raise PlatformMigrationAdmissionError(_CONFLICT)
        key = (dep["class_oid"], dep["object_oid"], dep["object_subid"], dep["dependency_type"])
        if key in unmatched_outcome:
            unmatched_outcome.remove(key)
            continue
        kind = identity["kind"]
        if kind == "routine" and dep["dependency_type"] == "o" and dep["object_oid"] in routines:
            actual_routines.add(dep["object_oid"])
        elif (
            (kind == "schema" and dep["dependency_type"] == "a" and identity["object_name"] == "dayu_platform")
            or (kind == "column" and dep["dependency_type"] == "a"
                and identity["parent_relation_name"] in _PARENT_TABLES)
            or (kind == "policy" and dep["dependency_type"] == "r"
                and identity["parent_relation_name"] in _PARENT_TABLES and identity["object_name"] == "tenant_isolation")
        ):
            continue
        else:
            raise PlatformMigrationAdmissionError(_CONFLICT)
    if actual_routines != routines or unmatched_outcome:
        raise PlatformMigrationAdmissionError(_CONFLICT)


def _read_routines(connection: Connection, owner_oid: int, *, installed: bool) -> set[int]:
    """读取四个保留名称的实际目录。安装前要求缺席，安装后比较完整合同。"""
    rows = connection.execute(_FUNCTION_CATALOG, {"names": list(_FUNCTIONS), "owner_oid": owner_oid}).all()
    if not installed:
        if rows:
            raise PlatformMigrationAdmissionError(_CONFLICT)
        return set()
    if len(rows) != len(_FUNCTIONS):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    routines: set[int] = set()
    names: set[str] = set()
    for oid, name, arguments, result, digest, argument_names, modes, attrs, acl in rows:
        if (
            type(oid) is not int or oid <= 0 or type(name) is not str or name in names
            or attrs is not True or acl is not True
            or not isinstance(argument_names, list) or not isinstance(modes, list)
            or _FUNCTIONS.get(name) != (arguments, result, digest, tuple(argument_names), tuple(modes))
        ):
            raise PlatformMigrationAdmissionError(_CONFLICT)
        names.add(name)
        routines.add(oid)
    return routines


def _check_table_owner_privileges(connection: Connection) -> None:
    """核对五表 owner 的显式权限完整性，存在缺项或额外转授权时拒绝。"""
    table_owners = {name: grants for name, grants in connection.execute(_OWNER_PRIVILEGES_SQL)}
    if table_owners != {table: _TABLE_OWNER_GRANTS for table in _PARENT_TABLES}:
        raise PlatformMigrationAdmissionError(_CONFLICT)


def install_f0_correlation_v2(
    connection: Connection, lock: MigrationLockWitness, *, function_owner_oid: int, executor_oid: int,
    outcome_installed: bool = False,
) -> None:
    """安装四个封存函数并核对旧写权限切换。

    Args:
        connection: 已通过 U4 和五父表权限检查的根事务连接。
        lock: 当前根事务的实际全局锁见证。
        function_owner_oid: 角色创建步骤已核对的实际 owner OID。
        executor_oid: 角色创建步骤已核对的实际 executor OID。
        outcome_installed: U5 已安装 Q01/O01、尚未应用最终运行授权时，核验其目录及共享依赖。

    Returns:
        无。调用方继续完整端点校验及提交。

    Raises:
        PlatformMigrationAdmissionError: 来源、目录或授权漂移，调用方须整体回滚。
        DBAPIError: PostgreSQL 操作失败，调用方须整体回滚。
    """
    assert_migration_lock(connection, lock)
    if (
        connection.exec_driver_sql(_ADMISSION).scalar_one() is not True
        or connection.exec_driver_sql(_PREREQUISITES).scalar_one() is not True
        or tuple(connection.exec_driver_sql(_ARC_COLUMNS_SQL).scalars()) != _ARC_COLUMNS
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    guard = _read_correlation_guard_identity(connection, _BODY)
    runtime_roles = read_f0_baseline_runtime_roles(connection.exec_driver_sql(f"SELECT {RUNTIME_ROLES_SQL}").scalar_one())
    _assert_security_catalog(connection, installed=True)
    _check_table_owner_privileges(connection)
    owner, executor = read_migration_authority_roles(connection)
    if (owner["role_oid"], executor["role_oid"]) != (function_owner_oid, executor_oid):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    if connection.execute(_SCHEMA_OWNER_ACL, {"owner_oid": function_owner_oid}).scalar_one_or_none() is not True:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    if not outcome_installed and connection.exec_driver_sql(_OUTCOME_ABSENT).scalar_one() is not True:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    outcome_dependencies = (
        read_f0_outcome_role_dependencies(connection, function_owner_oid, runtime_grants_applied=False)
        if outcome_installed else set()
    )
    _check_role_dependencies(
        owner, executor, lock.database_oid, _read_routines(connection, function_owner_oid, installed=False),
        outcome_dependencies,
    )

    search_path = connection.exec_driver_sql("SELECT pg_catalog.current_setting('search_path')").scalar_one()
    set_search_path = text("SELECT pg_catalog.set_config('search_path', :path, true)")
    connection.execute(set_search_path, {"path": "pg_catalog, pg_temp"})
    for statement in (*_CREATE, *_FUNCTION_ACL, *_CORRELATION_ACL):
        connection.exec_driver_sql(statement)
    routines = _read_routines(connection, function_owner_oid, installed=True)
    connection.execute(set_search_path, {"path": search_path})

    _assert_security_catalog(connection, installed=True, arc_cutover=True)
    if read_f0_baseline_runtime_roles(connection.exec_driver_sql(f"SELECT {RUNTIME_ROLES_SQL}").scalar_one()) != runtime_roles:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    _check_table_owner_privileges(connection)
    owner, executor = read_migration_authority_roles(connection)
    if (owner["role_oid"], executor["role_oid"]) != (function_owner_oid, executor_oid):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    if outcome_installed and read_f0_outcome_role_dependencies(
        connection, function_owner_oid, runtime_grants_applied=False,
    ) != outcome_dependencies:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    _check_role_dependencies(owner, executor, lock.database_oid, routines, outcome_dependencies)
    if _read_correlation_guard_identity(connection, _BODY) != guard:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    assert_migration_lock(connection, lock)
