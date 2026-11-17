-- Staged O39 coverage and abstention, dependent on the O33 source and result guards.
-- Numeric members are derived once per exact eligible Q12 and immutable Q39 binding.
-- Preserve the authenticated no-assessment binding for before-send cancellation.
CREATE FUNCTION dayu_platform._outcome_cancelled_binding_v1(
    p_binding dayu_platform.unit_primary_treatment_bindings,p_cut_at timestamptz
) RETURNS boolean LANGUAGE plpgsql STABLE STRICT SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
BEGIN
    IF (NOT p_binding.assessment_present AND p_binding.evidence_state='NO_USABLE_RESULT'
        AND (p_binding.consumption_disposition,p_binding.failure_code)=('AUDIT_ONLY_CANCELLED','CANCEL_REQUESTED')
        AND p_binding.assessment_ref_sha256=dayu_platform._outcome_cut_hash_v1(
            'DAYU_STAGED_Q39_ASSESSMENT_REF_V1',to_jsonb('NO_AS'::text))
        AND isfinite(p_binding.created_at) AND p_binding.created_at<=p_cut_at
        AND p_binding.binding_id=dayu_platform._economic_uuid_v1_internal(
            convert_to('DAYU_STAGED_Q39_NO_SEND_CANCELLED_ID_V1','UTF8')||decode('00','hex')
            ||decode(p_binding.evidence_sha256,'hex'))
        AND p_binding.binding_sha256=encode(sha256(dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
            'DAYU_STAGED_Q39_NO_SEND_CANCELLED_V1',to_jsonb(p_binding)-'binding_sha256'),1)),'hex')
    ) IS NOT TRUE THEN
        RETURN false;
    END IF;
    RETURN EXISTS (
        SELECT 1 FROM dayu_platform.agent_assessment_execution_evidence e
        JOIN dayu_platform.agent_research_invocation_results r USING
            (tenant_id,invocation_id,invocation_version,intent_sha256,result_id,result_version,result_sha256)
        WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,
               e.decision_batch_id,e.decision_batch_version,e.decision_batch_sha256,
               e.unit_id,e.unit_version,e.unit_sha256,e.candidate_id,e.security_id,
               e.evidence_bundle_id,e.evidence_bundle_version,e.evidence_bundle_sha256,
               e.invocation_id,e.invocation_version,e.intent_sha256,e.assessment_execution_evidence_id,
               e.evidence_version,e.evidence_sha256,e.evidence_state,e.consumption_disposition,e.failure_code)
            = (p_binding.tenant_id,p_binding.experiment_id,p_binding.experiment_version,p_binding.experiment_config_sha256,
               p_binding.decision_batch_id,p_binding.decision_batch_version,p_binding.decision_batch_sha256,
               p_binding.unit_id,p_binding.unit_version,p_binding.unit_sha256,p_binding.candidate_id,p_binding.security_id,
               p_binding.evidence_bundle_id,p_binding.evidence_bundle_version,p_binding.evidence_bundle_sha256,
               p_binding.invocation_id,p_binding.invocation_version,p_binding.intent_sha256,p_binding.assessment_execution_evidence_id,
               p_binding.evidence_version,p_binding.evidence_sha256,p_binding.evidence_state,
               p_binding.consumption_disposition,p_binding.failure_code)
          AND (r.host_outcome,r.consumption_disposition)=('NO_SEND_PROVEN','AUDIT_ONLY_CANCELLED')
          AND e.created_at BETWEEN r.committed_at AND p_binding.created_at
          AND e.evidence_sha256=encode(sha256(dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
              'DAYU_STAGED_Q34_NO_SEND_CANCELLED_V1',to_jsonb(e)-'evidence_sha256',
              r.generic_envelope_sha256,r.generic_result_document_sha256,r.usage_observation_sha256),1)),'hex')
    );
END;
$body$;
ALTER FUNCTION dayu_platform._outcome_cancelled_binding_v1(dayu_platform.unit_primary_treatment_bindings,timestamptz)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._outcome_cancelled_binding_v1(dayu_platform.unit_primary_treatment_bindings,timestamptz)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE FUNCTION dayu_platform._outcome_coverage_denominator_v1(p_common dayu_platform.common_outcome_snapshots)
RETURNS TABLE(member_count bigint,validated_count bigint,abstained_count bigint,member_root character(64))
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    eligible_count bigint;
    unit_count bigint;
    invalid_unit boolean;
    invalid_binding boolean;
    no_assessment constant character(64):=dayu_platform._outcome_cut_hash_v1(
        'DAYU_ASSESSMENT_REF_V1',to_jsonb('NO_AS'::text));
    invalid constant text:='ASSESSMENT_COVERAGE_BINDING_LINEAGE_INVALID';
