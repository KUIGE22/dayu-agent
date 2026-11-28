-- 受限实际 claim 入口；M1 端口没有安装时先于经济写固定拒绝。
CREATE FUNCTION dayu_shadow_execution.execute_request_v1(
 p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint,p_raw_lease_token text
) RETURNS dayu_shadow_execution.shadow_commit_result_v1
LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE j dayu_platform.job_runs%ROWTYPE; a dayu_platform.job_attempts%ROWTYPE;
 l dayu_platform.job_leases%ROWTYPE; d dayu_platform.job_definitions%ROWTYPE;
 q dayu_shadow_execution.shadow_execution_requests%ROWTYPE; au record;
 cap oid; owner_id oid; c dayu_shadow_execution.shadow_commit_result_v1;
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

CREATE FUNCTION dayu_shadow_execution._validate_commit_v1(
 q dayu_shadow_execution.shadow_execution_requests,c dayu_shadow_execution.shadow_commit_result_v1
) RETURNS void LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE e dayu_shadow_execution.economic_effect_ref_v1; t dayu_shadow_execution.ledger_transaction_ref_v1;
 previous_commit bigint:=-1; previous_tx integer:=-1; previous_effect uuid; previous_effect_version bigint; previous_transaction uuid; previous_transaction_version bigint; expected bytea;
