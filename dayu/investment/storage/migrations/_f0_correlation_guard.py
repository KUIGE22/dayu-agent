"""F0 U4 的 ARC 行内不可变性守卫。"""

from sqlalchemy.engine import Connection

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_correlation_schema import (
    _GUARDED_LEGACY_COLUMNS,
    _LEGACY_GUARD_BODY,
    _read_correlation_guard_identity,
)
from dayu.investment.storage.migrations._migration_lock import MigrationLockWitness, assert_migration_lock

_CONFLICT = "AGENT_CORRELATION_AUTHORITY_UPGRADE_CONFLICT"
_ORIGINAL_AUTHORITY = (
    "original_invocation_attempt_id", "original_invocation_attempt_fence",
    "original_invocation_attempt_token_sha256", "invocation_authority_slot_active",
    "invocation_authority_slot_fingerprint",
)
_ISSUED = (
    "send_authority_id", "send_authority_fence", "send_authority_issued_at", "send_authority_expires_at",
    "send_authority_request_fingerprint", "send_authority_fingerprint", "sink_key_sha256",
)
_TEXT_COLUMNS = {
    "idempotency_key", "reserved_host_run_id", "original_invocation_attempt_token_sha256",
    "invocation_authority_slot_fingerprint", "send_authority_request_fingerprint",
    "send_authority_fingerprint", "sink_key_sha256",
}


def _changed(columns: tuple[str, ...]) -> str:
    """将冻结 columns 生成逐字段差异谓词，文本按 C 排序规则比较。"""
    predicates: list[str] = []
    for column in columns:
        collation = ' COLLATE pg_catalog."C"' if column in _TEXT_COLUMNS else ""
        predicates.append(f"OLD.{column}{collation} IS DISTINCT FROM NEW.{column}{collation}")
    return "\n       OR ".join(predicates)


_OLD_UNISSUED = "\n           AND ".join(f"OLD.{column} IS NULL" for column in _ISSUED)
_NEW_ISSUED = "\n           AND ".join(f"NEW.{column} IS NOT NULL" for column in _ISSUED)

# D §6.2、P10A immutableIssuance 和 C1 的行内合同。跨表授权仍由签发 owner 核验。
_BODY = f"""
BEGIN
    IF {_changed(_GUARDED_LEGACY_COLUMNS)} THEN
        RAISE EXCEPTION 'immutable column update rejected on agent_run_correlations';
    END IF;
    IF {_changed(_ORIGINAL_AUTHORITY)}
       OR OLD.start_dispatch_version IS DISTINCT FROM 0
       OR NEW.start_dispatch_version IS DISTINCT FROM 0 THEN
        RAISE EXCEPTION 'immutable invocation lineage update rejected on agent_run_correlations';
    END IF;
    IF (
           OLD.send_authority_state COLLATE pg_catalog."C" = 'UNISSUED'
           AND OLD.invocation_authority_slot_active IS TRUE
           AND OLD.invocation_authority_slot_fingerprint IS NOT NULL
           AND {_OLD_UNISSUED}
           AND NEW.send_authority_state COLLATE pg_catalog."C" = 'ISSUED'
           AND NEW.send_authority_fence = 1
           AND {_NEW_ISSUED}
       ) IS TRUE THEN
        RETURN NEW;
    END IF;
    IF {_changed(_ISSUED)}
       OR (
           OLD.send_authority_state COLLATE pg_catalog."C" IS DISTINCT FROM
               NEW.send_authority_state COLLATE pg_catalog."C"
           AND (
               (OLD.send_authority_state COLLATE pg_catalog."C", NEW.send_authority_state COLLATE pg_catalog."C") IN (
                   ('UNISSUED', 'NO_SEND_CLOSED_UNISSUED'),
                   ('ISSUED', 'CONSUMED'),
                   ('ISSUED', 'REVOKED'),
                   ('ISSUED', 'NO_SEND_CLOSED'),
                   ('REVOKED', 'NO_SEND_CLOSED')
               )
           ) IS NOT TRUE
       ) THEN
        RAISE EXCEPTION 'immutable send authority update rejected on agent_run_correlations';
    END IF;
    RETURN NEW;
END;
"""
_REPLACE = f"""
CREATE OR REPLACE FUNCTION dayu_platform.guard_agent_run_correlations_immutable_columns()
RETURNS pg_catalog.trigger AS $guard${_BODY}$guard$ LANGUAGE plpgsql
"""

# 阶段检查只确认锁和 U4 所在位置。完整目录准入由调用方负责。
_ADMISSION = """
SELECT pg_catalog.current_setting('server_version_num') = '160014'
   AND pg_catalog.current_setting('transaction_isolation') = 'read committed'
   AND pg_catalog.current_setting('transaction_read_only') = 'off'
   AND pg_catalog.current_setting('session_replication_role') = 'origin'
   AND current_user = session_user
   AND (SELECT r.rolsuper FROM pg_catalog.pg_roles AS r WHERE r.rolname = current_user)
   AND (SELECT count(DISTINCT l.relation) = 4 FROM pg_catalog.pg_locks AS l
        WHERE l.pid = pg_catalog.pg_backend_pid() AND l.locktype = 'relation'
          AND l.granted AND l.mode = 'ShareRowExclusiveLock'
          AND l.relation IN ('dayu_platform.job_runs'::regclass, 'dayu_platform.job_attempts'::regclass,
                             'dayu_platform.job_leases'::regclass, 'dayu_platform.agent_run_correlations'::regclass))
   AND (SELECT count(*) = 26 FROM pg_catalog.pg_attribute AS a
        WHERE a.attrelid = 'dayu_platform.agent_run_correlations'::regclass
          AND a.attnum > 0 AND NOT a.attisdropped)
   AND (SELECT count(*) = 6 AND bool_and(k.convalidated) FROM pg_catalog.pg_constraint AS k
        WHERE k.conrelid = 'dayu_platform.agent_run_correlations'::regclass
          AND k.conname IN ('fk_arc_original_exact_attempt', 'fk_arc_original_exact_lease',
                            'ck_arc_issued_all_or_none', 'ck_arc_start_permanent_zero',
                            'ck_arc_slot_pair', 'ck_arc_legacy_inactive'))
"""
_PREDECESSOR = "0008_candidate_intake"
_READ_HEAD = "SELECT version_num FROM ONLY public.alembic_version LIMIT 2"


def install_f0_correlation_guard(connection: Connection, lock: MigrationLockWitness) -> None:
    """在已核 U4 物理目录后就地替换原 ARC 守卫。

    Args:
        connection: 完成原 U1、回填和 U4 物理校验的根事务连接。
        lock: 同一物理连接的全局迁移锁见证。

    Returns:
        无。保留原表、函数、触发器 OID 和函数权限。

    Raises:
        PlatformMigrationAdmissionError: 迁移锁、阶段或守卫身份不符。
        DBAPIError: PostgreSQL 失败，调用方须传播异常并回滚。
    """
    assert_migration_lock(connection, lock)
    if (
        connection.exec_driver_sql(_ADMISSION).scalar_one() is not True
        or tuple(connection.exec_driver_sql(_READ_HEAD).scalars()) != (_PREDECESSOR,)
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    original = _read_correlation_guard_identity(connection, _LEGACY_GUARD_BODY)
    connection.exec_driver_sql(_REPLACE)
    if _read_correlation_guard_identity(connection, _BODY) != original:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    assert_migration_lock(connection, lock)
