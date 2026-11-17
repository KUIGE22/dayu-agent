-- 封存混合批次原生终态。沿用原 O11 事件、投影、CAS 和三个原生效果验证器。
CREATE FUNCTION dayu_platform._mixed_closed_fallback_marker_v1(
    p_cp dayu_platform.unit_arm_continuation_checkpoints
) RETURNS text LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    t dayu_platform.treatment_lines;
    invalid constant text:='MIXED_FALLBACK_TREATMENT_INVALID';
BEGIN
    IF p_cp.arm_code NOT IN ('A1','A2') OR p_cp.state<>'SETTLED' THEN
        RETURN NULL;
    END IF;
    SELECT tr.* INTO STRICT t
    FROM dayu_platform.execution_effect_bundles e
    JOIN dayu_platform.risk_verdicts r USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,decision_batch_id,decision_batch_version,
        decision_batch_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id,arm_id,arm_code,
        portfolio_id,portfolio_version,portfolio_sha256,proposal_id,proposal_version,proposal_sha256,risk_verdict_id,verdict_sha256)
    JOIN dayu_platform.treatment_lines tr USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,decision_batch_id,decision_batch_version,
        decision_batch_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id,arm_id,arm_code,
        portfolio_id,portfolio_version,portfolio_sha256,treatment_line_id,treatment_line_version,treatment_line_sha256)
    WHERE (e.tenant_id,e.portfolio_id,e.portfolio_version,e.portfolio_sha256,e.unit_id,e.unit_version,e.unit_sha256,
           e.arm_id,e.arm_code,e.execution_window_id,e.execution_effect_bundle_id,e.effect_bundle_version,
           e.effect_bundle_sha256,e.effect_kind,e.effect_ordinal,e.created_at)
        =(p_cp.tenant_id,p_cp.portfolio_id,p_cp.portfolio_version,p_cp.portfolio_sha256,p_cp.unit_id,p_cp.unit_version,
          p_cp.unit_sha256,p_cp.arm_id,p_cp.arm_code,p_cp.execution_window_id,p_cp.last_effect_bundle_id,
          p_cp.last_effect_bundle_version,p_cp.last_effect_bundle_sha256,p_cp.last_effect_kind,p_cp.last_effect_ordinal,p_cp.closed_at)
      AND e.effect_kind IN ('FILL','SETTLEMENT') AND tr.created_at<=p_cp.closed_at;
    IF t.treatment_reason<>'FALLBACK' THEN
        RETURN NULL;
    END IF;
    IF (t.eligibility_disposition='ELIGIBLE'
        AND t.fallback_marker=t.evidence_state
        AND t.evidence_state IN ('ABSTAINED','OUTPUT_REJECTED','NO_USABLE_RESULT')
        AND t.treated_target_quantity=t.baseline_target_quantity AND t.closed_reason IS NULL
        AND t.consumption_disposition='USABLE' AND p_cp.consumption_disposition='USABLE'
        AND (t.assessment_execution_evidence_id,t.evidence_version,t.evidence_sha256)
             =(p_cp.assessment_execution_evidence_id,p_cp.evidence_version,p_cp.evidence_sha256)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN t.fallback_marker;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_platform._mixed_closed_fallback_marker_v1(dayu_platform.unit_arm_continuation_checkpoints)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._mixed_closed_fallback_marker_v1(dayu_platform.unit_arm_continuation_checkpoints)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT UPDATE (fallback_code,closed_reason) ON dayu_platform.quant_decision_disposition_projections TO dayu_platform_function_owner;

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
    successor:=replace(successor,$before$    first_decision text;$before$,
        $after$    first_decision text;
    fallback_marker text;
    cancelled boolean;$after$);
    successor:=replace(successor,
        $before$    first_decision:=CASE WHEN p_slot.arm_code='Q0' THEN 'TREATMENT_TERMINAL' ELSE 'NO_TRADE' END;$before$,
        $after$    fallback_marker:=dayu_platform._mixed_closed_fallback_marker_v1(p_checkpoint);
    cancelled:=(p_checkpoint.state,p_checkpoint.consumption_disposition)
        IS NOT DISTINCT FROM ('NO_EFFECT_CLOSED','AUDIT_ONLY_CANCELLED');
    first_decision:=CASE WHEN cancelled THEN 'CANCELLED' WHEN fallback_marker IS NOT NULL THEN 'FALLBACK'
        WHEN p_checkpoint.state='SETTLED' THEN 'TREATMENT_TERMINAL' ELSE 'NO_TRADE' END;$after$);
    successor:=replace(successor,$before$                'from_disposition',coalesce(prior_projection.disposition,'PENDING'),$before$,
        $after$                'from_disposition',coalesce(prior_projection.disposition,'PENDING'),
                'fallback_code',CASE WHEN ordinal=1 THEN fallback_marker END,
                'closed_reason',CASE WHEN ordinal=1 AND cancelled THEN 'CANCEL_REQUESTED' END,$after$);
    successor:=replace(successor,$before$                    closed_at=new_projection.closed_at,projection_sha256=new_projection.projection_sha256$before$,
        $after$                    closed_at=new_projection.closed_at,fallback_code=new_projection.fallback_code,
                    closed_reason=new_projection.closed_reason,projection_sha256=new_projection.projection_sha256$after$);
    IF encode(sha256(convert_to(successor,'UTF8')),'hex')<>'fee640fea698505680bd45eabb9d311c0207e01c73c07927354c16c4443daa32' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='O11_MIXED_SLOT_INSTALL_CONFLICT';
    END IF;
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

-- 已取消槽沿封存 Q41/Q65 和独立 Q48 取证。此读回不获取经济头锁、不写行。
CREATE FUNCTION dayu_platform._assert_mixed_cancelled_checkpoint_v1(
    p_batch dayu_platform.quant_decision_batches,p_slot dayu_platform.quant_decision_slots,
    p_checkpoint dayu_platform.unit_arm_continuation_checkpoints
) RETURNS void LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    proposal dayu_platform.trade_proposals;
    checked record;
    line dayu_platform.trade_proposal_lines;
    treatment dayu_platform.treatment_lines;
    invalid constant text:='O11_MIXED_CANCELLED_CHECKPOINT_INVALID';
BEGIN
    SELECT p.* INTO STRICT proposal FROM dayu_platform.trade_proposals p
    WHERE (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,
           p.decision_batch_id,p.decision_batch_version,p.decision_batch_sha256,p.arm_id,p.arm_code,
           p.proposal_id,p.proposal_version,p.proposal_sha256,p.state,p.row_version)
        =(p_slot.tenant_id,p_slot.experiment_id,p_slot.experiment_version,p_slot.experiment_config_sha256,
          p_slot.decision_batch_id,p_slot.decision_batch_version,p_slot.decision_batch_sha256,p_slot.arm_id,p_slot.arm_code,
          p_checkpoint.proposal_id,p_checkpoint.proposal_version,p_checkpoint.proposal_sha256,'SEALED',1)
      AND p.arm_code IN ('A1','A2') AND p.cancelled_count>0;
    IF (p_batch.ineligible_finalization_state='SEALED'
        AND p_batch.ineligible_finalized_at>=proposal.sealed_at
        AND isfinite(p_checkpoint.created_at) AND p_checkpoint.created_at>=p_batch.ineligible_finalized_at
        AND p_checkpoint.proposal_line_ordinal>=0
        AND p_checkpoint.proposal_line_ordinal<proposal.expected_line_count) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT * INTO STRICT checked FROM dayu_platform._assert_staged_o26_prefix_v1(p_batch,proposal);
    line:=(checked.stored_lines)[p_checkpoint.proposal_line_ordinal+1];
    IF (line.line_disposition,line.treatment_reason,line.closed_reason,line.proposed_target_quantity,
        line.unit_id,line.unit_version,line.unit_sha256,line.candidate_id,line.security_id)
       IS DISTINCT FROM ('CANCELLED','CANCELLED','CANCEL_REQUESTED',line.current_quantity,
                         p_slot.unit_id,p_slot.unit_version,p_slot.unit_sha256,p_slot.candidate_id,p_slot.security_id) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT t.* INTO STRICT treatment FROM dayu_platform.treatment_lines t
    WHERE (t.tenant_id,t.treatment_line_id,t.treatment_line_version,t.treatment_line_sha256)
        =(line.tenant_id,line.treatment_line_id,line.treatment_line_version,line.treatment_line_sha256)
      AND (t.eligibility_disposition,t.evidence_state,t.consumption_disposition,t.assessment_present)
        =('ELIGIBLE','NO_USABLE_RESULT','AUDIT_ONLY_CANCELLED',false);
    IF p_checkpoint IS DISTINCT FROM dayu_platform._project_staged_cancelled_q48_v1(
           line,p_slot,treatment,p_checkpoint.created_at)
       OR dayu_platform._staged_cancelled_effect_absent_v1(line,p_slot.execution_window_id) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_platform._assert_mixed_cancelled_checkpoint_v1(dayu_platform.quant_decision_batches,
    dayu_platform.quant_decision_slots,dayu_platform.unit_arm_continuation_checkpoints) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._assert_mixed_cancelled_checkpoint_v1(dayu_platform.quant_decision_batches,
    dayu_platform.quant_decision_slots,dayu_platform.unit_arm_continuation_checkpoints)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE FUNCTION dayu_shadow_execution._read_mixed_o11_checkpoint_v1(
    p_batch dayu_platform.quant_decision_batches,p_slot dayu_platform.quant_decision_slots)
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
    IF (checkpoint.state,checkpoint.consumption_disposition)=('NO_EFFECT_CLOSED','AUDIT_ONLY_CANCELLED') THEN
        PERFORM dayu_platform._assert_mixed_cancelled_checkpoint_v1(p_batch,p_slot,checkpoint);
        RETURN checkpoint;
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
        -- 锁定当前或后继经济头。CAP 首写只接受开仓头 1，已到序号 2 时仍须重验原回执。
        PERFORM 1 FROM dayu_platform.shadow_portfolios p
        WHERE (p.tenant_id,p.portfolio_id,p.portfolio_version,p.portfolio_sha256)
             =(checkpoint.tenant_id,checkpoint.portfolio_id,checkpoint.portfolio_version,checkpoint.portfolio_sha256)
          AND p.head_economic_commit_ordinal>=2 FOR UPDATE NOWAIT;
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
        checkpoints:=array_append(checkpoints,dayu_shadow_execution._read_mixed_o11_checkpoint_v1(batch,slots[ordinal]));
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

ALTER FUNCTION dayu_shadow_execution._read_mixed_o11_checkpoint_v1(dayu_platform.quant_decision_batches,dayu_platform.quant_decision_slots)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.stage_o11_mixed_batch_v1(uuid,uuid,bigint,character,uuid,bigint,character)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._read_mixed_o11_checkpoint_v1(dayu_platform.quant_decision_batches,dayu_platform.quant_decision_slots),
    dayu_platform.stage_o11_mixed_batch_v1(uuid,uuid,bigint,character,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.stage_o11_mixed_batch_v1(uuid,uuid,bigint,character,uuid,bigint,character)
TO dayu_platform_system_executor;
