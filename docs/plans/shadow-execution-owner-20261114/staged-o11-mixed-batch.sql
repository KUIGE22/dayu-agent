-- 封存混合批次原生终态。沿用原 O11 事件、投影、CAS 和三个原生效果验证器。
DO $install$
DECLARE
    slot_writer constant regprocedure :=
        'dayu_platform._stage_o11_buy_veto_slot_v1(dayu_platform.quant_decision_slots,dayu_platform.unit_arm_continuation_checkpoints,timestamptz,boolean)'::regprocedure;
    predecessor pg_proc;
    installed pg_proc;
    successor text;
BEGIN
    SELECT * INTO STRICT predecessor FROM pg_proc WHERE oid=slot_writer;
    IF current_user<>session_user OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=session_user AND rolsuper)
       OR predecessor.proowner<>'dayu_platform_function_owner'::regrole OR predecessor.prosecdef
       OR encode(sha256(convert_to(predecessor.prosrc,'UTF8')),'hex')
           <> '07d9474b36d442151a898445e6526898e805c0c2f00eba2dbd23dd7ea4019a4b' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='O11_MIXED_SLOT_INSTALL_CONFLICT';
    END IF;
    successor:=replace(predecessor.prosrc,
        $before$(p_slot.arm_code,p_checkpoint.state) NOT IN (('Q0','SETTLED'),('A1','NO_EFFECT_CLOSED'),('A2','NO_EFFECT_CLOSED'))$before$,
        $after$((p_slot.arm_code IN ('Q0','A1','A2') AND p_checkpoint.state='SETTLED')
            OR (p_slot.arm_code IN ('A1','A2') AND p_checkpoint.state='NO_EFFECT_CLOSED')) IS NOT TRUE$after$);
    successor:=replace(successor,
        $before$CASE WHEN p_slot.arm_code='Q0' THEN 'TREATMENT_TERMINAL' ELSE 'NO_TRADE' END$before$,
        $after$CASE WHEN p_checkpoint.state='SETTLED' THEN 'TREATMENT_TERMINAL' ELSE 'NO_TRADE' END$after$);
    EXECUTE replace(pg_get_functiondef(slot_writer),predecessor.prosrc,successor);
    SELECT * INTO STRICT installed FROM pg_proc WHERE oid=slot_writer;
    IF installed.prosrc IS DISTINCT FROM successor
       OR (to_jsonb(installed)-'prosrc') IS DISTINCT FROM (to_jsonb(predecessor)-'prosrc') THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='O11_MIXED_SLOT_INSTALL_CONFLICT';
    END IF;
END;
$install$;

CREATE TABLE dayu_o11_stage.mixed_batch_v1 (
    tenant_id uuid NOT NULL,experiment_id uuid NOT NULL,experiment_version bigint NOT NULL,
    experiment_config_sha256 char(64) NOT NULL,decision_batch_id uuid NOT NULL,
    decision_batch_version bigint NOT NULL,decision_batch_sha256 char(64) NOT NULL,
    slot_root_sha256 char(64) NOT NULL,unit_root_sha256 char(64) NOT NULL,
    checkpoints dayu_platform.unit_arm_continuation_checkpoints[] NOT NULL,
    ineligible_manifest jsonb NOT NULL,recorded_at timestamptz NOT NULL,
    PRIMARY KEY (tenant_id,decision_batch_id,decision_batch_version),
    FOREIGN KEY (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256)
    REFERENCES dayu_platform.quant_decision_batches (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256) MATCH FULL,
    CHECK (cardinality(checkpoints)>0 AND jsonb_typeof(ineligible_manifest)='array' AND isfinite(recorded_at))
);
ALTER TABLE dayu_o11_stage.mixed_batch_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_o11_stage.mixed_batch_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY mixed_batch_owner_v1 ON dayu_o11_stage.mixed_batch_v1 TO dayu_platform_function_owner
    USING (tenant_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)
    WITH CHECK (tenant_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid);
GRANT SELECT,INSERT ON dayu_o11_stage.mixed_batch_v1 TO dayu_platform_function_owner;
CREATE TRIGGER mixed_batch_no_change_v1 BEFORE UPDATE OR DELETE ON dayu_o11_stage.mixed_batch_v1
    FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER mixed_batch_no_truncate_v1 BEFORE TRUNCATE ON dayu_o11_stage.mixed_batch_v1
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_o11_stage.mixed_batch_v1 ENABLE ALWAYS TRIGGER mixed_batch_no_change_v1;
ALTER TABLE dayu_o11_stage.mixed_batch_v1 ENABLE ALWAYS TRIGGER mixed_batch_no_truncate_v1;

