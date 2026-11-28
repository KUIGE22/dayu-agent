-- O10 原生单元推进。只覆盖冻结输入中的 INELIGIBLE→DECIDED→OUTCOME_PENDING。
CREATE FUNCTION dayu_platform._ineligible_unit_checkpoint_manifest_v1(
    p_unit dayu_platform.quant_experiment_units,p_batch dayu_platform.quant_decision_batches
) RETURNS jsonb
LANGUAGE plpgsql STABLE STRICT SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    checkpoints dayu_platform.unit_arm_continuation_checkpoints[];
    checkpoint dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    proposal_line dayu_platform.trade_proposal_lines%ROWTYPE;
    stamp timestamptz;
    manifest jsonb:='[]'::jsonb;
    invalid constant text:='UNIT_TRANSITION_SOURCE_INVALID';
BEGIN
    IF (p_unit.eligibility_result='INELIGIBLE' AND
        (p_unit.tenant_id,p_unit.experiment_id,p_unit.experiment_version,p_unit.experiment_config_sha256,
         p_unit.decision_batch_id,p_unit.decision_batch_version,p_unit.decision_batch_sha256)
        =(p_batch.tenant_id,p_batch.experiment_id,p_batch.experiment_version,p_batch.experiment_config_sha256,
          p_batch.decision_batch_id,p_batch.decision_batch_version,p_batch.decision_batch_sha256)
        AND p_batch.ineligible_finalization_state='SEALED' AND p_batch.ineligible_finalization_receipt_version=1
        AND p_batch.ineligible_finalization_row_version=1
        AND isfinite(p_batch.ineligible_finalized_at) AND p_batch.ineligible_finalized_at<=statement_timestamp()) IS NOT TRUE
        OR p_batch IS DISTINCT FROM dayu_platform._ineligible_batch_finalization_expected_v1(p_batch) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- 调用者持有 Q10/Q13/Q12 锁。Q48 保持不可变，已封存 Q41 由 O26 复核。
    SELECT array_agg(c ORDER BY array_position(ARRAY['Q0','A1','A2'],c.arm_code::text)),min(c.created_at)
    INTO checkpoints,stamp FROM dayu_platform.unit_arm_continuation_checkpoints c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
           c.decision_batch_id,c.decision_batch_version,c.decision_batch_sha256,c.unit_id,c.unit_version,c.unit_sha256)
        =(p_unit.tenant_id,p_unit.experiment_id,p_unit.experiment_version,p_unit.experiment_config_sha256,
          p_unit.decision_batch_id,p_unit.decision_batch_version,p_unit.decision_batch_sha256,
          p_unit.unit_id,p_unit.unit_version,p_unit.unit_sha256);
    IF (cardinality(checkpoints)=3 AND isfinite(stamp)
        AND stamp BETWEEN greatest(p_batch.ineligible_finalized_at,p_unit.created_at) AND statement_timestamp()
        AND ARRAY[(checkpoints[1]).arm_code::text,(checkpoints[2]).arm_code::text,(checkpoints[3]).arm_code::text]
            =ARRAY['Q0','A1','A2']) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOREACH checkpoint IN ARRAY checkpoints LOOP
        SELECT l.* INTO STRICT proposal_line FROM dayu_platform.trade_proposal_lines l
        WHERE (l.tenant_id,l.experiment_id,l.experiment_version,l.experiment_config_sha256,
               l.decision_batch_id,l.decision_batch_version,l.decision_batch_sha256,l.unit_id,l.unit_version,l.unit_sha256,
               l.arm_id,l.arm_code,l.portfolio_id,l.portfolio_version,l.portfolio_sha256,
               l.proposal_id,l.proposal_version,l.proposal_sha256,l.line_ordinal,l.line_sha256)
            =(p_unit.tenant_id,p_unit.experiment_id,p_unit.experiment_version,p_unit.experiment_config_sha256,
              p_unit.decision_batch_id,p_unit.decision_batch_version,p_unit.decision_batch_sha256,
              p_unit.unit_id,p_unit.unit_version,p_unit.unit_sha256,checkpoint.arm_id,checkpoint.arm_code,
              checkpoint.portfolio_id,checkpoint.portfolio_version,checkpoint.portfolio_sha256,
              checkpoint.proposal_id,checkpoint.proposal_version,checkpoint.proposal_sha256,
              checkpoint.proposal_line_ordinal,checkpoint.proposal_line_sha256);
        IF checkpoint IS DISTINCT FROM dayu_platform._ineligible_checkpoint_expected_v1(
            p_batch,p_unit,proposal_line,stamp) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        manifest:=manifest||jsonb_build_array(jsonb_build_array(
            checkpoint.arm_id,checkpoint.arm_code,checkpoint.portfolio_id,checkpoint.portfolio_version,
            checkpoint.portfolio_sha256,checkpoint.proposal_id,checkpoint.proposal_version,checkpoint.proposal_sha256,
            checkpoint.proposal_line_ordinal,checkpoint.proposal_line_sha256,checkpoint.checkpoint_id,
            checkpoint.checkpoint_version,checkpoint.checkpoint_sha256));
    END LOOP;
    RETURN manifest;
