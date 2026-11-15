-- 同事务封存单单元 BUY 与双 VETO 的 Q85、Q54/Q55 和原 V1 Q76。
-- 历史重放只使用已封存的 Q12/Q48 与截点，且重新读取每条物理结果。
DO $install$
BEGIN
    IF current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR to_regclass('dayu_o11_stage.buy_veto_batch_v1') IS NULL
       OR to_regclass('dayu_outcome_held.valuation_evidence_v1') IS NULL
       OR to_regprocedure('dayu_platform._read_o10_buy_veto_unit_v1(dayu_platform.quant_experiment_units)') IS NULL
       OR to_regprocedure('dayu_platform._plan_staged_cost_set_v1(dayu_platform.model_cost_knowledge_cuts)') IS NULL
       OR to_regprocedure('dayu_platform._assert_staged_o43_storage_v1()') IS NULL
       OR to_regprocedure('dayu_platform._staged_o43_cut_identity_v1(dayu_platform.model_cost_knowledge_cuts)') IS NULL
       OR to_regprocedure('dayu_platform._seal_common_outcome_cut_v1(uuid,uuid,bigint,character,uuid,bigint,character)') IS NULL
       OR to_regprocedure('dayu_platform._generate_held_lot_shadow_portfolio_snapshot_v1(uuid,uuid,bigint,character,uuid,bigint,character,character varying,character)') IS NULL
       OR to_regprocedure('dayu_platform._generate_held_lot_portfolio_outcome_v1(uuid,uuid,bigint,character,uuid,bigint,character,character varying,character)') IS NULL
       OR to_regprocedure('dayu_shadow_execution._observe_settled_checkpoint_at_cut_v1(uuid,uuid,bigint,character,character,uuid,bigint)') IS NULL
       OR to_regprocedure('dayu_shadow_execution._observe_no_effect_checkpoint_at_cut_v1(uuid,uuid,bigint,character,character,uuid,bigint)') IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='OUTCOME_HELD_BUY_VETO_INSTALL_CONFLICT';
    END IF;
END;
$install$;

