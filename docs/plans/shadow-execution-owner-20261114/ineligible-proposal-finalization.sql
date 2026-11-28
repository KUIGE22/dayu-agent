-- Staged O26 for complete all-INELIGIBLE decision batches.
CREATE FUNCTION dayu_platform._ineligible_proposal_digest_v1(p_kind text,p_content jsonb)
RETURNS character(64) LANGUAGE sql IMMUTABLE STRICT SECURITY INVOKER
SET search_path=pg_catalog,pg_temp
AS $body$
    SELECT encode(sha256(dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'content',p_content,'domain','dayu.u21.'||p_kind,'version',1),1)),'hex');
$body$;

CREATE FUNCTION dayu_platform._ineligible_proposal_scope_v1(p_parent dayu_platform.trade_proposals)
RETURNS jsonb LANGUAGE sql IMMUTABLE STRICT SECURITY INVOKER SET search_path=pg_catalog
AS $body$
    SELECT to_jsonb(p_parent)-ARRAY['proposal_id','proposal_version','proposal_sha256','input_fingerprint',
        'unit_manifest_root_sha256','security_manifest_root_sha256','proposal_policy_sha256',
        'baseline_treatment_root_sha256','proposal_line_root_sha256','reducer_version','expected_line_count',
        'fallback_count','cancelled_count','failed_closed_count','ineligible_count','state','row_version','created_at','sealed_at'];
$body$;

CREATE FUNCTION dayu_platform._staged_o26_proposal_expected_v1(
    p_batch dayu_platform.quant_decision_batches,p_arm text,p_stamp timestamptz,p_mixed boolean DEFAULT false
) RETURNS TABLE(proposal dayu_platform.trade_proposals,lines dayu_platform.trade_proposal_lines[])
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    baseline dayu_platform.baseline_allocation_batches%ROWTYPE;
    policy dayu_platform.quant_policy_snapshots%ROWTYPE;
    policy_identity record;
    parent dayu_platform.trade_proposals%ROWTYPE;
    member dayu_platform.trade_proposal_lines%ROWTYPE;
    source record;
    assessment record;
    validated dayu_platform.treatment_lines%ROWTYPE;
    native_treatment dayu_platform.treatment_lines%ROWTYPE;
    native_treatments dayu_platform.treatment_lines[]:=ARRAY[]::dayu_platform.treatment_lines[];
    a1 uuid;
    a2 uuid;
    anchor jsonb;
    scope jsonb;
    items jsonb:='[]'::jsonb;
    units jsonb:='[]'::jsonb;
    securities jsonb:='[]'::jsonb;
    treatments jsonb:='[]'::jsonb;
    line_items jsonb:='[]'::jsonb;
    ordinal integer:=0;
    invalid constant text:=CASE WHEN p_mixed THEN 'O26_PROPOSAL_SOURCE_INVALID' ELSE 'INELIGIBLE_BATCH_FINALIZATION_INVALID' END;
