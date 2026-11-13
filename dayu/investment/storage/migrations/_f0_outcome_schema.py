"""F0 的 Q01 物理表及 R-profile 守卫。"""

from sqlalchemy.engine import Connection

from dayu.investment.storage.db import PlatformMigrationAdmissionError

# P1 3、91–101、2042–2046、2443–2451，逐条核对冻结索引。
# R-profile 六条取自 P2a Q01 作者件，在独占 PG16 验证。
_Q01_DDL = (
    """CREATE TABLE "dayu_platform"."agent_run_outcome_commits" (
  "tenant_id" uuid NOT NULL,
  "sink_key_sha256" char(64) NOT NULL,
  "job_run_id" uuid NOT NULL,
  "correlation_id" uuid NOT NULL,
  "reserved_host_run_id" text NOT NULL,
  "original_invocation_attempt_id" uuid NOT NULL,
  "original_invocation_attempt_fence" bigint NOT NULL,
  "original_invocation_attempt_token_sha256" char(64) NOT NULL,
  "completing_attempt_id" uuid NOT NULL,
  "completing_attempt_fence" bigint NOT NULL,
  "completing_attempt_token_sha256" char(64) NOT NULL,
  "host_outcome" varchar(32) NOT NULL,
  "envelope_bytes" bytea NOT NULL,
  "envelope_sha256" char(64) NOT NULL,
  "result_schema_name" varchar(96) NOT NULL,
  "result_schema_version" integer NOT NULL,
  "result_document_bytes" bytea NOT NULL,
  "result_document_sha256" char(64) NOT NULL,
  "committed_at" timestamptz NOT NULL
);""",
    """ALTER TABLE "dayu_platform"."agent_run_outcome_commits" ADD CONSTRAINT "pk_agent_run_outcome_commits" PRIMARY KEY ("tenant_id", "sink_key_sha256") NOT DEFERRABLE;""",
    """ALTER TABLE "dayu_platform"."agent_run_outcome_commits" ADD CONSTRAINT "ck_q1_sink_key_sha256" CHECK (sink_key_sha256 ~ '^[0-9a-f]{64}$');""",
    """ALTER TABLE "dayu_platform"."agent_run_outcome_commits" ADD CONSTRAINT "ck_q1_original_invocation_attempt_token_sha256" CHECK (original_invocation_attempt_token_sha256 ~ '^[0-9a-f]{64}$');""",
    """ALTER TABLE "dayu_platform"."agent_run_outcome_commits" ADD CONSTRAINT "ck_q1_completing_attempt_token_sha256" CHECK (completing_attempt_token_sha256 ~ '^[0-9a-f]{64}$');""",
    """ALTER TABLE "dayu_platform"."agent_run_outcome_commits" ADD CONSTRAINT "ck_q1_envelope_sha256" CHECK (envelope_sha256 ~ '^[0-9a-f]{64}$');""",
    """ALTER TABLE "dayu_platform"."agent_run_outcome_commits" ADD CONSTRAINT "ck_q1_result_document_sha256" CHECK (result_document_sha256 ~ '^[0-9a-f]{64}$');""",
    """ALTER TABLE "dayu_platform"."agent_run_outcome_commits" ADD CONSTRAINT "uq_aro_one_generic_outcome" UNIQUE ("tenant_id", "job_run_id", "correlation_id", "reserved_host_run_id") NOT DEFERRABLE;""",
    """ALTER TABLE "dayu_platform"."agent_run_outcome_commits" ADD CONSTRAINT "uq_aro_sink_result" UNIQUE ("tenant_id", "sink_key_sha256", "envelope_sha256", "result_document_sha256") NOT DEFERRABLE;""",
    """ALTER TABLE "dayu_platform"."agent_run_outcome_commits" ADD CONSTRAINT "ck_q1_inline_01" CHECK (result_schema_version > 0);""",
    """ALTER TABLE "dayu_platform"."agent_run_outcome_commits" ADD CONSTRAINT "ck_q1_inline_02" CHECK (host_outcome IN ('NO_SEND_PROVEN','RESULT_COMMITTED','HOST_FAILED','HOST_CANCELLED','HOST_UNSETTLED','SINK_COMMIT_UNKNOWN','INTEGRITY_QUARANTINED'));""",
    """ALTER TABLE "dayu_platform"."agent_run_outcome_commits" ADD CONSTRAINT "ck_q1_inline_03" CHECK (pg_catalog.char_length(reserved_host_run_id) BETWEEN 1 AND 256 AND pg_catalog.octet_length(pg_catalog.convert_to(reserved_host_run_id, 'UTF8')) BETWEEN 1 AND 256);""",
    """ALTER TABLE "dayu_platform"."agent_run_outcome_commits" ADD CONSTRAINT "fk_agent_run_outcome_commits_tenant_organizations" FOREIGN KEY ("tenant_id") REFERENCES "dayu_platform"."organizations" ("id") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;""",
    """ALTER TABLE "dayu_platform"."agent_run_outcome_commits" ADD CONSTRAINT "fk_generic_outcome_job" FOREIGN KEY ("tenant_id", "job_run_id") REFERENCES "dayu_platform"."job_runs" ("tenant_id", "id") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;""",
    """ALTER TABLE "dayu_platform"."agent_run_outcome_commits" ADD CONSTRAINT "fk_generic_outcome_correlation" FOREIGN KEY ("tenant_id", "job_run_id", "correlation_id", "reserved_host_run_id", "original_invocation_attempt_id", "original_invocation_attempt_fence", "original_invocation_attempt_token_sha256") REFERENCES "dayu_platform"."agent_run_correlations" ("tenant_id", "job_run_id", "id", "reserved_host_run_id", "original_invocation_attempt_id", "original_invocation_attempt_fence", "original_invocation_attempt_token_sha256") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;""",
    """ALTER TABLE "dayu_platform"."agent_run_outcome_commits" ADD CONSTRAINT "fk_generic_outcome_original_attempt" FOREIGN KEY ("tenant_id", "job_run_id", "original_invocation_attempt_id", "original_invocation_attempt_fence", "original_invocation_attempt_token_sha256") REFERENCES "dayu_platform"."job_attempts" ("tenant_id", "job_run_id", "id", "fence", "lease_token_sha256") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;""",
    """ALTER TABLE "dayu_platform"."agent_run_outcome_commits" ADD CONSTRAINT "fk_generic_outcome_completing_attempt" FOREIGN KEY ("tenant_id", "job_run_id", "completing_attempt_id", "completing_attempt_fence", "completing_attempt_token_sha256") REFERENCES "dayu_platform"."job_attempts" ("tenant_id", "job_run_id", "id", "fence", "lease_token_sha256") MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE;""",
    """CREATE INDEX "ix_q1_outcome_readback" ON "dayu_platform"."agent_run_outcome_commits" USING "btree" ("tenant_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "job_run_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "correlation_id" "pg_catalog"."uuid_ops" ASC NULLS LAST, "reserved_host_run_id" COLLATE "pg_catalog"."default" "pg_catalog"."text_ops" ASC NULLS LAST);""",
    """ALTER TABLE "dayu_platform"."agent_run_outcome_commits" OWNER TO CURRENT_USER;""",
    """ALTER TABLE "dayu_platform"."agent_run_outcome_commits" ENABLE ROW LEVEL SECURITY;""",
    """ALTER TABLE "dayu_platform"."agent_run_outcome_commits" FORCE ROW LEVEL SECURITY;""",
    """CREATE POLICY "tenant_isolation" ON "dayu_platform"."agent_run_outcome_commits" AS PERMISSIVE FOR ALL TO "dayu_platform_app", "dayu_platform_function_owner" USING (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id)) WITH CHECK (((NULLIF(current_setting('app.tenant_id', true), ''))::uuid = tenant_id));""",
    """REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."agent_run_outcome_commits" FROM PUBLIC;""",
    """REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."agent_run_outcome_commits" FROM "dayu_platform_app";""",
    """REVOKE ALL PRIVILEGES ON TABLE "dayu_platform"."agent_run_outcome_commits" FROM "dayu_platform_audit";""",
    """GRANT SELECT ON TABLE "dayu_platform"."agent_run_outcome_commits" TO "dayu_platform_audit";""",
    """CREATE FUNCTION "dayu_platform"."guard_q001_storage_v1"()
RETURNS trigger
LANGUAGE plpgsql
VOLATILE
CALLED ON NULL INPUT
SECURITY DEFINER
PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $q001$
BEGIN
    -- 参数：无显式参数；触发器只用于本不可变表的 UPDATE/DELETE。
    -- 返回：正常不返回；该存储 profile 不允许修改或删除。
    -- 异常：固定 SQLSTATE 23514 和业务错误码，不读取或写入任何关系。
    RAISE EXCEPTION USING
        ERRCODE = '23514',
        MESSAGE = 'QUANT_STORAGE_PROFILE_VIOLATION';
END;
$q001$;""",
    """ALTER FUNCTION "dayu_platform"."guard_q001_storage_v1"() OWNER TO "dayu_platform_function_owner";""",
    """REVOKE ALL PRIVILEGES ON FUNCTION "dayu_platform"."guard_q001_storage_v1"() FROM PUBLIC;""",
    """REVOKE ALL PRIVILEGES ON FUNCTION "dayu_platform"."guard_q001_storage_v1"() FROM "dayu_platform_app";""",
    """REVOKE ALL PRIVILEGES ON FUNCTION "dayu_platform"."guard_q001_storage_v1"() FROM "dayu_platform_audit";""",
    """CREATE TRIGGER "tr_q001_storage_v1"
BEFORE UPDATE OR DELETE
ON "dayu_platform"."agent_run_outcome_commits"
FOR EACH ROW
EXECUTE FUNCTION "dayu_platform"."guard_q001_storage_v1"();""",
)