BEGIN
    -- Callers hold Q10 and Q53. The existing O33 guards serialize changes
    -- to the frozen membership and to every Q39/Q37 source with Q10.
    WITH units AS MATERIALIZED (
        SELECT u.* FROM dayu_platform.quant_experiment_units u
        WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256)
            =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256)
        ORDER BY u.decision_batch_id,u.decision_batch_version,u.unit_id,u.unit_version FOR SHARE OF u
    ),
    bindings AS MATERIALIZED (
        SELECT b AS binding,b.*,u.eligibility_result
        FROM dayu_platform.unit_primary_treatment_bindings b
        JOIN units u USING (
            tenant_id,experiment_id,experiment_version,experiment_config_sha256,
            decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,
            candidate_id,security_id,evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256)
        ORDER BY b.decision_batch_id,b.decision_batch_version,b.unit_id,b.unit_version
    ),
    assessments AS MATERIALIZED (
        SELECT a.tenant_id,a.assessment_id,a.assessment_version,a.assessment_sha256
        FROM dayu_platform.agent_assessments a JOIN bindings b USING (
            tenant_id,experiment_id,experiment_version,experiment_config_sha256,
            decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,
            candidate_id,security_id,evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256,
            invocation_id,invocation_version,intent_sha256,
            assessment_execution_evidence_id,evidence_version,evidence_sha256,
            assessment_id,assessment_version,assessment_sha256)
        WHERE b.eligibility_result='ELIGIBLE' AND b.assessment_present AND a.state=b.assessment_state
        ORDER BY a.assessment_id,a.assessment_version
    )
    SELECT
        (SELECT count(*) FROM units),
        (SELECT count(*) FROM units WHERE eligibility_result='ELIGIBLE'),
        EXISTS (
            SELECT 1 FROM units u WHERE
                (u.eligibility_result IN ('ELIGIBLE','INELIGIBLE') AND u.horizon_id=p_common.horizon_id
                 AND (u.policy_snapshot_id,u.policy_snapshot_version,u.policy_snapshot_sha256)
                    =(p_common.policy_snapshot_id,p_common.policy_snapshot_version,p_common.policy_snapshot_sha256)) IS NOT TRUE
        ),
        EXISTS (
            SELECT 1 FROM bindings b
            WHERE b.eligibility_result IS DISTINCT FROM 'ELIGIBLE'
                OR (NOT b.assessment_present AND b.assessment_ref_sha256 IS DISTINCT FROM no_assessment
                    AND dayu_platform._outcome_cancelled_binding_v1(b.binding,p_common.cut_sealed_at) IS NOT TRUE)
                OR (b.assessment_present AND (b.assessment_state IS DISTINCT FROM 'SEALED' OR NOT EXISTS (
                    SELECT 1 FROM assessments a
                    WHERE (a.tenant_id,a.assessment_id,a.assessment_version,a.assessment_sha256)
                        =(b.tenant_id,b.assessment_id,b.assessment_version,b.assessment_sha256)
                )))
        ),
        count(*),
        count(*) FILTER (WHERE assessment_present AND assessment_state='SEALED'
            AND consumption_disposition='USABLE' AND evidence_state='VALIDATED'),
        count(*) FILTER (WHERE assessment_present AND assessment_state='SEALED'
            AND consumption_disposition='USABLE' AND evidence_state='ABSTAINED'),
        dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_COVERAGE_DENOMINATOR_V1',coalesce(
            jsonb_agg(jsonb_build_array(
                tenant_id,experiment_id,experiment_version,experiment_config_sha256,
                decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,
                candidate_id,security_id,binding_id,binding_sha256,invocation_id,invocation_version,intent_sha256,
                assessment_execution_evidence_id,evidence_version,evidence_sha256,evidence_state,
                consumption_disposition,assessment_present,assessment_state,assessment_ref_sha256,assessment_sha256)
                ORDER BY decision_batch_id,decision_batch_version,unit_id,unit_version),'[]'::jsonb))
    INTO unit_count,eligible_count,invalid_unit,invalid_binding,member_count,validated_count,abstained_count,member_root
    FROM bindings WHERE eligibility_result='ELIGIBLE';

    IF unit_count IS DISTINCT FROM p_common.materialized_unit_count::bigint OR invalid_unit THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ASSESSMENT_COVERAGE_DENOMINATOR_INVALID';
    END IF;
    -- Original uq_q39_one_binding_per_unit makes the exact eligible count
    -- equality a completeness proof over the full Q12 join.
    IF invalid_binding OR member_count IS DISTINCT FROM eligible_count THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN NEXT;
