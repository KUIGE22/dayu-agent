-- 原解析器的重放摘要与数据库从 O01 重建的规范投影必须一致。
CREATE FUNCTION dayu_platform._verify_staged_accepted_assessment_v1(
    p_raw bytea,p_echo jsonb,p_items jsonb,p_replay_sha text
) RETURNS jsonb
LANGUAGE plpgsql IMMUTABLE STRICT SECURITY INVOKER
SET search_path=pg_catalog,pg_temp
AS $body$
DECLARE
    doc jsonb;
    decision text;
    invalid constant text:='STAGED_ACCEPTED_ASSESSMENT_INVALID';
    flags constant text[]:=ARRAY['DATA_INSUFFICIENT','EVIDENCE_CONFLICT','EVENT_RISK','FUNDAMENTAL_DOWNSIDE',
        'LIQUIDITY_RISK','MODEL_UNCERTAINTY','VALUATION_RISK'];
    whitespace constant integer[]:=ARRAY[9,10,11,12,13,28,29,30,31,32,133,160,5760,8192,8193,8194,
        8195,8196,8197,8198,8199,8200,8201,8202,8232,8233,8239,8287,12288];
    nil constant text:='00000000-0000-0000-0000-000000000000';
BEGIN
    IF octet_length(p_raw) NOT BETWEEN 1 AND 65536
       OR nil IN (p_echo->>'experiment_id',p_echo->>'unit_id',p_echo->>'candidate_id',p_echo->>'evidence_bundle_id')
       OR p_echo->>'horizon_id'=''
       OR ascii(left(p_echo->>'horizon_id',1))=ANY(whitespace)
       OR ascii(right(p_echo->>'horizon_id',1))=ANY(whitespace)
       OR EXISTS (SELECT 1 FROM jsonb_array_elements(p_items) WITH ORDINALITY i(item,n)
                  WHERE i.item->0 IS DISTINCT FROM to_jsonb(i.n-1) OR i.item->>1=nil) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- C1 已要求内层为规范 JSON，由原 codec 独立重验。
    doc:=dayu_platform.parse_pg_retained_canonical_document_v1(p_raw)::jsonb;
    IF p_replay_sha IS DISTINCT FROM encode(sha256(convert_to('DAYU_LOCAL_AGENT_ASSESSMENT_V1_PARSE','UTF8')
            ||decode('00','hex')||p_raw),'hex') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    decision:=doc->>'decision';
    IF (jsonb_typeof(doc)='object' AND doc @> p_echo
        AND doc-ARRAY(SELECT jsonb_object_keys(p_echo))-ARRAY['decision','confidence_ppm','claims','citations','risk_flags']='{}'::jsonb
        AND decision IN ('SUPPORT','CAUTION','REJECT','ABSTAIN')
        AND jsonb_typeof(doc->'confidence_ppm')='number' AND (doc->>'confidence_ppm')::numeric BETWEEN 0 AND 1000000
        AND (decision<>'ABSTAIN' OR doc->>'confidence_ppm'='0')
        AND jsonb_typeof(doc->'claims')='array' AND jsonb_typeof(doc->'citations')='array'
        AND jsonb_typeof(doc->'risk_flags')='array') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF EXISTS (
        SELECT 1 FROM jsonb_array_elements(doc->'risk_flags') WITH ORDINALITY r(flag,n)
        WHERE (jsonb_typeof(r.flag)='string' AND (r.flag#>>'{}')=ANY(flags)
               AND (r.n=1 OR (doc->'risk_flags'->>(r.n::integer-2)) COLLATE "C"<(r.flag#>>'{}') COLLATE "C")) IS NOT TRUE
    ) OR EXISTS (
        SELECT 1 FROM jsonb_array_elements(doc->'claims') WITH ORDINALITY c(claim,n)
        WHERE (jsonb_typeof(c.claim)='object'
          AND c.claim-ARRAY['claim_ordinal','claim_id','kind','display_text','citation_ordinals']='{}'::jsonb
          AND c.claim->'claim_ordinal'=to_jsonb(c.n-1) AND c.claim->>'claim_id'='C'||lpad((c.n-1)::text,4,'0')
          AND c.claim->>'kind' IN ('THESIS','UNCERTAINTY')
          AND jsonb_typeof(c.claim->'display_text')='string'
          AND octet_length(c.claim->>'display_text') BETWEEN 1 AND 800
          AND jsonb_typeof(c.claim->'citation_ordinals')='array') IS NOT TRUE
    ) OR EXISTS (
        SELECT 1 FROM jsonb_array_elements(doc->'citations') WITH ORDINALITY c(citation,n)
        WHERE (jsonb_typeof(c.citation)='object'
          AND c.citation-ARRAY['citation_ordinal','bundle_item_ordinal','evidence_id','evidence_version','evidence_sha256','claim_target']='{}'::jsonb
          AND c.citation->'citation_ordinal'=to_jsonb(c.n-1)
          AND jsonb_typeof(c.citation->'bundle_item_ordinal')='number'
          AND (c.citation->>'bundle_item_ordinal')::numeric BETWEEN 0 AND jsonb_array_length(p_items)-1
          AND (p_items->(c.citation->>'bundle_item_ordinal')::integer)
            =jsonb_build_array(c.citation->'bundle_item_ordinal',c.citation->'evidence_id',
                               c.citation->'evidence_version',c.citation->'evidence_sha256')
          AND (c.citation->>'claim_target'='DECISION'
               OR EXISTS (SELECT 1 FROM jsonb_array_elements(doc->'claims') t
                          WHERE c.citation->>'claim_target'='CLAIM:'||(t->>'claim_id'))
               OR EXISTS (SELECT 1 FROM jsonb_array_elements_text(doc->'risk_flags') f
                          WHERE c.citation->>'claim_target'='RISK_FLAG:'||f))) IS NOT TRUE
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF EXISTS (
        SELECT 1 FROM jsonb_array_elements(doc->'claims') c
        CROSS JOIN LATERAL (
            SELECT count(*) AS total,count(DISTINCT k.n) AS distinct_count,
                bool_and(CASE WHEN jsonb_typeof(k.n)='number'
                                   AND (k.n#>>'{}')::numeric BETWEEN 0 AND jsonb_array_length(doc->'citations')-1
                              THEN (doc->'citations'->(k.n#>>'{}')::integer->>'claim_target')='CLAIM:'||(c->>'claim_id')
                              ELSE false END) AS matched
            FROM jsonb_array_elements(c->'citation_ordinals') k(n)
        ) refs
        WHERE (refs.total>0 AND refs.total=refs.distinct_count AND refs.matched) IS NOT TRUE
    ) OR EXISTS (
        SELECT 1 FROM jsonb_array_elements_text(doc->'risk_flags') f
        WHERE NOT EXISTS (SELECT 1 FROM jsonb_array_elements(doc->'citations') c WHERE c->>'claim_target'='RISK_FLAG:'||f)
    ) OR (decision='ABSTAIN' AND (NOT (doc->'claims' @> '[{"kind":"UNCERTAINTY"}]')
                                 OR doc->'claims' @> '[{"kind":"THESIS"}]'))
      OR (decision<>'ABSTAIN' AND (NOT (doc->'claims' @> '[{"kind":"THESIS"}]')
                                  OR NOT (doc->'citations' @> '[{"claim_target":"DECISION"}]')))
      OR (decision IN ('CAUTION','REJECT') AND NOT (doc->'claims' @> '[{"kind":"UNCERTAINTY"}]')) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN doc;
END;
$body$;

CREATE FUNCTION dayu_platform._staged_assessment_digest_v1(p_domain text,p_value jsonb)
RETURNS text LANGUAGE sql IMMUTABLE STRICT SECURITY INVOKER
SET search_path=pg_catalog,pg_temp
AS $body$
    SELECT encode(sha256(convert_to(p_domain,'UTF8')||decode('00','hex')
        ||dayu_platform.encode_pg_retained_json_value_v1(p_value::json,1)),'hex')
$body$;

CREATE FUNCTION dayu_platform.stage_accepted_assessment_v1(
    p_tenant uuid,p_invocation uuid,p_invocation_version bigint,p_intent_sha text,
    p_result uuid,p_result_version bigint,p_result_sha text,p_replay_sha text
) RETURNS dayu_platform.unit_primary_treatment_bindings
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    invocation dayu_platform.agent_research_invocations;
    job record;
    unit_row dayu_platform.quant_experiment_units;
    source record;
    result_at timestamptz;
    created timestamptz;
    payload json;
    raw bytea;
    doc jsonb;
    evidence dayu_platform.agent_assessment_execution_evidence;
    assessment dayu_platform.agent_assessments;
    binding dayu_platform.unit_primary_treatment_bindings;
    retained_evidence dayu_platform.agent_assessment_execution_evidence;
    retained_assessment dayu_platform.agent_assessments;
    retained_binding dayu_platform.unit_primary_treatment_bindings;
    claims dayu_platform.agent_assessment_claims[];
    flags dayu_platform.agent_assessment_risk_flags[];
    citations dayu_platform.agent_assessment_citations[];
    invalid constant text:='STAGED_ACCEPTED_ASSESSMENT_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('session_replication_role')<>'origin'
       OR (p_intent_sha COLLATE "C"~'^[0-9a-f]{64}$' AND p_result_sha COLLATE "C"~'^[0-9a-f]{64}$'
        AND p_replay_sha COLLATE "C"~'^[0-9a-f]{64}$') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT i.* INTO STRICT invocation FROM dayu_platform.agent_research_invocations i
    WHERE (i.tenant_id,i.invocation_id,i.invocation_version,i.intent_sha256,i.role)
        =(p_tenant,p_invocation,p_invocation_version,p_intent_sha::character(64),'PRIMARY');
    SELECT j.state,j.cancel_requested_at,j.deadline_at INTO STRICT job FROM dayu_platform.job_runs j
    WHERE (j.tenant_id,j.id)=(p_tenant,invocation.job_run_id) FOR SHARE NOWAIT;
    SELECT u.* INTO STRICT unit_row FROM dayu_platform.quant_experiment_units u
    WHERE (u.tenant_id,u.unit_id,u.unit_version,u.unit_sha256)
        =(invocation.tenant_id,invocation.unit_id,invocation.unit_version,invocation.unit_sha256)
    FOR UPDATE NOWAIT;
    SELECT s.* INTO STRICT source
    FROM dayu_platform.read_staged_research_assessment_source_v1(p_tenant,p_invocation,p_invocation_version,p_intent_sha) s
    WHERE (s.result_id,s.result_version,s.result_sha256)=(p_result,p_result_version,p_result_sha);
    SELECT r.committed_at INTO STRICT result_at FROM dayu_platform.agent_research_invocation_results r
    WHERE (r.tenant_id,r.invocation_id,r.invocation_version,r.intent_sha256)
        =(p_tenant,p_invocation,p_invocation_version,p_intent_sha::character(64));
    payload:=dayu_platform.parse_pg_retained_canonical_document_v1(source.result_bytes)->'evidence'->'payload';
    raw:=dayu_platform.decode_pg_retained_canonical_base64_v1(payload->>'canonical_bytes');
    IF (payload->>'schema_name'='AgentAssessmentV1' AND payload->>'schema_version'='1'
        AND payload->>'sha256'=encode(sha256(raw),'hex')) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    doc:=dayu_platform._verify_staged_accepted_assessment_v1(raw,jsonb_build_object(
        'schema_name','AgentAssessmentV1','schema_version',1,
        'experiment_id',source.experiment_id,'unit_id',source.unit_id,'candidate_id',source.candidate_id,
        'security_id',source.security_id,'horizon_id',source.horizon_id,'evidence_bundle_id',source.evidence_bundle_id,
        'evidence_bundle_version',source.evidence_bundle_version,'evidence_bundle_sha256',source.evidence_bundle_sha256),
        source.bundle_items_json::jsonb,p_replay_sha);

    SELECT e.* INTO retained_evidence FROM dayu_platform.agent_assessment_execution_evidence e
    WHERE (e.tenant_id,e.invocation_id,e.invocation_version,e.intent_sha256)
        =(p_tenant,p_invocation,p_invocation_version,p_intent_sha::character(64));
    created:=coalesce(retained_evidence.created_at,clock_timestamp());
    IF created<result_at OR NOT isfinite(created) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    evidence:=jsonb_populate_record(NULL::dayu_platform.agent_assessment_execution_evidence,
        to_jsonb(invocation)||jsonb_build_object(
            'assessment_execution_evidence_id',dayu_platform._economic_uuid_v1_internal(
                convert_to('DAYU_STAGED_ACCEPTED_EVIDENCE_ID_V1','UTF8')||decode('00','hex')||decode(p_result_sha,'hex')),
            'evidence_version',1,'result_id',p_result,'result_version',p_result_version,'result_sha256',p_result_sha,
            'validator_version',1,'execution_contract_sha256',encode(sha256(convert_to('AgentAssessmentV1:accepted','UTF8')),'hex'),
            'prompt_schema_sha256',dayu_platform._staged_assessment_digest_v1('DAYU_STAGED_ASSESSMENT_PROMPT_SCOPE_V1',
                jsonb_build_array('AgentAssessmentV1',1,invocation.evidence_bundle_sha256)),
            'model_pricing_budget_sha256',dayu_platform._staged_assessment_digest_v1('DAYU_STAGED_ASSESSMENT_BUDGET_SCOPE_V1',
                jsonb_build_array(invocation.pricing_snapshot_sha256,invocation.budget_policy_sha256,invocation.reservation_fingerprint)),
            'raw_result_sha256',payload->>'sha256','evidence_state',CASE WHEN doc->>'decision'='ABSTAIN' THEN 'ABSTAINED' ELSE 'VALIDATED' END,
            'consumption_disposition','USABLE','created_at',created));
    evidence.evidence_sha256:=dayu_platform._staged_assessment_digest_v1('DAYU_STAGED_ACCEPTED_EVIDENCE_V1',
        jsonb_build_array(to_jsonb(evidence)-'evidence_sha256',source.envelope_sha256,p_replay_sha));
    assessment:=jsonb_populate_record(NULL::dayu_platform.agent_assessments,to_jsonb(evidence)||jsonb_build_object(
        'assessment_id',dayu_platform._economic_uuid_v1_internal(
            convert_to('DAYU_STAGED_ACCEPTED_ASSESSMENT_ID_V1','UTF8')||decode('00','hex')||decode(evidence.evidence_sha256,'hex')),
        'assessment_version',1,'decision',doc->>'decision','confidence_ppm',doc->'confidence_ppm',
        'expected_claim_count',jsonb_array_length(doc->'claims'),'expected_risk_flag_count',jsonb_array_length(doc->'risk_flags'),
        'expected_citation_count',jsonb_array_length(doc->'citations'),'content_root_sha256',p_replay_sha,
        'state','SEALED','row_version',1,'sealed_at',created));
    assessment.assessment_sha256:=dayu_platform._staged_assessment_digest_v1('DAYU_STAGED_ACCEPTED_ASSESSMENT_V1',
        to_jsonb(assessment)-'assessment_sha256');
    binding:=jsonb_populate_record(NULL::dayu_platform.unit_primary_treatment_bindings,
        to_jsonb(evidence)||to_jsonb(assessment)||jsonb_build_object(
            'binding_id',dayu_platform._economic_uuid_v1_internal(
                convert_to('DAYU_STAGED_ACCEPTED_BINDING_ID_V1','UTF8')||decode('00','hex')||decode(assessment.assessment_sha256,'hex')),
            'assessment_present',true,'assessment_state',assessment.state,'a1_arm_code','A1','a2_arm_code','A2',
            'assessment_ref_sha256',dayu_platform._staged_assessment_digest_v1('DAYU_STAGED_ASSESSMENT_REF_V1',
                jsonb_build_array(assessment.assessment_id,assessment.assessment_version,assessment.assessment_sha256))));
    SELECT a.arm_id,z.arm_id INTO STRICT binding.a1_arm_id,binding.a2_arm_id
    FROM dayu_platform.quant_experiment_arms a JOIN dayu_platform.quant_experiment_arms z
         USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,a.arm_code,z.arm_code)
        =(invocation.tenant_id,invocation.experiment_id,invocation.experiment_version,invocation.experiment_config_sha256,'A1','A2');
    binding.binding_sha256:=dayu_platform._staged_assessment_digest_v1('DAYU_STAGED_ACCEPTED_BINDING_V1',
        to_jsonb(binding)-'binding_sha256');

    -- 从已独立校验的对象和原证据包派生三个子表的完整行。
    claims:=ARRAY(
        SELECT jsonb_populate_record(NULL::dayu_platform.agent_assessment_claims,to_jsonb(assessment)||jsonb_build_object(
            'claim_ordinal',c->'claim_ordinal','claim_id',c->'claim_id','claim_kind',c->'kind','display_text',c->'display_text',
            'claim_sha256',dayu_platform._staged_assessment_digest_v1('DAYU_STAGED_ASSESSMENT_CLAIM_V1',
                jsonb_build_array(assessment.assessment_sha256,c))))
        FROM jsonb_array_elements(doc->'claims') WITH ORDINALITY q(c,n) ORDER BY n);
    flags:=ARRAY(
        SELECT jsonb_populate_record(NULL::dayu_platform.agent_assessment_risk_flags,to_jsonb(assessment)||jsonb_build_object(
            'flag_ordinal',n-1,'risk_flag',f,
            'flag_sha256',dayu_platform._staged_assessment_digest_v1('DAYU_STAGED_ASSESSMENT_FLAG_V1',
                jsonb_build_array(assessment.assessment_sha256,n-1,f))))
        FROM jsonb_array_elements_text(doc->'risk_flags') WITH ORDINALITY q(f,n) ORDER BY n);
    citations:=ARRAY(
        SELECT jsonb_populate_record(NULL::dayu_platform.agent_assessment_citations,
            to_jsonb(assessment)||to_jsonb(i)||jsonb_build_object(
            'citation_ordinal',c->'citation_ordinal','bundle_item_ordinal',i.item_ordinal,
            'created_at',created,'target_kind',CASE WHEN c->>'claim_target' LIKE 'RISK_FLAG:%' THEN 'RISK'
                ELSE split_part(c->>'claim_target',':',1) END,
            'target_claim_id',CASE WHEN c->>'claim_target' LIKE 'CLAIM:%' THEN split_part(c->>'claim_target',':',2) END,
            'target_risk_flag',CASE WHEN c->>'claim_target' LIKE 'RISK_FLAG:%' THEN split_part(c->>'claim_target',':',2) END,
            'citation_sha256',dayu_platform._staged_assessment_digest_v1('DAYU_STAGED_ASSESSMENT_CITATION_V1',
                jsonb_build_array(assessment.assessment_sha256,c,i.item_sha256))))
        FROM jsonb_array_elements(doc->'citations') WITH ORDINALITY q(c,n)
        JOIN dayu_platform.quant_evidence_bundle_items i
          ON (i.tenant_id,i.evidence_bundle_id,i.evidence_bundle_version,i.evidence_bundle_sha256,i.item_ordinal)
           =(invocation.tenant_id,invocation.evidence_bundle_id,invocation.evidence_bundle_version,invocation.evidence_bundle_sha256,
             (c->>'bundle_item_ordinal')::integer)
          AND (i.artifact_id,i.artifact_version,i.artifact_content_sha256::text)
            =((c->>'evidence_id')::uuid,(c->>'evidence_version')::bigint,c->>'evidence_sha256')
        ORDER BY n);
    IF cardinality(citations)<>assessment.expected_citation_count THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT b.* INTO retained_binding FROM dayu_platform.unit_primary_treatment_bindings b
    WHERE (b.tenant_id,b.unit_id,b.unit_version,b.unit_sha256)=(unit_row.tenant_id,unit_row.unit_id,unit_row.unit_version,unit_row.unit_sha256);
    IF retained_evidence.assessment_execution_evidence_id IS NULL AND retained_binding.binding_id IS NULL THEN
        IF (unit_row.unit_state,unit_row.row_version,unit_row.last_transition_source_kind)
            IS DISTINCT FROM ('ELIGIBLE',1::bigint,'ELIGIBILITY_RESOLUTION')
           OR (job.state IN ('leased','succeeded') AND job.cancel_requested_at IS NULL
               AND isfinite(job.deadline_at) AND clock_timestamp()<job.deadline_at) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        INSERT INTO dayu_platform.agent_assessment_execution_evidence SELECT (evidence).* RETURNING * INTO retained_evidence;
        INSERT INTO dayu_platform.agent_assessments SELECT (assessment).*;
        INSERT INTO dayu_platform.agent_assessment_claims SELECT c.* FROM unnest(claims) c;
        INSERT INTO dayu_platform.agent_assessment_risk_flags SELECT f.* FROM unnest(flags) f;
        INSERT INTO dayu_platform.agent_assessment_citations SELECT c.* FROM unnest(citations) c;
        INSERT INTO dayu_platform.unit_primary_treatment_bindings SELECT (binding).* RETURNING * INTO retained_binding;
    END IF;
    SELECT a.* INTO STRICT retained_assessment FROM dayu_platform.agent_assessments a
    WHERE (a.tenant_id,a.assessment_id,a.assessment_version)=(p_tenant,assessment.assessment_id,assessment.assessment_version);
    IF retained_evidence IS DISTINCT FROM evidence OR retained_assessment IS DISTINCT FROM assessment
       OR retained_binding IS DISTINCT FROM binding OR claims IS DISTINCT FROM ARRAY(
            SELECT c FROM dayu_platform.agent_assessment_claims c
            WHERE (c.tenant_id,c.assessment_id,c.assessment_version)=(p_tenant,assessment.assessment_id,assessment.assessment_version)
            ORDER BY c.claim_ordinal)
       OR flags IS DISTINCT FROM ARRAY(
            SELECT f FROM dayu_platform.agent_assessment_risk_flags f
            WHERE (f.tenant_id,f.assessment_id,f.assessment_version)=(p_tenant,assessment.assessment_id,assessment.assessment_version)
            ORDER BY f.flag_ordinal)
       OR citations IS DISTINCT FROM ARRAY(
            SELECT c FROM dayu_platform.agent_assessment_citations c
            WHERE (c.tenant_id,c.assessment_id,c.assessment_version)=(p_tenant,assessment.assessment_id,assessment.assessment_version)
            ORDER BY c.citation_ordinal) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN retained_binding;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception OR check_violation THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN lock_not_available THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='STAGED_ACCEPTED_ASSESSMENT_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform._verify_staged_accepted_assessment_v1(bytea,jsonb,jsonb,text)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._staged_assessment_digest_v1(text,jsonb) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.stage_accepted_assessment_v1(uuid,uuid,bigint,text,uuid,bigint,text,text)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._verify_staged_accepted_assessment_v1(bytea,jsonb,jsonb,text),
    dayu_platform._staged_assessment_digest_v1(text,jsonb),
    dayu_platform.stage_accepted_assessment_v1(uuid,uuid,bigint,text,uuid,bigint,text,text)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.stage_accepted_assessment_v1(uuid,uuid,bigint,text,uuid,bigint,text,text)
TO dayu_platform_system_executor;
GRANT SELECT,INSERT ON dayu_platform.agent_assessments,dayu_platform.agent_assessment_claims,
    dayu_platform.agent_assessment_citations,dayu_platform.agent_assessment_risk_flags
TO dayu_platform_function_owner;

CREATE TRIGGER staged_sealed_assessment_immutable BEFORE UPDATE OR DELETE ON dayu_platform.agent_assessments
FOR EACH ROW WHEN (OLD.state='SEALED') EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.agent_assessments ENABLE ALWAYS TRIGGER staged_sealed_assessment_immutable;
CREATE TRIGGER staged_accepted_evidence_immutable BEFORE UPDATE OR DELETE ON dayu_platform.agent_assessment_execution_evidence
FOR EACH ROW WHEN (OLD.evidence_state IN ('VALIDATED','ABSTAINED')) EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.agent_assessment_execution_evidence ENABLE ALWAYS TRIGGER staged_accepted_evidence_immutable;
CREATE TRIGGER staged_accepted_binding_immutable BEFORE UPDATE OR DELETE ON dayu_platform.unit_primary_treatment_bindings
FOR EACH ROW WHEN (OLD.assessment_present) EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.unit_primary_treatment_bindings ENABLE ALWAYS TRIGGER staged_accepted_binding_immutable;
DO $body$
DECLARE name text;
BEGIN
    FOREACH name IN ARRAY ARRAY['agent_assessment_claims','agent_assessment_risk_flags','agent_assessment_citations'] LOOP
        EXECUTE format('CREATE TRIGGER staged_assessment_member_immutable BEFORE UPDATE OR DELETE ON dayu_platform.%I
                        FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1()',name);
        EXECUTE format('ALTER TABLE dayu_platform.%I ENABLE ALWAYS TRIGGER staged_assessment_member_immutable',name);
    END LOOP;
END;
$body$;
