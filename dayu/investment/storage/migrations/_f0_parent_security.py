"""F0 五张前驱表的受限 owner 权限和租户策略。"""

from hashlib import sha256

from sqlalchemy.engine import Connection

from dayu.investment.storage.db import PlatformMigrationAdmissionError

_TABLES = ("organizations", "job_runs", "job_attempts", "job_leases", "agent_run_correlations")
_TABLE_NAMES = ", ".join(f"'{table}'" for table in _TABLES)
_OWNER = "dayu_platform_function_owner"
_APP = "dayu_platform_app"
_AUDIT = "dayu_platform_audit"
_ADMISSION_ERROR = "F0 parent security admission failed"
_CATALOG_DRIFT = "F0 parent security catalog drift"
_LOCK_ONLY_SQL_MISMATCH = "MIGRATION_DAG_ORACLE_MISMATCH"
_LOCK_ONLY_TABLES = _TABLES[:-1]
_LOCK_ONLY_POLICY = "f0_parent_owner_lock_only_v1"
_LOCK_ONLY_DDL = tuple(
    f"CREATE POLICY {_LOCK_ONLY_POLICY} ON dayu_platform.{table} AS RESTRICTIVE "
    f"FOR UPDATE TO {_OWNER} USING (true) WITH CHECK (false);"
    for table in _LOCK_ONLY_TABLES
)

# 冻结 B1 ACL 第 18–21 行、第 30–68 行。ARC 原始写权限切换与四个 v2 入口同批安装。
_OWNER_GRANTS = (
    "GRANT SELECT(id),UPDATE(id) ON dayu_platform.organizations TO dayu_platform_function_owner;",
    "GRANT SELECT(id,tenant_id,idempotency_key,state,deadline_at,current_attempt_number,cancel_requested_at),UPDATE(version) ON dayu_platform.job_runs TO dayu_platform_function_owner;",
    "GRANT SELECT(id,tenant_id,job_run_id,attempt_number,state,fence,lease_token_sha256,lease_expires_at),UPDATE(version) ON dayu_platform.job_attempts TO dayu_platform_function_owner;",
    "GRANT SELECT(id,tenant_id,job_run_id,attempt_id,fence,token_sha256,acquired_at,expires_at,released_at,release_reason),UPDATE(version) ON dayu_platform.job_leases TO dayu_platform_function_owner;",
)

_POLICY_DDL = """
DROP POLICY tenant_isolation ON dayu_platform.organizations;
CREATE POLICY tenant_isolation ON dayu_platform.organizations
FOR ALL TO dayu_platform_app,dayu_platform_function_owner
USING ((NULLIF(current_setting('app.tenant_id',true),''))::uuid=id)
WITH CHECK ((NULLIF(current_setting('app.tenant_id',true),''))::uuid=id);
ALTER TABLE dayu_platform.organizations ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_platform.organizations FORCE ROW LEVEL SECURITY;
DROP POLICY tenant_isolation ON dayu_platform.job_runs;
CREATE POLICY tenant_isolation ON dayu_platform.job_runs
FOR ALL TO dayu_platform_app,dayu_platform_function_owner
USING ((NULLIF(current_setting('app.tenant_id',true),''))::uuid=tenant_id)
WITH CHECK ((NULLIF(current_setting('app.tenant_id',true),''))::uuid=tenant_id);
ALTER TABLE dayu_platform.job_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_platform.job_runs FORCE ROW LEVEL SECURITY;
DROP POLICY tenant_isolation ON dayu_platform.job_attempts;
CREATE POLICY tenant_isolation ON dayu_platform.job_attempts
FOR ALL TO dayu_platform_app,dayu_platform_function_owner
USING ((NULLIF(current_setting('app.tenant_id',true),''))::uuid=tenant_id)
WITH CHECK ((NULLIF(current_setting('app.tenant_id',true),''))::uuid=tenant_id);
ALTER TABLE dayu_platform.job_attempts ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_platform.job_attempts FORCE ROW LEVEL SECURITY;
DROP POLICY tenant_isolation ON dayu_platform.job_leases;
CREATE POLICY tenant_isolation ON dayu_platform.job_leases
FOR ALL TO dayu_platform_app,dayu_platform_function_owner
USING ((NULLIF(current_setting('app.tenant_id',true),''))::uuid=tenant_id)
WITH CHECK ((NULLIF(current_setting('app.tenant_id',true),''))::uuid=tenant_id);
ALTER TABLE dayu_platform.job_leases ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_platform.job_leases FORCE ROW LEVEL SECURITY;
DROP POLICY tenant_isolation ON dayu_platform.agent_run_correlations;
CREATE POLICY tenant_isolation ON dayu_platform.agent_run_correlations
FOR ALL TO dayu_platform_app,dayu_platform_function_owner
USING ((NULLIF(current_setting('app.tenant_id',true),''))::uuid=tenant_id)
WITH CHECK ((NULLIF(current_setting('app.tenant_id',true),''))::uuid=tenant_id);
ALTER TABLE dayu_platform.agent_run_correlations ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_platform.agent_run_correlations FORCE ROW LEVEL SECURITY;
"""

