-- O49 第二阶段。只在同一完整 Q13 封存回执与 Q41 下写入三臂 Q48。
-- 冻结设计给出符号命名空间；候选用该符号的 URL-namespaced UUIDv5 固定其数值。
CREATE SCHEMA dayu_ineligible_identity;
REVOKE ALL ON SCHEMA dayu_ineligible_identity FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
CREATE EXTENSION "uuid-ossp" WITH SCHEMA dayu_ineligible_identity;
GRANT USAGE ON SCHEMA dayu_ineligible_identity TO dayu_platform_function_owner;

CREATE FUNCTION dayu_platform._ineligible_checkpoint_expected_v1(
    p_batch dayu_platform.quant_decision_batches,p_unit dayu_platform.quant_experiment_units,
    p_line dayu_platform.trade_proposal_lines,p_stamp timestamptz
) RETURNS dayu_platform.unit_arm_continuation_checkpoints
LANGUAGE plpgsql IMMUTABLE STRICT SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET TimeZone='UTC'
AS $body$
DECLARE
    expected dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    name_wire text;
BEGIN
    expected:=jsonb_populate_record(NULL::dayu_platform.unit_arm_continuation_checkpoints,
        to_jsonb(p_line)||jsonb_build_object(
            'proposal_line_ordinal',p_line.line_ordinal,'proposal_line_sha256',p_line.line_sha256,
            'eligibility_result',p_unit.eligibility_result,'ineligible_reason',p_unit.ineligible_reason,
            'eligibility_policy_version',p_unit.eligibility_policy_version,
            'eligibility_policy_sha256',p_unit.eligibility_policy_sha256,'eligibility_input_sha256',p_unit.eligibility_input_sha256,
            'eligibility_receipt_id',p_unit.eligibility_receipt_id,'eligibility_receipt_version',p_unit.eligibility_receipt_version,
            'eligibility_receipt_sha256',p_unit.eligibility_receipt_sha256,
            'ineligible_finalization_receipt_id',p_batch.ineligible_finalization_receipt_id,
            'ineligible_finalization_receipt_version',p_batch.ineligible_finalization_receipt_version,
            'ineligible_finalization_receipt_sha256',p_batch.ineligible_finalization_receipt_sha256,
            'ineligible_treatment_root_sha256',p_batch.ineligible_treatment_root_sha256,
            'ineligible_proposal_line_root_sha256',p_batch.ineligible_proposal_line_root_sha256,
            'state','INELIGIBLE_NO_EFFECT_CLOSED','checkpoint_version',1,'supersession_version',0,
            'row_version',0,'created_at',p_stamp,'closed_at',p_stamp));
    name_wire:=convert_from(dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
        expected.tenant_id,expected.experiment_id,expected.experiment_version,expected.experiment_config_sha256,
        expected.decision_batch_id,expected.decision_batch_version,expected.decision_batch_sha256,
        expected.unit_id,expected.unit_version,expected.unit_sha256,expected.candidate_id,expected.security_id,
        expected.arm_id,expected.arm_code,expected.portfolio_id,expected.portfolio_version,expected.portfolio_sha256,
        expected.ineligible_finalization_receipt_id,expected.ineligible_finalization_receipt_version,
        expected.ineligible_finalization_receipt_sha256,expected.ineligible_treatment_root_sha256,
        expected.ineligible_proposal_line_root_sha256),1),'UTF8');
    expected.checkpoint_id:=dayu_ineligible_identity.uuid_generate_v5('c8691739-fa87-5347-a6e6-dc4d1abf5050',name_wire);
    -- 原 Q48 的 NOT NULL 窗口字段使用独立命名空间；没有 Q14 记录或执行权限。
    expected.execution_window_id:=dayu_ineligible_identity.uuid_generate_v5('27702004-dd50-5de6-8ebc-5931e83c5efb',name_wire);
    expected.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(expected);
    RETURN expected;
END;
$body$;

