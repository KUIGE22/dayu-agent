-- Q0 首笔 BUY 候选，按 C48 INITIAL 与 C_FIRST_TREATMENT 写入。
-- 仅私有 owner 写入真实原生行。调用者先确认受信 C0 发布；本函数校验持久 Q0 父链与 live claim。
GRANT SELECT (eligibility_disposition,ineligible_reason,eligibility_policy_version,eligibility_policy_sha256,
              eligibility_input_sha256,eligibility_receipt_id,eligibility_receipt_version,eligibility_receipt_sha256)
ON dayu_platform.baseline_allocation_lines TO dayu_platform_function_owner;

GRANT INSERT (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
              decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,
              candidate_id,security_id,arm_id,arm_code,portfolio_id,portfolio_version,portfolio_sha256,
              execution_window_id,checkpoint_id,checkpoint_version,state,supersession_version,
              checkpoint_sha256,row_version,created_at),
      UPDATE (state,checkpoint_sha256,row_version)
ON dayu_platform.unit_arm_continuation_checkpoints TO dayu_platform_function_owner;

-- 一条原生读取语句给出状态推进所用的完整来源。锁后用同一读取重新核对。
CREATE FUNCTION dayu_shadow_execution._read_buy_checkpoint_treatment_source_v1(p_tenant uuid,p_request uuid)
RETURNS TABLE (proposal_line dayu_platform.trade_proposal_lines,execution_window_id uuid,source_bytes text)
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp
SET row_security=on
SET TimeZone='UTC'
AS $source$
    SELECT pop.line,s.execution_window_id,pg_catalog.json_build_array(
        pop.proposal,pop.line,pop.risk,t,
        pg_catalog.json_build_array(b.policy_snapshot_id,b.policy_snapshot_version,b.policy_snapshot_sha256,
                                    b.state,b.expected_line_count),
        pg_catalog.json_build_array(m.line_ordinal,m.line_sha256,m.current_quantity,m.baseline_target_quantity,
                                    m.eligibility_disposition,m.ineligible_reason,m.eligibility_policy_version,
                                    m.eligibility_policy_sha256,m.eligibility_input_sha256,m.eligibility_receipt_id,
                                    m.eligibility_receipt_version,m.eligibility_receipt_sha256),
        pg_catalog.json_build_array(s.decision_slot_id,s.execution_window_id,s.slot_policy_sha256,s.slot_sha256)
    )::text
    FROM dayu_shadow_execution._read_single_buy_population_v1(p_tenant,p_request) AS pop
    CROSS JOIN LATERAL (SELECT (pop.line).*) AS l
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
    JOIN dayu_platform.quant_decision_slots AS s USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,arm_id,arm_code,
        unit_id,unit_version,unit_sha256,candidate_id,security_id
    )
    WHERE l.arm_code='Q0' AND b.state='SEALED' AND b.expected_line_count=1
      AND (m.line_ordinal,m.line_sha256)=(l.baseline_line_ordinal,l.baseline_line_sha256)
      AND m.eligibility_disposition='ELIGIBLE' AND m.ineligible_reason IS NULL
      AND ROW(t.eligibility_disposition,t.eligibility_policy_version,t.eligibility_policy_sha256,t.eligibility_input_sha256,
              t.eligibility_receipt_id,t.eligibility_receipt_version,t.eligibility_receipt_sha256)
          = ROW(m.eligibility_disposition,m.eligibility_policy_version,m.eligibility_policy_sha256,m.eligibility_input_sha256,
                m.eligibility_receipt_id,m.eligibility_receipt_version,m.eligibility_receipt_sha256)
      AND t.ineligible_reason IS NULL AND t.treatment_reason='BASELINE' AND l.treatment_reason='BASELINE'
      AND t.fallback_marker IS NULL AND t.closed_reason IS NULL
      AND t.primary_invocation_id IS NULL AND t.primary_invocation_version IS NULL AND t.primary_intent_sha256 IS NULL
      AND t.assessment_execution_evidence_id IS NULL AND t.evidence_version IS NULL AND t.evidence_sha256 IS NULL
      AND t.evidence_state IS NULL AND t.consumption_disposition IS NULL
      AND t.assessment_present IS NULL AND t.assessment_state IS NULL AND t.assessment_ref_sha256 IS NULL
      AND t.a1_binding_id IS NULL AND t.a1_binding_sha256 IS NULL
      AND t.a2_binding_id IS NULL AND t.a2_binding_sha256 IS NULL
      AND m.current_quantity=t.current_quantity AND t.current_quantity=l.current_quantity
      AND m.baseline_target_quantity=t.baseline_target_quantity
      AND t.baseline_target_quantity=l.baseline_target_quantity
      AND l.baseline_target_quantity=l.proposed_target_quantity
      AND t.treated_target_quantity=l.proposed_target_quantity;
$source$;

ALTER FUNCTION dayu_shadow_execution._read_buy_checkpoint_treatment_source_v1(uuid,uuid)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._read_buy_checkpoint_treatment_source_v1(uuid,uuid)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE FUNCTION dayu_shadow_execution._materialize_buy_treatment_checkpoint_v1(
    p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint,p_raw_lease_token text
) RETURNS dayu_platform.unit_arm_continuation_checkpoints
LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp
SET row_security=on
SET TimeZone='UTC'
AS $body$
DECLARE
    source record;
    reread_bytes text;
    source_line dayu_platform.trade_proposal_lines%ROWTYPE;
    before_row dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    expected dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    window_id uuid;
    source_identity json;
    invalid constant text := 'SHADOW_BUY_TREATMENT_CHECKPOINT_INVALID';
