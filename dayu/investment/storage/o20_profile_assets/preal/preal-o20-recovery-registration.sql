-- P-REAL DRAFT / NOT ISSUED / NOT VERIFIED
-- source: docs/plans/shadow-execution-owner-20261114/staged-o20-b1-recovery-registration.sql
-- source-sha256: 1d6b8eb3929bd6813f338c8d7f5c373752b79c01796e35c28cd0df448298f3c8
-- changes: schema/role/error-prefix/profile-constraint renamed; install_ledger single-tenant -> multi-tenant
-- see manifest.json and preal_lint.py in this directory
-- P-REAL 只在独占生产数据库的安装事务中执行。
SET LOCAL search_path = pg_catalog;

DO $install$
DECLARE
    owner_id oid := to_regrole('dayu_platform_function_owner');
    issuer oid := to_regprocedure('dayu_platform.issue_bound_agent_send_authority_v1(uuid,uuid,uuid,bigint,text,integer,uuid,text,uuid,bigint,text,text,bigint,text)');
BEGIN
    IF current_user <> session_user OR current_setting('role') <> 'none'
       OR current_setting('server_version_num') <> '160014' OR pg_my_temp_schema() <> 0
       OR current_setting('transaction_isolation') <> 'read committed'
       OR current_setting('transaction_read_only') <> 'off' OR current_setting('session_replication_role') <> 'origin'
       OR NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = session_user AND rolsuper)
       OR NOT EXISTS (SELECT FROM pg_catalog.pg_control_system() WHERE system_identifier IS NOT NULL)
       OR NOT EXISTS (SELECT FROM pg_catalog.pg_database WHERE datname = current_database() AND oid <> 0)
       OR to_regnamespace('o20_f_runtime') IS NOT NULL
       OR EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname IN ('o20_host_relay','o20_job_recovery'))
       OR NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE oid = owner_id AND NOT
           (rolcanlogin OR rolsuper OR rolcreaterole OR rolcreatedb OR rolinherit OR rolreplication OR rolbypassrls))
       OR EXISTS (SELECT FROM pg_catalog.pg_auth_members WHERE owner_id IN (member,roleid))
       OR EXISTS (SELECT FROM (VALUES ('dayu_platform_app'),('dayu_platform_audit'),('dayu_platform_system_executor')) AS roles(n)
           WHERE to_regrole(n) IS NULL OR pg_has_role(n::name,owner_id,'MEMBER'))
       OR NOT EXISTS (SELECT FROM pg_catalog.pg_proc p WHERE p.oid=issuer AND p.proowner=owner_id AND p.prosecdef
           AND p.provolatile='v' AND p.proparallel='u' AND NOT p.proisstrict
           AND p.proconfig=ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']
           AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')='89b603147538e9f4d87159ce9990b7fd8706d47ef5b2090646502d0dfff44418'
           AND (SELECT array_agg(x.grantee) FROM aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) x
                WHERE x.grantee<>owner_id AND x.privilege_type='EXECUTE')=ARRAY[to_regrole('dayu_platform_app')::oid]
           AND NOT EXISTS (SELECT FROM aclexplode(p.proacl) x WHERE x.grantee<>owner_id AND x.is_grantable))
       OR EXISTS (SELECT FROM (VALUES
           ('dayu_platform.reconcile_agent_run_correlation_v2(uuid,uuid)','8f724ea803d17d2dc89faf12ba073614257e78a4b5cd8b2f71a85bd05688c5cf'),
           ('dayu_platform._assert_staged_o20_no_send_guards_v1()','0a61c0f388d4b16e61b1626394accd1bc884a8a7b6014c5cec59960d3782d51e')
           ) AS required(sig, body_sha) WHERE NOT EXISTS (SELECT FROM pg_catalog.pg_proc p WHERE p.oid=to_regprocedure(sig)
             AND p.proowner=owner_id AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')=body_sha))
       OR EXISTS (SELECT FROM (VALUES
           ('agent_research_invocations','tr_q029_storage_v1','guard_q029_storage_v1','c1d3a3529c9341a53de788058eadd1eb709c12ed4a348080c95206d88e46508c'),
           ('agent_research_invocation_events','tr_q030_storage_v1','guard_q030_storage_v1','647a245e90955d219099693194e564f85e19c0f8574ceda93ea2a0da986af152')
           ) AS required(rel,trig,func,body_sha) WHERE NOT EXISTS (
           SELECT FROM pg_catalog.pg_trigger t JOIN pg_catalog.pg_proc p ON p.oid=t.tgfoid JOIN pg_catalog.pg_class c ON c.oid=t.tgrelid
           WHERE c.oid=to_regclass('dayu_platform.'||rel) AND c.relrowsecurity AND c.relforcerowsecurity
             AND t.tgname=trig AND t.tgenabled='A' AND t.tgtype=27 AND NOT t.tgisinternal AND t.tgnargs=0 AND t.tgqual IS NULL
             AND p.oid=to_regprocedure('dayu_platform.'||func||'()') AND p.proowner=owner_id AND p.prosecdef
             AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')=body_sha))
       OR EXISTS (SELECT FROM pg_catalog.pg_trigger t WHERE t.tgrelid=to_regclass('dayu_platform.agent_research_invocations')
           AND t.tgname='ct_q029_transition_evidence_exact')
       OR EXISTS (SELECT FROM (VALUES
           ('dayu_platform.canonical_frame_v1(bytea)','9b8631cd14e89f1a5a7a7ca76bdd570cd6e7b8b54dfb939e58a46018e6caba97'),
           ('dayu_platform.bound_agent_send_authority_request_encoder_v1(text,uuid,uuid,bigint,text,integer,uuid,text,uuid,bigint,text,text,bigint)','fb938ef1734f9e9aab8234b7a0bcf2d3591737be6600c23ff0cfa1227e7e086c'),
           ('dayu_platform.provider_send_authority_encoder_v1(text,integer,uuid,text,uuid,bigint,bigint,bigint,text,text,bigint)','1dc7a2eeeb64efc7cb92696aa26d0aedab0c4540e8b595eb6e6fe42c5dd9b04c')
           ) required(sig,body_sha) WHERE NOT EXISTS (
             SELECT FROM pg_proc p WHERE p.oid=to_regprocedure(sig) AND p.proowner=owner_id
               AND NOT p.prosecdef AND p.provolatile='i' AND p.proparallel='s' AND p.proisstrict
               AND p.proconfig=ARRAY['search_path=pg_catalog'] AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')=body_sha
               AND NOT EXISTS (SELECT FROM aclexplode(COALESCE(p.proacl,acldefault('f',p.proowner))) x
                               WHERE x.grantee<>owner_id AND x.privilege_type='EXECUTE')))
       OR EXISTS (SELECT FROM (VALUES ('organizations','id'),('job_runs','version'),('job_attempts','version'),('job_leases','version')
           ) required(rel,col) WHERE NOT EXISTS (
             SELECT FROM pg_class c JOIN pg_policy p ON p.polrelid=c.oid WHERE c.oid=to_regclass('dayu_platform.'||rel)
               AND c.relrowsecurity AND c.relforcerowsecurity AND p.polname='f0_parent_owner_lock_only_v1' AND p.polcmd='w'
               AND NOT p.polpermissive AND p.polroles=ARRAY[owner_id] AND pg_get_expr(p.polqual,p.polrelid)='true'
               AND pg_get_expr(p.polwithcheck,p.polrelid)='false' AND has_column_privilege(owner_id,c.oid,col,'UPDATE')
               AND NOT has_table_privilege(owner_id,c.oid,'UPDATE')))
       OR EXISTS (SELECT FROM (VALUES ('agent_run_correlations','version'),('agent_research_invocations','row_version'),
           ('model_budget_accounts','row_version'),('model_budget_reservations','row_version')
           ) required(rel,col) WHERE NOT EXISTS (
             SELECT FROM pg_class c WHERE c.oid=to_regclass('dayu_platform.'||rel) AND c.relrowsecurity AND c.relforcerowsecurity
               AND NOT EXISTS (SELECT FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
                               AND NOT has_column_privilege(owner_id,c.oid,a.attname,'SELECT'))
               AND has_column_privilege(owner_id,c.oid,col,'UPDATE')
               AND NOT has_table_privilege(owner_id,c.oid,'UPDATE')))
       OR EXISTS (SELECT FROM pg_catalog.pg_default_acl a CROSS JOIN LATERAL aclexplode(a.defaclacl) x
            WHERE a.defaclrole IN (owner_id,session_user::regrole::oid) AND a.defaclnamespace=0
              AND a.defaclobjtype IN ('r','f','n') AND x.grantee<>a.defaclrole
              AND NOT (a.defaclobjtype='f' AND x.grantee=0 AND x.privilege_type='EXECUTE' AND NOT x.is_grantable))
    THEN RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='PREAL_INSTALL_PREDECESSOR_INVALID';
    END IF;
END;
$install$;

CREATE ROLE o20_host_relay LOGIN NOINHERIT NOSUPERUSER NOCREATEROLE NOCREATEDB NOREPLICATION NOBYPASSRLS PASSWORD NULL;
CREATE ROLE o20_job_recovery LOGIN NOINHERIT NOSUPERUSER NOCREATEROLE NOCREATEDB NOREPLICATION NOBYPASSRLS PASSWORD NULL;
CREATE SCHEMA o20_f_runtime;
REVOKE ALL ON SCHEMA o20_f_runtime FROM PUBLIC, o20_host_relay, o20_job_recovery;

CREATE TABLE o20_f_runtime.install_ledger (
    installation_id uuid NOT NULL CHECK (installation_id <> '00000000-0000-0000-0000-000000000000'::uuid),
    ledger_id uuid NOT NULL CHECK (ledger_id <> '00000000-0000-0000-0000-000000000000'::uuid),
    tenant_id uuid NOT NULL CHECK (tenant_id <> '00000000-0000-0000-0000-000000000000'::uuid),
    cluster_system_identifier bigint NOT NULL,
    database_oid oid NOT NULL CHECK (database_oid <> 0),
    database_name name NOT NULL CHECK (database_name <> ''),
    installer_oid oid NOT NULL CHECK (installer_oid <> 0),
    installer_name name NOT NULL CHECK (installer_name <> ''),
    relay_oid oid NOT NULL CHECK (relay_oid <> 0),
    relay_name name NOT NULL CHECK (relay_name = 'o20_host_relay'),
    reader_oid oid NOT NULL CHECK (reader_oid <> 0),
    reader_name name NOT NULL CHECK (reader_name = 'o20_job_recovery'),
    workspace_scope bytea NOT NULL CHECK (octet_length(workspace_scope) = 32),
    database_slot bytea NOT NULL CHECK (octet_length(database_slot) = 32),
    profile text NOT NULL CHECK (profile ~ '^DAYU_PRODUCTION_V[0-9]+$'),
    registered_at timestamptz NOT NULL CHECK (isfinite(registered_at)),
    PRIMARY KEY (tenant_id),
    UNIQUE (ledger_id),
    UNIQUE (tenant_id, ledger_id),
    CHECK (installer_oid <> relay_oid AND installer_oid <> reader_oid AND relay_oid <> reader_oid)
);

CREATE TABLE o20_f_runtime.admissions (
    tenant_id uuid NOT NULL CHECK (tenant_id <> '00000000-0000-0000-0000-000000000000'::uuid),
    ledger_id uuid NOT NULL CHECK (ledger_id <> '00000000-0000-0000-0000-000000000000'::uuid),
    admission_id uuid NOT NULL CHECK (admission_id <> '00000000-0000-0000-0000-000000000000'::uuid),
    generation bigint NOT NULL CHECK (generation > 0),
    previous_id uuid CHECK (previous_id <> '00000000-0000-0000-0000-000000000000'::uuid),
    bootstrap_sha bytea NOT NULL CHECK (octet_length(bootstrap_sha) = 32),
    broker_build_sha bytea NOT NULL CHECK (octet_length(broker_build_sha) = 32),
    "activation_M" bytea NOT NULL CHECK (octet_length("activation_M") = 32),
    db_observation bytea NOT NULL CHECK (octet_length(db_observation) = 32),
    catalog_sha bytea NOT NULL CHECK (octet_length(catalog_sha) = 32),
    fence_device bigint NOT NULL CHECK (fence_device >= 0),
    fence_inode bigint NOT NULL CHECK (fence_inode > 0),
    schema_version integer NOT NULL CHECK (schema_version > 0),
    bitmap smallint NOT NULL CHECK (bitmap = 3),
    floor_ordinal bigint NOT NULL CHECK (floor_ordinal > 0),
    floor_head bytea NOT NULL CHECK (octet_length(floor_head) = 32),
    defining_ordinal bigint NOT NULL CHECK (defining_ordinal = 3),
    defining_receipt bytea NOT NULL CHECK (octet_length(defining_receipt) = 32),
    registered_at timestamptz NOT NULL CHECK (isfinite(registered_at)),
    PRIMARY KEY (admission_id),
    UNIQUE (tenant_id, ledger_id, admission_id),
    UNIQUE (ledger_id, generation),
    UNIQUE NULLS NOT DISTINCT (ledger_id, previous_id),
    CHECK ((generation = 1) = (previous_id IS NULL) AND previous_id IS DISTINCT FROM admission_id),
    FOREIGN KEY (tenant_id, ledger_id) REFERENCES o20_f_runtime.install_ledger (tenant_id, ledger_id) MATCH FULL ON UPDATE RESTRICT ON DELETE RESTRICT NOT DEFERRABLE,
    FOREIGN KEY (tenant_id, ledger_id, previous_id) REFERENCES o20_f_runtime.admissions (tenant_id, ledger_id, admission_id) MATCH SIMPLE ON UPDATE RESTRICT ON DELETE RESTRICT NOT DEFERRABLE
);

CREATE TABLE o20_f_runtime.admission_ends (
    tenant_id uuid NOT NULL CHECK (tenant_id <> '00000000-0000-0000-0000-000000000000'::uuid),
    ledger_id uuid NOT NULL CHECK (ledger_id <> '00000000-0000-0000-0000-000000000000'::uuid),
    admission_id uuid NOT NULL CHECK (admission_id <> '00000000-0000-0000-0000-000000000000'::uuid),
    reason text NOT NULL CHECK (reason IN ('REPLACED', 'STOPPED', 'CONTINUITY_LOST')),
    ended_at timestamptz NOT NULL CHECK (isfinite(ended_at)),
    PRIMARY KEY (admission_id),
    FOREIGN KEY (tenant_id, ledger_id, admission_id) REFERENCES o20_f_runtime.admissions (tenant_id, ledger_id, admission_id) MATCH FULL ON UPDATE RESTRICT ON DELETE RESTRICT NOT DEFERRABLE
);

CREATE TABLE o20_f_runtime.recovery_scopes (
    tenant_id uuid NOT NULL CHECK (tenant_id <> '00000000-0000-0000-0000-000000000000'::uuid),
    ledger_id uuid NOT NULL CHECK (ledger_id <> '00000000-0000-0000-0000-000000000000'::uuid),
    reader_oid oid NOT NULL CHECK (reader_oid <> 0),
    job_run_id uuid NOT NULL CHECK (job_run_id <> '00000000-0000-0000-0000-000000000000'::uuid),
    invocation_id uuid NOT NULL CHECK (invocation_id <> '00000000-0000-0000-0000-000000000000'::uuid),
    invocation_version bigint NOT NULL CHECK (invocation_version > 0),
    intent_sha bytea NOT NULL CHECK (octet_length(intent_sha) = 32),
    source_admission_id uuid NOT NULL CHECK (source_admission_id <> '00000000-0000-0000-0000-000000000000'::uuid),
    granted_at timestamptz NOT NULL CHECK (isfinite(granted_at)),
    PRIMARY KEY (tenant_id, job_run_id, invocation_id, invocation_version, intent_sha),
    UNIQUE (tenant_id, ledger_id, reader_oid, job_run_id, invocation_id, invocation_version, intent_sha),
    FOREIGN KEY (tenant_id, ledger_id, source_admission_id) REFERENCES o20_f_runtime.admissions (tenant_id, ledger_id, admission_id) MATCH FULL ON UPDATE RESTRICT ON DELETE RESTRICT NOT DEFERRABLE
);

CREATE TABLE o20_f_runtime.recovery_revocations (
    tenant_id uuid NOT NULL CHECK (tenant_id <> '00000000-0000-0000-0000-000000000000'::uuid),
    ledger_id uuid NOT NULL CHECK (ledger_id <> '00000000-0000-0000-0000-000000000000'::uuid),
    reader_oid oid NOT NULL CHECK (reader_oid <> 0),
    job_run_id uuid NOT NULL CHECK (job_run_id <> '00000000-0000-0000-0000-000000000000'::uuid),
    invocation_id uuid NOT NULL CHECK (invocation_id <> '00000000-0000-0000-0000-000000000000'::uuid),
    invocation_version bigint NOT NULL CHECK (invocation_version > 0),
    intent_sha bytea NOT NULL CHECK (octet_length(intent_sha) = 32),
    revoked_at timestamptz NOT NULL CHECK (isfinite(revoked_at)),
    PRIMARY KEY (tenant_id, ledger_id, reader_oid, job_run_id, invocation_id, invocation_version, intent_sha),
    FOREIGN KEY (tenant_id, ledger_id, reader_oid, job_run_id, invocation_id, invocation_version, intent_sha) REFERENCES o20_f_runtime.recovery_scopes (tenant_id, ledger_id, reader_oid, job_run_id, invocation_id, invocation_version, intent_sha) MATCH FULL ON UPDATE RESTRICT ON DELETE RESTRICT NOT DEFERRABLE
);

CREATE FUNCTION o20_f_runtime.reject_change_v1() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path=pg_catalog AS $reject$
BEGIN
    RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='PREAL_IMMUTABLE';
END;
$reject$;

ALTER TABLE o20_f_runtime.install_ledger ENABLE ROW LEVEL SECURITY;
ALTER TABLE o20_f_runtime.install_ledger FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_read ON o20_f_runtime.install_ledger FOR SELECT TO dayu_platform_function_owner
    USING (tenant_id = nullif(current_setting('app.tenant_id',true),'')::uuid);
CREATE TRIGGER deny_change BEFORE UPDATE OR DELETE ON o20_f_runtime.install_ledger
    FOR EACH ROW EXECUTE FUNCTION o20_f_runtime.reject_change_v1();
CREATE TRIGGER deny_truncate BEFORE TRUNCATE ON o20_f_runtime.install_ledger
    FOR EACH STATEMENT EXECUTE FUNCTION o20_f_runtime.reject_change_v1();
ALTER TABLE o20_f_runtime.install_ledger ENABLE ALWAYS TRIGGER deny_change;
ALTER TABLE o20_f_runtime.install_ledger ENABLE ALWAYS TRIGGER deny_truncate;

ALTER TABLE o20_f_runtime.admissions ENABLE ROW LEVEL SECURITY;
ALTER TABLE o20_f_runtime.admissions FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_read ON o20_f_runtime.admissions FOR SELECT TO dayu_platform_function_owner
    USING (tenant_id = nullif(current_setting('app.tenant_id',true),'')::uuid);
CREATE TRIGGER deny_change BEFORE UPDATE OR DELETE ON o20_f_runtime.admissions
    FOR EACH ROW EXECUTE FUNCTION o20_f_runtime.reject_change_v1();
CREATE TRIGGER deny_truncate BEFORE TRUNCATE ON o20_f_runtime.admissions
    FOR EACH STATEMENT EXECUTE FUNCTION o20_f_runtime.reject_change_v1();
ALTER TABLE o20_f_runtime.admissions ENABLE ALWAYS TRIGGER deny_change;
ALTER TABLE o20_f_runtime.admissions ENABLE ALWAYS TRIGGER deny_truncate;

ALTER TABLE o20_f_runtime.admission_ends ENABLE ROW LEVEL SECURITY;
ALTER TABLE o20_f_runtime.admission_ends FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_read ON o20_f_runtime.admission_ends FOR SELECT TO dayu_platform_function_owner
    USING (tenant_id = nullif(current_setting('app.tenant_id',true),'')::uuid);
CREATE TRIGGER deny_change BEFORE UPDATE OR DELETE ON o20_f_runtime.admission_ends
    FOR EACH ROW EXECUTE FUNCTION o20_f_runtime.reject_change_v1();
CREATE TRIGGER deny_truncate BEFORE TRUNCATE ON o20_f_runtime.admission_ends
    FOR EACH STATEMENT EXECUTE FUNCTION o20_f_runtime.reject_change_v1();
ALTER TABLE o20_f_runtime.admission_ends ENABLE ALWAYS TRIGGER deny_change;
ALTER TABLE o20_f_runtime.admission_ends ENABLE ALWAYS TRIGGER deny_truncate;

ALTER TABLE o20_f_runtime.recovery_scopes ENABLE ROW LEVEL SECURITY;
ALTER TABLE o20_f_runtime.recovery_scopes FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_read ON o20_f_runtime.recovery_scopes FOR SELECT TO dayu_platform_function_owner
    USING (tenant_id = nullif(current_setting('app.tenant_id',true),'')::uuid);
CREATE TRIGGER deny_change BEFORE UPDATE OR DELETE ON o20_f_runtime.recovery_scopes
    FOR EACH ROW EXECUTE FUNCTION o20_f_runtime.reject_change_v1();
CREATE TRIGGER deny_truncate BEFORE TRUNCATE ON o20_f_runtime.recovery_scopes
    FOR EACH STATEMENT EXECUTE FUNCTION o20_f_runtime.reject_change_v1();
ALTER TABLE o20_f_runtime.recovery_scopes ENABLE ALWAYS TRIGGER deny_change;
ALTER TABLE o20_f_runtime.recovery_scopes ENABLE ALWAYS TRIGGER deny_truncate;

ALTER TABLE o20_f_runtime.recovery_revocations ENABLE ROW LEVEL SECURITY;
ALTER TABLE o20_f_runtime.recovery_revocations FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_read ON o20_f_runtime.recovery_revocations FOR SELECT TO dayu_platform_function_owner
    USING (tenant_id = nullif(current_setting('app.tenant_id',true),'')::uuid);
CREATE TRIGGER deny_change BEFORE UPDATE OR DELETE ON o20_f_runtime.recovery_revocations
    FOR EACH ROW EXECUTE FUNCTION o20_f_runtime.reject_change_v1();
CREATE TRIGGER deny_truncate BEFORE TRUNCATE ON o20_f_runtime.recovery_revocations
    FOR EACH STATEMENT EXECUTE FUNCTION o20_f_runtime.reject_change_v1();
ALTER TABLE o20_f_runtime.recovery_revocations ENABLE ALWAYS TRIGGER deny_change;
ALTER TABLE o20_f_runtime.recovery_revocations ENABLE ALWAYS TRIGGER deny_truncate;

CREATE POLICY tenant_lock ON o20_f_runtime.install_ledger FOR UPDATE TO dayu_platform_function_owner
    USING (tenant_id = nullif(current_setting('app.tenant_id',true),'')::uuid) WITH CHECK (false);

CREATE FUNCTION o20_f_runtime._read_registration_v1(p_tenant uuid, p_job uuid, p_invocation uuid, p_version bigint, p_intent bytea)
RETURNS TABLE (installation_id uuid, ledger_id uuid, source_admission_id uuid, generation bigint, admission_ended boolean,
    tenant_id uuid, job_run_id uuid, invocation_id uuid, invocation_version bigint, intent_sha bytea)
LANGUAGE sql STABLE SECURITY INVOKER PARALLEL UNSAFE SET search_path=pg_catalog,dayu_platform SET row_security=on
AS $scope$
    SELECT l.installation_id,l.ledger_id,a.admission_id,a.generation,e.admission_id IS NOT NULL,
           g.tenant_id,g.job_run_id,g.invocation_id,g.invocation_version,g.intent_sha
    FROM o20_f_runtime.install_ledger l
    JOIN pg_catalog.pg_database d ON (d.oid,d.datname)=(l.database_oid,l.database_name)
    JOIN pg_catalog.pg_roles r ON (r.oid,r.rolname)=(l.reader_oid,l.reader_name)
    JOIN pg_catalog.pg_roles relay ON (relay.oid,relay.rolname)=(l.relay_oid,l.relay_name)
    JOIN o20_f_runtime.recovery_scopes g ON (g.tenant_id,g.ledger_id,g.reader_oid)=(l.tenant_id,l.ledger_id,r.oid)
    JOIN o20_f_runtime.admissions a ON (a.tenant_id,a.ledger_id,a.admission_id)=(g.tenant_id,g.ledger_id,g.source_admission_id)
    LEFT JOIN o20_f_runtime.admission_ends e ON (e.tenant_id,e.ledger_id,e.admission_id)=(a.tenant_id,a.ledger_id,a.admission_id)
    WHERE d.datname=current_database() AND r.rolname=session_user AND r.rolname='o20_job_recovery' AND r.rolcanlogin
           AND NOT (r.rolsuper OR r.rolinherit OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication OR r.rolbypassrls)
      AND relay.rolcanlogin AND NOT (relay.rolsuper OR relay.rolinherit OR relay.rolcreaterole OR relay.rolcreatedb
                                    OR relay.rolreplication OR relay.rolbypassrls)
      AND NOT EXISTS (SELECT FROM pg_catalog.pg_auth_members m WHERE m.roleid IN (r.oid,relay.oid) OR m.member IN (r.oid,relay.oid))
      AND (g.tenant_id,g.job_run_id,g.invocation_id,g.invocation_version,g.intent_sha)=(p_tenant,p_job,p_invocation,p_version,p_intent)
      AND NOT EXISTS (SELECT FROM o20_f_runtime.recovery_revocations v WHERE
           (v.tenant_id,v.ledger_id,v.reader_oid,v.job_run_id,v.invocation_id,v.invocation_version,v.intent_sha)
           =(g.tenant_id,g.ledger_id,g.reader_oid,g.job_run_id,g.invocation_id,g.invocation_version,g.intent_sha));
$scope$;

CREATE FUNCTION o20_f_runtime.lock_recovery_registration_v1(p_tenant uuid, p_job uuid, p_invocation uuid, p_version bigint, p_intent bytea)
RETURNS TABLE (installation_id uuid, ledger_id uuid, source_admission_id uuid, generation bigint, admission_ended boolean,
    tenant_id uuid, job_run_id uuid, invocation_id uuid, invocation_version bigint, intent_sha bytea, observed_q29_state text, observed_q29_row_version bigint)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER PARALLEL UNSAFE CALLED ON NULL INPUT
SET search_path=pg_catalog,dayu_platform SET row_security=on
AS $reader$
DECLARE
    scope_row record;
    route dayu_platform.agent_research_invocations%ROWTYPE;
    arc dayu_platform.agent_run_correlations%ROWTYPE;
    account_row dayu_platform.model_budget_accounts%ROWTYPE;
    reservation_id_seen uuid;
    locked_route dayu_platform.agent_research_invocations%ROWTYPE;
    safe_message text;
BEGIN
    IF p_tenant IS NULL OR p_job IS NULL OR p_invocation IS NULL
       OR '00000000-0000-0000-0000-000000000000'::uuid IN (p_tenant,p_job,p_invocation)
       OR p_version IS NULL OR p_version<1 OR octet_length(p_intent) IS DISTINCT FROM 32 THEN
        RAISE EXCEPTION USING ERRCODE='22023', MESSAGE='PREAL_INPUT_INVALID';
    END IF;
    IF current_user<>'dayu_platform_function_owner' OR session_user<>'o20_job_recovery'
       OR current_setting('role')<>'none' OR pg_my_temp_schema()<>0 OR current_setting('session_replication_role')<>'origin'
       OR NOT EXISTS (SELECT FROM pg_catalog.pg_roles r WHERE r.rolname=session_user AND r.rolname='o20_job_recovery' AND r.rolcanlogin
           AND NOT (r.rolsuper OR r.rolinherit OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication OR r.rolbypassrls)
               AND NOT EXISTS (SELECT FROM pg_catalog.pg_auth_members m WHERE r.oid IN (m.member,m.roleid))) THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='PREAL_SCOPE_DENIED';
    END IF;
    BEGIN
        IF nullif(current_setting('app.tenant_id',true),'')::uuid IS DISTINCT FROM p_tenant THEN
            RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='PREAL_SCOPE_DENIED';
        END IF;
    EXCEPTION WHEN invalid_text_representation THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='PREAL_SCOPE_DENIED';
    END;
    IF current_setting('transaction_isolation')<>'read committed'
       OR current_setting('transaction_read_only')<>'off' THEN
        RAISE EXCEPTION USING ERRCODE='25001', MESSAGE='PREAL_TX_MODE';
    END IF;
    PERFORM l.tenant_id FROM o20_f_runtime.install_ledger l JOIN pg_catalog.pg_database d
        ON (l.database_oid,l.database_name)=(d.oid,d.datname)
    WHERE d.datname=current_database() AND l.tenant_id=p_tenant
        AND (l.reader_oid,l.reader_name)=(session_user::regrole::oid,session_user) FOR SHARE OF l;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='PREAL_SCOPE_DENIED'; END IF;
    SELECT g.* INTO scope_row FROM o20_f_runtime._read_registration_v1(p_tenant,p_job,p_invocation,p_version,p_intent) g;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='PREAL_SCOPE_DENIED'; END IF;
    SELECT i.* INTO STRICT route FROM dayu_platform.agent_research_invocations i
    WHERE (i.tenant_id,i.job_run_id,i.invocation_id,i.invocation_version,i.intent_sha256)
        =(p_tenant,p_job,p_invocation,p_version,encode(p_intent,'hex')) AND i.role='PRIMARY';
    BEGIN
        SELECT c.* INTO STRICT arc FROM dayu_platform.reconcile_agent_run_correlation_v2(p_tenant,p_job) c
        WHERE (c.tenant_id,c.job_run_id,c.id,c.original_invocation_attempt_id,c.original_invocation_attempt_fence,
               c.original_invocation_attempt_token_sha256)=(p_tenant,p_job,route.correlation_id,
               route.original_invocation_attempt_id,route.original_invocation_attempt_fence,route.original_invocation_attempt_token_sha256);
    EXCEPTION WHEN SQLSTATE 'P0001' THEN
        GET STACKED DIAGNOSTICS safe_message=MESSAGE_TEXT;
        IF safe_message COLLATE pg_catalog."C" IN ('JOB_NOT_FOUND','AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID',
                                                  'AGENT_CORRELATION_ACTIVE_AUTHORITY_AMBIGUOUS') THEN
            RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='PREAL_SOURCE_INTEGRITY';
        END IF;
        RAISE;
    END;
    SELECT a.* INTO STRICT account_row FROM dayu_platform.model_budget_accounts a
    WHERE (a.tenant_id,a.budget_account_id,a.budget_account_version,a.period_start,a.period_end,a.currency,a.budget_policy_sha256)
        =(route.tenant_id,route.budget_account_id,route.budget_account_version,route.period_start,route.period_end,route.currency,route.budget_policy_sha256) FOR SHARE OF a;
    SELECT r.reservation_id INTO STRICT reservation_id_seen FROM dayu_platform.model_budget_reservations r
    WHERE (r.tenant_id,r.budget_account_id,r.budget_account_version,r.period_start,r.period_end,r.currency,r.budget_policy_sha256,
           r.reservation_id,r.reservation_fingerprint,r.budget_subject_id,r.budget_subject_version,r.budget_subject_sha256)
        =(account_row.tenant_id,account_row.budget_account_id,account_row.budget_account_version,account_row.period_start,
          account_row.period_end,account_row.currency,account_row.budget_policy_sha256,route.reservation_id,route.reservation_fingerprint,
          route.budget_subject_id,route.budget_subject_version,route.budget_subject_sha256) FOR SHARE OF r;
    SELECT i.* INTO STRICT locked_route FROM dayu_platform.agent_research_invocations i
    WHERE (i.tenant_id,i.job_run_id,i.correlation_id,i.invocation_id,i.invocation_version,i.intent_sha256)
        =(p_tenant,p_job,route.correlation_id,p_invocation,p_version,encode(p_intent,'hex')) FOR UPDATE OF i;
    IF locked_route IS DISTINCT FROM route THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='PREAL_SOURCE_INTEGRITY';
    END IF;
    IF (route.reserved_host_run_id COLLATE pg_catalog."C",route.provider_billing_account_id,route.provider_account_version,
        route.provider_account_digest,route.route_digest,route.reservation_id) IS DISTINCT FROM
       (arc.reserved_host_run_id COLLATE pg_catalog."C",account_row.provider_billing_account_id,account_row.provider_account_version,
        account_row.provider_account_digest,account_row.route_digest,reservation_id_seen) THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='PREAL_SOURCE_INTEGRITY';
    END IF;
    RETURN QUERY SELECT scope_row.installation_id,scope_row.ledger_id,scope_row.source_admission_id,scope_row.generation,
        scope_row.admission_ended,scope_row.tenant_id,scope_row.job_run_id,scope_row.invocation_id,scope_row.invocation_version,
        scope_row.intent_sha,route.state::text,route.row_version::bigint;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='PREAL_SOURCE_INTEGRITY';
END;
$reader$;

CREATE FUNCTION o20_f_runtime.snapshot_recovery_registration_v1(p_tenant uuid, p_job uuid, p_invocation uuid, p_version bigint, p_intent bytea)
RETURNS TABLE (installation_id uuid, ledger_id uuid, source_admission_id uuid, generation bigint, admission_ended boolean,
    tenant_id uuid, job_run_id uuid, invocation_id uuid, invocation_version bigint, intent_sha bytea, observed_q29_state text, observed_q29_row_version bigint)
LANGUAGE plpgsql STABLE SECURITY DEFINER PARALLEL UNSAFE CALLED ON NULL INPUT
SET search_path=pg_catalog,dayu_platform SET row_security=on
AS $reader$
DECLARE
    scope_row record;
    route dayu_platform.agent_research_invocations%ROWTYPE;
    arc dayu_platform.agent_run_correlations%ROWTYPE;
    account_row dayu_platform.model_budget_accounts%ROWTYPE;
    reservation_id_seen uuid;
BEGIN
    IF p_tenant IS NULL OR p_job IS NULL OR p_invocation IS NULL
       OR '00000000-0000-0000-0000-000000000000'::uuid IN (p_tenant,p_job,p_invocation)
       OR p_version IS NULL OR p_version<1 OR octet_length(p_intent) IS DISTINCT FROM 32 THEN
        RAISE EXCEPTION USING ERRCODE='22023', MESSAGE='PREAL_INPUT_INVALID';
    END IF;
    IF current_user<>'dayu_platform_function_owner' OR session_user<>'o20_job_recovery'
       OR current_setting('role')<>'none' OR pg_my_temp_schema()<>0 OR current_setting('session_replication_role')<>'origin'
       OR NOT EXISTS (SELECT FROM pg_catalog.pg_roles r WHERE r.rolname=session_user AND r.rolname='o20_job_recovery' AND r.rolcanlogin
           AND NOT (r.rolsuper OR r.rolinherit OR r.rolcreaterole OR r.rolcreatedb OR r.rolreplication OR r.rolbypassrls)
               AND NOT EXISTS (SELECT FROM pg_catalog.pg_auth_members m WHERE r.oid IN (m.member,m.roleid))) THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='PREAL_SCOPE_DENIED';
    END IF;
    BEGIN
        IF nullif(current_setting('app.tenant_id',true),'')::uuid IS DISTINCT FROM p_tenant THEN
            RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='PREAL_SCOPE_DENIED';
        END IF;
    EXCEPTION WHEN invalid_text_representation THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='PREAL_SCOPE_DENIED';
    END;
    IF current_setting('transaction_isolation')<>'repeatable read'
       OR current_setting('transaction_read_only')<>'on' THEN
        RAISE EXCEPTION USING ERRCODE='25001', MESSAGE='PREAL_TX_MODE';
    END IF;
    SELECT g.* INTO scope_row FROM o20_f_runtime._read_registration_v1(p_tenant,p_job,p_invocation,p_version,p_intent) g;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='PREAL_SCOPE_DENIED'; END IF;
    SELECT i.* INTO STRICT route FROM dayu_platform.agent_research_invocations i
    WHERE (i.tenant_id,i.job_run_id,i.invocation_id,i.invocation_version,i.intent_sha256)
        =(p_tenant,p_job,p_invocation,p_version,encode(p_intent,'hex')) AND i.role='PRIMARY';
    SELECT c.* INTO STRICT arc FROM dayu_platform.agent_run_correlations c
    WHERE (c.tenant_id,c.job_run_id,c.id,c.original_invocation_attempt_id,c.original_invocation_attempt_fence,
           c.original_invocation_attempt_token_sha256)=(p_tenant,p_job,route.correlation_id,
           route.original_invocation_attempt_id,route.original_invocation_attempt_fence,route.original_invocation_attempt_token_sha256);
    SELECT a.* INTO STRICT account_row FROM dayu_platform.model_budget_accounts a
    WHERE (a.tenant_id,a.budget_account_id,a.budget_account_version,a.period_start,a.period_end,a.currency,a.budget_policy_sha256)
        =(route.tenant_id,route.budget_account_id,route.budget_account_version,route.period_start,route.period_end,route.currency,route.budget_policy_sha256);
    SELECT r.reservation_id INTO STRICT reservation_id_seen FROM dayu_platform.model_budget_reservations r
    WHERE (r.tenant_id,r.budget_account_id,r.budget_account_version,r.period_start,r.period_end,r.currency,r.budget_policy_sha256,
           r.reservation_id,r.reservation_fingerprint,r.budget_subject_id,r.budget_subject_version,r.budget_subject_sha256)
        =(account_row.tenant_id,account_row.budget_account_id,account_row.budget_account_version,account_row.period_start,
          account_row.period_end,account_row.currency,account_row.budget_policy_sha256,route.reservation_id,route.reservation_fingerprint,
          route.budget_subject_id,route.budget_subject_version,route.budget_subject_sha256);
    IF (route.reserved_host_run_id COLLATE pg_catalog."C",route.provider_billing_account_id,route.provider_account_version,
        route.provider_account_digest,route.route_digest,route.reservation_id) IS DISTINCT FROM
       (arc.reserved_host_run_id COLLATE pg_catalog."C",account_row.provider_billing_account_id,account_row.provider_account_version,
        account_row.provider_account_digest,account_row.route_digest,reservation_id_seen) THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='PREAL_SOURCE_INTEGRITY';
    END IF;
    RETURN QUERY SELECT scope_row.installation_id,scope_row.ledger_id,scope_row.source_admission_id,scope_row.generation,
        scope_row.admission_ended,scope_row.tenant_id,scope_row.job_run_id,scope_row.invocation_id,scope_row.invocation_version,
        scope_row.intent_sha,route.state::text,route.row_version::bigint;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='PREAL_SOURCE_INTEGRITY';
END;
$reader$;

ALTER FUNCTION o20_f_runtime._read_registration_v1(uuid,uuid,uuid,bigint,bytea) OWNER TO dayu_platform_function_owner;

ALTER FUNCTION o20_f_runtime.lock_recovery_registration_v1(uuid,uuid,uuid,bigint,bytea) OWNER TO dayu_platform_function_owner;

ALTER FUNCTION o20_f_runtime.snapshot_recovery_registration_v1(uuid,uuid,uuid,bigint,bytea) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION o20_f_runtime.reject_change_v1() FROM PUBLIC, o20_host_relay, o20_job_recovery;
REVOKE ALL ON FUNCTION o20_f_runtime._read_registration_v1(uuid,uuid,uuid,bigint,bytea) FROM PUBLIC, o20_host_relay, o20_job_recovery;
REVOKE ALL ON FUNCTION o20_f_runtime.lock_recovery_registration_v1(uuid,uuid,uuid,bigint,bytea) FROM PUBLIC, o20_host_relay, o20_job_recovery;
REVOKE ALL ON FUNCTION o20_f_runtime.snapshot_recovery_registration_v1(uuid,uuid,uuid,bigint,bytea) FROM PUBLIC, o20_host_relay, o20_job_recovery;
REVOKE ALL ON ALL TABLES IN SCHEMA o20_f_runtime FROM PUBLIC, o20_host_relay, o20_job_recovery;
GRANT USAGE ON SCHEMA o20_f_runtime TO dayu_platform_function_owner, o20_job_recovery;
GRANT SELECT ON ALL TABLES IN SCHEMA o20_f_runtime TO dayu_platform_function_owner;
GRANT UPDATE (tenant_id) ON o20_f_runtime.install_ledger TO dayu_platform_function_owner;
GRANT EXECUTE ON FUNCTION o20_f_runtime.lock_recovery_registration_v1(uuid,uuid,uuid,bigint,bytea),
    o20_f_runtime.snapshot_recovery_registration_v1(uuid,uuid,uuid,bigint,bytea) TO o20_job_recovery;

DO $isolation$
BEGIN
    IF EXISTS (SELECT FROM pg_catalog.pg_roles r WHERE r.rolname IN ('o20_host_relay','o20_job_recovery')
       AND (NOT has_database_privilege(r.oid,current_database(),'CONNECT') OR has_database_privilege(r.oid,current_database(),'CREATE')
         OR EXISTS (SELECT FROM pg_catalog.pg_namespace n WHERE has_schema_privilege(r.oid,n.oid,'CREATE'))
         OR EXISTS (SELECT FROM pg_catalog.pg_auth_members m WHERE r.oid IN (m.member,m.roleid))
         -- 原业务 schema 的访问权按角色 OID 计算，包含 PUBLIC 与实际继承的授权。
         OR EXISTS (SELECT FROM pg_catalog.pg_namespace n
                    WHERE starts_with(n.nspname::text,'dayu_') AND has_schema_privilege(r.oid,n.oid,'USAGE'))
         OR EXISTS (
             SELECT FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
             WHERE starts_with(n.nspname::text,'dayu_') AND c.relkind IN ('r','p','v','m','f','S')
               -- 即使角色当前缺少 schema USAGE 或命中 RLS，底层对象已有授权仍须拒绝安装。
               AND CASE WHEN c.relkind='S' THEN has_sequence_privilege(r.oid,c.oid,'USAGE,SELECT,UPDATE')
                   ELSE has_table_privilege(r.oid,c.oid,'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                     OR EXISTS (SELECT FROM pg_catalog.pg_attribute a
                                WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped
                                  AND has_column_privilege(r.oid,c.oid,a.attnum,'SELECT,INSERT,UPDATE,REFERENCES'))
                   END)
         OR EXISTS (SELECT FROM pg_catalog.pg_proc p JOIN pg_catalog.pg_namespace n ON n.oid=p.pronamespace
             WHERE n.nspname NOT IN ('pg_catalog','information_schema','o20_f_runtime') AND n.nspname NOT LIKE 'pg_toast%'
               AND has_schema_privilege(r.oid,n.oid,'USAGE') AND has_function_privilege(r.oid,p.oid,'EXECUTE')
               AND p.provolatile='v' AND p.prorettype<>'trigger'::regtype)))
    THEN RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='PREAL_INSTALL_ACL_INVALID';
    END IF;
END;
$isolation$;

