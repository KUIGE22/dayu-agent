"""按原生目录核对 U5 的 Q01/O01 及其限定角色依赖。"""

from sqlalchemy import text
from sqlalchemy.engine import Connection

from dayu.investment.storage.db import PlatformMigrationAdmissionError

_CONFLICT = "F0_OUTCOME_CATALOG_CONFLICT"
# 原 P1 Q01 的列顺序与 PostgreSQL 16 内建类型/typmod。此清单独立于建表 DDL。
_COLUMNS = (
    ("tenant_id", 2950, -1),
    ("sink_key_sha256", 1042, 68),
    ("job_run_id", 2950, -1),
    ("correlation_id", 2950, -1),
    ("reserved_host_run_id", 25, -1),
    ("original_invocation_attempt_id", 2950, -1),
    ("original_invocation_attempt_fence", 20, -1),
    ("original_invocation_attempt_token_sha256", 1042, 68),
    ("completing_attempt_id", 2950, -1),
    ("completing_attempt_fence", 20, -1),
    ("completing_attempt_token_sha256", 1042, 68),
    ("host_outcome", 1043, 36),
    ("envelope_bytes", 17, -1),
    ("envelope_sha256", 1042, 68),
    ("result_schema_name", 1043, 100),
    ("result_schema_version", 23, -1),
    ("result_document_bytes", 17, -1),
    ("result_document_sha256", 1042, 68),
    ("committed_at", 1184, -1),
)
# 原 Q01 guard 与已核验内建类型限定的 O01 正文及 ABI。
_ROUTINES = (
    (
        "guard_q001_storage_v1",
        "647a245e90955d219099693194e564f85e19c0f8574ceda93ea2a0da986af152",
        (), (),
    ),
    (
        "commit_agent_run_outcome_v1",
        "746652be0bd50ab4346b0fb4699ea97acc0d30d0c2c2d572c7fc5576ee0defb0",
        (2950, 25, 2950, 2950, 25, 2950, 20, 25, 2950, 20, 25, 25, 17, 25, 25, 23, 17, 25, 2950, 20, 25),
        (
            "p_tenant_id", "p_sink_key_sha256", "p_job_run_id", "p_correlation_id", "p_reserved_host_run_id",
            "p_original_invocation_attempt_id", "p_original_invocation_attempt_fence",
            "p_original_invocation_attempt_token_sha256", "p_completing_attempt_id", "p_completing_attempt_fence",
            "p_completing_attempt_token_sha256", "p_host_outcome", "p_envelope_bytes", "p_envelope_sha256",
            "p_result_schema_name", "p_result_schema_version", "p_result_document_bytes", "p_result_document_sha256",
            "p_authorizing_attempt_id", "p_authorizing_fence", "p_authorizing_token_sha256",
        ),
    ),
    (
        "read_agent_run_outcome_v1",
        "7d3ca192e792f303d850c6b2a0f6510ef9d818b8661869311885e523f7fe68d6",
        (2950, 25), ("p_tenant_id", "p_sink_key_sha256"),
    ),
)
_COLUMN_SQL = ",\n    ".join(
    f"({number}, '{name}', {type_oid}::pg_catalog.oid, {typmod})"
    for number, (name, type_oid, typmod) in enumerate(_COLUMNS, 1)
)
_ROUTINE_SQL = ",\n    ".join(
    f"('{name}', '{digest}', ARRAY[{', '.join(map(str, argument_types))}]::pg_catalog.oid[], "
    f"ARRAY[{', '.join(repr(argument_name) for argument_name in argument_names)}]::pg_catalog.text[])"
    for name, digest, argument_types, argument_names in _ROUTINES
)
_POLICY_EXPRESSION = "((NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid = tenant_id)"
_CATALOG = text(f"""
WITH expected_columns(number, name, type_oid, typmod) AS (
    VALUES {_COLUMN_SQL}
), expected_routines(name, body_sha256, argument_types, argument_names) AS (
    VALUES {_ROUTINE_SQL}
), subject AS (
    SELECT c.oid AS table_oid, c.reltype AS rowtype_oid, c.relnamespace AS namespace_oid,
           c.relowner AS bootstrap_oid, owner.oid AS owner_oid, app.oid AS app_oid, audit.oid AS audit_oid,
           db.oid AS database_oid, c.relacl
    FROM pg_catalog.pg_class AS c
    JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
    JOIN pg_catalog.pg_type AS t ON t.oid = c.reltype
    JOIN pg_catalog.pg_am AS am ON am.oid = c.relam
    JOIN pg_catalog.pg_roles AS bootstrap ON bootstrap.rolname = current_user
    JOIN pg_catalog.pg_roles AS owner ON owner.oid = :owner_oid
    JOIN pg_catalog.pg_roles AS app ON app.rolname = 'dayu_platform_app'
    JOIN pg_catalog.pg_roles AS audit ON audit.rolname = 'dayu_platform_audit'
    JOIN pg_catalog.pg_database AS db ON db.datname = pg_catalog.current_database()
    WHERE n.nspname = 'dayu_platform' AND c.relname = 'agent_run_outcome_commits'
      AND bootstrap.rolsuper AND current_user = session_user AND c.relowner = bootstrap.oid
      AND n.nspowner = bootstrap.oid AND owner.rolname = 'dayu_platform_function_owner'
      AND NOT (owner.rolcanlogin OR owner.rolinherit OR owner.rolsuper OR owner.rolcreatedb
               OR owner.rolcreaterole OR owner.rolreplication OR owner.rolbypassrls)
      AND c.relkind = 'r' AND c.relpersistence = 'p' AND am.amname = 'heap'
      AND NOT c.relispartition AND c.reltablespace = 0::pg_catalog.oid AND c.reloptions IS NULL
      AND c.relrowsecurity AND c.relforcerowsecurity AND c.relacl IS NOT NULL
      AND t.typtype = 'c' AND t.typisdefined AND t.typrelid = c.oid AND t.typnamespace = n.oid
      AND t.typowner = c.relowner AND t.typname = c.relname
      AND NOT EXISTS (SELECT FROM pg_catalog.pg_inherits AS i WHERE c.oid IN (i.inhrelid, i.inhparent))
      AND NOT EXISTS (SELECT FROM pg_catalog.pg_rewrite AS r WHERE r.ev_class = c.oid)
), policies AS (
    SELECT p.oid, p.polname = 'tenant_isolation' AND p.polpermissive AND p.polcmd = '*'
       AND pg_catalog.cardinality(p.polroles) = 2 AND p.polroles @> ARRAY[s.app_oid, s.owner_oid]
       AND pg_catalog.pg_get_expr(p.polqual, p.polrelid) = :policy_expression
       AND pg_catalog.pg_get_expr(p.polwithcheck, p.polrelid) = :policy_expression AS exact
    FROM subject AS s
    JOIN pg_catalog.pg_policy AS p ON p.polrelid = s.table_oid
), columns AS (
    SELECT a.attnum, e.number IS NOT NULL AND a.attname::pg_catalog.text = e.name
       AND a.atttypid = e.type_oid AND a.atttypmod = e.typmod
       AND a.attnotnull AND NOT (a.attisdropped OR a.atthasdef OR a.atthasmissing)
       AND a.attislocal AND a.attinhcount = 0 AND a.attidentity = '' AND a.attgenerated = ''
       AND a.attcollation = t.typcollation AND a.attstorage = t.typstorage
       AND a.attcompression = ''
       AND CASE WHEN :runtime_grants_applied THEN a.attacl IS NOT NULL AND ARRAY(
           SELECT CASE WHEN g.grantor = s.bootstrap_oid AND g.grantee = s.owner_oid AND NOT g.is_grantable
                  THEN g.privilege_type END
           FROM pg_catalog.aclexplode(a.attacl) AS g ORDER BY g.privilege_type COLLATE pg_catalog."C"
       ) = ARRAY['INSERT', 'SELECT'] ELSE a.attacl IS NULL END AS exact
    FROM subject AS s
    JOIN pg_catalog.pg_attribute AS a ON a.attrelid = s.table_oid AND (a.attnum > 0 OR a.attacl IS NOT NULL)
    LEFT JOIN expected_columns AS e ON e.number = a.attnum
    LEFT JOIN pg_catalog.pg_type AS t ON t.oid = a.atttypid
), routines AS (
    SELECT p.oid, e.name, p.proowner = s.owner_oid AND p.prokind = 'f' AND lang.lanname = 'plpgsql'
       AND p.provolatile = 'v' AND p.proparallel = 'u' AND p.prosecdef
       AND NOT (p.proisstrict OR p.proleakproof)
       AND p.procost = 100 AND p.pronargdefaults = 0 AND p.proargdefaults IS NULL
       AND p.provariadic = 0::pg_catalog.oid AND p.prosupport = 0::pg_catalog.oid
       AND p.probin IS NULL AND p.prosqlbody IS NULL AND p.protrftypes IS NULL
       AND p.proallargtypes IS NULL AND p.proargmodes IS NULL
       AND p.proconfig = ARRAY['search_path=pg_catalog, dayu_platform', 'row_security=on']
       AND pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc, 'UTF8')), 'hex') = e.body_sha256
       AND ARRAY(SELECT pg_catalog.unnest(p.proargtypes)) = e.argument_types
       AND COALESCE(p.proargnames, ARRAY[]::pg_catalog.text[]) = e.argument_names
       AND CASE WHEN e.name = 'guard_q001_storage_v1' THEN
            p.prorettype = 'pg_catalog.trigger'::pg_catalog.regtype AND NOT p.proretset AND p.prorows = 0
           ELSE p.prorettype = s.rowtype_oid AND p.proretset AND p.prorows = 1000 END
       AND p.proacl IS NOT NULL AND ARRAY(
           SELECT CASE WHEN g.grantor = s.owner_oid AND g.privilege_type = 'EXECUTE' AND NOT g.is_grantable
                  THEN CASE WHEN g.grantee = s.owner_oid THEN 'owner' WHEN g.grantee = s.app_oid THEN 'app' END END
                  AS role_kind
           FROM pg_catalog.aclexplode(p.proacl) AS g ORDER BY role_kind
       ) = CASE WHEN e.name = 'guard_q001_storage_v1' OR NOT :runtime_grants_applied
                THEN ARRAY['owner'] ELSE ARRAY['app', 'owner'] END AS exact
    FROM subject AS s
    JOIN pg_catalog.pg_proc AS p ON p.pronamespace = s.namespace_oid
    JOIN expected_routines AS e ON p.proname::pg_catalog.text = e.name
    JOIN pg_catalog.pg_language AS lang ON lang.oid = p.prolang
), triggers AS (
    SELECT t.tgname = 'tr_q001_storage_v1' AND p.name = 'guard_q001_storage_v1'
       AND t.tgtype = 27 AND t.tgenabled = 'O' AND t.tgqual IS NULL AND t.tgnargs = 0
       AND t.tgargs = pg_catalog.decode('', 'hex') AND t.tgattr::pg_catalog.text = ''
       AND NOT (t.tgdeferrable OR t.tginitdeferred)
       AND t.tgparentid = 0::pg_catalog.oid AND t.tgconstraint = 0::pg_catalog.oid
       AND t.tgconstrrelid = 0::pg_catalog.oid AND t.tgconstrindid = 0::pg_catalog.oid
       AND t.tgoldtable IS NULL AND t.tgnewtable IS NULL AS exact
    FROM subject AS s
    JOIN pg_catalog.pg_trigger AS t ON t.tgrelid = s.table_oid AND NOT t.tgisinternal
    LEFT JOIN routines AS p ON p.oid = t.tgfoid
), expected_dependencies(class_oid, object_oid, object_subid, kind) AS (
    SELECT 'pg_catalog.pg_class'::pg_catalog.regclass::pg_catalog.oid, s.table_oid, c.attnum::pg_catalog.int4, 'a'
    FROM subject AS s CROSS JOIN columns AS c WHERE :runtime_grants_applied
    UNION ALL
    SELECT 'pg_catalog.pg_policy'::pg_catalog.regclass::pg_catalog.oid, p.oid, 0, 'r' FROM policies AS p
    UNION ALL
    SELECT 'pg_catalog.pg_proc'::pg_catalog.regclass::pg_catalog.oid, p.oid, 0, 'o' FROM routines AS p
), actual_dependencies AS (
    SELECT d.classid, d.objid, d.objsubid, d.deptype::pg_catalog.text
    FROM subject AS s
    JOIN pg_catalog.pg_shdepend AS d ON d.dbid = s.database_oid
      AND d.refclassid = 'pg_catalog.pg_authid'::pg_catalog.regclass AND d.refobjid = s.owner_oid
    WHERE (d.classid = 'pg_catalog.pg_class'::pg_catalog.regclass AND d.objid = s.table_oid)
       OR (d.classid = 'pg_catalog.pg_policy'::pg_catalog.regclass AND d.objid IN (SELECT oid FROM policies))
       OR (d.classid = 'pg_catalog.pg_proc'::pg_catalog.regclass AND d.objid IN (SELECT oid FROM routines))
)
SELECT d.class_oid, d.object_oid, d.object_subid, d.kind
FROM subject AS s CROSS JOIN expected_dependencies AS d
WHERE ARRAY(
    SELECT CASE WHEN g.grantor = s.bootstrap_oid AND NOT g.is_grantable THEN
           CASE WHEN g.grantee = s.bootstrap_oid THEN 'owner:' || g.privilege_type
                WHEN g.grantee = s.audit_oid THEN 'audit:' || g.privilege_type END END AS acl
    FROM pg_catalog.aclexplode(s.relacl) AS g ORDER BY acl
) = ARRAY['audit:SELECT', 'owner:DELETE', 'owner:INSERT', 'owner:REFERENCES', 'owner:SELECT',
          'owner:TRIGGER', 'owner:TRUNCATE', 'owner:UPDATE']
  AND (SELECT count(*) = {len(_COLUMNS)} AND bool_and(exact IS TRUE) FROM columns)
  AND (SELECT count(*) = {len(_ROUTINES)} AND bool_and(exact IS TRUE) FROM routines)
  AND (SELECT count(*) = 1 AND bool_and(exact IS TRUE) FROM policies)
  AND (SELECT count(*) = 1 AND bool_and(exact IS TRUE) FROM triggers)
  AND NOT EXISTS (SELECT * FROM expected_dependencies EXCEPT ALL SELECT * FROM actual_dependencies)
  AND NOT EXISTS (SELECT * FROM actual_dependencies EXCEPT ALL SELECT * FROM expected_dependencies)
""")


