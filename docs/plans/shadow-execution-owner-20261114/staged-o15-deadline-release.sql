-- 独立审核绑定本隔离部署与单一 SYSTEM 登录。主仓部署及既有七参结算入口不使用此注册表。
CREATE ROLE dayu_o15_deadline_release_reviewer NOLOGIN NOINHERIT NOBYPASSRLS;
GRANT USAGE ON SCHEMA dayu_shadow_execution TO dayu_o15_deadline_release_reviewer;

CREATE TABLE dayu_shadow_execution.settlement_deadline_releases_v1 (
    tenant_id uuid PRIMARY KEY,
    deployment_id uuid NOT NULL UNIQUE CHECK (deployment_id<>'00000000-0000-0000-0000-000000000000'),
    system_login name NOT NULL,
    system_login_oid oid NOT NULL,
    catalogue_sha256 character(64) NOT NULL CHECK (catalogue_sha256 ~ '^[0-9a-f]{64}$'),
    reviewer_oid oid NOT NULL,
    reviewed_at timestamptz NOT NULL CHECK (isfinite(reviewed_at))
);
ALTER TABLE dayu_shadow_execution.settlement_deadline_releases_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_shadow_execution.settlement_deadline_releases_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY settlement_deadline_release_insert_v1 ON dayu_shadow_execution.settlement_deadline_releases_v1
FOR INSERT TO dayu_o15_deadline_release_reviewer
WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));
CREATE POLICY settlement_deadline_release_read_v1 ON dayu_shadow_execution.settlement_deadline_releases_v1
FOR SELECT TO dayu_platform_function_owner
USING (tenant_id::text=current_setting('app.tenant_id',true));
GRANT INSERT (tenant_id,deployment_id,system_login,catalogue_sha256)
ON dayu_shadow_execution.settlement_deadline_releases_v1 TO dayu_o15_deadline_release_reviewer;
GRANT SELECT ON dayu_shadow_execution.settlement_deadline_releases_v1 TO dayu_platform_function_owner;

CREATE FUNCTION dayu_shadow_execution._settlement_deadline_catalogue_sha_v1() RETURNS character
LANGUAGE sql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
    SELECT encode(sha256(convert_to(jsonb_build_array(
        (SELECT d.oid::text FROM pg_database d WHERE d.datname=current_database()),
        current_setting('server_version_num'),current_setting('server_encoding'),
        (SELECT jsonb_agg(jsonb_build_array(p.oid,p.proowner,n.nspname,p.proname,
            encode(sha256(convert_to(pg_get_functiondef(p.oid),'UTF8')),'hex'),
            p.proacl::text) ORDER BY p.oid)
         FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
         WHERE n.nspname IN ('dayu_platform','dayu_shadow_execution') AND p.prokind='f'),
        (SELECT jsonb_agg(jsonb_build_array(c.oid,c.relowner,c.relacl::text,c.relrowsecurity,c.relforcerowsecurity,
            (SELECT jsonb_agg(jsonb_build_array(a.attnum,a.attname,a.atttypid,a.atttypmod,a.attacl::text)
                 ORDER BY a.attnum) FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped),
            (SELECT jsonb_agg(jsonb_build_array(t.oid,t.tgenabled,pg_get_triggerdef(t.oid)) ORDER BY t.oid)
                 FROM pg_trigger t WHERE t.tgrelid=c.oid),
            (SELECT jsonb_agg(jsonb_build_array(p.oid,p.polname,p.polcmd,p.polroles,p.polpermissive,
                    pg_get_expr(p.polqual,p.polrelid),pg_get_expr(p.polwithcheck,p.polrelid)) ORDER BY p.oid)
                 FROM pg_policy p WHERE p.polrelid=c.oid),
            (SELECT jsonb_agg(jsonb_build_array(b.oid,b.convalidated,pg_get_constraintdef(b.oid)) ORDER BY b.oid)
                FROM pg_constraint b WHERE b.conrelid=c.oid)) ORDER BY c.oid)
         FROM pg_class c WHERE c.oid IN (
             'dayu_platform.quant_artifacts'::regclass,'dayu_platform.shadow_settlement_obligations'::regclass,
             'dayu_platform.shadow_settlement_obligation_events'::regclass,
             'dayu_platform.settlement_knowledge_heads'::regclass,'dayu_platform.settlement_knowledge_commits'::regclass,
             'dayu_platform.unit_arm_continuation_checkpoints'::regclass,
             'dayu_platform.job_runs'::regclass,'dayu_platform.job_definitions'::regclass,
             'dayu_platform.job_attempts'::regclass,'dayu_platform.job_events'::regclass,
             'dayu_platform.settlement_job_request_receipts'::regclass,'dayu_platform.execution_effect_bundles'::regclass,
             'dayu_shadow_execution.settlement_deadline_releases_v1'::regclass,
             to_regclass('dayu_shadow_execution.settlement_delegation_receipts_v1')))
    )::text,'UTF8')),'hex')::character(64)
