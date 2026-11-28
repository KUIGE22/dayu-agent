-- Staged O39 empirical success. Each exact nonnull Q56 arm row is a member
-- of the decision on its one shared eligible Q39 and SEALED Q37.
CREATE FUNCTION dayu_platform._outcome_empirical_expected_v1(
    p_common dayu_platform.common_outcome_snapshots,p_created_at timestamptz
) RETURNS SETOF dayu_platform.assessment_calibration_metrics
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    boundary dayu_platform.assessment_calibration_metrics%ROWTYPE;
    result dayu_platform.assessment_calibration_metrics%ROWTYPE;
    outcome dayu_platform.unit_outcomes%ROWTYPE;
    candidates dayu_platform.unit_outcomes[];
    interval_row record;
    decision_count integer:=0;
    wire jsonb;
    invalid constant text:='ASSESSMENT_EMPIRICAL_OUTCOME_UNIVERSE_INVALID';
BEGIN
    IF p_common.cut_sealed_at IS NULL OR p_created_at IS NULL OR NOT isfinite(p_created_at)
       OR p_created_at<p_common.cut_sealed_at
       OR (p_common.sealed_at IS NOT NULL AND p_created_at>p_common.sealed_at) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ASSESSMENT_EMPIRICAL_BOUNDARY_INVALID';
    END IF;
    -- Q10 and the O33 source triggers serialize the entire Q12/Q37/Q39
    -- population. Persisted Q56 rows serialize through the locked Q53.
    PERFORM 1 FROM dayu_platform._outcome_coverage_denominator_v1(p_common);
    SELECT array_agg(o ORDER BY o.decision_batch_id,o.decision_batch_version,o.unit_id,o.unit_version,o.arm_code COLLATE "C")
    INTO candidates FROM dayu_platform.unit_outcomes o
    WHERE (o.tenant_id,o.outcome_snapshot_id,o.outcome_snapshot_version)
        =(p_common.tenant_id,p_common.outcome_snapshot_id,p_common.outcome_snapshot_version);
    candidates:=coalesce(candidates,ARRAY[]::dayu_platform.unit_outcomes[]);
    IF cardinality(candidates) IS DISTINCT FROM 3::bigint*p_common.materialized_unit_count
       OR cardinality(candidates) IS DISTINCT FROM p_common.expected_unit_outcome_count
       OR EXISTS (
           SELECT 1 FROM dayu_platform.quant_experiment_units u
           CROSS JOIN dayu_platform.common_outcome_ledger_cuts c
           WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256)
                 =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256)
             AND (c.tenant_id,c.outcome_snapshot_id,c.outcome_snapshot_version)
                 =(p_common.tenant_id,p_common.outcome_snapshot_id,p_common.outcome_snapshot_version)
             AND NOT EXISTS (
                 SELECT 1 FROM unnest(candidates) o
                 WHERE (o.decision_batch_id,o.decision_batch_version,o.decision_batch_sha256,
                        o.unit_id,o.unit_version,o.unit_sha256,o.candidate_id,o.security_id,o.arm_id,o.arm_code)
                     =(u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256,
                       u.unit_id,u.unit_version,u.unit_sha256,u.candidate_id,u.security_id,c.arm_id,c.arm_code)
                   AND ROW(o.eligibility_result,o.eligibility_policy_version,o.eligibility_policy_sha256,
                           o.eligibility_input_sha256,o.eligibility_receipt_id,o.eligibility_receipt_version,
                           o.eligibility_receipt_sha256,o.ineligible_reason)
                     IS NOT DISTINCT FROM
                       ROW(u.eligibility_result,u.eligibility_policy_version,u.eligibility_policy_sha256,
                           u.eligibility_input_sha256,u.eligibility_receipt_id,u.eligibility_receipt_version,
                           u.eligibility_receipt_sha256,u.ineligible_reason)
                   AND ROW(coalesce(o.eligible_source_portfolio_id,o.ineligible_source_portfolio_id),
                           coalesce(o.eligible_source_portfolio_version,o.ineligible_source_portfolio_version),
                           coalesce(o.eligible_source_portfolio_sha256,o.ineligible_source_portfolio_sha256))
                     IS NOT DISTINCT FROM ROW(c.portfolio_id,c.portfolio_version,c.portfolio_sha256)
             )
       ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOREACH outcome IN ARRAY candidates LOOP
        IF NOT isfinite(outcome.created_at) OR outcome.created_at<p_common.cut_sealed_at
           OR outcome.created_at>p_created_at THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END LOOP;

    IF EXISTS (
        SELECT 1 FROM dayu_platform.unit_primary_treatment_bindings b
        JOIN dayu_platform.agent_research_invocations r USING (
            tenant_id,experiment_id,experiment_version,experiment_config_sha256,decision_batch_id,
            decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id,
            evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256,invocation_id,invocation_version,intent_sha256)
        LEFT JOIN dayu_platform.agent_assessments a ON
            (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,a.decision_batch_id,
             a.decision_batch_version,a.decision_batch_sha256,a.unit_id,a.unit_version,a.unit_sha256,
             a.candidate_id,a.security_id,a.evidence_bundle_id,a.evidence_bundle_version,a.evidence_bundle_sha256,
             a.invocation_id,a.invocation_version,a.intent_sha256,a.assessment_execution_evidence_id,a.evidence_version,
             a.evidence_sha256,a.assessment_id,a.assessment_version,a.assessment_sha256,a.state)
           =(b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,b.decision_batch_id,
             b.decision_batch_version,b.decision_batch_sha256,b.unit_id,b.unit_version,b.unit_sha256,
             b.candidate_id,b.security_id,b.evidence_bundle_id,b.evidence_bundle_version,b.evidence_bundle_sha256,
             b.invocation_id,b.invocation_version,b.intent_sha256,b.assessment_execution_evidence_id,b.evidence_version,
             b.evidence_sha256,b.assessment_id,b.assessment_version,b.assessment_sha256,b.assessment_state)
        WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256)
            =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256)
          AND (r.role IS DISTINCT FROM 'PRIMARY'
            OR (b.assessment_present AND (
                a.state IS DISTINCT FROM 'SEALED' OR b.created_at>p_common.cut_sealed_at
                OR a.sealed_at IS NULL OR a.sealed_at>b.created_at
                OR ((b.evidence_state='VALIDATED' AND a.decision IN ('SUPPORT','CAUTION','REJECT'))
                    OR (b.evidence_state='ABSTAINED' AND a.decision='ABSTAIN')) IS NOT TRUE))
          )
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ASSESSMENT_EMPIRICAL_DECISION_SOURCE_INVALID';
    END IF;

    boundary:=jsonb_populate_record(NULL::dayu_platform.assessment_calibration_metrics,to_jsonb(p_common));
    boundary.algorithm_version:=1;
    wire:=dayu_platform._outcome_projection_json_v1(jsonb_strip_nulls(to_jsonb(boundary)-'created_at'));
    boundary.created_at:=p_created_at;
    boundary.metric_code:='EMPIRICAL_OUTCOME_PPM';
    boundary.confidence_lower_ppm:=0;
    boundary.confidence_upper_ppm:=1000000;
    FOR interval_row IN
        WITH intervals AS MATERIALIZED (
            SELECT i.* FROM dayu_platform._read_cut_calibration_intervals_v1(
                p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
                p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256
            ) i WHERE i.interval_kind='EMPIRICAL_SUCCESS'
        ), members AS MATERIALIZED (
            SELECT o AS outcome,b.binding_id,b.binding_sha256,b.assessment_ref_sha256,
                a.assessment_id,a.assessment_version,a.assessment_sha256,a.decision
            FROM unnest(candidates) o
            JOIN dayu_platform.unit_primary_treatment_bindings b USING (
                tenant_id,experiment_id,experiment_version,experiment_config_sha256,decision_batch_id,
                decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id)
            JOIN dayu_platform.agent_assessments a USING (
                tenant_id,experiment_id,experiment_version,experiment_config_sha256,decision_batch_id,
                decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id,
                evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256,
                invocation_id,invocation_version,intent_sha256,assessment_execution_evidence_id,evidence_version,evidence_sha256,
                assessment_id,assessment_version,assessment_sha256)
            WHERE o.realized_metric_ppm IS NOT NULL AND b.assessment_present
              AND b.consumption_disposition='USABLE' AND a.state=b.assessment_state AND a.state='SEALED'
              AND b.created_at<=p_common.cut_sealed_at AND a.sealed_at<=p_common.cut_sealed_at
              AND ((b.evidence_state='VALIDATED' AND a.decision IN ('SUPPORT','CAUTION','REJECT'))
                   OR (b.evidence_state='ABSTAINED' AND a.decision='ABSTAIN'))
        )
        SELECT i.decision,i.lower_ppm,i.upper_ppm,i.interval_policy_sha256,i.approved_at,
            count(m.binding_id) AS member_count,
            count(*) FILTER (WHERE (m.outcome).realized_metric_ppm BETWEEN i.lower_ppm AND i.upper_ppm) AS success_count,
            dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_EMPIRICAL_MEMBERS_V1',coalesce(
                jsonb_agg(jsonb_build_array(
                    (m.outcome).decision_batch_id,(m.outcome).decision_batch_version,(m.outcome).decision_batch_sha256,
                    (m.outcome).unit_id,(m.outcome).unit_version,(m.outcome).unit_sha256,
                    (m.outcome).candidate_id,(m.outcome).security_id,(m.outcome).arm_id,(m.outcome).arm_code,
                    (m.outcome).itt_state,(m.outcome).realized_metric_ppm,(m.outcome).outcome_sha256,
                    m.binding_id,m.binding_sha256,m.assessment_ref_sha256,m.assessment_id,m.assessment_version,
                    m.assessment_sha256,m.decision) ORDER BY
                    (m.outcome).decision_batch_id,(m.outcome).decision_batch_version,(m.outcome).unit_id,
                    (m.outcome).unit_version,(m.outcome).arm_code COLLATE "C"
                ) FILTER (WHERE m.binding_id IS NOT NULL),'[]'::jsonb)) AS member_root
        FROM intervals i LEFT JOIN members m ON m.decision=i.decision
        GROUP BY i.decision,i.lower_ppm,i.upper_ppm,i.interval_policy_sha256,i.approved_at
        ORDER BY i.decision COLLATE "C"
    LOOP
        decision_count:=decision_count+1;
        result:=boundary;
        result.decision_bucket:=interval_row.decision;
        result.bucket_key_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_EMPIRICAL_KEY_V1',
            jsonb_build_array(interval_row.interval_policy_sha256,interval_row.decision,
                interval_row.lower_ppm,interval_row.upper_ppm));
        result.input_manifest_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_EMPIRICAL_INPUT_V1',
            jsonb_build_array(wire,interval_row.interval_policy_sha256,interval_row.approved_at,result.bucket_key_sha256,
                interval_row.member_count,interval_row.member_root));
        result.denominator_count:=interval_row.member_count;
        result.numerator_count:=CASE WHEN result.denominator_count>0 THEN interval_row.success_count END;
        result.metric_value_ppm:=div(interval_row.success_count::numeric*1000000,nullif(result.denominator_count,0))::integer;
        result.metric_sha256:=dayu_platform._outcome_coverage_metric_hash_v1(result);
        RETURN NEXT result;
    END LOOP;
    IF decision_count<>4 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ASSESSMENT_EMPIRICAL_INTERVAL_UNIVERSE_INVALID';
    END IF;
