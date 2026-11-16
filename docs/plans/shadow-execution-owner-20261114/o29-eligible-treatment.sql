-- O29 stages treatment from immutable native baseline and assessment parents.
-- O49 supplies the Q65 content codec and the existing source lock privileges.
GRANT SELECT ON dayu_platform.agent_research_invocations,dayu_platform.agent_assessment_execution_evidence,
    dayu_platform.agent_assessments,dayu_platform.unit_primary_treatment_bindings
TO dayu_platform_function_owner;

CREATE FUNCTION dayu_platform._read_staged_o29_assessment_v1(
    p_unit dayu_platform.quant_experiment_units,p_a1 uuid,p_a2 uuid
) RETURNS TABLE (binding dayu_platform.unit_primary_treatment_bindings,decision text,source_at timestamptz)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    source record;
    usable_assessment boolean;
    failure text;
    sealed_at timestamptz;
    bound_at timestamptz;
    evidence_at timestamptz;
    invalid constant text:='O29_TREATMENT_ASSESSMENT_INVALID';
BEGIN
    SELECT b AS bound_binding,a.decision,a.sealed_at,r.created_at AS bound_at,
           e.created_at AS evidence_at,e.failure_code
    INTO STRICT source
    FROM dayu_platform.unit_primary_treatment_bindings b
    JOIN dayu_platform.agent_research_invocations r USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,
        candidate_id,security_id,evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256,
        invocation_id,invocation_version,intent_sha256)
    JOIN dayu_platform.agent_assessment_execution_evidence e USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,
        candidate_id,security_id,evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256,
        invocation_id,invocation_version,intent_sha256,assessment_execution_evidence_id,evidence_version,evidence_sha256,
        evidence_state,consumption_disposition)
    LEFT JOIN dayu_platform.agent_assessments a USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,
        candidate_id,security_id,evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256,
        invocation_id,invocation_version,intent_sha256,assessment_execution_evidence_id,evidence_version,evidence_sha256,
        assessment_id,assessment_version,assessment_sha256)
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256,b.unit_id,b.unit_version,b.unit_sha256,
           b.candidate_id,b.security_id,b.evidence_bundle_id,b.evidence_bundle_version,b.evidence_bundle_sha256)
        =(p_unit.tenant_id,p_unit.experiment_id,p_unit.experiment_version,p_unit.experiment_config_sha256,
          p_unit.decision_batch_id,p_unit.decision_batch_version,p_unit.decision_batch_sha256,
          p_unit.unit_id,p_unit.unit_version,p_unit.unit_sha256,p_unit.candidate_id,p_unit.security_id,
          p_unit.evidence_bundle_id,p_unit.evidence_bundle_version,p_unit.evidence_bundle_sha256)
      AND (b.a1_arm_id,b.a1_arm_code,b.a2_arm_id,b.a2_arm_code)=(p_a1,'A1',p_a2,'A2')
      AND r.role='PRIMARY'
      AND (a.assessment_id IS NULL OR (a.state,a.row_version)=(b.assessment_state,1));
    binding:=source.bound_binding;
    decision:=source.decision;
    sealed_at:=source.sealed_at;
    bound_at:=source.bound_at;
    evidence_at:=source.evidence_at;
    failure:=source.failure_code;
    usable_assessment:=binding.consumption_disposition='USABLE'
        AND binding.evidence_state IN ('VALIDATED','ABSTAINED');
    IF (binding.evidence_state IN ('VALIDATED','ABSTAINED','OUTPUT_REJECTED','NO_USABLE_RESULT')
        AND binding.consumption_disposition IN ('USABLE','AUDIT_ONLY_CANCELLED','AUDIT_ONLY_DEADLINE','AUDIT_ONLY_INTEGRITY')
        AND binding.assessment_present=usable_assessment
        AND binding.failure_code IS NOT DISTINCT FROM failure AND (failure IS NULL)=usable_assessment
        AND bound_at<=evidence_at AND evidence_at<=binding.created_at AND isfinite(binding.created_at)
        AND CASE WHEN usable_assessment THEN
            binding.assessment_state='SEALED' AND isfinite(sealed_at)
            AND sealed_at BETWEEN evidence_at AND binding.created_at
            AND CASE WHEN binding.evidence_state='ABSTAINED' THEN decision='ABSTAIN'
                ELSE decision IN ('SUPPORT','CAUTION','REJECT') END
            ELSE decision IS NULL AND sealed_at IS NULL END) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    source_at:=binding.created_at;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

