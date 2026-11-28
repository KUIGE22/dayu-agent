-- 仅在单例 BUY/VETO 已封存群体推进原生 Q12 和 Q10。两次 CAS 属于同一事务。
DO $install$
BEGIN
    IF pg_catalog.current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR pg_catalog.to_regclass('dayu_outcome_held.buy_veto_stage_v1') IS NULL
       OR pg_catalog.to_regclass('dayu_o11_stage.buy_veto_batch_v1') IS NULL
       OR pg_catalog.to_regprocedure('dayu_platform._read_o10_buy_veto_unit_v1(dayu_platform.quant_experiment_units)') IS NULL
       OR pg_catalog.to_regprocedure('dayu_platform._assert_held_buy_veto_cost_v1(dayu_platform.common_outcome_snapshots,dayu_platform.quant_experiment_units)') IS NULL
       OR pg_catalog.to_regprocedure('dayu_platform._observe_held_buy_veto_checkpoint_v1(dayu_platform.common_outcome_ledger_cuts,dayu_platform.unit_arm_continuation_checkpoints,boolean)') IS NULL
       OR pg_catalog.to_regprocedure('dayu_platform._unit_missing_outcome_expected_v1(dayu_platform.common_outcome_snapshots,uuid,bigint,character,text)') IS NULL
       OR pg_catalog.to_regprocedure('dayu_platform._unit_realized_outcome_hash_v1(dayu_platform.unit_outcomes)') IS NULL
       OR pg_catalog.to_regprocedure('dayu_platform.finalize_common_outcome_snapshot_v1(uuid,uuid,bigint,character,uuid,bigint,character)') IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='BUY_VETO_EVALUATION_INSTALL_CONFLICT';
    END IF;
END;
$install$;

