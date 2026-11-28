-- Q32 受限来源入口，隔离候选。原 C1 查询复用原写入器的业务条件。
CREATE SCHEMA dayu_q32_source_candidate;
REVOKE ALL ON SCHEMA dayu_q32_source_candidate FROM PUBLIC;
CREATE TABLE dayu_q32_source_candidate.authorization (
    executor_oid oid NOT NULL, executor_name name NOT NULL, database_oid oid NOT NULL,
    tenant_id uuid NOT NULL, job_run_id uuid NOT NULL, invocation_id uuid NOT NULL,
    invocation_version bigint NOT NULL, intent_sha256 text NOT NULL,
    purpose text NOT NULL DEFAULT 'EXECUTE' CHECK (purpose IN ('APPROVE','EXECUTE')),
    PRIMARY KEY (executor_oid, database_oid, tenant_id, job_run_id, invocation_id, invocation_version, intent_sha256)
);
REVOKE ALL ON dayu_q32_source_candidate.authorization FROM PUBLIC;
GRANT USAGE ON SCHEMA dayu_q32_source_candidate TO dayu_platform_function_owner;
GRANT SELECT ON dayu_q32_source_candidate.authorization TO dayu_platform_function_owner;
GRANT UPDATE (executor_oid) ON dayu_q32_source_candidate.authorization TO dayu_platform_function_owner;

CREATE TYPE dayu_q32_source_candidate.outcome_v1 AS (
    tenant_id uuid,
    sink_key_sha256 char(64),
    job_run_id uuid,
    correlation_id uuid,
    reserved_host_run_id text,
    original_invocation_attempt_id uuid,
    original_invocation_attempt_fence bigint,
    original_invocation_attempt_token_sha256 char(64),
    completing_attempt_id uuid,
    completing_attempt_fence bigint,
    completing_attempt_token_sha256 char(64),
    host_outcome varchar(32),
    envelope_bytes bytea,
    envelope_sha256 char(64),
    result_schema_name varchar(96),
    result_schema_version integer,
    result_document_bytes bytea,
    result_document_sha256 char(64),
    committed_at timestamptz
);

CREATE FUNCTION dayu_q32_source_candidate.lock_source_v1(
    p_tenant uuid, p_job uuid, p_invocation uuid, p_version bigint, p_intent text
)
RETURNS TABLE (
    source_xact text, outcome dayu_q32_source_candidate.outcome_v1, source_binding_sha256 text,
    source_authority_sha256 text, source_usage_sha256 text
)
LANGUAGE plpgsql SECURITY DEFINER
SET search_path TO pg_catalog, pg_temp
SET row_security TO on
SET "app.tenant_id" TO ''
AS $source$
DECLARE
    v_xact text;
BEGIN
    IF current_user <> 'dayu_platform_function_owner' OR current_setting('role') <> 'none'
       OR NOT EXISTS (SELECT FROM pg_roles owner WHERE owner.rolname=current_user
            AND NOT (owner.rolcanlogin OR owner.rolsuper OR owner.rolinherit OR owner.rolcreatedb
                     OR owner.rolcreaterole OR owner.rolreplication OR owner.rolbypassrls))
       OR pg_my_temp_schema() <> 0 OR current_setting('session_replication_role') <> 'origin'
       OR current_setting('transaction_isolation') <> 'read committed'
       OR current_setting('transaction_read_only') <> 'off' THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='Q32_SOURCE_SCOPE_DENIED';
    END IF;

    PERFORM g.executor_oid
    FROM dayu_q32_source_candidate.authorization g
    JOIN pg_roles r ON (r.oid,r.rolname)=(g.executor_oid,g.executor_name)
    JOIN pg_database d ON d.oid=g.database_oid
    WHERE r.rolname=session_user AND d.datname=current_database()
      AND r.rolcanlogin AND NOT (r.rolsuper OR r.rolinherit OR r.rolcreatedb OR r.rolcreaterole
          OR r.rolreplication OR r.rolbypassrls)
      AND NOT EXISTS (SELECT FROM pg_auth_members m
          WHERE m.member IN (r.oid,current_user::regrole::oid) OR m.roleid IN (r.oid,current_user::regrole::oid))
      AND (g.tenant_id,g.job_run_id,g.invocation_id,g.invocation_version,g.intent_sha256)
          =(p_tenant,p_job,p_invocation,p_version,p_intent)
    FOR SHARE OF g;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='Q32_SOURCE_SCOPE_DENIED';
    END IF;

    PERFORM set_config('app.tenant_id',p_tenant::text,true);
    SELECT pg_current_xact_id()::text INTO v_xact
    FROM (SELECT i.invocation_id FROM dayu_platform.agent_research_invocations i
          WHERE (i.tenant_id,i.job_run_id,i.invocation_id,i.invocation_version,i.intent_sha256)
                =(p_tenant,p_job,p_invocation,p_version,p_intent)
          FOR UPDATE) AS locked;
    IF v_xact IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='Q32_SOURCE_CONFLICT';
    END IF;

    RETURN QUERY
