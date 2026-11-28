-- O28 分阶段候选：只委托已持久确认的首个单笔 BUY 结算义务。
CREATE TABLE dayu_shadow_execution.settlement_delegation_receipts_v1 (
    tenant_id uuid NOT NULL,
    obligation_id uuid NOT NULL,
    job_run_id uuid NOT NULL,
    request_identity_sha256 char(64) NOT NULL,
    request_receipt_id uuid NOT NULL,
    request_receipt_version bigint NOT NULL,
    request_receipt_sha256 char(64) NOT NULL,
    confirmation_event_sha256 char(64) NOT NULL,
    checkpoint_before dayu_platform.unit_arm_continuation_checkpoints NOT NULL,
    checkpoint_after dayu_platform.unit_arm_continuation_checkpoints NOT NULL,
    PRIMARY KEY (tenant_id,obligation_id),
    FOREIGN KEY (tenant_id,obligation_id)
        REFERENCES dayu_platform.shadow_settlement_obligations (tenant_id,obligation_id),
    FOREIGN KEY (tenant_id,job_run_id,request_identity_sha256,request_receipt_id,
                 request_receipt_version,request_receipt_sha256)
        REFERENCES dayu_platform.settlement_job_request_receipts (tenant_id,job_run_id,request_identity_sha256,
                 request_receipt_id,request_receipt_version,request_receipt_sha256)
);
ALTER TABLE dayu_shadow_execution.settlement_delegation_receipts_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_shadow_execution.settlement_delegation_receipts_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY settlement_delegation_receipts_owner_v1 ON dayu_shadow_execution.settlement_delegation_receipts_v1
TO dayu_platform_function_owner USING (tenant_id::text=current_setting('app.tenant_id',true))
WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));
REVOKE ALL ON dayu_shadow_execution.settlement_delegation_receipts_v1
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_platform_function_owner;
GRANT SELECT,INSERT ON dayu_shadow_execution.settlement_delegation_receipts_v1 TO dayu_platform_function_owner;
CREATE TRIGGER settlement_delegation_no_change_v1 BEFORE UPDATE OR DELETE
ON dayu_shadow_execution.settlement_delegation_receipts_v1 FOR EACH ROW
EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER settlement_delegation_no_truncate_v1 BEFORE TRUNCATE
ON dayu_shadow_execution.settlement_delegation_receipts_v1 FOR EACH STATEMENT
EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_shadow_execution.settlement_delegation_receipts_v1 ENABLE ALWAYS TRIGGER settlement_delegation_no_change_v1;
ALTER TABLE dayu_shadow_execution.settlement_delegation_receipts_v1 ENABLE ALWAYS TRIGGER settlement_delegation_no_truncate_v1;

