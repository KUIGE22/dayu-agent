"""F0 的 correlation 物理子步骤，由候选 Alembic 根事务调用。"""

from sqlalchemy import text
from sqlalchemy.engine import Connection

from dayu.investment.storage.db import PlatformMigrationAdmissionError
from dayu.investment.storage.migrations._f0_backfill import backfill_f0_predecessor_authority
from dayu.investment.storage.migrations._f0_predecessor import assert_f0_predecessor_lineage

_CONFLICT = "AGENT_CORRELATION_AUTHORITY_UPGRADE_CONFLICT"

# 复用已审 PG16 夹具 03-full26-synthetic-alter.sql 的物理字面定义。
# SHA-256 63e3d0abb9d5a173a903917941cd19ca0068064a39bd0abf4f942e042595b1ee。
# 原空表夹具的 ADD/NOT NULL 被拆开，在两者之间执行真实回填与精确回读。
_PARENT_KEYS = """
ALTER TABLE dayu_platform.job_attempts ADD CONSTRAINT uq_job_attempt_exact_authority UNIQUE (tenant_id,job_run_id,id,fence,lease_token_sha256);
ALTER TABLE dayu_platform.job_leases ADD CONSTRAINT uq_job_lease_exact_authority UNIQUE (tenant_id,job_run_id,attempt_id,fence,token_sha256);
"""

_ADD_AUTHORITY_COLUMNS = """
ALTER TABLE dayu_platform.agent_run_correlations ADD COLUMN original_invocation_attempt_id uuid;
ALTER TABLE dayu_platform.agent_run_correlations ADD COLUMN original_invocation_attempt_fence bigint;
ALTER TABLE dayu_platform.agent_run_correlations ADD COLUMN original_invocation_attempt_token_sha256 character(64);
ALTER TABLE dayu_platform.agent_run_correlations ADD COLUMN send_authority_id uuid;
ALTER TABLE dayu_platform.agent_run_correlations ADD COLUMN send_authority_fence bigint;
ALTER TABLE dayu_platform.agent_run_correlations ADD COLUMN send_authority_issued_at timestamptz;
ALTER TABLE dayu_platform.agent_run_correlations ADD COLUMN send_authority_expires_at timestamptz;
ALTER TABLE dayu_platform.agent_run_correlations ADD COLUMN send_authority_request_fingerprint character(64);
ALTER TABLE dayu_platform.agent_run_correlations ADD COLUMN send_authority_state text;
ALTER TABLE dayu_platform.agent_run_correlations ADD COLUMN send_authority_fingerprint character(64);
ALTER TABLE dayu_platform.agent_run_correlations ADD COLUMN sink_key_sha256 character(64);
ALTER TABLE dayu_platform.agent_run_correlations ADD COLUMN start_dispatch_version bigint;
ALTER TABLE dayu_platform.agent_run_correlations ADD COLUMN invocation_authority_slot_active boolean NOT NULL DEFAULT false;
ALTER TABLE dayu_platform.agent_run_correlations ADD COLUMN invocation_authority_slot_fingerprint character(64);
"""

_REQUIRE_BACKFILLED_FIELDS = """
ALTER TABLE dayu_platform.agent_run_correlations ALTER COLUMN original_invocation_attempt_id SET NOT NULL;
ALTER TABLE dayu_platform.agent_run_correlations ALTER COLUMN original_invocation_attempt_fence SET NOT NULL;
ALTER TABLE dayu_platform.agent_run_correlations ALTER COLUMN original_invocation_attempt_token_sha256 SET NOT NULL;
ALTER TABLE dayu_platform.agent_run_correlations ALTER COLUMN send_authority_state SET NOT NULL;
ALTER TABLE dayu_platform.agent_run_correlations ALTER COLUMN start_dispatch_version SET NOT NULL;
"""

