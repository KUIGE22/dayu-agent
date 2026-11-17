-- 取消研究从封存 Q41 收口，按原物理 Q48 边推进，无准入或经济写入。
CREATE FUNCTION dayu_platform._project_staged_cancelled_q48_v1(
    p_line dayu_platform.trade_proposal_lines,p_slot dayu_platform.quant_decision_slots,
    p_treatment dayu_platform.treatment_lines,p_stamp timestamptz
) RETURNS dayu_platform.unit_arm_continuation_checkpoints
LANGUAGE plpgsql IMMUTABLE STRICT SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET TimeZone='UTC'
AS $body$
DECLARE
    expected dayu_platform.unit_arm_continuation_checkpoints;
BEGIN
    expected:=jsonb_populate_record(NULL::dayu_platform.unit_arm_continuation_checkpoints,
        to_jsonb(p_line)||jsonb_build_object(
            'proposal_line_ordinal',p_line.line_ordinal,'proposal_line_sha256',p_line.line_sha256,
            'assessment_execution_evidence_id',p_treatment.assessment_execution_evidence_id,
            'evidence_version',p_treatment.evidence_version,'evidence_sha256',p_treatment.evidence_sha256,
            'execution_window_id',p_slot.execution_window_id,'checkpoint_version',1,'supersession_version',0,
            'state','NO_EFFECT_CLOSED','consumption_disposition',p_treatment.consumption_disposition,
            'row_version',3,'created_at',p_stamp,'closed_at',p_stamp));
    expected.checkpoint_id:=dayu_platform._economic_uuid_v1_internal(dayu_platform.encode_pg_retained_json_value_v1(
        json_build_array('DAYU_O28_CANCELLED_CHECKPOINT_ID_V1',p_line.tenant_id,p_slot.decision_slot_id,p_slot.slot_sha256,
                         p_line.portfolio_id,p_line.portfolio_version,p_line.portfolio_sha256),1));
    expected.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(expected);
    RETURN expected;
END;
$body$;

CREATE FUNCTION dayu_platform._staged_cancelled_effect_absent_v1(
    p_line dayu_platform.trade_proposal_lines,p_window uuid
) RETURNS boolean LANGUAGE sql STABLE STRICT SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
    SELECT NOT EXISTS (
        SELECT 1 FROM dayu_platform.risk_verdicts r
        WHERE (r.tenant_id,r.proposal_id,r.proposal_version,r.proposal_line_ordinal)
            =(p_line.tenant_id,p_line.proposal_id,p_line.proposal_version,p_line.line_ordinal)
    ) AND NOT EXISTS (
        SELECT 1 FROM dayu_platform.execution_effect_bundles e
        WHERE (e.tenant_id,e.portfolio_id,e.portfolio_version,e.security_id,e.execution_window_id)
            =(p_line.tenant_id,p_line.portfolio_id,p_line.portfolio_version,p_line.security_id,p_window)
    )
$body$;

