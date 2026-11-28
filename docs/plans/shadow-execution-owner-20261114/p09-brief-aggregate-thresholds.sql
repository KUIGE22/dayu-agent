-- 原始 P07/P09 配对、人群和校准规则。调用方先复验 Q68/Q72 留存计划。
CREATE FUNCTION dayu_platform._read_p09_aggregate_threshold_witness_v1(
    p_brief dayu_platform.human_decision_brief_inputs,p_common dayu_platform.common_outcome_snapshots,p_selector jsonb
) RETURNS TABLE(value_kind text,observed numeric,missing_reason text,primary_ordinal integer,roster_sha256 character(64),
    population_count bigint,qualifying_count bigint)
LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    selector_kind text:=p_selector->>'kind';
    selected_arm text:=p_selector->>'arm_code';
    wanted_states text[];
    cohort_states constant text[]:=ARRAY['ELIGIBLE_TRADE','ELIGIBLE_NO_TRADE','FALLBACK','MODEL_FAILED',
        'CANCELLED','EXECUTION_FAILED','OUTCOME_MISSING','INELIGIBLE_WITH_REASON'];
    left_code text:=split_part(p_selector->>'comparison','_',1);
    right_code text:=split_part(p_selector->>'comparison','_',2);
    expected bigint;
    unique_count bigint;
    nonnull_count bigint;
    integral_count bigint;
    total numeric;
    roster jsonb;
    invalid constant text:='P09_AGGREGATE_THRESHOLD_SOURCE_INVALID';
