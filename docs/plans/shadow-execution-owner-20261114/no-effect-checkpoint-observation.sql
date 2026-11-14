-- O42 A1/A2 首笔零增量。首写只允许 CUT_SEALED 的同一事务；重放按不可变父链恢复。
-- 安装顺序：原 O44、BUY Q43/Q66 codec、O28 peer C48、O33 cut、O42 settled。
CREATE FUNCTION dayu_shadow_execution._observe_no_effect_checkpoint_at_cut_v1(
    p_tenant uuid, p_snapshot uuid, p_snapshot_version bigint, p_snapshot_sha256 character(64),
    p_cut_sha256 character(64), p_checkpoint uuid, p_checkpoint_version bigint
) RETURNS dayu_platform.unit_arm_checkpoint_observation_receipts
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, dayu_shadow_execution, dayu_platform
SET row_security = on
SET TimeZone = 'UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    cut dayu_platform.common_outcome_ledger_cuts%ROWTYPE;
    cp dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    effect dayu_platform.execution_effect_bundles%ROWTYPE;
    admission dayu_platform.shadow_admission_receipts%ROWTYPE;
    expected dayu_platform.unit_arm_checkpoint_observation_receipts%ROWTYPE;
    existing dayu_platform.unit_arm_checkpoint_observation_receipts%ROWTYPE;
    receipt_id uuid;
    failure constant text := 'SHADOW_NO_EFFECT_OBSERVATION_INVALID';