EXCEPTION WHEN no_data_found OR too_many_rows OR check_violation THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._ineligible_unit_transition_hash_v1(
    p_unit dayu_platform.quant_experiment_units,p_batch dayu_platform.quant_decision_batches,
    p_expected_state text,p_expected_version bigint,p_expected_manifest character(64)
) RETURNS character(64)
LANGUAGE plpgsql STABLE STRICT SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    typed_source jsonb;
    transition_kind text;
    next_state text;
BEGIN
    IF p_expected_state='INELIGIBLE' THEN
        transition_kind:='INELIGIBLE_DECISION';
        next_state:='DECIDED';
        typed_source:=jsonb_build_array('INELIGIBLE_WITH_REASON');
    ELSIF p_expected_state='DECIDED' THEN
        transition_kind:='CHECKPOINT_COMPLETION';
        next_state:='OUTCOME_PENDING';
        typed_source:=jsonb_build_array(
            p_batch.ineligible_finalization_receipt_id,p_batch.ineligible_finalization_receipt_version,
            p_batch.ineligible_finalization_receipt_sha256,p_batch.ineligible_treatment_root_sha256,
            p_batch.ineligible_proposal_line_root_sha256,
            dayu_platform._ineligible_unit_checkpoint_manifest_v1(p_unit,p_batch));
    ELSE
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='UNIT_TRANSITION_SOURCE_INVALID';
    END IF;
    -- v1 候选器的明确编码。输入冻结后延续为 FROZEN 时，两根仍保持原身份。
    RETURN dayu_platform._economic_hash_v1_internal('DAYU_O10_INELIGIBLE_UNIT_TRANSITION_V1',
        dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
            json_build_array(p_unit.tenant_id,p_unit.experiment_id,p_unit.experiment_version,
                p_unit.experiment_config_sha256,p_unit.decision_batch_id,p_unit.decision_batch_version,
                p_unit.decision_batch_sha256,p_unit.unit_id,p_unit.unit_version,p_unit.unit_sha256,
                p_unit.candidate_id,p_unit.security_id,p_unit.unit_ordinal),
            json_build_array(p_expected_state,p_expected_version,p_expected_manifest,next_state,p_expected_version+1,
                transition_kind),
            json_build_array(p_batch.unit_manifest_root_sha256,p_batch.slot_manifest_root_sha256,
                p_batch.expected_unit_count,p_batch.eligible_unit_count,p_batch.ineligible_unit_count,p_batch.expected_slot_count),
            json_build_array(p_unit.eligibility_result,p_unit.ineligible_reason,p_unit.eligibility_policy_version,
                p_unit.eligibility_policy_sha256,p_unit.eligibility_input_sha256,p_unit.eligibility_receipt_id,
                p_unit.eligibility_receipt_version,p_unit.eligibility_receipt_sha256),
            typed_source),1));
END;
$body$;