_ARC_CONSTRAINTS = """
ALTER TABLE dayu_platform.agent_run_correlations ADD CONSTRAINT uq_arc_full_authority UNIQUE (tenant_id,job_run_id,id,reserved_host_run_id,original_invocation_attempt_id,original_invocation_attempt_fence,original_invocation_attempt_token_sha256);
ALTER TABLE dayu_platform.agent_run_correlations ADD CONSTRAINT uq_arc_tenant_send_authority UNIQUE NULLS DISTINCT (tenant_id,send_authority_id);
ALTER TABLE dayu_platform.agent_run_correlations ADD CONSTRAINT uq_arc_exact_invocation_authority UNIQUE (tenant_id,job_run_id,id,reserved_host_run_id,original_invocation_attempt_id,original_invocation_attempt_fence,original_invocation_attempt_token_sha256,send_authority_id,send_authority_fence,send_authority_issued_at,send_authority_expires_at,send_authority_request_fingerprint,send_authority_fingerprint,sink_key_sha256,start_dispatch_version);
ALTER TABLE dayu_platform.agent_run_correlations ADD CONSTRAINT fk_arc_original_exact_attempt FOREIGN KEY (tenant_id,job_run_id,original_invocation_attempt_id,original_invocation_attempt_fence,original_invocation_attempt_token_sha256) REFERENCES dayu_platform.job_attempts (tenant_id,job_run_id,id,fence,lease_token_sha256) MATCH FULL ON DELETE RESTRICT ON UPDATE NO ACTION NOT DEFERRABLE;
ALTER TABLE dayu_platform.agent_run_correlations ADD CONSTRAINT fk_arc_original_exact_lease FOREIGN KEY (tenant_id,job_run_id,original_invocation_attempt_id,original_invocation_attempt_fence,original_invocation_attempt_token_sha256) REFERENCES dayu_platform.job_leases (tenant_id,job_run_id,attempt_id,fence,token_sha256) MATCH FULL ON DELETE RESTRICT ON UPDATE NO ACTION NOT DEFERRABLE;
ALTER TABLE dayu_platform.agent_run_correlations ADD CONSTRAINT ck_arc_original_matches_old_attempt CHECK (attempt_id=original_invocation_attempt_id);
ALTER TABLE dayu_platform.agent_run_correlations ADD CONSTRAINT ck_arc_original_fence_positive CHECK (original_invocation_attempt_fence>0);
ALTER TABLE dayu_platform.agent_run_correlations ADD CONSTRAINT ck_arc_original_token_hex64 CHECK (original_invocation_attempt_token_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$');
ALTER TABLE dayu_platform.agent_run_correlations ADD CONSTRAINT ck_arc_authority_state_closed CHECK (send_authority_state COLLATE pg_catalog."C" IN ('UNISSUED','ISSUED','CONSUMED','NO_SEND_CLOSED_UNISSUED','NO_SEND_CLOSED','READBACK_ONLY','REVOKED','LEGACY_READBACK_ONLY'));
ALTER TABLE dayu_platform.agent_run_correlations ADD CONSTRAINT ck_arc_issued_all_or_none CHECK ((send_authority_state COLLATE pg_catalog."C" IN ('UNISSUED','NO_SEND_CLOSED_UNISSUED','LEGACY_READBACK_ONLY') AND send_authority_id IS NULL AND send_authority_fence IS NULL AND send_authority_issued_at IS NULL AND send_authority_expires_at IS NULL AND send_authority_request_fingerprint IS NULL AND send_authority_fingerprint IS NULL AND sink_key_sha256 IS NULL) OR (send_authority_state COLLATE pg_catalog."C" IN ('ISSUED','CONSUMED','NO_SEND_CLOSED','READBACK_ONLY','REVOKED') AND send_authority_id IS NOT NULL AND send_authority_fence IS NOT NULL AND send_authority_issued_at IS NOT NULL AND send_authority_expires_at IS NOT NULL AND send_authority_request_fingerprint IS NOT NULL AND send_authority_fingerprint IS NOT NULL AND sink_key_sha256 IS NOT NULL));
ALTER TABLE dayu_platform.agent_run_correlations ADD CONSTRAINT ck_arc_send_fence_positive CHECK (send_authority_fence IS NULL OR send_authority_fence>0);
ALTER TABLE dayu_platform.agent_run_correlations ADD CONSTRAINT ck_arc_send_request_hex64 CHECK (send_authority_request_fingerprint IS NULL OR send_authority_request_fingerprint COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$');
ALTER TABLE dayu_platform.agent_run_correlations ADD CONSTRAINT ck_arc_send_fingerprint_hex64 CHECK (send_authority_fingerprint IS NULL OR send_authority_fingerprint COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$');
ALTER TABLE dayu_platform.agent_run_correlations ADD CONSTRAINT ck_arc_sink_hex64 CHECK (sink_key_sha256 IS NULL OR sink_key_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$');
ALTER TABLE dayu_platform.agent_run_correlations ADD CONSTRAINT ck_arc_start_permanent_zero CHECK (start_dispatch_version=0);
ALTER TABLE dayu_platform.agent_run_correlations ADD CONSTRAINT ck_arc_authority_expiry CHECK (send_authority_expires_at IS NULL OR send_authority_expires_at>send_authority_issued_at);
ALTER TABLE dayu_platform.agent_run_correlations ADD CONSTRAINT ck_arc_slot_pair CHECK (invocation_authority_slot_active=(invocation_authority_slot_fingerprint IS NOT NULL));
ALTER TABLE dayu_platform.agent_run_correlations ADD CONSTRAINT ck_arc_slot_fingerprint_hex64 CHECK (invocation_authority_slot_fingerprint IS NULL OR invocation_authority_slot_fingerprint COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$');
ALTER TABLE dayu_platform.agent_run_correlations ADD CONSTRAINT ck_arc_legacy_inactive CHECK (send_authority_state COLLATE pg_catalog."C"<>'LEGACY_READBACK_ONLY' OR invocation_authority_slot_active IS FALSE);
CREATE UNIQUE INDEX uq_arc_one_active_invocation_authority_per_job ON dayu_platform.agent_run_correlations (tenant_id,job_run_id) WHERE invocation_authority_slot_active;
"""