_ADMISSION = f"""
SELECT session_user = current_user
   AND pg_catalog.current_setting('server_version_num') = '160014'
   AND pg_catalog.current_setting('session_replication_role') = 'origin'
   AND pg_catalog.current_setting('transaction_read_only') = 'off'
   AND pg_catalog.current_setting('transaction_isolation') = 'read committed'
   AND (SELECT rolsuper FROM pg_catalog.pg_roles WHERE rolname = current_user)
   AND EXISTS (
       SELECT 1 FROM pg_catalog.pg_roles AS r
       WHERE r.rolname = '{_OWNER}'
         AND NOT (r.rolcanlogin OR r.rolinherit OR r.rolsuper OR r.rolcreatedb
                  OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls)
         AND r.rolconnlimit = -1 AND r.rolvaliduntil IS NULL
         AND pg_catalog.has_schema_privilege(r.oid, 'dayu_platform', 'USAGE')
         AND NOT pg_catalog.has_schema_privilege(r.oid, 'dayu_platform', 'CREATE')
         AND NOT EXISTS (
             SELECT 1 FROM pg_catalog.pg_auth_members AS m
             WHERE m.roleid = r.oid OR m.member = r.oid
         )
   )
   AND (
       SELECT count(DISTINCT relation)
       FROM pg_catalog.pg_locks
       WHERE pid = pg_catalog.pg_backend_pid() AND granted
         AND locktype = 'relation' AND mode = 'ShareRowExclusiveLock'
         AND relation IN ('dayu_platform.job_runs'::regclass,
                          'dayu_platform.job_attempts'::regclass,
                          'dayu_platform.job_leases'::regclass,
                          'dayu_platform.agent_run_correlations'::regclass)
   ) = 4
"""

_POLICY_COLUMNS = """
t.relname::text, t.relkind::text, t.relrowsecurity, t.relforcerowsecurity,
       t.relowner = n.nspowner AND pg_catalog.pg_get_userbyid(t.relowner) = current_user,
       p.polname::text, p.polcmd::text, p.polpermissive,
       ARRAY(SELECT pg_catalog.pg_get_userbyid(r) FROM unnest(p.polroles) AS r
             ORDER BY pg_catalog.pg_get_userbyid(r)),
       pg_catalog.pg_get_expr(p.polqual, p.polrelid),
       pg_catalog.pg_get_expr(p.polwithcheck, p.polrelid)
"""
_POLICY_RELATIONS = f"""
FROM pg_catalog.pg_class AS t
JOIN pg_catalog.pg_namespace AS n ON n.oid = t.relnamespace
LEFT JOIN pg_catalog.pg_policy AS p ON p.polrelid = t.oid
WHERE n.nspname = 'dayu_platform' AND t.relname IN ({_TABLE_NAMES})
"""
_POLICY_ORDER = 'ORDER BY t.relname COLLATE pg_catalog."C", p.polname COLLATE pg_catalog."C"'
_POLICY_CATALOG = f"SELECT {_POLICY_COLUMNS} {_POLICY_RELATIONS} {_POLICY_ORDER}"
_LOCK_ONLY_CATALOG = f"""
SELECT {_POLICY_COLUMNS}, t.oid, p.oid
{_POLICY_RELATIONS} AND p.polname = '{_LOCK_ONLY_POLICY}'
{_POLICY_ORDER}
"""

