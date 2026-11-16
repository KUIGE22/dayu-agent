-- 混合截点仍使用原 O39 写者。原生已证明的减仓 SELL 不纳入 REJECT 的 VETO 分母。
CREATE FUNCTION dayu_platform._prove_mixed_reject_reduction_v1(
    p_common dayu_platform.common_outcome_snapshots,p_unit dayu_platform.quant_experiment_units,
    p_right dayu_platform.unit_outcomes,p_binding dayu_platform.unit_primary_treatment_bindings
) RETURNS jsonb
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    cut dayu_platform.common_outcome_ledger_cuts;
    retained record;
    checkpoint dayu_platform.unit_arm_continuation_checkpoints;
    observation dayu_platform.unit_arm_checkpoint_observation_receipts;
    invalid constant text:='ASSESSMENT_REJECT_REDUCTION_LINEAGE_UNAVAILABLE';
BEGIN
    SELECT c.* INTO STRICT cut FROM dayu_platform.common_outcome_ledger_cuts c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
           c.outcome_snapshot_id,c.outcome_snapshot_version,c.outcome_snapshot_sha256,c.arm_id,c.arm_code)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
          p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256,
          p_right.arm_id,p_right.arm_code)
      AND c.cut_observed_at=p_common.cut_sealed_at
      AND c.ledger_cut_sha256=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_ARM_LEDGER_CUT_V1',to_jsonb(c)-'ledger_cut_sha256');
    -- 原 Q76 SELL 后像验证器重算 G04 和 Q19/Q20，并核对 A1/A2 的原 Q65 RISK_REDUCING 证据。
    SELECT r.* INTO STRICT retained FROM dayu_platform._read_mixed_unit_terminal_v1(p_common,cut,p_unit) r;
    checkpoint:=retained.checkpoint;
    observation:=retained.observation;
    IF (p_right.arm_code IN ('A1','A2') AND p_right.algorithm_version=2 AND p_right.itt_state='ELIGIBLE_TRADE'
        AND checkpoint.last_effect_kind='FILL' AND observation.observed_checkpoint_state='SETTLED'
        AND (checkpoint.assessment_execution_evidence_id,checkpoint.evidence_version,checkpoint.evidence_sha256)
            =(p_binding.assessment_execution_evidence_id,p_binding.evidence_version,p_binding.evidence_sha256)
        AND (observation.observation_receipt_id,observation.observation_receipt_version,observation.observation_receipt_sha256)
            =(p_right.eligible_observation_receipt_id,p_right.eligible_observation_receipt_version,p_right.eligible_observation_receipt_sha256)
    ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN jsonb_build_array(cut.ledger_cut_sha256,observation.observation_receipt_id,observation.observation_receipt_sha256,
        checkpoint.last_effect_bundle_id,checkpoint.last_effect_bundle_sha256,
        p_binding.binding_id,p_binding.binding_sha256,p_binding.assessment_sha256);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._prove_mixed_reject_reduction_v1(dayu_platform.common_outcome_snapshots,
    dayu_platform.quant_experiment_units,dayu_platform.unit_outcomes,dayu_platform.unit_primary_treatment_bindings)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._prove_mixed_reject_reduction_v1(dayu_platform.common_outcome_snapshots,
    dayu_platform.quant_experiment_units,dayu_platform.unit_outcomes,dayu_platform.unit_primary_treatment_bindings)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

DO $install$
DECLARE
    target constant regprocedure:=
        'dayu_platform._outcome_reject_avoided_loss_expected_v1(dayu_platform.common_outcome_snapshots,timestamptz)'::regprocedure;
    predecessor pg_proc;
    installed pg_proc;
    successor text;
    definition text;
    invalid constant text:='MIXED_REJECT_AVOIDED_LOSS_INSTALL_CONFLICT';
BEGIN
    SELECT * INTO STRICT predecessor FROM pg_proc WHERE oid=target;
    IF current_user<>session_user OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=session_user AND rolsuper)
       OR predecessor.proowner<>'dayu_platform_function_owner'::regrole OR predecessor.prosecdef
       OR encode(sha256(convert_to(predecessor.prosrc,'UTF8')),'hex')<>'6fb24830b988e83ac2a7072f4b409bc5d6e11a55c4c9cd3d1e6e520875b27324' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    successor:=replace(predecessor.prosrc,$before$    roster jsonb:='[]'::jsonb;$before$,$after$    roster jsonb:='[]'::jsonb;
    reductions jsonb:='[]'::jsonb;
    mixed boolean;$after$);
    successor:=replace(successor,$before$    PERFORM 1 FROM dayu_platform._outcome_coverage_denominator_v1(p_common);$before$,$after$    PERFORM 1 FROM dayu_platform._outcome_coverage_denominator_v1(p_common);
    SELECT EXISTS (
        SELECT 1 FROM dayu_platform.staged_unit_realized_metric_approvals_v1 a
        WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,
               a.outcome_snapshot_id,a.outcome_snapshot_version,a.outcome_snapshot_sha256)
            =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
              p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256)
          AND a.method_bytes=dayu_platform._unit_mixed_metric_method_v1()
    ) INTO mixed;$after$);
    successor:=replace(successor,$before$        IF assessment.decision<>'REJECT' THEN CONTINUE; END IF;
        proof:=dayu_platform._outcome_reject_veto_source_v1(p_common,item.right_outcome,binding);$before$,$after$        IF assessment.decision<>'REJECT' THEN CONTINUE; END IF;
        IF mixed AND (item.right_outcome).itt_state='ELIGIBLE_TRADE' THEN
            proof:=dayu_platform._prove_mixed_reject_reduction_v1(p_common,item.unit,item.right_outcome,binding);
            reductions:=reductions||jsonb_build_array(jsonb_build_array(
                pair.comparison_sha256,pair.left_outcome_sha256,pair.right_outcome_sha256,proof));
            CONTINUE;
        END IF;
        proof:=dayu_platform._outcome_reject_veto_source_v1(p_common,item.right_outcome,binding);$after$);
    successor:=replace(successor,$before$    result.algorithm_version:=1;$before$,$after$    result.algorithm_version:=CASE WHEN mixed THEN 2 ELSE 1 END;$after$);
    successor:=replace(successor,$before$            dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_REJECT_AVOIDED_LOSS_MEMBERS_V1',roster)));$before$,$after$            dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_REJECT_AVOIDED_LOSS_MEMBERS_V1',roster))
        ||(CASE WHEN mixed THEN jsonb_build_array(
            dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_REJECT_REDUCTION_MEMBERS_V1',reductions))
            ELSE '[]'::jsonb END));$after$);
    definition:=pg_get_functiondef(target);
    IF encode(sha256(convert_to(successor,'UTF8')),'hex')<>'612b19e0fca831b8d9ac3a521d7b5a2a22a37f8a17bb4d997d17e02e025f6795'
       OR length(definition)-length(replace(definition,predecessor.prosrc,''))<>length(predecessor.prosrc) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    EXECUTE replace(definition,predecessor.prosrc,successor);
    SELECT * INTO STRICT installed FROM pg_proc WHERE oid=target;
    IF installed.prosrc IS DISTINCT FROM successor
       OR (to_jsonb(installed)-'prosrc') IS DISTINCT FROM (to_jsonb(predecessor)-'prosrc') THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
END;
$install$;