_Q01_ADMISSION = """
SELECT pg_catalog.current_setting('server_version_num') = '160014'
   AND pg_catalog.current_setting('session_replication_role') = 'origin'
   AND pg_catalog.current_setting('transaction_read_only') = 'off'
   AND pg_catalog.current_setting('transaction_isolation') = 'read committed'
   AND (SELECT rolsuper FROM pg_catalog.pg_roles WHERE rolname = current_user)
   AND pg_catalog.to_regclass('dayu_platform.agent_run_outcome_commits') IS NULL
   AND pg_catalog.to_regprocedure('dayu_platform.guard_q001_storage_v1()') IS NULL
   AND EXISTS (
       SELECT 1 FROM pg_catalog.pg_roles AS r
       WHERE r.rolname = 'dayu_platform_function_owner'
         AND NOT (r.rolcanlogin OR r.rolinherit OR r.rolsuper OR r.rolcreatedb
                  OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls)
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

_Q01_FK_INDEXES = """
SELECT c.conname::text, i.relname::text
FROM pg_catalog.pg_constraint AS c
JOIN pg_catalog.pg_class AS i ON i.oid = c.conindid
WHERE c.conrelid = 'dayu_platform.agent_run_outcome_commits'::regclass AND c.contype = 'f'
"""

_EXPECTED_FK_INDEXES = {
    ("fk_agent_run_outcome_commits_tenant_organizations", "pk_organizations"),
    ("fk_generic_outcome_job", "uq_job_runs_tenant_id_id"),
    ("fk_generic_outcome_correlation", "uq_arc_full_authority"),
    ("fk_generic_outcome_original_attempt", "uq_job_attempt_exact_authority"),
    ("fk_generic_outcome_completing_attempt", "uq_job_attempt_exact_authority"),
}


_Q01_EXPLICIT_GRANTS = """
SELECT 'table', acl.grantee = (SELECT oid FROM pg_catalog.pg_roles
                               WHERE rolname = 'dayu_platform_audit'),
       acl.grantor = c.relowner, acl.privilege_type, acl.is_grantable