_RESERVED_NAMES = (
    "uq_job_attempt_exact_authority",
    "uq_job_lease_exact_authority",
    "uq_arc_full_authority",
    "uq_arc_tenant_send_authority",
    "uq_arc_exact_invocation_authority",
    "fk_arc_original_exact_attempt",
    "fk_arc_original_exact_lease",
    "ck_arc_original_matches_old_attempt",
    "ck_arc_original_fence_positive",
    "ck_arc_original_token_hex64",
    "ck_arc_authority_state_closed",
    "ck_arc_issued_all_or_none",
    "ck_arc_send_fence_positive",
    "ck_arc_send_request_hex64",
    "ck_arc_send_fingerprint_hex64",
    "ck_arc_sink_hex64",
    "ck_arc_start_permanent_zero",
    "ck_arc_authority_expiry",
    "ck_arc_slot_pair",
    "ck_arc_slot_fingerprint_hex64",
    "ck_arc_legacy_inactive",
    "uq_arc_one_active_invocation_authority_per_job",
    "uq_arc_tenant_job",
)

_LEGACY_COLUMNS = (
    ("id", "uuid", True, None),
    ("tenant_id", "uuid", True, None),
    ("job_run_id", "uuid", True, None),
    ("attempt_id", "uuid", True, None),
    ("idempotency_key", "text", True, None),
    ("reserved_host_run_id", "text", True, None),
    ("state", "text", True, None),
    ("observed_at", "timestamp with time zone", False, None),
    ("last_observation_sha256", "character(64)", False, None),
    ("created_at", "timestamp with time zone", True, "transaction_timestamp()"),
    ("updated_at", "timestamp with time zone", True, "transaction_timestamp()"),
    ("version", "integer", True, "1"),
)

# 原 0003 逐字段比较的函数体。执行时也要求触发器身份、类型、ACL 和启用状态。
_GUARDED_LEGACY_COLUMNS = (
    "id", "tenant_id", "job_run_id", "attempt_id", "idempotency_key", "reserved_host_run_id",
    "created_at",
)
_LEGACY_COMPARISONS = " OR ".join(
    f"OLD.{column} IS DISTINCT FROM NEW.{column}" for column in _GUARDED_LEGACY_COLUMNS
)
_LEGACY_GUARD_BODY = f"""
        BEGIN
            IF ({_LEGACY_COMPARISONS}) THEN
                RAISE EXCEPTION 'immutable column update rejected on agent_run_correlations';
            END IF;
            RETURN NEW;
        END;
        """

_LEGACY_COLUMN_CATALOG = """
SELECT a.attname::text, pg_catalog.format_type(a.atttypid, a.atttypmod),
       a.attnotnull, pg_catalog.pg_get_expr(d.adbin, d.adrelid)
FROM pg_catalog.pg_attribute AS a
LEFT JOIN pg_catalog.pg_attrdef AS d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
WHERE a.attrelid = 'dayu_platform.agent_run_correlations'::regclass AND a.attnum > 0
  AND NOT (:retired_arc AND a.attisdropped)
ORDER BY a.attnum
"""