SELECT v_xact, ROW(q.tenant_id, q.sink_key_sha256, q.job_run_id,
        q.correlation_id, q.reserved_host_run_id, q.original_invocation_attempt_id,
        q.original_invocation_attempt_fence, q.original_invocation_attempt_token_sha256, q.completing_attempt_id,
        q.completing_attempt_fence, q.completing_attempt_token_sha256, q.host_outcome,
        q.envelope_bytes, q.envelope_sha256, q.result_schema_name,
        q.result_schema_version, q.result_document_bytes, q.result_document_sha256,
        q.committed_at)::dayu_q32_source_candidate.outcome_v1, i.binding_fingerprint::text, i.send_authority_fingerprint::text,
           r.usage_observation_sha256::text
    FROM (SELECT tenant_id, invocation_id, invocation_version, intent_sha256, role, state, job_run_id, correlation_id, reserved_host_run_id, sink_key_sha256, binding_fingerprint, original_invocation_attempt_id, original_invocation_attempt_fence, original_invocation_attempt_token_sha256, send_authority_id, send_authority_fence, send_authority_issued_at, send_authority_expires_at, send_authority_request_fingerprint, send_authority_fingerprint, authority_sink_key_sha256, start_dispatch_version FROM dayu_platform.agent_research_invocations WHERE tenant_id=p_tenant AND invocation_id=p_invocation AND invocation_version=p_version AND intent_sha256=p_intent) i
    JOIN dayu_platform.agent_research_invocation_results r USING (tenant_id, invocation_id, invocation_version, intent_sha256)
    JOIN dayu_platform.agent_run_outcome_commits q ON (
        q.tenant_id,q.job_run_id,q.correlation_id,q.reserved_host_run_id,q.sink_key_sha256,
        q.original_invocation_attempt_id,q.original_invocation_attempt_fence,q.original_invocation_attempt_token_sha256,
        q.completing_attempt_id,q.envelope_sha256,q.result_document_sha256
    )=(i.tenant_id,i.job_run_id,i.correlation_id,i.reserved_host_run_id,i.sink_key_sha256,
        i.original_invocation_attempt_id,i.original_invocation_attempt_fence,i.original_invocation_attempt_token_sha256,
        r.completing_attempt_id,r.generic_envelope_sha256,r.generic_result_document_sha256)
    
    JOIN dayu_platform.agent_run_correlations a ON (
        a.tenant_id,a.job_run_id,a.id,a.reserved_host_run_id,a.original_invocation_attempt_id,
        a.original_invocation_attempt_fence,a.original_invocation_attempt_token_sha256,a.send_authority_id,
        a.send_authority_fence,a.send_authority_issued_at,a.send_authority_expires_at,a.send_authority_request_fingerprint,
        a.send_authority_fingerprint,a.sink_key_sha256,a.start_dispatch_version
    )=(i.tenant_id,i.job_run_id,i.correlation_id,i.reserved_host_run_id,i.original_invocation_attempt_id,
        i.original_invocation_attempt_fence,i.original_invocation_attempt_token_sha256,i.send_authority_id,
        i.send_authority_fence,i.send_authority_issued_at,i.send_authority_expires_at,i.send_authority_request_fingerprint,
        i.send_authority_fingerprint,i.authority_sink_key_sha256,i.start_dispatch_version)

    WHERE i.job_run_id=p_job AND i.role='PRIMARY' AND i.state IN ('SEND_AUTHORITY_CONSUMED','OUTCOME_COMMITTED')
      AND a.send_authority_state='CONSUMED' AND i.authority_sink_key_sha256=i.sink_key_sha256
      AND r.original_invocation_attempt_id=i.original_invocation_attempt_id AND r.sink_key_sha256=i.sink_key_sha256
      AND r.host_outcome='RESULT_COMMITTED' AND q.host_outcome=r.host_outcome AND r.result_bytes=q.result_document_bytes
      AND r.consumption_disposition='USABLE' AND pg_catalog.pg_current_xact_id_if_assigned()::text=v_xact
      AND (
    current_user='dayu_platform_function_owner'
    AND pg_catalog.current_setting('app.tenant_id',true)=CAST(p_tenant AS text)
    AND pg_catalog.current_setting('session_replication_role')='origin'
    AND pg_catalog.current_setting('transaction_read_only')='off'
    AND pg_catalog.current_setting('transaction_isolation')='read committed'
);

    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='Q32_SOURCE_CONFLICT';
    END IF;
END
$source$;
ALTER FUNCTION dayu_q32_source_candidate.lock_source_v1(uuid,uuid,uuid,bigint,text)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_q32_source_candidate.lock_source_v1(uuid,uuid,uuid,bigint,text) FROM PUBLIC;