BEGIN
 IF q.request_id IS NULL OR c.tenant_id IS DISTINCT FROM q.tenant_id OR c.request_id IS DISTINCT FROM q.request_id
 OR c.job_run_id IS DISTINCT FROM q.job_run_id OR c.proposal_id IS DISTINCT FROM q.proposal_id
 OR c.proposal_version IS DISTINCT FROM q.proposal_version OR c.proposal_sha256 IS DISTINCT FROM q.proposal_sha256
 OR c.effects IS NULL OR c.transactions IS NULL OR c.replayed IS NULL OR c.result_bytes IS NULL OR c.result_sha256 IS NULL
 OR (pg_catalog.cardinality(c.effects)>0 AND (pg_catalog.array_ndims(c.effects) IS DISTINCT FROM 1 OR pg_catalog.array_lower(c.effects,1) IS DISTINCT FROM 1))
 OR (pg_catalog.cardinality(c.transactions)>0 AND (pg_catalog.array_ndims(c.transactions) IS DISTINCT FROM 1 OR pg_catalog.array_lower(c.transactions,1) IS DISTINCT FROM 1)) THEN
  RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_REQUEST_PERSISTED_INVALID'; END IF;
 IF (SELECT count(*) FROM (SELECT x.effect_id,x.effect_version FROM pg_catalog.unnest(c.effects) x GROUP BY 1,2) z)<>pg_catalog.cardinality(c.effects)
 OR (SELECT count(*) FROM (SELECT x.ledger_transaction_id,x.transaction_version FROM pg_catalog.unnest(c.transactions) x GROUP BY 1,2) z)<>pg_catalog.cardinality(c.transactions) THEN
  RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_REQUEST_PERSISTED_INVALID'; END IF;
 FOREACH e IN ARRAY c.effects LOOP
  IF e.effect_id IS NULL OR e.effect_id='00000000-0000-0000-0000-000000000000'::uuid
  OR e.effect_version IS NULL OR e.effect_version<1 OR e.economic_commit_ordinal IS NULL OR e.economic_commit_ordinal<0
  OR (previous_effect IS NOT NULL AND ROW(e.economic_commit_ordinal,e.effect_id,e.effect_version)<=ROW(previous_commit,previous_effect,previous_effect_version))
  OR e.economic_operation_key_sha256 IS NULL OR e.economic_operation_key_sha256 !~ '^[0-9a-f]{64}$'
  OR e.economic_manifest_root_sha256 IS NULL OR e.economic_manifest_root_sha256 !~ '^[0-9a-f]{64}$'
  OR e.economic_commit_sha256 IS NULL OR e.economic_commit_sha256 !~ '^[0-9a-f]{64}$'
  OR e.effect_sha256 IS NULL OR e.effect_sha256 !~ '^[0-9a-f]{64}$'
  OR (SELECT count(*) FROM dayu_platform.execution_effect_bundles x JOIN dayu_platform.shadow_projection_receipts r ON r.tenant_id=x.tenant_id AND r.experiment_id=x.experiment_id AND r.experiment_version=x.experiment_version AND r.experiment_config_sha256=x.experiment_config_sha256 AND r.arm_id=x.arm_id AND r.arm_code=x.arm_code AND r.portfolio_id=x.portfolio_id AND r.portfolio_version=x.portfolio_version AND r.portfolio_sha256=x.portfolio_sha256 AND r.authority_commit_ordinal=x.economic_commit_ordinal AND r.authority_manifest_root_sha256=x.economic_manifest_root_sha256 AND r.authority_commit_sha256=x.economic_commit_sha256 AND r.subject_kind='ECONOMIC_COMMIT' WHERE x.tenant_id=q.tenant_id
   AND x.proposal_id=q.proposal_id AND x.proposal_version=q.proposal_version AND x.proposal_sha256=q.proposal_sha256
   AND x.execution_effect_bundle_id=e.effect_id AND x.effect_bundle_version=e.effect_version AND x.effect_bundle_sha256=e.effect_sha256
   AND r.economic_operation_key_sha256=e.economic_operation_key_sha256 AND x.economic_commit_ordinal=e.economic_commit_ordinal
   AND x.economic_manifest_root_sha256=e.economic_manifest_root_sha256 AND x.economic_commit_sha256=e.economic_commit_sha256)<>1 THEN
   RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_REQUEST_PERSISTED_INVALID'; END IF;
  previous_commit:=e.economic_commit_ordinal; previous_effect:=e.effect_id; previous_effect_version:=e.effect_version;
 END LOOP;
 previous_commit:=-1;
 FOREACH t IN ARRAY c.transactions LOOP
  IF t.ledger_transaction_id IS NULL OR t.ledger_transaction_id='00000000-0000-0000-0000-000000000000'::uuid
  OR t.transaction_version IS NULL OR t.transaction_version<1 OR t.transaction_fingerprint IS NULL OR t.transaction_fingerprint !~ '^[0-9a-f]{64}$'
  OR t.economic_commit_ordinal IS NULL OR t.economic_commit_ordinal<0 OR t.economic_transaction_ordinal IS NULL OR t.economic_transaction_ordinal<0
  OR (previous_transaction IS NOT NULL AND ROW(t.economic_commit_ordinal,t.economic_transaction_ordinal,t.ledger_transaction_id,t.transaction_version)<=ROW(previous_commit,previous_tx,previous_transaction,previous_transaction_version))
  OR NOT EXISTS(SELECT 1 FROM dayu_platform.shadow_ledger_transactions x JOIN pg_catalog.unnest(c.effects) f
   ON f.effect_id=x.effect_effect_bundle_id AND f.effect_version=x.effect_effect_bundle_version AND f.effect_sha256=x.effect_effect_bundle_sha256
   AND f.economic_commit_ordinal=x.economic_commit_ordinal
   WHERE x.tenant_id=q.tenant_id AND x.ledger_transaction_id=t.ledger_transaction_id AND x.transaction_version=t.transaction_version
   AND x.transaction_fingerprint=t.transaction_fingerprint AND x.economic_commit_ordinal=t.economic_commit_ordinal
   AND x.economic_transaction_ordinal=t.economic_transaction_ordinal) THEN
   RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_REQUEST_PERSISTED_INVALID'; END IF;
  previous_commit:=t.economic_commit_ordinal; previous_tx:=t.economic_transaction_ordinal; previous_transaction:=t.ledger_transaction_id; previous_transaction_version:=t.transaction_version;
 END LOOP;
 expected:=dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_object(
  'schema_name','shadow_execution_result.v1','schema_version',1,'tenant_id',c.tenant_id,'request_id',c.request_id,
  'job_run_id',c.job_run_id,'proposal_id',c.proposal_id,'proposal_version',c.proposal_version,'proposal_sha256',c.proposal_sha256,
  'effects',pg_catalog.array_to_json(c.effects),'transactions',pg_catalog.array_to_json(c.transactions)),1);
 IF c.result_bytes IS DISTINCT FROM expected OR c.result_sha256 IS DISTINCT FROM pg_catalog.encode(pg_catalog.sha256(expected),'hex') THEN
  RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_REQUEST_PERSISTED_INVALID'; END IF;
END;
$body$;
