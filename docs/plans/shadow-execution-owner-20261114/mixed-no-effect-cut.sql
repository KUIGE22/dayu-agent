-- 在 Q76 和 Q72 重用同一取消来源及 Q85 验证。这条路径只读取原生证据。
CREATE FUNCTION dayu_platform._assert_mixed_cancelled_cut_checkpoint_v1(
    cut dayu_platform.common_outcome_ledger_cuts,cp dayu_platform.unit_arm_continuation_checkpoints
) RETURNS void LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    cancelled_parent record;
    cut_bound_at timestamptz;
    invalid constant text:='SHADOW_NO_EFFECT_OBSERVATION_INVALID';
BEGIN
    SELECT least(common.as_of_at,common.cutoff_at,cut.cut_observed_at) INTO STRICT cut_bound_at
    FROM dayu_platform.common_outcome_snapshots common
    WHERE (common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256,
           common.outcome_snapshot_id,common.outcome_snapshot_version,common.outcome_snapshot_sha256,common.cut_sealed_at)
        = (cut.tenant_id,cut.experiment_id,cut.experiment_version,cut.experiment_config_sha256,
           cut.outcome_snapshot_id,cut.outcome_snapshot_version,cut.outcome_snapshot_sha256,cut.cut_observed_at)
      AND common.snapshot_state IN ('CUT_SEALED','SEALED') AND common.cost_set_state='SEALED';
    IF ((cut.tenant_id,cut.experiment_id,cut.experiment_version,cut.experiment_config_sha256,
         cut.arm_id,cut.arm_code,cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256)
        = (cp.tenant_id,cp.experiment_id,cp.experiment_version,cp.experiment_config_sha256,
           cp.arm_id,cp.arm_code,cp.portfolio_id,cp.portfolio_version,cp.portfolio_sha256)
        AND cp.arm_code IN ('A1','A2') AND cp.consumption_disposition='AUDIT_ONLY_CANCELLED'
        AND cut.ledger_cut_sha256=dayu_platform._outcome_cut_hash_v1(
            'DAYU_OUTCOME_ARM_LEDGER_CUT_V1',to_jsonb(cut)-'ledger_cut_sha256')) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- 取消槽没有 ADMISSION。读取 C13 的完整冻结父键并重验 Q41/Q65、Q48 与效果缺失。
    SELECT b AS batch,s AS slot INTO STRICT cancelled_parent
    FROM dayu_platform.quant_decision_batches b
    JOIN dayu_o11_stage.mixed_batch_v1 sealed
        USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
               decision_batch_id,decision_batch_version,decision_batch_sha256)
    JOIN dayu_platform.quant_decision_slots s
        USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
               decision_batch_id,decision_batch_version,decision_batch_sha256)
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256,
           s.unit_id,s.unit_version,s.unit_sha256,s.candidate_id,s.security_id,s.arm_id,s.arm_code,s.execution_window_id)
        = (cp.tenant_id,cp.experiment_id,cp.experiment_version,cp.experiment_config_sha256,
           cp.decision_batch_id,cp.decision_batch_version,cp.decision_batch_sha256,
           cp.unit_id,cp.unit_version,cp.unit_sha256,cp.candidate_id,cp.security_id,cp.arm_id,cp.arm_code,cp.execution_window_id)
      AND (b.input_state,b.input_row_version,b.execution_state,b.execution_row_version)
        = ('FROZEN',2,'ALL_SLOTS_TERMINAL',1)
      AND (b.slot_manifest_root_sha256,b.unit_manifest_root_sha256,b.sealed_at,b.execution_closed_at)
        = (sealed.slot_root_sha256,sealed.unit_root_sha256,sealed.recorded_at,sealed.recorded_at)
      AND cp=ANY(sealed.checkpoints)
      AND isfinite(sealed.recorded_at) AND cp.closed_at<=sealed.recorded_at
      AND sealed.recorded_at<=cut_bound_at;
    PERFORM dayu_platform._assert_mixed_cancelled_checkpoint_v1(cancelled_parent.batch,cancelled_parent.slot,cp);
    IF cut IS DISTINCT FROM dayu_platform._outcome_cut_ledger_v1(cut) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._assert_mixed_cancelled_cut_checkpoint_v1(
    dayu_platform.common_outcome_ledger_cuts,dayu_platform.unit_arm_continuation_checkpoints)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._assert_mixed_cancelled_cut_checkpoint_v1(
    dayu_platform.common_outcome_ledger_cuts,dayu_platform.unit_arm_continuation_checkpoints)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

