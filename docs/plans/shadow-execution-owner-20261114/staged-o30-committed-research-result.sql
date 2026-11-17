-- 将已提交的合成 C1 研究结果投影到原 Q31。调用方只定位已绑定的 PRIMARY 调用。
CREATE FUNCTION dayu_platform.stage_committed_research_result_v1(
    p_tenant uuid,p_invocation uuid,p_invocation_version bigint,p_intent_sha text
) RETURNS dayu_platform.agent_research_invocation_results
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' SET bytea_output='hex'
AS $body$
DECLARE
    invocation dayu_platform.agent_research_invocations;
    job record;
    outcome dayu_platform.agent_run_outcome_commits;
    expected dayu_platform.agent_research_invocation_results;
    retained dayu_platform.agent_research_invocation_results;
    envelope json;
    document json;
    history_bytes bytea;
    entries json;
    terminal json;
    receipt json;
    usage_sha text;
    anchor bytea;
    invalid constant text:='STAGED_O30_COMMITTED_RESULT_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('session_replication_role')<>'origin'
       OR NOT row_security_active('dayu_platform.agent_research_invocation_results'::regclass)
       OR NOT row_security_active('dayu_platform.agent_run_outcome_commits'::regclass) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='STAGED_O30_COMMITTED_RESULT_GUARDS_INVALID';
    END IF;
    IF current_setting('transaction_isolation')<>'read committed' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='STAGED_O30_REQUIRES_READ_COMMITTED';
    END IF;
    IF (p_invocation IS NOT NULL AND p_invocation_version>0 AND p_intent_sha COLLATE "C"~'^[0-9a-f]{64}$') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- 与原 O01 和取消路径共用 Job 父锁，在检查取消后才允许创建可用结果。
    SELECT j.id,j.state,j.cancel_requested_at,j.deadline_at INTO STRICT job
    FROM dayu_platform.job_runs j
    JOIN dayu_platform.agent_research_invocations i ON (i.tenant_id,i.job_run_id)=(j.tenant_id,j.id)
    WHERE (i.tenant_id,i.invocation_id,i.invocation_version,i.intent_sha256,i.role)
        =(p_tenant,p_invocation,p_invocation_version,p_intent_sha::character(64),'PRIMARY')
    FOR SHARE OF j NOWAIT;
    SELECT i.* INTO STRICT invocation FROM dayu_platform.agent_research_invocations i
    WHERE (i.tenant_id,i.invocation_id,i.invocation_version,i.intent_sha256,i.role,i.job_run_id)
        =(p_tenant,p_invocation,p_invocation_version,p_intent_sha::character(64),'PRIMARY',job.id);
    SELECT o.* INTO STRICT outcome FROM dayu_platform.agent_run_outcome_commits o
    WHERE (o.tenant_id,o.job_run_id,o.correlation_id,o.reserved_host_run_id,o.sink_key_sha256,
           o.original_invocation_attempt_id,o.original_invocation_attempt_fence,o.original_invocation_attempt_token_sha256)
        =(invocation.tenant_id,invocation.job_run_id,invocation.correlation_id,invocation.reserved_host_run_id,
          invocation.sink_key_sha256,invocation.original_invocation_attempt_id,invocation.original_invocation_attempt_fence,
          invocation.original_invocation_attempt_token_sha256)
      AND o.host_outcome='RESULT_COMMITTED';
    -- 外层由 O01 保留。用量摘要由原 C1 末条 DONE 回执的字节重新计算。
    envelope:=dayu_platform.parse_pg_retained_canonical_document_v1(outcome.envelope_bytes);
    document:=dayu_platform.parse_pg_retained_canonical_document_v1(outcome.result_document_bytes);
    history_bytes:=dayu_platform.decode_pg_retained_canonical_base64_v1(envelope->>'lifecycle_receipt_set_canonical_bytes');
    entries:=dayu_platform.parse_pg_retained_canonical_document_v1(history_bytes)->'entries';
    terminal:=entries->-1;
    receipt:=terminal->'receipt';
    usage_sha:=encode(sha256(convert_to('dayu.agent.provider-usage/v1','UTF8')||decode('00','hex')
        ||dayu_platform.decode_pg_retained_canonical_base64_v1(receipt->>'usage_observation_bytes')),'hex');
    IF (isfinite(outcome.committed_at) AND isfinite(job.deadline_at)
        AND invocation.created_at<=outcome.committed_at AND outcome.committed_at<job.deadline_at
        AND envelope->>'host_invocation_outcome'='RESULT_COMMITTED'
        AND document->>'host_invocation_outcome'='RESULT_COMMITTED'
        AND document->'evidence'->'payload'->>'schema_name'='AgentAssessmentV1'
        AND document->'evidence'->'payload'->>'schema_version'='1'
        AND dayu_platform.decode_pg_retained_canonical_base64_v1(envelope->>'result_canonical_bytes')=outcome.result_document_bytes
        AND envelope->>'result_sha256'=outcome.result_document_sha256::text
        AND encode(sha256(convert_to('dayu.agent.outcome-envelope/v1','UTF8')||decode('00','hex')||outcome.envelope_bytes),'hex')
            =outcome.envelope_sha256::text
        AND encode(sha256(convert_to('dayu.agent.provider-receipt-set/v1','UTF8')||decode('00','hex')||history_bytes),'hex')
            =envelope->>'lifecycle_receipt_set_sha256'
        AND terminal->>'lifecycle_ordinal'=(json_array_length(entries)-1)::text
        AND receipt->>'run_id'=outcome.reserved_host_run_id AND receipt->>'lifecycle_state'='DONE'
        AND terminal->>'receipt_sha256'=encode(sha256(convert_to('dayu.agent.provider-receipt/v1','UTF8')||decode('00','hex')
            ||dayu_platform.encode_pg_retained_json_value_v1(receipt,1)),'hex')
        AND receipt->>'usage_observation_sha256'=usage_sha) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    anchor:=dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
        p_tenant,p_invocation,p_invocation_version,p_intent_sha),1);
    expected:=ROW(p_tenant,p_invocation,p_invocation_version,p_intent_sha,outcome.sink_key_sha256,
        outcome.envelope_sha256,outcome.result_document_sha256,outcome.original_invocation_attempt_id,outcome.completing_attempt_id,
        dayu_platform._economic_uuid_v1_internal(convert_to('DAYU_STAGED_Q31_COMMITTED_RESULT_ID_V1','UTF8')||decode('00','hex')||anchor),
        1::bigint,outcome.host_outcome,outcome.result_document_bytes,usage_sha,'USABLE',NULL,outcome.committed_at);
    -- 固定 bytea_output，使摘要与执行连接的显示设置无关。
    expected.result_sha256:=encode(sha256(convert_to('DAYU_STAGED_Q31_COMMITTED_RESULT_V1','UTF8')||decode('00','hex')
        ||dayu_platform.encode_pg_retained_json_value_v1((to_jsonb(expected)-'result_sha256')::json,1)),'hex');
    SELECT r.* INTO retained FROM dayu_platform.agent_research_invocation_results r
    WHERE (r.tenant_id,r.invocation_id,r.invocation_version,r.intent_sha256)
        =(p_tenant,p_invocation,p_invocation_version,p_intent_sha::character(64));
    IF NOT FOUND THEN
        IF (invocation.state='BOUND_HOLD_COMMITTED' AND job.state IN ('leased','succeeded')
            AND job.cancel_requested_at IS NULL AND clock_timestamp()<job.deadline_at) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        INSERT INTO dayu_platform.agent_research_invocation_results SELECT (expected).*
        ON CONFLICT ON CONSTRAINT uq_air_one_result DO NOTHING;
        SELECT r.* INTO STRICT retained FROM dayu_platform.agent_research_invocation_results r
        WHERE (r.tenant_id,r.invocation_id,r.invocation_version,r.intent_sha256)
            =(p_tenant,p_invocation,p_invocation_version,p_intent_sha::character(64));
    END IF;
    IF retained IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    RETURN retained;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN lock_not_available THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_O30_COMMITTED_RESULT_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform.stage_committed_research_result_v1(uuid,uuid,bigint,text)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform.stage_committed_research_result_v1(uuid,uuid,bigint,text)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.stage_committed_research_result_v1(uuid,uuid,bigint,text)