CREATE TABLE dayu_outcome_held.buy_veto_stage_v1 (
    tenant_id uuid NOT NULL,experiment_id uuid NOT NULL,experiment_version bigint NOT NULL,
    experiment_config_sha256 character(64) NOT NULL,
    outcome_snapshot_id uuid NOT NULL,outcome_snapshot_version bigint NOT NULL,
    outcome_snapshot_sha256 character(64) NOT NULL,ledger_cut_manifest_root_sha256 character(64) NOT NULL,
    cut_transaction_snapshot_xid bigint NOT NULL,
    member dayu_platform.quant_experiment_units NOT NULL,
    PRIMARY KEY (tenant_id,outcome_snapshot_id,outcome_snapshot_version),
    FOREIGN KEY (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
    REFERENCES dayu_platform.common_outcome_snapshots
        (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
         outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256) MATCH FULL,
    CHECK (cut_transaction_snapshot_xid>0 AND ledger_cut_manifest_root_sha256 COLLATE "C"~'^[0-9a-f]{64}$')
);
ALTER TABLE dayu_outcome_held.buy_veto_stage_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_outcome_held.buy_veto_stage_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY held_buy_veto_stage_owner_v1 ON dayu_outcome_held.buy_veto_stage_v1 TO dayu_platform_function_owner
    USING (tenant_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)
    WITH CHECK (tenant_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid);
REVOKE ALL ON dayu_outcome_held.buy_veto_stage_v1
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT SELECT,INSERT ON dayu_outcome_held.buy_veto_stage_v1 TO dayu_platform_function_owner;
CREATE TRIGGER held_buy_veto_stage_no_change_v1 BEFORE UPDATE OR DELETE ON dayu_outcome_held.buy_veto_stage_v1
    FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER held_buy_veto_stage_no_truncate_v1 BEFORE TRUNCATE ON dayu_outcome_held.buy_veto_stage_v1
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_outcome_held.buy_veto_stage_v1 ENABLE ALWAYS TRIGGER held_buy_veto_stage_no_change_v1;
ALTER TABLE dayu_outcome_held.buy_veto_stage_v1 ENABLE ALWAYS TRIGGER held_buy_veto_stage_no_truncate_v1;

-- 重算原 O43 的费用人口、分摊和摘要，并将唯一 ACTUAL 行定位到该单元的 Q39。
CREATE FUNCTION dayu_platform._assert_held_buy_veto_cost_v1(
    p_common dayu_platform.common_outcome_snapshots,p_member dayu_platform.quant_experiment_units
) RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    cost dayu_platform.model_cost_sets%ROWTYPE;
    cut dayu_platform.model_cost_knowledge_cuts%ROWTYPE;
    expected dayu_platform.model_cost_sets%ROWTYPE;
    entries dayu_platform.model_cost_set_entries[];
    expected_entries dayu_platform.model_cost_set_entries[];
    allocation dayu_platform.model_cost_set_entries%ROWTYPE;
    planned record;
    binding record;
    invalid constant text:='OUTCOME_HELD_BUY_VETO_COST_INVALID';
BEGIN
    PERFORM dayu_platform._assert_staged_o43_storage_v1();
    SELECT s.* INTO STRICT cost FROM dayu_platform.model_cost_sets s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.horizon_id,s.evaluation_version,s.cost_cutoff_at,s.cost_set_id,s.cost_set_version,s.cost_set_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
          p_common.horizon_id,p_common.evaluation_version,p_common.cost_cutoff_at,
          p_common.cost_set_id,p_common.cost_set_version,p_common.cost_set_sha256);
    SELECT c.* INTO STRICT cut FROM dayu_platform.model_cost_knowledge_cuts c
    WHERE (c.tenant_id,c.cost_knowledge_cut_id,c.cost_knowledge_cut_version,c.cost_knowledge_cut_sha256)
        =(cost.tenant_id,cost.cost_knowledge_cut_id,cost.cost_knowledge_cut_version,cost.cost_knowledge_cut_sha256);
    IF cut IS DISTINCT FROM dayu_platform._staged_o43_cut_identity_v1(cut)
       OR (isfinite(cut.cost_cutoff_at) AND cut.cut_transaction_snapshot_xid>0) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT p.* INTO STRICT planned
    FROM dayu_platform._plan_staged_cost_set_v1(cut) p;
    expected:=planned.cost_set;
    expected_entries:=planned.entries;
    SELECT ARRAY(
        SELECT e FROM dayu_platform.model_cost_set_entries e
        WHERE (e.tenant_id,e.cost_set_id,e.cost_set_version)=(cost.tenant_id,cost.cost_set_id,cost.cost_set_version)
        ORDER BY e.entry_ordinal
    ) INTO entries;
    IF cost IS DISTINCT FROM expected OR entries IS DISTINCT FROM expected_entries
       OR (cost.state,cost.row_version,cost.expected_invocation_count,cost.expected_entry_count,cardinality(entries))
          IS DISTINCT FROM ('SEALED',1::bigint,1,1,1)
       OR (cost.total_effective_cost_minor>0 AND cost.sealed_at=cost.cost_cutoff_at
           AND cost.cost_cutoff_at<=p_common.as_of_at AND cost.cost_cutoff_at<=p_common.cutoff_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    allocation:=entries[1];
    SELECT b.invocation_id,b.invocation_version,b.intent_sha256 INTO STRICT binding
    FROM dayu_platform.unit_primary_treatment_bindings b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,b.decision_batch_id,
           b.decision_batch_version,b.decision_batch_sha256,b.unit_id,b.unit_version,b.unit_sha256,b.candidate_id,b.security_id)
        =(p_member.tenant_id,p_member.experiment_id,p_member.experiment_version,p_member.experiment_config_sha256,
          p_member.decision_batch_id,p_member.decision_batch_version,p_member.decision_batch_sha256,
          p_member.unit_id,p_member.unit_version,p_member.unit_sha256,p_member.candidate_id,p_member.security_id)
      AND b.assessment_present AND b.assessment_state='SEALED';
    IF (allocation.invocation_id,allocation.invocation_version,allocation.intent_sha256,allocation.entry_ordinal,
        allocation.recipient_kind,allocation.arm_recipient_arm_code,allocation.arm_weight_ppm,
        allocation.arm_allocated_minor,allocation.effective_minor,allocation.effective_cost_basis,allocation.billing_status)
       IS DISTINCT FROM
       (binding.invocation_id,binding.invocation_version,binding.intent_sha256,0,'ARM','Q0',1000000,
        cost.total_effective_cost_minor,cost.total_effective_cost_minor,'ACTUAL','MATCHED') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

-- 首次调用原 V1 观察者。重放用已封存的 Q48 和原身份编码重建完整 Q76。
CREATE FUNCTION dayu_platform._observe_held_buy_veto_checkpoint_v1(
    p_cut dayu_platform.common_outcome_ledger_cuts,p_checkpoint dayu_platform.unit_arm_continuation_checkpoints,
    p_first boolean
) RETURNS void
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    expected dayu_platform.unit_arm_checkpoint_observation_receipts%ROWTYPE;
    stored dayu_platform.unit_arm_checkpoint_observation_receipts%ROWTYPE;
    receipt_id uuid;
