-- 私有五键复核沿用原 Job/attempt/lease 锁顺序及请求和 actor 校验。
-- 五键仅供同一语句内已用原始 token 认证的 producer 调用，不能单独证明 token 持有权。
CREATE FUNCTION dayu_shadow_execution._check_execution_claim_v1_internal(
    p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint,
    p_raw_lease_token text,p_verify_raw_token boolean
) RETURNS dayu_shadow_execution.shadow_execution_requests
LANGUAGE plpgsql VOLATILE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE j dayu_platform.job_runs%ROWTYPE; a dayu_platform.job_attempts%ROWTYPE;
 l dayu_platform.job_leases%ROWTYPE; d dayu_platform.job_definitions%ROWTYPE;
 q dayu_shadow_execution.shadow_execution_requests%ROWTYPE; au record;
BEGIN
 PERFORM dayu_shadow_execution._assert_application_v1(p_tenant);
 IF p_request IS NULL OR p_job IS NULL OR p_attempt IS NULL OR p_fence IS NULL OR p_fence<=0
 OR p_verify_raw_token IS NULL
 OR (p_verify_raw_token AND (p_raw_lease_token IS NULL OR p_raw_lease_token COLLATE pg_catalog."C" !~ '^[0-9a-f]{64}$')) THEN
  RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_CLAIM_LOST';
 END IF;
 SELECT x.* INTO j FROM dayu_platform.job_runs x WHERE x.tenant_id=p_tenant AND x.id=p_job FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_CLAIM_LOST'; END IF;
 SELECT x.* INTO a FROM dayu_platform.job_attempts x WHERE x.tenant_id=p_tenant AND x.id=p_attempt
 AND x.job_run_id=p_job AND x.fence=p_fence
 AND (NOT p_verify_raw_token OR
      x.lease_token_sha256=pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p_raw_lease_token,'UTF8')),'hex'))
 FOR UPDATE;
 IF NOT FOUND OR a.attempt_number IS DISTINCT FROM j.current_attempt_number OR a.state<>'leased' THEN
  RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_CLAIM_LOST'; END IF;
 SELECT x.* INTO l FROM dayu_platform.job_leases x WHERE x.tenant_id=p_tenant AND x.job_run_id=p_job
 AND x.attempt_id=p_attempt AND x.fence=p_fence AND x.token_sha256=a.lease_token_sha256 FOR UPDATE;
 IF NOT FOUND OR l.released_at IS NOT NULL THEN
  RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_CLAIM_LOST'; END IF;
 SELECT x.* INTO q FROM dayu_shadow_execution.shadow_execution_requests x WHERE x.tenant_id=p_tenant AND x.request_id=p_request;
 IF NOT FOUND OR q.job_run_id IS DISTINCT FROM p_job OR q.definition_id IS DISTINCT FROM j.definition_id
 OR q.request_record_sha256 IS DISTINCT FROM dayu_shadow_execution._request_hash_v1(q)
 OR j.payload_bytes IS DISTINCT FROM dayu_shadow_execution._request_payload_v1(q.request_id,q.proposal_id,q.proposal_version,q.proposal_sha256)
 OR j.payload_sha256 IS DISTINCT FROM q.job_payload_sha256 OR j.request_fingerprint IS DISTINCT FROM q.job_request_fingerprint
 OR j.original_available_at IS DISTINCT FROM q.available_at OR j.deadline_at IS DISTINCT FROM q.deadline_at
 OR j.idempotency_key IS DISTINCT FROM q.idempotency_key
 OR j.request_payload_schema_name IS DISTINCT FROM 'shadow_execution_request.v1'
 OR j.request_payload_schema_version IS DISTINCT FROM 1 THEN
  RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_REQUEST_PERSISTED_INVALID'; END IF;
 SELECT x.* INTO d FROM dayu_platform.job_definitions x WHERE x.tenant_id=p_tenant AND x.id=q.definition_id;
 IF NOT FOUND OR d.status<>'active' OR ROW(d.job_type,d.payload_schema_name,d.payload_schema_version,d.max_attempts,d.retry_base_seconds,d.retry_max_seconds,d.lease_duration_seconds)
 IS DISTINCT FROM ROW('investment.shadow.simulation.execute.v1'::varchar,'shadow_execution_request.v1'::varchar,1,3,1,5,30) THEN
  RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED'; END IF;
 SELECT * INTO STRICT au FROM dayu_shadow_execution._authorize_request_actor_v1(p_tenant,p_request);
 -- 续约只更新 attempt。历史 lease.expires_at 不能延长当前授权。
 IF a.lease_expires_at IS NULL OR a.lease_expires_at<=au.checked_at THEN
  RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_CLAIM_LOST'; END IF;
 IF j.cancel_requested_at IS NOT NULL OR j.state='cancel_requested' THEN
  RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_EXECUTION_CANCELLED'; END IF;
 IF j.state<>'leased' THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_CLAIM_LOST'; END IF;
 IF j.deadline_at<=au.checked_at THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_EXECUTION_DEADLINE'; END IF;
 RETURN q;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._recheck_locked_execution_claim_v1(
    p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint
) RETURNS dayu_shadow_execution.shadow_execution_requests
LANGUAGE plpgsql VOLATILE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform SET row_security=on SET TimeZone='UTC'
AS $body$
BEGIN
    RETURN dayu_shadow_execution._check_execution_claim_v1_internal(
        p_tenant,p_request,p_job,p_attempt,p_fence,NULL,false);
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._check_execution_claim_v1_internal(uuid,uuid,uuid,uuid,bigint,text,boolean)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._recheck_locked_execution_claim_v1(uuid,uuid,uuid,uuid,bigint)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._check_execution_claim_v1_internal(uuid,uuid,uuid,uuid,bigint,text,boolean),
    dayu_shadow_execution._recheck_locked_execution_claim_v1(uuid,uuid,uuid,uuid,bigint)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