_ACL_CATALOG = f"""
WITH parents AS (
    SELECT t.oid, t.relname, t.relowner, t.relacl
    FROM pg_catalog.pg_class AS t
    JOIN pg_catalog.pg_namespace AS n ON n.oid = t.relnamespace
    WHERE n.nspname = 'dayu_platform' AND t.relname IN ({_TABLE_NAMES})
)
SELECT t.relname::text, NULL::text,
       pg_catalog.pg_get_userbyid(g.grantee)::text, g.privilege_type, g.is_grantable,
       g.grantor = t.relowner
FROM parents AS t
CROSS JOIN LATERAL pg_catalog.aclexplode(t.relacl) AS g
WHERE g.grantee <> t.relowner
UNION ALL
SELECT t.relname::text, a.attname::text,
       pg_catalog.pg_get_userbyid(g.grantee)::text, g.privilege_type, g.is_grantable,
       g.grantor = t.relowner
FROM parents AS t
JOIN pg_catalog.pg_attribute AS a ON a.attrelid = t.oid
CROSS JOIN LATERAL pg_catalog.aclexplode(a.attacl) AS g
WHERE a.attnum > 0 AND NOT a.attisdropped
"""

# 0005 的原始 app 列级 UPDATE。audit 在每张表仅有 SELECT。
_APP_UPDATE_COLUMNS = {
    "job_runs": ("state", "available_at", "current_attempt_number", "next_event_sequence",
                 "cancel_requested_at", "cancel_reason", "completed_at", "safe_failure_code",
                 "updated_at", "version"),
    "job_attempts": ("state", "lease_expires_at", "last_heartbeat_at", "finished_at",
                     "safe_failure_code", "updated_at", "version"),
    "job_leases": ("released_at", "release_reason", "updated_at", "version"),
    "agent_run_correlations": ("state", "observed_at", "last_observation_sha256", "updated_at", "version"),
}
_ORIGINAL_ACL = {
    (table, None, role, privilege, False, True)
    for table in _TABLES
    for role, privilege in ((_APP, "SELECT"), (_APP, "INSERT"), (_AUDIT, "SELECT"))
} | {("organizations", None, _APP, "UPDATE", False, True)} | {
    (table, column, _APP, "UPDATE", False, True)
    for table, columns in _APP_UPDATE_COLUMNS.items()
    for column in columns
}
_OWNER_SELECT_COLUMNS = {
    "organizations": ("id",),
    "job_runs": ("id", "tenant_id", "idempotency_key", "state", "deadline_at",
                 "current_attempt_number", "cancel_requested_at"),
    "job_attempts": ("id", "tenant_id", "job_run_id", "attempt_number", "state", "fence",
                     "lease_token_sha256", "lease_expires_at"),
    "job_leases": ("id", "tenant_id", "job_run_id", "attempt_id", "fence", "token_sha256",
                   "acquired_at", "expires_at", "released_at", "release_reason"),
}
_OWNER_ACL = {
    (table, column, _OWNER, "SELECT", False, True)
    for table, columns in _OWNER_SELECT_COLUMNS.items()
    for column in columns
} | {
    (table, "id" if table == "organizations" else "version", _OWNER, "UPDATE", False, True)
    for table in _OWNER_SELECT_COLUMNS
}
_POLICY_TEMPLATE = "((NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid = {})"
_ARC_COLUMNS = (
    "id", "tenant_id", "job_run_id", "attempt_id", "idempotency_key", "reserved_host_run_id",
    "state", "observed_at", "last_observation_sha256", "created_at", "updated_at", "version",
    "original_invocation_attempt_id", "original_invocation_attempt_fence", "original_invocation_attempt_token_sha256",
    "send_authority_id", "send_authority_fence", "send_authority_issued_at", "send_authority_expires_at",
    "send_authority_request_fingerprint", "send_authority_state", "send_authority_fingerprint", "sink_key_sha256",
    "start_dispatch_version", "invocation_authority_slot_active", "invocation_authority_slot_fingerprint",
)