CREATE FUNCTION dayu_platform.advance_quant_experiment_unit_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash character(64),
    p_batch uuid,p_batch_version bigint,p_batch_hash character(64),p_unit uuid,p_unit_version bigint,p_unit_hash character(64),
    p_expected_state text,p_expected_version bigint,p_expected_manifest character(64)
) RETURNS dayu_platform.quant_experiment_units
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    experiment dayu_platform.quant_experiments%ROWTYPE;
    batch dayu_platform.quant_decision_batches%ROWTYPE;
    unit dayu_platform.quant_experiment_units%ROWTYPE;
    transition_kind text;
    prior_kind text;
    next_state text;
    next_manifest character(64);
    replay boolean;
    invalid constant text:='UNIT_TRANSITION_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='UNIT_TRANSITION_REQUIRES_REPEATABLE_READ';
    END IF;
    IF (p_expected_manifest~'^[0-9a-f]{64}$' AND (p_expected_state,p_expected_version) IN
        (('INELIGIBLE',1),('DECIDED',2))) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF p_expected_state='INELIGIBLE' THEN
        prior_kind:='ELIGIBILITY_RESOLUTION';
        transition_kind:='INELIGIBLE_DECISION';
        next_state:='DECIDED';
    ELSE
        prior_kind:='INELIGIBLE_DECISION';
        transition_kind:='CHECKPOINT_COMPLETION';
        next_state:='OUTCOME_PENDING';
    END IF;
    SELECT e.* INTO STRICT experiment FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash) FOR UPDATE;
    SELECT b.* INTO STRICT batch FROM dayu_platform.quant_decision_batches b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash) FOR UPDATE;
    SELECT u.* INTO STRICT unit FROM dayu_platform.quant_experiment_units u
    WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
           u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256,u.unit_id,u.unit_version,u.unit_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash,
          p_unit,p_unit_version,p_unit_hash) FOR UPDATE;
    IF (experiment.state IN ('ADMITTED','RUNNING','FROZEN')
        AND (batch.input_state,batch.input_row_version) IN (('INPUT_COMPLETE',1),('FROZEN',2))
        AND batch.unit_manifest_root_sha256 IS NOT NULL AND batch.slot_manifest_root_sha256 IS NOT NULL
        AND batch.ineligible_unit_count>0 AND unit.eligibility_result='INELIGIBLE'
        AND (unit.horizon_id,unit.policy_snapshot_id,unit.policy_snapshot_version,unit.policy_snapshot_sha256)
            =(experiment.horizon_id,experiment.policy_snapshot_id,experiment.policy_snapshot_version,experiment.policy_snapshot_sha256))
        IS NOT TRUE OR EXISTS (
            SELECT 1 FROM dayu_platform.quant_decision_slots s
            WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
                   s.decision_batch_id,s.decision_batch_version,s.decision_batch_sha256,s.unit_id,s.unit_version,s.unit_sha256)
                =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash,
                  p_unit,p_unit_version,p_unit_hash)
        ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    replay:=(unit.unit_state,unit.row_version,unit.last_transition_source_kind)
        =(next_state,p_expected_version+1,transition_kind);
    IF replay IS NOT TRUE AND (unit.unit_state,unit.row_version,unit.last_transition_source_kind,
        unit.transition_source_manifest_sha256) IS DISTINCT FROM
        (p_expected_state,p_expected_version,prior_kind,p_expected_manifest) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF p_expected_state='DECIDED' THEN
        PERFORM c.checkpoint_id FROM dayu_platform.unit_arm_continuation_checkpoints c
        WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
               c.decision_batch_id,c.decision_batch_version,c.decision_batch_sha256,c.unit_id,c.unit_version,c.unit_sha256)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash,
              p_unit,p_unit_version,p_unit_hash)
        ORDER BY c.tenant_id,c.checkpoint_id,c.checkpoint_version FOR SHARE;
    END IF;
    next_manifest:=dayu_platform._ineligible_unit_transition_hash_v1(
        unit,batch,p_expected_state,p_expected_version,p_expected_manifest);
    IF replay THEN
        IF unit.transition_source_manifest_sha256 IS DISTINCT FROM next_manifest THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        RETURN unit;
    END IF;
    UPDATE dayu_platform.quant_experiment_units u
    SET unit_state=next_state,row_version=p_expected_version+1,last_transition_source_kind=transition_kind,
        transition_source_manifest_sha256=next_manifest
    WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
           u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256,u.unit_id,u.unit_version,u.unit_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash,
          p_unit,p_unit_version,p_unit_hash)
      AND (u.unit_state,u.row_version,u.last_transition_source_kind,u.transition_source_manifest_sha256)
        =(p_expected_state,p_expected_version,prior_kind,p_expected_manifest)
    RETURNING u.* INTO STRICT unit;
    RETURN unit;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN serialization_failure OR lock_not_available THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='UNIT_TRANSITION_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform._ineligible_unit_checkpoint_manifest_v1(
    dayu_platform.quant_experiment_units,dayu_platform.quant_decision_batches) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._ineligible_unit_transition_hash_v1(
    dayu_platform.quant_experiment_units,dayu_platform.quant_decision_batches,text,bigint,character)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.advance_quant_experiment_unit_v1(
    uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,text,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._ineligible_unit_checkpoint_manifest_v1(
    dayu_platform.quant_experiment_units,dayu_platform.quant_decision_batches),
    dayu_platform._ineligible_unit_transition_hash_v1(
        dayu_platform.quant_experiment_units,dayu_platform.quant_decision_batches,text,bigint,character),
    dayu_platform.advance_quant_experiment_unit_v1(
        uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,text,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.advance_quant_experiment_unit_v1(
    uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,text,bigint,character)
    TO dayu_platform_system_executor;
GRANT UPDATE (unit_state,row_version,last_transition_source_kind,transition_source_manifest_sha256)
    ON dayu_platform.quant_experiment_units TO dayu_platform_function_owner;
-- PostgreSQL 的行锁需要一个 UPDATE 列权限；同值写入也被固定主键触发器拒绝。
GRANT UPDATE (checkpoint_id) ON dayu_platform.unit_arm_continuation_checkpoints TO dayu_platform_function_owner;
CREATE TRIGGER ineligible_unit_checkpoint_identity_v1 BEFORE UPDATE OF checkpoint_id ON dayu_platform.unit_arm_continuation_checkpoints
FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.unit_arm_continuation_checkpoints ENABLE ALWAYS TRIGGER ineligible_unit_checkpoint_identity_v1;