-- 同一矩阵由原 Python reduce_treatment_line_v1 独立对照。
CREATE FUNCTION dayu_platform._project_staged_o29_treatment_v1(
    p_line dayu_platform.baseline_allocation_lines,p_policy dayu_platform.quant_policy_snapshots,
    p_binding dayu_platform.unit_primary_treatment_bindings,p_decision text
) RETURNS dayu_platform.treatment_lines
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET TimeZone='UTC' AS $body$
DECLARE
    output dayu_platform.treatment_lines%ROWTYPE;
    invalid constant text:='O29_TREATMENT_SOURCE_INVALID';
BEGIN
    IF (p_line.eligibility_disposition='ELIGIBLE' AND p_line.current_quantity>=0
        AND p_line.baseline_target_quantity>=0 AND p_line.lot_size>0
        AND p_line.delta_quantity=p_line.baseline_target_quantity-p_line.current_quantity
        AND mod(p_line.delta_quantity,p_line.lot_size)=0
        AND p_policy.lot_rounding='TOWARD_ZERO' AND p_policy.caution_cap_ppm BETWEEN 0 AND 1000000
        AND p_line.arm_code IN ('Q0','A1','A2')) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    output:=jsonb_populate_record(NULL::dayu_platform.treatment_lines,
        to_jsonb(p_line)||jsonb_build_object('baseline_line_ordinal',p_line.line_ordinal,
            'baseline_line_sha256',p_line.line_sha256,'treatment_line_version',1,'created_at',NULL));
    output.treated_target_quantity:=p_line.baseline_target_quantity;
    output.treatment_reason:='BASELINE';
    IF p_line.arm_code<>'Q0' THEN
        IF p_binding.binding_id IS NULL THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        output.primary_invocation_id:=p_binding.invocation_id;
        output.primary_invocation_version:=p_binding.invocation_version;
        output.primary_intent_sha256:=p_binding.intent_sha256;
        output.assessment_execution_evidence_id:=p_binding.assessment_execution_evidence_id;
        output.evidence_version:=p_binding.evidence_version;
        output.evidence_sha256:=p_binding.evidence_sha256;
        output.evidence_state:=p_binding.evidence_state;
        output.consumption_disposition:=p_binding.consumption_disposition;
        output.assessment_present:=p_binding.assessment_present;
        output.assessment_state:=p_binding.assessment_state;
        output.assessment_ref_sha256:=p_binding.assessment_ref_sha256;
        IF p_line.arm_code='A1' THEN
            output.a1_binding_id:=p_binding.binding_id;
            output.a1_binding_sha256:=p_binding.binding_sha256;
        ELSE
            output.a2_binding_id:=p_binding.binding_id;
            output.a2_binding_sha256:=p_binding.binding_sha256;
        END IF;
        CASE
            WHEN p_binding.consumption_disposition='AUDIT_ONLY_INTEGRITY' THEN
                output.treated_target_quantity:=p_line.current_quantity;
                output.treatment_reason:='FAILED_CLOSED'; output.closed_reason:='INTEGRITY_QUARANTINED';
            WHEN p_binding.consumption_disposition IN ('AUDIT_ONLY_CANCELLED','AUDIT_ONLY_DEADLINE') THEN
                output.treated_target_quantity:=p_line.current_quantity;
                output.treatment_reason:='CANCELLED';
                output.closed_reason:=CASE WHEN p_binding.consumption_disposition='AUDIT_ONLY_DEADLINE'
                    THEN 'DEADLINE_EXCEEDED' ELSE 'CANCEL_REQUESTED' END;
            WHEN p_binding.evidence_state IN ('ABSTAINED','OUTPUT_REJECTED','NO_USABLE_RESULT') THEN
                output.treatment_reason:='FALLBACK'; output.fallback_marker:=p_binding.evidence_state;
            WHEN p_line.delta_quantity<0 THEN
                output.treatment_reason:='RISK_REDUCING';
            WHEN p_line.delta_quantity>0 AND p_decision='REJECT' THEN
                output.treatment_reason:='VETO'; output.treated_target_quantity:=p_line.current_quantity;
            WHEN p_line.delta_quantity>0 AND p_decision='CAUTION' AND p_line.arm_code='A2' THEN
                output.treatment_reason:='CAP';
                output.treated_target_quantity:=p_line.current_quantity+p_line.lot_size*
                    div(p_line.delta_quantity*p_policy.caution_cap_ppm,1000000*p_line.lot_size);
            ELSE NULL;
        END CASE;
    END IF;
    output.treatment_line_id:=dayu_platform._economic_uuid_v1_internal(
        dayu_platform.encode_pg_retained_json_value_v1(json_build_array('DAYU_O29_ELIGIBLE_TREATMENT_V1',
            to_jsonb(output)-ARRAY['created_at','treatment_line_id','treatment_line_sha256']),1));
    output.treatment_line_sha256:=dayu_platform._ineligible_treatment_hash_v1(output);
    RETURN output;
