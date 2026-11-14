"""核对原 Main 0008 的平台关系集合并绑定实库 OID。"""

from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.engine import Connection

from dayu.investment.domain.evidence import JsonValue
from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_baseline_acl import (
    SCHEMA_ACL_SQL,
    TABLE_ACL_SQL,
    F0BaselineSchemaACL,
    F0BaselineTableACL,
    read_f0_baseline_schema_acl,
    read_f0_baseline_table_acl,
)
from dayu.investment.storage.migrations._f0_baseline_columns import _EXPECTED_COLUMNS
from dayu.investment.storage.migrations._f0_baseline_keys import (
    CONSTRAINTS_SQL,
    INDEXES_SQL,
    F0BaselineConstraint,
    F0BaselineIndex,
    read_f0_baseline_keys,
)
from dayu.investment.storage.migrations._f0_baseline_policies import (
    POLICIES_SQL,
    F0BaselinePolicy,
    read_f0_baseline_policies,
)
from dayu.investment.storage.migrations._f0_baseline_routines import (
    ROUTINES_SQL,
    TRIGGERS_SQL,
    F0BaselineRoutine,
    F0BaselineTrigger,
    read_f0_baseline_routines,
    read_f0_baseline_triggers,
)
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_DRIFT = "MIGRATION_DAG_ORACLE_MISMATCH"
_PREDECESSOR = "0008_candidate_intake"
_UINT32_MAX = 2**32 - 1
_SEARCH_PATH = "SELECT pg_catalog.current_setting('search_path')"
_SET_SEARCH_PATH = text("SELECT pg_catalog.set_config('search_path', :path, true)")

# 原 Main 2ef42916 的 0001–0008 CREATE TABLE 与 RLS 声明，按迁移分组固定。
_TABLES_BY_REVISION = (
    (
        "organizations", "companies", "securities", "source_definitions", "users", "roles", "permissions",
        "user_roles", "role_permissions", "api_tokens", "source_subscriptions", "source_sync_runs",
        "source_health_snapshots",
    ),
    ("workspace_import_markers", "research_bundle_locators"),
    ("job_definitions", "job_runs", "job_attempts", "job_leases", "job_attempt_receipts", "job_events",
     "agent_run_correlations"),
    ("job_schedules", "job_schedule_occurrences"),
    ("source_sync_operations", "source_health_states", "source_health_alert_outbox"),
    (),
    ("facts", "claims", "claim_versions", "evidence_links", "claim_conflicts", "research_candidates"),
    ("candidate_intake_receipts",),
)
_PUBLIC_TABLES = frozenset({"companies", "securities", "source_definitions"})
_EXPECTED = tuple(sorted((name, name not in _PUBLIC_TABLES) for names in _TABLES_BY_REVISION for name in names))

_ADMISSION = """
SELECT r.rolsuper AND current_user = session_user
   AND pg_catalog.current_setting('server_version_num') = '160014'
   AND pg_catalog.current_setting('transaction_isolation') = 'read committed'
   AND pg_catalog.current_setting('transaction_read_only') = 'off'
   AND pg_catalog.current_setting('session_replication_role') = 'origin'
   AND EXISTS (
       SELECT 1 FROM pg_catalog.pg_class AS c
       JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
       WHERE n.nspname = 'public' AND c.relname = 'alembic_version'
         AND c.relkind = 'r' AND c.relpersistence = 'p' AND c.relowner = r.oid
         AND NOT c.relispartition
   )
FROM pg_catalog.pg_roles AS r WHERE r.rolname = current_user
"""