BEGIN
    receipt_id:=dayu_platform._economic_uuid_v1_internal(dayu_platform.encode_pg_retained_json_value_v1(
        json_build_array(CASE p_cut.arm_code WHEN 'Q0' THEN 'DAYU_SETTLED_CHECKPOINT_CUT_ID_V1'
                        ELSE 'DAYU_NO_EFFECT_CHECKPOINT_CUT_ID_V1' END,
            p_cut.tenant_id,p_cut.outcome_snapshot_id,p_cut.outcome_snapshot_version,p_cut.outcome_snapshot_sha256,
            p_cut.ledger_cut_sha256,p_checkpoint.checkpoint_id,p_checkpoint.checkpoint_version),1));
    expected:=ROW(p_checkpoint.tenant_id,p_checkpoint.experiment_id,p_checkpoint.experiment_version,
        p_checkpoint.experiment_config_sha256,p_checkpoint.decision_batch_id,p_checkpoint.decision_batch_version,
        p_checkpoint.decision_batch_sha256,p_checkpoint.unit_id,p_checkpoint.unit_version,p_checkpoint.unit_sha256,
        p_checkpoint.candidate_id,p_checkpoint.security_id,p_checkpoint.arm_id,p_checkpoint.arm_code,
        p_checkpoint.portfolio_id,p_checkpoint.portfolio_version,p_checkpoint.portfolio_sha256,
        p_checkpoint.execution_window_id,p_checkpoint.checkpoint_id,p_checkpoint.checkpoint_version,
        p_checkpoint.checkpoint_sha256,p_checkpoint.state,p_checkpoint.failure_code,p_checkpoint.row_version,
        receipt_id,1,NULL,p_cut.cut_observed_at,p_cut.cut_observed_at)::dayu_platform.unit_arm_checkpoint_observation_receipts;
    expected.observation_receipt_sha256:=dayu_shadow_execution._settled_observation_hash_v1(expected);
    IF NOT p_first THEN
        SELECT r.* INTO STRICT stored FROM dayu_platform.unit_arm_checkpoint_observation_receipts r
        WHERE (r.tenant_id,r.observation_receipt_id,r.observation_receipt_version)=(p_cut.tenant_id,receipt_id,1);
    ELSIF p_cut.arm_code='Q0' THEN
        stored:=dayu_shadow_execution._observe_settled_checkpoint_at_cut_v1(
            p_cut.tenant_id,p_cut.outcome_snapshot_id,p_cut.outcome_snapshot_version,p_cut.outcome_snapshot_sha256,
            p_cut.ledger_cut_sha256,p_checkpoint.checkpoint_id,p_checkpoint.checkpoint_version);
    ELSE
        stored:=dayu_shadow_execution._observe_no_effect_checkpoint_at_cut_v1(
            p_cut.tenant_id,p_cut.outcome_snapshot_id,p_cut.outcome_snapshot_version,p_cut.outcome_snapshot_sha256,
            p_cut.ledger_cut_sha256,p_checkpoint.checkpoint_id,p_checkpoint.checkpoint_version);
    END IF;
    IF stored IS DISTINCT FROM expected THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='OUTCOME_HELD_BUY_VETO_OBSERVATION_INVALID';
    END IF;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='OUTCOME_HELD_BUY_VETO_OBSERVATION_INVALID';
END;
$body$;

