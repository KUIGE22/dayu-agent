-- Staged O39 REJECT avoided-loss. Positive membership requires a retained
-- first-admission, zero-increase BUY VETO from native O28 and O42.
CREATE FUNCTION dayu_platform._outcome_reject_veto_source_v1(
    p_common dayu_platform.common_outcome_snapshots,p_right dayu_platform.unit_outcomes,
    p_binding dayu_platform.unit_primary_treatment_bindings
) RETURNS jsonb LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    cut dayu_platform.common_outcome_ledger_cuts%ROWTYPE;
    observation dayu_platform.unit_arm_checkpoint_observation_receipts%ROWTYPE;
    checked dayu_platform.unit_arm_checkpoint_observation_receipts%ROWTYPE;
    checkpoint dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    effect dayu_platform.execution_effect_bundles%ROWTYPE;
    source record;
    operation_key character(64);
    scope jsonb;
    invalid constant text:='ASSESSMENT_REJECT_VETO_LINEAGE_UNAVAILABLE';
BEGIN
    SELECT c.* INTO STRICT cut FROM dayu_platform.common_outcome_ledger_cuts c
    WHERE (c.tenant_id,c.outcome_snapshot_id,c.outcome_snapshot_version,c.arm_id,c.arm_code)
        =(p_common.tenant_id,p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_right.arm_id,p_right.arm_code);
    SELECT o.* INTO STRICT observation FROM dayu_platform.unit_arm_checkpoint_observation_receipts o
    WHERE (o.tenant_id,o.observation_receipt_id,o.observation_receipt_version,o.observation_receipt_sha256)
        =(p_right.tenant_id,p_right.eligible_observation_receipt_id,
          p_right.eligible_observation_receipt_version,p_right.eligible_observation_receipt_sha256)
      AND o.observed_at=cut.cut_observed_at AND o.observed_checkpoint_state='NO_EFFECT_CLOSED';
    -- The deterministic receipt exists before the readback call. This rules
    -- out the first-write branch of O42 even in the original cut transaction.
    IF observation.observation_receipt_id IS DISTINCT FROM dayu_platform._economic_uuid_v1_internal(
        dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
            'DAYU_NO_EFFECT_CHECKPOINT_CUT_ID_V1',cut.tenant_id,cut.outcome_snapshot_id,cut.outcome_snapshot_version,
            cut.outcome_snapshot_sha256,cut.ledger_cut_sha256,observation.checkpoint_id,observation.checkpoint_version),1)
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    checked:=dayu_shadow_execution._observe_no_effect_checkpoint_at_cut_v1(
        cut.tenant_id,cut.outcome_snapshot_id,cut.outcome_snapshot_version,cut.outcome_snapshot_sha256,
        cut.ledger_cut_sha256,observation.checkpoint_id,observation.checkpoint_version);
    IF checked IS DISTINCT FROM observation THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT c.* INTO STRICT checkpoint FROM dayu_platform.unit_arm_continuation_checkpoints c
    WHERE (c.tenant_id,c.checkpoint_id,c.checkpoint_version)
        =(observation.tenant_id,observation.checkpoint_id,observation.checkpoint_version)
      AND c.row_version=observation.observed_row_version AND c.checkpoint_sha256=observation.observed_checkpoint_sha256
      AND c.checkpoint_sha256=dayu_platform._normal_settlement_q048_hash_v1_internal(c);
    -- Peer NO_EFFECT checkpoints keep original proposal fields nullable;
    -- the native Q66/zero-delta Q43 at the exact Q85 authority supplies them.
    SELECT x.* INTO STRICT effect FROM dayu_platform.execution_effect_bundles x
    WHERE (x.tenant_id,x.portfolio_id,x.portfolio_version,x.economic_commit_ordinal,
           x.economic_manifest_root_sha256,x.economic_commit_sha256)
        =(cut.tenant_id,cut.portfolio_id,cut.portfolio_version,cut.economic_commit_ordinal,
          cut.economic_manifest_root_sha256,cut.economic_commit_sha256)
      AND (x.effect_kind,x.effect_ordinal,x.effect_bundle_version)=('ADMISSION',0,1)
      AND (x.decision_batch_id,x.decision_batch_version,x.decision_batch_sha256,x.unit_id,x.unit_version,x.unit_sha256,
           x.candidate_id,x.security_id,x.execution_window_id)
        =(checkpoint.decision_batch_id,checkpoint.decision_batch_version,checkpoint.decision_batch_sha256,
          checkpoint.unit_id,checkpoint.unit_version,checkpoint.unit_sha256,checkpoint.candidate_id,checkpoint.security_id,
          checkpoint.execution_window_id);
    SELECT * INTO STRICT source FROM dayu_shadow_execution._read_peer_no_effect_source_v1(
        effect.tenant_id,effect.proposal_id,effect.proposal_version,effect.proposal_sha256);
    IF ROW((source.risk).risk_verdict_id,(source.risk).verdict_sha256,
           source.assessment_execution_evidence_id,source.evidence_version,source.evidence_sha256)
       IS DISTINCT FROM ROW(effect.risk_verdict_id,effect.verdict_sha256,
           p_binding.assessment_execution_evidence_id,p_binding.evidence_version,p_binding.evidence_sha256)
       OR (source.risk).accepted_delta_quantity IS DISTINCT FROM 0::numeric THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- Re-bind the current immutable proposal/treatment/risk parent bytes to
    -- the O28 effect. The stored Q43 by itself cannot prove VETO provenance.
    scope:=to_jsonb(source.risk)-ARRAY['baseline_allocation_batch_id','baseline_version','baseline_sha256',
        'baseline_line_ordinal','baseline_line_sha256','treatment_line_id','treatment_line_version','treatment_line_sha256',
        'proposal_id','proposal_version','proposal_sha256','proposal_line_ordinal','proposal_line_sha256','risk_verdict_id',
        'verdict_sha256','verdict','current_quantity','accepted_target_quantity','accepted_delta_quantity','lot_size',
        'reason_code','portfolio_snapshot_sha256','market_snapshot_sha256','risk_policy_sha256','created_at']
        ||jsonb_build_object('execution_window_id',source.execution_window_id);
    operation_key:=dayu_platform._economic_hash_v1_internal('DAYU_PEER_NO_EFFECT_OPERATION_V1',
        dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
            'schema','investment.peer-no-effect-candidate/v1','scope',scope,'checkpoint_id',checkpoint.checkpoint_id,
            'source_sha256',encode(sha256(source.source_bytes),'hex')),1));
    IF operation_key IS DISTINCT FROM effect.effect_key_sha256
       OR checkpoint.checkpoint_id IS DISTINCT FROM dayu_platform._economic_uuid_v1_internal(
           dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
               'DAYU_PEER_CONTINUATION_CHECKPOINT_V1',scope),1)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN jsonb_build_array(cut.ledger_cut_sha256,observation.observation_receipt_id,
        observation.observation_receipt_sha256,effect.execution_effect_bundle_id,effect.effect_bundle_sha256,
        operation_key,(source.risk).proposal_sha256,(source.risk).treatment_line_sha256,
        (source.risk).verdict_sha256,p_binding.binding_id,p_binding.binding_sha256,p_binding.assessment_sha256);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._outcome_reject_avoided_loss_expected_v1(
    p_common dayu_platform.common_outcome_snapshots,p_created_at timestamptz
) RETURNS dayu_platform.assessment_calibration_metrics
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    item record;
    pair dayu_platform.pair_deltas%ROWTYPE;
    expected dayu_platform.pair_deltas%ROWTYPE;
    binding dayu_platform.unit_primary_treatment_bindings%ROWTYPE;
    assessment dayu_platform.agent_assessments%ROWTYPE;
    result dayu_platform.assessment_calibration_metrics%ROWTYPE;
    proof jsonb;
    roster jsonb:='[]'::jsonb;
    wire jsonb;
    pair_count bigint:=0;
    member_count bigint:=0;
    win_count bigint:=0;
    invalid constant text:='ASSESSMENT_REJECT_PAIR_UNIVERSE_INVALID';