_RELATIONS = text(f"""
SELECT c.relname::text, c.relkind::text, c.oid, c.reltype, c.relowner,
       c.relrowsecurity, c.relforcerowsecurity,
       (SELECT count(*) = 1 AND bool_and(version_num COLLATE pg_catalog."C" = :head)
        FROM ONLY public.alembic_version)
       AND EXISTS (
           SELECT 1 FROM pg_catalog.pg_class AS version
           JOIN pg_catalog.pg_namespace AS version_schema ON version_schema.oid = version.relnamespace
           WHERE version_schema.nspname = 'public' AND version.relname = 'alembic_version'
             AND version.relkind = 'r' AND version.relpersistence = 'p' AND version.relowner = bootstrap.oid
             AND NOT version.relispartition
             AND NOT EXISTS (SELECT FROM pg_catalog.pg_inherits AS i
                             WHERE i.inhrelid = version.oid OR i.inhparent = version.oid)
       ) AS exact_head,
       CASE c.relkind
         WHEN 'r' THEN c.relpersistence = 'p' AND c.relowner = n.nspowner AND c.relowner = bootstrap.oid
            AND NOT c.relispartition
            AND NOT EXISTS (SELECT FROM pg_catalog.pg_inherits AS i
                            WHERE i.inhrelid = c.oid OR i.inhparent = c.oid)
            AND t.typtype = 'c' AND t.typisdefined AND t.typrelid = c.oid
            AND t.typnamespace = n.oid AND t.typname = c.relname AND t.typowner = c.relowner
         WHEN 'i' THEN c.relpersistence = 'p' AND c.relowner = bootstrap.oid
            AND index_parent.relnamespace = n.oid AND index_parent.relkind = 'r'
         ELSE false
       END AS admissible,
       CASE WHEN c.relkind = 'r' THEN (
           SELECT pg_catalog.jsonb_agg(pg_catalog.jsonb_build_array(
               a.attnum, a.attname::text, a.atttypid::bigint, a.atttypmod, a.attcollation::bigint,
               pg_catalog.format_type(a.atttypid, a.atttypmod), a.attnotnull,
               pg_catalog.pg_get_expr(d.adbin, d.adrelid),
               NOT (a.attisdropped OR a.atthasmissing) AND a.attislocal AND a.attinhcount = 0
               AND col_type.typnamespace = 'pg_catalog'::pg_catalog.regnamespace
               AND a.attcollation = col_type.typcollation AND a.attstorage = col_type.typstorage
               AND a.attcompression = '' AND a.attidentity = '' AND a.attgenerated = ''
               AND a.atthasdef = (d.oid IS NOT NULL)
           ) ORDER BY a.attnum)
           FROM pg_catalog.pg_attribute AS a
           LEFT JOIN pg_catalog.pg_type AS col_type ON col_type.oid = a.atttypid
           LEFT JOIN pg_catalog.pg_attrdef AS d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
           WHERE a.attrelid = c.oid AND a.attnum > 0
       ) END AS columns,
       CASE WHEN c.relkind = 'r' THEN {CONSTRAINTS_SQL} END AS constraints,
       CASE WHEN c.relkind = 'r' THEN {INDEXES_SQL} END AS indexes,
       CASE WHEN c.relkind = 'r' THEN {POLICIES_SQL} END AS policies,
       CASE WHEN c.relkind = 'r' THEN {TRIGGERS_SQL} END AS triggers,
       CASE WHEN c.relkind = 'r' AND c.relname = 'organizations' THEN {ROUTINES_SQL} END AS routines,
       CASE WHEN c.relkind = 'r' THEN {TABLE_ACL_SQL} END AS table_acl,
       CASE WHEN c.relkind = 'r' AND c.relname = 'organizations' THEN {SCHEMA_ACL_SQL} END AS schema_acl,
       NOT EXISTS (
           SELECT 1 FROM pg_catalog.pg_trigger AS tr
           LEFT JOIN pg_catalog.pg_constraint AS k ON k.oid = tr.tgconstraint
           LEFT JOIN pg_catalog.pg_class AS src ON src.oid = k.conrelid
           LEFT JOIN pg_catalog.pg_class AS dst ON dst.oid = k.confrelid
           WHERE tr.tgrelid = c.oid AND tr.tgisinternal
             AND (k.contype = 'f' AND src.relnamespace = c.relnamespace
                  AND dst.relnamespace = c.relnamespace AND c.oid IN (k.conrelid, k.confrelid)) IS NOT TRUE
       ) AS internal_triggers_bound
FROM pg_catalog.pg_namespace AS n
JOIN pg_catalog.pg_class AS c ON c.relnamespace = n.oid
JOIN pg_catalog.pg_roles AS bootstrap ON bootstrap.rolname = current_user
LEFT JOIN pg_catalog.pg_type AS t ON t.oid = c.reltype
LEFT JOIN pg_catalog.pg_index AS i ON i.indexrelid = c.oid
LEFT JOIN pg_catalog.pg_class AS index_parent ON index_parent.oid = i.indrelid
WHERE n.nspname = 'dayu_platform'
ORDER BY (c.relname <> 'organizations'), c.relname COLLATE pg_catalog."C"
""")


