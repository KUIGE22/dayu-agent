-- O37 从原生 Q67 缺失或核验的正向收益证据生成标签。
-- 依赖 O33 截面和阶段守卫、原 Q34/Q37 物理父链和 O41 原生 Q67。
CREATE FUNCTION dayu_platform._outcome_label_expected_v1(
    p_common dayu_platform.common_outcome_snapshots,p_unit uuid,p_version bigint,p_hash character(64)
) RETURNS dayu_platform.assessment_correctness_labels
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    source record;
    f dayu_platform.common_forward_return_snapshots%ROWTYPE;
    expected dayu_platform.assessment_correctness_labels%ROWTYPE;
    verified record;
    interval_policy record;
    invalid constant text:='ASSESSMENT_LABEL_SOURCE_INVALID';
BEGIN
    IF p_common.snapshot_state NOT IN ('CUT_SEALED','SEALED') OR p_common.cut_sealed_at IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT e AS evidence,a AS assessment INTO STRICT source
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
    WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,u.unit_id,u.unit_version,u.unit_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,p_unit,p_version,p_hash)
      AND (u.horizon_id,u.policy_snapshot_id,u.policy_snapshot_version,u.policy_snapshot_sha256)
        =(p_common.horizon_id,p_common.policy_snapshot_id,p_common.policy_snapshot_version,p_common.policy_snapshot_sha256)
      AND u.eligibility_result='ELIGIBLE' AND r.role='PRIMARY'
      AND e.consumption_disposition='USABLE' AND e.failure_code IS NULL AND a.state='SEALED'
      AND e.created_at<=a.sealed_at AND a.sealed_at<=p_common.cut_sealed_at
      AND ((e.evidence_state='ABSTAINED' AND a.decision='ABSTAIN')
           OR (e.evidence_state='VALIDATED' AND a.decision IN ('SUPPORT','CAUTION','REJECT')));

    SELECT x.* INTO STRICT f FROM dayu_platform.common_forward_return_snapshots x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
           x.decision_batch_id,x.decision_batch_version,x.decision_batch_sha256,x.unit_id,x.unit_version,x.unit_sha256,
           x.candidate_id,x.security_id,x.outcome_snapshot_id,x.outcome_snapshot_version,x.outcome_snapshot_sha256,
           x.horizon_id,x.cost_cutoff_at,x.cost_set_id,x.cost_set_version,x.cost_set_sha256,x.evaluation_version,
           x.evaluation_policy_sha256)
        =((source.evidence).tenant_id,(source.evidence).experiment_id,(source.evidence).experiment_version,
          (source.evidence).experiment_config_sha256,(source.evidence).decision_batch_id,(source.evidence).decision_batch_version,
          (source.evidence).decision_batch_sha256,p_unit,p_version,p_hash,(source.evidence).candidate_id,(source.evidence).security_id,
          p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256,
          p_common.horizon_id,p_common.cost_cutoff_at,p_common.cost_set_id,p_common.cost_set_version,p_common.cost_set_sha256,
          p_common.evaluation_version,p_common.evaluation_policy_sha256);
    IF (f.state='SEALED' AND f.row_version=1 AND f.sealed_at=f.created_at AND f.created_at>=p_common.cut_sealed_at
        AND ROW(f.policy_snapshot_id,f.policy_snapshot_version,f.policy_snapshot_sha256,
                f.threshold_policy_version,f.threshold_policy_sha256,f.return_method_version,f.return_window_seconds,
                f.return_anchor_kind,f.return_anchor_timezone,f.return_anchor_identity_sha256,
                f.brief_policy_version,f.brief_policy_sha256,f.billing_limitation_mode,
                f.observation_start_at,f.observation_end_at,f.timezone_name,f.calendar_snapshot_sha256,
                f.market_snapshot_sha256,f.corporate_action_snapshot_sha256,f.fx_snapshot_sha256)
        =ROW(p_common.policy_snapshot_id,p_common.policy_snapshot_version,p_common.policy_snapshot_sha256,
             p_common.threshold_policy_version,p_common.threshold_policy_sha256,p_common.return_method_version,p_common.return_window_seconds,
             p_common.return_anchor_kind,p_common.return_anchor_timezone,p_common.return_anchor_identity_sha256,
             p_common.brief_policy_version,p_common.brief_policy_sha256,p_common.billing_limitation_mode,
             p_common.return_observation_start_at,p_common.return_observation_end_at,p_common.return_anchor_timezone,
             p_common.calendar_snapshot_sha256,p_common.market_snapshot_sha256,p_common.corporate_action_snapshot_sha256,p_common.fx_snapshot_sha256)
        AND f.forward_snapshot_sha256=dayu_platform._common_forward_snapshot_hash_v1(f)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF f.missing_reason IS NOT NULL AND f.missing_reason<>'FORWARD_SOURCE_ABSENT' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    expected:=jsonb_populate_record(NULL::dayu_platform.assessment_correctness_labels,
        to_jsonb(source.assessment)||to_jsonb(p_common)||jsonb_build_object(
            'source_evidence_state',(source.evidence).evidence_state,
            'source_consumption_disposition',(source.evidence).consumption_disposition,
            'source_assessment_state',(source.assessment).state,
            'forward_snapshot_id',f.forward_snapshot_id,'forward_snapshot_version',f.forward_snapshot_version,
            'forward_snapshot_sha256',f.forward_snapshot_sha256,
            'forward_observation_start_at',f.observation_start_at,'forward_observation_end_at',f.observation_end_at,
            'forward_return_method_version',f.return_method_version,'label_version',1,'algorithm_version',1,
            'assessment_decision',(source.assessment).decision,
            'label',CASE WHEN (source.assessment).decision='ABSTAIN' THEN 'NOT_APPLICABLE' ELSE 'MISSING' END,
            'missing_reason',CASE WHEN (source.assessment).decision<>'ABSTAIN' THEN f.missing_reason END,
            'created_at',f.sealed_at));
    expected.label_identity_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_LABEL_IDENTITY_V1',
        jsonb_build_array(expected.tenant_id,expected.experiment_id,expected.experiment_version,expected.experiment_config_sha256,
            expected.outcome_snapshot_id,expected.outcome_snapshot_version,expected.outcome_snapshot_sha256,
            expected.assessment_execution_evidence_id,expected.evidence_version,expected.evidence_sha256,
            expected.assessment_id,expected.assessment_version,expected.assessment_sha256));
    expected.label_id:=dayu_platform._economic_uuid_v1_internal(convert_to(expected.label_identity_sha256::text,'UTF8'));
    expected.input_manifest_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_LABEL_INPUT_V1',
        jsonb_build_array(expected.label_identity_sha256,expected.evaluation_policy_sha256,expected.threshold_policy_sha256,
            f.forward_snapshot_id,f.forward_snapshot_version,f.forward_snapshot_sha256,(source.evidence).evidence_state,
            (source.evidence).consumption_disposition,(source.assessment).state,expected.algorithm_version));
    IF f.missing_reason IS NULL THEN
        SELECT * INTO STRICT verified FROM dayu_platform._verify_common_forward_present_v1(p_common,f);
    END IF;
    IF f.missing_reason IS NULL AND expected.assessment_decision<>'ABSTAIN' THEN
        SELECT i.* INTO STRICT interval_policy FROM dayu_platform._read_cut_calibration_intervals_v1(
            p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
            p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256
        ) i WHERE (i.interval_kind,i.decision)=('CORRECTNESS',expected.assessment_decision);
        IF verified.source_manifest_root_sha256 IS DISTINCT FROM f.source_manifest_root_sha256
           OR verified.security_return_ppm IS NULL OR verified.benchmark_return_ppm IS NULL
           OR verified.excess_return_ppm::bigint IS DISTINCT FROM
              verified.security_return_ppm::bigint-verified.benchmark_return_ppm::bigint THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        expected.security_return_ppm:=verified.security_return_ppm;
        expected.benchmark_return_ppm:=verified.benchmark_return_ppm;
        expected.excess_return_ppm:=verified.excess_return_ppm;
        expected.label:=CASE WHEN expected.excess_return_ppm BETWEEN interval_policy.lower_ppm AND interval_policy.upper_ppm
            THEN 'CORRECT' ELSE 'INCORRECT' END;
        expected.input_manifest_sha256:=dayu_platform._outcome_cut_hash_v1(
            'DAYU_OUTCOME_LABEL_PRESENT_INPUT_V1',jsonb_build_array(expected.input_manifest_sha256,
                f.source_manifest_root_sha256,interval_policy.interval_policy_sha256,interval_policy.lower_ppm,interval_policy.upper_ppm,
                expected.security_return_ppm,expected.benchmark_return_ppm,expected.excess_return_ppm));
    END IF;
    RETURN expected;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._outcome_label_hash_v1(p_row dayu_platform.assessment_correctness_labels)