END;
$body$;

CREATE FUNCTION dayu_platform._outcome_coverage_metric_hash_v1(p_row dayu_platform.assessment_calibration_metrics)
RETURNS character(64) LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET TimeZone='UTC'
AS $body$
    SELECT dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_COVERAGE_METRIC_V1',
        dayu_platform._outcome_projection_json_v1(to_jsonb(p_row)-'metric_sha256'));
$body$;

CREATE FUNCTION dayu_platform._outcome_coverage_expected_v1(
    p_common dayu_platform.common_outcome_snapshots,p_created_at timestamptz
)
RETURNS SETOF dayu_platform.assessment_calibration_metrics
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    boundary dayu_platform.assessment_calibration_metrics%ROWTYPE;
    result dayu_platform.assessment_calibration_metrics%ROWTYPE;
    projection record;
    wire jsonb;
    code text;
    numerator bigint;
BEGIN
    IF p_created_at IS NULL OR NOT isfinite(p_created_at) OR p_created_at<p_common.cut_sealed_at
       OR (p_common.sealed_at IS NOT NULL AND p_created_at>p_common.sealed_at) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ASSESSMENT_COVERAGE_BOUNDARY_INVALID';
    END IF;
    SELECT * INTO STRICT projection FROM dayu_platform._outcome_coverage_denominator_v1(p_common);
    boundary:=jsonb_populate_record(NULL::dayu_platform.assessment_calibration_metrics,to_jsonb(p_common));
    boundary.algorithm_version:=1;
    wire:=dayu_platform._outcome_projection_json_v1(jsonb_strip_nulls(to_jsonb(boundary)-'created_at'));
    boundary.created_at:=p_created_at;
    boundary.input_manifest_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_COVERAGE_INPUT_V1',
        jsonb_build_array(wire,projection.member_count,projection.member_root));
    boundary.decision_bucket:='ALL';
    boundary.confidence_lower_ppm:=0;
    boundary.confidence_upper_ppm:=1000000;
    boundary.bucket_key_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_COVERAGE_BUCKET_V1',
        jsonb_build_array('ALL',0,1000000));
    boundary.denominator_count:=projection.member_count;

    FOREACH code IN ARRAY ARRAY['COVERAGE_PPM','ABSTENTION_PPM'] LOOP
        result:=boundary;
        result.metric_code:=code;
        numerator:=CASE code WHEN 'COVERAGE_PPM' THEN projection.validated_count ELSE projection.abstained_count END;
        result.numerator_count:=CASE WHEN boundary.denominator_count>0 THEN numerator END;
        result.metric_value_ppm:=div(numerator::numeric*1000000,nullif(boundary.denominator_count,0))::integer;
        result.metric_sha256:=dayu_platform._outcome_coverage_metric_hash_v1(result);
        RETURN NEXT result;
    END LOOP;
END;
$body$;