END;
$body$;

CREATE FUNCTION dayu_platform.generate_assessment_empirical_metrics_v1(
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
    invalid constant text:='ASSESSMENT_EMPIRICAL_BOUNDARY_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='ASSESSMENT_EMPIRICAL_REQUIRES_REPEATABLE_READ';
    END IF;
    PERFORM 1 FROM dayu_platform.quant_policy_snapshots p JOIN dayu_platform.quant_experiments e
        USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash) AND p.state='SEALED' FOR SHARE OF p;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    PERFORM 1 FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash) AND e.state='FROZEN' FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash) FOR UPDATE;
    IF ROW(common.snapshot_state,common.row_version) NOT IN (ROW('CUT_SEALED',1),ROW('SEALED',2))
       OR common.cost_set_state<>'SEALED' OR common.cut_sealed_at IS NULL
       OR common.expected_calibration_metric_count<6 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM 1 FROM dayu_platform._seal_common_outcome_cut_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash);
    SELECT array_agg(m ORDER BY m.decision_bucket COLLATE "C"),min(m.created_at) INTO stored,observed_at
    FROM dayu_platform.assessment_calibration_metrics m
    WHERE (m.tenant_id,m.outcome_snapshot_id,m.outcome_snapshot_version)
        =(p_tenant,p_snapshot,p_snapshot_version) AND m.metric_code='EMPIRICAL_OUTCOME_PPM';
    IF stored IS NULL AND common.snapshot_state='CUT_SEALED' THEN
        observed_at:=clock_timestamp();
    ELSIF cardinality(stored) IS DISTINCT FROM 4 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ASSESSMENT_EMPIRICAL_REPLAY_CONFLICT';
    END IF;
    SELECT array_agg(m ORDER BY m.decision_bucket COLLATE "C") INTO STRICT expected
    FROM dayu_platform._outcome_empirical_expected_v1(common,observed_at) m;
    IF stored IS NULL THEN
        INSERT INTO dayu_platform.assessment_calibration_metrics SELECT m.* FROM unnest(expected) m;
    ELSIF stored IS DISTINCT FROM expected THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ASSESSMENT_EMPIRICAL_REPLAY_CONFLICT';
    END IF;
    RETURN QUERY SELECT m.* FROM unnest(expected) m;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN serialization_failure OR lock_not_available THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='ASSESSMENT_EMPIRICAL_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform._outcome_empirical_expected_v1(dayu_platform.common_outcome_snapshots,timestamptz)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.generate_assessment_empirical_metrics_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION
    dayu_platform._outcome_empirical_expected_v1(dayu_platform.common_outcome_snapshots,timestamptz),
    dayu_platform.generate_assessment_empirical_metrics_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION
    dayu_platform.generate_assessment_empirical_metrics_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    TO dayu_platform_system_executor;
