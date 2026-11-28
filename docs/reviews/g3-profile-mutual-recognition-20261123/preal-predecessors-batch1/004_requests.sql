-- 入队lookup仅认证后的请求序列化，不把request UUID当权限。
CREATE FUNCTION dayu_shadow_execution.lookup_request_v1(p_tenant uuid,p_request uuid,p_proposal uuid,p_version bigint,p_sha character,p_raw_bearer bytea)
 RETURNS SETOF dayu_shadow_execution.shadow_execution_requests
 LANGUAGE plpgsql VOLATILE CALLED ON NULL INPUT SECURITY DEFINER
 SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform SET row_security=on SET TimeZone='UTC' AS $fn$
DECLARE a record;q dayu_shadow_execution.shadow_execution_requests%ROWTYPE;j dayu_platform.job_runs%ROWTYPE;
BEGIN
 PERFORM dayu_shadow_execution._assert_application_v1(p_tenant);
 PERFORM dayu_shadow_execution._request_payload_v1(p_request,p_proposal,p_version,p_sha);
 SELECT * INTO STRICT a FROM dayu_shadow_execution._authorize_enqueue_bearer_v1(p_tenant,p_raw_bearer);
 PERFORM pg_catalog.pg_advisory_xact_lock(dayu_shadow_execution._request_lock_key_v1(p_tenant,p_request));
 -- 等待后使用新RC查询及真实clock；不用锁前授权值延长权限。
 SELECT * INTO STRICT a FROM dayu_shadow_execution._authorize_enqueue_bearer_v1(p_tenant,p_raw_bearer);
 SELECT * INTO q FROM dayu_shadow_execution.shadow_execution_requests r WHERE r.tenant_id=p_tenant AND r.request_id=p_request;
 IF NOT FOUND THEN RETURN;END IF;
 IF q.request_record_sha256 IS DISTINCT FROM dayu_shadow_execution._request_hash_v1(q) THEN
  RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_REQUEST_PERSISTED_INVALID';END IF;
 SELECT x.* INTO j FROM dayu_platform.job_runs x WHERE x.tenant_id=p_tenant AND x.id=q.job_run_id;
 IF NOT FOUND OR j.definition_id IS DISTINCT FROM q.definition_id
 OR j.payload_bytes IS DISTINCT FROM dayu_shadow_execution._request_payload_v1(q.request_id,q.proposal_id,q.proposal_version,q.proposal_sha256)
 OR j.payload_sha256 IS DISTINCT FROM q.job_payload_sha256 OR j.request_fingerprint IS DISTINCT FROM q.job_request_fingerprint
 OR j.idempotency_key IS DISTINCT FROM q.idempotency_key OR j.original_available_at IS DISTINCT FROM q.available_at
 OR j.deadline_at IS DISTINCT FROM q.deadline_at OR j.request_payload_schema_name IS DISTINCT FROM 'shadow_execution_request.v1'
 OR j.request_payload_schema_version IS DISTINCT FROM 1 THEN
  RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_REQUEST_PERSISTED_INVALID';END IF;
 IF q.actor_id IS DISTINCT FROM a.actor_id OR q.token_id IS DISTINCT FROM a.token_id
 OR q.proposal_id IS DISTINCT FROM p_proposal OR q.proposal_version IS DISTINCT FROM p_version OR q.proposal_sha256 IS DISTINCT FROM p_sha THEN
  RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='SHADOW_REQUEST_CONFLICT';END IF;
 RETURN NEXT q;
END;
$fn$;

CREATE FUNCTION dayu_shadow_execution.issue_request_v1(p_tenant uuid,p_request uuid,p_job uuid,p_proposal uuid,p_version bigint,p_sha character,p_raw_bearer bytea)
 RETURNS dayu_shadow_execution.shadow_execution_requests
 LANGUAGE plpgsql VOLATILE CALLED ON NULL INPUT SECURITY DEFINER
 SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform SET row_security=on SET TimeZone='UTC' AS $fn$
DECLARE a record;j dayu_platform.job_runs%ROWTYPE;d dayu_platform.job_definitions%ROWTYPE;
 q dayu_shadow_execution.shadow_execution_requests%ROWTYPE;b bytea;h character(64);