BEGIN
    IF p_batch.input_state NOT IN ('INPUT_COMPLETE','FROZEN')
       OR (p_mixed IS TRUE) IS DISTINCT FROM (p_batch.eligible_unit_count>0)
       OR p_batch.expected_unit_count NOT BETWEEN 1 AND 1024
       OR p_batch.expected_unit_count IS DISTINCT FROM p_batch.ineligible_unit_count+p_batch.eligible_unit_count
       OR p_batch.ineligible_expected_treatment_count IS DISTINCT FROM 3*p_batch.ineligible_unit_count
       OR p_batch.ineligible_expected_proposal_line_count IS DISTINCT FROM 3*p_batch.ineligible_unit_count
       OR p_stamp IS NULL OR NOT isfinite(p_stamp) OR p_stamp<p_batch.created_at THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT b.* INTO STRICT baseline FROM dayu_platform.baseline_allocation_batches b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256,b.arm_code)
        =(p_batch.tenant_id,p_batch.experiment_id,p_batch.experiment_version,p_batch.experiment_config_sha256,
          p_batch.decision_batch_id,p_batch.decision_batch_version,p_batch.decision_batch_sha256,p_arm)
      AND b.state='SEALED' AND b.expected_line_count=p_batch.expected_unit_count
      AND b.sealed_at IS NOT NULL AND b.sealed_at<=p_stamp;
    SELECT p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256,p.risk_t1_fallback_sha256
    INTO STRICT policy_identity FROM dayu_platform.quant_policy_snapshots p
    JOIN dayu_platform.quant_experiments e USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_batch.tenant_id,p_batch.experiment_id,p_batch.experiment_version,p_batch.experiment_config_sha256)
      AND (p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
        =(baseline.policy_snapshot_id,baseline.policy_snapshot_version,baseline.policy_snapshot_sha256)
      AND p.state='SEALED' AND p.sealed_at<=p_stamp;
    policy:=json_populate_record(NULL::dayu_platform.quant_policy_snapshots,to_json(policy_identity));
    IF p_mixed THEN
        SELECT p.* INTO STRICT policy FROM dayu_platform.quant_policy_snapshots p
        WHERE (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
            =(policy_identity.tenant_id,policy_identity.policy_snapshot_id,policy_identity.policy_snapshot_version,
              policy_identity.policy_snapshot_sha256) AND p.state='SEALED' AND p.row_version=1;
    END IF;

    parent:=jsonb_populate_record(NULL::dayu_platform.trade_proposals,to_jsonb(baseline));
    parent.proposal_version:=1;
    parent.reducer_version:=1;
    parent.expected_line_count:=p_batch.expected_unit_count;
    parent.fallback_count:=0;
    parent.cancelled_count:=0;
    parent.failed_closed_count:=0;
    parent.ineligible_count:=p_batch.ineligible_unit_count;
    parent.state:='SEALED';
    parent.row_version:=1;
    parent.created_at:=p_stamp;
    parent.sealed_at:=p_stamp;
    IF p_mixed THEN
        SELECT a.arm_id,b.arm_id INTO STRICT a1,a2
        FROM dayu_platform.quant_experiment_arms a JOIN dayu_platform.quant_experiment_arms b
        USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
        WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,a.arm_code,b.arm_code)
            =(p_batch.tenant_id,p_batch.experiment_id,p_batch.experiment_version,p_batch.experiment_config_sha256,'A1','A2');
    END IF;
    parent.proposal_policy_sha256:=dayu_platform._economic_hash_v1_internal(
        CASE WHEN p_mixed THEN 'DAYU_STAGED_O26_PROPOSAL_POLICY_V1' ELSE 'DAYU_O26_INELIGIBLE_PROPOSAL_POLICY_V1' END,
        dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
            policy.tenant_id,policy.policy_snapshot_id,policy.policy_snapshot_version,policy.policy_snapshot_sha256,
            policy.risk_t1_fallback_sha256,CASE WHEN p_mixed THEN 'TREATMENT_V1' ELSE 'INELIGIBLE_HOLD_ONLY' END, parent.reducer_version),1));
    scope:=dayu_platform._ineligible_proposal_scope_v1(parent);
    anchor:=scope||jsonb_build_object(
        'policy_snapshot_id',policy.policy_snapshot_id,'policy_snapshot_version',policy.policy_snapshot_version,
        'policy_snapshot_sha256',policy.policy_snapshot_sha256,'reducer_version',parent.reducer_version,
        'proposal_policy_sha256',parent.proposal_policy_sha256);

    -- Each native frozen Q12 must have one exact Q23 and one O49-owned Q65
    -- along this baseline. Risk fields below are C0 serialization inputs,
    -- derived from retained source identifiers without any Q42 authority.
    FOR source IN
        SELECT t AS treatment,l AS baseline_line,u AS native_unit,l.lot_size,u.market_event_snapshot_sha256
        FROM dayu_platform.quant_experiment_units u
        JOIN dayu_platform.baseline_allocation_lines l USING (
            tenant_id,experiment_id,experiment_version,experiment_config_sha256,
            decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,
            candidate_id,security_id)
        JOIN dayu_platform.treatment_lines t ON
            (t.tenant_id,t.experiment_id,t.experiment_version,t.experiment_config_sha256,
             t.decision_batch_id,t.decision_batch_version,t.decision_batch_sha256,t.unit_id,t.unit_version,t.unit_sha256,
             t.candidate_id,t.security_id,t.arm_id,t.arm_code,t.portfolio_id,t.portfolio_version,t.portfolio_sha256,
             t.baseline_allocation_batch_id,t.baseline_version,t.baseline_sha256,
             t.eligibility_disposition,t.eligibility_policy_version,t.eligibility_policy_sha256,
             t.eligibility_input_sha256,t.eligibility_receipt_id,t.eligibility_receipt_version,t.eligibility_receipt_sha256)
            =(l.tenant_id,l.experiment_id,l.experiment_version,l.experiment_config_sha256,
              l.decision_batch_id,l.decision_batch_version,l.decision_batch_sha256,l.unit_id,l.unit_version,l.unit_sha256,
              l.candidate_id,l.security_id,l.arm_id,l.arm_code,l.portfolio_id,l.portfolio_version,l.portfolio_sha256,
              l.baseline_allocation_batch_id,l.baseline_version,l.baseline_sha256,
              l.eligibility_disposition,l.eligibility_policy_version,l.eligibility_policy_sha256,
              l.eligibility_input_sha256,l.eligibility_receipt_id,l.eligibility_receipt_version,l.eligibility_receipt_sha256)
           AND t.ineligible_reason IS NOT DISTINCT FROM l.ineligible_reason
        WHERE (l.tenant_id,l.baseline_allocation_batch_id,l.baseline_version,l.baseline_sha256)
            =(baseline.tenant_id,baseline.baseline_allocation_batch_id,baseline.baseline_version,baseline.baseline_sha256)
          AND (l.arm_id,l.arm_code,l.portfolio_id,l.portfolio_version,l.portfolio_sha256)
            =(baseline.arm_id,baseline.arm_code,baseline.portfolio_id,baseline.portfolio_version,baseline.portfolio_sha256)
          AND (u.policy_snapshot_id,u.policy_snapshot_version,u.policy_snapshot_sha256)
            =(baseline.policy_snapshot_id,baseline.policy_snapshot_version,baseline.policy_snapshot_sha256)
          AND (u.eligibility_result,u.eligibility_policy_version,u.eligibility_policy_sha256,
               u.eligibility_input_sha256,u.eligibility_receipt_id,u.eligibility_receipt_version,u.eligibility_receipt_sha256)
            =(l.eligibility_disposition,l.eligibility_policy_version,l.eligibility_policy_sha256,
              l.eligibility_input_sha256,l.eligibility_receipt_id,l.eligibility_receipt_version,l.eligibility_receipt_sha256)
          AND u.ineligible_reason IS NOT DISTINCT FROM l.ineligible_reason
          AND (u.unit_ordinal,l.line_ordinal,l.line_sha256,l.current_quantity,l.baseline_target_quantity)
            =(t.baseline_line_ordinal,t.baseline_line_ordinal,t.baseline_line_sha256,t.current_quantity,t.baseline_target_quantity)
          AND t.created_at>=baseline.sealed_at AND t.created_at<=p_stamp AND isfinite(t.created_at)
          AND t.treatment_line_sha256=dayu_platform._ineligible_treatment_hash_v1(t)
        ORDER BY l.line_ordinal
    LOOP
        IF (source.treatment).baseline_line_ordinal IS DISTINCT FROM ordinal THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        native_treatment:=source.treatment;
        IF native_treatment.eligibility_disposition='INELIGIBLE' THEN
            IF (native_treatment.treatment_reason,native_treatment.closed_reason,native_treatment.treated_target_quantity)
                  IS DISTINCT FROM ('INELIGIBLE','UNIT_INELIGIBLE',native_treatment.current_quantity)
               OR native_treatment.treatment_line_id IS DISTINCT FROM dayu_platform._economic_uuid_v1_internal(
                  dayu_platform.encode_pg_retained_json_value_v1(json_build_array('DAYU_O49_INELIGIBLE_TREATMENT_V1',
                      to_jsonb(native_treatment)-ARRAY['created_at','treatment_line_id','treatment_line_sha256']),1)) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
        ELSIF p_mixed AND native_treatment.eligibility_disposition='ELIGIBLE' THEN
            IF p_arm='Q0' THEN
                validated:=dayu_platform._project_staged_o29_treatment_v1(source.baseline_line,policy,
                    NULL::dayu_platform.unit_primary_treatment_bindings,NULL);
            ELSE
                SELECT * INTO STRICT assessment FROM dayu_platform._read_staged_o29_assessment_v1(source.native_unit,a1,a2);
                IF native_treatment.created_at<assessment.source_at THEN
                    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
                END IF;
                validated:=dayu_platform._project_staged_o29_treatment_v1(source.baseline_line,policy,assessment.binding,assessment.decision);
            END IF;
            validated.created_at:=native_treatment.created_at;
            IF validated IS DISTINCT FROM native_treatment THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
        ELSE
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        native_treatments:=array_append(native_treatments,native_treatment);
        items:=items||jsonb_build_array(jsonb_build_object(
            'risk_input',jsonb_build_object('lot_size',source.lot_size,
                'market_snapshot_sha256',source.market_event_snapshot_sha256,
                'portfolio_snapshot_sha256',baseline.baseline_input_artifact_content_sha256,
                'risk_policy_sha256',policy.risk_t1_fallback_sha256),
            'treatment_source',to_jsonb(source.treatment)-ARRAY['treatment_line_id','treatment_line_version',
                'treatment_line_sha256','treated_target_quantity','treatment_reason','fallback_marker','closed_reason','created_at']));
        ordinal:=ordinal+1;
    END LOOP;
    IF ordinal<>p_batch.expected_unit_count OR ordinal<>(
        SELECT count(*) FROM dayu_platform.baseline_allocation_lines l
        WHERE (l.tenant_id,l.baseline_allocation_batch_id,l.baseline_version,l.baseline_sha256)
            =(baseline.tenant_id,baseline.baseline_allocation_batch_id,baseline.baseline_version,baseline.baseline_sha256)
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    parent.input_fingerprint:=dayu_platform._ineligible_proposal_digest_v1('proposal-input',
        jsonb_build_object('anchor',anchor,'items',items));
    parent.proposal_id:=dayu_platform._economic_uuid_v1_internal(
        dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
            CASE WHEN p_mixed THEN 'DAYU_STAGED_O26_PROPOSAL_ID_V1' ELSE 'DAYU_O26_INELIGIBLE_PROPOSAL_ID_V1' END,
            scope,parent.input_fingerprint),1));

    lines:=ARRAY[]::dayu_platform.trade_proposal_lines[];
    FOREACH native_treatment IN ARRAY native_treatments LOOP
        member:=jsonb_populate_record(NULL::dayu_platform.trade_proposal_lines,to_jsonb(native_treatment)||jsonb_build_object(
            'proposal_id',parent.proposal_id,'proposal_version',parent.proposal_version,
            'line_ordinal',native_treatment.baseline_line_ordinal,'proposed_target_quantity',native_treatment.treated_target_quantity,
            'line_disposition',CASE WHEN native_treatment.treatment_reason IN ('BASELINE','VETO','CAP','RISK_REDUCING')
                                    THEN 'ACTIONABLE' ELSE native_treatment.treatment_reason END,'created_at',p_stamp));
        parent.fallback_count:=parent.fallback_count+(member.line_disposition='FALLBACK')::int;
        parent.cancelled_count:=parent.cancelled_count+(member.line_disposition='CANCELLED')::int;
        parent.failed_closed_count:=parent.failed_closed_count+(member.line_disposition='FAILED_CLOSED')::int;
        member.line_sha256:=dayu_platform._ineligible_proposal_digest_v1('line-content',
            to_jsonb(member)-ARRAY['created_at','line_sha256','proposal_sha256']);
        lines:=array_append(lines,member);
        units:=units||jsonb_build_array(jsonb_build_object('candidate_id',member.candidate_id,'security_id',member.security_id,
            'unit_id',member.unit_id,'unit_sha256',member.unit_sha256,'unit_version',member.unit_version));
        securities:=securities||jsonb_build_array(member.security_id);
        treatments:=treatments||jsonb_build_array(jsonb_build_object(
            'baseline_allocation_batch_id',member.baseline_allocation_batch_id,'baseline_line_ordinal',member.baseline_line_ordinal,
            'baseline_line_sha256',member.baseline_line_sha256,'baseline_sha256',member.baseline_sha256,
            'baseline_version',member.baseline_version,'candidate_id',member.candidate_id,'security_id',member.security_id,
            'treatment_line_id',member.treatment_line_id,'treatment_line_sha256',member.treatment_line_sha256,
            'treatment_line_version',member.treatment_line_version,'unit_id',member.unit_id,'unit_sha256',member.unit_sha256,
            'unit_version',member.unit_version));
        line_items:=line_items||jsonb_build_array(jsonb_build_object('line_ordinal',member.line_ordinal,'line_sha256',member.line_sha256));
    END LOOP;
    IF cardinality(lines)<>ordinal THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    parent.unit_manifest_root_sha256:=dayu_platform._ineligible_proposal_digest_v1('units',jsonb_build_object('anchor',scope,'items',units));
    parent.security_manifest_root_sha256:=dayu_platform._ineligible_proposal_digest_v1('securities',jsonb_build_object('anchor',scope,'items',securities));
    parent.baseline_treatment_root_sha256:=dayu_platform._ineligible_proposal_digest_v1('baseline-treatment',
        jsonb_build_object('anchor',scope,'items',treatments));
    parent.proposal_line_root_sha256:=dayu_platform._ineligible_proposal_digest_v1('lines',
        jsonb_build_object('anchor',scope,'items',line_items));
    IF parent.failed_closed_count>0 THEN parent.state:='FAILED_CLOSED'; END IF;
    parent.proposal_sha256:=dayu_platform._ineligible_proposal_digest_v1('proposal-content',
        to_jsonb(parent)-ARRAY['created_at','sealed_at','state','row_version','proposal_sha256']);
    SELECT array_agg(jsonb_populate_record(l,jsonb_build_object('proposal_sha256',parent.proposal_sha256)) ORDER BY l.line_ordinal)
      INTO lines FROM unnest(lines) l;
    proposal:=parent;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