FROM pg_catalog.pg_class AS c
CROSS JOIN LATERAL pg_catalog.aclexplode(c.relacl) AS acl
WHERE c.oid = 'dayu_platform.agent_run_outcome_commits'::regclass
  AND acl.grantee <> c.relowner
UNION ALL
SELECT 'function', false, acl.grantor = p.proowner, acl.privilege_type, acl.is_grantable
FROM pg_catalog.pg_proc AS p
CROSS JOIN LATERAL pg_catalog.aclexplode(
    COALESCE(p.proacl, pg_catalog.acldefault('f', p.proowner))
) AS acl
WHERE p.oid = 'dayu_platform.guard_q001_storage_v1()'::regprocedure
  AND acl.grantee <> p.proowner
"""


def install_f0_outcome_schema(connection: Connection) -> None:
    """在持有 F0 父表锁的根事务中安装 Q01 物理表及其写后守卫。

    Args:
        connection: 已完成完整前驱和角色来源准入、已安装 F0 correlation 扩展的迁移连接。

    Returns:
        无。此步骤只安装 Q01 的物理结构、RLS、ACL 和不可变守卫。

    Raises:
        PlatformMigrationAdmissionError: 事务、角色、预留对象或 FK 目标不符。
        DBAPIError: 数据库操作失败，调用方必须传播异常并回滚根事务。
    """

    if not connection.in_transaction() or connection.in_nested_transaction():
        raise PlatformMigrationAdmissionError("Q01 requires the F0 outer migration transaction")
    if connection.exec_driver_sql(_Q01_ADMISSION).scalar_one() is not True:
        raise PlatformMigrationAdmissionError("Q01 F0 schema admission failed")

    for statement in _Q01_DDL:
        connection.exec_driver_sql(statement)

    keys = {tuple(row) for row in connection.exec_driver_sql(_Q01_FK_INDEXES)}
    if keys != _EXPECTED_FK_INDEXES:
        raise PlatformMigrationAdmissionError("Q01 F0 foreign key target drift")

    grants = connection.exec_driver_sql(_Q01_EXPLICIT_GRANTS).all()
    if [tuple(row) for row in grants] != [("table", True, True, "SELECT", False)]:
        raise PlatformMigrationAdmissionError("Q01 F0 table or guard grants drift")
