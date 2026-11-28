"""在隔离 PG16 验证原 Main 0008 的 F0 前驱目录及迁移内新增键。"""

from collections.abc import Callable, Iterator

import pytest
from sqlalchemy import Connection, create_engine

from tests.integration.investment.conftest import (
    PlatformCluster,
    _cleanup_cluster,
    _start_cluster,
    query_all,
    run_alembic_upgrade,
)

pytestmark = pytest.mark.integration

_PREDECESSOR = "0008_candidate_intake"
_PG_VERSION = "160014"
_APP = "dayu_platform_app"
_AUDIT = "dayu_platform_audit"
_PARENTS = (
    "agent_run_correlations", "job_attempts", "job_leases", "job_runs", "organizations",
)
_PARENTS_SQL = ", ".join(f"'{table}'" for table in _PARENTS)
_UPDATE_COLUMNS = {
    "agent_run_correlations": (
        "state", "observed_at", "last_observation_sha256", "updated_at", "version",
    ),
    "job_attempts": (
        "state", "lease_expires_at", "last_heartbeat_at", "finished_at",
        "safe_failure_code", "updated_at", "version",
    ),
    "job_leases": ("released_at", "release_reason", "updated_at", "version"),
    "job_runs": (
        "state", "available_at", "current_attempt_number", "next_event_sequence",
        "cancel_requested_at", "cancel_reason", "completed_at", "safe_failure_code",
        "updated_at", "version",
    ),
}

# 独立期望来自原 F0 §6.2、§15.3 与 Main 0001/0003/0005/0006 迁移。
_POLICY = "((NULLIF(current_setting('app.tenant_id'::text, true), ''::text))::uuid = {})"
_ORIGINAL_UNIQUE_KEYS = {
    ("organizations", "pk_organizations", "id", "p", True),
    ("organizations", "uq_organizations_slug", "slug", "u", True),
    ("job_runs", "pk_job_runs", "id", "p", True),
    ("job_runs", "uq_job_runs_tenant_id_id", "tenant_id,id", "u", True),
    (
        "job_runs", "uq_job_runs_tenant_definition_idempotency_key",
        "tenant_id,definition_id,idempotency_key", "u", True,
    ),
    ("job_attempts", "pk_job_attempts", "id", "p", True),
    ("job_attempts", "uq_job_attempts_tenant_id_id", "tenant_id,id", "u", True),
    (
        "job_attempts", "uq_job_attempts_tenant_job_run_attempt_number",
        "tenant_id,job_run_id,attempt_number", "u", True,
    ),
    ("job_attempts", "uq_job_attempts_tenant_job_run_fence", "tenant_id,job_run_id,fence", "u", True),
    ("job_attempts", "uq_job_attempts_tenant_job_run_id_v2", "tenant_id,job_run_id,id", "u", True),
    ("job_leases", "pk_job_leases", "id", "p", True),
    ("job_leases", "uq_job_leases_tenant_id_id", "tenant_id,id", "u", True),
    ("job_leases", "uq_job_leases_tenant_attempt_fence", "tenant_id,attempt_id,fence", "u", True),
    ("agent_run_correlations", "pk_agent_run_correlations", "id", "p", True),
    ("agent_run_correlations", "uq_agent_run_correlations_tenant_id_id", "tenant_id,id", "u", True),
    ("agent_run_correlations", "uq_agent_run_correlations_tenant_attempt", "tenant_id,attempt_id", "u", True),
    (
        "agent_run_correlations", "uq_agent_run_correlations_reserved_host_run_id",
        "reserved_host_run_id", "u", True,
    ),
}
_RESERVED_F0_RELATIONS = (
    "agent_run_outcome_commits",
    "quant_artifacts",
    "uq_job_attempt_exact_authority",
    "uq_job_lease_exact_authority",
    "uq_arc_full_authority",
    "uq_arc_tenant_send_authority",
    "uq_arc_one_active_invocation_authority_per_job",
    "uq_arc_exact_invocation_authority",
)
_RESERVED_F0_RELATIONS_SQL = ", ".join(f"'{name}'" for name in _RESERVED_F0_RELATIONS)
_ARC_PREDECESSOR_COLUMNS = (
    "id", "tenant_id", "job_run_id", "attempt_id", "idempotency_key", "reserved_host_run_id",
    "state", "observed_at", "last_observation_sha256", "created_at", "updated_at", "version",
)


@pytest.fixture(scope="module")
def platform_cluster() -> Iterator[PlatformCluster]:
    """为前驱验收创建独立集群，隔离原迁移创建的集群级角色。

    Args:
        无。

    Yields:
        固定镜像的独占 PostgreSQL 集群。

    Raises:
        PlatformIntegrationError: 集群启动或清理失败。
    """

    cluster = _start_cluster()
    try:
        yield cluster
    finally:
        _cleanup_cluster(cluster.container_name, cluster.network_name, cluster.owner_label)