-- U21 receipt premaps are shared between complete all-ineligible and mixed arm populations.
CREATE FUNCTION dayu_platform._staged_o26_batch_receipt_v1(
    p_batch dayu_platform.quant_decision_batches,treatment_items jsonb,proposal_items jsonb
) RETURNS dayu_platform.quant_decision_batches
LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET TimeZone='UTC' AS $body$
DECLARE
    result dayu_platform.quant_decision_batches%ROWTYPE:=p_batch;
    receipt jsonb;
BEGIN
    result.ineligible_finalization_state:='SEALED';
    result.ineligible_treatment_root_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_O26_INELIGIBLE_TREATMENTS_V1',
        dayu_platform.encode_pg_retained_json_value_v1(treatment_items::json,1));
    result.ineligible_proposal_line_root_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_O26_INELIGIBLE_PROPOSAL_LINES_V1',
        dayu_platform.encode_pg_retained_json_value_v1(proposal_items::json,1));
    receipt:=jsonb_build_array(p_batch.tenant_id,p_batch.experiment_id,p_batch.experiment_version,p_batch.experiment_config_sha256,
        p_batch.decision_batch_id,p_batch.decision_batch_version,p_batch.decision_batch_sha256,
        p_batch.unit_manifest_root_sha256,p_batch.slot_manifest_root_sha256,p_batch.ineligible_unit_count,
        p_batch.ineligible_expected_treatment_count,p_batch.ineligible_expected_proposal_line_count,
        result.ineligible_treatment_root_sha256,result.ineligible_proposal_line_root_sha256,1);
    result.ineligible_finalization_receipt_id:=dayu_platform._economic_uuid_v1_internal(
        dayu_platform.encode_pg_retained_json_value_v1(json_build_array('DAYU_O26_INELIGIBLE_FINALIZATION_ID_V1',receipt),1));
    result.ineligible_finalization_receipt_version:=1;
    result.ineligible_finalization_receipt_sha256:=dayu_platform._economic_hash_v1_internal(
        'DAYU_O26_INELIGIBLE_FINALIZATION_V1',dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
            result.ineligible_finalization_receipt_id,receipt,
            dayu_platform.knowledge_timestamp_json_v1(p_batch.ineligible_finalized_at)::json),1));
    result.ineligible_finalization_row_version:=1;
    RETURN result;