END;
$body$;

CREATE FUNCTION dayu_platform.materialize_staged_o29_eligible_treatment_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character,
    p_batch uuid,p_batch_version bigint,p_batch_sha character,
    p_unit uuid,p_unit_version bigint,p_unit_sha character,p_candidate uuid,p_security uuid
) RETURNS SETOF dayu_platform.treatment_lines
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    population record;
    unit dayu_platform.quant_experiment_units%ROWTYPE;
    policy dayu_platform.quant_policy_snapshots%ROWTYPE;
    assessment record;
    slots dayu_platform.quant_decision_slots[];
    slot dayu_platform.quant_decision_slots%ROWTYPE;
    baseline dayu_platform.baseline_allocation_batches%ROWTYPE;
    line dayu_platform.baseline_allocation_lines%ROWTYPE;
    expected dayu_platform.treatment_lines%ROWTYPE;
    proposed dayu_platform.treatment_lines[]:=ARRAY[]::dayu_platform.treatment_lines[];
    kept dayu_platform.treatment_lines[];
    stored dayu_platform.treatment_lines[];
    first_stamp timestamptz;
    invalid constant text:='O29_TREATMENT_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('session_replication_role')<>'origin' THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='O29_TREATMENT_REQUIRES_REPEATABLE_READ';
    END IF;
    SELECT array_agg(t ORDER BY array_position(ARRAY['Q0','A1','A2'],t.arm_code::text)),min(t.created_at)
    INTO kept,first_stamp FROM dayu_platform.treatment_lines t
    WHERE (t.tenant_id,t.experiment_id,t.experiment_version,t.experiment_config_sha256,
           t.decision_batch_id,t.decision_batch_version,t.decision_batch_sha256,
           t.unit_id,t.unit_version,t.unit_sha256,t.candidate_id,t.security_id)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha,
          p_unit,p_unit_version,p_unit_sha,p_candidate,p_security);
    SELECT * INTO STRICT population FROM dayu_platform._read_staged_c13_population_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha,kept IS NOT NULL);
    SELECT m.* INTO STRICT unit FROM unnest(population.members) m
    WHERE (m.unit_id,m.unit_version,m.unit_sha256,m.candidate_id,m.security_id)
        =(p_unit,p_unit_version,p_unit_sha,p_candidate,p_security);
    IF unit.eligibility_result IS DISTINCT FROM 'ELIGIBLE'
       OR (kept IS NULL AND (unit.unit_state,unit.row_version,unit.last_transition_source_kind,unit.evaluated_at)
           IS DISTINCT FROM ('ELIGIBLE',1,'ELIGIBILITY_RESOLUTION',NULL)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    slots:=ARRAY(SELECT s FROM unnest(population.slots) s
        WHERE (s.unit_id,s.unit_version,s.unit_sha256)=(p_unit,p_unit_version,p_unit_sha)
        ORDER BY array_position(ARRAY['Q0','A1','A2'],s.arm_code::text));
    IF cardinality(slots) IS DISTINCT FROM 3 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT p.* INTO STRICT policy FROM dayu_platform.quant_policy_snapshots p
    WHERE (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
        =(p_tenant,unit.policy_snapshot_id,unit.policy_snapshot_version,unit.policy_snapshot_sha256)
      AND (p.state,p.row_version)=('SEALED',1) AND p.sealed_at<=unit.created_at;
    SELECT * INTO STRICT assessment FROM dayu_platform._read_staged_o29_assessment_v1(
        unit,(slots[2]).arm_id,(slots[3]).arm_id);
    first_stamp:=coalesce(first_stamp,clock_timestamp());
    IF NOT isfinite(first_stamp) OR first_stamp<assessment.source_at THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOREACH slot IN ARRAY slots LOOP
        SELECT b.* INTO STRICT baseline FROM dayu_platform.baseline_allocation_batches b
        JOIN dayu_platform.shadow_portfolios p USING (
            tenant_id,experiment_id,experiment_version,experiment_config_sha256,arm_id,arm_code,
            portfolio_id,portfolio_version,portfolio_sha256)
        WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
               b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256,b.arm_id,b.arm_code,
               b.policy_snapshot_id,b.policy_snapshot_version,b.policy_snapshot_sha256)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha,
              slot.arm_id,slot.arm_code,unit.policy_snapshot_id,unit.policy_snapshot_version,unit.policy_snapshot_sha256)
          AND (b.state,b.row_version,b.expected_line_count)=('SEALED',1,(population.batch).expected_unit_count)
          AND b.sealed_at<=first_stamp AND (kept IS NOT NULL OR p.state='OPEN')
          AND b.expected_line_count=(SELECT count(*) FROM dayu_platform.baseline_allocation_lines l
                WHERE (l.tenant_id,l.baseline_allocation_batch_id,l.baseline_version,l.baseline_sha256)
                    =(b.tenant_id,b.baseline_allocation_batch_id,b.baseline_version,b.baseline_sha256))
        FOR SHARE OF p,b;
        SELECT l.* INTO STRICT line FROM dayu_platform.baseline_allocation_lines l
        WHERE (l.tenant_id,l.baseline_allocation_batch_id,l.baseline_version,l.baseline_sha256,
               l.unit_id,l.unit_version,l.unit_sha256,l.candidate_id,l.security_id,l.line_ordinal)
            =(p_tenant,baseline.baseline_allocation_batch_id,baseline.baseline_version,baseline.baseline_sha256,
              p_unit,p_unit_version,p_unit_sha,p_candidate,p_security,unit.unit_ordinal)
          AND l.created_at<=baseline.sealed_at
        FOR SHARE;
        IF ROW(line.eligibility_disposition,line.ineligible_reason,line.eligibility_policy_version,
               line.eligibility_policy_sha256,line.eligibility_input_sha256,line.eligibility_receipt_id,
               line.eligibility_receipt_version,line.eligibility_receipt_sha256)
           IS DISTINCT FROM ROW(unit.eligibility_result,unit.ineligible_reason,unit.eligibility_policy_version,
               unit.eligibility_policy_sha256,unit.eligibility_input_sha256,unit.eligibility_receipt_id,
               unit.eligibility_receipt_version,unit.eligibility_receipt_sha256) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        expected:=dayu_platform._project_staged_o29_treatment_v1(line,policy,assessment.binding,assessment.decision);
        expected.created_at:=first_stamp;
        proposed:=array_append(proposed,expected);
    END LOOP;
    IF kept IS NULL THEN
        WITH written AS (
            INSERT INTO dayu_platform.treatment_lines SELECT t.* FROM unnest(proposed) t RETURNING *
        )
        SELECT array_agg(w ORDER BY array_position(ARRAY['Q0','A1','A2'],w.arm_code::text))
        INTO stored FROM written w;
    ELSE
        stored:=kept;
    END IF;
    IF stored IS DISTINCT FROM proposed THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O29_TREATMENT_REPLAY_CONFLICT';
    END IF;
    RETURN QUERY SELECT t.* FROM unnest(stored) t;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN serialization_failure OR lock_not_available OR unique_violation THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='O29_TREATMENT_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform._read_staged_o29_assessment_v1(dayu_platform.quant_experiment_units,uuid,uuid)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._project_staged_o29_treatment_v1(
    dayu_platform.baseline_allocation_lines,dayu_platform.quant_policy_snapshots,dayu_platform.unit_primary_treatment_bindings,text)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.materialize_staged_o29_eligible_treatment_v1(
    uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,uuid,uuid)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_staged_o29_assessment_v1(dayu_platform.quant_experiment_units,uuid,uuid),
    dayu_platform._project_staged_o29_treatment_v1(dayu_platform.baseline_allocation_lines,dayu_platform.quant_policy_snapshots,
        dayu_platform.unit_primary_treatment_bindings,text),
    dayu_platform.materialize_staged_o29_eligible_treatment_v1(
        uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,uuid,uuid)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.materialize_staged_o29_eligible_treatment_v1(
    uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,uuid,uuid) TO dayu_platform_system_executor;

CREATE TRIGGER staged_o29_treatment_immutable_v1 BEFORE UPDATE OR DELETE ON dayu_platform.treatment_lines
FOR EACH ROW WHEN (OLD.eligibility_disposition='ELIGIBLE')
EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.treatment_lines ENABLE ALWAYS TRIGGER staged_o29_treatment_immutable_v1;