TO dayu_platform_system_executor;
GRANT SELECT ON dayu_platform.agent_research_invocations TO dayu_platform_function_owner;
GRANT SELECT,INSERT ON dayu_platform.agent_research_invocation_results TO dayu_platform_function_owner;

CREATE TRIGGER staged_q31_committed_immutable BEFORE UPDATE OR DELETE
ON dayu_platform.agent_research_invocation_results FOR EACH ROW
WHEN (OLD.host_outcome='RESULT_COMMITTED') EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.agent_research_invocation_results ENABLE ALWAYS TRIGGER staged_q31_committed_immutable;
CREATE TRIGGER staged_q31_no_truncate BEFORE TRUNCATE
ON dayu_platform.agent_research_invocation_results FOR EACH STATEMENT
EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.agent_research_invocation_results ENABLE ALWAYS TRIGGER staged_q31_no_truncate;

-- Job 续接只允许定位真实 PRIMARY 调用。存在多个候选时整体拒绝。
CREATE FUNCTION dayu_platform.stage_committed_research_job_result_v1(p_tenant uuid,p_job uuid)
RETURNS dayu_platform.agent_research_invocation_results
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    invocation record;
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    PERFORM j.id FROM dayu_platform.job_runs j
    WHERE (j.tenant_id,j.id)=(p_tenant,p_job) FOR SHARE NOWAIT;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_O30_COMMITTED_RESULT_SOURCE_INVALID';
    END IF;
    SELECT i.invocation_id,i.invocation_version,i.intent_sha256 INTO STRICT invocation
    FROM dayu_platform.agent_research_invocations i
    WHERE (i.tenant_id,i.job_run_id,i.role)=(p_tenant,p_job,'PRIMARY');
    RETURN dayu_platform.stage_committed_research_result_v1(
        p_tenant,invocation.invocation_id,invocation.invocation_version,invocation.intent_sha256::text);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_O30_COMMITTED_RESULT_SOURCE_INVALID';
