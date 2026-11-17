-- 已认证的 O01/Q31 无发送取消只产生 Q34 与无 AS 的共享 Q39。
CREATE FUNCTION dayu_platform.stage_no_send_cancelled_assessment_v1(
    p_tenant uuid,p_invocation uuid,p_invocation_version bigint,p_intent_sha character,p_intent_bytes bytea
) RETURNS dayu_platform.unit_primary_treatment_bindings
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    i dayu_platform.agent_research_invocations;
    u dayu_platform.quant_experiment_units;
    r dayu_platform.agent_research_invocation_results;
    x dayu_platform.agent_assessment_execution_evidence;
    retained_x dayu_platform.agent_assessment_execution_evidence;
    b dayu_platform.unit_primary_treatment_bindings;
    retained_b dayu_platform.unit_primary_treatment_bindings;
    intent jsonb;
    invalid constant text:='STAGED_CANCELLED_ASSESSMENT_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF (octet_length(p_intent_bytes) BETWEEN 1 AND 65536
        AND encode(sha256(convert_to('dayu.agent.invocation-intent/v1','UTF8')||decode('00','hex')||p_intent_bytes),
                   'hex')=p_intent_sha) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- O30 复核真实 Job 取消、O01、O32 零扣款与原 Q31；同时串行化同一调用的首写和重放。
    r:=dayu_platform._staged_no_send_invocation_result_v1(p_tenant,p_invocation,p_invocation_version,p_intent_sha,false);
    SELECT t.* INTO STRICT i FROM dayu_platform.agent_research_invocations t
    WHERE (t.tenant_id,t.invocation_id,t.invocation_version,t.intent_sha256)
        =(p_tenant,p_invocation,p_invocation_version,p_intent_sha) AND t.role='PRIMARY';
    SELECT t.* INTO STRICT u FROM dayu_platform.quant_experiment_units t
    WHERE (t.tenant_id,t.experiment_id,t.experiment_version,t.experiment_config_sha256,
           t.decision_batch_id,t.decision_batch_version,t.decision_batch_sha256,
           t.unit_id,t.unit_version,t.unit_sha256,t.candidate_id,t.security_id,
           t.evidence_bundle_id,t.evidence_bundle_version,t.evidence_bundle_sha256)
        =(i.tenant_id,i.experiment_id,i.experiment_version,i.experiment_config_sha256,
           i.decision_batch_id,i.decision_batch_version,i.decision_batch_sha256,
           i.unit_id,i.unit_version,i.unit_sha256,i.candidate_id,i.security_id,
           i.evidence_bundle_id,i.evidence_bundle_version,i.evidence_bundle_sha256)
      AND t.eligibility_result='ELIGIBLE';
    intent:=convert_from(p_intent_bytes,'UTF8')::jsonb;
    IF (p_intent_bytes=dayu_platform.encode_pg_retained_json_value_v1(intent::json,1)
        AND intent @> jsonb_build_object(
            'schema_version',1,'tenant_id',replace(i.tenant_id::text,'-',''),
            'job_run_id',replace(i.job_run_id::text,'-',''),'correlation_id',replace(i.correlation_id::text,'-',''),
            'reserved_host_run_id',i.reserved_host_run_id,'original_attempt_id',replace(i.original_invocation_attempt_id::text,'-',''),
            'invocation_id',replace(i.invocation_id::text,'-',''),'invocation_version',i.invocation_version,
            'sink_key_sha256',i.sink_key_sha256)
        AND intent->'experiment'=jsonb_build_object('experiment_id',replace(i.experiment_id::text,'-',''),
            'experiment_version',i.experiment_version,'experiment_config_sha256',i.experiment_config_sha256)
        AND intent->'decision_batch'=jsonb_build_object('decision_batch_id',replace(i.decision_batch_id::text,'-',''),
            'decision_batch_version',i.decision_batch_version,'decision_batch_sha256',i.decision_batch_sha256)
        AND intent->'unit'=jsonb_build_object('unit_id',replace(i.unit_id::text,'-',''),'unit_version',i.unit_version,
            'unit_sha256',i.unit_sha256,'candidate_id',replace(i.candidate_id::text,'-',''),
            'security_id',replace(i.security_id::text,'-',''))
        AND intent->'input_snapshot'=jsonb_build_object('input_snapshot_id',replace(u.input_snapshot_id::text,'-',''),
            'input_snapshot_version',u.input_snapshot_version,'input_snapshot_sha256',u.input_snapshot_sha256)
        AND intent->'evidence_bundle'=jsonb_build_object('evidence_bundle_id',replace(i.evidence_bundle_id::text,'-',''),
            'evidence_bundle_version',i.evidence_bundle_version,'evidence_bundle_sha256',i.evidence_bundle_sha256)
        AND intent->'pricing_snapshot'=jsonb_build_object('pricing_snapshot_id',replace(i.pricing_snapshot_id::text,'-',''),
            'pricing_snapshot_version',i.pricing_snapshot_version,'pricing_snapshot_sha256',i.pricing_snapshot_sha256)
        AND intent->'budget_account'=jsonb_build_object('budget_account_id',replace(i.budget_account_id::text,'-',''),
            'budget_account_version',i.budget_account_version,'budget_policy_sha256',i.budget_policy_sha256,'currency',i.currency,
            'period_start_utc_us',extract(epoch FROM i.period_start)*1000000,
            'period_end_utc_us',extract(epoch FROM i.period_end)*1000000)
        AND intent->'reservation'=jsonb_build_object('reservation_id',replace(i.reservation_id::text,'-',''),
            'reservation_fingerprint',i.reservation_fingerprint)
        AND NOT EXISTS (SELECT 1 FROM unnest(ARRAY['execution_contract_sha256','prompt_snapshot_sha256',
                    'schema_snapshot_sha256','model_snapshot_sha256']) k
            WHERE (jsonb_typeof(intent->k)='string' AND intent->>k COLLATE "C"~'^[0-9a-f]{64}$') IS NOT TRUE)
        AND (r.host_outcome,r.consumption_disposition)=('NO_SEND_PROVEN','AUDIT_ONLY_CANCELLED')) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT t.* INTO retained_x FROM dayu_platform.agent_assessment_execution_evidence t
    WHERE (t.tenant_id,t.invocation_id,t.invocation_version,t.intent_sha256)
        =(p_tenant,p_invocation,p_invocation_version,p_intent_sha);
    x:=jsonb_populate_record(NULL::dayu_platform.agent_assessment_execution_evidence,to_jsonb(i)||jsonb_build_object(
        'assessment_execution_evidence_id',dayu_platform._economic_uuid_v1_internal(
            convert_to('DAYU_STAGED_Q34_NO_SEND_CANCELLED_ID_V1','UTF8')||decode('00','hex')||decode(r.result_sha256,'hex')),
        'evidence_version',1,'result_id',r.result_id,'result_version',r.result_version,'result_sha256',r.result_sha256,
        'validator_version',1,'execution_contract_sha256',intent->>'execution_contract_sha256',
        'prompt_schema_sha256',encode(sha256(dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
            'DAYU_STAGED_Q34_PROMPT_SCHEMA_V1',intent->>'prompt_snapshot_sha256',intent->>'schema_snapshot_sha256'),1)),'hex'),
        'model_pricing_budget_sha256',encode(sha256(dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
            'DAYU_STAGED_Q34_MODEL_PRICING_BUDGET_V1',intent->>'model_snapshot_sha256',
            intent->'pricing_snapshot',intent->'budget_account',intent->'reservation'),1)),'hex'),
        'raw_result_sha256',encode(sha256(r.result_bytes),'hex'),
        'evidence_state','NO_USABLE_RESULT','consumption_disposition',r.consumption_disposition,
        'failure_code','CANCEL_REQUESTED','created_at',coalesce(retained_x.created_at,clock_timestamp())));
    x.evidence_sha256:=encode(sha256(dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
        'DAYU_STAGED_Q34_NO_SEND_CANCELLED_V1',to_jsonb(x)-'evidence_sha256',
        r.generic_envelope_sha256,r.generic_result_document_sha256,r.usage_observation_sha256),1)),'hex');

    SELECT t.* INTO retained_b FROM dayu_platform.unit_primary_treatment_bindings t
    WHERE (t.tenant_id,t.experiment_id,t.experiment_version,t.experiment_config_sha256,
           t.decision_batch_id,t.decision_batch_version,t.decision_batch_sha256,
           t.unit_id,t.unit_version,t.unit_sha256,t.candidate_id,t.security_id)
        =(i.tenant_id,i.experiment_id,i.experiment_version,i.experiment_config_sha256,
           i.decision_batch_id,i.decision_batch_version,i.decision_batch_sha256,
           i.unit_id,i.unit_version,i.unit_sha256,i.candidate_id,i.security_id);
    b:=jsonb_populate_record(NULL::dayu_platform.unit_primary_treatment_bindings,to_jsonb(x)||jsonb_build_object(
        'binding_id',dayu_platform._economic_uuid_v1_internal(
            convert_to('DAYU_STAGED_Q39_NO_SEND_CANCELLED_ID_V1','UTF8')||decode('00','hex')||decode(x.evidence_sha256,'hex')),
        'assessment_present',false,'assessment_ref_sha256',encode(sha256(
            convert_to('DAYU_STAGED_Q39_ASSESSMENT_REF_V1','UTF8')||decode('00','hex')||convert_to('"NO_AS"','UTF8')),'hex')));
    SELECT a.arm_id,z.arm_id INTO STRICT b.a1_arm_id,b.a2_arm_id
    FROM dayu_platform.quant_experiment_arms a JOIN dayu_platform.quant_experiment_arms z
        USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,a.arm_code,z.arm_code)
        =(i.tenant_id,i.experiment_id,i.experiment_version,i.experiment_config_sha256,'A1','A2');
    b.a1_arm_code:='A1';
    b.a2_arm_code:='A2';
    b.binding_sha256:=encode(sha256(dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
        'DAYU_STAGED_Q39_NO_SEND_CANCELLED_V1',to_jsonb(b)-'binding_sha256'),1)),'hex');

    IF (isfinite(x.created_at) AND x.created_at>=r.committed_at AND b.a1_arm_id<>b.a2_arm_id) IS NOT TRUE
       OR EXISTS (SELECT 1 FROM dayu_platform.agent_assessments a
                  WHERE (a.tenant_id,a.assessment_execution_evidence_id,a.evidence_version)
                      =(x.tenant_id,x.assessment_execution_evidence_id,x.evidence_version))
       OR (retained_x.assessment_execution_evidence_id IS NOT NULL AND retained_x IS DISTINCT FROM x)
       OR (retained_b.binding_id IS NOT NULL AND retained_b IS DISTINCT FROM b) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF (retained_x.assessment_execution_evidence_id IS NULL OR retained_b.binding_id IS NULL)
       AND (u.unit_state,u.row_version,u.last_transition_source_kind)
           IS DISTINCT FROM ('ELIGIBLE',1::bigint,'ELIGIBILITY_RESOLUTION') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF retained_x.assessment_execution_evidence_id IS NULL THEN
        INSERT INTO dayu_platform.agent_assessment_execution_evidence SELECT (x).*;
    END IF;
    IF retained_b.binding_id IS NULL THEN
        INSERT INTO dayu_platform.unit_primary_treatment_bindings SELECT (b).*;
    END IF;
    RETURN b;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform.stage_no_send_cancelled_assessment_v1(uuid,uuid,bigint,character,bytea)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform.stage_no_send_cancelled_assessment_v1(uuid,uuid,bigint,character,bytea)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.stage_no_send_cancelled_assessment_v1(uuid,uuid,bigint,character,bytea)
    TO dayu_platform_system_executor;
