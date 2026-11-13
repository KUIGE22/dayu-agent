"""F0 迁移的旧 correlation 授权字段回填和精确回读。"""

from sqlalchemy.engine import Connection

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_predecessor import assert_f0_predecessor_lineage

_UPGRADE_CONFLICT = "AGENT_CORRELATION_AUTHORITY_UPGRADE_CONFLICT"

# 已采纳的 slot v1 八键顺序。所有可变字符串均由已验证的类型转换为小写 hex。
_SLOT_CANONICAL_UTF8 = """
pg_catalog.convert_to(
    '{"correlation_id":"' || pg_catalog.replace(c.id::text, '-', '') ||
    '","job_run_id":"' || pg_catalog.replace(c.job_run_id::text, '-', '') ||
    '","original_invocation_attempt_fence":' || a.fence::text ||
    ',"original_invocation_attempt_id":"' || pg_catalog.replace(a.id::text, '-', '') ||
    '","original_invocation_attempt_token_sha256":"' || a.lease_token_sha256::text ||
    '","reserved_host_run_id_utf8_hex":"' ||
        pg_catalog.encode(pg_catalog.convert_to(c.reserved_host_run_id, 'UTF8'), 'hex') ||
    '","schema_version":' || '1,"tenant_id":"' || pg_catalog.replace(c.tenant_id::text, '-', '') || '"}',
    'UTF8')
"""
_SLOT_PREIMAGE = """
pg_catalog.convert_to('dayu.agent.invocation-authority-slot/v1', 'UTF8') ||
    pg_catalog.decode('00', 'hex') || canonical_utf8
"""
_SLOT_FINGERPRINT = "pg_catalog.encode(pg_catalog.sha256(preimage), 'hex')"

_LEGACY_FIELDS = (
    "id", "tenant_id", "job_run_id", "attempt_id", "idempotency_key", "reserved_host_run_id",
    "state", "observed_at", "last_observation_sha256", "created_at", "updated_at", "version",
)
_LEGACY_ROW = "ROW(" + ", ".join(f"c.{field}" for field in _LEGACY_FIELDS) + ")"

# 字面前驱的七种状态已由持锁谱系检查封闭。历史行仍保留原尝试。
_EXPECTED_AUTHORITY = f"""
WITH projected AS MATERIALIZED (
    SELECT c.id, c.tenant_id, {_LEGACY_ROW} AS legacy,
           a.id AS attempt_id, a.fence, a.lease_token_sha256 AS token_sha256,
           c.state IN ('reserved', 'host_created', 'host_running') AS active,
           CASE WHEN c.state IN ('reserved', 'host_created', 'host_running')
                THEN {_SLOT_CANONICAL_UTF8} END AS canonical_utf8
    FROM dayu_platform.agent_run_correlations AS c
    JOIN dayu_platform.job_attempts AS a
      ON a.tenant_id = c.tenant_id AND a.job_run_id = c.job_run_id AND a.id = c.attempt_id
), framed AS (
    SELECT id, tenant_id, legacy, attempt_id, fence, token_sha256, active,
           CASE WHEN active THEN 'UNISSUED' ELSE 'LEGACY_READBACK_ONLY' END AS authority_state,
           {_SLOT_PREIMAGE} AS preimage
    FROM projected
), expected AS (
    SELECT id, tenant_id, legacy, attempt_id, fence, token_sha256, active, authority_state,
           {_SLOT_FINGERPRINT} AS fingerprint
    FROM framed
)
"""

_ISSUED_FIELDS_PRESENT = """
    send_authority_id IS NOT NULL OR send_authority_fence IS NOT NULL
 OR send_authority_issued_at IS NOT NULL OR send_authority_expires_at IS NOT NULL
 OR send_authority_request_fingerprint IS NOT NULL OR send_authority_fingerprint IS NOT NULL
 OR sink_key_sha256 IS NOT NULL
"""