CREATE FUNCTION dayu_platform.stage_held_buy_veto_outcome_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash character(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_hash character(64)
) RETURNS SETOF dayu_platform.common_outcome_ledger_cuts
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    experiment dayu_platform.quant_experiments%ROWTYPE;
    retained dayu_outcome_held.buy_veto_stage_v1%ROWTYPE;
    outcome dayu_platform.portfolio_outcomes%ROWTYPE;
    member dayu_platform.quant_experiment_units%ROWTYPE;
    o11 dayu_o11_stage.buy_veto_batch_v1%ROWTYPE;
    cuts dayu_platform.common_outcome_ledger_cuts[];
    cut dayu_platform.common_outcome_ledger_cuts%ROWTYPE;
    checkpoint dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    live_checkpoint dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    first_capture boolean;
    arms constant text[]:=ARRAY['Q0','A1','A2'];
    i integer;
    invalid constant text:='OUTCOME_HELD_BUY_VETO_STAGE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('session_replication_role') IS DISTINCT FROM 'origin' THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    SELECT array_agg(c ORDER BY array_position(arms,c.arm_code::text)) INTO cuts
    FROM dayu_platform._seal_common_outcome_cut_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash) c;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash);
    SELECT e.* INTO STRICT experiment FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash);
    IF cardinality(cuts) IS DISTINCT FROM 3
       OR common.materialized_unit_count IS DISTINCT FROM 1
       OR (experiment.sealed_at<=common.cost_cutoff_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT r.* INTO retained FROM dayu_outcome_held.buy_veto_stage_v1 r
    WHERE (r.tenant_id,r.outcome_snapshot_id,r.outcome_snapshot_version)=(p_tenant,p_snapshot,p_snapshot_version);
    first_capture:=NOT FOUND;
    IF first_capture THEN
        IF (common.snapshot_state,common.row_version) IS DISTINCT FROM ('CUT_SEALED',1::bigint)
           OR (cuts[1]).cut_transaction_snapshot_xid IS DISTINCT FROM pg_current_xact_id_if_assigned()::text::bigint THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='OUTCOME_HELD_BUY_VETO_REQUIRES_ORIGINAL_CUT_TRANSACTION';
        END IF;
        SELECT u.* INTO STRICT member FROM dayu_platform.quant_experiment_units u
        WHERE (u.tenant_id,u.experiment_id,u.experiment_version)=(p_tenant,p_experiment,p_experiment_version)
        FOR UPDATE NOWAIT;
        IF common.materialized_unit_manifest_root_sha256 IS DISTINCT FROM
            dayu_platform.experiment_frozen_unit_population_root_v1(p_tenant,p_experiment,p_experiment_version) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    ELSE
        IF (retained.experiment_id,retained.experiment_version,retained.experiment_config_sha256,
            retained.outcome_snapshot_sha256,retained.ledger_cut_manifest_root_sha256,retained.cut_transaction_snapshot_xid)
           IS DISTINCT FROM (p_experiment,p_experiment_version,p_experiment_hash,p_snapshot_hash,
            common.ledger_cut_manifest_root_sha256,(cuts[1]).cut_transaction_snapshot_xid) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        member:=retained.member;
    END IF;
    IF (member.tenant_id,member.experiment_id,member.experiment_version,member.experiment_config_sha256,
        member.horizon_id,member.unit_ordinal,member.eligibility_result,member.unit_state,member.row_version)
       IS DISTINCT FROM (p_tenant,p_experiment,p_experiment_version,p_experiment_hash,
        common.horizon_id,0,'ELIGIBLE','OUTCOME_PENDING',3::bigint)
       OR member IS DISTINCT FROM dayu_platform._read_o10_buy_veto_unit_v1(member) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT b.* INTO STRICT o11 FROM dayu_o11_stage.buy_veto_batch_v1 b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256)
        =(member.tenant_id,member.experiment_id,member.experiment_version,member.experiment_config_sha256,
          member.decision_batch_id,member.decision_batch_version,member.decision_batch_sha256);
    IF cardinality(o11.checkpoints) IS DISTINCT FROM 3 OR (o11.recorded_at<=experiment.sealed_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._assert_held_buy_veto_cost_v1(common,member);

    FOR i IN 1..3 LOOP
        cut:=cuts[i];
        checkpoint:=o11.checkpoints[i];
        IF (cut.arm_code,cut.cut_transaction_snapshot_xid) IS DISTINCT FROM
              (arms[i],(cuts[1]).cut_transaction_snapshot_xid)
           OR (checkpoint.tenant_id,checkpoint.experiment_id,checkpoint.experiment_version,checkpoint.experiment_config_sha256,
               checkpoint.decision_batch_id,checkpoint.decision_batch_version,checkpoint.decision_batch_sha256,
               checkpoint.unit_id,checkpoint.unit_version,checkpoint.unit_sha256,checkpoint.candidate_id,checkpoint.security_id)
              IS DISTINCT FROM (member.tenant_id,member.experiment_id,member.experiment_version,member.experiment_config_sha256,
               member.decision_batch_id,member.decision_batch_version,member.decision_batch_sha256,
               member.unit_id,member.unit_version,member.unit_sha256,member.candidate_id,member.security_id)
           OR (checkpoint.arm_code,checkpoint.arm_id,checkpoint.portfolio_id,checkpoint.portfolio_version,checkpoint.portfolio_sha256)
              IS DISTINCT FROM (cut.arm_code,cut.arm_id,cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256)
           OR checkpoint.state IS DISTINCT FROM (CASE i WHEN 1 THEN 'SETTLED' ELSE 'NO_EFFECT_CLOSED' END)
           OR (isfinite(checkpoint.closed_at) AND checkpoint.closed_at<=o11.recorded_at
               AND checkpoint.closed_at<=common.as_of_at AND checkpoint.closed_at<=common.cutoff_at
               AND checkpoint.closed_at<=cut.cut_observed_at) IS NOT TRUE
           OR checkpoint.failure_code IS NOT NULL
           OR checkpoint.checkpoint_sha256 IS DISTINCT FROM dayu_platform._normal_settlement_q048_hash_v1_internal(checkpoint) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;

        IF first_capture THEN
            -- 原 O15 先锁 Q48 再锁 Q15。Q85 已持有 Q15，不能等待 Q48。
            SELECT x.* INTO STRICT live_checkpoint FROM dayu_platform.unit_arm_continuation_checkpoints x
            WHERE (x.tenant_id,x.checkpoint_id,x.checkpoint_version)
                =(checkpoint.tenant_id,checkpoint.checkpoint_id,checkpoint.checkpoint_version) FOR UPDATE NOWAIT;
            IF live_checkpoint IS DISTINCT FROM checkpoint THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
        ELSE
            SELECT o.* INTO STRICT outcome FROM dayu_platform.portfolio_outcomes o
            WHERE (o.tenant_id,o.experiment_id,o.experiment_version,o.experiment_config_sha256,o.outcome_snapshot_id,
                   o.outcome_snapshot_version,o.outcome_snapshot_sha256,o.arm_id,o.arm_code,
                   o.portfolio_id,o.portfolio_version,o.portfolio_sha256)
                =(cut.tenant_id,cut.experiment_id,cut.experiment_version,cut.experiment_config_sha256,cut.outcome_snapshot_id,
                  cut.outcome_snapshot_version,cut.outcome_snapshot_sha256,cut.arm_id,cut.arm_code,
                  cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256);
            IF NOT EXISTS (
                SELECT 1 FROM dayu_platform.shadow_portfolio_snapshots s
                WHERE (s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version,s.arm_id,s.arm_code,
                       s.portfolio_id,s.portfolio_version,s.portfolio_sha256,s.portfolio_snapshot_sha256)
                    =(cut.tenant_id,cut.outcome_snapshot_id,cut.outcome_snapshot_version,cut.arm_id,cut.arm_code,
                      cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256,outcome.portfolio_snapshot_sha256)
            ) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
        END IF;

        PERFORM dayu_platform._observe_held_buy_veto_checkpoint_v1(cut,checkpoint,first_capture);
        PERFORM dayu_platform._generate_held_lot_shadow_portfolio_snapshot_v1(
            p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash,
            cut.arm_code,cut.ledger_cut_sha256);
        PERFORM dayu_platform._generate_held_lot_portfolio_outcome_v1(
            p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash,
            cut.arm_code,cut.ledger_cut_sha256);
        RETURN NEXT cut;
    END LOOP;
    IF first_capture THEN
        INSERT INTO dayu_outcome_held.buy_veto_stage_v1 VALUES (
            p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash,
            common.ledger_cut_manifest_root_sha256,(cuts[1]).cut_transaction_snapshot_xid,member);
    END IF;
    RETURN;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN lock_not_available THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='OUTCOME_HELD_BUY_VETO_SOURCE_LOCKED';
END;
$body$;

ALTER FUNCTION dayu_platform._assert_held_buy_veto_cost_v1(
    dayu_platform.common_outcome_snapshots,dayu_platform.quant_experiment_units) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._observe_held_buy_veto_checkpoint_v1(
    dayu_platform.common_outcome_ledger_cuts,dayu_platform.unit_arm_continuation_checkpoints,boolean)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.stage_held_buy_veto_outcome_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._assert_held_buy_veto_cost_v1(
    dayu_platform.common_outcome_snapshots,dayu_platform.quant_experiment_units),
    dayu_platform._observe_held_buy_veto_checkpoint_v1(
        dayu_platform.common_outcome_ledger_cuts,dayu_platform.unit_arm_continuation_checkpoints,boolean),
    dayu_platform.stage_held_buy_veto_outcome_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.stage_held_buy_veto_outcome_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    TO dayu_platform_system_executor;
GRANT SELECT (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
    decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id,
    invocation_id,invocation_version,intent_sha256,assessment_present,assessment_state)
    ON dayu_platform.unit_primary_treatment_bindings TO dayu_platform_function_owner;