CREATE FUNCTION dayu_shadow_execution._read_mixed_o11_checkpoint_v1(p_slot dayu_platform.quant_decision_slots)
RETURNS dayu_platform.unit_arm_continuation_checkpoints
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    checkpoint dayu_platform.unit_arm_continuation_checkpoints;
    effect dayu_platform.execution_effect_bundles;
    risk dayu_platform.risk_verdicts;
    treatment dayu_platform.treatment_lines;
    proven record;
    anchor dayu_platform.shadow_projection_receipts;
    invalid constant text:='O11_MIXED_CHECKPOINT_INVALID';
BEGIN
    SELECT q.* INTO STRICT checkpoint FROM dayu_platform.unit_arm_continuation_checkpoints q
    WHERE (q.tenant_id,q.experiment_id,q.experiment_version,q.experiment_config_sha256,
           q.decision_batch_id,q.decision_batch_version,q.decision_batch_sha256,q.unit_id,q.unit_version,
           q.unit_sha256,q.candidate_id,q.security_id,q.arm_id,q.arm_code,q.execution_window_id)
        =(p_slot.tenant_id,p_slot.experiment_id,p_slot.experiment_version,p_slot.experiment_config_sha256,
          p_slot.decision_batch_id,p_slot.decision_batch_version,p_slot.decision_batch_sha256,p_slot.unit_id,p_slot.unit_version,
          p_slot.unit_sha256,p_slot.candidate_id,p_slot.security_id,p_slot.arm_id,p_slot.arm_code,p_slot.execution_window_id)
    FOR UPDATE NOWAIT;
    IF (checkpoint.state IN ('SETTLED','NO_EFFECT_CLOSED') AND isfinite(checkpoint.closed_at)
        AND checkpoint.failure_code IS NULL AND checkpoint.supersession_version=0
        AND checkpoint.checkpoint_sha256=dayu_platform._normal_settlement_q048_hash_v1_internal(checkpoint)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT v.* INTO STRICT risk FROM dayu_platform.risk_verdicts v
    WHERE (v.tenant_id,v.experiment_id,v.experiment_version,v.experiment_config_sha256,
           v.decision_batch_id,v.decision_batch_version,v.decision_batch_sha256,v.unit_id,v.unit_version,
           v.unit_sha256,v.candidate_id,v.security_id,v.arm_id,v.arm_code,v.portfolio_id,v.portfolio_version,v.portfolio_sha256)
        =(checkpoint.tenant_id,checkpoint.experiment_id,checkpoint.experiment_version,checkpoint.experiment_config_sha256,
          checkpoint.decision_batch_id,checkpoint.decision_batch_version,checkpoint.decision_batch_sha256,
          checkpoint.unit_id,checkpoint.unit_version,checkpoint.unit_sha256,checkpoint.candidate_id,checkpoint.security_id,
          checkpoint.arm_id,checkpoint.arm_code,checkpoint.portfolio_id,checkpoint.portfolio_version,checkpoint.portfolio_sha256);
    SELECT t.* INTO STRICT treatment FROM dayu_platform.treatment_lines t
    WHERE (t.tenant_id,t.treatment_line_id,t.treatment_line_version,t.treatment_line_sha256)
        =(risk.tenant_id,risk.treatment_line_id,risk.treatment_line_version,risk.treatment_line_sha256);
    IF (checkpoint.assessment_execution_evidence_id,checkpoint.evidence_version,checkpoint.evidence_sha256,
        checkpoint.consumption_disposition) IS DISTINCT FROM
       (treatment.assessment_execution_evidence_id,treatment.evidence_version,treatment.evidence_sha256,
        treatment.consumption_disposition) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    IF checkpoint.state='NO_EFFECT_CLOSED' THEN
        IF (checkpoint.arm_code,treatment.treatment_reason,risk.accepted_delta_quantity)
            IS DISTINCT FROM ('A2','CAP',0::numeric) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        -- 锁定后继经济头。CAP 原写入路径只接受开仓头 1，此处仅可读回同一旧操作。
        PERFORM 1 FROM dayu_platform.shadow_portfolios p
        WHERE (p.tenant_id,p.portfolio_id,p.portfolio_version,p.portfolio_sha256)
             =(checkpoint.tenant_id,checkpoint.portfolio_id,checkpoint.portfolio_version,checkpoint.portfolio_sha256)
          AND p.head_economic_commit_ordinal>2 FOR UPDATE NOWAIT;
        IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        SELECT * INTO STRICT proven FROM dayu_shadow_execution._commit_peer_no_effect_v1(
            risk.tenant_id,risk.proposal_id,risk.proposal_version,risk.proposal_sha256,risk.proposal_line_ordinal,
            risk.proposal_line_sha256,risk.risk_verdict_id,risk.verdict_sha256);
        IF proven.checkpoint IS DISTINCT FROM checkpoint THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        RETURN checkpoint;
    END IF;

    SELECT * INTO STRICT proven FROM dayu_platform._read_staged_o27_execution_member_v1(
        risk.tenant_id,risk.proposal_id,risk.proposal_version,risk.proposal_sha256,risk.proposal_line_ordinal,
        risk.proposal_line_sha256,risk.risk_verdict_id,risk.verdict_sha256,
        CASE WHEN risk.accepted_delta_quantity>0 THEN 'BUY' ELSE 'SELL' END);
    IF proven.risk IS DISTINCT FROM risk THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    SELECT e.* INTO STRICT effect FROM dayu_platform.execution_effect_bundles e
    WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256,
           e.effect_kind,e.effect_ordinal,e.risk_verdict_id,e.verdict_sha256)
        =(checkpoint.tenant_id,checkpoint.last_effect_bundle_id,checkpoint.last_effect_bundle_version,
          checkpoint.last_effect_bundle_sha256,checkpoint.last_effect_kind,checkpoint.last_effect_ordinal,
          risk.risk_verdict_id,risk.verdict_sha256)
      AND (e.portfolio_id,e.portfolio_version,e.portfolio_sha256,e.unit_id,e.unit_version,e.unit_sha256,
           e.execution_window_id)=(checkpoint.portfolio_id,checkpoint.portfolio_version,checkpoint.portfolio_sha256,
           checkpoint.unit_id,checkpoint.unit_version,checkpoint.unit_sha256,checkpoint.execution_window_id);
    IF (effect.effect_kind=CASE WHEN risk.accepted_delta_quantity>0 THEN 'SETTLEMENT' ELSE 'FILL' END
        AND checkpoint.closed_at=effect.created_at
        AND effect.effect_bundle_sha256=dayu_platform._economic_hash_v1_internal('DAYU_EFFECT_BUNDLE_SOURCE_V1',
            convert_to(dayu_platform._economic_q066_hash_json_v1_internal(effect),'UTF8'))
        AND effect.child_manifest_root_sha256=dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_CHILD_MANIFEST_V2',effect.child_manifest_bytes)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT a.* INTO STRICT anchor FROM dayu_platform.shadow_projection_receipts a
    WHERE (a.tenant_id,a.portfolio_id,a.portfolio_version,a.portfolio_sha256,a.subject_kind,
           a.authority_commit_ordinal,a.authority_manifest_root_sha256,a.authority_commit_sha256,
           a.economic_operation_kind,a.economic_operation_key_sha256,a.created_at)
        =(effect.tenant_id,effect.portfolio_id,effect.portfolio_version,effect.portfolio_sha256,'ECONOMIC_COMMIT',
          effect.economic_commit_ordinal,effect.economic_manifest_root_sha256,effect.economic_commit_sha256,
          effect.effect_kind,effect.effect_key_sha256,effect.created_at);
    IF dayu_platform._outcome_cut_q74_valid_v1(anchor) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF effect.effect_kind='SETTLEMENT' THEN
        PERFORM dayu_shadow_execution._verify_outcome_buy_settlement_v2(checkpoint,effect);
    ELSE
        PERFORM dayu_shadow_execution._verify_outcome_sell_t0_v2(checkpoint,effect);
    END IF;
    RETURN checkpoint;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform.stage_o11_mixed_batch_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash char(64),
    p_batch uuid,p_batch_version bigint,p_batch_hash char(64)
) RETURNS SETOF dayu_platform.quant_decision_disposition_projections
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    population record;
    batch dayu_platform.quant_decision_batches;
    unit dayu_platform.quant_experiment_units;
    slots dayu_platform.quant_decision_slots[];
    seal dayu_o11_stage.mixed_batch_v1;
    checkpoints dayu_platform.unit_arm_continuation_checkpoints[]:=ARRAY[]::dayu_platform.unit_arm_continuation_checkpoints[];
    ineligible jsonb:='[]'::jsonb;
    first_capture boolean;
    ordinal integer;
    invalid constant text:='O11_MIXED_BATCH_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    SELECT * INTO STRICT population FROM dayu_platform._read_staged_c13_population_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash,true);
    batch:=population.batch;
    slots:=population.slots;
    IF batch.eligible_unit_count<2 OR batch.ineligible_unit_count<1 OR batch.ineligible_finalization_state<>'SEALED' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOREACH unit IN ARRAY population.members LOOP
        IF unit.eligibility_result='INELIGIBLE' THEN
            ineligible:=ineligible||jsonb_build_array(jsonb_build_array(unit.unit_ordinal,unit.unit_sha256,
                dayu_platform._ineligible_unit_checkpoint_manifest_v1(unit,batch)));
        END IF;
    END LOOP;
    FOR ordinal IN 1..cardinality(slots) LOOP
        checkpoints:=array_append(checkpoints,dayu_shadow_execution._read_mixed_o11_checkpoint_v1(slots[ordinal]));
    END LOOP;
    SELECT s.* INTO seal FROM dayu_o11_stage.mixed_batch_v1 s
    WHERE (s.tenant_id,s.decision_batch_id,s.decision_batch_version)=(p_tenant,p_batch,p_batch_version);
    first_capture:=NOT FOUND;
    IF first_capture THEN
        IF (batch.input_state,batch.input_row_version,batch.execution_state,batch.execution_row_version)
            IS DISTINCT FROM ('INPUT_COMPLETE',1::bigint,'OPEN',0::bigint) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        seal:=ROW(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_batch,p_batch_version,p_batch_hash,
            batch.slot_manifest_root_sha256,batch.unit_manifest_root_sha256,checkpoints,ineligible,clock_timestamp());
    ELSIF (seal.experiment_id,seal.experiment_version,seal.experiment_config_sha256,seal.decision_batch_sha256,
            seal.slot_root_sha256,seal.unit_root_sha256,seal.checkpoints,seal.ineligible_manifest,
            batch.input_state,batch.input_row_version,batch.execution_state,batch.execution_row_version,
            batch.sealed_at,batch.execution_closed_at,batch.execution_failure_code)
        IS DISTINCT FROM (p_experiment,p_experiment_version,p_experiment_hash,p_batch_hash,
            batch.slot_manifest_root_sha256,batch.unit_manifest_root_sha256,checkpoints,ineligible,
            'FROZEN',2::bigint,'ALL_SLOTS_TERMINAL',1::bigint,seal.recorded_at,seal.recorded_at,NULL) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    FOR ordinal IN 1..cardinality(slots) LOOP
        RETURN NEXT dayu_platform._stage_o11_buy_veto_slot_v1(
            slots[ordinal],seal.checkpoints[ordinal],seal.recorded_at,first_capture);
    END LOOP;
    IF 3::bigint*batch.expected_slot_count IS DISTINCT FROM (
        SELECT count(*) FROM dayu_platform.quant_decision_disposition_events e
        WHERE (e.tenant_id,e.decision_batch_id,e.decision_batch_version)=(p_tenant,p_batch,p_batch_version))
       OR batch.expected_slot_count::bigint IS DISTINCT FROM (
        SELECT count(*) FROM dayu_platform.quant_decision_disposition_projections p
        WHERE (p.tenant_id,p.decision_batch_id,p.decision_batch_version)=(p_tenant,p_batch,p_batch_version)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF first_capture THEN
        UPDATE dayu_platform.quant_decision_batches b
        SET execution_state='ALL_SLOTS_TERMINAL',execution_row_version=1,execution_closed_at=seal.recorded_at
        WHERE b.tenant_id=p_tenant AND b.decision_batch_id=p_batch AND b.decision_batch_version=p_batch_version
          AND b IS NOT DISTINCT FROM batch
        RETURNING b.* INTO STRICT batch;
        UPDATE dayu_platform.quant_decision_batches b
        SET input_state='FROZEN',input_row_version=2,sealed_at=seal.recorded_at
        WHERE b.tenant_id=p_tenant AND b.decision_batch_id=p_batch AND b.decision_batch_version=p_batch_version
          AND b IS NOT DISTINCT FROM batch
        RETURNING b.* INTO STRICT batch;
        INSERT INTO dayu_o11_stage.mixed_batch_v1 SELECT (seal).*;
    END IF;
    RETURN;
EXCEPTION
    WHEN lock_not_available THEN RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='O11_MIXED_CHECKPOINT_LOCKED';
    WHEN no_data_found OR too_many_rows THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._read_mixed_o11_checkpoint_v1(dayu_platform.quant_decision_slots)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.stage_o11_mixed_batch_v1(uuid,uuid,bigint,character,uuid,bigint,character)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._read_mixed_o11_checkpoint_v1(dayu_platform.quant_decision_slots),
    dayu_platform.stage_o11_mixed_batch_v1(uuid,uuid,bigint,character,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.stage_o11_mixed_batch_v1(uuid,uuid,bigint,character,uuid,bigint,character)
TO dayu_platform_system_executor;