@dataclass(frozen=True, slots=True)
class F0BaselineColumn:
    """通过字面定义校验的实际列身份，保留物理列号。"""

    number: int
    name: str
    type_oid: int
    type_modifier: int
    collation_oid: int
    formatted_type: str
    not_null: bool
    default_sql: str | None


@dataclass(frozen=True, slots=True)
class F0BaselineRelation:
    """本库已核关系、行类型及所有者身份。"""

    name: str
    relation_oid: int
    rowtype_oid: int
    owner_oid: int
    rls_enabled: bool
    rls_forced: bool
    columns: tuple[F0BaselineColumn, ...]
    constraints: tuple[F0BaselineConstraint, ...]
    indexes: tuple[F0BaselineIndex, ...]
    policies: tuple[F0BaselinePolicy, ...]
    triggers: tuple[F0BaselineTrigger, ...]
    acl: F0BaselineTableACL


@dataclass(frozen=True, slots=True)
class F0BaselineCatalog:
    """同一目录快照中的关系和平台函数。"""

    relations: tuple[F0BaselineRelation, ...]
    routines: tuple[F0BaselineRoutine, ...]
    schema_acl: F0BaselineSchemaACL


def _read_columns(table: str, raw: JsonValue) -> tuple[F0BaselineColumn, ...]:
    """逐列核对 table 的目录数组 raw 并保留实际物理槽位。

    Returns:
        原始可见列，依物理列号排序。回退留下的删除槽须由退休回执另行核对。

    Raises:
        PlatformMigrationAdmissionError: 列定义、目录类型或槽位不符。
    """
    expected = _EXPECTED_COLUMNS.get(table)
    if expected is None or not isinstance(raw, list) or len(raw) != len(expected):
        raise PlatformMigrationAdmissionError(_DRIFT)
    columns: list[F0BaselineColumn] = []
    for slot, (row, definition) in enumerate(zip(raw, expected, strict=True), 1):
        if not isinstance(row, list) or len(row) != 9:
            raise PlatformMigrationAdmissionError(_DRIFT)
        number, name, oid, modifier, collation, formatted, required, default, exact = row
        if (
            type(number) is not int or number != slot or exact is not True
            or type(name) is not str or type(formatted) is not str or type(required) is not bool
            or type(oid) is not int or not 0 < oid <= _UINT32_MAX or type(modifier) is not int
            or type(collation) is not int or not 0 <= collation <= _UINT32_MAX
            or (default is not None and type(default) is not str)
            or (name, formatted, required, default) != definition
        ):
            raise PlatformMigrationAdmissionError(_DRIFT)
        columns.append(F0BaselineColumn(number, name, oid, modifier, collation, formatted, required, default))
    return tuple(columns)