BEGIN
    IF (p_brief.tenant_id,p_brief.experiment_id,p_brief.experiment_version,p_brief.experiment_config_sha256,
        p_brief.outcome_snapshot_id,p_brief.outcome_snapshot_version,p_brief.outcome_snapshot_sha256)
       IS DISTINCT FROM
       (p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
        p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256)
       OR (p_brief.state,p_brief.row_version,p_brief.brief_input_version,p_common.snapshot_state,p_common.row_version)
            IS DISTINCT FROM ('SEALED',1::bigint,2::bigint,'SEALED',2::bigint)
       OR p_brief.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    CASE selector_kind
    WHEN 'PAIR_MEAN_DELTA_PPM' THEN
        IF (p_selector->>'comparison' IN ('Q0_A1','Q0_A2','A1_A2') AND
            p_selector->>'metric_code'='REALIZED_METRIC_PPM' AND
            p_selector->'requires_all_materialized_comparable'='true'::jsonb) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        expected:=p_common.materialized_unit_count;
        value_kind:='I64_PPM';
    WHEN 'COHORT_RATE' THEN
        IF jsonb_typeof(p_selector->'states') IS DISTINCT FROM 'array' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        SELECT array_agg(s.value ORDER BY s.ordinality) INTO wanted_states
        FROM jsonb_array_elements_text(p_selector->'states') WITH ORDINALITY s(value,ordinality);
        IF (selected_arm IN ('Q0','A1','A2') AND cardinality(wanted_states)>0 AND wanted_states=
            ARRAY(SELECT s FROM unnest(cohort_states) s WHERE s=ANY(wanted_states))) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        expected:=p_common.materialized_unit_count;
        value_kind:='I32_PPM';
    WHEN 'CALIBRATION_METRIC' THEN
        IF (p_selector->>'metric_code' IS NOT NULL AND p_selector->>'decision_bucket' IS NOT NULL
            AND jsonb_typeof(p_selector->'confidence_lower_ppm')='number'
            AND jsonb_typeof(p_selector->'confidence_upper_ppm')='number'
            AND (p_selector->>'confidence_lower_ppm')::integer BETWEEN 0 AND (p_selector->>'confidence_upper_ppm')::integer
            AND (p_selector->>'confidence_upper_ppm')::integer<=1000000) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        expected:=1;
        value_kind:='I32_PPM';
    ELSE
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='BRIEF_THRESHOLD_SELECTOR_UNAVAILABLE';
    END CASE;

    WITH items AS MATERIALIZED (
        SELECT i.* FROM dayu_platform.human_decision_brief_input_items i
        WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version,i.brief_input_sha256)
            =(p_brief.tenant_id,p_brief.brief_input_id,p_brief.brief_input_version,p_brief.brief_input_sha256)
    ), witness AS (
        SELECT i.input_item_ordinal,i.input_item_sha256,i.source_sha256,
               jsonb_build_array(d.decision_batch_id,d.decision_batch_version,d.decision_batch_sha256,
                   d.unit_id,d.unit_version,d.unit_sha256) AS member,
               d.comparison_state='COMPARABLE' AS qualifies,d.delta_value AS value
        FROM items i JOIN dayu_platform.pair_deltas d
          ON (d.tenant_id,d.experiment_id,d.experiment_version,d.experiment_config_sha256,
              d.outcome_snapshot_id,d.outcome_snapshot_version,d.outcome_snapshot_sha256,d.decision_batch_id,
              d.decision_batch_version,d.decision_batch_sha256,d.unit_id,d.unit_version,d.unit_sha256,
              d.candidate_id,d.security_id,d.left_arm_id,d.left_arm_code,d.right_arm_id,d.right_arm_code,
              d.metric_code,d.comparison_state,d.comparison_sha256)
            =(i.tenant_id,i.experiment_id,i.experiment_version,i.experiment_config_sha256,
              i.outcome_snapshot_id,i.outcome_snapshot_version,i.outcome_snapshot_sha256,i.pd_decision_batch_id,
              i.pd_decision_batch_version,i.pd_decision_batch_sha256,i.pd_unit_id,i.pd_unit_version,i.pd_unit_sha256,
              i.pd_candidate_id,i.pd_security_id,i.pd_left_arm_id,i.pd_left_arm_code,i.pd_right_arm_id,i.pd_right_arm_code,
              i.pd_metric_code,i.pd_comparison_state,i.pd_comparison_sha256)
        WHERE selector_kind='PAIR_MEAN_DELTA_PPM' AND i.source_kind='PAIR_COMPARISON'
          AND (d.left_arm_code,d.right_arm_code,d.metric_code)=(left_code,right_code,'REALIZED_METRIC_PPM')
          AND d.missing_reason IS NOT DISTINCT FROM i.pd_missing_reason
        UNION ALL
        SELECT i.input_item_ordinal,i.input_item_sha256,i.source_sha256,
               jsonb_build_array(o.decision_batch_id,o.decision_batch_version,o.decision_batch_sha256,
                   o.unit_id,o.unit_version,o.unit_sha256),
               o.itt_state=ANY(wanted_states),CASE WHEN o.itt_state=ANY(wanted_states) THEN 1 ELSE 0 END::numeric
        FROM items i JOIN dayu_platform.unit_outcomes o
          ON (o.tenant_id,o.experiment_id,o.experiment_version,o.experiment_config_sha256,
              o.outcome_snapshot_id,o.outcome_snapshot_version,o.outcome_snapshot_sha256,o.decision_batch_id,
              o.decision_batch_version,o.decision_batch_sha256,o.unit_id,o.unit_version,o.unit_sha256,
              o.candidate_id,o.security_id,o.arm_id,o.arm_code,o.outcome_sha256)
            =(i.tenant_id,i.experiment_id,i.experiment_version,i.experiment_config_sha256,
              i.outcome_snapshot_id,i.outcome_snapshot_version,i.outcome_snapshot_sha256,i.uo_decision_batch_id,
              i.uo_decision_batch_version,i.uo_decision_batch_sha256,i.uo_unit_id,i.uo_unit_version,i.uo_unit_sha256,
              i.uo_candidate_id,i.uo_security_id,i.uo_arm_id,i.uo_arm_code,i.uo_outcome_sha256)
        WHERE selector_kind='COHORT_RATE' AND i.source_kind='UNIT_OUTCOME' AND o.arm_code=selected_arm
        UNION ALL
        SELECT i.input_item_ordinal,i.input_item_sha256,i.source_sha256,jsonb_build_array(c.metric_sha256),
               c.metric_value_ppm IS NOT NULL,c.metric_value_ppm::numeric
        FROM items i JOIN dayu_platform.assessment_calibration_metrics c
          ON (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
              c.outcome_snapshot_id,c.outcome_snapshot_version,c.outcome_snapshot_sha256,
              c.threshold_policy_version,c.threshold_policy_sha256,c.metric_code,c.decision_bucket,c.bucket_key_sha256,c.metric_sha256)
            =(i.tenant_id,i.experiment_id,i.experiment_version,i.experiment_config_sha256,
              i.outcome_snapshot_id,i.outcome_snapshot_version,i.outcome_snapshot_sha256,
              i.cal_threshold_policy_version,i.cal_threshold_policy_sha256,i.cal_metric_code,i.cal_decision_bucket,
              i.cal_bucket_key_sha256,i.cal_metric_sha256)
        WHERE selector_kind='CALIBRATION_METRIC' AND i.source_kind='CALIBRATION'
          AND (c.metric_code,c.decision_bucket,c.confidence_lower_ppm,c.confidence_upper_ppm)
            =(p_selector->>'metric_code',p_selector->>'decision_bucket',
              (p_selector->>'confidence_lower_ppm')::integer,(p_selector->>'confidence_upper_ppm')::integer)
    )
    SELECT count(*),count(DISTINCT w.member),count(w.value),count(*) FILTER (WHERE w.value=trunc(w.value)),
           count(*) FILTER (WHERE w.qualifies),sum(w.value),
           coalesce(min(w.input_item_ordinal) FILTER (WHERE NOT w.qualifies),min(w.input_item_ordinal)),
           coalesce(jsonb_agg(jsonb_build_array(w.input_item_ordinal,w.input_item_sha256,w.source_sha256,
               w.member,w.qualifies,w.value::text) ORDER BY w.input_item_ordinal),'[]')
    INTO population_count,unique_count,nonnull_count,integral_count,qualifying_count,total,primary_ordinal,roster
    FROM witness w;

    IF (population_count,unique_count,integral_count) IS DISTINCT FROM (expected,expected,nonnull_count)
       OR (selector_kind IN ('PAIR_MEAN_DELTA_PPM','CALIBRATION_METRIC') AND nonnull_count<>qualifying_count)
       OR (selector_kind='COHORT_RATE' AND nonnull_count<>population_count) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    CASE
    WHEN population_count=0 THEN
        missing_reason:='EMPTY_DENOMINATOR';
    WHEN selector_kind='PAIR_MEAN_DELTA_PPM' AND qualifying_count<>population_count THEN
        missing_reason:='PAIR_POPULATION_NOT_ALL_COMPARABLE';
    WHEN selector_kind='PAIR_MEAN_DELTA_PPM' THEN
        observed:=div(total,population_count);
    WHEN selector_kind='COHORT_RATE' THEN
        observed:=div(qualifying_count::numeric*1000000,population_count);
    WHEN qualifying_count=0 THEN
        missing_reason:='EMPTY_DENOMINATOR';
    ELSE
        observed:=total;
    END CASE;
    roster_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_P09_AGGREGATE_THRESHOLD_WITNESS_V1',
        jsonb_build_array(p_brief.tenant_id,p_brief.brief_input_id,p_brief.brief_input_version,p_brief.brief_input_sha256,
            p_brief.item_manifest_root_sha256,p_selector,population_count,qualifying_count,roster));
    RETURN NEXT;