WHEN lock_not_available THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_O30_COMMITTED_RESULT_RETRY';
END;
$body$;
ALTER FUNCTION dayu_platform.stage_committed_research_job_result_v1(uuid,uuid) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform.stage_committed_research_job_result_v1(uuid,uuid)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.stage_committed_research_job_result_v1(uuid,uuid) TO dayu_platform_system_executor;

-- 持久 O01 提供固定入队时间与原截止；扫描和执行共用同一父链。
CREATE FUNCTION dayu_platform._staged_research_continuation_sources_v1(p_tenant uuid,p_source uuid)
RETURNS TABLE(source_job_id uuid,available_at timestamptz,deadline_at timestamptz)
LANGUAGE sql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
    SELECT j.id,o.committed_at,j.deadline_at
    FROM dayu_platform.job_runs j
    JOIN dayu_platform.agent_research_invocations i
      ON (i.tenant_id,i.job_run_id,i.role)=(j.tenant_id,j.id,'PRIMARY')
    JOIN dayu_platform.agent_run_outcome_commits o
      ON (o.tenant_id,o.job_run_id,o.correlation_id,o.reserved_host_run_id,o.sink_key_sha256,
          o.original_invocation_attempt_id,o.original_invocation_attempt_fence,o.original_invocation_attempt_token_sha256)
       =(i.tenant_id,i.job_run_id,i.correlation_id,i.reserved_host_run_id,i.sink_key_sha256,
         i.original_invocation_attempt_id,i.original_invocation_attempt_fence,i.original_invocation_attempt_token_sha256)
    WHERE j.tenant_id=p_tenant AND (p_source IS NULL OR j.id=p_source)
      AND j.state IN ('leased','succeeded') AND j.cancel_requested_at IS NULL
      AND isfinite(j.deadline_at) AND isfinite(o.committed_at)
      AND i.created_at<=o.committed_at AND o.committed_at<=statement_timestamp() AND statement_timestamp()<j.deadline_at
      AND (o.host_outcome,o.result_schema_name,o.result_schema_version)=('RESULT_COMMITTED','dayu.agent.generic-result',1)
      AND NOT EXISTS (SELECT 1 FROM dayu_platform.agent_research_invocations other
          WHERE (other.tenant_id,other.job_run_id,other.role)=(i.tenant_id,i.job_run_id,'PRIMARY')
            AND (other.invocation_id,other.invocation_version,other.intent_sha256)
              IS DISTINCT FROM (i.invocation_id,i.invocation_version,i.intent_sha256))
