-- Staged O39 confidence hit buckets and their single global weighted error.
-- The explicit staged population retains empty ABSTAIN confidence bins.
CREATE FUNCTION dayu_platform._outcome_confidence_bucket_stats_v1(
    p_labels dayu_platform.assessment_correctness_labels[],p_lower integer,p_upper integer,p_decision text
) RETURNS TABLE(label_count bigint,hit_count bigint,value_ppm integer,member_root character(64))
LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET TimeZone='UTC'
AS $body$
    SELECT count(*),count(*) FILTER (WHERE m.label='CORRECT'),
        div((count(*) FILTER (WHERE m.label='CORRECT'))::numeric*1000000,nullif(count(*),0))::integer,
        dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_CONFIDENCE_BUCKET_MEMBERS_V1',coalesce(
            jsonb_agg(jsonb_build_array(m.decision_batch_id,m.decision_batch_version,m.decision_batch_sha256,
                m.unit_id,m.unit_version,m.unit_sha256,m.candidate_id,m.security_id,
                m.assessment_id,m.assessment_version,m.assessment_sha256,m.label_id,m.label_version,
                m.label_identity_sha256,m.label_sha256)
                ORDER BY m.decision_batch_id,m.decision_batch_version,m.unit_id,m.unit_version,m.label_id),'[]'::jsonb))
    FROM unnest(p_labels) m
    WHERE m.label IN ('CORRECT','INCORRECT') AND m.assessment_decision=p_decision
      AND m.confidence_ppm>=p_lower
      AND (m.confidence_ppm<p_upper OR (p_upper=1000000 AND m.confidence_ppm=p_upper));
$body$;

CREATE FUNCTION dayu_platform._outcome_confidence_error_v1(p_denominator bigint,p_weighted_sum numeric)
RETURNS integer LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp
AS $body$
BEGIN
    IF p_denominator<0 OR p_weighted_sum<0 OR p_weighted_sum>p_denominator::numeric*1000000
       OR p_weighted_sum>99999999999999999999999999999999999999::numeric THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='CALIBRATION_CONFIDENCE_DENOMINATOR_INVALID';
    END IF;
    RETURN div(p_weighted_sum,nullif(p_denominator,0))::integer;
END;
$body$;

CREATE FUNCTION dayu_platform._outcome_confidence_expected_v1(
    p_common dayu_platform.common_outcome_snapshots,p_created_at timestamptz
) RETURNS SETOF dayu_platform.assessment_calibration_metrics
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    labels dayu_platform.assessment_correctness_labels[];
    retained dayu_platform.assessment_correctness_labels%ROWTYPE;
    expected dayu_platform.assessment_correctness_labels%ROWTYPE;
    boundary dayu_platform.assessment_calibration_metrics%ROWTYPE;
    result dayu_platform.assessment_calibration_metrics%ROWTYPE;
    source_count bigint;
    active_count bigint;
    label_root character(64);
    partition record;
    stats record;
    decision text;
    wire jsonb;
    aggregate_wire jsonb:='[]'::jsonb;
    bound_partition character(64);
    partition_count integer:=0;
    denominator numeric:=0;
    weighted_sum numeric:=0;
    invalid constant text:='CALIBRATION_CONFIDENCE_LABEL_UNIVERSE_INVALID';