def read_f0_outcome_role_dependencies(
    connection: Connection, owner_oid: int, *, runtime_grants_applied: bool,
) -> set[tuple[int, int, int, str]]:
    """在同一目录截面核对 U5 已安装对象及其原生角色依赖。

    Args:
        connection: 持有 B5 根迁移锁、已完成 U5 的引导连接。
        owner_oid: 该事务实际创建的 function owner OID。
        runtime_grants_applied: 是否核对 U7 的最终运行权限。

    Returns:
        U5 的 4 条或 U7 后的 23 条目录依赖。U6 另验全局角色依赖闭集。

    Raises:
        PlatformMigrationAdmissionError: 目录、定义、ACL 或依赖集漂移。
        DBAPIError: PostgreSQL 读取失败，由调用方回滚根事务。
    """
    if not connection.in_transaction() or connection.in_nested_transaction():
        raise PlatformMigrationAdmissionError(_CONFLICT)
    dependencies = {
        (class_oid, object_oid, subid, kind)
        for class_oid, object_oid, subid, kind in connection.execute(
            _CATALOG, {
                "owner_oid": owner_oid, "policy_expression": _POLICY_EXPRESSION,
                "runtime_grants_applied": runtime_grants_applied,
            },
        )
    }
    expected_count = len(_ROUTINES) + 1 + (len(_COLUMNS) if runtime_grants_applied else 0)
    if len(dependencies) != expected_count:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return dependencies
