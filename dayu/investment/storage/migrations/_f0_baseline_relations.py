"""核对原 Main 0008 的平台关系集合并绑定实库 OID。"""

from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.engine import Connection

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_DRIFT = "MIGRATION_DAG_ORACLE_MISMATCH"
_PREDECESSOR = "0008_candidate_intake"
_UINT32_MAX = 2**32 - 1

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

_RELATIONS = text("""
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
       END AS admissible
FROM pg_catalog.pg_namespace AS n
JOIN pg_catalog.pg_class AS c ON c.relnamespace = n.oid
JOIN pg_catalog.pg_roles AS bootstrap ON bootstrap.rolname = current_user
LEFT JOIN pg_catalog.pg_type AS t ON t.oid = c.reltype
LEFT JOIN pg_catalog.pg_index AS i ON i.indexrelid = c.oid
LEFT JOIN pg_catalog.pg_class AS index_parent ON index_parent.oid = i.indrelid
WHERE n.nspname = 'dayu_platform'
ORDER BY c.relname COLLATE pg_catalog."C"
""")


@dataclass(frozen=True, slots=True)
class F0BaselineRelation:
    """本库已核关系、行类型及所有者身份。"""

    name: str
    relation_oid: int
    rowtype_oid: int
    owner_oid: int
    rls_enabled: bool
    rls_forced: bool


def read_f0_baseline_relations(
    connection: Connection, witness: MigrationLockWitness,
) -> tuple[F0BaselineRelation, ...]:
    """核对原 0008 平台表集合，返回按名称排序的实际关系身份。

    Args:
        connection: 已取得原迁移全局锁的 bootstrap 根事务连接。
        witness: 同一物理连接和顶层事务的实际锁见证。

    Returns:
        34 张表及其行类型的实际 OID。索引、列、约束及 ACL 另行核对。

    Raises:
        PlatformMigrationAdmissionError: 事务、版本或平台关系目录不符。
        DBAPIError: PostgreSQL 读取失败，调用方负责迁移事务终态。
    """

    assert_migration_lock(connection, witness)
    if connection.exec_driver_sql(_ADMISSION).scalar_one_or_none() is not True:
        raise PlatformMigrationAdmissionError(_DRIFT)

    tables: list[F0BaselineRelation] = []
    # 版本行与关系集合必须来自同一个 READ COMMITTED 语句快照。
    for name, kind, relation_oid, rowtype_oid, owner_oid, enabled, forced, exact_head, admissible in connection.execute(
        _RELATIONS, {"head": _PREDECESSOR},
    ):
        if exact_head is not True or admissible is not True:
            raise PlatformMigrationAdmissionError(_DRIFT)
        if kind == "i":
            continue
        if (
            type(name) is not str or kind != "r" or type(enabled) is not bool or type(forced) is not bool
            or not all(type(oid) is int and 0 < oid <= _UINT32_MAX for oid in (relation_oid, rowtype_oid, owner_oid))
        ):
            raise PlatformMigrationAdmissionError(_DRIFT)
        tables.append(F0BaselineRelation(name, relation_oid, rowtype_oid, owner_oid, enabled, forced))
    if tuple((t.name, t.rls_enabled, t.rls_forced) for t in tables) != tuple(
        (name, private, private) for name, private in _EXPECTED
    ):
        raise PlatformMigrationAdmissionError(_DRIFT)
    assert_migration_lock(connection, witness)
    return tuple(tables)