BEGIN
    IF p_tenant IS NULL OR p_tenant IS DISTINCT FROM NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::uuid
       OR pg_catalog.pg_my_temp_schema() <> 0 THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;

    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots AS s
    WHERE (s.tenant_id, s.outcome_snapshot_id, s.outcome_snapshot_version, s.outcome_snapshot_sha256)
        = (p_tenant, p_snapshot, p_snapshot_version, p_snapshot_sha256)
      AND s.snapshot_state IN ('CUT_SEALED', 'SEALED') AND s.cost_set_state='SEALED'
    FOR UPDATE;
    SELECT c.* INTO STRICT cut FROM dayu_platform.common_outcome_ledger_cuts AS c
    WHERE (c.tenant_id, c.experiment_id, c.experiment_version, c.experiment_config_sha256,
           c.outcome_snapshot_id, c.outcome_snapshot_version, c.outcome_snapshot_sha256, c.horizon_id,
           c.cost_cutoff_at, c.cost_set_id, c.cost_set_version, c.cost_set_sha256, c.evaluation_version)
        = (common.tenant_id, common.experiment_id, common.experiment_version, common.experiment_config_sha256,
           common.outcome_snapshot_id, common.outcome_snapshot_version, common.outcome_snapshot_sha256, common.horizon_id,
           common.cost_cutoff_at, common.cost_set_id, common.cost_set_version, common.cost_set_sha256, common.evaluation_version)
      AND c.ledger_cut_sha256=p_cut_sha256 AND c.cut_observed_at=common.cut_sealed_at
      AND c.arm_code IN ('A1','A2')
      AND c.ledger_cut_sha256=dayu_platform._outcome_cut_hash_v1(
          'DAYU_OUTCOME_ARM_LEDGER_CUT_V1',to_jsonb(c)-'ledger_cut_sha256');
    SELECT x.* INTO STRICT cp FROM dayu_platform.unit_arm_continuation_checkpoints AS x
    WHERE (x.tenant_id, x.experiment_id, x.experiment_version, x.experiment_config_sha256,
           x.arm_id, x.arm_code, x.portfolio_id, x.portfolio_version, x.portfolio_sha256)
        = (cut.tenant_id, cut.experiment_id, cut.experiment_version, cut.experiment_config_sha256,
           cut.arm_id, cut.arm_code, cut.portfolio_id, cut.portfolio_version, cut.portfolio_sha256)
      AND (x.checkpoint_id, x.checkpoint_version)=(p_checkpoint, p_checkpoint_version)
      AND EXISTS (
          SELECT 1 FROM dayu_platform.quant_experiment_units AS u
          WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
                 u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256,
                 u.unit_id,u.unit_version,u.unit_sha256,u.candidate_id,u.security_id,u.horizon_id)
              = (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
                 x.decision_batch_id,x.decision_batch_version,x.decision_batch_sha256,
                 x.unit_id,x.unit_version,x.unit_sha256,x.candidate_id,x.security_id,common.horizon_id)
      )
    FOR UPDATE;

    SELECT x.* INTO STRICT effect FROM dayu_platform.execution_effect_bundles AS x
    WHERE (x.tenant_id, x.experiment_id, x.experiment_version, x.experiment_config_sha256, x.arm_id, x.arm_code,
           x.portfolio_id, x.portfolio_version, x.portfolio_sha256, x.decision_batch_id, x.decision_batch_version,
           x.decision_batch_sha256, x.unit_id, x.unit_version, x.unit_sha256, x.candidate_id, x.security_id, x.execution_window_id)
        = (cp.tenant_id, cp.experiment_id, cp.experiment_version, cp.experiment_config_sha256, cp.arm_id, cp.arm_code,
           cp.portfolio_id, cp.portfolio_version, cp.portfolio_sha256, cp.decision_batch_id, cp.decision_batch_version,
           cp.decision_batch_sha256, cp.unit_id, cp.unit_version, cp.unit_sha256, cp.candidate_id, cp.security_id, cp.execution_window_id)
      AND (x.economic_commit_ordinal, x.economic_manifest_root_sha256, x.economic_commit_sha256)
        = (cut.economic_commit_ordinal, cut.economic_manifest_root_sha256, cut.economic_commit_sha256)
      AND x.effect_kind='ADMISSION' AND x.effect_ordinal=0 AND x.effect_bundle_version=1;
    SELECT a.* INTO STRICT admission FROM dayu_platform.shadow_admission_receipts AS a
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,
           a.arm_id,a.arm_code,a.portfolio_id,a.portfolio_version,a.portfolio_sha256,
           a.decision_batch_id,a.decision_batch_version,a.decision_batch_sha256,
           a.unit_id,a.unit_version,a.unit_sha256,a.candidate_id,a.security_id,a.execution_window_id,
           a.effect_kind,a.effect_ordinal,a.execution_effect_bundle_id,a.effect_bundle_version,
           a.effect_bundle_sha256,a.effect_key_sha256,a.proposal_id,a.proposal_version,a.proposal_sha256,
           a.risk_verdict_id,a.verdict_sha256)
        = (effect.tenant_id,effect.experiment_id,effect.experiment_version,effect.experiment_config_sha256,
           effect.arm_id,effect.arm_code,effect.portfolio_id,effect.portfolio_version,effect.portfolio_sha256,
           effect.decision_batch_id,effect.decision_batch_version,effect.decision_batch_sha256,
           effect.unit_id,effect.unit_version,effect.unit_sha256,effect.candidate_id,effect.security_id,effect.execution_window_id,
           effect.effect_kind,effect.effect_ordinal,effect.execution_effect_bundle_id,effect.effect_bundle_version,
           effect.effect_bundle_sha256,effect.effect_key_sha256,effect.proposal_id,effect.proposal_version,effect.proposal_sha256,
           effect.risk_verdict_id,effect.verdict_sha256);
    IF (effect.created_at <= cut.cut_observed_at AND admission.created_at=effect.created_at
        AND effect.expected_child_count=1 AND effect.expected_checkpoint_count=1
        AND ROW(effect.expected_order_event_count,effect.expected_fill_count,effect.expected_fee_accrual_count,
                effect.expected_admission_reservation_membership_count,effect.expected_reservation_delta_count,
                effect.expected_ledger_transaction_count,effect.expected_ledger_posting_count,
                effect.expected_settlement_obligation_count,effect.expected_reversal_manifest_count,
                effect.expected_cash_created_count,effect.expected_cash_updated_count,
                effect.expected_lot_created_count,effect.expected_lot_updated_count)
          = ROW(0,0,0,0,0,0,0,0,0,0,0,0,0)
        AND effect.cash_projection_before_root_sha256=effect.cash_projection_after_root_sha256
        AND effect.lot_projection_before_root_sha256=effect.lot_projection_after_root_sha256
        AND admission.current_quantity=admission.accepted_target_quantity
        AND admission.accepted_delta_quantity=0 AND admission.ordered_quantity=0 AND admission.side IS NULL
        AND admission.expected_reservation_member_count=0
        AND admission.admission_fingerprint=dayu_shadow_execution._buy_admission_receipt_hash_v1(admission)
        AND effect.child_manifest_bytes=dayu_shadow_execution._peer_no_effect_child_manifest_v1(effect,cp,2)
        AND effect.child_manifest_root_sha256=dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_CHILD_MANIFEST_V2',effect.child_manifest_bytes)
        AND effect.effect_bundle_sha256=dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_BUNDLE_SOURCE_V1',convert_to(dayu_platform._economic_q066_hash_json_v1_internal(effect),'UTF8'))
        AND EXISTS (
           SELECT 1 FROM dayu_platform.shadow_projection_receipts AS a
           WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,
                  a.arm_id,a.arm_code,a.portfolio_id,a.portfolio_version,a.portfolio_sha256,
                  a.authority_commit_ordinal,a.authority_manifest_root_sha256,a.authority_commit_sha256)
               = (cut.tenant_id,cut.experiment_id,cut.experiment_version,cut.experiment_config_sha256,
                  cut.arm_id,cut.arm_code,cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256,
                  cut.economic_commit_ordinal,cut.economic_manifest_root_sha256,cut.economic_commit_sha256)
             AND a.subject_kind='ECONOMIC_COMMIT' AND a.economic_operation_kind='ADMISSION'
             AND a.economic_operation_key_sha256=effect.effect_key_sha256 AND a.created_at=effect.created_at
             AND a.projection_receipt_sha256=dayu_platform._economic_hash_v1_internal(
                 'DAYU_SHADOW_PROJECTION_RECEIPT_V1',
                 convert_to(dayu_platform._economic_q074_hash_json_v1_internal(a),'UTF8'))
             AND dayu_platform._outcome_cut_q74_valid_v1(a)
       )) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=failure;
    END IF;

    receipt_id := dayu_platform._economic_uuid_v1_internal(
        dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_array(
            'DAYU_NO_EFFECT_CHECKPOINT_CUT_ID_V1', p_tenant, p_snapshot, p_snapshot_version, p_snapshot_sha256,
            p_cut_sha256, p_checkpoint, p_checkpoint_version
        ), 1)
    );
    SELECT r.* INTO existing FROM dayu_platform.unit_arm_checkpoint_observation_receipts AS r
    WHERE (r.tenant_id, r.observation_receipt_id, r.observation_receipt_version)=(p_tenant, receipt_id, 1);
    IF FOUND THEN
        IF (existing.experiment_id, existing.experiment_version, existing.experiment_config_sha256,
            existing.decision_batch_id, existing.decision_batch_version, existing.decision_batch_sha256,
            existing.unit_id, existing.unit_version, existing.unit_sha256, existing.candidate_id, existing.security_id,
            existing.arm_id, existing.arm_code, existing.portfolio_id, existing.portfolio_version, existing.portfolio_sha256,
            existing.execution_window_id, existing.checkpoint_id, existing.checkpoint_version)
           IS DISTINCT FROM
           (cp.experiment_id, cp.experiment_version, cp.experiment_config_sha256,
            cp.decision_batch_id, cp.decision_batch_version, cp.decision_batch_sha256,
            cp.unit_id, cp.unit_version, cp.unit_sha256, cp.candidate_id, cp.security_id,
            cp.arm_id, cp.arm_code, cp.portfolio_id, cp.portfolio_version, cp.portfolio_sha256,
            cp.execution_window_id, cp.checkpoint_id, cp.checkpoint_version)
           OR existing.observed_checkpoint_state IS DISTINCT FROM 'NO_EFFECT_CLOSED'
           OR existing.observed_failure_code IS NOT NULL
           OR existing.observed_row_version<>3 OR existing.observed_row_version>cp.row_version
           OR (existing.observed_row_version=cp.row_version AND
               ROW(existing.observed_checkpoint_sha256, existing.observed_checkpoint_state, existing.observed_failure_code)
               IS DISTINCT FROM ROW(cp.checkpoint_sha256, cp.state, cp.failure_code))
           OR existing.observed_at<>cut.cut_observed_at OR existing.created_at<>cut.cut_observed_at
           OR existing.observation_receipt_sha256 IS DISTINCT FROM
              dayu_shadow_execution._settled_observation_hash_v1(existing) THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=failure;
        END IF;
        RETURN existing;
    END IF;
    IF common.snapshot_state<>'CUT_SEALED'
       OR cut.cut_transaction_snapshot_xid IS DISTINCT FROM pg_catalog.pg_current_xact_id_if_assigned()::text::bigint
       OR cp.state IS DISTINCT FROM 'NO_EFFECT_CLOSED' OR cp.failure_code IS NOT NULL OR cp.closed_at IS DISTINCT FROM effect.created_at
       OR cp.row_version<>3 OR cp.created_effect_bundle_id IS NOT NULL OR cp.last_effect_bundle_id IS NOT NULL
       OR cp.checkpoint_sha256 IS DISTINCT FROM dayu_platform._normal_settlement_q048_hash_v1_internal(cp) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=failure;
    END IF;

    expected := ROW(
        cp.tenant_id, cp.experiment_id, cp.experiment_version, cp.experiment_config_sha256,
        cp.decision_batch_id, cp.decision_batch_version, cp.decision_batch_sha256,
        cp.unit_id, cp.unit_version, cp.unit_sha256, cp.candidate_id, cp.security_id,
        cp.arm_id, cp.arm_code, cp.portfolio_id, cp.portfolio_version, cp.portfolio_sha256,
        cp.execution_window_id, cp.checkpoint_id, cp.checkpoint_version, cp.checkpoint_sha256,
        cp.state, cp.failure_code, cp.row_version, receipt_id, 1, NULL,
        cut.cut_observed_at, cut.cut_observed_at
    )::dayu_platform.unit_arm_checkpoint_observation_receipts;
    expected.observation_receipt_sha256 := dayu_shadow_execution._settled_observation_hash_v1(expected);
    INSERT INTO dayu_platform.unit_arm_checkpoint_observation_receipts AS r
    SELECT (expected).* RETURNING r.* INTO STRICT existing;
    IF existing IS DISTINCT FROM expected THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=failure;
    END IF;
    RETURN existing;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=failure;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._observe_no_effect_checkpoint_at_cut_v1(uuid,uuid,bigint,character,character,uuid,bigint)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION
    dayu_shadow_execution._observe_no_effect_checkpoint_at_cut_v1(uuid,uuid,bigint,character,character,uuid,bigint)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