END;
$body$;
ALTER FUNCTION dayu_platform._staged_o26_batch_receipt_v1(dayu_platform.quant_decision_batches,jsonb,jsonb)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._staged_o26_batch_receipt_v1(dayu_platform.quant_decision_batches,jsonb,jsonb)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE FUNCTION dayu_platform._ineligible_batch_finalization_expected_v1(p_batch dayu_platform.quant_decision_batches)
RETURNS dayu_platform.quant_decision_batches
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    parent dayu_platform.trade_proposals%ROWTYPE;
    wanted record;
    kept dayu_platform.trade_proposal_lines[];
    treatment_items jsonb:='[]'::jsonb;
    proposal_items jsonb:='[]'::jsonb;
    count_treatments bigint;
    count_parents bigint;
    code text;
    invalid constant text:='INELIGIBLE_BATCH_FINALIZATION_INVALID';
BEGIN
    IF p_batch.eligible_unit_count>0 THEN
        RETURN dayu_platform._staged_o26_finalize_expected_v1(p_batch);
    END IF;
    SELECT count(*) INTO count_treatments FROM dayu_platform.treatment_lines t
    WHERE (t.tenant_id,t.experiment_id,t.experiment_version,t.experiment_config_sha256,
           t.decision_batch_id,t.decision_batch_version,t.decision_batch_sha256)
        =(p_batch.tenant_id,p_batch.experiment_id,p_batch.experiment_version,p_batch.experiment_config_sha256,
          p_batch.decision_batch_id,p_batch.decision_batch_version,p_batch.decision_batch_sha256);
    SELECT count(*) INTO count_parents FROM dayu_platform.trade_proposals p
    WHERE (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,
           p.decision_batch_id,p.decision_batch_version,p.decision_batch_sha256)
        =(p_batch.tenant_id,p_batch.experiment_id,p_batch.experiment_version,p_batch.experiment_config_sha256,
          p_batch.decision_batch_id,p_batch.decision_batch_version,p_batch.decision_batch_sha256);
    IF count_parents<>3 OR count_treatments<>p_batch.ineligible_expected_treatment_count
       OR p_batch.ineligible_finalized_at IS NULL OR NOT isfinite(p_batch.ineligible_finalized_at)
       OR p_batch.expected_unit_count IS DISTINCT FROM (
            SELECT count(*) FROM dayu_platform.quant_experiment_units u
            WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
                   u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256)
                =(p_batch.tenant_id,p_batch.experiment_id,p_batch.experiment_version,p_batch.experiment_config_sha256,
                  p_batch.decision_batch_id,p_batch.decision_batch_version,p_batch.decision_batch_sha256))
       OR EXISTS (
            SELECT 1 FROM dayu_platform.quant_decision_slots s
            WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
                   s.decision_batch_id,s.decision_batch_version,s.decision_batch_sha256)
                =(p_batch.tenant_id,p_batch.experiment_id,p_batch.experiment_version,p_batch.experiment_config_sha256,
                  p_batch.decision_batch_id,p_batch.decision_batch_version,p_batch.decision_batch_sha256)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOREACH code IN ARRAY ARRAY['Q0','A1','A2'] LOOP
        SELECT p.* INTO STRICT parent FROM dayu_platform.trade_proposals p
        WHERE (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,
               p.decision_batch_id,p.decision_batch_version,p.decision_batch_sha256,p.arm_code)
            =(p_batch.tenant_id,p_batch.experiment_id,p_batch.experiment_version,p_batch.experiment_config_sha256,
              p_batch.decision_batch_id,p_batch.decision_batch_version,p_batch.decision_batch_sha256,code);
        SELECT * INTO STRICT wanted FROM dayu_platform._staged_o26_proposal_expected_v1(p_batch,code,p_batch.ineligible_finalized_at);
        SELECT array_agg(l ORDER BY l.line_ordinal) INTO kept FROM dayu_platform.trade_proposal_lines l
        WHERE (l.tenant_id,l.proposal_id,l.proposal_version)=(parent.tenant_id,parent.proposal_id,parent.proposal_version);
        IF parent IS DISTINCT FROM wanted.proposal OR kept IS DISTINCT FROM wanted.lines THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        SELECT treatment_items||jsonb_agg(jsonb_build_array(l.arm_id,l.arm_code,l.portfolio_id,l.portfolio_version,l.portfolio_sha256,
                l.unit_id,l.unit_version,l.unit_sha256,l.candidate_id,l.security_id,l.baseline_allocation_batch_id,l.baseline_version,
                l.baseline_sha256,l.baseline_line_ordinal,l.baseline_line_sha256,
                l.treatment_line_id,l.treatment_line_version,l.treatment_line_sha256) ORDER BY l.line_ordinal),
            proposal_items||jsonb_agg(jsonb_build_array(l.arm_id,l.arm_code,l.portfolio_id,l.portfolio_version,l.portfolio_sha256,
                l.unit_id,l.unit_version,l.unit_sha256,l.candidate_id,l.security_id,
                l.proposal_id,l.proposal_version,l.proposal_sha256,l.line_ordinal,l.line_sha256) ORDER BY l.line_ordinal)
        INTO treatment_items,proposal_items FROM unnest(kept) l;
    END LOOP;
    RETURN dayu_platform._staged_o26_batch_receipt_v1(p_batch,treatment_items,proposal_items);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._guard_ineligible_proposal_line_v1()