-- 只替换已固定的私有六键入口。公开 execute_request_v1 仍沿原调用图认证原始 token。
DO $install$
DECLARE
    original pg_catalog.pg_proc%ROWTYPE;
    installed pg_catalog.pg_proc%ROWTYPE;
    owner_oid oid:='dayu_platform_function_owner'::pg_catalog.regrole;
    invalid constant text:='SHADOW_LATE_CLAIM_INSTALL_CONFLICT';
BEGIN
    IF CURRENT_USER<>SESSION_USER OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'none'
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles r WHERE r.rolname=SESSION_USER AND r.rolsuper)
       OR pg_catalog.current_setting('server_encoding')<>'UTF8' THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE=invalid;
    END IF;
    SELECT p.* INTO STRICT original FROM pg_catalog.pg_proc p
    WHERE p.oid=pg_catalog.to_regprocedure('dayu_shadow_execution._admit_execution_claim_v1(uuid,uuid,uuid,uuid,bigint,text)');
    IF original.proowner<>owner_oid OR NOT original.prosecdef OR original.provolatile<>'v' OR original.proretset
       OR original.proisstrict OR original.prokind<>'f' OR original.proparallel<>'u' OR original.pronargdefaults<>0
       OR original.prolang<>(SELECT oid FROM pg_catalog.pg_language WHERE lanname='plpgsql')
       OR original.prorettype<>'dayu_shadow_execution.shadow_execution_requests'::pg_catalog.regtype
       OR original.proconfig IS DISTINCT FROM ARRAY[
           'search_path=pg_catalog, dayu_shadow_execution, dayu_platform','row_security=on','TimeZone=UTC']
       OR pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(original.prosrc,'UTF8')),'hex')
          <>'ddc0a6baf2200aa64351c18659a4361492ef9cc772af50c69c75ec3732fd6b5a'
       OR EXISTS (
           SELECT 1 FROM pg_catalog.aclexplode(COALESCE(original.proacl,pg_catalog.acldefault('f',owner_oid))) a
           WHERE a.privilege_type='EXECUTE' AND a.grantee<>owner_oid
       ) THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE=invalid;
    END IF;

    EXECUTE pg_catalog.replace(pg_catalog.pg_get_functiondef(original.oid),original.prosrc,$replacement$
BEGIN
    RETURN dayu_shadow_execution._check_execution_claim_v1_internal(
        p_tenant,p_request,p_job,p_attempt,p_fence,p_raw_lease_token,true);
END;
$replacement$);
    SELECT p.* INTO STRICT installed FROM pg_catalog.pg_proc p WHERE p.oid=original.oid;
    IF pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(installed.prosrc,'UTF8')),'hex')
          <>'3864ec2ee7777dfbd1cfc6f66fafa9907124feec6bf0c6c66548115026dd742a'
       OR (pg_catalog.to_jsonb(installed)-'prosrc') IS DISTINCT FROM (pg_catalog.to_jsonb(original)-'prosrc') THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE=invalid;
    END IF;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000', MESSAGE=invalid;
END;
$install$;
