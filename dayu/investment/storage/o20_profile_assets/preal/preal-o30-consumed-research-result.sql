-- P-REAL DRAFT / NOT ISSUED / NOT VERIFIED
-- source: docs/plans/shadow-execution-owner-20261114/staged-o30-consumed-research-result.sql
-- source-sha256: d1ff075aa96b5cea57059d593a88c10bbda20c0993544ad823a0e60aefa905a3
-- changes: schema/role/error-prefix renamed only
-- see manifest.json and preal_lint.py in this directory
-- Apply after the pinned original Q31 writer and the O20 consumed binding. Retains the original function ACL.
DO $install$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_proc p
        WHERE p.oid=pg_catalog.to_regprocedure(
            'dayu_platform.stage_committed_research_result_v1(uuid,uuid,bigint,text)')
          AND p.proowner='dayu_platform_function_owner'::pg_catalog.regrole
          AND p.prosecdef
    ) OR pg_catalog.to_regclass('dayu_platform.staged_o20_consumed_send_intent_bindings_v1') IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='STAGED_O30_CONSUMED_PREDECESSOR_INVALID';
    END IF;
END;
$install$;

CREATE OR REPLACE FUNCTION dayu_platform.stage_committed_research_result_v1(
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
    first_entry json;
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
    -- 已消费调用必须保留与 C1 同一首叶的不可变绑定和原 DISPATCHED 事件。
    IF invocation.state IN ('SEND_AUTHORITY_CONSUMED','OUTCOME_COMMITTED') THEN
        first_entry:=entries->0;
        IF NOT row_security_active('dayu_platform.staged_o20_consumed_send_intent_bindings_v1'::regclass)
           OR NOT EXISTS (
            SELECT 1
            FROM dayu_platform.staged_o20_consumed_send_intent_bindings_v1 b
            JOIN dayu_platform.agent_research_invocation_events e USING
                (tenant_id,invocation_id,invocation_version,intent_sha256,event_ordinal,event_sha256)
            JOIN dayu_platform.agent_run_correlations a
                ON (a.tenant_id,a.job_run_id,a.id,a.reserved_host_run_id,a.send_authority_id,
                    a.send_authority_fence,a.send_authority_fingerprint,a.start_dispatch_version,a.sink_key_sha256)
                 = (invocation.tenant_id,invocation.job_run_id,invocation.correlation_id,invocation.reserved_host_run_id,
                    invocation.send_authority_id,invocation.send_authority_fence,invocation.send_authority_fingerprint,
                    invocation.start_dispatch_version,invocation.authority_sink_key_sha256)
            WHERE (b.tenant_id,b.invocation_id,b.invocation_version,b.intent_sha256)
                = (p_tenant,p_invocation,p_invocation_version,p_intent_sha::character(64))
              AND b.event_ordinal=2 AND e.event_kind='DISPATCHED'
              AND e.occurred_at<=outcome.committed_at AND a.send_authority_state='CONSUMED'
              AND invocation.authority_sink_key_sha256=invocation.sink_key_sha256
              AND first_entry->>'lifecycle_ordinal'=b.lifecycle_ordinal::text
              AND first_entry->'receipt'->>'request_ordinal'=b.request_ordinal::text
              AND first_entry->'receipt'->>'lifecycle_state'='SEND_INTENT'
              AND first_entry->'receipt'->>'run_id'=outcome.reserved_host_run_id
              AND first_entry->>'request_fingerprint'=b.provider_request_fingerprint
              AND first_entry->>'receipt_sha256'=b.send_intent_receipt_sha256
              AND dayu_platform.encode_pg_retained_json_value_v1(first_entry->'receipt',1)=b.send_intent_receipt_bytes
        ) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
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
        IF (invocation.state IN ('BOUND_HOLD_COMMITTED','SEND_AUTHORITY_CONSUMED') AND job.state IN ('leased','succeeded')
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

