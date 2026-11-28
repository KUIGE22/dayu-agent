-- 同一个受限 SYSTEM 调用提交原 O33、Q54/Q55 和原生已结算 Q76。
-- 保留 Q48 后像以供历史重验；应用角色和 SYSTEM 均无私有表访问权限。
DO $install$
BEGIN
    IF pg_catalog.current_setting('session_replication_role')<>'origin'
       OR pg_catalog.to_regprocedure(
            'dayu_shadow_execution._verify_outcome_buy_settlement_v2(dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.execution_effect_bundles)') IS NULL
       OR pg_catalog.to_regprocedure(
            'dayu_shadow_execution._verify_outcome_sell_t0_v2(dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.execution_effect_bundles)') IS NULL
       OR pg_catalog.to_regprocedure(
            'dayu_platform._generate_held_lot_portfolio_outcome_v1(uuid,uuid,bigint,character,uuid,bigint,character,character varying,character)') IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='OUTCOME_SETTLED_STAGE_INSTALL_CONFLICT';
    END IF;
END;
$install$;

CREATE TABLE dayu_outcome_held.settled_stage_v2 (
    tenant_id uuid NOT NULL,
    experiment_id uuid NOT NULL,
    experiment_version bigint NOT NULL,
    experiment_config_sha256 character(64) NOT NULL,
    outcome_snapshot_id uuid NOT NULL,
    outcome_snapshot_version bigint NOT NULL,
    outcome_snapshot_sha256 character(64) NOT NULL,
    ledger_cut_manifest_root_sha256 character(64) NOT NULL,
    checkpoints dayu_platform.unit_arm_continuation_checkpoints[] NOT NULL,
    PRIMARY KEY (tenant_id,outcome_snapshot_id,outcome_snapshot_version),
    FOREIGN KEY (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
    REFERENCES dayu_platform.common_outcome_snapshots
        (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
         outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256) MATCH FULL,
    CHECK (ledger_cut_manifest_root_sha256 COLLATE "C"~'^[0-9a-f]{64}$')
);
ALTER TABLE dayu_outcome_held.settled_stage_v2 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_outcome_held.settled_stage_v2 FORCE ROW LEVEL SECURITY;
CREATE POLICY settled_stage_owner_v2 ON dayu_outcome_held.settled_stage_v2 TO dayu_platform_function_owner
    USING (tenant_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)
    WITH CHECK (tenant_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid);
REVOKE ALL ON dayu_outcome_held.settled_stage_v2
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT SELECT,INSERT ON dayu_outcome_held.settled_stage_v2 TO dayu_platform_function_owner;
CREATE TRIGGER held_settled_stage_no_change_v2 BEFORE UPDATE OR DELETE ON dayu_outcome_held.settled_stage_v2
    FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER held_settled_stage_no_truncate_v2 BEFORE TRUNCATE ON dayu_outcome_held.settled_stage_v2
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_outcome_held.settled_stage_v2 ENABLE ALWAYS TRIGGER held_settled_stage_no_change_v2;
ALTER TABLE dayu_outcome_held.settled_stage_v2 ENABLE ALWAYS TRIGGER held_settled_stage_no_truncate_v2;

GRANT SELECT,INSERT ON dayu_platform.unit_arm_checkpoint_observation_receipts TO dayu_platform_function_owner;
CREATE TRIGGER held_settled_observation_no_change_v2 BEFORE UPDATE OR DELETE
    ON dayu_platform.unit_arm_checkpoint_observation_receipts
    FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER held_settled_observation_no_truncate_v2 BEFORE TRUNCATE
    ON dayu_platform.unit_arm_checkpoint_observation_receipts
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.unit_arm_checkpoint_observation_receipts
    ENABLE ALWAYS TRIGGER held_settled_observation_no_change_v2;
ALTER TABLE dayu_platform.unit_arm_checkpoint_observation_receipts
    ENABLE ALWAYS TRIGGER held_settled_observation_no_truncate_v2;

CREATE FUNCTION dayu_platform._persist_held_settled_observation_v2(
    p_common dayu_platform.common_outcome_snapshots,p_cut dayu_platform.common_outcome_ledger_cuts,
    p_checkpoint dayu_platform.unit_arm_continuation_checkpoints,p_first_capture boolean
) RETURNS void
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    effect dayu_platform.execution_effect_bundles%ROWTYPE;
    anchor dayu_platform.shadow_projection_receipts%ROWTYPE;
    expected dayu_platform.unit_arm_checkpoint_observation_receipts%ROWTYPE;
    stored dayu_platform.unit_arm_checkpoint_observation_receipts%ROWTYPE;
    receipt_id uuid;
    invalid constant text:='OUTCOME_SETTLED_OBSERVATION_INVALID';
BEGIN
    IF (p_checkpoint.tenant_id,p_checkpoint.experiment_id,p_checkpoint.experiment_version,
        p_checkpoint.experiment_config_sha256,p_checkpoint.arm_id,p_checkpoint.arm_code,
        p_checkpoint.portfolio_id,p_checkpoint.portfolio_version,p_checkpoint.portfolio_sha256)
       IS DISTINCT FROM
       (p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256,
        p_cut.arm_id,p_cut.arm_code,p_cut.portfolio_id,p_cut.portfolio_version,p_cut.portfolio_sha256)
       OR p_checkpoint.state IS DISTINCT FROM 'SETTLED' OR p_checkpoint.failure_code IS NOT NULL
       OR p_checkpoint.checkpoint_sha256 IS DISTINCT FROM
            dayu_platform._normal_settlement_q048_hash_v1_internal(p_checkpoint) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT e.* INTO STRICT effect FROM dayu_platform.execution_effect_bundles e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,
           e.arm_id,e.arm_code,e.portfolio_id,e.portfolio_version,e.portfolio_sha256,
           e.decision_batch_id,e.decision_batch_version,e.decision_batch_sha256,
           e.unit_id,e.unit_version,e.unit_sha256,e.candidate_id,e.security_id,e.execution_window_id,
           e.effect_kind,e.effect_ordinal,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256)
        =(p_checkpoint.tenant_id,p_checkpoint.experiment_id,p_checkpoint.experiment_version,p_checkpoint.experiment_config_sha256,
          p_checkpoint.arm_id,p_checkpoint.arm_code,p_checkpoint.portfolio_id,p_checkpoint.portfolio_version,p_checkpoint.portfolio_sha256,
          p_checkpoint.decision_batch_id,p_checkpoint.decision_batch_version,p_checkpoint.decision_batch_sha256,
          p_checkpoint.unit_id,p_checkpoint.unit_version,p_checkpoint.unit_sha256,p_checkpoint.candidate_id,
          p_checkpoint.security_id,p_checkpoint.execution_window_id,
          p_checkpoint.last_effect_kind,p_checkpoint.last_effect_ordinal,p_checkpoint.last_effect_bundle_id,
          p_checkpoint.last_effect_bundle_version,p_checkpoint.last_effect_bundle_sha256);
    IF (effect.effect_kind IN ('SETTLEMENT','FILL') AND effect.expected_checkpoint_count=1
        AND effect.economic_commit_ordinal BETWEEN 1 AND p_cut.economic_commit_ordinal
        AND isfinite(effect.created_at) AND effect.created_at<=p_common.as_of_at
        AND effect.created_at<=p_common.cutoff_at AND effect.created_at<=p_cut.cut_observed_at
        AND p_checkpoint.closed_at=effect.created_at) IS NOT TRUE
       OR effect.child_manifest_root_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_CHILD_MANIFEST_V2',effect.child_manifest_bytes)
       OR effect.effect_bundle_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_BUNDLE_SOURCE_V1',
            convert_to(dayu_platform._economic_q066_hash_json_v1_internal(effect),'UTF8')) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- 入口已重验 Q85 的完整原生前缀。这里把单元效果精确定位到其中一个 Q74。
    SELECT a.* INTO STRICT anchor FROM dayu_platform.shadow_projection_receipts a
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,
           a.arm_id,a.arm_code,a.portfolio_id,a.portfolio_version,a.portfolio_sha256,
           a.authority_commit_ordinal,a.authority_manifest_root_sha256,a.authority_commit_sha256,
           a.economic_operation_kind,a.economic_operation_key_sha256,a.created_at)
        =(effect.tenant_id,effect.experiment_id,effect.experiment_version,effect.experiment_config_sha256,
          effect.arm_id,effect.arm_code,effect.portfolio_id,effect.portfolio_version,effect.portfolio_sha256,
          effect.economic_commit_ordinal,effect.economic_manifest_root_sha256,effect.economic_commit_sha256,
          effect.effect_kind,effect.effect_key_sha256,effect.created_at)
      AND a.subject_kind='ECONOMIC_COMMIT';

    CASE effect.effect_kind
        WHEN 'SETTLEMENT' THEN PERFORM dayu_shadow_execution._verify_outcome_buy_settlement_v2(p_checkpoint,effect);
        WHEN 'FILL' THEN PERFORM dayu_shadow_execution._verify_outcome_sell_t0_v2(p_checkpoint,effect);
    END CASE;

    receipt_id:=dayu_platform._economic_uuid_v1_internal(dayu_platform.encode_pg_retained_json_value_v1(
        json_build_array('DAYU_SETTLED_CHECKPOINT_CUT_ID_V2',p_checkpoint.tenant_id,
            p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256,
            p_cut.ledger_cut_sha256,p_checkpoint.checkpoint_id,p_checkpoint.checkpoint_version,
            effect.effect_kind,anchor.authority_commit_ordinal,anchor.projection_receipt_sha256,effect.effect_bundle_sha256),1));
    expected:=ROW(p_checkpoint.tenant_id,p_checkpoint.experiment_id,p_checkpoint.experiment_version,
        p_checkpoint.experiment_config_sha256,p_checkpoint.decision_batch_id,p_checkpoint.decision_batch_version,
        p_checkpoint.decision_batch_sha256,p_checkpoint.unit_id,p_checkpoint.unit_version,p_checkpoint.unit_sha256,
        p_checkpoint.candidate_id,p_checkpoint.security_id,p_checkpoint.arm_id,p_checkpoint.arm_code,
        p_checkpoint.portfolio_id,p_checkpoint.portfolio_version,p_checkpoint.portfolio_sha256,
        p_checkpoint.execution_window_id,p_checkpoint.checkpoint_id,p_checkpoint.checkpoint_version,
        p_checkpoint.checkpoint_sha256,p_checkpoint.state,p_checkpoint.failure_code,p_checkpoint.row_version,
        receipt_id,1,NULL,p_cut.cut_observed_at,p_cut.cut_observed_at)::dayu_platform.unit_arm_checkpoint_observation_receipts;
    expected.observation_receipt_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_SETTLED_CHECKPOINT_OBSERVATION_V2',
        jsonb_build_array(to_jsonb(expected)-'observation_receipt_sha256',p_cut.ledger_cut_sha256,
            anchor.projection_receipt_sha256,effect.effect_bundle_sha256));
    IF p_first_capture THEN
        INSERT INTO dayu_platform.unit_arm_checkpoint_observation_receipts AS r
        SELECT (expected).* RETURNING r.* INTO STRICT stored;
    ELSE
        SELECT r.* INTO STRICT stored FROM dayu_platform.unit_arm_checkpoint_observation_receipts r
        WHERE (r.tenant_id,r.observation_receipt_id,r.observation_receipt_version)
            =(p_checkpoint.tenant_id,receipt_id,1);
    END IF;
    IF stored IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform.stage_held_common_outcome_v2(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash character(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_hash character(64)
) RETURNS SETOF dayu_platform.common_outcome_ledger_cuts
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    boundary dayu_platform.common_outcome_snapshots%ROWTYPE;
    cuts dayu_platform.common_outcome_ledger_cuts[];
    cut dayu_platform.common_outcome_ledger_cuts%ROWTYPE;
    checkpoint dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    seal dayu_outcome_held.settled_stage_v2%ROWTYPE;
    first_capture boolean;
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    SELECT array_agg(c ORDER BY array_position(ARRAY['Q0','A1','A2'],c.arm_code::text)) INTO cuts
    FROM dayu_platform._seal_common_outcome_cut_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash) c;
    SELECT s.* INTO STRICT boundary FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash);
    SELECT s.* INTO seal FROM dayu_outcome_held.settled_stage_v2 s
    WHERE (s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version)=(p_tenant,p_snapshot,p_snapshot_version);
    first_capture:=NOT FOUND;
    IF first_capture THEN
        IF boundary.snapshot_state<>'CUT_SEALED'
           OR (cuts[1]).cut_transaction_snapshot_xid IS DISTINCT FROM pg_current_xact_id_if_assigned()::text::bigint THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='OUTCOME_SETTLED_STAGE_REQUIRES_ORIGINAL_CUT_TRANSACTION';
        END IF;
        seal:=ROW(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,
            p_snapshot_hash,boundary.ledger_cut_manifest_root_sha256,
            ARRAY[]::dayu_platform.unit_arm_continuation_checkpoints[])::dayu_outcome_held.settled_stage_v2;
        -- 原 O15 先锁 Q48 再锁 Q15。此处 Q15 已锁，不能等待 Q48，否则会反转锁序。
        BEGIN
            FOR checkpoint IN
                SELECT x.* FROM dayu_platform.unit_arm_continuation_checkpoints x
                JOIN unnest(cuts) c USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
                    arm_id,arm_code,portfolio_id,portfolio_version,portfolio_sha256)
                JOIN dayu_platform.quant_experiment_units u ON
                    (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
                     u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256,u.unit_id,u.unit_version,
                     u.unit_sha256,u.candidate_id,u.security_id,u.horizon_id)
                    =(x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
                      x.decision_batch_id,x.decision_batch_version,x.decision_batch_sha256,x.unit_id,x.unit_version,
                      x.unit_sha256,x.candidate_id,x.security_id,c.horizon_id)
                WHERE x.state='SETTLED' AND u.eligibility_result='ELIGIBLE'
                ORDER BY array_position(ARRAY['Q0','A1','A2'],x.arm_code::text),x.checkpoint_id,x.checkpoint_version
                FOR UPDATE OF x NOWAIT
            LOOP
                seal.checkpoints:=array_append(seal.checkpoints,checkpoint);
            END LOOP;
        EXCEPTION WHEN lock_not_available THEN
            RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='OUTCOME_SETTLED_STAGE_CHECKPOINT_LOCKED';
        END;
    ELSIF (seal.experiment_id,seal.experiment_version,seal.experiment_config_sha256,seal.outcome_snapshot_sha256,
           seal.ledger_cut_manifest_root_sha256)
       IS DISTINCT FROM
          (p_experiment,p_experiment_version,p_experiment_hash,p_snapshot_hash,boundary.ledger_cut_manifest_root_sha256) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='OUTCOME_SETTLED_STAGE_INVALID';
    END IF;

    FOREACH cut IN ARRAY cuts LOOP
        IF NOT first_capture AND NOT EXISTS (
            SELECT 1 FROM dayu_platform.portfolio_outcomes o
            WHERE (o.tenant_id,o.experiment_id,o.experiment_version,o.experiment_config_sha256,
                   o.outcome_snapshot_id,o.outcome_snapshot_version,o.outcome_snapshot_sha256,o.arm_id,o.arm_code,
                   o.portfolio_id,o.portfolio_version,o.portfolio_sha256)
                =(cut.tenant_id,cut.experiment_id,cut.experiment_version,cut.experiment_config_sha256,
                  cut.outcome_snapshot_id,cut.outcome_snapshot_version,cut.outcome_snapshot_sha256,cut.arm_id,cut.arm_code,
                  cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256)
        ) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='OUTCOME_SETTLED_STAGE_INVALID';
        END IF;
        PERFORM dayu_platform._generate_held_lot_shadow_portfolio_snapshot_v1(
            p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,
            p_snapshot_hash,cut.arm_code,cut.ledger_cut_sha256);
        PERFORM dayu_platform._generate_held_lot_portfolio_outcome_v1(
            p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,
            p_snapshot_hash,cut.arm_code,cut.ledger_cut_sha256);
        RETURN NEXT cut;
    END LOOP;

    FOREACH checkpoint IN ARRAY seal.checkpoints LOOP
        SELECT c.* INTO STRICT cut FROM unnest(cuts) c
        WHERE (c.arm_id,c.arm_code,c.portfolio_id,c.portfolio_version,c.portfolio_sha256)
            =(checkpoint.arm_id,checkpoint.arm_code,checkpoint.portfolio_id,checkpoint.portfolio_version,
              checkpoint.portfolio_sha256);
        PERFORM dayu_platform._persist_held_settled_observation_v2(boundary,cut,checkpoint,first_capture);
    END LOOP;
    IF first_capture THEN
        INSERT INTO dayu_outcome_held.settled_stage_v2 SELECT (seal).*;
    END IF;
    RETURN;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='OUTCOME_SETTLED_STAGE_INVALID';
END;
$body$;

ALTER FUNCTION dayu_platform._persist_held_settled_observation_v2(
    dayu_platform.common_outcome_snapshots,dayu_platform.common_outcome_ledger_cuts,
    dayu_platform.unit_arm_continuation_checkpoints,boolean) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.stage_held_common_outcome_v2(uuid,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._persist_held_settled_observation_v2(
    dayu_platform.common_outcome_snapshots,dayu_platform.common_outcome_ledger_cuts,
    dayu_platform.unit_arm_continuation_checkpoints,boolean),
    dayu_platform.stage_held_common_outcome_v2(uuid,uuid,bigint,character,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.stage_held_common_outcome_v2(uuid,uuid,bigint,character,uuid,bigint,character)
    TO dayu_platform_system_executor;