ALTER FUNCTION dayu_platform._project_staged_cancelled_q48_v1(dayu_platform.trade_proposal_lines,
    dayu_platform.quant_decision_slots,dayu_platform.treatment_lines,timestamptz) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._staged_cancelled_effect_absent_v1(dayu_platform.trade_proposal_lines,uuid)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._project_staged_cancelled_q48_v1(dayu_platform.trade_proposal_lines,
    dayu_platform.quant_decision_slots,dayu_platform.treatment_lines,timestamptz),
    dayu_platform._staged_cancelled_effect_absent_v1(dayu_platform.trade_proposal_lines,uuid)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE FUNCTION dayu_platform.close_staged_cancelled_no_effect_v1(
    p_tenant uuid,p_proposal uuid,p_version bigint,p_proposal_sha character,p_ordinal integer,p_line_sha character
) RETURNS dayu_platform.unit_arm_continuation_checkpoints
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    proposal dayu_platform.trade_proposals;
    population record;
    batch dayu_platform.quant_decision_batches;
    checked record;
    line dayu_platform.trade_proposal_lines;
    slot dayu_platform.quant_decision_slots;
    treatment dayu_platform.treatment_lines;
    expected dayu_platform.unit_arm_continuation_checkpoints;
    retained dayu_platform.unit_arm_continuation_checkpoints;
    stamp timestamptz;
    step record;
    invalid constant text:='CANCELLED_NO_EFFECT_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='CANCELLED_CHECKPOINT_REQUIRES_REPEATABLE_READ';
    END IF;
    IF current_setting('session_replication_role')<>'origin' OR NOT EXISTS (
        SELECT 1 FROM pg_trigger t JOIN pg_proc p ON p.oid=t.tgfoid
        WHERE t.tgrelid='dayu_platform.unit_arm_continuation_checkpoints'::regclass
          AND t.tgname='tr_q048_storage_v1' AND t.tgtype=27 AND t.tgenabled='A' AND NOT t.tgisinternal
          AND t.tgqual IS NULL AND t.tgnargs=0 AND t.tgparentid=0 AND t.tgconstraint=0
          AND p.oid=to_regprocedure('dayu_platform.guard_q048_storage_v1()')
          AND p.proowner=current_user::regrole AND p.prosecdef AND p.provolatile='v'
          AND p.proconfig=ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']
          AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex') IN (
              '0fe1b749cd09a801cdbe7153b3f054c9e8bada65cc8c35f26ba37a5cdebf56db',
              'cfd7cf4020d36df0c710d7c662333082fee4dbcff9f98cb1797dd4960710f568')
    ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='CANCELLED_CHECKPOINT_GUARD_INVALID';
    END IF;

    SELECT p.* INTO STRICT proposal FROM dayu_platform.trade_proposals p
    WHERE (p.tenant_id,p.proposal_id,p.proposal_version,p.proposal_sha256,p.state,p.row_version)
        =(p_tenant,p_proposal,p_version,p_proposal_sha,'SEALED',1)
      AND p.arm_code IN ('A1','A2') AND p.cancelled_count>0;
    -- 保留原 Q10→Q13→Q12 锁顺序，接着取与准入共用的 Q15 组合锁。
    SELECT * INTO STRICT population FROM dayu_platform._read_staged_c13_population_v1(
        p_tenant,proposal.experiment_id,proposal.experiment_version,proposal.experiment_config_sha256,
        proposal.decision_batch_id,proposal.decision_batch_version,proposal.decision_batch_sha256,true);
    batch:=population.batch;
    IF (batch.ineligible_finalization_state='SEALED' AND isfinite(batch.ineligible_finalized_at)
        AND batch.ineligible_finalized_at>=proposal.sealed_at
        AND p_ordinal>=0 AND p_ordinal<proposal.expected_line_count) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT * INTO STRICT checked FROM dayu_platform._assert_staged_o26_prefix_v1(batch,proposal);
    line:=(checked.stored_lines)[p_ordinal+1];
    IF (line.line_ordinal,line.line_sha256,line.line_disposition,line.treatment_reason,line.closed_reason,
        line.proposed_target_quantity) IS DISTINCT FROM
       (p_ordinal,p_line_sha,'CANCELLED','CANCELLED','CANCEL_REQUESTED',line.current_quantity) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT s.* INTO STRICT slot FROM unnest(population.slots::dayu_platform.quant_decision_slots[]) s
    WHERE (s.unit_id,s.unit_version,s.unit_sha256,s.candidate_id,s.security_id,s.arm_id,s.arm_code)
        =(line.unit_id,line.unit_version,line.unit_sha256,line.candidate_id,line.security_id,line.arm_id,line.arm_code);
    -- O26 已从原 Q39 与 Q23 重算这份 Q65；只取该提案行绑定的完整证据。
    SELECT t.* INTO STRICT treatment FROM dayu_platform.treatment_lines t
    WHERE (t.tenant_id,t.treatment_line_id,t.treatment_line_version,t.treatment_line_sha256)
        =(line.tenant_id,line.treatment_line_id,line.treatment_line_version,line.treatment_line_sha256)
      AND (t.eligibility_disposition,t.evidence_state,t.consumption_disposition,t.assessment_present)
        =('ELIGIBLE','NO_USABLE_RESULT','AUDIT_ONLY_CANCELLED',false);
    PERFORM 1 FROM dayu_platform.shadow_portfolios p
    WHERE (p.tenant_id,p.portfolio_id,p.portfolio_version,p.portfolio_sha256,p.arm_id,p.arm_code)
        =(line.tenant_id,line.portfolio_id,line.portfolio_version,line.portfolio_sha256,line.arm_id,line.arm_code)
    FOR UPDATE;
    IF NOT FOUND OR dayu_platform._staged_cancelled_effect_absent_v1(line,slot.execution_window_id) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT q.* INTO retained FROM dayu_platform.unit_arm_continuation_checkpoints q
    WHERE (q.tenant_id,q.experiment_id,q.experiment_version,q.experiment_config_sha256,
           q.decision_batch_id,q.decision_batch_version,q.decision_batch_sha256,q.unit_id,q.unit_version,q.unit_sha256,
           q.candidate_id,q.security_id,q.arm_id,q.arm_code,q.portfolio_id,q.portfolio_version,q.portfolio_sha256,q.execution_window_id)
        =(line.tenant_id,line.experiment_id,line.experiment_version,line.experiment_config_sha256,
          line.decision_batch_id,line.decision_batch_version,line.decision_batch_sha256,line.unit_id,line.unit_version,line.unit_sha256,
          line.candidate_id,line.security_id,line.arm_id,line.arm_code,line.portfolio_id,line.portfolio_version,line.portfolio_sha256,
          slot.execution_window_id)
    FOR UPDATE;
    stamp:=coalesce(retained.created_at,clock_timestamp());
    IF (isfinite(stamp) AND stamp>=batch.ineligible_finalized_at
        AND (retained.checkpoint_id IS NOT NULL OR (batch.input_state,batch.execution_state)=('INPUT_COMPLETE','OPEN'))) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    expected:=dayu_platform._project_staged_cancelled_q48_v1(line,slot,treatment,stamp);
    IF retained.checkpoint_id IS NOT NULL THEN
        IF retained IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        RETURN retained;
    END IF;
    -- C_FIRST_TREATMENT → C_PROPOSAL_READY → C_NO_EFFECT，由原 Q48 物理守卫逐边验证。
    retained:=expected;
    retained.state:='PENDING_ASSESSMENT';
    retained.consumption_disposition:=NULL;
    retained.closed_at:=NULL;
    retained.row_version:=0;
    retained.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(retained);
    INSERT INTO dayu_platform.unit_arm_continuation_checkpoints SELECT (retained).*;
    FOR step IN SELECT * FROM (VALUES (1,'TREATMENT_TERMINAL'),(2,'PROPOSAL_INCLUDED'),(3,'NO_EFFECT_CLOSED'))
        AS edge(version,state) ORDER BY version LOOP
        retained:=expected;
        retained.state:=step.state;
        retained.row_version:=step.version;
        retained.closed_at:=CASE WHEN step.version=3 THEN stamp END;
        retained.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(retained);
        UPDATE dayu_platform.unit_arm_continuation_checkpoints q
        SET state=retained.state,row_version=retained.row_version,closed_at=retained.closed_at,
            consumption_disposition=retained.consumption_disposition,checkpoint_sha256=retained.checkpoint_sha256
        WHERE (q.tenant_id,q.checkpoint_id,q.checkpoint_version,q.row_version)
            =(p_tenant,expected.checkpoint_id,1,step.version-1)
        RETURNING q.* INTO STRICT retained;
    END LOOP;
    IF retained IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    RETURN retained;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN serialization_failure OR lock_not_available OR unique_violation THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='CANCELLED_CHECKPOINT_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform.close_staged_cancelled_no_effect_v1(uuid,uuid,bigint,character,integer,character)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform.close_staged_cancelled_no_effect_v1(uuid,uuid,bigint,character,integer,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.close_staged_cancelled_no_effect_v1(uuid,uuid,bigint,character,integer,character)
TO dayu_platform_system_executor;
GRANT SELECT,INSERT ON dayu_platform.unit_arm_continuation_checkpoints TO dayu_platform_function_owner;
GRANT UPDATE (state,row_version,closed_at,consumption_disposition,checkpoint_sha256)
ON dayu_platform.unit_arm_continuation_checkpoints TO dayu_platform_function_owner;