CREATE FUNCTION dayu_platform.generate_assessment_calibration_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash character(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_hash character(64)
) RETURNS SETOF dayu_platform.assessment_calibration_metrics
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    expected dayu_platform.assessment_calibration_metrics[];
    stored dayu_platform.assessment_calibration_metrics[];
    observed_at timestamptz;
    invalid constant text:='ASSESSMENT_COVERAGE_BOUNDARY_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='ASSESSMENT_COVERAGE_REQUIRES_REPEATABLE_READ';
    END IF;
    PERFORM 1 FROM dayu_platform.quant_policy_snapshots p JOIN dayu_platform.quant_experiments e
        USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash) AND p.state='SEALED'
    FOR SHARE OF p;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM 1 FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash) AND e.state='FROZEN' FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash)
    FOR UPDATE;
    IF ROW(common.snapshot_state,common.row_version) NOT IN (ROW('CUT_SEALED',1),ROW('SEALED',2))
       OR common.cut_sealed_at IS NULL OR common.cost_set_state<>'SEALED'
       OR common.expected_calibration_metric_count<2 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM 1 FROM dayu_platform._seal_common_outcome_cut_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash);

    SELECT array_agg(m ORDER BY m.metric_code COLLATE "C"),min(m.created_at) INTO stored,observed_at
    FROM dayu_platform.assessment_calibration_metrics m
    WHERE (m.tenant_id,m.outcome_snapshot_id,m.outcome_snapshot_version)
        =(p_tenant,p_snapshot,p_snapshot_version) AND m.metric_code IN ('COVERAGE_PPM','ABSTENTION_PPM');
    IF stored IS NULL AND common.snapshot_state='CUT_SEALED' THEN
        observed_at:=clock_timestamp();
    ELSIF cardinality(stored) IS DISTINCT FROM 2 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ASSESSMENT_COVERAGE_REPLAY_CONFLICT';
    END IF;

    SELECT array_agg(m ORDER BY m.metric_code COLLATE "C") INTO STRICT expected
    FROM dayu_platform._outcome_coverage_expected_v1(common,observed_at) m;
    IF stored IS NULL THEN
        INSERT INTO dayu_platform.assessment_calibration_metrics
        SELECT m.* FROM unnest(expected) m ORDER BY m.metric_code COLLATE "C";
    ELSIF stored IS DISTINCT FROM expected THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ASSESSMENT_COVERAGE_REPLAY_CONFLICT';
    END IF;
    RETURN QUERY SELECT m.* FROM unnest(expected) m ORDER BY (m.metric_code<>'COVERAGE_PPM');
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN serialization_failure THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='ASSESSMENT_COVERAGE_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform._outcome_coverage_denominator_v1(dayu_platform.common_outcome_snapshots)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._outcome_coverage_expected_v1(dayu_platform.common_outcome_snapshots,timestamptz)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._outcome_coverage_metric_hash_v1(dayu_platform.assessment_calibration_metrics)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.generate_assessment_calibration_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION
    dayu_platform._outcome_coverage_denominator_v1(dayu_platform.common_outcome_snapshots),
    dayu_platform._outcome_coverage_expected_v1(dayu_platform.common_outcome_snapshots,timestamptz),
    dayu_platform._outcome_coverage_metric_hash_v1(dayu_platform.assessment_calibration_metrics),
    dayu_platform.generate_assessment_calibration_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION
    dayu_platform.generate_assessment_calibration_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    TO dayu_platform_system_executor;

GRANT INSERT ON dayu_platform.assessment_calibration_metrics TO dayu_platform_function_owner;

DO $install$
BEGIN
    IF EXISTS (
        SELECT 1 FROM (VALUES
            ('dayu_platform.quant_experiment_units'::regclass,'outcome_final_source_guard_v1',
                'dayu_platform._outcome_final_source_guard_v1()'::regprocedure),
            ('dayu_platform.agent_assessments'::regclass,'outcome_final_source_guard_v1',
                'dayu_platform._outcome_final_source_guard_v1()'::regprocedure),
            ('dayu_platform.unit_primary_treatment_bindings'::regclass,'outcome_final_source_guard_v1',
                'dayu_platform._outcome_final_source_guard_v1()'::regprocedure),
            ('dayu_platform.assessment_calibration_metrics'::regclass,'outcome_final_stage_guard_v1',
                'dayu_platform._outcome_final_stage_guard_v1()'::regprocedure),
            ('dayu_platform.assessment_calibration_metrics'::regclass,'outcome_final_no_change_v1',
                'dayu_shadow_execution._immutable_request_v1()'::regprocedure),
            ('dayu_platform.assessment_calibration_metrics'::regclass,'outcome_final_no_truncate_v1',
                'dayu_shadow_execution._immutable_request_v1()'::regprocedure)
        ) expected(rel,name,routine)
        LEFT JOIN pg_catalog.pg_trigger actual ON actual.tgrelid=expected.rel AND actual.tgname=expected.name
            AND actual.tgfoid=expected.routine AND actual.tgenabled='A' AND NOT actual.tgisinternal
        WHERE actual.oid IS NULL
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ASSESSMENT_COVERAGE_INSTALL_PREDECESSOR_INVALID';
    END IF;
END;
$install$;