-- 将原零增量 Q76 接到同一 Q85 的历史前缀或冻结取消槽；复用原回执编码、首写门及权限。
DO $install$
DECLARE
    observe constant regprocedure:=
        'dayu_shadow_execution._observe_no_effect_checkpoint_at_cut_v1(uuid,uuid,bigint,character,character,uuid,bigint)'::regprocedure;
    target regprocedure;
    predecessor pg_proc;
    installed pg_proc;
    successor text;
    definition text;
    invalid constant text:='MIXED_NO_EFFECT_CUT_INSTALL_CONFLICT';
BEGIN
    IF current_user<>session_user OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=session_user AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;

    FOR target IN SELECT candidate FROM unnest(ARRAY[
        observe,
        'dayu_platform.stage_held_common_outcome_v2(uuid,uuid,bigint,character,uuid,bigint,character)'::regprocedure
    ]) candidate LOOP
        SELECT * INTO STRICT predecessor FROM pg_proc WHERE oid=target;
        IF predecessor.proowner<>'dayu_platform_function_owner'::regrole OR NOT predecessor.prosecdef
           OR encode(sha256(convert_to(predecessor.prosrc,'UTF8')),'hex') IS DISTINCT FROM
              (CASE WHEN target=observe THEN '45fe61e4270a7c5ca49b283cf8604b2c4d69620262e753c16c98dcd1f6343934'
                    ELSE '9342fa1f5d864b10562ee4ca5c2b1be19602cec87791fbab9bd1882c23a5e159' END) THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
        END IF;
        successor:=predecessor.prosrc;
        IF target=observe THEN
            successor:=replace(successor,$before$    FOR UPDATE;

    SELECT x.* INTO STRICT effect$before$,$after$    FOR UPDATE NOWAIT;

    SELECT x.* INTO STRICT effect$after$);
            successor:=replace(successor,$before$      AND (x.economic_commit_ordinal, x.economic_manifest_root_sha256, x.economic_commit_sha256)
        = (cut.economic_commit_ordinal, cut.economic_manifest_root_sha256, cut.economic_commit_sha256)$before$,$after$      AND x.economic_commit_ordinal BETWEEN 1 AND cut.economic_commit_ordinal$after$);
            successor:=replace(successor,$before$    IF (effect.created_at <= cut.cut_observed_at AND admission.created_at=effect.created_at$before$,$after$    -- 较早的 ADMISSION 必须属于同一 Q85 的完整、原生经济前缀。
    IF effect.economic_commit_ordinal < cut.economic_commit_ordinal THEN
        PERFORM dayu_platform._outcome_cut_ledger_v1(cut);
    ELSIF (effect.economic_manifest_root_sha256,effect.economic_commit_sha256)
        IS DISTINCT FROM (cut.economic_manifest_root_sha256,cut.economic_commit_sha256) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=failure;
    END IF;
    IF (isfinite(effect.created_at) AND effect.created_at<=least(common.as_of_at,common.cutoff_at,cut.cut_observed_at)
        AND admission.created_at=effect.created_at$after$);
            successor:=replace(successor,$before$               = (cut.tenant_id,cut.experiment_id,cut.experiment_version,cut.experiment_config_sha256,
                  cut.arm_id,cut.arm_code,cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256,
                  cut.economic_commit_ordinal,cut.economic_manifest_root_sha256,cut.economic_commit_sha256)$before$,$after$               = (effect.tenant_id,effect.experiment_id,effect.experiment_version,effect.experiment_config_sha256,
                  effect.arm_id,effect.arm_code,effect.portfolio_id,effect.portfolio_version,effect.portfolio_sha256,
                  effect.economic_commit_ordinal,effect.economic_manifest_root_sha256,effect.economic_commit_sha256)$after$);
            successor:=replace(successor,$before$    SELECT x.* INTO STRICT effect FROM dayu_platform.execution_effect_bundles AS x$before$,$after$    IF cp.consumption_disposition='AUDIT_ONLY_CANCELLED' THEN
        PERFORM dayu_platform._assert_mixed_cancelled_cut_checkpoint_v1(cut,cp);
    ELSE
    SELECT x.* INTO STRICT effect FROM dayu_platform.execution_effect_bundles AS x$after$);
            successor:=replace(successor,$before$    receipt_id := dayu_platform._economic_uuid_v1_internal($before$,$after$    END IF;

    receipt_id := dayu_platform._economic_uuid_v1_internal($after$);
            successor:=replace(successor,$before$       OR cp.state IS DISTINCT FROM 'NO_EFFECT_CLOSED' OR cp.failure_code IS NOT NULL OR cp.closed_at IS DISTINCT FROM effect.created_at$before$,$after$       OR cp.state IS DISTINCT FROM 'NO_EFFECT_CLOSED' OR cp.failure_code IS NOT NULL
       OR cp.closed_at IS DISTINCT FROM (CASE WHEN cp.consumption_disposition='AUDIT_ONLY_CANCELLED'
                                              THEN cp.created_at ELSE effect.created_at END)$after$);
            IF encode(sha256(convert_to(successor,'UTF8')),'hex')<>'66e7b866486622c3563de493b0a9d7f6413b4db8e3ae284055066cae3f0750c2' THEN
                RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
            END IF;
        ELSE
            successor:=replace(successor,$before$                WHERE x.state='SETTLED' AND u.eligibility_result='ELIGIBLE'$before$,$after$                WHERE u.eligibility_result='ELIGIBLE'
                  AND (x.state='SETTLED' OR (x.arm_code IN ('A1','A2') AND x.state='NO_EFFECT_CLOSED'))$after$);
            successor:=replace(successor,$before$        PERFORM dayu_platform._persist_held_settled_observation_v2(boundary,cut,checkpoint,first_capture);$before$,$after$        IF checkpoint.state='NO_EFFECT_CLOSED' THEN
            PERFORM dayu_shadow_execution._observe_no_effect_checkpoint_at_cut_v1(
                p_tenant,p_snapshot,p_snapshot_version,p_snapshot_hash,cut.ledger_cut_sha256,
                checkpoint.checkpoint_id,checkpoint.checkpoint_version);
        ELSE
            PERFORM dayu_platform._persist_held_settled_observation_v2(boundary,cut,checkpoint,first_capture);
        END IF;$after$);
            successor:=replace(successor,$before$    RETURN;
EXCEPTION WHEN no_data_found OR too_many_rows THEN$before$,$after$    RETURN;
EXCEPTION WHEN lock_not_available THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='OUTCOME_SETTLED_STAGE_CHECKPOINT_LOCKED';
WHEN no_data_found OR too_many_rows THEN$after$);
            IF encode(sha256(convert_to(successor,'UTF8')),'hex')<>'083f2b518060201edb025b7080ec546af5e61f1901ba4ff82b0b20617304d108' THEN
                RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
            END IF;
        END IF;
        definition:=pg_get_functiondef(target);
        IF length(definition)-length(replace(definition,predecessor.prosrc,''))<>length(predecessor.prosrc) THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
        END IF;
        EXECUTE replace(definition,predecessor.prosrc,successor);
        SELECT * INTO STRICT installed FROM pg_proc WHERE oid=target;
        IF installed.prosrc IS DISTINCT FROM successor
           OR (to_jsonb(installed)-'prosrc') IS DISTINCT FROM (to_jsonb(predecessor)-'prosrc') THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
        END IF;
    END LOOP;
END;
$install$;