CREATE TABLE dayu_outcome_held.buy_veto_evaluation_v1 (
    tenant_id uuid NOT NULL,experiment_id uuid NOT NULL,experiment_version bigint NOT NULL,
    experiment_config_sha256 character(64) NOT NULL,
    outcome_snapshot_id uuid NOT NULL,outcome_snapshot_version bigint NOT NULL,outcome_snapshot_sha256 character(64) NOT NULL,
    frozen_experiment dayu_platform.quant_experiments NOT NULL,
    sealed_boundary dayu_platform.common_outcome_snapshots NOT NULL,
    sealed_cost_set dayu_platform.model_cost_sets NOT NULL,
    sealed_cost_entry dayu_platform.model_cost_set_entries NOT NULL,
    cost_knowledge_cut dayu_platform.model_cost_knowledge_cuts NOT NULL,
    transition_source_manifest_sha256 character(64) NOT NULL,
    evaluated_at timestamptz NOT NULL,
    PRIMARY KEY (tenant_id,experiment_id,experiment_version),
    FOREIGN KEY (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
    REFERENCES dayu_platform.common_outcome_snapshots
        (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
         outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256) MATCH FULL,
    CHECK (transition_source_manifest_sha256 COLLATE "C"~'^[0-9a-f]{64}$' AND isfinite(evaluated_at))
);
ALTER TABLE dayu_outcome_held.buy_veto_evaluation_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_outcome_held.buy_veto_evaluation_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY buy_veto_evaluation_owner_v1 ON dayu_outcome_held.buy_veto_evaluation_v1 TO dayu_platform_function_owner
    USING (tenant_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)
    WITH CHECK (tenant_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid);
REVOKE ALL ON dayu_outcome_held.buy_veto_evaluation_v1
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT SELECT,INSERT ON dayu_outcome_held.buy_veto_evaluation_v1 TO dayu_platform_function_owner;
CREATE TRIGGER buy_veto_evaluation_no_change_v1 BEFORE UPDATE OR DELETE ON dayu_outcome_held.buy_veto_evaluation_v1
    FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER buy_veto_evaluation_no_truncate_v1 BEFORE TRUNCATE ON dayu_outcome_held.buy_veto_evaluation_v1
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_outcome_held.buy_veto_evaluation_v1 ENABLE ALWAYS TRIGGER buy_veto_evaluation_no_change_v1;
ALTER TABLE dayu_outcome_held.buy_veto_evaluation_v1 ENABLE ALWAYS TRIGGER buy_veto_evaluation_no_truncate_v1;

-- 原 Q53 已验证 Q56 语义。此处重算其物理根和逐行摘要，并回读原 Q76 与缺失证据。
CREATE FUNCTION dayu_platform._buy_veto_evaluation_manifest_v1(
    p_common dayu_platform.common_outcome_snapshots,p_member dayu_platform.quant_experiment_units,
    p_checkpoints dayu_platform.unit_arm_continuation_checkpoints[]
) RETURNS character(64)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    cut dayu_platform.common_outcome_ledger_cuts%ROWTYPE;
    checkpoint dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    result dayu_platform.unit_outcomes%ROWTYPE;
    missing dayu_platform.unit_outcomes%ROWTYPE;
    seen_arms text[];
    arms constant text[]:=ARRAY['Q0','A1','A2'];
    arm_pos integer;
    outcomes jsonb:='[]'::jsonb;
    frames jsonb:='[]'::jsonb;
    receipt_id uuid;
    invalid constant text:='BUY_VETO_EVALUATION_SOURCE_INVALID';
BEGIN
    SELECT array_agg(a.arm_code::text ORDER BY array_position(arms,a.arm_code::text)) INTO seen_arms
    FROM dayu_platform.quant_experiment_arms a
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256);
    IF seen_arms IS DISTINCT FROM arms OR cardinality(p_checkpoints) IS DISTINCT FROM 3 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    arm_pos:=0;
    FOR result IN
        SELECT u.* FROM dayu_platform.unit_outcomes u
        WHERE (u.tenant_id,u.outcome_snapshot_id,u.outcome_snapshot_version)
            =(p_common.tenant_id,p_common.outcome_snapshot_id,p_common.outcome_snapshot_version)
        ORDER BY u.decision_batch_id,u.unit_id,u.unit_version,array_position(arms,u.arm_code::text)
    LOOP
        arm_pos:=arm_pos+1;
        IF arm_pos>3 OR result.arm_code IS DISTINCT FROM arms[arm_pos] THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        checkpoint:=p_checkpoints[arm_pos];
        SELECT c.* INTO STRICT cut FROM dayu_platform.common_outcome_ledger_cuts c
        WHERE (c.tenant_id,c.outcome_snapshot_id,c.outcome_snapshot_version,c.arm_code)
            =(p_common.tenant_id,p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,arms[arm_pos])
          AND c.outcome_snapshot_sha256=p_common.outcome_snapshot_sha256 AND c.cut_observed_at=p_common.cut_sealed_at;
        IF (checkpoint.arm_id,checkpoint.arm_code,checkpoint.portfolio_id,checkpoint.portfolio_version,checkpoint.portfolio_sha256)
           IS DISTINCT FROM (cut.arm_id,cut.arm_code,cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256)
           OR ((result.tenant_id,result.experiment_id,result.experiment_version,result.experiment_config_sha256,
                result.decision_batch_id,result.decision_batch_version,result.decision_batch_sha256,
                result.unit_id,result.unit_version,result.unit_sha256,result.candidate_id,result.security_id)
               IS DISTINCT FROM (p_member.tenant_id,p_member.experiment_id,p_member.experiment_version,p_member.experiment_config_sha256,
                p_member.decision_batch_id,p_member.decision_batch_version,p_member.decision_batch_sha256,
                p_member.unit_id,p_member.unit_version,p_member.unit_sha256,p_member.candidate_id,p_member.security_id))
           OR (result.outcome_snapshot_sha256,result.horizon_id,result.cost_cutoff_at,result.cost_set_id,
               result.cost_set_version,result.cost_set_sha256,result.evaluation_version)
              IS DISTINCT FROM (p_common.outcome_snapshot_sha256,p_common.horizon_id,p_common.cost_cutoff_at,
                p_common.cost_set_id,p_common.cost_set_version,p_common.cost_set_sha256,p_common.evaluation_version)
           OR (result.eligibility_result,result.ineligible_reason,result.eligibility_policy_version,
               result.eligibility_policy_sha256,result.eligibility_input_sha256,result.eligibility_receipt_id,
               result.eligibility_receipt_version,result.eligibility_receipt_sha256)
              IS DISTINCT FROM (p_member.eligibility_result,p_member.ineligible_reason,p_member.eligibility_policy_version,
                p_member.eligibility_policy_sha256,p_member.eligibility_input_sha256,p_member.eligibility_receipt_id,
                p_member.eligibility_receipt_version,p_member.eligibility_receipt_sha256)
           OR cut.ledger_cut_sha256 IS DISTINCT FROM dayu_platform._outcome_cut_hash_v1(
                'DAYU_OUTCOME_ARM_LEDGER_CUT_V1',to_jsonb(cut)-'ledger_cut_sha256')
           OR (isfinite(result.created_at) AND result.created_at BETWEEN cut.cut_observed_at AND p_common.sealed_at) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        PERFORM dayu_platform._observe_held_buy_veto_checkpoint_v1(cut,checkpoint,false);
        receipt_id:=dayu_platform._economic_uuid_v1_internal(dayu_platform.encode_pg_retained_json_value_v1(
            json_build_array(CASE arm_pos WHEN 1 THEN 'DAYU_SETTLED_CHECKPOINT_CUT_ID_V1'
                             ELSE 'DAYU_NO_EFFECT_CHECKPOINT_CUT_ID_V1' END,
                cut.tenant_id,cut.outcome_snapshot_id,cut.outcome_snapshot_version,cut.outcome_snapshot_sha256,
                cut.ledger_cut_sha256,checkpoint.checkpoint_id,checkpoint.checkpoint_version),1));
        IF (result.arm_id,result.eligible_source_portfolio_id,result.eligible_source_portfolio_version,
            result.eligible_source_portfolio_sha256,result.eligible_execution_window_id,result.eligible_checkpoint_id,
            result.eligible_checkpoint_version,result.eligible_observed_checkpoint_sha256,result.eligible_observed_checkpoint_state,
            result.eligible_observed_failure_code,result.eligible_observation_receipt_id,result.eligible_observation_receipt_version)
           IS DISTINCT FROM (checkpoint.arm_id,checkpoint.portfolio_id,checkpoint.portfolio_version,checkpoint.portfolio_sha256,
            checkpoint.execution_window_id,checkpoint.checkpoint_id,checkpoint.checkpoint_version,checkpoint.checkpoint_sha256,
            checkpoint.state,checkpoint.failure_code,receipt_id,1::bigint)
           OR NOT EXISTS (
                SELECT 1 FROM dayu_platform.unit_arm_checkpoint_observation_receipts r
                WHERE (r.tenant_id,r.observation_receipt_id,r.observation_receipt_version,r.observation_receipt_sha256)
                    =(result.tenant_id,receipt_id,1,result.eligible_observation_receipt_sha256)
           ) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        IF result.itt_state='OUTCOME_MISSING' THEN
            IF result.missing_reason IS DISTINCT FROM 'FORWARD_SOURCE_ABSENT' THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            missing:=dayu_platform._unit_missing_outcome_expected_v1(
                p_common,p_member.unit_id,p_member.unit_version,p_member.unit_sha256,arms[arm_pos]);
            IF result.created_at<missing.created_at THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
            missing.created_at:=result.created_at;
            missing.outcome_sha256:=dayu_platform._unit_missing_outcome_hash_v1(result);
            IF missing IS DISTINCT FROM result THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        ELSIF result.itt_state IS DISTINCT FROM (CASE arm_pos WHEN 1 THEN 'ELIGIBLE_TRADE' ELSE 'ELIGIBLE_NO_TRADE' END)
           OR result.missing_reason IS NOT NULL OR result.realized_metric_ppm IS NULL
           OR result.outcome_sha256 IS DISTINCT FROM dayu_platform._unit_realized_outcome_hash_v1(result) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        outcomes:=outcomes||jsonb_build_array(dayu_platform._outcome_projection_json_v1(to_jsonb(result)));
        frames:=frames||jsonb_build_array(jsonb_build_array(
            result.arm_code,result.arm_id,result.outcome_sha256,result.itt_state,result.missing_reason));
    END LOOP;
    IF arm_pos<>3 OR p_common.unit_outcome_manifest_root_sha256 IS DISTINCT FROM
        dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_UNIT_OUTCOMES_V1',outcomes) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    RETURN dayu_platform._outcome_cut_hash_v1('DAYU_STAGED_BUY_VETO_EVALUATION_V1',jsonb_build_array(
        jsonb_build_array(p_member.tenant_id,p_member.experiment_id,p_member.experiment_version,
            p_member.experiment_config_sha256,p_member.decision_batch_id,p_member.decision_batch_version,
            p_member.decision_batch_sha256,p_member.unit_id,p_member.unit_version,p_member.unit_sha256,
            p_member.candidate_id,p_member.security_id,p_member.horizon_id),
        jsonb_build_array('OUTCOME_PENDING',3,p_member.transition_source_manifest_sha256,'EVALUATED',4,'OUTCOME_COMPLETION'),
        jsonb_build_array(p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256,
            p_common.evaluation_version,p_common.unit_outcome_manifest_root_sha256,p_common.cost_set_id,
            p_common.cost_set_version,p_common.cost_set_sha256,p_common.materialized_unit_manifest_root_sha256),
        frames));
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform.stage_buy_veto_evaluation_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash character(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_hash character(64)
) RETURNS dayu_platform.quant_experiments
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    experiment dayu_platform.quant_experiments%ROWTYPE;
    batch dayu_platform.quant_decision_batches%ROWTYPE;
    unit dayu_platform.quant_experiment_units%ROWTYPE;
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    cost dayu_platform.model_cost_sets%ROWTYPE;
    cost_entry dayu_platform.model_cost_set_entries%ROWTYPE;
    cost_cut dayu_platform.model_cost_knowledge_cuts%ROWTYPE;
    held dayu_outcome_held.buy_veto_stage_v1%ROWTYPE;
    o11 dayu_o11_stage.buy_veto_batch_v1%ROWTYPE;
    q0_checkpoint dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    retained dayu_outcome_held.buy_veto_evaluation_v1%ROWTYPE;
    source dayu_outcome_held.buy_veto_evaluation_v1%ROWTYPE;
    expected_unit dayu_platform.quant_experiment_units%ROWTYPE;
    expected_experiment dayu_platform.quant_experiments%ROWTYPE;
    written_unit dayu_platform.quant_experiment_units%ROWTYPE;
    written_experiment dayu_platform.quant_experiments%ROWTYPE;
    first_capture boolean;
    checked_count integer;
    invalid constant text:='BUY_VETO_EVALUATION_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('session_replication_role') IS DISTINCT FROM 'origin' OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='BUY_VETO_EVALUATION_REQUIRES_REPEATABLE_READ';
    END IF;

    -- 原 Q10→Q13→Q12。候选只接受整个实验范围内各一条原生批次、单元。
    SELECT e.* INTO STRICT experiment FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash) FOR UPDATE;
    SELECT b.* INTO STRICT batch FROM dayu_platform.quant_decision_batches b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version)=(p_tenant,p_experiment,p_experiment_version)
    ORDER BY b.decision_batch_id,b.decision_batch_version FOR UPDATE NOWAIT;
    SELECT u.* INTO STRICT unit FROM dayu_platform.quant_experiment_units u
    WHERE (u.tenant_id,u.experiment_id,u.experiment_version)=(p_tenant,p_experiment,p_experiment_version)
    ORDER BY u.decision_batch_id,u.decision_batch_version,u.unit_id,u.unit_version FOR UPDATE NOWAIT;
    IF (batch.experiment_config_sha256,batch.input_state,batch.execution_state,batch.expected_unit_count,
        batch.eligible_unit_count,batch.ineligible_unit_count,batch.expected_slot_count)
       IS DISTINCT FROM (p_experiment_hash,'FROZEN','ALL_SLOTS_TERMINAL',1,1,0,3)
       OR (unit.experiment_config_sha256,unit.decision_batch_id,unit.decision_batch_version,unit.decision_batch_sha256,
           unit.unit_ordinal,unit.eligibility_result)
          IS DISTINCT FROM (p_experiment_hash,batch.decision_batch_id,batch.decision_batch_version,batch.decision_batch_sha256,
           0,'ELIGIBLE')
       OR (experiment.frozen_materialized_unit_count,experiment.frozen_materialized_unit_manifest_root_sha256::text)
          IS DISTINCT FROM (1,dayu_platform.experiment_frozen_unit_population_root_v1(
              p_tenant,p_experiment,p_experiment_version)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT r.* INTO retained FROM dayu_outcome_held.buy_veto_evaluation_v1 r
    WHERE (r.tenant_id,r.experiment_id,r.experiment_version)=(p_tenant,p_experiment,p_experiment_version);
    first_capture:=NOT FOUND;
    IF first_capture THEN
        IF (experiment.state,unit.unit_state,unit.row_version,unit.evaluated_at)
           IS DISTINCT FROM ('FROZEN','OUTCOME_PENDING',3::bigint,NULL::timestamptz) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    ELSIF (retained.experiment_config_sha256,retained.outcome_snapshot_id,
           retained.outcome_snapshot_version,retained.outcome_snapshot_sha256)
        IS DISTINCT FROM (p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash) THEN
        RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='BUY_VETO_EVALUATION_SOURCE_CONFLICT';
    END IF;

    SELECT s.* INTO STRICT o11 FROM dayu_o11_stage.buy_veto_batch_v1 s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.decision_batch_id,s.decision_batch_version,s.decision_batch_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,
          batch.decision_batch_id,batch.decision_batch_version,batch.decision_batch_sha256);
    q0_checkpoint:=o11.checkpoints[1];
    IF first_capture THEN
        -- Q14 的原父相位守卫与已锁定的 Q10/Q13 固定其人口；Q48 仅锁身份，用留存后像判定结果。
        PERFORM 1 FROM dayu_platform.unit_arm_continuation_checkpoints c
        JOIN unnest(o11.checkpoints) s USING (tenant_id,checkpoint_id,checkpoint_version)
        ORDER BY c.checkpoint_id,c.checkpoint_version FOR SHARE OF c NOWAIT;
        GET DIAGNOSTICS checked_count=ROW_COUNT;
        IF checked_count<>3 THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        -- 原 O15 可先持有 Q21，因此当前调用在固定父链后不等待该行。
        PERFORM 1 FROM dayu_platform.shadow_settlement_obligations o
        WHERE (o.tenant_id,o.experiment_id,o.experiment_version,o.experiment_config_sha256,
               o.decision_batch_id,o.decision_batch_version,o.decision_batch_sha256,o.unit_id,o.unit_version,o.unit_sha256,
               o.candidate_id,o.security_id,o.arm_id,o.arm_code,o.portfolio_id,o.portfolio_version,o.portfolio_sha256,o.execution_window_id)
          =(q0_checkpoint.tenant_id,q0_checkpoint.experiment_id,q0_checkpoint.experiment_version,q0_checkpoint.experiment_config_sha256,
            q0_checkpoint.decision_batch_id,q0_checkpoint.decision_batch_version,q0_checkpoint.decision_batch_sha256,
            q0_checkpoint.unit_id,q0_checkpoint.unit_version,q0_checkpoint.unit_sha256,q0_checkpoint.candidate_id,
            q0_checkpoint.security_id,q0_checkpoint.arm_id,q0_checkpoint.arm_code,q0_checkpoint.portfolio_id,
            q0_checkpoint.portfolio_version,q0_checkpoint.portfolio_sha256,q0_checkpoint.execution_window_id)
        ORDER BY o.obligation_id FOR SHARE OF o NOWAIT;
        GET DIAGNOSTICS checked_count=ROW_COUNT;
        IF checked_count<>1 THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    END IF;

    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash)
    FOR UPDATE NOWAIT;
    IF (common.snapshot_state,common.row_version,common.cost_set_state,common.materialized_unit_count,
        common.materialized_unit_manifest_root_sha256,common.expected_unit_outcome_count)
        IS DISTINCT FROM ('SEALED',2::bigint,'SEALED',1,experiment.frozen_materialized_unit_manifest_root_sha256,3)
       OR (common.horizon_id,common.policy_snapshot_id,common.policy_snapshot_version,common.policy_snapshot_sha256)
          IS DISTINCT FROM (experiment.horizon_id,experiment.policy_snapshot_id,
            experiment.policy_snapshot_version,experiment.policy_snapshot_sha256)
       OR (isfinite(experiment.sealed_at) AND isfinite(common.sealed_at) AND isfinite(common.cut_sealed_at)
           AND experiment.sealed_at<=common.cost_cutoff_at AND common.cut_sealed_at<=common.sealed_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT h.* INTO STRICT held FROM dayu_outcome_held.buy_veto_stage_v1 h
    WHERE (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256,
           h.outcome_snapshot_id,h.outcome_snapshot_version,h.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash);
    IF held.ledger_cut_manifest_root_sha256 IS DISTINCT FROM common.ledger_cut_manifest_root_sha256
       OR held.member IS DISTINCT FROM dayu_platform._read_o10_buy_veto_unit_v1(held.member)
       OR (first_capture AND unit IS DISTINCT FROM held.member) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF first_capture THEN
        PERFORM dayu_platform._assert_held_buy_veto_cost_v1(common,held.member);
    ELSE
        PERFORM dayu_platform._assert_staged_o43_storage_v1();
    END IF;
    -- 首次迁移重算原 O43。后续只读回当时核验的不可变 Q70/Q71/Q88 整行。
    SELECT m.* INTO STRICT cost FROM dayu_platform.model_cost_sets m
    WHERE (m.tenant_id,m.experiment_id,m.experiment_version,m.experiment_config_sha256,m.horizon_id,m.evaluation_version,
           m.cost_cutoff_at,m.cost_set_id,m.cost_set_version,m.cost_set_sha256)
        =(common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256,
          common.horizon_id,common.evaluation_version,common.cost_cutoff_at,
          common.cost_set_id,common.cost_set_version,common.cost_set_sha256);
    SELECT c.* INTO STRICT cost_cut FROM dayu_platform.model_cost_knowledge_cuts c
    WHERE (c.tenant_id,c.cost_knowledge_cut_id,c.cost_knowledge_cut_version,c.cost_knowledge_cut_sha256)
        =(cost.tenant_id,cost.cost_knowledge_cut_id,cost.cost_knowledge_cut_version,cost.cost_knowledge_cut_sha256);
    SELECT e.* INTO STRICT cost_entry FROM dayu_platform.model_cost_set_entries e
    WHERE (e.tenant_id,e.cost_set_id,e.cost_set_version)=(cost.tenant_id,cost.cost_set_id,cost.cost_set_version);

    source.tenant_id:=p_tenant;
    source.experiment_id:=p_experiment;
    source.experiment_version:=p_experiment_version;
    source.experiment_config_sha256:=p_experiment_hash;
    source.outcome_snapshot_id:=p_snapshot;
    source.outcome_snapshot_version:=p_snapshot_version;
    source.outcome_snapshot_sha256:=p_snapshot_hash;
    source.frozen_experiment:=CASE WHEN first_capture THEN experiment ELSE retained.frozen_experiment END;
    source.sealed_boundary:=common;
    source.sealed_cost_set:=cost;
    source.sealed_cost_entry:=cost_entry;
    source.cost_knowledge_cut:=cost_cut;
    source.evaluated_at:=CASE WHEN first_capture THEN clock_timestamp() ELSE retained.evaluated_at END;
    source.transition_source_manifest_sha256:=dayu_platform._buy_veto_evaluation_manifest_v1(common,held.member,o11.checkpoints);
    IF (isfinite(source.evaluated_at) AND source.evaluated_at>=common.sealed_at) IS NOT TRUE
       OR ((source.frozen_experiment).state='FROZEN'
           AND (source.frozen_experiment).row_version BETWEEN 1 AND 9223372036854775806) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    expected_unit:=held.member;
    expected_unit.unit_state:='EVALUATED';
    expected_unit.row_version:=4;
    expected_unit.last_transition_source_kind:='OUTCOME_COMPLETION';
    expected_unit.transition_source_manifest_sha256:=source.transition_source_manifest_sha256;
    expected_unit.evaluated_at:=source.evaluated_at;
    expected_experiment:=source.frozen_experiment;
    expected_experiment.state:='EVALUATED';
    expected_experiment.row_version:=expected_experiment.row_version+1;
    IF NOT first_capture THEN
        IF retained IS DISTINCT FROM source OR unit IS DISTINCT FROM expected_unit
           OR experiment IS DISTINCT FROM expected_experiment THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        RETURN experiment;
    END IF;

    UPDATE dayu_platform.quant_experiment_units u
    SET unit_state=expected_unit.unit_state,row_version=expected_unit.row_version,
        last_transition_source_kind=expected_unit.last_transition_source_kind,
        transition_source_manifest_sha256=expected_unit.transition_source_manifest_sha256,evaluated_at=expected_unit.evaluated_at
    WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.unit_id,u.unit_version)
        =(unit.tenant_id,unit.experiment_id,unit.experiment_version,unit.unit_id,unit.unit_version)
      AND u IS NOT DISTINCT FROM unit
    RETURNING u.* INTO STRICT written_unit;
    UPDATE dayu_platform.quant_experiments e
    SET state=expected_experiment.state,row_version=expected_experiment.row_version
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version)=(p_tenant,p_experiment,p_experiment_version)
      AND e IS NOT DISTINCT FROM experiment
    RETURNING e.* INTO STRICT written_experiment;
    IF written_unit IS DISTINCT FROM expected_unit OR written_experiment IS DISTINCT FROM expected_experiment THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    INSERT INTO dayu_outcome_held.buy_veto_evaluation_v1 SELECT (source).* RETURNING * INTO STRICT retained;
    IF retained IS DISTINCT FROM source THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    RETURN written_experiment;