BEGIN
 PERFORM dayu_shadow_execution._assert_application_v1(p_tenant);
 b:=dayu_shadow_execution._request_payload_v1(p_request,p_proposal,p_version,p_sha);
 IF p_job IS NULL THEN RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='SHADOW_EXECUTION_INPUT_INVALID';END IF;
 SELECT * INTO STRICT a FROM dayu_shadow_execution._authorize_enqueue_bearer_v1(p_tenant,p_raw_bearer);
 PERFORM pg_catalog.pg_advisory_xact_lock(dayu_shadow_execution._request_lock_key_v1(p_tenant,p_request));
 SELECT * INTO j FROM dayu_platform.job_runs x WHERE x.tenant_id=p_tenant AND x.id=p_job FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_REQUEST_PERSISTED_INVALID';END IF;
 SELECT * INTO d FROM dayu_platform.job_definitions x WHERE x.tenant_id=p_tenant AND x.id=j.definition_id;
 IF NOT FOUND OR ROW(d.job_type,d.payload_schema_name,d.payload_schema_version,d.max_attempts,d.retry_base_seconds,d.retry_max_seconds,d.lease_duration_seconds,d.status)
 IS DISTINCT FROM ROW('investment.shadow.simulation.execute.v1'::text,'shadow_execution_request.v1'::text,1,3,1,5,30,'active'::text) THEN
  RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_REQUEST_PERSISTED_INVALID';END IF;
 SELECT * INTO STRICT a FROM dayu_shadow_execution._authorize_enqueue_bearer_v1(p_tenant,p_raw_bearer);
 h:=pg_catalog.encode(pg_catalog.sha256(b),'hex')::character(64);
 IF j.payload_bytes IS DISTINCT FROM b OR j.payload_sha256 IS DISTINCT FROM h
 OR j.request_payload_schema_name IS DISTINCT FROM 'shadow_execution_request.v1' OR j.request_payload_schema_version IS DISTINCT FROM 1
 OR j.idempotency_key IS DISTINCT FROM 'shadow-execution/v1/'||p_request::text
 OR j.request_fingerprint::text COLLATE "C" !~ '^[0-9a-f]{64}$' THEN
  RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_REQUEST_PERSISTED_INVALID';END IF;
 SELECT * INTO q FROM dayu_shadow_execution.shadow_execution_requests r WHERE r.tenant_id=p_tenant AND r.request_id=p_request;
 IF FOUND THEN
  IF q.request_record_sha256 IS DISTINCT FROM dayu_shadow_execution._request_hash_v1(q) THEN
   RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_REQUEST_PERSISTED_INVALID';END IF;
  IF ROW(q.job_run_id,q.definition_id,q.actor_id,q.token_id,q.proposal_id,q.proposal_version,q.proposal_sha256,q.job_payload_sha256,q.job_request_fingerprint,q.available_at,q.deadline_at)
   IS DISTINCT FROM ROW(j.id,j.definition_id,a.actor_id,a.token_id,p_proposal,p_version,p_sha,j.payload_sha256,j.request_fingerprint,j.original_available_at,j.deadline_at) THEN
   RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='SHADOW_REQUEST_CONFLICT';END IF;
  RETURN q;
 END IF;
 IF j.state<>'ready' OR j.current_attempt_number<>0 OR j.cancel_requested_at IS NOT NULL
 OR j.created_at>a.checked_at OR j.available_at IS DISTINCT FROM j.created_at OR j.original_available_at IS DISTINCT FROM j.available_at
 OR j.deadline_at<=a.checked_at OR j.deadline_at>LEAST(j.created_at+interval '120 seconds',a.token_expires_at) THEN
  RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_REQUEST_PERSISTED_INVALID';END IF;
 q.tenant_id:=p_tenant;q.request_id:=p_request;q.job_run_id:=j.id;q.definition_id:=j.definition_id;
 q.actor_id:=a.actor_id;q.token_id:=a.token_id;q.permission_key:='investment.shadow.simulation.execute';
 q.proposal_id:=p_proposal;q.proposal_version:=p_version;q.proposal_sha256:=p_sha;
 q.source_refs_sha256:=dayu_shadow_execution._source_refs_sha256_v1(p_proposal,p_version,p_sha);
 q.job_payload_sha256:=j.payload_sha256;q.job_request_fingerprint:=j.request_fingerprint;q.idempotency_key:=j.idempotency_key;
 q.available_at:=j.available_at;q.deadline_at:=j.deadline_at;q.auth_checked_at:=a.checked_at;q.created_at:=a.checked_at;
 q.enqueue_user_role_id:=a.user_role_id;q.enqueue_role_id:=a.role_id;q.enqueue_role_permission_id:=a.role_permission_id;q.enqueue_permission_id:=a.permission_id;
 q.request_record_sha256:=dayu_shadow_execution._request_hash_v1(q);
 INSERT INTO dayu_shadow_execution.shadow_execution_requests SELECT (q).*;
 RETURN q;
END;
$fn$;
