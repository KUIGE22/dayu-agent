-- 冻结 v6 后继候选，仅提取原 claim 准入并提供私有 BUY 读取。
-- 必须同事务安装于精确 v6 001–007、Job 权限及 BUY 人口候选之后。
-- 应用 execute 保留原 producer ABI、拒绝和结果校验；此文件不安装 producer。
CREATE FUNCTION dayu_shadow_execution._admit_execution_claim_v1(
 p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint,p_raw_lease_token text
) RETURNS dayu_shadow_execution.shadow_execution_requests
LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE j dayu_platform.job_runs%ROWTYPE; a dayu_platform.job_attempts%ROWTYPE;
 l dayu_platform.job_leases%ROWTYPE; d dayu_platform.job_definitions%ROWTYPE;
 q dayu_shadow_execution.shadow_execution_requests%ROWTYPE; au record;
BEGIN
 PERFORM dayu_shadow_execution._assert_application_v1(p_tenant);
 IF p_request IS NULL OR p_job IS NULL OR p_attempt IS NULL OR p_fence IS NULL OR p_fence<=0
 OR p_raw_lease_token IS NULL OR p_raw_lease_token COLLATE pg_catalog."C" !~ '^[0-9a-f]{64}$' THEN
  RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_CLAIM_LOST';
 END IF;
 SELECT x.* INTO j FROM dayu_platform.job_runs x WHERE x.tenant_id=p_tenant AND x.id=p_job FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_CLAIM_LOST'; END IF;
 SELECT x.* INTO a FROM dayu_platform.job_attempts x WHERE x.tenant_id=p_tenant AND x.id=p_attempt
 AND x.job_run_id=p_job AND x.fence=p_fence
 AND x.lease_token_sha256=pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p_raw_lease_token,'UTF8')),'hex') FOR UPDATE;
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
 -- 实际续约只更新 attempt；历史 lease.expires_at 不作为当前有效期。
 IF a.lease_expires_at IS NULL OR a.lease_expires_at<=au.checked_at THEN
  RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_CLAIM_LOST'; END IF;
 IF j.cancel_requested_at IS NOT NULL OR j.state='cancel_requested' THEN
  RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_EXECUTION_CANCELLED'; END IF;
 IF j.state<>'leased' THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_CLAIM_LOST'; END IF;
 IF j.deadline_at<=au.checked_at THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_EXECUTION_DEADLINE'; END IF;
 RETURN q;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._read_admitted_single_buy_v1(
 p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint,p_raw_lease_token text
) RETURNS TABLE (
 proposal dayu_platform.trade_proposals,
 line dayu_platform.trade_proposal_lines,
 risk dayu_platform.risk_verdicts
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform SET row_security=on SET TimeZone='UTC'
AS $body$
BEGIN
 PERFORM dayu_shadow_execution._admit_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence,p_raw_lease_token);
 RETURN QUERY SELECT source.proposal,source.line,source.risk
 FROM dayu_shadow_execution._read_single_buy_population_v1(p_tenant,p_request) AS source;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._admit_execution_claim_v1(uuid,uuid,uuid,uuid,bigint,text)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._read_admitted_single_buy_v1(uuid,uuid,uuid,uuid,bigint,text)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._admit_execution_claim_v1(uuid,uuid,uuid,uuid,bigint,text),
 dayu_shadow_execution._read_admitted_single_buy_v1(uuid,uuid,uuid,uuid,bigint,text)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE OR REPLACE FUNCTION dayu_shadow_execution.execute_request_v1(
 p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint,p_raw_lease_token text
) RETURNS dayu_shadow_execution.shadow_commit_result_v1
LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE q dayu_shadow_execution.shadow_execution_requests%ROWTYPE;
 cap oid; owner_id oid; c dayu_shadow_execution.shadow_commit_result_v1;
BEGIN
 q:=dayu_shadow_execution._admit_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence,p_raw_lease_token);
 cap:=pg_catalog.to_regprocedure('dayu_shadow_execution._produce_proposal_effects_v1(uuid,uuid,uuid,uuid,bigint)');
 SELECT oid INTO STRICT owner_id FROM pg_catalog.pg_roles WHERE rolname='dayu_platform_function_owner';
 IF cap IS NULL OR NOT EXISTS(SELECT 1 FROM pg_catalog.pg_proc x WHERE x.oid=cap AND x.proowner=owner_id
 AND x.provolatile='v' AND NOT x.proisstrict AND x.prosecdef AND NOT x.proretset
 AND x.prorettype='dayu_shadow_execution.shadow_commit_result_v1'::regtype
 AND x.proconfig @> ARRAY['search_path=pg_catalog, dayu_shadow_execution, dayu_platform','row_security=on','TimeZone=UTC'])
 OR pg_catalog.has_function_privilege('dayu_platform_app',cap,'EXECUTE')
 OR EXISTS(SELECT 1 FROM pg_catalog.pg_proc x,pg_catalog.aclexplode(COALESCE(x.proacl,pg_catalog.acldefault('f',x.proowner))) z WHERE x.oid=cap AND z.grantee=0 AND z.privilege_type='EXECUTE') THEN
  RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_PRODUCER_UNAVAILABLE'; END IF;
 -- 此 owner-only 端口不在本扩展中创建；未来 M1 必须在完整资源锁之后重新鲜活授权，随后才写 fee。
 c:=dayu_shadow_execution._produce_proposal_effects_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
 PERFORM dayu_shadow_execution._validate_commit_v1(q,c);
 RETURN c;
END;
$body$;