$body$;

CREATE FUNCTION dayu_shadow_execution._guard_settlement_deadline_release_v1() RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
BEGIN
    IF TG_OP<>'INSERT' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SETTLEMENT_DEADLINE_RELEASE_IMMUTABLE';
    END IF;
    IF (NEW.tenant_id::text=current_setting('app.tenant_id',true)
        AND current_setting('role',true)='none' AND pg_my_temp_schema()=0
        AND NEW.system_login<>SESSION_USER AND NEW.catalogue_sha256=dayu_shadow_execution._settlement_deadline_catalogue_sha_v1()
        AND EXISTS (
            SELECT 1 FROM pg_roles r JOIN pg_auth_members m ON m.member=r.oid
            WHERE r.rolname=SESSION_USER AND r.rolcanlogin AND r.rolinherit
              AND NOT (r.rolsuper OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication OR r.rolbypassrls)
              AND m.roleid='dayu_o15_deadline_release_reviewer'::regrole
              AND m.inherit_option AND NOT (m.admin_option OR m.set_option)
              AND NOT EXISTS (SELECT 1 FROM pg_auth_members x WHERE x.member=r.oid AND x.roleid<>m.roleid)
        )
        AND EXISTS (
            SELECT 1 FROM pg_roles r JOIN pg_auth_members m ON m.member=r.oid
            WHERE r.rolname=NEW.system_login AND r.rolcanlogin AND r.rolinherit
              AND NOT (r.rolsuper OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication OR r.rolbypassrls)
              AND m.roleid='dayu_platform_system_executor'::regrole
              AND m.inherit_option AND NOT (m.admin_option OR m.set_option)
              AND NOT EXISTS (SELECT 1 FROM pg_auth_members x WHERE x.member=r.oid AND x.roleid<>m.roleid)
        )) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SETTLEMENT_DEADLINE_RELEASE_INVALID';
    END IF;
    NEW.reviewer_oid:=SESSION_USER::regrole::oid;
    NEW.system_login_oid:=NEW.system_login::regrole::oid;
    NEW.reviewed_at:=clock_timestamp();
    RETURN NEW;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._require_settlement_deadline_release_v1(p_tenant uuid)
RETURNS dayu_shadow_execution.settlement_deadline_releases_v1
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE approved dayu_shadow_execution.settlement_deadline_releases_v1%ROWTYPE;
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    SELECT a.* INTO STRICT approved FROM dayu_shadow_execution.settlement_deadline_releases_v1 a
    WHERE (a.tenant_id,a.system_login,a.system_login_oid)=(p_tenant,SESSION_USER,SESSION_USER::regrole::oid);
    IF (current_setting('session_replication_role')='origin'
        AND current_setting('server_version_num')::integer/10000=16
        AND current_setting('server_encoding')='UTF8'
        AND approved.catalogue_sha256=dayu_shadow_execution._settlement_deadline_catalogue_sha_v1()) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SETTLEMENT_DEADLINE_RELEASE_UNAVAILABLE';
    END IF;
    RETURN approved;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SETTLEMENT_DEADLINE_RELEASE_UNAVAILABLE';
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._settlement_deadline_catalogue_sha_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._guard_settlement_deadline_release_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._require_settlement_deadline_release_v1(uuid) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._settlement_deadline_catalogue_sha_v1(),
    dayu_shadow_execution._guard_settlement_deadline_release_v1(),
    dayu_shadow_execution._require_settlement_deadline_release_v1(uuid)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_o15_deadline_release_reviewer;
CREATE TRIGGER settlement_deadline_release_row_v1 BEFORE INSERT OR UPDATE OR DELETE
ON dayu_shadow_execution.settlement_deadline_releases_v1 FOR EACH ROW
EXECUTE FUNCTION dayu_shadow_execution._guard_settlement_deadline_release_v1();
CREATE TRIGGER settlement_deadline_release_truncate_v1 BEFORE TRUNCATE
ON dayu_shadow_execution.settlement_deadline_releases_v1 FOR EACH STATEMENT
EXECUTE FUNCTION dayu_shadow_execution._guard_settlement_deadline_release_v1();
ALTER TABLE dayu_shadow_execution.settlement_deadline_releases_v1 ENABLE ALWAYS TRIGGER settlement_deadline_release_row_v1;
ALTER TABLE dayu_shadow_execution.settlement_deadline_releases_v1 ENABLE ALWAYS TRIGGER settlement_deadline_release_truncate_v1;