_READBACK_INPUT_ADMISSION = f"""
SELECT pg_catalog.current_setting('server_encoding') = 'UTF8'
   AND NOT EXISTS (
       SELECT 1 FROM dayu_platform.agent_run_correlations
       WHERE original_invocation_attempt_id IS NOT NULL
          OR original_invocation_attempt_fence IS NOT NULL
          OR original_invocation_attempt_token_sha256 IS NOT NULL
          OR send_authority_state IS NOT NULL OR start_dispatch_version IS NOT NULL
          OR invocation_authority_slot_active IS DISTINCT FROM false
          OR invocation_authority_slot_fingerprint IS NOT NULL
          OR {_ISSUED_FIELDS_PRESENT}
   )
   AND NOT EXISTS (
       SELECT 1
       FROM dayu_platform.agent_run_correlations AS c
       JOIN dayu_platform.job_attempts AS a
         ON a.tenant_id = c.tenant_id AND a.job_run_id = c.job_run_id AND a.id = c.attempt_id
       WHERE (a.fence > 0 AND
              a.lease_token_sha256::text COLLATE pg_catalog."C" ~ '^[0-9a-f]{{64}}$')
             IS NOT TRUE
   )
"""

_BACKFILL = _EXPECTED_AUTHORITY + f"""
, written AS (
UPDATE dayu_platform.agent_run_correlations AS c
SET original_invocation_attempt_id = e.attempt_id,
    original_invocation_attempt_fence = e.fence,
    original_invocation_attempt_token_sha256 = e.token_sha256,
    send_authority_state = e.authority_state,
    start_dispatch_version = 0,
    invocation_authority_slot_active = e.active,
    invocation_authority_slot_fingerprint = e.fingerprint
FROM expected AS e
WHERE c.id = e.id AND c.tenant_id = e.tenant_id
RETURNING c.id, c.tenant_id, {_LEGACY_ROW} AS legacy
)
SELECT (SELECT count(*) FROM expected) AS predecessor_count,
       NOT EXISTS (
           SELECT 1 FROM expected AS e
           FULL JOIN written AS w ON w.id = e.id AND w.tenant_id = e.tenant_id
           WHERE e.id IS NULL OR w.id IS NULL OR e.legacy IS DISTINCT FROM w.legacy
       ) AS legacy_preserved
"""

_READBACK = _EXPECTED_AUTHORITY + f"""
SELECT (SELECT count(*) FROM dayu_platform.agent_run_correlations), NOT EXISTS (
    SELECT 1
    FROM dayu_platform.agent_run_correlations AS c
    LEFT JOIN expected AS e ON c.id = e.id AND c.tenant_id = e.tenant_id
    WHERE e.id IS NULL
       OR (c.original_invocation_attempt_id, c.original_invocation_attempt_fence,
           c.original_invocation_attempt_token_sha256, c.send_authority_state,
           c.start_dispatch_version, c.invocation_authority_slot_active,
           c.invocation_authority_slot_fingerprint)
          IS DISTINCT FROM
          (e.attempt_id, e.fence, e.token_sha256, e.authority_state, 0::bigint,
           e.active, e.fingerprint::character(64))
       OR (e.active AND e.fingerprint IS NULL)
       OR {_ISSUED_FIELDS_PRESENT}
)
"""


def backfill_f0_predecessor_authority(connection: Connection) -> None:
    """回填已锁旧 correlation 的原尝试和活动槽，并验证全部投影。

    Args:
        connection: 已验证目录、仅增列且保留原触发器的迁移根事务。

    Returns:
        无。调用方在回读通过后继续施加原合同的非空约束。

    Raises:
        PlatformMigrationAdmissionError: 谱系、空白初态、编码或写后回读失败。
        DBAPIError: PostgreSQL 操作失败。调用方必须传播异常以回滚根事务。
    """

    assert_f0_predecessor_lineage(connection)
    if connection.exec_driver_sql(_READBACK_INPUT_ADMISSION).scalar_one() is not True:
        raise PlatformMigrationAdmissionError(_UPGRADE_CONFLICT)

    before_count, legacy_preserved = connection.exec_driver_sql(_BACKFILL).one()
    after_count, authority_matches = connection.exec_driver_sql(_READBACK).one()
    if legacy_preserved is not True or before_count != after_count or authority_matches is not True:
        raise PlatformMigrationAdmissionError(_UPGRADE_CONFLICT)