_LEGACY_GUARD_CATALOG = """
SELECT c.oid, p.oid, t.oid,
   t.tgname::text = 'guard_agent_run_correlations_immutable_columns_trigger'
   AND t.tgtype = 19 AND t.tgenabled = 'O' AND t.tgqual IS NULL
   AND t.tgnargs = 0 AND t.tgconstraint = 0 AND t.tgattr::text = ''
   AND t.tgargs = pg_catalog.decode('', 'hex') AND t.tgconstrindid = 0 AND t.tgconstrrelid = 0
   AND NOT (t.tgdeferrable OR t.tginitdeferred)
   AND t.tgoldtable IS NULL AND t.tgnewtable IS NULL AND t.tgparentid = 0
   AND p.proname = 'guard_agent_run_correlations_immutable_columns'
   AND p.pronamespace = c.relnamespace AND p.proowner = c.relowner
   AND p.pronargs = 0 AND p.prorettype = 'pg_catalog.trigger'::regtype
   AND p.prolang = (SELECT oid FROM pg_catalog.pg_language WHERE lanname = 'plpgsql')
   AND p.prokind = 'f' AND NOT p.prosecdef AND NOT p.proisstrict AND NOT p.proretset
   AND NOT p.proleakproof AND p.pronargdefaults = 0 AND p.proargdefaults IS NULL
   AND p.provariadic = 0 AND p.prosupport = 0 AND p.procost = 100 AND p.prorows = 0
   AND p.proargnames IS NULL AND p.proallargtypes IS NULL AND p.proargmodes IS NULL
   AND p.probin IS NULL AND p.prosqlbody IS NULL AND p.protrftypes IS NULL
   AND p.provolatile = 'v' AND p.proparallel = 'u' AND p.proconfig IS NULL
   AND p.proacl IS NULL AND p.prosrc = :expected_body
FROM pg_catalog.pg_trigger AS t
JOIN pg_catalog.pg_class AS c ON c.oid = t.tgrelid
JOIN pg_catalog.pg_proc AS p ON p.oid = t.tgfoid
WHERE c.oid = 'dayu_platform.agent_run_correlations'::regclass AND NOT t.tgisinternal
"""

_PREEXISTING_OBJECTS = """
SELECT EXISTS (
    SELECT 1 FROM pg_catalog.pg_class AS c
    JOIN pg_catalog.pg_namespace AS n ON n.oid = c.relnamespace
    WHERE n.nspname = 'dayu_platform' AND c.relname::text = ANY(:names)
    UNION ALL
    SELECT 1 FROM pg_catalog.pg_constraint AS c
    JOIN pg_catalog.pg_namespace AS n ON n.oid = c.connamespace
    WHERE n.nspname = 'dayu_platform' AND c.conname::text = ANY(:names)
)
"""


def _read_correlation_guard_identity(connection: Connection, body: str) -> tuple[int, int, int]:
    """核对 ARC 守卫的固定目录及函数体。

    Args:
        connection: 当前持有 ARC 锁的根事务连接。
        body: 当前阶段冻结函数体。

    Returns:
        实际表、函数和触发器 OID。

    Raises:
        PlatformMigrationAdmissionError: 触发器或函数目录漂移。
        DBAPIError: PostgreSQL 查询失败。
    """
    rows = connection.execute(text(_LEGACY_GUARD_CATALOG), {"expected_body": body}).fetchmany(2)
    if len(rows) != 1:
        raise PlatformMigrationAdmissionError(_CONFLICT)
    relation, routine, trigger, exact = rows[0]
    if exact is not True or not all(type(oid) is int and 0 < oid < 2**32 for oid in (relation, routine, trigger)):
        raise PlatformMigrationAdmissionError(_CONFLICT)
    return relation, routine, trigger


def install_f0_correlation_schema(connection: Connection, *, retired_arc: bool = False) -> None:
    """在同一迁移事务中按顺序增列、回填和建立 ARC 物理约束。

    Args:
        connection: 已通过完整 F0 目录准入的原 Alembic 根事务。
        retired_arc: 已按原 R 验证物理墓碑，旧列比较只读取活列。

    Returns:
        无。调用方继续安装后继 guard、角色、策略及原 owner 接口。

    Raises:
        PlatformMigrationAdmissionError: 谱系、列、原 trigger 或预留对象冲突。
        DBAPIError: 数据库操作失败。调用方必须传播异常以整体回滚。
    """

    assert_f0_predecessor_lineage(connection)
    legacy_columns = connection.execute(text(_LEGACY_COLUMN_CATALOG), {"retired_arc": retired_arc}).all()
    _read_correlation_guard_identity(connection, _LEGACY_GUARD_BODY)
    reserved_exists = connection.execute(
        text(_PREEXISTING_OBJECTS), {"names": list(_RESERVED_NAMES)},
    ).scalar_one()
    if (
        tuple(tuple(row) for row in legacy_columns) != _LEGACY_COLUMNS
        or reserved_exists is not False
        or connection.exec_driver_sql("SHOW session_replication_role").scalar_one() != "origin"
    ):
        raise PlatformMigrationAdmissionError(_CONFLICT)

    # 逐条使用冻结 DDL，便于 PostgreSQL 故障归因，保持同一根事务。
    for statement in (_PARENT_KEYS.strip() + "\n" + _ADD_AUTHORITY_COLUMNS.strip()).splitlines():
        connection.exec_driver_sql(statement)
    backfill_f0_predecessor_authority(connection)
    for statement in (_REQUIRE_BACKFILLED_FIELDS.strip() + "\n" + _ARC_CONSTRAINTS.strip()).splitlines():
        connection.exec_driver_sql(statement)