def read_f0_baseline_relations(
    connection: Connection, witness: MigrationLockWitness,
) -> F0BaselineCatalog:
    """核对原 0008 平台表集合，返回按名称排序的实际关系身份。

    Args:
        connection: 已取得原迁移全局锁的 bootstrap 根事务连接。
        witness: 同一物理连接和顶层事务的实际锁见证。

    Returns:
        原始平台目录和无外部成员时的 schema、角色、表及列授权。

    Raises:
        PlatformMigrationAdmissionError: 事务、版本或平台关系目录不符。
        DBAPIError: PostgreSQL 读取失败，调用方负责迁移事务终态。
    """

    assert_migration_lock(connection, witness)
    if connection.exec_driver_sql(_ADMISSION).scalar_one_or_none() is not True:
        raise PlatformMigrationAdmissionError(_DRIFT)

    # 固定默认表达式的反解析路径，保留其他 schema 的函数限定名。
    search_path = connection.exec_driver_sql(_SEARCH_PATH).scalar_one()
    connection.execute(_SET_SEARCH_PATH, {"path": "pg_catalog, pg_temp"})
    rows = connection.execute(_RELATIONS, {"head": _PREDECESSOR}).all()
    connection.execute(_SET_SEARCH_PATH, {"path": search_path})
    tables: list[F0BaselineRelation] = []
    routines: tuple[F0BaselineRoutine, ...] | None = None
    schema_acl: F0BaselineSchemaACL | None = None
    # 版本行与关系集合必须来自同一个 READ COMMITTED 语句快照。
    for row in rows:
        (
            name, kind, relation_oid, rowtype_oid, owner_oid, enabled, forced,
            exact_head, admissible, raw, keys, indexes, policies, triggers, raw_routines,
            table_acl, raw_schema_acl, internal_triggers_bound,
        ) = row
        if exact_head is not True or admissible is not True or internal_triggers_bound is not True:
            raise PlatformMigrationAdmissionError(_DRIFT)
        if kind == "i":
            continue
        if (
            type(name) is not str or kind != "r" or type(enabled) is not bool or type(forced) is not bool
            or not all(type(oid) is int and 0 < oid <= _UINT32_MAX for oid in (relation_oid, rowtype_oid, owner_oid))
        ):
            raise PlatformMigrationAdmissionError(_DRIFT)
        columns = _read_columns(name, raw)
        constraints, physical_indexes = read_f0_baseline_keys(name, keys, indexes)
        exact_policies = read_f0_baseline_policies(name, enabled, policies)
        exact_triggers = read_f0_baseline_triggers(name, triggers)
        if name == "organizations":
            schema_acl = read_f0_baseline_schema_acl(raw_schema_acl, owner_oid)
            routines = read_f0_baseline_routines(raw_routines, schema_acl)
        if schema_acl is None or any(policy.role_oid != schema_acl.app_oid for policy in exact_policies):
            raise PlatformMigrationAdmissionError(_DRIFT)
        acl = read_f0_baseline_table_acl(name, table_acl, schema_acl, tuple(column.name for column in columns))
        tables.append(F0BaselineRelation(
            name, relation_oid, rowtype_oid, owner_oid, enabled, forced,
            columns, constraints, physical_indexes, exact_policies, exact_triggers, acl,
        ))
    tables.sort(key=_table_name)
    if tuple((t.name, t.rls_enabled, t.rls_forced) for t in tables) != tuple(
        (name, private, private) for name, private in _EXPECTED
    ):
        raise PlatformMigrationAdmissionError(_DRIFT)
    if routines is None or schema_acl is None:
        raise PlatformMigrationAdmissionError(_DRIFT)
    routine_oids = {routine.name: routine.oid for routine in routines if not routine.arguments}
    if any(routine_oids.get(trigger.routine_name) != trigger.routine_oid
           for table in tables for trigger in table.triggers):
        raise PlatformMigrationAdmissionError(_DRIFT)
    assert_migration_lock(connection, witness)
    return F0BaselineCatalog(tuple(tables), routines, schema_acl)


def _table_name(table: F0BaselineRelation) -> str:
    """返回已校验 table 的排序名，无异常。"""
    return table.name