GRANT SELECT ON dayu_platform.quant_experiment_units,dayu_platform.quant_experiment_arms
    TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,assessment_execution_evidence_id,evidence_version) ON dayu_platform.agent_assessments
    TO dayu_platform_function_owner;
GRANT SELECT,INSERT ON dayu_platform.agent_assessment_execution_evidence,dayu_platform.unit_primary_treatment_bindings
    TO dayu_platform_function_owner;

CREATE TRIGGER staged_q34_cancel_immutable BEFORE UPDATE OR DELETE
    ON dayu_platform.agent_assessment_execution_evidence FOR EACH ROW
    EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER staged_q34_cancel_no_truncate BEFORE TRUNCATE
    ON dayu_platform.agent_assessment_execution_evidence FOR EACH STATEMENT
    EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.agent_assessment_execution_evidence ENABLE ALWAYS TRIGGER staged_q34_cancel_immutable;
ALTER TABLE dayu_platform.agent_assessment_execution_evidence ENABLE ALWAYS TRIGGER staged_q34_cancel_no_truncate;
CREATE TRIGGER staged_q39_cancel_immutable BEFORE UPDATE OR DELETE
    ON dayu_platform.unit_primary_treatment_bindings FOR EACH ROW
    EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER staged_q39_cancel_no_truncate BEFORE TRUNCATE
    ON dayu_platform.unit_primary_treatment_bindings FOR EACH STATEMENT
    EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.unit_primary_treatment_bindings ENABLE ALWAYS TRIGGER staged_q39_cancel_immutable;
ALTER TABLE dayu_platform.unit_primary_treatment_bindings ENABLE ALWAYS TRIGGER staged_q39_cancel_no_truncate;
