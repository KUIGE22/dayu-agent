"""在同一根事务分阶段安装 B1 私有函数及最终运行授权。"""

from dataclasses import dataclass, field, replace

from sqlalchemy import text
from sqlalchemy.engine import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_baseline_acl import RUNTIME_ROLES_SQL, read_f0_baseline_runtime_roles
from dayu.investment.storage.migrations._f0_correlation_guard import _ADMISSION, _BODY, _PREDECESSOR, _READ_HEAD
from dayu.investment.storage.migrations._f0_correlation_schema import _read_correlation_guard_identity
from dayu.investment.storage.migrations._f0_correlation_v2_sql import _CORRELATION_ACL, _CREATE, _FUNCTION_ACL
from dayu.investment.storage.migrations._f0_outcome_catalog import read_f0_outcome_role_dependencies
from dayu.investment.storage.migrations._f0_parent_security import (
    _ARC_COLUMNS,
    _LOCK_ONLY_POLICY,
    _assert_security_catalog,
    finalize_f0_parent_owner_grants,
    read_f0_parent_lock_only_identities,
)
from dayu.investment.storage.migrations._migration_authority_carrier import _F0_REVISION
from dayu.investment.storage.migrations._migration_authority_history import _role_bytes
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
       ) = CASE WHEN :runtime_grants_applied THEN ARRAY['app','owner'] ELSE ARRAY['owner'] END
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
_PARENT_IDENTITIES = text("""
SELECT c.relname::pg_catalog.text, c.oid, p.oid
FROM pg_catalog.pg_class AS c
JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
JOIN pg_catalog.pg_policy AS p ON p.polrelid = c.oid AND p.polname = 'tenant_isolation'
WHERE n.nspname = 'dayu_platform' AND c.relname::pg_catalog.text = ANY(:names)
ORDER BY c.relname COLLATE pg_catalog."C"
""")
_TABLE_OWNER_GRANTS = ["DELETE", "INSERT", "REFERENCES", "SELECT", "TRIGGER", "TRUNCATE", "UPDATE"]
_SET_SEARCH_PATH = text("SELECT pg_catalog.set_config('search_path', :path, true)")
# 封存元组的每组顺序为 OWNER、REVOKE、GRANT。U6 留 owner 专用权限，U7 使用原 GRANT 字节。
_FUNCTION_OWNERS = _FUNCTION_ACL[::3]
_FUNCTION_REVOKES = _FUNCTION_ACL[1::3]
_FUNCTION_GRANTS = _FUNCTION_ACL[2::3]
_DependencyKey = tuple[int, int, int, str]


@dataclass(frozen=True, slots=True)
class F0CorrelationV2PrivateWitness:
    """绑定 U6 安装结果和实际根事务，供 U7 在授权前重核。"""

    function_owner_oid: int
    executor_oid: int
    runtime_roles: tuple[int, int]
    guard: tuple[int, int, int]
    parent_identities: tuple[tuple[str, int, int], ...]
    parent_lock_policies: tuple[tuple[str, int, int], ...]
    routines: tuple[tuple[str, int], ...]
    outcome_dependencies: frozenset[_DependencyKey]
    outcome_installed: bool
    parent_grants_deferred: bool
    _function_owner_catalog_bytes: bytes = field(repr=False, compare=False)
    _executor_catalog_bytes: bytes = field(repr=False, compare=False)
    _lock: MigrationLockWitness = field(repr=False, compare=False)