CREATE FUNCTION dayu_platform.delegate_settlement_continuation_v1(
    p_tenant uuid,p_obligation uuid,p_request_identity character(64)
) RETURNS dayu_platform.unit_arm_continuation_checkpoints
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    ob dayu_platform.shadow_settlement_obligations%ROWTYPE;
    cp dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    pending dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    expected dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    written dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    r dayu_platform.settlement_job_request_receipts%ROWTYPE;
    confirmed dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    retained dayu_shadow_execution.settlement_delegation_receipts_v1%ROWTYPE;
    existed boolean;
    transition_at timestamptz;
    invalid constant text:='SETTLEMENT_DELEGATION_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    ob:=dayu_platform._stage_o15_lock_confirmation_v1(p_tenant,p_obligation);
    IF (ob.enqueue_state='CONFIRMED' AND ob.continuation_generation=0
        AND p_request_identity=ob.continuation_request_identity_sha256) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT c.* INTO STRICT cp FROM dayu_platform.unit_arm_continuation_checkpoints c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,c.decision_batch_id,
           c.decision_batch_version,c.decision_batch_sha256,c.arm_id,c.arm_code,c.portfolio_id,c.portfolio_version,
           c.portfolio_sha256,c.unit_id,c.unit_version,c.unit_sha256,c.candidate_id,c.security_id,c.execution_window_id)
        =(ob.tenant_id,ob.experiment_id,ob.experiment_version,ob.experiment_config_sha256,ob.decision_batch_id,
          ob.decision_batch_version,ob.decision_batch_sha256,ob.arm_id,ob.arm_code,ob.portfolio_id,ob.portfolio_version,
          ob.portfolio_sha256,ob.unit_id,ob.unit_version,ob.unit_sha256,ob.candidate_id,ob.security_id,ob.execution_window_id);
    -- 结算分派可能先持有 Job。委托此处遇到竞争必须立即重试。
    PERFORM 1 FROM dayu_platform.job_runs j
    WHERE (j.tenant_id,j.id)=(ob.tenant_id,ob.continuation_job_run_id) FOR SHARE NOWAIT;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    -- 原 O15 已持有同一 Q48/Q79/Q21。此读回验证原始请求、Q77 和完整 Q75/Q78 链。
    SELECT x.* INTO STRICT r FROM dayu_platform.settlement_job_request_receipts x
    WHERE (x.tenant_id,x.job_run_id,x.request_identity_sha256)
        =(ob.tenant_id,ob.continuation_job_run_id,ob.continuation_request_identity_sha256);
    PERFORM dayu_platform._stage_o15_gen0_readback_v1(ob,r);
    SELECT e.* INTO STRICT confirmed FROM dayu_platform.shadow_settlement_obligation_events e
    WHERE (e.tenant_id,e.obligation_id,e.event_ordinal)=(ob.tenant_id,ob.obligation_id,1)
      AND e.event_kind='ENQUEUE_CONFIRMED';
    SELECT x.* INTO retained FROM dayu_shadow_execution.settlement_delegation_receipts_v1 x
    WHERE (x.tenant_id,x.obligation_id)=(ob.tenant_id,ob.obligation_id);
    existed:=FOUND;
    pending:=CASE WHEN existed THEN retained.checkpoint_before ELSE cp END;

    -- 只允许一笔原生 FILL 和同范围的单一 T+1 义务；缺一笔或多一笔都关闭。
    IF pending.state IS DISTINCT FROM 'FILLED_SETTLEMENT_PENDING' OR pending.closed_at IS NOT NULL
       OR pending.failure_code IS NOT NULL OR pending.row_version=9223372036854775807
       OR (pending.tenant_id,pending.checkpoint_id,pending.checkpoint_version)
          IS DISTINCT FROM (cp.tenant_id,cp.checkpoint_id,cp.checkpoint_version)
       OR pending.checkpoint_sha256 IS DISTINCT FROM dayu_platform._normal_settlement_q048_hash_v1_internal(pending)
       OR (pending.last_effect_kind,pending.last_effect_ordinal,pending.last_effect_bundle_id,pending.last_effect_bundle_version,
           pending.last_effect_bundle_sha256)
          IS DISTINCT FROM (ob.created_effect_kind,ob.created_effect_ordinal,ob.created_effect_bundle_id,
                            ob.created_effect_bundle_version,ob.created_effect_bundle_sha256)
       OR pending.last_effect_kind IS DISTINCT FROM 'FILL'
       OR (isfinite(r.created_at) AND r.created_at>=pending.created_at AND r.created_at<ob.deadline_at) IS NOT TRUE
       OR (SELECT count(*) FROM dayu_platform.shadow_settlement_obligations x
            WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.decision_batch_id,
                   x.decision_batch_version,x.decision_batch_sha256,x.arm_id,x.arm_code,x.portfolio_id,x.portfolio_version,
                   x.portfolio_sha256,x.unit_id,x.unit_version,x.unit_sha256,x.candidate_id,x.security_id,x.execution_window_id)
                =(ob.tenant_id,ob.experiment_id,ob.experiment_version,ob.experiment_config_sha256,ob.decision_batch_id,
                  ob.decision_batch_version,ob.decision_batch_sha256,ob.arm_id,ob.arm_code,ob.portfolio_id,ob.portfolio_version,
                  ob.portfolio_sha256,ob.unit_id,ob.unit_version,ob.unit_sha256,ob.candidate_id,ob.security_id,ob.execution_window_id))<>1
       OR (SELECT count(*) FROM dayu_platform.shadow_fills x
            WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.decision_batch_id,
                   x.decision_batch_version,x.decision_batch_sha256,x.arm_id,x.arm_code,x.portfolio_id,x.portfolio_version,
                   x.portfolio_sha256,x.unit_id,x.unit_version,x.unit_sha256,x.candidate_id,x.security_id,x.execution_window_id)
                =(ob.tenant_id,ob.experiment_id,ob.experiment_version,ob.experiment_config_sha256,ob.decision_batch_id,
                  ob.decision_batch_version,ob.decision_batch_sha256,ob.arm_id,ob.arm_code,ob.portfolio_id,ob.portfolio_version,
                  ob.portfolio_sha256,ob.unit_id,ob.unit_version,ob.unit_sha256,ob.candidate_id,ob.security_id,ob.execution_window_id))<>1 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF existed THEN
        transition_at:=(retained.checkpoint_after).closed_at;
    ELSE
        IF ob.economic_state IS DISTINCT FROM 'PENDING_T1' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        PERFORM 1 FROM dayu_platform.job_runs j
        WHERE (j.tenant_id,j.id,j.definition_id,j.available_at,j.deadline_at)
            =(r.tenant_id,r.job_run_id,r.job_definition_id,r.original_available_at,r.deadline_at)
          AND j.state='ready' AND j.current_attempt_number=0 AND j.cancel_requested_at IS NULL;
        IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        transition_at:=clock_timestamp();
    END IF;
    IF (isfinite(transition_at) AND r.created_at<=transition_at AND transition_at<ob.deadline_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    expected:=pending;
    expected.state:='SETTLEMENT_DELEGATED';
    expected.closed_at:=transition_at;
    expected.row_version:=pending.row_version+1;
    expected.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(expected);

    IF existed THEN
        IF retained.checkpoint_after IS DISTINCT FROM expected
           OR (retained.job_run_id,retained.request_identity_sha256,retained.request_receipt_id,retained.request_receipt_version,
               retained.request_receipt_sha256,retained.confirmation_event_sha256)
              IS DISTINCT FROM (r.job_run_id,r.request_identity_sha256,r.request_receipt_id,r.request_receipt_version,
                                r.request_receipt_sha256,confirmed.event_sha256)
           OR (cp IS DISTINCT FROM expected AND (
                cp.state='SETTLED' AND ob.economic_state='SETTLED' AND cp.row_version=expected.row_version+1
                AND cp.checkpoint_sha256=dayu_platform._normal_settlement_q048_hash_v1_internal(cp)
                AND (cp.last_effect_kind,cp.last_effect_bundle_id,cp.last_effect_bundle_version,cp.last_effect_bundle_sha256)
                  =(ob.last_effect_kind,ob.last_effect_bundle_id,ob.last_effect_bundle_version,ob.last_effect_bundle_sha256)
                AND cp.last_effect_kind='SETTLEMENT'
           ) IS NOT TRUE) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        RETURN expected;
    END IF;
    UPDATE dayu_platform.unit_arm_continuation_checkpoints c SET
        state=expected.state,row_version=expected.row_version,closed_at=expected.closed_at,
        checkpoint_sha256=expected.checkpoint_sha256
    WHERE (c.tenant_id,c.checkpoint_id,c.checkpoint_version)=(cp.tenant_id,cp.checkpoint_id,cp.checkpoint_version)
      AND c IS NOT DISTINCT FROM cp
    RETURNING c.* INTO written;
    IF NOT FOUND OR written IS DISTINCT FROM expected THEN
        RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='SETTLEMENT_DELEGATION_RETRY';
    END IF;
    INSERT INTO dayu_shadow_execution.settlement_delegation_receipts_v1 VALUES (
        ob.tenant_id,ob.obligation_id,r.job_run_id,r.request_identity_sha256,r.request_receipt_id,
        r.request_receipt_version,r.request_receipt_sha256,confirmed.event_sha256,pending,written);
    RETURN written;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN serialization_failure OR lock_not_available OR deadlock_detected THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='SETTLEMENT_DELEGATION_RETRY';
END;
$body$;
ALTER FUNCTION dayu_platform.delegate_settlement_continuation_v1(uuid,uuid,character) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform.delegate_settlement_continuation_v1(uuid,uuid,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.delegate_settlement_continuation_v1(uuid,uuid,character)
TO dayu_platform_system_executor;
