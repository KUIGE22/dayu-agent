-- Q0 SELL ADMISSION uses the same native initial Q48 and transitions as BUY.
-- The protected caller holds the original Job and advisory slot locks, and rechecks
-- the live claim after this function's row locks. Committed admission replay skips it.
GRANT SELECT (side) ON dayu_platform.baseline_allocation_lines TO dayu_platform_function_owner;
GRANT INSERT (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
              decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,
              candidate_id,security_id,arm_id,arm_code,portfolio_id,portfolio_version,portfolio_sha256,
              execution_window_id,checkpoint_id,checkpoint_version,state,supersession_version,
              checkpoint_sha256,row_version,created_at), UPDATE (state,checkpoint_sha256,row_version)
ON dayu_platform.unit_arm_continuation_checkpoints TO dayu_platform_function_owner;

CREATE FUNCTION dayu_shadow_execution._read_sell_checkpoint_treatment_v1(p_tenant uuid,p_request uuid)
RETURNS TABLE (proposal_line dayu_platform.trade_proposal_lines,execution_window_id uuid,source_bytes text)
LANGUAGE sql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $source$
    SELECT s.proposal_line,s.execution_window_id,pg_catalog.json_build_array(
               s.risk,s.proposal_line,s.decision_slot_id,s.execution_window_id,s.cash_account_id,
               s.reference_price_minor,t,b.state,b.expected_line_count,u.unit_state,
               m.eligibility_policy_sha256,m.eligibility_receipt_sha256)::text
    FROM dayu_shadow_execution._read_single_sell_admission_source_v1(p_tenant,p_request) AS s
    CROSS JOIN LATERAL (SELECT (s.proposal_line).*) AS l
    JOIN dayu_platform.treatment_lines AS t USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,arm_id,arm_code,
        portfolio_id,portfolio_version,portfolio_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id,
        baseline_allocation_batch_id,baseline_version,baseline_sha256,baseline_line_ordinal,baseline_line_sha256,
        treatment_line_id,treatment_line_version,treatment_line_sha256
    )
    JOIN dayu_platform.baseline_allocation_batches AS b USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,arm_id,arm_code,
        portfolio_id,portfolio_version,portfolio_sha256,baseline_allocation_batch_id,baseline_version,baseline_sha256
    )
    JOIN dayu_platform.baseline_allocation_lines AS m USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,arm_id,arm_code,
        portfolio_id,portfolio_version,portfolio_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id,
        baseline_allocation_batch_id,baseline_version,baseline_sha256
    )
    JOIN dayu_platform.quant_experiment_units AS u USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,
        candidate_id,security_id
    )
    WHERE l.tenant_id=p_tenant AND l.arm_code='Q0' AND l.line_disposition='ACTIONABLE'
      AND l.line_ordinal=0 AND (s.risk).verdict='ACCEPT'
      AND (s.risk).accepted_delta_quantity=l.proposed_target_quantity-l.current_quantity
      AND (s.risk).accepted_delta_quantity<0
      AND (s.risk).accepted_target_quantity=l.proposed_target_quantity AND (s.risk).current_quantity=l.current_quantity
      AND b.state='SEALED' AND b.expected_line_count=1
      AND (m.line_ordinal,m.line_sha256)=(l.baseline_line_ordinal,l.baseline_line_sha256)
      AND m.side='SELL' AND m.reference_price_minor=s.reference_price_minor
      AND u.unit_state IN ('ELIGIBLE','DECIDED','OUTCOME_PENDING') AND u.eligibility_result='ELIGIBLE'
      AND u.ineligible_reason IS NULL AND t.ineligible_reason IS NULL AND m.ineligible_reason IS NULL
      AND (u.policy_snapshot_id,u.policy_snapshot_version,u.policy_snapshot_sha256)
           =(b.policy_snapshot_id,b.policy_snapshot_version,b.policy_snapshot_sha256)
      AND (t.eligibility_disposition,t.eligibility_policy_version,t.eligibility_policy_sha256,t.eligibility_input_sha256,
           t.eligibility_receipt_id,t.eligibility_receipt_version,t.eligibility_receipt_sha256)
           =(u.eligibility_result,u.eligibility_policy_version,u.eligibility_policy_sha256,u.eligibility_input_sha256,
             u.eligibility_receipt_id,u.eligibility_receipt_version,u.eligibility_receipt_sha256)
      AND (m.eligibility_disposition,m.eligibility_policy_version,m.eligibility_policy_sha256,m.eligibility_input_sha256,
           m.eligibility_receipt_id,m.eligibility_receipt_version,m.eligibility_receipt_sha256)
           =(u.eligibility_result,u.eligibility_policy_version,u.eligibility_policy_sha256,u.eligibility_input_sha256,
             u.eligibility_receipt_id,u.eligibility_receipt_version,u.eligibility_receipt_sha256)
      AND t.treatment_reason='BASELINE' AND l.treatment_reason='BASELINE'
      AND t.fallback_marker IS NULL AND t.closed_reason IS NULL
      AND t.primary_invocation_id IS NULL AND t.primary_invocation_version IS NULL AND t.primary_intent_sha256 IS NULL
      AND t.assessment_execution_evidence_id IS NULL AND t.evidence_version IS NULL AND t.evidence_sha256 IS NULL
      AND t.evidence_state IS NULL AND t.consumption_disposition IS NULL
      AND t.assessment_present IS NULL AND t.assessment_state IS NULL AND t.assessment_ref_sha256 IS NULL
      AND t.a1_binding_id IS NULL AND t.a1_binding_sha256 IS NULL AND t.a2_binding_id IS NULL AND t.a2_binding_sha256 IS NULL
      AND m.current_quantity=t.current_quantity AND t.current_quantity=l.current_quantity
      AND m.baseline_target_quantity=t.baseline_target_quantity AND t.baseline_target_quantity=l.baseline_target_quantity
      AND t.treated_target_quantity=l.proposed_target_quantity AND l.baseline_target_quantity=l.proposed_target_quantity;
