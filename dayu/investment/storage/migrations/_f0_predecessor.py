"""F0 待接入的行谱系检查，供原迁移根事务调用。"""

from sqlalchemy.engine import Connection

from dayu.investment.storage.db import PlatformMigrationAdmissionError

_LINEAGE_INVALID = "AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID"
_LOCKS_MISSING = "F0 requires all predecessor locks in the migration transaction"
_ACTIVE_AMBIGUOUS = "AGENT_CORRELATION_ACTIVE_AUTHORITY_AMBIGUOUS"

_LOCK_PARENTS = """
LOCK TABLE dayu_platform.job_runs, dayu_platform.job_attempts,
           dayu_platform.job_leases, dayu_platform.agent_run_correlations
IN SHARE ROW EXCLUSIVE MODE
"""

# 终态取自冻结 0003 的状态约束和原 PostgresJobStore 的终态集合。
_LINEAGE_DIAGNOSTIC = f"""
WITH correlations AS (
    SELECT c.tenant_id, c.job_run_id, c.attempt_id,
           c.state IN ('reserved', 'host_created', 'host_running') AS active,
           c.state IN ('host_succeeded', 'host_failed', 'host_cancelled', 'host_unsettled')
               AS terminal
    FROM dayu_platform.agent_run_correlations AS c
),
lineage AS (
    SELECT c.tenant_id, c.job_run_id, c.active, c.terminal,
           j.matches AS jobs, a.matches AS attempts,
           l.matches AS leases, l.unreleased
    FROM correlations AS c
    CROSS JOIN LATERAL (
        SELECT count(*) AS matches
        FROM dayu_platform.job_runs AS j
        WHERE j.tenant_id = c.tenant_id AND j.id = c.job_run_id
    ) AS j
    CROSS JOIN LATERAL (
        SELECT count(*) AS matches
        FROM dayu_platform.job_attempts AS a
        WHERE a.tenant_id = c.tenant_id AND a.job_run_id = c.job_run_id AND a.id = c.attempt_id
    ) AS a
    CROSS JOIN LATERAL (
        SELECT count(*) AS matches,
               count(*) FILTER (WHERE l.released_at IS NULL) AS unreleased
        FROM dayu_platform.job_attempts AS a
        JOIN dayu_platform.job_leases AS l
          ON l.tenant_id = a.tenant_id AND l.job_run_id = a.job_run_id
         AND l.attempt_id = a.id AND l.fence = a.fence
         AND l.token_sha256 = a.lease_token_sha256
        WHERE a.tenant_id = c.tenant_id AND a.job_run_id = c.job_run_id AND a.id = c.attempt_id
    ) AS l
)
SELECT CASE
    WHEN (
        SELECT count(DISTINCT relation)
        FROM pg_catalog.pg_locks
        WHERE pid = pg_backend_pid() AND granted AND mode = 'ShareRowExclusiveLock'
          AND locktype = 'relation'
          AND relation IN ('dayu_platform.job_runs'::regclass,
                           'dayu_platform.job_attempts'::regclass,
                           'dayu_platform.job_leases'::regclass,
                           'dayu_platform.agent_run_correlations'::regclass)
    ) <> 4 THEN '{_LOCKS_MISSING}'
    WHEN EXISTS (
        SELECT 1 FROM lineage
        WHERE jobs <> 1 OR attempts <> 1 OR leases <> 1
           OR (active OR terminal) IS NOT TRUE
           OR (active AND unreleased <> 1)
    ) THEN '{_LINEAGE_INVALID}'
    WHEN EXISTS (
        SELECT 1 FROM lineage WHERE active
        GROUP BY tenant_id, job_run_id HAVING count(*) > 1
    ) THEN '{_ACTIVE_AMBIGUOUS}'
    ELSE NULL
END
"""

_TRANSACTION_ADMISSION = """
SELECT r.rolsuper
   AND current_setting('transaction_isolation') = 'read committed'
   AND current_setting('transaction_read_only') = 'off'
FROM pg_catalog.pg_roles AS r
WHERE r.rolname = current_user
"""


def assert_f0_predecessor_lineage(connection: Connection) -> None:
    """按固定顺序锁四张父表，并核对同一事务内的全部旧 correlation。

    Args:
        connection: 已通过平台准入且处于可写 READ COMMITTED 根事务的迁移连接。

    Returns:
        无。表锁由调用方事务持有。回填前可在同一事务再次调用。

    Raises:
        PlatformMigrationAdmissionError: 事务、迁移角色或前驱谱系不符合要求。
        DBAPIError: 锁获取、连接或数据库查询失败时向外传播。
    """

    if not connection.in_transaction() or connection.in_nested_transaction():
        raise PlatformMigrationAdmissionError("F0 requires an outer migration transaction")
    if connection.exec_driver_sql(_TRANSACTION_ADMISSION).scalar_one() is not True:
        raise PlatformMigrationAdmissionError(
            "F0 requires a read-write READ COMMITTED migration superuser transaction"
        )

    # 取得全部锁之后才发查询，使等待结束后的查询读取 READ COMMITTED 新快照。
    connection.exec_driver_sql(_LOCK_PARENTS)
    diagnostic = connection.exec_driver_sql(_LINEAGE_DIAGNOSTIC).scalar_one()
    if diagnostic in (_LOCKS_MISSING, _LINEAGE_INVALID, _ACTIVE_AMBIGUOUS):
        raise PlatformMigrationAdmissionError(str(diagnostic))
    if diagnostic is not None:
        raise PlatformMigrationAdmissionError("F0 returned an unknown lineage diagnostic")