RETURNS trigger LANGUAGE plpgsql SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    state text;
BEGIN
    SELECT p.state INTO STRICT state FROM dayu_platform.trade_proposals p
    WHERE (p.tenant_id,p.proposal_id,p.proposal_version,p.proposal_sha256)
        =(NEW.tenant_id,NEW.proposal_id,NEW.proposal_version,NEW.proposal_sha256) FOR SHARE;
    IF state<>'DRAFT' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='PROPOSAL_MANIFEST_CONSTRAINT_VIOLATION';
    END IF;
    RETURN NEW;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='PROPOSAL_MANIFEST_CONSTRAINT_VIOLATION';
END;
$body$;

CREATE FUNCTION dayu_platform._check_ineligible_proposal_manifest_v1()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    parent dayu_platform.trade_proposals%ROWTYPE;
    batch dayu_platform.quant_decision_batches%ROWTYPE;
    loc record;
    invalid constant text:='PROPOSAL_MANIFEST_CONSTRAINT_VIOLATION';
BEGIN
    IF TG_OP='DELETE' THEN loc:=OLD; ELSE loc:=NEW; END IF;
    IF loc.tenant_id IS DISTINCT FROM NULLIF(current_setting('app.tenant_id',true),'')::uuid THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    SELECT p.* INTO STRICT parent FROM dayu_platform.trade_proposals p
    WHERE (p.tenant_id,p.proposal_id,p.proposal_version,p.proposal_sha256)
        =(loc.tenant_id,loc.proposal_id,loc.proposal_version,loc.proposal_sha256);
    SELECT b.* INTO STRICT batch FROM dayu_platform.quant_decision_batches b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256)
        =(parent.tenant_id,parent.experiment_id,parent.experiment_version,parent.experiment_config_sha256,
          parent.decision_batch_id,parent.decision_batch_version,parent.decision_batch_sha256) FOR SHARE;
    IF batch.eligible_unit_count>0 THEN
        PERFORM dayu_platform._assert_staged_o26_prefix_v1(batch,parent);
        IF parent.state IN ('SEALED','FAILED_CLOSED')
           AND batch IS DISTINCT FROM dayu_platform._staged_o26_finalize_expected_v1(batch) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        RETURN NULL;
    END IF;
    IF (parent.state,parent.ineligible_count) IS DISTINCT FROM ('SEALED',parent.expected_line_count) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF batch.ineligible_finalization_state<>'SEALED'
       OR batch IS DISTINCT FROM dayu_platform._ineligible_batch_finalization_expected_v1(batch) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN NULL;