BEGIN
    IF pg_catalog.pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    PERFORM dayu_shadow_execution._admit_execution_claim_v1(
        p_tenant,p_request,p_job,p_attempt,p_fence,p_raw_lease_token);

    SELECT * INTO STRICT source
    FROM dayu_shadow_execution._read_buy_checkpoint_treatment_source_v1(p_tenant,p_request);
    source_line:=source.proposal_line;
    window_id:=source.execution_window_id;

    source_identity:=pg_catalog.json_build_object(
        'tenant_id',source_line.tenant_id,'experiment_id',source_line.experiment_id,
        'experiment_version',source_line.experiment_version,'experiment_config_sha256',source_line.experiment_config_sha256,
        'decision_batch_id',source_line.decision_batch_id,'decision_batch_version',source_line.decision_batch_version,
        'decision_batch_sha256',source_line.decision_batch_sha256,'unit_id',source_line.unit_id,
        'unit_version',source_line.unit_version,'unit_sha256',source_line.unit_sha256,'candidate_id',source_line.candidate_id,
        'security_id',source_line.security_id,'arm_id',source_line.arm_id,'arm_code',source_line.arm_code,
        'portfolio_id',source_line.portfolio_id,'portfolio_version',source_line.portfolio_version,
        'portfolio_sha256',source_line.portfolio_sha256,'execution_window_id',window_id);
    expected:=pg_catalog.json_populate_record(NULL::dayu_platform.unit_arm_continuation_checkpoints,source_identity);
    -- 候选身份域从完整业务键派生。状态、提案、租约及数据库时钟不进入 ID。
    expected.checkpoint_id:=dayu_platform._economic_uuid_v1_internal(
        pg_catalog.convert_to('DAYU_BUY_CONTINUATION_CHECKPOINT_V1','UTF8')||pg_catalog.decode('00','hex')||
        dayu_platform.encode_pg_retained_json_value_v1(source_identity,1));
    expected.checkpoint_version:=1;
    expected.supersession_version:=0;
    expected.state:='PENDING_ASSESSMENT';
    expected.row_version:=0;
    expected.created_at:=pg_catalog.clock_timestamp();
    expected.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(expected);

    -- 原 Q48 自然唯一键先解决缺行竞争，再锁定获胜行及全投影。冲突不会更新原行。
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

    SELECT q.* INTO STRICT before_row
    FROM dayu_platform.unit_arm_continuation_checkpoints AS q
    WHERE (q.tenant_id,q.checkpoint_id,q.checkpoint_version)=(p_tenant,expected.checkpoint_id,1)
    FOR UPDATE;

    expected.created_at:=before_row.created_at;
    IF (before_row.state,before_row.row_version)=('TREATMENT_TERMINAL',1) THEN
        expected.state:='TREATMENT_TERMINAL';
        expected.row_version:=1;
    ELSIF (before_row.state,before_row.row_version)=('PROPOSAL_INCLUDED',2) THEN
        expected.state:='PROPOSAL_INCLUDED';
        expected.row_version:=2;
    END IF;
    expected.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(expected);
    IF before_row IS DISTINCT FROM expected THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;

    PERFORM dayu_shadow_execution._admit_execution_claim_v1(
        p_tenant,p_request,p_job,p_attempt,p_fence,p_raw_lease_token);
    SELECT current_source.source_bytes INTO STRICT reread_bytes
    FROM dayu_shadow_execution._read_buy_checkpoint_treatment_source_v1(p_tenant,p_request) AS current_source;
    IF reread_bytes IS DISTINCT FROM source.source_bytes THEN
        RAISE EXCEPTION USING ERRCODE='40001', MESSAGE='SHADOW_BUY_TREATMENT_SOURCE_CHANGED';
    END IF;
    IF before_row.state<>'PENDING_ASSESSMENT' THEN
        RETURN before_row;
    END IF;

    -- C_FIRST_TREATMENT。Q0 无 consumption，保留原初始列及 owner 时钟。
    expected.state:='TREATMENT_TERMINAL';
    expected.row_version:=1;
    expected.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(expected);
    UPDATE dayu_platform.unit_arm_continuation_checkpoints AS q
    SET state=expected.state,row_version=expected.row_version,checkpoint_sha256=expected.checkpoint_sha256
    WHERE (q.tenant_id,q.checkpoint_id,q.checkpoint_version,q.state,q.row_version,q.checkpoint_sha256)
        = (p_tenant,before_row.checkpoint_id,before_row.checkpoint_version,
           before_row.state,before_row.row_version,before_row.checkpoint_sha256)
    RETURNING q.* INTO STRICT before_row;
    IF before_row IS DISTINCT FROM expected THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;
    RETURN before_row;
EXCEPTION WHEN no_data_found OR too_many_rows OR unique_violation THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._materialize_buy_treatment_checkpoint_v1(uuid,uuid,uuid,uuid,bigint,text)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._materialize_buy_treatment_checkpoint_v1(uuid,uuid,uuid,uuid,bigint,text)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
