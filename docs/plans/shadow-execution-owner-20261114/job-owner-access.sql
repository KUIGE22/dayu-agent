-- 隔离候选。与冻结 P1、395 和 v6 001–007 在同一安装事务验收。
-- v6 使用原生整行类型。仅补 P1 列 ACL 中的缺项，保留原 app/audit 权限。
DO $admit$
DECLARE
    owner_role oid;
    app_role oid := 'dayu_platform_app'::pg_catalog.regrole;
    target oid;
BEGIN
    SELECT r.oid INTO STRICT owner_role
    FROM pg_catalog.pg_roles AS r
    WHERE r.rolname = 'dayu_platform_function_owner'
      AND NOT (r.rolcanlogin OR r.rolsuper OR r.rolinherit OR r.rolbypassrls)
      AND NOT EXISTS (
          SELECT 1 FROM pg_catalog.pg_auth_members AS m
          WHERE m.member = r.oid OR m.roleid = r.oid
      );
    FOREACH target IN ARRAY ARRAY[
        'dayu_platform.job_definitions'::pg_catalog.regclass,
        'dayu_platform.job_runs'::pg_catalog.regclass,
        'dayu_platform.job_attempts'::pg_catalog.regclass,
        'dayu_platform.job_leases'::pg_catalog.regclass
    ]::oid[] LOOP
        -- 现有宽 owner 策略会与新增 permissive 策略取并集，先拒绝该组合。
        IF NOT EXISTS (
            SELECT 1 FROM pg_catalog.pg_class AS c
            WHERE c.oid = target AND c.relrowsecurity AND c.relforcerowsecurity
              AND c.relowner <> owner_role
        ) OR (
            SELECT count(*) FROM pg_catalog.pg_policy AS p WHERE p.polrelid = target
        ) <> 1 OR NOT EXISTS (
            SELECT 1 FROM pg_catalog.pg_policy AS p
            WHERE p.polrelid = target AND p.polname = 'tenant_isolation'
              AND p.polcmd = '*' AND p.polpermissive AND p.polroles = ARRAY[app_role]
        ) OR pg_catalog.has_any_column_privilege(owner_role, target, 'UPDATE')
          OR pg_catalog.has_table_privilege(owner_role, target, 'INSERT,DELETE,TRUNCATE') THEN
            RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = 'SHADOW_JOB_OWNER_BASELINE_DRIFT';
        END IF;
    END LOOP;
END;
$admit$;

GRANT SELECT (status, created_at, updated_at, version)
ON dayu_platform.job_definitions TO dayu_platform_function_owner;
GRANT SELECT (original_available_at, request_payload_schema_name, request_payload_schema_version),
      UPDATE (version)
ON dayu_platform.job_runs TO dayu_platform_function_owner;
GRANT SELECT (lease_token_sha256), UPDATE (version)
ON dayu_platform.job_attempts TO dayu_platform_function_owner;
GRANT SELECT (token_sha256), UPDATE (version)
ON dayu_platform.job_leases TO dayu_platform_function_owner;

-- 同租户且属于独立模拟 Job。子行复用父行的 SELECT 策略。
CREATE POLICY shadow_execution_owner_read ON dayu_platform.job_definitions
FOR SELECT TO dayu_platform_function_owner
USING (
    tenant_id = NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::uuid
    AND job_type = 'investment.shadow.simulation.execute.v1'
    AND payload_schema_name = 'shadow_execution_request.v1'
    AND payload_schema_version = 1
);

CREATE POLICY shadow_execution_owner_read ON dayu_platform.job_runs
FOR SELECT TO dayu_platform_function_owner
USING (
    tenant_id = NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::uuid
    AND EXISTS (
        SELECT 1 FROM dayu_platform.job_definitions AS d
        WHERE d.tenant_id = job_runs.tenant_id AND d.id = job_runs.definition_id
    )
);
CREATE POLICY shadow_execution_owner_read ON dayu_platform.job_attempts
FOR SELECT TO dayu_platform_function_owner
USING (
    tenant_id = NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::uuid
    AND EXISTS (
        SELECT 1 FROM dayu_platform.job_runs AS j
        WHERE j.tenant_id = job_attempts.tenant_id AND j.id = job_attempts.job_run_id
    )
);
CREATE POLICY shadow_execution_owner_read ON dayu_platform.job_leases
FOR SELECT TO dayu_platform_function_owner
USING (
    tenant_id = NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::uuid
    AND EXISTS (
        SELECT 1 FROM dayu_platform.job_runs AS j
        WHERE j.tenant_id = job_leases.tenant_id AND j.id = job_leases.job_run_id
    )
);

-- FOR UPDATE 同时受 SELECT 策略约束，WITH CHECK 拒绝 owner 实际改写。
CREATE POLICY shadow_execution_owner_lock ON dayu_platform.job_runs
FOR UPDATE TO dayu_platform_function_owner USING (true) WITH CHECK (false);
CREATE POLICY shadow_execution_owner_lock ON dayu_platform.job_attempts
FOR UPDATE TO dayu_platform_function_owner USING (true) WITH CHECK (false);
CREATE POLICY shadow_execution_owner_lock ON dayu_platform.job_leases
FOR UPDATE TO dayu_platform_function_owner USING (true) WITH CHECK (false);
