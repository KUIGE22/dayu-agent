-- 从封存 Q07/Q08 核对引用摘要。精确字节比对同时固定解析器在引用校验之前所检查的结构和回显身份。
CREATE FUNCTION dayu_platform._verify_assessment_citation_digest_rejection_v1(
    p_unit dayu_platform.quant_experiment_units,p_raw bytea
) RETURNS boolean
LANGUAGE plpgsql STABLE STRICT SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    assessment json;
    citation json;
    source_item dayu_platform.quant_evidence_bundle_items;
    cited_sha text;
    display_text text;
    nil_uuid constant uuid:='00000000-0000-0000-0000-000000000000';
BEGIN
    IF octet_length(p_raw)>65536
       OR nil_uuid IN (p_unit.experiment_id,p_unit.unit_id,p_unit.candidate_id,p_unit.evidence_bundle_id)
       OR p_unit.horizon_id COLLATE "C" !~ '^[A-Za-z0-9_.:-]+$' THEN
        RETURN false;
    END IF;
    assessment:=dayu_platform.parse_pg_retained_canonical_document_v1(p_raw);
    citation:=assessment->'citations'->0;
    cited_sha:=citation->>'evidence_sha256';
    display_text:=assessment->'claims'->0->>'display_text';
    IF (cited_sha COLLATE "C" ~ '^[0-9a-f]{64}$' AND octet_length(display_text) BETWEEN 1 AND 800) IS NOT TRUE THEN
        RETURN false;
    END IF;
    SELECT i.* INTO source_item FROM dayu_platform.quant_evidence_bundles b
    JOIN dayu_platform.quant_evidence_bundle_items i
      USING (tenant_id,evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256)
    WHERE (b.tenant_id,b.evidence_bundle_id,b.evidence_bundle_version,b.evidence_bundle_sha256)
        =(p_unit.tenant_id,p_unit.evidence_bundle_id,p_unit.evidence_bundle_version,p_unit.evidence_bundle_sha256)
      AND b.state='SEALED' AND i.item_ordinal<b.expected_item_count
      AND i.item_ordinal::text=citation->>'bundle_item_ordinal';
    IF NOT FOUND OR source_item.artifact_id=nil_uuid OR source_item.artifact_content_sha256::text=cited_sha THEN
        RETURN false;
    END IF;
    RETURN p_raw=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema_name','AgentAssessmentV1','schema_version',1,
        'experiment_id',p_unit.experiment_id,'unit_id',p_unit.unit_id,
        'candidate_id',p_unit.candidate_id,'security_id',p_unit.security_id,
        'evidence_bundle_id',p_unit.evidence_bundle_id,'evidence_bundle_version',p_unit.evidence_bundle_version,
        'evidence_bundle_sha256',p_unit.evidence_bundle_sha256,'horizon_id',p_unit.horizon_id,
        'decision','ABSTAIN','confidence_ppm',0,'risk_flags',json_build_array(),
        'claims',json_build_array(json_build_object(
            'claim_ordinal',0,'claim_id','C0000','kind','UNCERTAINTY',
            'display_text',display_text,'citation_ordinals',json_build_array(0))),
        'citations',json_build_array(json_build_object(
            'citation_ordinal',0,'bundle_item_ordinal',source_item.item_ordinal,
            'evidence_id',source_item.artifact_id,'evidence_version',source_item.artifact_version,
            'evidence_sha256',cited_sha,'claim_target','CLAIM:C0000'))),1);
END;
$body$;
ALTER FUNCTION dayu_platform._verify_assessment_citation_digest_rejection_v1(dayu_platform.quant_experiment_units,bytea)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._verify_assessment_citation_digest_rejection_v1(dayu_platform.quant_experiment_units,bytea)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