$source$;

CREATE FUNCTION dayu_shadow_execution._materialize_sell_proposal_checkpoint_v1(p_tenant uuid,p_request uuid)
RETURNS dayu_platform.unit_arm_continuation_checkpoints
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    source record;
    source_line dayu_platform.trade_proposal_lines;
    actual dayu_platform.unit_arm_continuation_checkpoints;
    expected dayu_platform.unit_arm_continuation_checkpoints;
    identity json;
    reread_bytes text;
    invalid constant text:='SHADOW_SELL_PROPOSAL_CHECKPOINT_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR p_tenant IS NULL OR p_request IS NULL
       OR pg_catalog.current_setting('app.tenant_id',true) IS DISTINCT FROM p_tenant::text
       OR pg_catalog.pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF pg_catalog.current_setting('session_replication_role')<>'origin'
       OR NOT pg_catalog.row_security_active('dayu_platform.unit_arm_continuation_checkpoints'::pg_catalog.regclass)
       OR NOT EXISTS (
           SELECT 1 FROM pg_catalog.pg_trigger g JOIN pg_catalog.pg_proc p ON p.oid=g.tgfoid
           WHERE g.tgrelid='dayu_platform.unit_arm_continuation_checkpoints'::pg_catalog.regclass
             AND NOT g.tgisinternal AND g.tgenabled IN ('O','A') AND g.tgtype IN (19,27)
             AND g.tgqual IS NULL AND g.tgnargs=0 AND g.tgattr::text=''
             AND p.oid=pg_catalog.to_regprocedure('dayu_platform.guard_q048_storage_v1()')
             AND p.proowner='dayu_platform_function_owner'::pg_catalog.regrole
             AND p.prosecdef AND p.provolatile='v' AND p.proparallel='u'
             AND p.proconfig=ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']
             AND pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc,'UTF8')),'hex')
                 ='0fe1b749cd09a801cdbe7153b3f054c9e8bada65cc8c35f26ba37a5cdebf56db'
        ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_SELL_PROPOSAL_CHECKPOINT_GUARD_INVALID';
    END IF;

    SELECT * INTO STRICT source FROM dayu_shadow_execution._read_sell_checkpoint_treatment_v1(p_tenant,p_request);
    source_line:=source.proposal_line;
    identity:=pg_catalog.json_build_object(
        'tenant_id',source_line.tenant_id,'experiment_id',source_line.experiment_id,
        'experiment_version',source_line.experiment_version,'experiment_config_sha256',source_line.experiment_config_sha256,
        'decision_batch_id',source_line.decision_batch_id,'decision_batch_version',source_line.decision_batch_version,
        'decision_batch_sha256',source_line.decision_batch_sha256,'unit_id',source_line.unit_id,
        'unit_version',source_line.unit_version,'unit_sha256',source_line.unit_sha256,'candidate_id',source_line.candidate_id,
        'security_id',source_line.security_id,'arm_id',source_line.arm_id,'arm_code',source_line.arm_code,
        'portfolio_id',source_line.portfolio_id,'portfolio_version',source_line.portfolio_version,
        'portfolio_sha256',source_line.portfolio_sha256,'execution_window_id',source.execution_window_id);
    expected:=pg_catalog.json_populate_record(NULL::dayu_platform.unit_arm_continuation_checkpoints,identity);
    -- The BUY domain is already the deployed identity for this shared Q48 slot.
    expected.checkpoint_id:=dayu_platform._economic_uuid_v1_internal(
        pg_catalog.convert_to('DAYU_BUY_CONTINUATION_CHECKPOINT_V1','UTF8')||pg_catalog.decode('00','hex')||
        dayu_platform.encode_pg_retained_json_value_v1(identity,1));
    expected.checkpoint_version:=1;
    expected.supersession_version:=0;
    expected.state:='PENDING_ASSESSMENT';
    expected.row_version:=0;
    expected.created_at:=pg_catalog.clock_timestamp();
    expected.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(expected);

    INSERT INTO dayu_platform.unit_arm_continuation_checkpoints (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,decision_batch_id,decision_batch_version,
        decision_batch_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id,arm_id,arm_code,
        portfolio_id,portfolio_version,portfolio_sha256,execution_window_id,checkpoint_id,checkpoint_version,
        state,supersession_version,checkpoint_sha256,row_version,created_at
    ) VALUES (
        expected.tenant_id,expected.experiment_id,expected.experiment_version,expected.experiment_config_sha256,
        expected.decision_batch_id,expected.decision_batch_version,expected.decision_batch_sha256,
        expected.unit_id,expected.unit_version,expected.unit_sha256,expected.candidate_id,expected.security_id,
        expected.arm_id,expected.arm_code,expected.portfolio_id,expected.portfolio_version,expected.portfolio_sha256,
        expected.execution_window_id,expected.checkpoint_id,expected.checkpoint_version,expected.state,
        expected.supersession_version,expected.checkpoint_sha256,expected.row_version,expected.created_at
    ) ON CONFLICT ON CONSTRAINT uq_checkpoint_unit_arm_portfolio DO NOTHING;

    SELECT c.* INTO STRICT actual FROM dayu_platform.unit_arm_continuation_checkpoints c
    WHERE (c.tenant_id,c.checkpoint_id,c.checkpoint_version)=(p_tenant,expected.checkpoint_id,expected.checkpoint_version)
    FOR UPDATE;
    IF ((actual.state,actual.row_version) IN (('PENDING_ASSESSMENT',0),('TREATMENT_TERMINAL',1),('PROPOSAL_INCLUDED',2)))
       IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    expected.created_at:=actual.created_at;
    expected.state:=actual.state;
    expected.row_version:=actual.row_version;
    expected.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(expected);
    IF actual IS DISTINCT FROM expected THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT s.source_bytes INTO STRICT reread_bytes
    FROM dayu_shadow_execution._read_sell_checkpoint_treatment_v1(p_tenant,p_request) s;
    IF reread_bytes IS DISTINCT FROM source.source_bytes THEN
        RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='SHADOW_SELL_CHECKPOINT_SOURCE_CHANGED';
    END IF;
    WHILE actual.row_version<2 LOOP
        expected.state:=CASE actual.state WHEN 'PENDING_ASSESSMENT' THEN 'TREATMENT_TERMINAL' ELSE 'PROPOSAL_INCLUDED' END;
        expected.row_version:=actual.row_version+1;
        expected.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(expected);
        UPDATE dayu_platform.unit_arm_continuation_checkpoints c
        SET state=expected.state,row_version=expected.row_version,checkpoint_sha256=expected.checkpoint_sha256
        WHERE (c.tenant_id,c.checkpoint_id,c.checkpoint_version,c.state,c.row_version,c.checkpoint_sha256)
              =(actual.tenant_id,actual.checkpoint_id,actual.checkpoint_version,actual.state,
                actual.row_version,actual.checkpoint_sha256)
        RETURNING c.* INTO STRICT actual;
        IF actual IS DISTINCT FROM expected THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END LOOP;
    RETURN actual;
EXCEPTION WHEN no_data_found OR too_many_rows OR unique_violation THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._read_sell_checkpoint_treatment_v1(uuid,uuid) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._materialize_sell_proposal_checkpoint_v1(uuid,uuid) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._read_sell_checkpoint_treatment_v1(uuid,uuid),
    dayu_shadow_execution._materialize_sell_proposal_checkpoint_v1(uuid,uuid)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