def test_main_0008_f0_predecessor_catalog(
    platform_cluster: PlatformCluster,
    lifecycle_database: Callable[[], str],
) -> None:
    """验证独占 0008 的五张父表、角色策略和精确键边界。

    Args:
        platform_cluster: 固定镜像的临时 PostgreSQL 集群。
        lifecycle_database: 创建并清理随机数据库的工厂。

    Returns:
        无。

    Raises:
        AssertionError: 前驱 revision、目录、ACL、列或键与冻结定义不一致。
    """

    dsn = platform_cluster.dsn_for_database(lifecycle_database(), "postgres")
    run_alembic_upgrade(dsn)
    engine = create_engine(dsn, hide_parameters=True)
    try:
        with engine.connect() as conn, conn.begin():
            conn.exec_driver_sql("SET TRANSACTION READ ONLY")
            assert query_all(conn, "SHOW server_version_num") == [(_PG_VERSION,)]
            assert query_all(conn, "SELECT version_num FROM public.alembic_version") == [
                (_PREDECESSOR,),
            ]
            _assert_parent_security(conn)
            _assert_authority_keys(conn)
    finally:
        engine.dispose()


def _assert_parent_security(conn: Connection) -> None:
    """核对前驱表的 owner、FORCE RLS、角色及逐项授权。

    Args:
        conn: 已开启只读事务的临时数据库连接。

    Returns:
        无。

    Raises:
        AssertionError: 目录结果与冻结预期不一致。
    """

    assert query_all(conn, f"""
        SELECT c.relname::text, c.relrowsecurity, c.relforcerowsecurity,
               c.relowner = n.nspowner, pg_get_userbyid(c.relowner) = current_user
        FROM pg_class AS c JOIN pg_namespace AS n ON n.oid = c.relnamespace
        WHERE n.nspname = 'dayu_platform' AND c.relkind = 'r'
            AND c.relname IN ({_PARENTS_SQL})
        ORDER BY c.relname
    """) == [(table, True, True, True, True) for table in _PARENTS]
    assert query_all(conn, f"""
        SELECT tablename::text, policyname::text, permissive, roles::text, cmd,
               qual, with_check
        FROM pg_policies
        WHERE schemaname = 'dayu_platform' AND tablename IN ({_PARENTS_SQL})
        ORDER BY tablename, policyname
    """) == [
        (table, "tenant_isolation", "PERMISSIVE", f"{{{_APP}}}", "ALL", expression, expression)
        for table in _PARENTS
        for expression in [_POLICY.format("id" if table == "organizations" else "tenant_id")]
    ]
    assert query_all(conn, """
        SELECT rolname::text, rolcanlogin, rolinherit, rolsuper, rolcreatedb,
               rolcreaterole, rolreplication, rolbypassrls
        FROM pg_roles
        WHERE rolname IN ('dayu_platform_app', 'dayu_platform_audit',
                          'dayu_platform_function_owner', 'dayu_platform_system_executor')
        ORDER BY rolname
    """) == [
        (_APP, False, True, False, False, False, False, False),
        (_AUDIT, False, True, False, False, False, False, True),
    ]
    table_acl = query_all(conn, f"""
        SELECT c.relname::text, coalesce(r.rolname::text, 'PUBLIC'),
               acl.privilege_type, acl.is_grantable, acl.grantor = c.relowner
        FROM pg_class AS c JOIN pg_namespace AS n ON n.oid = c.relnamespace
        CROSS JOIN LATERAL aclexplode(c.relacl) AS acl
        LEFT JOIN pg_roles AS r ON r.oid = acl.grantee
        WHERE n.nspname = 'dayu_platform' AND c.relname IN ({_PARENTS_SQL})
            AND acl.grantee <> c.relowner
    """)
    assert set(table_acl) == {
        (table, grantee, privilege, False, True)
        for table in _PARENTS
        for grantee, privilege in ((_APP, "INSERT"), (_APP, "SELECT"), (_AUDIT, "SELECT"))
    } | {("organizations", _APP, "UPDATE", False, True)}
    column_acl = query_all(conn, f"""
        SELECT c.relname::text, a.attname::text, coalesce(r.rolname::text, 'PUBLIC'),
               acl.privilege_type, acl.is_grantable, acl.grantor = c.relowner
        FROM pg_class AS c JOIN pg_namespace AS n ON n.oid = c.relnamespace
        JOIN pg_attribute AS a ON a.attrelid = c.oid
        CROSS JOIN LATERAL aclexplode(a.attacl) AS acl
        LEFT JOIN pg_roles AS r ON r.oid = acl.grantee
        WHERE n.nspname = 'dayu_platform' AND c.relname IN ({_PARENTS_SQL})
            AND a.attnum > 0 AND NOT a.attisdropped
    """)
    assert set(column_acl) == {
        (table, column, _APP, "UPDATE", False, True)
        for table, columns in _UPDATE_COLUMNS.items()
        for column in columns
    }