$body$;
ALTER FUNCTION dayu_platform._staged_research_continuation_sources_v1(uuid,uuid) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._staged_research_continuation_sources_v1(uuid,uuid)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE FUNCTION dayu_platform.list_staged_research_continuations_v1(p_tenant uuid,p_limit integer)
RETURNS TABLE(source_job_id uuid,available_at timestamptz,deadline_at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF (p_limit BETWEEN 1 AND 64 AND current_setting('session_replication_role')='origin') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_RESEARCH_CONTINUATION_SCAN_INVALID';
    END IF;
    RETURN QUERY SELECT s.* FROM dayu_platform._staged_research_continuation_sources_v1(p_tenant,NULL) s
    WHERE NOT EXISTS (
        SELECT 1 FROM dayu_platform.job_runs q JOIN dayu_platform.job_definitions d
          ON (d.tenant_id,d.id)=(q.tenant_id,q.definition_id)
        WHERE (q.tenant_id,d.job_type,q.idempotency_key)
            =(p_tenant,'investment.shadow.research.continue.v1','shadow-research-continuation:'||s.source_job_id::text)
          AND (q.original_available_at,q.deadline_at,q.payload_bytes)
            =(s.available_at,s.deadline_at,
              dayu_platform.encode_pg_retained_json_value_v1(json_build_object('source_job_id',s.source_job_id),1))
    )
    ORDER BY s.available_at,s.source_job_id LIMIT p_limit;
END;
$body$;
ALTER FUNCTION dayu_platform.list_staged_research_continuations_v1(uuid,integer) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform.list_staged_research_continuations_v1(uuid,integer)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.list_staged_research_continuations_v1(uuid,integer) TO dayu_platform_system_executor;

-- 同一写事务锁定续接 Job，校验实际领取及原生 payload 指向的待处理 Job。
CREATE FUNCTION dayu_platform.assert_staged_research_continuation_v1(
    p_tenant uuid,p_job uuid,p_attempt uuid,p_attempt_number integer,p_source_job uuid
) RETURNS void
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    wanted bytea;
    job record;
    live_at timestamptz;
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('session_replication_role')<>'origin' OR p_job IS NOT DISTINCT FROM p_source_job THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_RESEARCH_CONTINUATION_INVALID';
    END IF;
    SELECT j.definition_id,j.state,j.current_attempt_number,j.cancel_requested_at,
           j.deadline_at,j.payload_bytes,j.payload_sha256,j.original_available_at,j.idempotency_key
    INTO STRICT job
    FROM dayu_platform.job_runs j WHERE (j.tenant_id,j.id)=(p_tenant,p_job) FOR SHARE NOWAIT;
    wanted:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object('source_job_id',p_source_job),1);
    live_at:=clock_timestamp();
    IF (job.state='leased' AND job.cancel_requested_at IS NULL AND live_at<job.deadline_at
        AND job.current_attempt_number=p_attempt_number AND job.payload_bytes=wanted
        AND job.payload_sha256::text=encode(sha256(wanted),'hex')
        AND job.idempotency_key='shadow-research-continuation:'||p_source_job::text
        AND EXISTS (
            SELECT 1 FROM dayu_platform._staged_research_continuation_sources_v1(p_tenant,p_source_job) s
            WHERE (s.available_at,s.deadline_at)=(job.original_available_at,job.deadline_at)
        )) IS NOT TRUE
       OR NOT EXISTS (
        SELECT 1 FROM dayu_platform.job_definitions d
        JOIN dayu_platform.job_attempts a ON a.tenant_id=d.tenant_id
        JOIN dayu_platform.job_leases l
          ON (l.tenant_id,l.job_run_id,l.attempt_id,l.fence,l.token_sha256)
            =(a.tenant_id,a.job_run_id,a.id,a.fence,a.lease_token_sha256)
        WHERE (d.tenant_id,d.id,d.job_type,d.payload_schema_name,d.payload_schema_version,
               d.max_attempts,d.retry_base_seconds,d.retry_max_seconds,d.lease_duration_seconds)
            =(p_tenant,job.definition_id,'investment.shadow.research.continue.v1','investment.shadow.research-continuation',1,3,1,5,30)
          AND (a.job_run_id,a.id,a.attempt_number,a.state)=(p_job,p_attempt,p_attempt_number,'leased')
          AND l.released_at IS NULL AND l.expires_at=a.lease_expires_at AND live_at<l.expires_at
    ) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_RESEARCH_CONTINUATION_INVALID'; END IF;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_RESEARCH_CONTINUATION_INVALID';
WHEN lock_not_available THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_RESEARCH_CONTINUATION_RETRY';
END;
$body$;
ALTER FUNCTION dayu_platform.assert_staged_research_continuation_v1(uuid,uuid,uuid,integer,uuid)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform.assert_staged_research_continuation_v1(uuid,uuid,uuid,integer,uuid)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.assert_staged_research_continuation_v1(uuid,uuid,uuid,integer,uuid)
TO dayu_platform_system_executor;
GRANT SELECT (definition_id,payload_bytes,payload_sha256,original_available_at)
ON dayu_platform.job_runs TO dayu_platform_function_owner;