EXCEPTION WHEN no_data_found OR too_many_rows OR check_violation THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform.seal_ineligible_trade_proposals_v1(
    p_tenant uuid,p_experiment uuid,p_exp_version bigint,p_exp_hash character(64),
    p_batch uuid,p_batch_version bigint,p_batch_hash character(64)
) RETURNS SETOF dayu_platform.trade_proposals
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    batch dayu_platform.quant_decision_batches%ROWTYPE;
    staged dayu_platform.quant_decision_batches%ROWTYPE;
    expected dayu_platform.quant_decision_batches%ROWTYPE;
    returned dayu_platform.quant_decision_batches%ROWTYPE;
    proposal dayu_platform.trade_proposals%ROWTYPE;
    pending dayu_platform.trade_proposals%ROWTYPE;
    retained dayu_platform.trade_proposals%ROWTYPE;
    proposals dayu_platform.trade_proposals[]:=ARRAY[]::dayu_platform.trade_proposals[];
    members record;
    n bigint;
    stamp timestamptz;
    code text;
    invalid constant text:='INELIGIBLE_BATCH_FINALIZATION_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='INELIGIBLE_PROPOSAL_REQUIRES_REPEATABLE_READ';
    END IF;
    PERFORM 1 FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_exp_version,p_exp_hash) AND e.state IN ('ADMITTED','RUNNING','FROZEN','EVALUATED') FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    SELECT b.* INTO STRICT batch FROM dayu_platform.quant_decision_batches b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,b.decision_batch_id,b.decision_batch_version,
           b.decision_batch_sha256)=(p_tenant,p_experiment,p_exp_version,p_exp_hash,p_batch,p_batch_version,p_batch_hash) FOR UPDATE;
    IF batch.input_state NOT IN ('INPUT_COMPLETE','FROZEN') OR batch.eligible_unit_count<>0
       OR batch.ineligible_unit_count IS DISTINCT FROM batch.expected_unit_count
       OR batch.expected_unit_count NOT BETWEEN 1 AND 1024 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM 1 FROM dayu_platform.quant_experiment_units u
    WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
           u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256)
        =(p_tenant,p_experiment,p_exp_version,p_exp_hash,p_batch,p_batch_version,p_batch_hash)
      AND u.eligibility_result='INELIGIBLE' AND u.unit_state IN ('INELIGIBLE','DECIDED','OUTCOME_PENDING','EVALUATED')
    ORDER BY u.unit_ordinal,u.unit_id FOR SHARE;
    GET DIAGNOSTICS n=ROW_COUNT;
    IF n IS DISTINCT FROM batch.expected_unit_count::bigint OR n IS DISTINCT FROM (
        SELECT count(*) FROM dayu_platform.quant_experiment_units u
        WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
               u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256)
            =(p_tenant,p_experiment,p_exp_version,p_exp_hash,p_batch,p_batch_version,p_batch_hash)
    ) OR EXISTS (
        SELECT 1 FROM dayu_platform.quant_decision_slots s
        WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
               s.decision_batch_id,s.decision_batch_version,s.decision_batch_sha256)
            =(p_tenant,p_experiment,p_exp_version,p_exp_hash,p_batch,p_batch_version,p_batch_hash)
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF batch.ineligible_finalization_state='SEALED' THEN
        IF batch IS DISTINCT FROM dayu_platform._ineligible_batch_finalization_expected_v1(batch) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        RETURN QUERY SELECT t.* FROM dayu_platform.trade_proposals t
        WHERE (t.tenant_id,t.experiment_id,t.experiment_version,t.experiment_config_sha256,
               t.decision_batch_id,t.decision_batch_version,t.decision_batch_sha256)
            =(p_tenant,p_experiment,p_exp_version,p_exp_hash,p_batch,p_batch_version,p_batch_hash)
        ORDER BY array_position(ARRAY['Q0','A1','A2'],t.arm_code::text);
        RETURN;
    END IF;
    IF batch.ineligible_finalization_state<>'DRAFT' OR batch.ineligible_finalization_row_version<>0 OR EXISTS (
        SELECT 1 FROM dayu_platform.trade_proposals t
        WHERE (t.tenant_id,t.experiment_id,t.experiment_version,t.experiment_config_sha256,
               t.decision_batch_id,t.decision_batch_version,t.decision_batch_sha256)
            =(p_tenant,p_experiment,p_exp_version,p_exp_hash,p_batch,p_batch_version,p_batch_hash)
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    stamp:=clock_timestamp();
    FOREACH code IN ARRAY ARRAY['Q0','A1','A2'] LOOP
        -- Q22 and Q23 row locks are provided by the O49 predecessor ACL.
        PERFORM 1 FROM dayu_platform.baseline_allocation_batches b
        WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
               b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256,b.arm_code)
            =(p_tenant,p_experiment,p_exp_version,p_exp_hash,p_batch,p_batch_version,p_batch_hash,code)
        ORDER BY b.baseline_allocation_batch_id,b.baseline_version FOR SHARE;
        PERFORM 1 FROM dayu_platform.baseline_allocation_lines l
        WHERE (l.tenant_id,l.experiment_id,l.experiment_version,l.experiment_config_sha256,
               l.decision_batch_id,l.decision_batch_version,l.decision_batch_sha256,l.arm_code)
            =(p_tenant,p_experiment,p_exp_version,p_exp_hash,p_batch,p_batch_version,p_batch_hash,code)
        ORDER BY l.baseline_allocation_batch_id,l.baseline_version,l.line_ordinal FOR SHARE;
        SELECT * INTO STRICT members FROM dayu_platform._staged_o26_proposal_expected_v1(batch,code,stamp);
        proposal:=members.proposal;
        pending:=proposal;
        pending.state:='DRAFT';
        pending.row_version:=0;
        pending.sealed_at:=NULL;
        pending.ineligible_count:=0;
        INSERT INTO dayu_platform.trade_proposals SELECT (pending).*;
        INSERT INTO dayu_platform.trade_proposal_lines SELECT l.* FROM unnest(members.lines::dayu_platform.trade_proposal_lines[]) l;
        UPDATE dayu_platform.trade_proposals p SET state=proposal.state,row_version=proposal.row_version,sealed_at=proposal.sealed_at,
            ineligible_count=proposal.ineligible_count
        WHERE (p.tenant_id,p.proposal_id,p.proposal_version,p.proposal_sha256)
            =(proposal.tenant_id,proposal.proposal_id,proposal.proposal_version,proposal.proposal_sha256)
          AND p.state='DRAFT' AND p.row_version=0 RETURNING p.* INTO STRICT retained;
        IF retained IS DISTINCT FROM proposal THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        proposals:=array_append(proposals,retained);
    END LOOP;
    staged:=batch;
    staged.ineligible_finalized_at:=stamp;
    expected:=dayu_platform._ineligible_batch_finalization_expected_v1(staged);
    UPDATE dayu_platform.quant_decision_batches b SET
        ineligible_finalization_state=expected.ineligible_finalization_state,
        ineligible_treatment_root_sha256=expected.ineligible_treatment_root_sha256,
        ineligible_proposal_line_root_sha256=expected.ineligible_proposal_line_root_sha256,
        ineligible_finalization_receipt_id=expected.ineligible_finalization_receipt_id,
        ineligible_finalization_receipt_version=expected.ineligible_finalization_receipt_version,
        ineligible_finalization_receipt_sha256=expected.ineligible_finalization_receipt_sha256,
        ineligible_finalized_at=expected.ineligible_finalized_at,
        ineligible_finalization_row_version=expected.ineligible_finalization_row_version
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256)
        =(p_tenant,p_experiment,p_exp_version,p_exp_hash,p_batch,p_batch_version,p_batch_hash)
      AND b.ineligible_finalization_state='DRAFT' AND b.ineligible_finalization_row_version=0
    RETURNING b.* INTO STRICT returned;
    IF returned IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    RETURN QUERY SELECT p.* FROM unnest(proposals) p;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN serialization_failure OR lock_not_available OR unique_violation THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='INELIGIBLE_PROPOSAL_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform._ineligible_proposal_digest_v1(text,jsonb) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._ineligible_proposal_scope_v1(dayu_platform.trade_proposals) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._staged_o26_proposal_expected_v1(dayu_platform.quant_decision_batches,text,timestamptz,boolean)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._ineligible_batch_finalization_expected_v1(dayu_platform.quant_decision_batches)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._guard_ineligible_proposal_line_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._check_ineligible_proposal_manifest_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.seal_ineligible_trade_proposals_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._ineligible_proposal_digest_v1(text,jsonb),
    dayu_platform._ineligible_proposal_scope_v1(dayu_platform.trade_proposals),
    dayu_platform._staged_o26_proposal_expected_v1(dayu_platform.quant_decision_batches,text,timestamptz,boolean),
    dayu_platform._ineligible_batch_finalization_expected_v1(dayu_platform.quant_decision_batches),
    dayu_platform._guard_ineligible_proposal_line_v1(),dayu_platform._check_ineligible_proposal_manifest_v1(),
    dayu_platform.seal_ineligible_trade_proposals_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.seal_ineligible_trade_proposals_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    TO dayu_platform_system_executor;