RETURNS character(64) LANGUAGE sql IMMUTABLE STRICT SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET TimeZone='UTC'
AS $body$
    SELECT dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_LABEL_ROW_V1',to_jsonb(p_row)-'label_sha256')
$body$;

CREATE FUNCTION dayu_platform.generate_assessment_correctness_label_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash character(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_hash character(64),
    p_unit uuid,p_version bigint,p_hash character(64)
) RETURNS dayu_platform.assessment_correctness_labels
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    expected dayu_platform.assessment_correctness_labels%ROWTYPE;
    stored dayu_platform.assessment_correctness_labels%ROWTYPE;
    source_sealed_at timestamptz;
    invalid constant text:='ASSESSMENT_LABEL_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='ASSESSMENT_LABEL_REQUIRES_REPEATABLE_READ';
    END IF;
    -- 同 O33，先锁定来源实验以与 Q12/Q34/Q37 的物理守卫同步，再锁定截面。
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
    expected:=dayu_platform._outcome_label_expected_v1(common,p_unit,p_version,p_hash);
    source_sealed_at:=expected.created_at;
    BEGIN
        SELECT l.* INTO STRICT stored FROM dayu_platform.assessment_correctness_labels l
    WHERE (l.tenant_id,l.experiment_id,l.experiment_version,l.experiment_config_sha256,
           l.outcome_snapshot_id,l.outcome_snapshot_version,l.outcome_snapshot_sha256,l.unit_id,l.unit_version,l.unit_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash,p_unit,p_version,p_hash);
    EXCEPTION WHEN no_data_found THEN
        stored:=NULL;
    END;
    IF stored.label_id IS NOT NULL THEN
        expected.created_at:=stored.created_at;
        expected.label_sha256:=dayu_platform._outcome_label_hash_v1(expected);
        IF expected IS DISTINCT FROM stored OR stored.created_at<source_sealed_at THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        RETURN stored;
    END IF;
    IF common.snapshot_state IS DISTINCT FROM 'CUT_SEALED' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    expected.created_at:=clock_timestamp();
    IF expected.created_at<source_sealed_at THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    expected.label_sha256:=dayu_platform._outcome_label_hash_v1(expected);
    INSERT INTO dayu_platform.assessment_correctness_labels AS l SELECT (expected).* RETURNING l.* INTO STRICT stored;
    IF expected IS DISTINCT FROM stored THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN stored;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._outcome_label_expected_v1(dayu_platform.common_outcome_snapshots,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._outcome_label_hash_v1(dayu_platform.assessment_correctness_labels)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.generate_assessment_correctness_label_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION
    dayu_platform._outcome_label_expected_v1(dayu_platform.common_outcome_snapshots,uuid,bigint,character),
    dayu_platform._outcome_label_hash_v1(dayu_platform.assessment_correctness_labels),
    dayu_platform.generate_assessment_correctness_label_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION
    dayu_platform.generate_assessment_correctness_label_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character)
    TO dayu_platform_system_executor;
GRANT SELECT,INSERT ON dayu_platform.assessment_correctness_labels TO dayu_platform_function_owner;

CREATE POLICY outcome_label_sealed_parent_read_v1 ON dayu_platform.assessment_correctness_labels AS RESTRICTIVE
FOR SELECT TO dayu_platform_app,dayu_platform_audit
USING (dayu_platform._common_forward_parent_is_sealed_v1(
    tenant_id,experiment_id,experiment_version,experiment_config_sha256,
    outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256
));