@dataclass(frozen=True, slots=True)
class F0CorrelationV2InstalledWitness:
    """最终 B1 和 Q01/O01 目录中经过校验的对象身份与 F/E 角色字节。"""

    database_oid: int
    function_owner_oid: int
    executor_oid: int
    runtime_roles: tuple[int, int]
    guard: tuple[int, int, int]
    parent_identities: tuple[tuple[str, int, int], ...]
    parent_lock_policies: tuple[tuple[str, int, int], ...]
    routines: tuple[tuple[str, int], ...]
    outcome_dependencies: tuple[_DependencyKey, ...]
    function_owner_catalog_bytes: bytes
    executor_catalog_bytes: bytes
    _lock: MigrationLockWitness = field(repr=False, compare=False)

    def receipt_fields(self) -> dict[str, JsonValue]:
        """返回已核 B1 对象身份的 JSON 投影，供 I 目录合成使用，无额外异常。"""
        app_oid, audit_oid = self.runtime_roles
        arc_oid, routine_oid, trigger_oid = self.guard
        return {"b1": {
            "function_owner_oid": self.function_owner_oid,
            "executor_oid": self.executor_oid,
            "runtime_roles": {"app_oid": app_oid, "audit_oid": audit_oid},
            "guard": {"relation_oid": arc_oid, "routine_oid": routine_oid, "trigger_oid": trigger_oid},
            "parents": [
                {"name": name, "relation_oid": relation, "policy_oid": policy}
                for name, relation, policy in self.parent_identities
            ],
            "parent_lock_policies": [
                {"name": name, "relation_oid": relation, "policy_oid": policy}
                for name, relation, policy in self.parent_lock_policies
            ],
            "routines": [{"name": name, "oid": oid} for name, oid in self.routines],
            "outcome_dependencies": [
                {"class_oid": cls, "object_oid": obj, "object_subid": subid, "dependency_type": kind}
                for cls, obj, subid, kind in self.outcome_dependencies
            ],
        }}


def _check_role_dependencies(
    owner: RoleCatalog, executor: RoleCatalog, database_oid: int, routines: frozenset[int],
    outcome_dependencies: frozenset[_DependencyKey], parent_lock_policies: tuple[tuple[str, int, int], ...],
) -> None:
    """核对两个新角色的已知目录依赖。未知依赖或外库引用时拒绝。"""
    if executor["shared_dependencies"]:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    actual_routines: set[int] = set()
    unmatched_outcome = set(outcome_dependencies)
    unmatched_lock_policies = {policy: (table, relation) for table, relation, policy in parent_lock_policies}
    for dep in owner["shared_dependencies"]:
        identity = dep["local_identity"]
        if dep["database_oid"] != database_oid or identity is None or identity["schema_name"] != "dayu_platform":
            raise PlatformMigrationAdmissionError(_CONFLICT)
        key = (dep["class_oid"], dep["object_oid"], dep["object_subid"], dep["dependency_type"])
        if key in unmatched_outcome:
            unmatched_outcome.remove(key)
            continue
        kind = identity["kind"]
        # 角色目录仅在 pg_policy、子槽为 0 时解析成 policy；再与已核父表 OID 逐项绑定。
        if kind == "policy" and identity["object_name"] == _LOCK_ONLY_POLICY:
            if (
                dep["dependency_type"] != "r"
                or unmatched_lock_policies.pop(dep["object_oid"], None)
                != (identity["parent_relation_name"], identity["parent_relation_oid"])
            ):
                raise PlatformMigrationAdmissionError(_CONFLICT)
            continue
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
    if actual_routines != routines or unmatched_outcome or unmatched_lock_policies:
        raise PlatformMigrationAdmissionError(_CONFLICT)


def _read_routines(
    connection: Connection, owner_oid: int, *, installed: bool, runtime_grants_applied: bool = False,
) -> tuple[tuple[str, int], ...]:
    """读取四个保留名称。按阶段要求缺席、owner 私有或最终 app 授权；漂移时拒绝。"""
    rows = connection.execute(_FUNCTION_CATALOG, {
        "names": list(_FUNCTIONS), "owner_oid": owner_oid, "runtime_grants_applied": runtime_grants_applied,
    }).all()
    if not installed:
        if rows:
            raise PlatformMigrationAdmissionError(_CONFLICT)
        return ()
    if len(rows) != len(_FUNCTIONS):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    routines: dict[str, int] = {}
    for oid, name, arguments, result, digest, argument_names, modes, attrs, acl in rows:
        if (
            type(oid) is not int or oid <= 0 or type(name) is not str or name in routines
            or attrs is not True or acl is not True
            or not isinstance(argument_names, list) or not isinstance(modes, list)
            or _FUNCTIONS.get(name) != (arguments, result, digest, tuple(argument_names), tuple(modes))
        ):
            raise PlatformMigrationAdmissionError(_CONFLICT)
        routines[name] = oid
    return tuple(sorted(routines.items()))