EXCEPTION
    WHEN no_data_found OR too_many_rows THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    WHEN lock_not_available OR serialization_failure THEN
        RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='BUY_VETO_EVALUATION_RETRY';
END;
$body$;

-- 评估完成后按完整定位读回原 Q53。保留原 O33 封存入口的相位和锁边界。
CREATE FUNCTION dayu_platform.read_evaluated_buy_veto_outcome_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash character(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_hash character(64)
) RETURNS dayu_platform.common_outcome_snapshots
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE sealed dayu_platform.common_outcome_snapshots%ROWTYPE;
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    SELECT s.* INTO STRICT sealed
    FROM dayu_outcome_held.buy_veto_evaluation_v1 r
    JOIN dayu_platform.quant_experiments e USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
    JOIN dayu_platform.quant_experiment_units u USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
    JOIN dayu_platform.common_outcome_snapshots s USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
    JOIN dayu_outcome_held.buy_veto_stage_v1 h
      ON (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256,
          h.outcome_snapshot_id,h.outcome_snapshot_version,h.outcome_snapshot_sha256)
         =(r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,
           r.outcome_snapshot_id,r.outcome_snapshot_version,r.outcome_snapshot_sha256)
    WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,
           r.outcome_snapshot_id,r.outcome_snapshot_version,r.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash)
        AND (s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
            =(r.outcome_snapshot_id,r.outcome_snapshot_version,r.outcome_snapshot_sha256)
        AND (s.snapshot_state,s.row_version)=('SEALED',2) AND s IS NOT DISTINCT FROM r.sealed_boundary
        AND e IS NOT DISTINCT FROM jsonb_populate_record(r.frozen_experiment,
            jsonb_build_object('state','EVALUATED','row_version',(r.frozen_experiment).row_version+1))
        AND u IS NOT DISTINCT FROM jsonb_populate_record(h.member,jsonb_build_object(
            'unit_state','EVALUATED','row_version',4,'last_transition_source_kind','OUTCOME_COMPLETION',
            'transition_source_manifest_sha256',r.transition_source_manifest_sha256,'evaluated_at',r.evaluated_at))
        AND (e.frozen_materialized_unit_count,e.frozen_materialized_unit_manifest_root_sha256)
            =(s.materialized_unit_count,s.materialized_unit_manifest_root_sha256);
    RETURN sealed;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BUY_VETO_EVALUATION_SOURCE_INVALID';
END;
$body$;

ALTER FUNCTION dayu_platform._buy_veto_evaluation_manifest_v1(
    dayu_platform.common_outcome_snapshots,dayu_platform.quant_experiment_units,dayu_platform.unit_arm_continuation_checkpoints[])
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.stage_buy_veto_evaluation_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.read_evaluated_buy_veto_outcome_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._buy_veto_evaluation_manifest_v1(
    dayu_platform.common_outcome_snapshots,dayu_platform.quant_experiment_units,dayu_platform.unit_arm_continuation_checkpoints[]),
    dayu_platform.stage_buy_veto_evaluation_v1(uuid,uuid,bigint,character,uuid,bigint,character),
    dayu_platform.read_evaluated_buy_veto_outcome_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.stage_buy_veto_evaluation_v1(uuid,uuid,bigint,character,uuid,bigint,character),
    dayu_platform.read_evaluated_buy_veto_outcome_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    TO dayu_platform_system_executor;
GRANT UPDATE (evaluated_at) ON dayu_platform.quant_experiment_units TO dayu_platform_function_owner;
