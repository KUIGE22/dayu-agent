-- O11 只读取原 Q0 BUY 结算和 A1/A2 VETO 无效果证据。
-- 参数为已锁定的单元及槽，返回精确 Q48 终态。来源不存在或失配时抛异常。
CREATE FUNCTION dayu_shadow_execution._read_o11_buy_veto_checkpoint_v1(
    p_unit dayu_platform.quant_experiment_units,p_slot dayu_platform.quant_decision_slots
) RETURNS dayu_platform.unit_arm_continuation_checkpoints
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    checkpoint dayu_platform.unit_arm_continuation_checkpoints;
    expected dayu_platform.unit_arm_continuation_checkpoints;
    effect dayu_platform.execution_effect_bundles;
    anchor dayu_platform.shadow_projection_receipts;
    admission dayu_platform.shadow_admission_receipts;
    source record;
    risk dayu_platform.risk_verdicts;
    scope jsonb;
    document bytea;
    operation_key character(64);
    invalid constant text:='OUTCOME_O11_TERMINAL_EVIDENCE_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR p_unit.tenant_id IS NULL
       OR p_unit.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 OR current_setting('session_replication_role') IS DISTINCT FROM 'origin' THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF (p_unit.tenant_id,p_unit.experiment_id,p_unit.experiment_version,p_unit.experiment_config_sha256,
        p_unit.decision_batch_id,p_unit.decision_batch_version,p_unit.decision_batch_sha256,
        p_unit.unit_id,p_unit.unit_version,p_unit.unit_sha256,p_unit.candidate_id,p_unit.security_id)
       IS DISTINCT FROM
       (p_slot.tenant_id,p_slot.experiment_id,p_slot.experiment_version,p_slot.experiment_config_sha256,
        p_slot.decision_batch_id,p_slot.decision_batch_version,p_slot.decision_batch_sha256,
        p_slot.unit_id,p_slot.unit_version,p_slot.unit_sha256,p_slot.candidate_id,p_slot.security_id)
       OR (p_unit.eligibility_result='ELIGIBLE' AND p_slot.arm_code IN ('Q0','A1','A2')) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT c.* INTO STRICT checkpoint FROM dayu_platform.unit_arm_continuation_checkpoints c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
           c.decision_batch_id,c.decision_batch_version,c.decision_batch_sha256,
           c.unit_id,c.unit_version,c.unit_sha256,c.candidate_id,c.security_id,c.arm_id,c.arm_code,c.execution_window_id)
        =(p_slot.tenant_id,p_slot.experiment_id,p_slot.experiment_version,p_slot.experiment_config_sha256,
          p_slot.decision_batch_id,p_slot.decision_batch_version,p_slot.decision_batch_sha256,
          p_slot.unit_id,p_slot.unit_version,p_slot.unit_sha256,p_slot.candidate_id,p_slot.security_id,
          p_slot.arm_id,p_slot.arm_code,p_slot.execution_window_id);
    IF checkpoint.failure_code IS NOT NULL OR NOT isfinite(checkpoint.closed_at)
       OR checkpoint.state IS DISTINCT FROM (CASE p_slot.arm_code WHEN 'Q0' THEN 'SETTLED' ELSE 'NO_EFFECT_CLOSED' END)
       OR checkpoint.checkpoint_sha256 IS DISTINCT FROM dayu_platform._normal_settlement_q048_hash_v1_internal(checkpoint) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- 双臂无效果 Q48 不携带 last_effect。由同一原生窗口找唯一的初代 ADMISSION。
    SELECT e.* INTO STRICT effect FROM dayu_platform.execution_effect_bundles e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,
           e.decision_batch_id,e.decision_batch_version,e.decision_batch_sha256,e.arm_id,e.arm_code,
           e.portfolio_id,e.portfolio_version,e.portfolio_sha256,e.unit_id,e.unit_version,e.unit_sha256,
           e.candidate_id,e.security_id,e.execution_window_id)
        =(checkpoint.tenant_id,checkpoint.experiment_id,checkpoint.experiment_version,checkpoint.experiment_config_sha256,
          checkpoint.decision_batch_id,checkpoint.decision_batch_version,checkpoint.decision_batch_sha256,
          checkpoint.arm_id,checkpoint.arm_code,checkpoint.portfolio_id,checkpoint.portfolio_version,
          checkpoint.portfolio_sha256,checkpoint.unit_id,checkpoint.unit_version,checkpoint.unit_sha256,
          checkpoint.candidate_id,checkpoint.security_id,checkpoint.execution_window_id)
      AND CASE checkpoint.arm_code WHEN 'Q0' THEN
          (e.effect_kind,e.effect_ordinal,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256)
          =('SETTLEMENT',checkpoint.last_effect_ordinal,checkpoint.last_effect_bundle_id,
            checkpoint.last_effect_bundle_version,checkpoint.last_effect_bundle_sha256)
          AND checkpoint.last_effect_kind='SETTLEMENT'
          ELSE (e.effect_kind,e.effect_ordinal,e.effect_bundle_version)=('ADMISSION',0,1) END;
    IF (checkpoint.closed_at=effect.created_at AND effect.expected_checkpoint_count=1) IS NOT TRUE
       OR effect.child_manifest_root_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_CHILD_MANIFEST_V2',effect.child_manifest_bytes)
       OR effect.effect_bundle_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_BUNDLE_SOURCE_V1',convert_to(dayu_platform._economic_q066_hash_json_v1_internal(effect),'UTF8')) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF checkpoint.arm_code='Q0' THEN
        PERFORM dayu_shadow_execution._verify_outcome_buy_settlement_v2(checkpoint,effect);
        RETURN checkpoint;
    END IF;

    SELECT s.* INTO STRICT source FROM dayu_shadow_execution._read_peer_no_effect_source_v1(
        effect.tenant_id,effect.proposal_id,effect.proposal_version,effect.proposal_sha256) s;
    risk:=source.risk;
    scope:=dayu_shadow_execution._buy_fill_effect_identity_v1(effect)
        -ARRAY['effect_kind','effect_ordinal','execution_effect_bundle_id','effect_bundle_version'];
    expected:=jsonb_populate_record(NULL::dayu_platform.unit_arm_continuation_checkpoints,scope);
    expected.checkpoint_id:=dayu_platform._economic_uuid_v1_internal(dayu_platform.encode_pg_retained_json_value_v1(
        json_build_array('DAYU_PEER_CONTINUATION_CHECKPOINT_V1',scope),1));
    expected.checkpoint_version:=1;
    expected.supersession_version:=0;
    expected.assessment_execution_evidence_id:=source.assessment_execution_evidence_id;
    expected.evidence_version:=source.evidence_version;
    expected.evidence_sha256:=source.evidence_sha256;
    expected.created_at:=effect.created_at;
    expected.closed_at:=effect.created_at;
    expected.state:='NO_EFFECT_CLOSED';
    expected.row_version:=3;
    expected.consumption_disposition:='USABLE';
    expected.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(expected);
    document:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema','investment.peer-no-effect-candidate/v1','scope',scope,'checkpoint_id',expected.checkpoint_id,
        'source_sha256',encode(sha256(source.source_bytes),'hex')),1);
    operation_key:=dayu_platform._economic_hash_v1_internal('DAYU_PEER_NO_EFFECT_OPERATION_V1',document);
    IF checkpoint IS DISTINCT FROM expected
       OR (risk.risk_verdict_id,risk.verdict_sha256,source.execution_window_id) IS DISTINCT FROM
          (effect.risk_verdict_id,effect.verdict_sha256,effect.execution_window_id)
       OR (effect.effect_key_sha256,effect.execution_effect_bundle_id) IS DISTINCT FROM
          (operation_key,dayu_platform._economic_uuid_v1_internal(convert_to('PEER_NO_EFFECT:'||operation_key::text,'UTF8')))
       OR (effect.economic_commit_ordinal,effect.expected_child_count,effect.expected_ledger_transaction_count,
           effect.expected_ledger_posting_count) IS DISTINCT FROM (2::bigint,1,0,0)
       OR effect.cash_projection_before_root_sha256 IS DISTINCT FROM effect.cash_projection_after_root_sha256
       OR effect.lot_projection_before_root_sha256 IS DISTINCT FROM effect.lot_projection_after_root_sha256
       OR effect.child_manifest_bytes IS DISTINCT FROM dayu_shadow_execution._peer_no_effect_child_manifest_v1(effect,checkpoint,2) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT a.* INTO STRICT anchor FROM dayu_platform.shadow_projection_receipts a
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,a.arm_id,a.arm_code,
           a.portfolio_id,a.portfolio_version,a.portfolio_sha256,a.authority_commit_ordinal,
           a.authority_manifest_root_sha256,a.authority_commit_sha256,a.subject_kind,a.economic_operation_kind,
           a.economic_operation_key_sha256,a.created_at)
        =(effect.tenant_id,effect.experiment_id,effect.experiment_version,effect.experiment_config_sha256,
          effect.arm_id,effect.arm_code,effect.portfolio_id,effect.portfolio_version,effect.portfolio_sha256,
          effect.economic_commit_ordinal,effect.economic_manifest_root_sha256,effect.economic_commit_sha256,
          'ECONOMIC_COMMIT','ADMISSION',operation_key,effect.created_at);
    IF anchor.prior_commit_ordinal IS DISTINCT FROM 1::bigint
       OR anchor.economic_business_manifest_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_ECONOMIC_BUSINESS_MANIFEST_V1',document)
       OR anchor.projection_receipt_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_SHADOW_PROJECTION_RECEIPT_V1',convert_to(dayu_platform._economic_q074_hash_json_v1_internal(anchor),'UTF8'))
       OR dayu_platform._outcome_cut_q74_valid_v1(anchor) IS DISTINCT FROM true
       OR NOT EXISTS (
           SELECT 1 FROM dayu_platform.shadow_projection_receipts opening
           WHERE (opening.tenant_id,opening.experiment_id,opening.experiment_version,opening.experiment_config_sha256,
                  opening.arm_id,opening.arm_code,opening.portfolio_id,opening.portfolio_version,opening.portfolio_sha256,
                  opening.authority_commit_ordinal,opening.authority_manifest_root_sha256,opening.authority_commit_sha256)
               =(anchor.tenant_id,anchor.experiment_id,anchor.experiment_version,anchor.experiment_config_sha256,
                 anchor.arm_id,anchor.arm_code,anchor.portfolio_id,anchor.portfolio_version,anchor.portfolio_sha256,
                 anchor.prior_commit_ordinal,anchor.prior_manifest_root_sha256,anchor.prior_commit_sha256)
             AND opening.subject_kind='ECONOMIC_COMMIT' AND opening.economic_operation_kind='OPENING'
             AND dayu_platform._outcome_cut_q74_valid_v1(opening)
             AND opening.projection_receipt_sha256=dayu_platform._economic_hash_v1_internal(
                 'DAYU_SHADOW_PROJECTION_RECEIPT_V1',convert_to(dayu_platform._economic_q074_hash_json_v1_internal(opening),'UTF8'))
       ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT a.* INTO STRICT admission FROM dayu_platform.shadow_admission_receipts a
    WHERE (a.tenant_id,a.admission_id,a.execution_effect_bundle_id,a.effect_bundle_version,a.effect_bundle_sha256)
        =(effect.tenant_id,dayu_platform._economic_uuid_v1_internal(convert_to('PEER_NO_EFFECT_ADMISSION:'||operation_key::text,'UTF8')),
          effect.execution_effect_bundle_id,effect.effect_bundle_version,effect.effect_bundle_sha256);
    IF (admission.effect_key_sha256,admission.created_at,admission.current_quantity,admission.accepted_target_quantity,
        admission.accepted_delta_quantity,admission.ordered_quantity,admission.lot_size,admission.expected_reservation_member_count)
       IS DISTINCT FROM (operation_key,effect.created_at,risk.current_quantity,risk.current_quantity,0,0,risk.lot_size,0)
       OR admission.side IS NOT NULL
       OR admission.reservation_manifest_root_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_PEER_NO_EFFECT_RESERVATION_SET_V1',convert_to('[]','UTF8'))
       OR admission.admission_fingerprint IS DISTINCT FROM dayu_shadow_execution._buy_admission_receipt_hash_v1(admission)
       OR EXISTS (
           SELECT 1 FROM dayu_platform.shadow_ledger_transactions t
           WHERE (t.tenant_id,t.effect_effect_bundle_id,t.effect_effect_bundle_version,t.effect_effect_bundle_sha256)
               =(effect.tenant_id,effect.execution_effect_bundle_id,effect.effect_bundle_version,effect.effect_bundle_sha256)
       )
       OR dayu_platform._ledger_effect_plan_v2(effect.tenant_id,effect.execution_effect_bundle_id,
            effect.effect_bundle_version)::jsonb IS DISTINCT FROM '[]'::jsonb THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN checkpoint;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._read_o11_buy_veto_checkpoint_v1(
    dayu_platform.quant_experiment_units,dayu_platform.quant_decision_slots) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._read_o11_buy_veto_checkpoint_v1(
    dayu_platform.quant_experiment_units,dayu_platform.quant_decision_slots)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