EXCEPTION WHEN data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._read_p09_aggregate_threshold_witness_v1(
    dayu_platform.human_decision_brief_inputs,dayu_platform.common_outcome_snapshots,jsonb)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_p09_aggregate_threshold_witness_v1(
    dayu_platform.human_decision_brief_inputs,dayu_platform.common_outcome_snapshots,jsonb)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

-- 从封存的 Q09 读取聚合门槛，复验同一 Q68/Q72 后再计算规则。
CREATE FUNCTION dayu_platform._read_p09_aggregate_threshold_rules_v1(
    p_tenant uuid,p_input uuid,p_version bigint,p_hash character(64)
) RETURNS TABLE(rule_ordinal integer,requirement_met boolean,pause_required boolean,witness jsonb)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    brief dayu_platform.human_decision_brief_inputs%ROWTYPE;
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    source_item dayu_platform.human_decision_brief_input_items%ROWTYPE;
    policy record;
    reading record;
    rule jsonb;
    selector_kind text;
    expected_source_kind text;
    purpose text;
    comparison text;
    missing_behavior text;
    threshold numeric;
    invalid constant text:='P09_AGGREGATE_THRESHOLD_RULE_INVALID';
BEGIN
    PERFORM 1 FROM dayu_platform._read_brief_p09_recovery_metrics_v1(p_tenant,p_input,p_version,p_hash);
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT b.* INTO STRICT brief FROM dayu_platform.human_decision_brief_inputs b
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version,b.brief_input_sha256)
        =(p_tenant,p_input,p_version,p_hash);
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(brief.tenant_id,brief.experiment_id,brief.experiment_version,brief.experiment_config_sha256,
          brief.outcome_snapshot_id,brief.outcome_snapshot_version,brief.outcome_snapshot_sha256);
    SELECT p.* INTO STRICT policy FROM dayu_platform._read_brief_policy_authority_v1(common) p;

    FOR rule IN SELECT value FROM jsonb_array_elements(policy.brief_policy_body->'threshold_rules') LOOP
        selector_kind:=rule->'selector'->>'kind';
        expected_source_kind:=CASE selector_kind
            WHEN 'COHORT_RATE' THEN 'UNIT_OUTCOME'
            WHEN 'PAIR_MEAN_DELTA_PPM' THEN 'PAIR_COMPARISON'
            WHEN 'CALIBRATION_METRIC' THEN 'CALIBRATION'
        END;
        IF expected_source_kind IS NULL THEN
            CONTINUE;
        END IF;
        SELECT r.* INTO STRICT reading
        FROM dayu_platform._read_p09_aggregate_threshold_witness_v1(brief,common,rule->'selector') r;
        rule_ordinal:=(rule->>'ordinal')::integer;
        purpose:=rule->>'purpose';
        comparison:=rule->>'comparison';
        missing_behavior:=rule->>'missing_behavior';
        threshold:=(rule->'threshold'->>'value')::numeric;
        IF (rule->'threshold'->>'kind'=reading.value_kind AND threshold=trunc(threshold)
            AND comparison IN ('AT_LEAST','AT_MOST')
            AND ((purpose='STOP' AND missing_behavior='PAUSE') OR
                 (purpose='PROMOTION' AND missing_behavior IN ('PAUSE','NOT_MET')))
            AND ((reading.value_kind='I32_PPM' AND threshold BETWEEN -2147483648 AND 2147483647)
              OR (reading.value_kind='I64_PPM' AND threshold BETWEEN -9223372036854775808 AND 9223372036854775807))
            AND (reading.observed IS NULL)=(reading.missing_reason IS NOT NULL)) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;

        -- 零物化总体只能用 Q09 锚定。总体存在时固定到 Q72 中有实证的项目。
        IF reading.population_count=0 THEN
            expected_source_kind:='POLICY_SNAPSHOT';
        END IF;
        SELECT i.* INTO STRICT source_item FROM dayu_platform.human_decision_brief_input_items i
        WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version,i.brief_input_sha256,i.source_kind)
            =(p_tenant,p_input,p_version,p_hash,expected_source_kind)
          AND (reading.population_count=0 OR i.input_item_ordinal=reading.primary_ordinal);

        requirement_met:=coalesce(CASE comparison WHEN 'AT_LEAST' THEN reading.observed>=threshold
                                    WHEN 'AT_MOST' THEN reading.observed<=threshold END,false);
        pause_required:=NOT requirement_met AND (purpose='STOP' OR
            (reading.observed IS NULL AND missing_behavior='PAUSE'));
        witness:=jsonb_build_object(
            'rule_ordinal',rule_ordinal,'threshold_code',rule->>'threshold_code','purpose',purpose,
            'requirement_met',requirement_met,'pause_required',pause_required,
            'input_item_ordinal',source_item.input_item_ordinal,'input_item_sha256',source_item.input_item_sha256,
            'source_kind',source_item.source_kind,'source_sha256',source_item.source_sha256,
            'selector',rule->'selector','missing_behavior',missing_behavior,
            'observed',jsonb_build_object('kind',reading.value_kind,'value',reading.observed::text,
                'missing_reason',reading.missing_reason),
            'threshold',jsonb_build_object('kind',reading.value_kind,'value',threshold::text,'comparison',comparison,
                'brief_policy_sha256',policy.brief_policy_sha256,'rule_ordinal',rule_ordinal,'threshold_code',rule->>'threshold_code'),
            'population_count',reading.population_count,'qualifying_count',reading.qualifying_count,
            'roster_sha256',reading.roster_sha256);
        RETURN NEXT;
    END LOOP;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._read_p09_aggregate_threshold_rules_v1(uuid,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_p09_aggregate_threshold_rules_v1(uuid,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
