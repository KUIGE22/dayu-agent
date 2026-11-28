-- 仅捕获首笔 BUY 的原生 Q48 前态。调用者先完成原 Job/slot 准入，再按原写入锁序复用该锁。
-- 依赖现有 owner 的 Q48 行锁权限；本文件不授予基表权限，也不写入检查点。
CREATE FUNCTION dayu_shadow_execution._capture_buy_admission_checkpoint_before_v1(
    p_line dayu_platform.trade_proposal_lines,
    p_risk dayu_platform.risk_verdicts,
    p_window uuid
) RETURNS TABLE (
    checkpoint dayu_platform.unit_arm_continuation_checkpoints,
    checkpoint_full_json text
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp
SET row_security=on
SET TimeZone='UTC'
AS $body$
DECLARE
    source record;
    invalid constant text := 'SHADOW_BUY_ADMISSION_CHECKPOINT_INVALID';
BEGIN
    IF p_line.tenant_id IS NULL OR p_line.tenant_id IS DISTINCT FROM
        NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid
       OR pg_catalog.pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;

    SELECT c.* INTO STRICT checkpoint
    FROM dayu_platform.unit_arm_continuation_checkpoints AS c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
           c.decision_batch_id,c.decision_batch_version,c.decision_batch_sha256,
           c.unit_id,c.unit_version,c.unit_sha256,c.candidate_id,c.security_id,
           c.arm_id,c.arm_code,c.portfolio_id,c.portfolio_version,c.portfolio_sha256,c.execution_window_id)
        = (p_line.tenant_id,p_line.experiment_id,p_line.experiment_version,p_line.experiment_config_sha256,
           p_line.decision_batch_id,p_line.decision_batch_version,p_line.decision_batch_sha256,
           p_line.unit_id,p_line.unit_version,p_line.unit_sha256,p_line.candidate_id,p_line.security_id,
           p_line.arm_id,p_line.arm_code,p_line.portfolio_id,p_line.portfolio_version,p_line.portfolio_sha256,p_window)
    FOR UPDATE;

    -- 普通 eligible 前态的 proposal 和经济父字段为空。提案归属由实际 Q40/Q41/Q42/Q65 证明。
    IF (checkpoint.state='PROPOSAL_INCLUDED' AND checkpoint.closed_at IS NULL AND checkpoint.failure_code IS NULL
        AND checkpoint.row_version>=2 AND checkpoint.row_version<9223372036854775807
        AND checkpoint.supersession_version=0
        AND checkpoint.proposal_id IS NULL AND checkpoint.eligibility_result IS NULL
        AND checkpoint.created_effect_bundle_id IS NULL AND checkpoint.last_effect_bundle_id IS NULL
        AND checkpoint.checkpoint_sha256=dayu_platform._normal_settlement_q048_hash_v1_internal(checkpoint)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;

    SELECT l AS line,r AS risk,t.assessment_execution_evidence_id,t.evidence_version,t.evidence_sha256,
           t.consumption_disposition
    INTO STRICT source
    FROM dayu_platform.trade_proposal_lines AS l
    JOIN dayu_platform.trade_proposals AS p USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,arm_id,arm_code,
        portfolio_id,portfolio_version,portfolio_sha256,proposal_id,proposal_version,proposal_sha256,
        baseline_allocation_batch_id,baseline_version,baseline_sha256
    )
    JOIN dayu_platform.risk_verdicts AS r USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,arm_id,arm_code,
        portfolio_id,portfolio_version,portfolio_sha256,proposal_id,proposal_version,proposal_sha256,
        unit_id,unit_version,unit_sha256,candidate_id,security_id,
        baseline_allocation_batch_id,baseline_version,baseline_sha256,baseline_line_ordinal,baseline_line_sha256,
        treatment_line_id,treatment_line_version,treatment_line_sha256
    )
    JOIN dayu_platform.treatment_lines AS t USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,arm_id,arm_code,
        portfolio_id,portfolio_version,portfolio_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id,
        baseline_allocation_batch_id,baseline_version,baseline_sha256,baseline_line_ordinal,baseline_line_sha256,
        treatment_line_id,treatment_line_version,treatment_line_sha256
    )
    JOIN dayu_platform.quant_decision_slots AS s USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,arm_id,arm_code,
        unit_id,unit_version,unit_sha256,candidate_id,security_id
    )
    WHERE (l.tenant_id,l.proposal_id,l.proposal_version,l.proposal_sha256,l.line_ordinal,l.line_sha256)
        = (p_line.tenant_id,p_line.proposal_id,p_line.proposal_version,p_line.proposal_sha256,
           p_line.line_ordinal,p_line.line_sha256)
      AND (r.proposal_line_ordinal,r.proposal_line_sha256)=(l.line_ordinal,l.line_sha256)
      AND p.state='SEALED' AND p.row_version=1 AND p.sealed_at IS NOT NULL AND p.expected_line_count=1
      AND l.line_ordinal=0 AND l.line_disposition='ACTIONABLE' AND r.verdict='ACCEPT' AND r.accepted_delta_quantity>0
      AND r.current_quantity=l.current_quantity AND r.accepted_target_quantity=l.proposed_target_quantity
      AND t.eligibility_disposition='ELIGIBLE' AND t.current_quantity=l.current_quantity
      AND t.baseline_target_quantity=l.baseline_target_quantity AND t.treated_target_quantity=l.proposed_target_quantity
      AND s.execution_window_id=p_window
      AND NOT EXISTS (
          SELECT 1 FROM dayu_platform.trade_proposal_lines AS extra
          WHERE (extra.tenant_id,extra.proposal_id,extra.proposal_version)
              = (l.tenant_id,l.proposal_id,l.proposal_version) AND extra.line_ordinal<>l.line_ordinal
      );

    IF source.line IS DISTINCT FROM p_line OR source.risk IS DISTINCT FROM p_risk
       OR (checkpoint.assessment_execution_evidence_id,checkpoint.evidence_version,checkpoint.evidence_sha256,
           checkpoint.consumption_disposition)
          IS DISTINCT FROM (source.assessment_execution_evidence_id,source.evidence_version,source.evidence_sha256,
                            source.consumption_disposition)
       OR ((checkpoint.arm_code='Q0' AND checkpoint.consumption_disposition IS NULL)
           OR (checkpoint.arm_code IN ('A1','A2') AND checkpoint.consumption_disposition='USABLE')) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;

    checkpoint_full_json:=dayu_platform._economic_q048_full_json_v1_internal(checkpoint);
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._capture_buy_admission_checkpoint_before_v1(
    dayu_platform.trade_proposal_lines,dayu_platform.risk_verdicts,uuid
) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._capture_buy_admission_checkpoint_before_v1(
    dayu_platform.trade_proposal_lines,dayu_platform.risk_verdicts,uuid
) FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