BEGIN
    IF p_common.cut_sealed_at IS NULL OR p_created_at IS NULL OR NOT isfinite(p_created_at)
       OR p_created_at<p_common.cut_sealed_at
       OR (p_common.sealed_at IS NOT NULL AND p_created_at>p_common.sealed_at) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ASSESSMENT_REJECT_BOUNDARY_INVALID';
    END IF;
    PERFORM 1 FROM dayu_platform._outcome_coverage_denominator_v1(p_common);
    -- Begin at all exact Q12 units and both peer directions. Missing means a
    -- retained pair with an explicit missing side, never an omitted receipt.
    FOR item IN
        SELECT u AS unit,l AS left_outcome,r AS right_outcome,p AS pair_row
        FROM dayu_platform.quant_experiment_units u
        CROSS JOIN (VALUES ('A1'),('A2')) AS arm(code)
        LEFT JOIN dayu_platform.unit_outcomes l ON
            (l.tenant_id,l.outcome_snapshot_id,l.outcome_snapshot_version,l.unit_id,l.unit_version,l.unit_sha256,l.arm_code)
            =(u.tenant_id,p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,u.unit_id,u.unit_version,u.unit_sha256,'Q0')
        LEFT JOIN dayu_platform.unit_outcomes r ON
            (r.tenant_id,r.outcome_snapshot_id,r.outcome_snapshot_version,r.unit_id,r.unit_version,r.unit_sha256,r.arm_code)
            =(u.tenant_id,p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,u.unit_id,u.unit_version,u.unit_sha256,arm.code)
        LEFT JOIN dayu_platform.pair_deltas p ON
            (p.tenant_id,p.outcome_snapshot_id,p.outcome_snapshot_version,p.unit_id,p.unit_version,p.unit_sha256,
             p.left_arm_code,p.right_arm_code,p.metric_code)
            =(u.tenant_id,p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,u.unit_id,u.unit_version,u.unit_sha256,
              'Q0',arm.code,'REALIZED_METRIC_PPM')
        WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256)
            =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256)
        ORDER BY u.decision_batch_id,u.decision_batch_version,u.unit_id,u.unit_version,arm.code COLLATE "C"
    LOOP
        pair:=item.pair_row;
        pair_count:=pair_count+1;
        IF (item.left_outcome).unit_id IS NULL OR (item.right_outcome).unit_id IS NULL OR pair.unit_id IS NULL
           OR NOT isfinite(pair.created_at)
           OR pair.created_at<greatest(p_common.cut_sealed_at,(item.left_outcome).created_at,(item.right_outcome).created_at)
           OR pair.created_at>p_created_at THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        expected:=dayu_platform._outcome_pair_expected_v1(p_common,item.left_outcome,item.right_outcome);
        expected.created_at:=pair.created_at;
        expected.delta_value:=expected.delta_value::numeric(38,12);
        expected.comparison_sha256:=dayu_platform._outcome_pair_hash_v1(expected);
        IF pair IS DISTINCT FROM expected THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        IF pair.comparison_state<>'COMPARABLE' THEN CONTINUE; END IF;

        SELECT b.* INTO STRICT binding FROM dayu_platform.unit_primary_treatment_bindings b
        WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,b.decision_batch_id,
               b.decision_batch_version,b.decision_batch_sha256,b.unit_id,b.unit_version,b.unit_sha256,
               b.candidate_id,b.security_id,b.evidence_bundle_id,b.evidence_bundle_version,b.evidence_bundle_sha256)
            =((item.unit).tenant_id,(item.unit).experiment_id,(item.unit).experiment_version,(item.unit).experiment_config_sha256,
               (item.unit).decision_batch_id,(item.unit).decision_batch_version,(item.unit).decision_batch_sha256,
               (item.unit).unit_id,(item.unit).unit_version,(item.unit).unit_sha256,(item.unit).candidate_id,(item.unit).security_id,
               (item.unit).evidence_bundle_id,(item.unit).evidence_bundle_version,(item.unit).evidence_bundle_sha256);
        IF binding.created_at>p_common.cut_sealed_at OR NOT EXISTS (
            SELECT 1 FROM dayu_platform.agent_research_invocations r
            WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,
                   r.decision_batch_id,r.decision_batch_version,r.decision_batch_sha256,r.unit_id,r.unit_version,
                   r.unit_sha256,r.candidate_id,r.security_id,r.evidence_bundle_id,r.evidence_bundle_version,
                   r.evidence_bundle_sha256,r.invocation_id,r.invocation_version,r.intent_sha256)
                =(binding.tenant_id,binding.experiment_id,binding.experiment_version,binding.experiment_config_sha256,
                  binding.decision_batch_id,binding.decision_batch_version,binding.decision_batch_sha256,binding.unit_id,
                  binding.unit_version,binding.unit_sha256,binding.candidate_id,binding.security_id,binding.evidence_bundle_id,
                  binding.evidence_bundle_version,binding.evidence_bundle_sha256,binding.invocation_id,
                  binding.invocation_version,binding.intent_sha256)
              AND r.role='PRIMARY'
        ) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ASSESSMENT_REJECT_DECISION_SOURCE_INVALID';
        END IF;
        IF NOT binding.assessment_present THEN CONTINUE; END IF;
        SELECT a.* INTO STRICT assessment FROM dayu_platform.agent_assessments a
        WHERE (a.tenant_id,a.assessment_id,a.assessment_version,a.assessment_sha256,a.state)
            =(binding.tenant_id,binding.assessment_id,binding.assessment_version,binding.assessment_sha256,binding.assessment_state)
          AND a.state='SEALED' AND a.sealed_at<=binding.created_at;
        IF ((binding.evidence_state='VALIDATED' AND assessment.decision IN ('SUPPORT','CAUTION','REJECT'))
              OR (binding.evidence_state='ABSTAINED' AND assessment.decision='ABSTAIN')) IS NOT TRUE
           OR binding.consumption_disposition<>'USABLE' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ASSESSMENT_REJECT_DECISION_SOURCE_INVALID';
        END IF;
        IF assessment.decision<>'REJECT' THEN CONTINUE; END IF;
        proof:=dayu_platform._outcome_reject_veto_source_v1(p_common,item.right_outcome,binding);
        member_count:=member_count+1;
        IF pair.delta_value>=0 THEN win_count:=win_count+1; END IF;
        roster:=roster||jsonb_build_array(jsonb_build_array(
            pair.decision_batch_id,pair.decision_batch_version,pair.unit_id,pair.unit_version,pair.unit_sha256,
            pair.right_arm_id,pair.right_arm_code,pair.comparison_sha256,pair.left_outcome_sha256,pair.right_outcome_sha256,
            (item.left_outcome).realized_metric_ppm,(item.right_outcome).realized_metric_ppm,proof));
    END LOOP;
    IF pair_count IS DISTINCT FROM 2::bigint*p_common.materialized_unit_count OR pair_count IS DISTINCT FROM (
        SELECT count(*) FROM dayu_platform.pair_deltas p
        WHERE (p.tenant_id,p.outcome_snapshot_id,p.outcome_snapshot_version)
            =(p_common.tenant_id,p_common.outcome_snapshot_id,p_common.outcome_snapshot_version)
          AND p.left_arm_code='Q0'
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    result:=jsonb_populate_record(NULL::dayu_platform.assessment_calibration_metrics,to_jsonb(p_common));
    result.algorithm_version:=1;
    wire:=dayu_platform._outcome_projection_json_v1(jsonb_strip_nulls(to_jsonb(result)-'created_at'));
    result.created_at:=p_created_at;
    result.metric_code:='REJECT_AVOIDED_LOSS_PPM';
    result.decision_bucket:='REJECT';
    result.confidence_lower_ppm:=0;
    result.confidence_upper_ppm:=1000000;
    result.bucket_key_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_REJECT_AVOIDED_LOSS_KEY_V1',
        jsonb_build_array('REJECT',0,1000000));
    result.input_manifest_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_REJECT_AVOIDED_LOSS_INPUT_V1',
        jsonb_build_array(wire,result.bucket_key_sha256,member_count,
            dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_REJECT_AVOIDED_LOSS_MEMBERS_V1',roster)));
    result.denominator_count:=member_count;
    result.numerator_count:=CASE WHEN member_count>0 THEN win_count END;
    result.metric_value_ppm:=div(win_count::numeric*1000000,nullif(member_count,0))::integer;
    result.metric_sha256:=dayu_platform._outcome_coverage_metric_hash_v1(result);
    RETURN result;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform.generate_assessment_reject_avoided_loss_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash character(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_hash character(64)
) RETURNS dayu_platform.assessment_calibration_metrics
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    expected dayu_platform.assessment_calibration_metrics%ROWTYPE;
    stored dayu_platform.assessment_calibration_metrics%ROWTYPE;
    observed_at timestamptz;
    invalid constant text:='ASSESSMENT_REJECT_BOUNDARY_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='ASSESSMENT_REJECT_REQUIRES_REPEATABLE_READ';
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
       OR common.expected_calibration_metric_count<3 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM 1 FROM dayu_platform._seal_common_outcome_cut_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash);
    BEGIN
        SELECT m.* INTO STRICT stored FROM dayu_platform.assessment_calibration_metrics m
        WHERE (m.tenant_id,m.outcome_snapshot_id,m.outcome_snapshot_version)
            =(p_tenant,p_snapshot,p_snapshot_version) AND m.metric_code='REJECT_AVOIDED_LOSS_PPM';
    EXCEPTION WHEN no_data_found THEN stored:=NULL;
    WHEN too_many_rows THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ASSESSMENT_REJECT_REPLAY_CONFLICT';
    END;
    IF stored.created_at IS NOT NULL THEN
        observed_at:=stored.created_at;
    ELSIF common.snapshot_state='CUT_SEALED' THEN
        observed_at:=clock_timestamp();
    ELSE
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ASSESSMENT_REJECT_REPLAY_CONFLICT';
    END IF;
    expected:=dayu_platform._outcome_reject_avoided_loss_expected_v1(common,observed_at);
    IF stored.created_at IS NULL THEN
        INSERT INTO dayu_platform.assessment_calibration_metrics AS m SELECT (expected).* RETURNING m.* INTO STRICT stored;
    END IF;
    IF stored IS DISTINCT FROM expected THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='ASSESSMENT_REJECT_REPLAY_CONFLICT';
    END IF;
    RETURN stored;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN serialization_failure OR lock_not_available THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='ASSESSMENT_REJECT_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform._outcome_reject_veto_source_v1(dayu_platform.common_outcome_snapshots,
    dayu_platform.unit_outcomes,dayu_platform.unit_primary_treatment_bindings) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._outcome_reject_avoided_loss_expected_v1(dayu_platform.common_outcome_snapshots,timestamptz)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.generate_assessment_reject_avoided_loss_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION
    dayu_platform._outcome_reject_veto_source_v1(dayu_platform.common_outcome_snapshots,
        dayu_platform.unit_outcomes,dayu_platform.unit_primary_treatment_bindings),
    dayu_platform._outcome_reject_avoided_loss_expected_v1(dayu_platform.common_outcome_snapshots,timestamptz),
    dayu_platform.generate_assessment_reject_avoided_loss_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION
    dayu_platform.generate_assessment_reject_avoided_loss_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    TO dayu_platform_system_executor;