CREATE FUNCTION dayu_platform.close_ineligible_no_effect_checkpoint_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash character(64),
    p_batch uuid,p_batch_version bigint,p_batch_hash character(64),p_unit uuid,p_unit_version bigint,p_unit_hash character(64)
) RETURNS SETOF dayu_platform.unit_arm_continuation_checkpoints
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    experiment dayu_platform.quant_experiments%ROWTYPE;
    batch dayu_platform.quant_decision_batches%ROWTYPE;
    unit dayu_platform.quant_experiment_units%ROWTYPE;
    line dayu_platform.trade_proposal_lines%ROWTYPE;
    expected dayu_platform.unit_arm_continuation_checkpoints[];
    kept dayu_platform.unit_arm_continuation_checkpoints[];
    stamp timestamptz;
    arm text;
    derived dayu_platform.unit_arm_continuation_checkpoints[]:=ARRAY[]::dayu_platform.unit_arm_continuation_checkpoints[];
    invalid constant text:='INELIGIBLE_BATCH_FINALIZATION_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='INELIGIBLE_CHECKPOINT_REQUIRES_REPEATABLE_READ';
    END IF;
    -- O26 的实验→批次顺序先于 Q12，再由锁内回执重算锁定子来源范围。
    SELECT e.* INTO STRICT experiment FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash) FOR UPDATE;
    SELECT b.* INTO STRICT batch FROM dayu_platform.quant_decision_batches b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash) FOR UPDATE;
    IF (batch.input_state IN ('INPUT_COMPLETE','FROZEN') AND batch.ineligible_finalization_state='SEALED'
        AND batch.ineligible_finalization_row_version=1 AND batch.ineligible_finalization_receipt_version=1
        AND batch.ineligible_finalization_receipt_id IS NOT NULL AND batch.ineligible_finalized_at IS NOT NULL
        AND isfinite(batch.ineligible_finalized_at) AND batch.ineligible_finalized_at<=clock_timestamp()) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT u.* INTO STRICT unit FROM dayu_platform.quant_experiment_units u
    WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
           u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256,u.unit_id,u.unit_version,u.unit_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash,
          p_unit,p_unit_version,p_unit_hash) FOR UPDATE;
    IF (experiment.state IN ('ADMITTED','RUNNING','FROZEN','EVALUATED') AND unit.eligibility_result='INELIGIBLE'
        AND unit.unit_state IN ('INELIGIBLE','DECIDED','OUTCOME_PENDING','EVALUATED')
        AND (unit.horizon_id,unit.policy_snapshot_id,unit.policy_snapshot_version,unit.policy_snapshot_sha256)
            =(experiment.horizon_id,experiment.policy_snapshot_id,experiment.policy_snapshot_version,experiment.policy_snapshot_sha256))
        IS NOT TRUE OR batch IS DISTINCT FROM dayu_platform._ineligible_batch_finalization_expected_v1(batch) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF EXISTS (
        SELECT 1 FROM dayu_platform.quant_decision_slots s
        WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
               s.decision_batch_id,s.decision_batch_version,s.decision_batch_sha256,s.unit_id,s.unit_version,s.unit_sha256)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash,
              p_unit,p_unit_version,p_unit_hash)
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='INELIGIBLE_CONTINUATION_PROVIDER_PATH_INVALID';
    END IF;
    SELECT array_agg(c ORDER BY array_position(ARRAY['Q0','A1','A2'],c.arm_code::text)),min(c.created_at)
    INTO kept,stamp FROM dayu_platform.unit_arm_continuation_checkpoints c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
           c.decision_batch_id,c.decision_batch_version,c.decision_batch_sha256,c.unit_id,c.unit_version,c.unit_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash,
          p_unit,p_unit_version,p_unit_hash);
    IF kept IS NULL THEN
        IF unit.unit_state NOT IN ('INELIGIBLE','DECIDED') THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        stamp:=clock_timestamp();
    END IF;
    IF NOT isfinite(stamp) OR stamp<greatest(batch.ineligible_finalized_at,unit.created_at)
       OR (kept IS NOT NULL AND cardinality(kept)<>3) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOREACH arm IN ARRAY ARRAY['Q0','A1','A2'] LOOP
        SELECT l.* INTO STRICT line FROM dayu_platform.trade_proposal_lines l
        JOIN dayu_platform.trade_proposals p USING (
            tenant_id,experiment_id,experiment_version,experiment_config_sha256,
            decision_batch_id,decision_batch_version,decision_batch_sha256,arm_id,arm_code,
            portfolio_id,portfolio_version,portfolio_sha256,proposal_id,proposal_version,proposal_sha256
        )
        WHERE (l.tenant_id,l.experiment_id,l.experiment_version,l.experiment_config_sha256,
               l.decision_batch_id,l.decision_batch_version,l.decision_batch_sha256,
               l.unit_id,l.unit_version,l.unit_sha256,l.candidate_id,l.security_id,l.arm_code)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash,
              p_unit,p_unit_version,p_unit_hash,unit.candidate_id,unit.security_id,arm)
          AND p.state='SEALED' AND p.sealed_at<=batch.ineligible_finalized_at
          AND l.line_disposition='INELIGIBLE' AND l.treatment_reason='INELIGIBLE'
          AND l.closed_reason='UNIT_INELIGIBLE' AND l.current_quantity=l.proposed_target_quantity;
        derived:=array_append(derived,dayu_platform._ineligible_checkpoint_expected_v1(batch,unit,line,stamp));
    END LOOP;
    expected:=derived;
    IF kept IS NULL THEN
        WITH written AS (
            INSERT INTO dayu_platform.unit_arm_continuation_checkpoints SELECT d.* FROM unnest(derived) d RETURNING *
        )
        SELECT array_agg(w ORDER BY array_position(ARRAY['Q0','A1','A2'],w.arm_code::text)) INTO kept FROM written w;
    END IF;
    IF kept IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    RETURN QUERY SELECT d.* FROM unnest(expected) d;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN serialization_failure OR lock_not_available OR unique_violation THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='INELIGIBLE_CHECKPOINT_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform._ineligible_checkpoint_expected_v1(
    dayu_platform.quant_decision_batches,dayu_platform.quant_experiment_units,dayu_platform.trade_proposal_lines,timestamptz)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.close_ineligible_no_effect_checkpoint_v1(
    uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._ineligible_checkpoint_expected_v1(
    dayu_platform.quant_decision_batches,dayu_platform.quant_experiment_units,dayu_platform.trade_proposal_lines,timestamptz),
    dayu_platform.close_ineligible_no_effect_checkpoint_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.close_ineligible_no_effect_checkpoint_v1(
    uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character) TO dayu_platform_system_executor;
GRANT SELECT,INSERT ON dayu_platform.unit_arm_continuation_checkpoints TO dayu_platform_function_owner;

CREATE TRIGGER ineligible_checkpoint_no_change_v1 BEFORE UPDATE OR DELETE ON dayu_platform.unit_arm_continuation_checkpoints
FOR EACH ROW WHEN (OLD.state='INELIGIBLE_NO_EFFECT_CLOSED')
EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER ineligible_checkpoint_no_truncate_v1 BEFORE TRUNCATE ON dayu_platform.unit_arm_continuation_checkpoints
FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.unit_arm_continuation_checkpoints ENABLE ALWAYS TRIGGER ineligible_checkpoint_no_change_v1;
ALTER TABLE dayu_platform.unit_arm_continuation_checkpoints ENABLE ALWAYS TRIGGER ineligible_checkpoint_no_truncate_v1;