def _checked_lock_only_ddl(statements: tuple[str, ...]) -> tuple[str, ...]:
    """校验待执行的四条 SQL 的实际顺序和 UTF-8 摘要，失配时拒绝。"""
    if (
        type(statements) is not tuple
        or len(statements) != len(_LOCK_ONLY_TABLES)
        or any(type(statement) is not str or "\0" in statement for statement in statements)
        or sha256(b"\0".join(statement.encode("utf-8") for statement in statements)).hexdigest()
        != "4f9db647d486497efc446470c2c0d8b3ab66296da40af3ed9887318bc933a9c4"
    ):
        raise PlatformMigrationAdmissionError(_LOCK_ONLY_SQL_MISMATCH)
    return statements


def read_f0_parent_lock_only_ddl() -> tuple[str, ...]:
    """无参数。返回实际加载且已核验的父表锁策略 SQL 快照，源字节失配时拒绝。"""
    return _checked_lock_only_ddl(_LOCK_ONLY_DDL)


def _lock_only_policy(table: str) -> tuple[str, str, bool, bool, bool, str, str, bool, list[str], str, str]:
    """按表名构造锁策略的预期目录行，固定规则无额外异常。"""
    return (table, "r", True, True, True, _LOCK_ONLY_POLICY, "w", False, [_OWNER], "true", "false")


def read_f0_parent_lock_only_identities(connection: Connection) -> tuple[tuple[str, int, int], ...]:
    """在已持父表 DDL 防护锁的事务读取四个锁策略身份。

    Args:
        connection: 安装或回读事务连接，持有相关表上的 DDL 防护锁。

    Returns:
        按组织、Job、attempt、lease 顺序排列的表名、关系 OID 和策略 OID。

    Raises:
        PlatformMigrationAdmissionError: 策略定义、归属或身份集合漂移。
        DBAPIError: 实库目录读取失败。
    """
    rows = [tuple(row) for row in connection.exec_driver_sql(_LOCK_ONLY_CATALOG)]
    if [row[:-2] for row in rows] != [_lock_only_policy(table) for table in sorted(_LOCK_ONLY_TABLES)]:
        raise PlatformMigrationAdmissionError(_CATALOG_DRIFT)
    identities: dict[str, tuple[int, int]] = {}
    for row in rows:
        table, relation_oid, policy_oid = row[0], row[-2], row[-1]
        if type(relation_oid) is not int or relation_oid <= 0 or type(policy_oid) is not int or policy_oid <= 0:
            raise PlatformMigrationAdmissionError(_CATALOG_DRIFT)
        identities[table] = (relation_oid, policy_oid)
    if any(len({identity[index] for identity in identities.values()}) != len(rows) for index in (0, 1)):
        raise PlatformMigrationAdmissionError(_CATALOG_DRIFT)
    return tuple((table, *identities[table]) for table in _LOCK_ONLY_TABLES)