BEGIN
    IF p_common.cut_sealed_at IS NULL OR p_created_at IS NULL OR NOT isfinite(p_created_at)
       OR p_created_at<p_common.cut_sealed_at
       OR (p_common.sealed_at IS NOT NULL AND p_created_at>p_common.sealed_at) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='CALIBRATION_CONFIDENCE_BOUNDARY_INVALID';
    END IF;

    -- Q10 protects changes to Q12/Q34/Q37. The locked Q53 and its
    -- ALWAYS child guards protect exact Q57 membership and every row byte.
    WITH applicable AS (
        SELECT a.assessment_id
        FROM dayu_platform.quant_experiment_units u
        JOIN dayu_platform.agent_assessment_execution_evidence e USING (
            tenant_id,experiment_id,experiment_version,experiment_config_sha256,
            decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,
            candidate_id,security_id,evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256)
        JOIN dayu_platform.agent_research_invocations r USING (
            tenant_id,experiment_id,experiment_version,experiment_config_sha256,
            decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,
            candidate_id,security_id,evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256,
            invocation_id,invocation_version,intent_sha256)
        JOIN dayu_platform.agent_assessments a USING (
            tenant_id,experiment_id,experiment_version,experiment_config_sha256,
            decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,
            candidate_id,security_id,evidence_bundle_id,evidence_bundle_version,evidence_bundle_sha256,
            invocation_id,invocation_version,intent_sha256,assessment_execution_evidence_id,evidence_version,evidence_sha256)
        WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256)
            =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256)
          AND u.eligibility_result='ELIGIBLE' AND r.role='PRIMARY' AND e.consumption_disposition='USABLE'
          AND e.evidence_state IN ('VALIDATED','ABSTAINED') AND a.state='SEALED'
    )
    SELECT count(*) INTO source_count FROM applicable;
    SELECT array_agg(l ORDER BY l.decision_batch_id,l.decision_batch_version,l.unit_id,l.unit_version,l.label_id),
        count(*) FILTER (WHERE l.label IN ('CORRECT','INCORRECT')),
        dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_CONFIDENCE_LABEL_UNIVERSE_V1',coalesce(
            jsonb_agg(jsonb_build_array(l.unit_id,l.unit_version,l.unit_sha256,l.assessment_id,l.assessment_version,
                l.assessment_sha256,l.label_id,l.label_version,l.label_identity_sha256,l.label_sha256)
                ORDER BY l.decision_batch_id,l.decision_batch_version,l.unit_id,l.unit_version,l.label_id),'[]'::jsonb))
    INTO labels,active_count,label_root
    FROM dayu_platform.assessment_correctness_labels l
    WHERE (l.tenant_id,l.outcome_snapshot_id,l.outcome_snapshot_version)
        =(p_common.tenant_id,p_common.outcome_snapshot_id,p_common.outcome_snapshot_version);

    labels:=coalesce(labels,ARRAY[]::dayu_platform.assessment_correctness_labels[]);
    IF cardinality(labels) IS DISTINCT FROM source_count
       OR source_count IS DISTINCT FROM p_common.expected_label_count::bigint
       OR cardinality(labels) IS DISTINCT FROM (
            SELECT count(DISTINCT (l.decision_batch_id,l.decision_batch_version,l.unit_id,l.unit_version))
            FROM unnest(labels) l
       ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOREACH retained IN ARRAY labels LOOP
        expected:=dayu_platform._outcome_label_expected_v1(
            p_common,retained.unit_id,retained.unit_version,retained.unit_sha256);
        expected.created_at:=retained.created_at;
        expected.label_sha256:=dayu_platform._outcome_label_hash_v1(expected);
        IF expected IS DISTINCT FROM retained OR NOT isfinite(retained.created_at)
           OR retained.created_at<p_common.cut_sealed_at OR retained.created_at>p_created_at THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END LOOP;

    boundary:=jsonb_populate_record(NULL::dayu_platform.assessment_calibration_metrics,to_jsonb(p_common));
    boundary.algorithm_version:=1;
    wire:=dayu_platform._outcome_projection_json_v1(jsonb_strip_nulls(to_jsonb(boundary)-'created_at'));
    boundary.created_at:=p_created_at;
    boundary.metric_code:='CONFIDENCE_BUCKET_HIT_PPM';

    FOR partition IN SELECT * FROM dayu_platform._read_approved_confidence_partition_v1(
        p_common.tenant_id,p_common.policy_snapshot_id,p_common.policy_snapshot_version,p_common.policy_snapshot_sha256,
        p_common.threshold_policy_version,p_common.threshold_policy_sha256
    ) LOOP
        IF NOT isfinite(partition.approved_at) OR partition.approved_at>=least(p_common.created_at,p_common.return_observation_end_at) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='CALIBRATION_CONFIDENCE_APPROVAL_AFTER_CUT';
        END IF;
        bound_partition:=partition.partition_sha256;
        partition_count:=partition_count+1;
        FOREACH decision IN ARRAY ARRAY['SUPPORT','CAUTION','REJECT','ABSTAIN'] LOOP
            SELECT * INTO STRICT stats FROM dayu_platform._outcome_confidence_bucket_stats_v1(
                labels,partition.confidence_lower_ppm,partition.confidence_upper_ppm,decision);
            result:=boundary;
            result.decision_bucket:=decision;
            result.confidence_lower_ppm:=partition.confidence_lower_ppm;
            result.confidence_upper_ppm:=partition.confidence_upper_ppm;
            result.bucket_key_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_CONFIDENCE_BUCKET_KEY_V1',
                jsonb_build_array(bound_partition,decision,result.confidence_lower_ppm,result.confidence_upper_ppm));
            result.input_manifest_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_CONFIDENCE_BUCKET_INPUT_V1',
                jsonb_build_array(wire,bound_partition,label_root,result.bucket_key_sha256,stats.label_count,stats.member_root));
            result.denominator_count:=stats.label_count;
            result.numerator_count:=CASE WHEN stats.label_count>0 THEN stats.hit_count END;
            result.metric_value_ppm:=stats.value_ppm;
            result.metric_sha256:=dayu_platform._outcome_coverage_metric_hash_v1(result);

            aggregate_wire:=aggregate_wire||jsonb_build_array(jsonb_build_array(
                result.bucket_key_sha256,result.input_manifest_sha256,result.denominator_count,
                result.metric_value_ppm,partition.bucket_midpoint_ppm));
            denominator:=denominator+result.denominator_count;
            IF result.denominator_count>0 THEN
                weighted_sum:=weighted_sum+result.denominator_count::numeric
                    *abs(result.metric_value_ppm::numeric-partition.bucket_midpoint_ppm::numeric);
            END IF;
            RETURN NEXT result;
        END LOOP;
    END LOOP;

    IF partition_count=0 OR denominator IS DISTINCT FROM active_count::numeric THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='CALIBRATION_CONFIDENCE_DENOMINATOR_INVALID';
    END IF;
    result:=boundary;
    result.metric_code:='CALIBRATION_ERROR_PPM';
    result.decision_bucket:='ALL';
    result.confidence_lower_ppm:=0;
    result.confidence_upper_ppm:=1000000;
    result.bucket_key_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_CONFIDENCE_ERROR_KEY_V1',
        jsonb_build_array(bound_partition,'ALL',0,1000000));
    result.input_manifest_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_CONFIDENCE_ERROR_INPUT_V1',
        jsonb_build_array(wire,bound_partition,label_root,aggregate_wire));
    result.denominator_count:=denominator::bigint;
    result.weighted_error_sum_ppm:=CASE WHEN denominator>0 THEN weighted_sum END;
    result.metric_value_ppm:=dayu_platform._outcome_confidence_error_v1(result.denominator_count,weighted_sum);
    result.metric_sha256:=dayu_platform._outcome_coverage_metric_hash_v1(result);
    RETURN NEXT result;
