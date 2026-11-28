-- C_PROPOSAL_READY 仅推进真实 TREATMENT_TERMINAL。调用者先完成原 Job/slot 准入及 C0 来源验证。
-- 依赖同事务私有 Q48 捕获及 owner 对 state/row_version/checkpoint_sha256 的既有写权限。
CREATE FUNCTION dayu_shadow_execution._advance_buy_checkpoint_proposal_ready_v1(
    p_before dayu_platform.unit_arm_continuation_checkpoints,
    p_line dayu_platform.trade_proposal_lines,
    p_risk dayu_platform.risk_verdicts
) RETURNS dayu_platform.unit_arm_continuation_checkpoints
LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp
SET row_security=on
SET TimeZone='UTC'
AS $body$
DECLARE
    locked_row dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    expected dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    actual dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    invalid constant text := 'SHADOW_BUY_CHECKPOINT_PROPOSAL_READY_INVALID';
BEGIN
    IF p_before.tenant_id IS NULL OR p_before.tenant_id IS DISTINCT FROM
        NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid
       OR pg_catalog.pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;

    IF (p_before.state='TREATMENT_TERMINAL' AND p_before.closed_at IS NULL AND p_before.failure_code IS NULL
        AND p_before.row_version BETWEEN 1 AND 9223372036854775805
        AND p_before.supersession_version=0 AND p_before.proposal_id IS NULL AND p_before.eligibility_result IS NULL
        AND p_before.created_effect_bundle_id IS NULL AND p_before.last_effect_bundle_id IS NULL
        AND (p_before.tenant_id,p_before.experiment_id,p_before.experiment_version,p_before.experiment_config_sha256,
             p_before.decision_batch_id,p_before.decision_batch_version,p_before.decision_batch_sha256,
             p_before.unit_id,p_before.unit_version,p_before.unit_sha256,p_before.candidate_id,p_before.security_id,
             p_before.arm_id,p_before.arm_code,p_before.portfolio_id,p_before.portfolio_version,p_before.portfolio_sha256)
          = (p_line.tenant_id,p_line.experiment_id,p_line.experiment_version,p_line.experiment_config_sha256,
             p_line.decision_batch_id,p_line.decision_batch_version,p_line.decision_batch_sha256,
             p_line.unit_id,p_line.unit_version,p_line.unit_sha256,p_line.candidate_id,p_line.security_id,
             p_line.arm_id,p_line.arm_code,p_line.portfolio_id,p_line.portfolio_version,p_line.portfolio_sha256)
        AND p_before.checkpoint_sha256=dayu_platform._normal_settlement_q048_hash_v1_internal(p_before)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;

    SELECT c.* INTO STRICT locked_row FROM dayu_platform.unit_arm_continuation_checkpoints AS c
    WHERE (c.tenant_id,c.checkpoint_id,c.checkpoint_version)
        = (p_before.tenant_id,p_before.checkpoint_id,p_before.checkpoint_version)
    FOR UPDATE;

    expected:=p_before;
    expected.state:='PROPOSAL_INCLUDED';
    expected.row_version:=p_before.row_version+1;
    expected.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(expected);

    IF locked_row IS NOT DISTINCT FROM p_before THEN
        UPDATE dayu_platform.unit_arm_continuation_checkpoints AS c
        SET state=expected.state,row_version=expected.row_version,checkpoint_sha256=expected.checkpoint_sha256
        WHERE (c.tenant_id,c.checkpoint_id,c.checkpoint_version)
            = (p_before.tenant_id,p_before.checkpoint_id,p_before.checkpoint_version)
          AND c IS NOT DISTINCT FROM p_before
        RETURNING c.* INTO STRICT actual;
        IF actual IS DISTINCT FROM expected THEN
            RAISE EXCEPTION USING ERRCODE='40001', MESSAGE=invalid;
        END IF;
    ELSIF locked_row IS DISTINCT FROM expected THEN
        RAISE EXCEPTION USING ERRCODE='40001', MESSAGE=invalid;
    END IF;

    -- 同一事务中重验实际 Q40/Q41/Q42/Q65/slot 和完整新行。任何失配回滚上面的 CAS。
    SELECT (capture.checkpoint).* INTO STRICT actual
    FROM dayu_shadow_execution._capture_buy_admission_checkpoint_before_v1(
        p_line,p_risk,p_before.execution_window_id) AS capture;
    IF actual IS DISTINCT FROM expected THEN
        RAISE EXCEPTION USING ERRCODE='40001', MESSAGE=invalid;
    END IF;
    RETURN actual;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._advance_buy_checkpoint_proposal_ready_v1(
    dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.trade_proposal_lines,dayu_platform.risk_verdicts
) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._advance_buy_checkpoint_proposal_ready_v1(
    dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.trade_proposal_lines,dayu_platform.risk_verdicts
) FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