GRANT SELECT (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256,
    state,sealed_at,risk_t1_fallback_sha256) ON dayu_platform.quant_policy_snapshots TO dayu_platform_function_owner;
GRANT SELECT,INSERT,UPDATE (state,row_version,sealed_at,ineligible_count) ON dayu_platform.trade_proposals
    TO dayu_platform_function_owner;
GRANT SELECT,INSERT ON dayu_platform.trade_proposal_lines TO dayu_platform_function_owner;
GRANT UPDATE (ineligible_finalization_state,ineligible_treatment_root_sha256,ineligible_proposal_line_root_sha256,
    ineligible_finalization_receipt_id,ineligible_finalization_receipt_version,ineligible_finalization_receipt_sha256,
    ineligible_finalized_at,ineligible_finalization_row_version) ON dayu_platform.quant_decision_batches TO dayu_platform_function_owner;
CREATE TRIGGER ineligible_proposal_line_draft_v1 BEFORE INSERT ON dayu_platform.trade_proposal_lines
FOR EACH ROW EXECUTE FUNCTION dayu_platform._guard_ineligible_proposal_line_v1();
CREATE TRIGGER ineligible_proposal_line_no_change_v1 BEFORE UPDATE OR DELETE ON dayu_platform.trade_proposal_lines
FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER ineligible_proposal_no_change_v1 BEFORE UPDATE OR DELETE ON dayu_platform.trade_proposals
FOR EACH ROW WHEN (OLD.state IN ('SEALED','FAILED_CLOSED'))
EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.trade_proposal_lines ENABLE ALWAYS TRIGGER ineligible_proposal_line_draft_v1;
ALTER TABLE dayu_platform.trade_proposal_lines ENABLE ALWAYS TRIGGER ineligible_proposal_line_no_change_v1;
ALTER TABLE dayu_platform.trade_proposals ENABLE ALWAYS TRIGGER ineligible_proposal_no_change_v1;

-- Keep the original deferred parent/line trigger shape. The callback validates
-- the complete all-ineligible commitment or the mixed batch's lawful prefix.
CREATE CONSTRAINT TRIGGER ct_trade_proposal_manifest_exact
AFTER INSERT OR UPDATE ON dayu_platform.trade_proposals
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
EXECUTE FUNCTION dayu_platform._check_ineligible_proposal_manifest_v1();
CREATE CONSTRAINT TRIGGER ct_trade_proposal_manifest_exact
AFTER INSERT OR UPDATE ON dayu_platform.trade_proposal_lines
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
EXECUTE FUNCTION dayu_platform._check_ineligible_proposal_manifest_v1();
ALTER TABLE dayu_platform.trade_proposals ENABLE ALWAYS TRIGGER ct_trade_proposal_manifest_exact;
ALTER TABLE dayu_platform.trade_proposal_lines ENABLE ALWAYS TRIGGER ct_trade_proposal_manifest_exact;