END;
$body$;

CREATE FUNCTION dayu_platform.generate_assessment_confidence_metrics_v1(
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
    invalid constant text:='CALIBRATION_CONFIDENCE_BOUNDARY_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='CALIBRATION_CONFIDENCE_REQUIRES_REPEATABLE_READ';
    END IF;
    PERFORM 1 FROM dayu_platform.quant_policy_snapshots p JOIN dayu_platform.quant_experiments e
        USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash) AND p.state='SEALED' FOR SHARE OF p;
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
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,
          p_snapshot,p_snapshot_version,p_snapshot_hash) FOR UPDATE;
    IF ROW(common.snapshot_state,common.row_version) NOT IN (ROW('CUT_SEALED',1),ROW('SEALED',2))
       OR common.cost_set_state<>'SEALED' OR common.cut_sealed_at IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM 1 FROM dayu_platform._seal_common_outcome_cut_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash);
    SELECT array_agg(m ORDER BY m.metric_code COLLATE "C",m.decision_bucket COLLATE "C",m.confidence_lower_ppm),
        min(m.created_at) INTO stored,observed_at
    FROM dayu_platform.assessment_calibration_metrics m
    WHERE (m.tenant_id,m.outcome_snapshot_id,m.outcome_snapshot_version)
        =(p_tenant,p_snapshot,p_snapshot_version) AND m.metric_code IN ('CONFIDENCE_BUCKET_HIT_PPM','CALIBRATION_ERROR_PPM');
    IF stored IS NULL AND common.snapshot_state='CUT_SEALED' THEN
        observed_at:=clock_timestamp();
    ELSIF stored IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='CALIBRATION_CONFIDENCE_REPLAY_CONFLICT';
    END IF;
    SELECT array_agg(m ORDER BY m.metric_code COLLATE "C",m.decision_bucket COLLATE "C",m.confidence_lower_ppm)
    INTO STRICT expected FROM dayu_platform._outcome_confidence_expected_v1(common,observed_at) m;
    IF cardinality(expected)+2>common.expected_calibration_metric_count THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='CALIBRATION_CONFIDENCE_DENOMINATOR_INVALID';
    END IF;
    IF stored IS NULL THEN
        INSERT INTO dayu_platform.assessment_calibration_metrics SELECT m.* FROM unnest(expected) m;
    ELSIF stored IS DISTINCT FROM expected THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='CALIBRATION_CONFIDENCE_REPLAY_CONFLICT';
    END IF;
    RETURN QUERY SELECT m.* FROM unnest(expected) m;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN serialization_failure OR lock_not_available THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='CALIBRATION_CONFIDENCE_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform._outcome_confidence_bucket_stats_v1(dayu_platform.assessment_correctness_labels[],integer,integer,text)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._outcome_confidence_error_v1(bigint,numeric)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._outcome_confidence_expected_v1(dayu_platform.common_outcome_snapshots,timestamptz)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.generate_assessment_confidence_metrics_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION
    dayu_platform._outcome_confidence_bucket_stats_v1(dayu_platform.assessment_correctness_labels[],integer,integer,text),
    dayu_platform._outcome_confidence_error_v1(bigint,numeric),
    dayu_platform._outcome_confidence_expected_v1(dayu_platform.common_outcome_snapshots,timestamptz),
    dayu_platform.generate_assessment_confidence_metrics_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION
    dayu_platform.generate_assessment_confidence_metrics_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    TO dayu_platform_system_executor;