def _assert_security_catalog(
    connection: Connection, *, installed: bool, arc_cutover: bool = False, owner_grants_applied: bool = True,
) -> None:
    """比对五张表的 owner、租户策略和精确非 owner 授权。

    Args:
        connection: 持有原四表锁及全局迁移锁的迁移根事务。
        installed: 是否核验迁移写入后的目录。
        arc_cutover: 四个 v2 入口已切换 ARC 表和列授权。
        owner_grants_applied: 四张父表已应用 owner 列级授权。

    Returns:
        无。

    Raises:
        PlatformMigrationAdmissionError: 任一目录条目缺失、漂移或超额。
    """

    roles = [_APP, _OWNER] if installed else [_APP]
    expected_policies = []
    for table in sorted(_TABLES):
        if installed and table in _LOCK_ONLY_TABLES:
            expected_policies.append(_lock_only_policy(table))
        key = "id" if table == "organizations" else "tenant_id"
        expression = _POLICY_TEMPLATE.format(key)
        expected_policies.append(
            (table, "r", True, True, True, "tenant_isolation", "*", True, roles, expression, expression)
        )
    policies = connection.exec_driver_sql(_POLICY_CATALOG).all()
    grants = connection.exec_driver_sql(_ACL_CATALOG).all()
    expected_grants = _ORIGINAL_ACL | _OWNER_ACL if installed and owner_grants_applied else _ORIGINAL_ACL
    if arc_cutover:
        arc = "agent_run_correlations"
        expected_grants = {grant for grant in expected_grants if grant[0] != arc} | {
            (arc, None, role, "SELECT", False, True) for role in (_APP, _AUDIT)
        } | {
            (arc, column, _OWNER, privilege, False, True)
            for column in _ARC_COLUMNS for privilege in ("SELECT", "INSERT")
        } | {
            (arc, column, _OWNER, "UPDATE", False, True) for column in _APP_UPDATE_COLUMNS[arc]
        }
    if (
        [tuple(row) for row in policies] != expected_policies
        or len(grants) != len(expected_grants)
        or {tuple(row) for row in grants} != expected_grants
    ):
        raise PlatformMigrationAdmissionError(_CATALOG_DRIFT)


def install_f0_parent_security(
    connection: Connection, *, defer_owner_grants: bool = False, lock_only_ddl: tuple[str, ...] | None = None,
) -> None:
    """安装 B1 五表租户策略，并按当前迁移阶段安排受限 owner 授权。

    Args:
        connection: 已验证角色来源并持有全局迁移锁和 F0 四表前驱锁的迁移根事务。
        defer_owner_grants: 分阶段安装时保留四张父表的原 ACL，最终授权由 U7 应用。
        lock_only_ddl: Alembic 首条 DDL 前取得的已核快照。独立调用时读取同一来源。

    Returns:
        无。原应用 ARC ACL 切换由四个 v2 入口的安装步骤承担。

    Raises:
        PlatformMigrationAdmissionError: 事务、角色、锁或目录不符。
        DBAPIError: 数据库操作失败，调用方必须回滚根事务。
    """

    if not connection.in_transaction() or connection.in_nested_transaction():
        raise PlatformMigrationAdmissionError(_ADMISSION_ERROR)
    if connection.exec_driver_sql(_ADMISSION).scalar_one() is not True:
        raise PlatformMigrationAdmissionError(_ADMISSION_ERROR)

    lock_statements = read_f0_parent_lock_only_ddl() if lock_only_ddl is None else _checked_lock_only_ddl(lock_only_ddl)
    _assert_security_catalog(connection, installed=False)
    # 由原策略 DDL 获取强锁，保留已裁决的锁来源和顺序。
    for statement in _POLICY_DDL.split(";"):
        if statement.strip():
            connection.exec_driver_sql(statement)
    for statement in lock_statements:
        connection.exec_driver_sql(statement)
    if defer_owner_grants:
        _assert_security_catalog(connection, installed=True, owner_grants_applied=False)
    else:
        finalize_f0_parent_owner_grants(connection)


def finalize_f0_parent_owner_grants(connection: Connection) -> None:
    """核对策略和旧 ACL，应用四张父表的精确 owner 授权。

    Args:
        connection: 同一迁移根事务，五表策略已安装，ARC ACL 尚未切换。

    Returns:
        无。调用方继续切换 ARC 和入口权限。

    Raises:
        PlatformMigrationAdmissionError: 事务、角色、锁或目录不符。
        DBAPIError: PostgreSQL 操作失败，调用方必须回滚根事务。
    """
    if not connection.in_transaction() or connection.in_nested_transaction():
        raise PlatformMigrationAdmissionError(_ADMISSION_ERROR)
    if connection.exec_driver_sql(_ADMISSION).scalar_one() is not True:
        raise PlatformMigrationAdmissionError(_ADMISSION_ERROR)
    _assert_security_catalog(connection, installed=True, owner_grants_applied=False)
    for statement in _OWNER_GRANTS:
        connection.exec_driver_sql(statement)
    _assert_security_catalog(connection, installed=True)