-- 从原 C1 推导拒绝原因，生成 Q34 与无评估的共享 Q39。
CREATE FUNCTION dayu_platform.stage_assessment_rejection_v1(
    p_tenant uuid,p_invocation uuid,p_invocation_version bigint,p_intent_sha character,
    p_result uuid,p_result_version bigint,p_result_sha character
) RETURNS dayu_platform.unit_primary_treatment_bindings
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    invocation dayu_platform.agent_research_invocations;
    job record;
    unit_row dayu_platform.quant_experiment_units;
    result_row dayu_platform.agent_research_invocation_results;
    source dayu_platform.agent_run_outcome_commits;
    document json;
    payload json;
    raw bytea;
    failure_code text;
    execution_contract text;
    evidence dayu_platform.agent_assessment_execution_evidence;
    retained_evidence dayu_platform.agent_assessment_execution_evidence;
    binding dayu_platform.unit_primary_treatment_bindings;
    retained_binding dayu_platform.unit_primary_treatment_bindings;
    invalid constant text:='STAGED_ASSESSMENT_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('session_replication_role') IS DISTINCT FROM 'origin' OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    SELECT i.* INTO STRICT invocation FROM dayu_platform.agent_research_invocations i
    WHERE (i.tenant_id,i.invocation_id,i.invocation_version,i.intent_sha256,i.role)
        =(p_tenant,p_invocation,p_invocation_version,p_intent_sha,'PRIMARY');
    SELECT j.state,j.cancel_requested_at,j.deadline_at INTO STRICT job FROM dayu_platform.job_runs j
    WHERE (j.tenant_id,j.id)=(p_tenant,invocation.job_run_id) FOR SHARE NOWAIT;
    SELECT u.* INTO STRICT unit_row FROM dayu_platform.quant_experiment_units u
    WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
           u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256,
           u.unit_id,u.unit_version,u.unit_sha256,u.candidate_id,u.security_id,
           u.evidence_bundle_id,u.evidence_bundle_version,u.evidence_bundle_sha256,u.eligibility_result)
        =(invocation.tenant_id,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256,
          invocation.decision_batch_id,invocation.decision_batch_version,invocation.decision_batch_sha256,
          invocation.unit_id,invocation.unit_version,invocation.unit_sha256,invocation.candidate_id,invocation.security_id,
          invocation.evidence_bundle_id,invocation.evidence_bundle_version,invocation.evidence_bundle_sha256,'ELIGIBLE')
    FOR UPDATE NOWAIT;
    SELECT r.* INTO STRICT result_row FROM dayu_platform.agent_research_invocation_results r
    WHERE (r.tenant_id,r.invocation_id,r.invocation_version,r.intent_sha256,
           r.result_id,r.result_version,r.result_sha256,r.host_outcome,r.consumption_disposition)
        =(p_tenant,p_invocation,p_invocation_version,p_intent_sha,
          p_result,p_result_version,p_result_sha,'RESULT_COMMITTED','USABLE');
    SELECT o.* INTO STRICT source FROM dayu_platform.agent_run_outcome_commits o
    WHERE (o.tenant_id,o.job_run_id,o.correlation_id,o.reserved_host_run_id,o.sink_key_sha256,
           o.envelope_sha256,o.result_document_sha256,o.original_invocation_attempt_id,o.completing_attempt_id,o.host_outcome)
        =(invocation.tenant_id,invocation.job_run_id,invocation.correlation_id,invocation.reserved_host_run_id,
          invocation.sink_key_sha256,result_row.generic_envelope_sha256,result_row.generic_result_document_sha256,
          result_row.original_invocation_attempt_id,result_row.completing_attempt_id,'RESULT_COMMITTED');
    IF (result_row.sink_key_sha256=source.sink_key_sha256 AND result_row.result_bytes=source.result_document_bytes
        AND result_row.committed_at=source.committed_at AND isfinite(source.committed_at)
        AND invocation.created_at<=source.committed_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- 外层由原 O01 校验并持久化，拒绝码必须从已提交的内层字节推导。
    document:=dayu_platform.parse_pg_retained_canonical_document_v1(source.result_document_bytes);
    payload:=document->'evidence'->'payload';
    raw:=dayu_platform.decode_pg_retained_canonical_base64_v1(payload->>'canonical_bytes');
    IF (document->>'host_invocation_outcome'='RESULT_COMMITTED'
        AND payload->>'schema_name'='AgentAssessmentV1' AND payload->>'schema_version'='1'
        AND payload->>'sha256'=encode(sha256(raw),'hex')) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF raw=convert_to('{}','UTF8') THEN
        failure_code:='assessment_schema_invalid';
        execution_contract:='AgentAssessmentV1:empty-object-schema-rejection';
    ELSIF dayu_platform._verify_assessment_citation_digest_rejection_v1(unit_row,raw) THEN
        failure_code:='assessment_citation_invalid';
        execution_contract:='AgentAssessmentV1:citation-digest-rejection';
    ELSE
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT e.* INTO retained_evidence FROM dayu_platform.agent_assessment_execution_evidence e
    WHERE (e.tenant_id,e.invocation_id,e.invocation_version,e.intent_sha256)
        =(p_tenant,p_invocation,p_invocation_version,p_intent_sha);
    SELECT b.* INTO retained_binding FROM dayu_platform.unit_primary_treatment_bindings b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256,
           b.unit_id,b.unit_version,b.unit_sha256,b.candidate_id,b.security_id)
        =(unit_row.tenant_id,unit_row.experiment_id,unit_row.experiment_version,unit_row.experiment_config_sha256,
          unit_row.decision_batch_id,unit_row.decision_batch_version,unit_row.decision_batch_sha256,
          unit_row.unit_id,unit_row.unit_version,unit_row.unit_sha256,unit_row.candidate_id,unit_row.security_id);
    evidence:=jsonb_populate_record(NULL::dayu_platform.agent_assessment_execution_evidence,
        to_jsonb(invocation)||jsonb_build_object(
            'assessment_execution_evidence_id',dayu_platform._economic_uuid_v1_internal(
                convert_to('DAYU_STAGED_ASSESSMENT_REJECTION_ID_V1','UTF8')||decode('00','hex')||decode(p_result_sha,'hex')),
            'evidence_version',1,'result_id',p_result,'result_version',p_result_version,'result_sha256',p_result_sha,
            'validator_version',1,
            'execution_contract_sha256',encode(sha256(convert_to(execution_contract,'UTF8')),'hex'),
            'prompt_schema_sha256',encode(sha256(dayu_platform.encode_pg_retained_json_value_v1(
                json_build_array('AgentAssessmentV1',1,unit_row.evidence_bundle_sha256),1)),'hex'),
            'model_pricing_budget_sha256',encode(sha256(dayu_platform.encode_pg_retained_json_value_v1(
                json_build_array(invocation.pricing_snapshot_sha256,invocation.budget_policy_sha256,invocation.reservation_fingerprint),1)),'hex'),
            'raw_result_sha256',payload->>'sha256','evidence_state','OUTPUT_REJECTED','consumption_disposition','USABLE',
            'failure_code',failure_code,'created_at',coalesce(retained_evidence.created_at,clock_timestamp())));
    evidence.evidence_sha256:=encode(sha256(dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
        'DAYU_STAGED_ASSESSMENT_OUTPUT_REJECTION_V1',to_jsonb(evidence)-'evidence_sha256',
        source.envelope_sha256,source.result_document_sha256,result_row.usage_observation_sha256),1)),'hex');
    binding:=jsonb_populate_record(NULL::dayu_platform.unit_primary_treatment_bindings,
        to_jsonb(evidence)||jsonb_build_object(
            'binding_id',dayu_platform._economic_uuid_v1_internal(
                convert_to('DAYU_STAGED_REJECTED_ASSESSMENT_BINDING_ID_V1','UTF8')||decode('00','hex')||decode(evidence.evidence_sha256,'hex')),
            'assessment_present',false,'assessment_ref_sha256',encode(sha256(
                convert_to('DAYU_ASSESSMENT_REF_V1','UTF8')||decode('00','hex')||convert_to('"NO_AS"','UTF8')),'hex'),
            'a1_arm_code','A1','a2_arm_code','A2'));
    SELECT a.arm_id,z.arm_id INTO STRICT binding.a1_arm_id,binding.a2_arm_id
    FROM dayu_platform.quant_experiment_arms a JOIN dayu_platform.quant_experiment_arms z
        USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,a.arm_code,z.arm_code)
        =(invocation.tenant_id,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256,'A1','A2');
    binding.binding_sha256:=encode(sha256(dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
        'DAYU_STAGED_REJECTED_ASSESSMENT_BINDING_V1',to_jsonb(binding)-'binding_sha256'),1)),'hex');

    IF (isfinite(evidence.created_at) AND evidence.created_at>=source.committed_at
        AND binding.a1_arm_id<>binding.a2_arm_id) IS NOT TRUE
       OR EXISTS (SELECT 1 FROM dayu_platform.agent_assessments a
           WHERE (a.tenant_id,a.invocation_id,a.invocation_version,a.intent_sha256)
                 =(p_tenant,p_invocation,p_invocation_version,p_intent_sha)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF retained_evidence.assessment_execution_evidence_id IS NOT NULL OR retained_binding.binding_id IS NOT NULL THEN
        IF retained_evidence IS DISTINCT FROM evidence OR retained_binding IS DISTINCT FROM binding THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        RETURN retained_binding;
    END IF;
    IF (unit_row.unit_state,unit_row.row_version,unit_row.last_transition_source_kind)
        IS DISTINCT FROM ('ELIGIBLE',1::bigint,'ELIGIBILITY_RESOLUTION')
       OR (job.state IN ('leased','succeeded') AND job.cancel_requested_at IS NULL
           AND isfinite(job.deadline_at) AND clock_timestamp()<job.deadline_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    INSERT INTO dayu_platform.agent_assessment_execution_evidence SELECT (evidence).*;
    INSERT INTO dayu_platform.unit_primary_treatment_bindings SELECT (binding).*;
    RETURN binding;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN lock_not_available THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_ASSESSMENT_SOURCE_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform.stage_assessment_rejection_v1(uuid,uuid,bigint,character,uuid,bigint,character)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform.stage_assessment_rejection_v1(uuid,uuid,bigint,character,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.stage_assessment_rejection_v1(uuid,uuid,bigint,character,uuid,bigint,character)
TO dayu_platform_system_executor;
GRANT SELECT ON dayu_platform.agent_research_invocations,dayu_platform.agent_research_invocation_results,
    dayu_platform.agent_run_outcome_commits,dayu_platform.quant_experiment_units,dayu_platform.quant_experiment_arms,
    dayu_platform.quant_evidence_bundles,dayu_platform.quant_evidence_bundle_items
TO dayu_platform_function_owner;
-- PostgreSQL 要求持有 UPDATE 列权限才可锁行。原样锁定单元，主键更新由触发器拒绝。
GRANT UPDATE (unit_id) ON dayu_platform.quant_experiment_units TO dayu_platform_function_owner;
CREATE TRIGGER staged_rejection_unit_identity_v1 BEFORE UPDATE OF unit_id ON dayu_platform.quant_experiment_units
FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.quant_experiment_units ENABLE ALWAYS TRIGGER staged_rejection_unit_identity_v1;
GRANT SELECT (tenant_id,invocation_id,invocation_version,intent_sha256)
ON dayu_platform.agent_assessments TO dayu_platform_function_owner;
GRANT SELECT,INSERT ON dayu_platform.agent_assessment_execution_evidence,dayu_platform.unit_primary_treatment_bindings
TO dayu_platform_function_owner;

CREATE TRIGGER staged_q34_rejected_immutable BEFORE UPDATE OR DELETE
    ON dayu_platform.agent_assessment_execution_evidence FOR EACH ROW
    WHEN (OLD.evidence_state='OUTPUT_REJECTED') EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.agent_assessment_execution_evidence ENABLE ALWAYS TRIGGER staged_q34_rejected_immutable;
CREATE TRIGGER staged_q39_rejected_immutable BEFORE UPDATE OR DELETE
    ON dayu_platform.unit_primary_treatment_bindings FOR EACH ROW
    WHEN (OLD.evidence_state='OUTPUT_REJECTED') EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.unit_primary_treatment_bindings ENABLE ALWAYS TRIGGER staged_q39_rejected_immutable;