def _assert_authority_keys(conn: Connection) -> None:
    """核对原父表键及后续迁移保留的键和表名。

    Args:
        conn: 已开启只读事务的临时数据库连接。

    Returns:
        无。

    Raises:
        AssertionError: 目录结果与冻结预期不一致。
    """

    assert query_all(conn, """
        SELECT a.attname::text FROM pg_attribute AS a
        WHERE a.attrelid = 'dayu_platform.agent_run_correlations'::regclass
            AND a.attnum > 0 AND NOT a.attisdropped
        ORDER BY a.attnum
    """) == [(name,) for name in _ARC_PREDECESSOR_COLUMNS]
    authority_columns = query_all(conn, """
        SELECT t.relname::text, a.attname::text, format_type(a.atttypid, a.atttypmod),
               a.atttypmod, a.attnotnull
        FROM pg_attribute AS a JOIN pg_class AS t ON t.oid = a.attrelid
        WHERE a.attnum > 0 AND NOT a.attisdropped AND
            ((t.oid = 'dayu_platform.agent_run_correlations'::regclass AND
              a.attname = 'reserved_host_run_id') OR
             (t.oid = 'dayu_platform.job_attempts'::regclass AND
              a.attname IN ('tenant_id', 'job_run_id', 'id', 'fence', 'lease_token_sha256')) OR
             (t.oid = 'dayu_platform.job_leases'::regclass AND
              a.attname IN ('tenant_id', 'job_run_id', 'attempt_id', 'fence', 'token_sha256')))
    """)
    assert set(authority_columns) == {
        ("agent_run_correlations", "reserved_host_run_id", "text", -1, True),
        ("job_attempts", "lease_token_sha256", "character(64)", 68, True),
        ("job_leases", "token_sha256", "character(64)", 68, True),
        *((table, column, "uuid", -1, True)
          for table, key in (("job_attempts", "id"), ("job_leases", "attempt_id"))
          for column in ("tenant_id", "job_run_id", key)),
        *((table, "fence", "bigint", -1, True) for table in ("job_attempts", "job_leases")),
    }
    indexes = query_all(conn, f"""
        SELECT t.relname::text, i.relname::text,
               string_agg(coalesce(a.attname::text, '<expression>'), ',' ORDER BY k.ordinality),
               c.contype::text,
               coalesce(c.convalidated AND NOT c.condeferrable
                   AND c.conname = i.relname
                   AND c.conkey = array_agg(k.attnum ORDER BY k.ordinality), false)
                   AND x.indisvalid AND x.indisready AND x.indislive
                   AND x.indpred IS NULL AND x.indexprs IS NULL
                   AND NOT x.indnullsnotdistinct
        FROM pg_index AS x JOIN pg_class AS t ON t.oid = x.indrelid
        JOIN pg_class AS i ON i.oid = x.indexrelid
        JOIN pg_namespace AS n ON n.oid = t.relnamespace
        LEFT JOIN pg_constraint AS c ON c.conrelid = t.oid AND c.conindid = i.oid
            AND c.contype IN ('p', 'u')
        CROSS JOIN LATERAL unnest(x.indkey) WITH ORDINALITY AS k(attnum, ordinality)
        LEFT JOIN pg_attribute AS a ON a.attrelid = t.oid AND a.attnum = k.attnum
        WHERE n.nspname = 'dayu_platform' AND t.relname IN ({_PARENTS_SQL})
            AND x.indisunique AND k.ordinality <= x.indnkeyatts
        GROUP BY t.relname, i.relname, c.oid, x.indisvalid, x.indisready, x.indislive,
                 x.indpred IS NULL, x.indexprs IS NULL, x.indnullsnotdistinct
    """)
    assert len(indexes) == len(_ORIGINAL_UNIQUE_KEYS)
    assert set(indexes) == _ORIGINAL_UNIQUE_KEYS
    assert query_all(conn, f"""
        SELECT c.relname::text
        FROM pg_class AS c JOIN pg_namespace AS n ON n.oid = c.relnamespace
        WHERE n.nspname = 'dayu_platform' AND c.relname IN ({_RESERVED_F0_RELATIONS_SQL})
    """) == []