def _check_table_owner_privileges(connection: Connection) -> None:
    """核对五表 owner 的显式权限完整性，存在缺项或额外转授权时拒绝。"""
    table_owners = {name: grants for name, grants in connection.execute(_OWNER_PRIVILEGES_SQL)}
    if table_owners != {table: _TABLE_OWNER_GRANTS for table in _PARENT_TABLES}:
        raise PlatformMigrationAdmissionError(_CONFLICT)


def _read_parent_identities(connection: Connection) -> tuple[tuple[str, int, int], ...]:
    """在父表锁内读取已验证关系及策略的 OID。身份集合不完整时拒绝。"""
    identities: tuple[tuple[str, int, int], ...] = tuple(
        (name, relation_oid, policy_oid)
        for name, relation_oid, policy_oid in connection.execute(
            _PARENT_IDENTITIES, {"names": list(_PARENT_TABLES)},
        )
    )
    if tuple(name for name, _, _ in identities) != tuple(sorted(_PARENT_TABLES)) or any(
        type(oid) is not int or oid <= 0 for _, relation, policy in identities for oid in (relation, policy)
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return identities


def _stage_catalog(
    connection: Connection, lock: MigrationLockWitness, *, function_owner_oid: int, executor_oid: int,
    outcome_installed: bool, routines_installed: bool, runtime_grants_applied: bool, parent_grants_deferred: bool,
    outcome_runtime_grants_applied: bool = False, expected_head: str = _PREDECESSOR,
) -> F0CorrelationV2PrivateWitness:
    """核对当前阶段的角色、父表和例程目录，返回绑定证据；漂移时拒绝。"""
    assert_migration_lock(connection, lock)
    if (
        connection.exec_driver_sql(_ADMISSION).scalar_one() is not True
        or expected_head not in (_PREDECESSOR, _F0_REVISION)
        or tuple(connection.exec_driver_sql(_READ_HEAD).scalars()) != (expected_head,)
        or connection.exec_driver_sql(_PREREQUISITES).scalar_one() is not True
        or tuple(connection.exec_driver_sql(_ARC_COLUMNS_SQL).scalars()) != _ARC_COLUMNS
        or connection.execute(_SCHEMA_OWNER_ACL, {"owner_oid": function_owner_oid}).scalar_one_or_none() is not True
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    guard = _read_correlation_guard_identity(connection, _BODY)
    runtime_roles = read_f0_baseline_runtime_roles(connection.exec_driver_sql(f"SELECT {RUNTIME_ROLES_SQL}").scalar_one())
    _assert_security_catalog(
        connection, installed=True, arc_cutover=runtime_grants_applied,
        owner_grants_applied=runtime_grants_applied or not parent_grants_deferred,
    )
    parent_identities = _read_parent_identities(connection)
    parent_lock_policies = read_f0_parent_lock_only_identities(connection)
    parent_oids = {table: relation for table, relation, _ in parent_identities}
    if any(parent_oids.get(table) != relation for table, relation, _ in parent_lock_policies):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    _check_table_owner_privileges(connection)
    owner, executor = read_migration_authority_roles(connection)
    if (owner["role_oid"], executor["role_oid"]) != (function_owner_oid, executor_oid):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    if not outcome_installed and connection.exec_driver_sql(_OUTCOME_ABSENT).scalar_one() is not True:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    # B1 U7 授权期间 Q01/O01 仍保持私有；最终目录读取核对两组已生效授权。
    outcome_dependencies = frozenset(read_f0_outcome_role_dependencies(
        connection, function_owner_oid, runtime_grants_applied=outcome_runtime_grants_applied,
    )) if outcome_installed else frozenset()
    routines = _read_routines(
        connection, function_owner_oid, installed=routines_installed, runtime_grants_applied=runtime_grants_applied,
    )
    _check_role_dependencies(
        owner, executor, lock.database_oid, frozenset(oid for _, oid in routines),
        outcome_dependencies, parent_lock_policies,
    )
    return F0CorrelationV2PrivateWitness(
        function_owner_oid, executor_oid, runtime_roles, guard, parent_identities, parent_lock_policies,
        routines, outcome_dependencies,
        outcome_installed, parent_grants_deferred, _role_bytes(owner), _role_bytes(executor), lock,
    )


def install_f0_correlation_v2_private(
    connection: Connection, lock: MigrationLockWitness, *, function_owner_oid: int, executor_oid: int,
    outcome_installed: bool = False, parent_grants_deferred: bool = False,
) -> F0CorrelationV2PrivateWitness:
    """执行 U6 的四条私有 B1 例程安装。

    Args:
        connection: 已通过 U4 及五父表权限检查的根事务连接。
        lock: 同一连接和根事务的锁见证。
        function_owner_oid: 本次事务创建并核对的 function owner OID。
        executor_oid: 本次事务创建并核对的 executor OID。
        outcome_installed: U5 已安装 Q01/O01 私有目录。
        parent_grants_deferred: U6 父表仅安装租户策略，列授权延至 U7。

    Returns:
        绑定实际例程、父表及策略 OID、守卫、角色和事务身份的 U6 见证。

    Raises:
        PlatformMigrationAdmissionError: 前驱、授权、锁或安装结果漂移。
        DBAPIError: PostgreSQL 安装失败，调用方须回滚根事务。
    """
    assert_migration_lock(connection, lock)
    search_path = connection.exec_driver_sql("SELECT pg_catalog.current_setting('search_path')").scalar_one()
    connection.execute(_SET_SEARCH_PATH, {"path": "pg_catalog, pg_temp"})
    stage = {
        "function_owner_oid": function_owner_oid, "executor_oid": executor_oid,
        "outcome_installed": outcome_installed, "runtime_grants_applied": False,
        "parent_grants_deferred": parent_grants_deferred,
    }
    before = _stage_catalog(connection, lock, routines_installed=False, **stage)
    for statement in _CREATE:
        connection.exec_driver_sql(statement)
    for owner_sql, revoke_sql in zip(_FUNCTION_OWNERS, _FUNCTION_REVOKES, strict=True):
        connection.exec_driver_sql(owner_sql)
        connection.exec_driver_sql(revoke_sql)
    after = _stage_catalog(connection, lock, routines_installed=True, **stage)
    if replace(before, routines=after.routines) != after:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    connection.execute(_SET_SEARCH_PATH, {"path": search_path})
    assert_migration_lock(connection, lock)
    return after


def finalize_f0_correlation_v2_acl(
    connection: Connection, lock: MigrationLockWitness, witness: F0CorrelationV2PrivateWitness,
) -> None:
    """执行 U7 的 B1 运行授权和 ARC 权限切换。

    Args:
        connection: 与 U6 相同的根事务连接。
        lock: U6 使用的同一锁见证。
        witness: 私有安装函数返回的实际目录和事务见证。

    Returns:
        无。调用方完成其余 U7 授权和端点核验。

    Raises:
        PlatformMigrationAdmissionError: 私有目录、最终 ACL 或事务身份漂移。
        DBAPIError: PostgreSQL 授权失败，调用方须回滚根事务。
    """
    if witness._lock is not lock:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    assert_migration_lock(connection, lock)
    search_path = connection.exec_driver_sql("SELECT pg_catalog.current_setting('search_path')").scalar_one()
    connection.execute(_SET_SEARCH_PATH, {"path": "pg_catalog, pg_temp"})
    stage = {
        "function_owner_oid": witness.function_owner_oid, "executor_oid": witness.executor_oid,
        "outcome_installed": witness.outcome_installed, "routines_installed": True,
        "parent_grants_deferred": witness.parent_grants_deferred,
    }
    if _stage_catalog(connection, lock, runtime_grants_applied=False, **stage) != witness:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    if witness.parent_grants_deferred:
        finalize_f0_parent_owner_grants(connection)
    for statement in (*_FUNCTION_GRANTS, *_CORRELATION_ACL):
        connection.exec_driver_sql(statement)
    if _stage_catalog(connection, lock, runtime_grants_applied=True, **stage) != witness:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    connection.execute(_SET_SEARCH_PATH, {"path": search_path})
    assert_migration_lock(connection, lock)


def read_f0_correlation_v2_installed(
    connection: Connection, lock: MigrationLockWitness, witness: F0CorrelationV2PrivateWitness,
    *, expected_head: str = _PREDECESSOR,
) -> F0CorrelationV2InstalledWitness:
    """核对 U7 完成后的 B1 与 Q01/O01 目录，保留实际 F/E 角色证据。

    Args:
        connection: U6 安装和 U7 授权所用的根事务连接。
        lock: 绑定同一物理连接、数据库和顶层事务的原见证。
        witness: U6 返回的私有 B1 和 Q01/O01 对象见证。
        expected_head: 已执行到的原 0008 或候选 0010 头。

    Returns:
        锁内已核的最终对象身份和规范角色字节，供端点回执构造使用。

    Raises:
        PlatformMigrationAdmissionError: 锁、对象身份、定义、策略、授权或角色依赖漂移。
        DBAPIError: PostgreSQL 目录读取失败，调用方须回滚根事务。
    """
    if witness._lock is not lock or not witness.outcome_installed:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    assert_migration_lock(connection, lock)
    search_path = connection.exec_driver_sql("SELECT pg_catalog.current_setting('search_path')").scalar_one()
    connection.execute(_SET_SEARCH_PATH, {"path": "pg_catalog, pg_temp"})
    actual = _stage_catalog(
        connection, lock, function_owner_oid=witness.function_owner_oid, executor_oid=witness.executor_oid,
        outcome_installed=True, routines_installed=True, runtime_grants_applied=True,
        parent_grants_deferred=witness.parent_grants_deferred, outcome_runtime_grants_applied=True,
        expected_head=expected_head,
    )
    connection.execute(_SET_SEARCH_PATH, {"path": search_path})
    prior_dependencies = frozenset(dep for dep in actual.outcome_dependencies if dep[2] == 0)
    if replace(actual, outcome_dependencies=prior_dependencies) != witness:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    assert_migration_lock(connection, lock)
    return _installed_witness(actual, lock)


def reread_f0_correlation_v2_installed(
    connection: Connection, lock: MigrationLockWitness, function_owner_oid: int, executor_oid: int,
) -> F0CorrelationV2InstalledWitness:
    """在新的根事务验证候选 0010 的 B1 和 Q01 目录；身份漂移时拒绝。"""
    path = connection.exec_driver_sql("SELECT pg_catalog.current_setting('search_path')").scalar_one()
    connection.execute(_SET_SEARCH_PATH, {"path": "pg_catalog, pg_temp"})
    actual = _stage_catalog(
        connection, lock, function_owner_oid=function_owner_oid, executor_oid=executor_oid,
        outcome_installed=True, routines_installed=True, runtime_grants_applied=True,
        parent_grants_deferred=True, outcome_runtime_grants_applied=True, expected_head=_F0_REVISION,
    )
    connection.execute(_SET_SEARCH_PATH, {"path": path})
    assert_migration_lock(connection, lock)
    return _installed_witness(actual, lock)


def _installed_witness(
    actual: F0CorrelationV2PrivateWitness, lock: MigrationLockWitness,
) -> F0CorrelationV2InstalledWitness:
    """从已核原生目录保留最终身份与有序依赖。"""
    return F0CorrelationV2InstalledWitness(
        lock.database_oid, actual.function_owner_oid, actual.executor_oid, actual.runtime_roles,
        actual.guard, actual.parent_identities, actual.parent_lock_policies,
        actual.routines, tuple(sorted(actual.outcome_dependencies)),
        actual._function_owner_catalog_bytes, actual._executor_catalog_bytes, lock,
    )


def install_f0_correlation_v2(
    connection: Connection, lock: MigrationLockWitness, *, function_owner_oid: int, executor_oid: int,
    outcome_installed: bool = False, parent_grants_deferred: bool = False,
) -> None:
    """在同一事务完成 B1 私有安装和运行授权，供独立 B1 调用路径使用。

    Args:
        connection: 已完成 U4 和父表权限检查的根事务连接。
        lock: 当前根事务锁见证。
        function_owner_oid: 实际创建的 function owner OID。
        executor_oid: 实际创建的 executor OID。
        outcome_installed: 是否已安装 U5 的私有 Q01/O01 目录。
        parent_grants_deferred: 是否由本次 U7 补齐四张父表列授权。

    Returns:
        无。

    Raises:
        PlatformMigrationAdmissionError: 目录或事务身份漂移。
        DBAPIError: PostgreSQL 执行失败，调用方须回滚根事务。
    """
    witness = install_f0_correlation_v2_private(
        connection, lock, function_owner_oid=function_owner_oid, executor_oid=executor_oid,
        outcome_installed=outcome_installed, parent_grants_deferred=parent_grants_deferred,
    )
    finalize_f0_correlation_v2_acl(connection, lock, witness)
