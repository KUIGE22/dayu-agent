-- O42 候选：仅从同一事务已固定的经济截面观察 SETTLED 检查点。
-- 已提交回执通过相同截面和检查点身份重放，不再读取可变投影字段。
CREATE FUNCTION dayu_shadow_execution._settled_observation_hash_v1(
    p_row dayu_platform.unit_arm_checkpoint_observation_receipts
) RETURNS character(64)
LANGUAGE sql IMMUTABLE PARALLEL UNSAFE
SET search_path = pg_catalog, dayu_platform
SET TimeZone = 'UTC'
AS $body$
    SELECT dayu_platform._economic_hash_v1_internal(
        'DAYU_SETTLED_CHECKPOINT_OBSERVATION_V1',
        dayu_platform.encode_pg_retained_json_value_v1(
            (pg_catalog.to_jsonb(p_row) - 'observation_receipt_sha256')::json, 1
        )
    )
$body$;

CREATE FUNCTION dayu_shadow_execution._observe_settled_checkpoint_at_cut_v1(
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
    expected dayu_platform.unit_arm_checkpoint_observation_receipts%ROWTYPE;
    existing dayu_platform.unit_arm_checkpoint_observation_receipts%ROWTYPE;
    receipt_id uuid;
    failure constant text := 'SHADOW_SETTLED_OBSERVATION_INVALID';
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
      AND c.ledger_cut_sha256=p_cut_sha256 AND c.cut_observed_at=common.cut_sealed_at;
    SELECT x.* INTO STRICT cp FROM dayu_platform.unit_arm_continuation_checkpoints AS x
    WHERE (x.tenant_id, x.experiment_id, x.experiment_version, x.experiment_config_sha256,
           x.arm_id, x.arm_code, x.portfolio_id, x.portfolio_version, x.portfolio_sha256)
        = (cut.tenant_id, cut.experiment_id, cut.experiment_version, cut.experiment_config_sha256,
           cut.arm_id, cut.arm_code, cut.portfolio_id, cut.portfolio_version, cut.portfolio_sha256)
      AND (x.checkpoint_id, x.checkpoint_version)=(p_checkpoint, p_checkpoint_version)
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
      AND x.effect_kind='SETTLEMENT';
    IF effect.created_at > cut.cut_observed_at
       OR effect.child_manifest_root_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_CHILD_MANIFEST_V2', effect.child_manifest_bytes)
       OR effect.effect_bundle_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_BUNDLE_SOURCE_V1',
            pg_catalog.convert_to(dayu_platform._economic_q066_hash_json_v1_internal(effect), 'UTF8'))
       OR NOT EXISTS (
           SELECT 1 FROM dayu_platform.shadow_projection_receipts AS a
           WHERE (a.tenant_id, a.experiment_id, a.experiment_version, a.experiment_config_sha256,
                  a.arm_id, a.arm_code, a.portfolio_id, a.portfolio_version, a.portfolio_sha256,
                  a.authority_commit_ordinal, a.authority_manifest_root_sha256, a.authority_commit_sha256)
               = (cut.tenant_id, cut.experiment_id, cut.experiment_version, cut.experiment_config_sha256,
                  cut.arm_id, cut.arm_code, cut.portfolio_id, cut.portfolio_version, cut.portfolio_sha256,
                  cut.economic_commit_ordinal, cut.economic_manifest_root_sha256, cut.economic_commit_sha256)
             AND a.subject_kind='ECONOMIC_COMMIT' AND a.economic_operation_kind='SETTLEMENT'
             AND a.economic_operation_key_sha256=effect.effect_key_sha256
             AND a.projection_receipt_sha256=dayu_platform._economic_hash_v1_internal(
                 'DAYU_SHADOW_PROJECTION_RECEIPT_V1',
                 pg_catalog.convert_to(dayu_platform._economic_q074_hash_json_v1_internal(a), 'UTF8'))
       ) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=failure;
    END IF;

    receipt_id := dayu_platform._economic_uuid_v1_internal(
        dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_array(
            'DAYU_SETTLED_CHECKPOINT_CUT_ID_V1', p_tenant, p_snapshot, p_snapshot_version, p_snapshot_sha256,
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
           OR existing.observed_checkpoint_state<>'SETTLED' OR existing.observed_failure_code IS NOT NULL
           OR existing.observed_row_version>cp.row_version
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
       OR cp.state<>'SETTLED' OR cp.failure_code IS NOT NULL OR cp.closed_at IS DISTINCT FROM effect.created_at
       OR (cp.last_effect_kind, cp.last_effect_ordinal, cp.last_effect_bundle_id,
           cp.last_effect_bundle_version, cp.last_effect_bundle_sha256)
          IS DISTINCT FROM (effect.effect_kind, effect.effect_ordinal, effect.execution_effect_bundle_id,
                            effect.effect_bundle_version, effect.effect_bundle_sha256)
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

ALTER FUNCTION dayu_shadow_execution._settled_observation_hash_v1(dayu_platform.unit_arm_checkpoint_observation_receipts)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._observe_settled_checkpoint_at_cut_v1(uuid,uuid,bigint,character,character,uuid,bigint)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION
    dayu_shadow_execution._settled_observation_hash_v1(dayu_platform.unit_arm_checkpoint_observation_receipts),
    dayu_shadow_execution._observe_settled_checkpoint_at_cut_v1(uuid,uuid,bigint,character,character,uuid,bigint)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT SELECT, UPDATE (row_version) ON dayu_platform.common_outcome_snapshots TO dayu_platform_function_owner;
GRANT SELECT ON dayu_platform.common_outcome_ledger_cuts TO dayu_platform_function_owner;
GRANT SELECT, INSERT ON dayu_platform.unit_arm_checkpoint_observation_receipts TO dayu_platform_function_owner;
