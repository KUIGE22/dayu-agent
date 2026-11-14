-- 隔离的初代 BUY 到期结算入口。原 O15 保留原生经济写入、O44 顺序及终态重放。
-- 应用只得到终态身份，Job 完成仍由原 JobStore 管理。
CREATE FUNCTION dayu_platform._stage_o15_try_dispatch_knowledge_locks_v1(
    p_ob dayu_platform.shadow_settlement_obligations
) RETURNS void
LANGUAGE plpgsql VOLATILE SECURITY INVOKER CALLED ON NULL INPUT
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE checkpoint_id uuid; head_version bigint;
BEGIN
    -- SYSTEM 确认从 checkpoint 开始。持有 Job 锁的分派在这两处不等待。
    SELECT x.checkpoint_id INTO STRICT checkpoint_id FROM dayu_platform.unit_arm_continuation_checkpoints x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.decision_batch_id,
           x.decision_batch_version,x.decision_batch_sha256,x.arm_id,x.arm_code,x.portfolio_id,x.portfolio_version,
           x.portfolio_sha256,x.unit_id,x.unit_version,x.unit_sha256,x.candidate_id,x.security_id,x.execution_window_id)
        = (p_ob.tenant_id,p_ob.experiment_id,p_ob.experiment_version,p_ob.experiment_config_sha256,p_ob.decision_batch_id,
           p_ob.decision_batch_version,p_ob.decision_batch_sha256,p_ob.arm_id,p_ob.arm_code,p_ob.portfolio_id,p_ob.portfolio_version,
           p_ob.portfolio_sha256,p_ob.unit_id,p_ob.unit_version,p_ob.unit_sha256,p_ob.candidate_id,p_ob.security_id,p_ob.execution_window_id)
    FOR UPDATE NOWAIT;
    SELECT x.row_version INTO STRICT head_version FROM dayu_platform.settlement_knowledge_heads x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256)
        = (p_ob.tenant_id,p_ob.experiment_id,p_ob.experiment_version,p_ob.experiment_config_sha256)
    FOR UPDATE NOWAIT;
END;
$body$;

CREATE FUNCTION dayu_platform.commit_settlement_continuation_v1(
    p_tenant uuid,p_job uuid,p_attempt uuid,p_fence bigint,p_raw_lease_token text,
    p_obligation uuid,p_request_identity char(64)
) RETURNS TABLE(
    economic_commit_ordinal bigint,economic_manifest_root_sha256 char(64),economic_commit_sha256 char(64),
    ledger_transaction_id uuid,transaction_fingerprint char(64),event_ordinal bigint,event_sha256 char(64),
    knowledge_commit_ordinal bigint,knowledge_commit_sha256 char(64)
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_platform,dayu_shadow_execution,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE j record; a record; l record; result record;
    loc dayu_platform.shadow_settlement_obligations%ROWTYPE;
    ob dayu_platform.shadow_settlement_obligations%ROWTYPE;
    r dayu_platform.settlement_job_request_receipts%ROWTYPE;
    token_sha char(64);
    checked_at timestamptz;
BEGIN
    PERFORM dayu_shadow_execution._assert_application_v1(p_tenant);
    IF pg_catalog.pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF p_job IS NULL OR p_attempt IS NULL OR p_fence IS NULL OR p_fence<=0
       OR (p_raw_lease_token COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='SETTLEMENT_CLAIM_LOST';
    END IF;
    IF p_obligation IS NULL OR (p_request_identity COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_DISPATCH_SOURCE_INVALID';
    END IF;
    token_sha:=pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p_raw_lease_token,'UTF8')),'hex');

    SELECT x.definition_id,x.state,x.cancel_requested_at,x.current_attempt_number,x.deadline_at,x.original_available_at
    INTO j FROM dayu_platform.job_runs x WHERE (x.tenant_id,x.id)=(p_tenant,p_job) FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='SETTLEMENT_CLAIM_LOST'; END IF;
    IF j.cancel_requested_at IS NOT NULL OR j.state='cancel_requested' THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='SETTLEMENT_DISPATCH_CANCELLED';
    END IF;
    IF j.state<>'leased' THEN RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='SETTLEMENT_CLAIM_LOST'; END IF;

    SELECT x.attempt_number,x.claimed_at,x.lease_expires_at INTO a FROM dayu_platform.job_attempts x
    WHERE (x.tenant_id,x.job_run_id,x.id,x.fence,x.lease_token_sha256)
        = (p_tenant,p_job,p_attempt,p_fence,token_sha)
      AND x.state='leased' AND x.finished_at IS NULL
    FOR SHARE;
    IF NOT FOUND OR a.attempt_number IS DISTINCT FROM j.current_attempt_number THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='SETTLEMENT_CLAIM_LOST';
    END IF;
    SELECT x.acquired_at INTO l FROM dayu_platform.job_leases x
    WHERE (x.tenant_id,x.job_run_id,x.attempt_id,x.fence,x.token_sha256)
        = (p_tenant,p_job,p_attempt,p_fence,token_sha)
      AND x.released_at IS NULL AND x.release_reason IS NULL
    FOR SHARE;
    IF NOT FOUND OR l.acquired_at IS DISTINCT FROM a.claimed_at THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='SETTLEMENT_CLAIM_LOST';
    END IF;
    checked_at:=pg_catalog.clock_timestamp();
    IF checked_at<a.claimed_at OR checked_at>=a.lease_expires_at THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='SETTLEMENT_CLAIM_LOST';
    END IF;
    IF a.claimed_at<j.original_available_at OR checked_at<j.original_available_at OR checked_at>=j.deadline_at THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_NOT_IN_DUE_WINDOW';
    END IF;

    SELECT x.* INTO STRICT loc FROM dayu_platform.shadow_settlement_obligations x
    WHERE (x.tenant_id,x.obligation_id,x.continuation_job_run_id,x.continuation_request_identity_sha256,
           x.continuation_job_definition_id)
        = (p_tenant,p_obligation,p_job,p_request_identity,j.definition_id)
      AND x.enqueue_state='CONFIRMED' AND x.continuation_generation=0
      AND x.economic_state IN ('PENDING_T1','DUE','SETTLED');
    PERFORM dayu_platform._stage_o15_try_dispatch_knowledge_locks_v1(loc);
    ob:=dayu_platform._stage_o15_lock_confirmation_v1(p_tenant,p_obligation);
    IF ob IS DISTINCT FROM loc THEN
        RAISE EXCEPTION USING ERRCODE='40001', MESSAGE='SETTLEMENT_DISPATCH_LOCATOR_CHANGED';
    END IF;
    SELECT x.* INTO STRICT r FROM dayu_platform.settlement_job_request_receipts x
    WHERE (x.tenant_id,x.job_run_id,x.request_identity_sha256)=(p_tenant,p_job,p_request_identity);
    PERFORM dayu_platform._stage_o15_gen0_readback_v1(ob,r);

    checked_at:=pg_catalog.clock_timestamp();
    IF checked_at>=a.lease_expires_at THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='SETTLEMENT_CLAIM_LOST';
    END IF;
    IF checked_at>=j.deadline_at THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_NOT_IN_DUE_WINDOW';
    END IF;
    SELECT * INTO STRICT result FROM dayu_platform._normal_settlement_economic_v1_internal(p_tenant,p_obligation);

    -- 原 O15 可能等待其他资源锁；检查结束时真实时间，过期即回滚整个调用。
    checked_at:=pg_catalog.clock_timestamp();
    IF checked_at>=a.lease_expires_at THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='SETTLEMENT_CLAIM_LOST';
    END IF;
    IF checked_at>=j.deadline_at THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_NOT_IN_DUE_WINDOW';
    END IF;
    IF (result.current_obligation).economic_state IS DISTINCT FROM 'SETTLED'
       OR ROW((result.current_obligation).tenant_id,(result.current_obligation).obligation_id,
              (result.current_obligation).continuation_job_run_id,(result.current_obligation).continuation_request_identity_sha256,
              (result.operation_event).event_kind)
         IS DISTINCT FROM ROW(p_tenant,p_obligation,p_job,p_request_identity,'SETTLED')
       OR num_nonnulls((result.authority).economic_commit_ordinal,(result.authority).economic_manifest_root_sha256,
              (result.authority).economic_commit_sha256,(result.ledger_transaction).ledger_transaction_id,
              (result.ledger_transaction).transaction_fingerprint,(result.operation_event).event_ordinal,
              (result.operation_event).event_sha256,(result.knowledge_commit).knowledge_commit_ordinal,
              (result.knowledge_commit).knowledge_commit_sha256)<>9 THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_DISPATCH_RESULT_INVALID';
    END IF;
    RETURN QUERY SELECT (result.authority).economic_commit_ordinal,(result.authority).economic_manifest_root_sha256,
        (result.authority).economic_commit_sha256,(result.ledger_transaction).ledger_transaction_id,
        (result.ledger_transaction).transaction_fingerprint,(result.operation_event).event_ordinal,
        (result.operation_event).event_sha256,(result.knowledge_commit).knowledge_commit_ordinal,
        (result.knowledge_commit).knowledge_commit_sha256;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_DISPATCH_SOURCE_INVALID';
END;
$body$;

ALTER FUNCTION dayu_platform._stage_o15_try_dispatch_knowledge_locks_v1(dayu_platform.shadow_settlement_obligations)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.commit_settlement_continuation_v1(uuid,uuid,uuid,bigint,text,uuid,char(64))
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._stage_o15_try_dispatch_knowledge_locks_v1(dayu_platform.shadow_settlement_obligations),
    dayu_platform.commit_settlement_continuation_v1(uuid,uuid,uuid,bigint,text,uuid,char(64))
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.commit_settlement_continuation_v1(uuid,uuid,uuid,bigint,text,uuid,char(64))
TO dayu_platform_app;

-- 扩大原受限可见性仅到完整 CONFIRMED Q21/Q77 证明的结算 Job。
-- 已有候选的 owner UPDATE RLS CHECK 保持 false；此文件未增加任何表 ACL。
ALTER POLICY staged_o15_attempt_scope_v1 ON dayu_platform.job_attempts USING (EXISTS (
    SELECT 1 FROM dayu_platform.job_runs j JOIN dayu_platform.job_definitions d
      ON (d.tenant_id,d.id)=(j.tenant_id,j.definition_id)
    WHERE (j.tenant_id,j.id)=(job_attempts.tenant_id,job_attempts.job_run_id) AND (
        (d.job_type='investment.shadow.simulation.execute.v1'
         AND d.payload_schema_name='shadow_execution_request.v1' AND d.payload_schema_version=1)
        OR (d.job_type='SHADOW_T1_SETTLEMENT' AND d.payload_schema_name='investment.shadow-settlement-continuation'
            AND d.payload_schema_version=1 AND EXISTS (
            SELECT 1 FROM dayu_platform.shadow_settlement_obligations o
            JOIN dayu_platform.settlement_job_request_receipts r
              ON (r.tenant_id,r.job_run_id,r.request_identity_sha256,r.request_receipt_id,r.request_receipt_version,r.request_receipt_sha256)
               = (o.tenant_id,o.continuation_job_run_id,o.continuation_request_identity_sha256,
                  o.job_request_receipt_id,o.job_request_receipt_version,o.job_request_receipt_sha256)
            WHERE (o.tenant_id,o.continuation_job_run_id,o.continuation_job_definition_id)=(j.tenant_id,j.id,j.definition_id)
              AND o.enqueue_state='CONFIRMED' AND o.continuation_generation=0))
    )
));
ALTER POLICY staged_o15_lease_scope_v1 ON dayu_platform.job_leases USING (EXISTS (
    SELECT 1 FROM dayu_platform.job_runs j JOIN dayu_platform.job_definitions d
      ON (d.tenant_id,d.id)=(j.tenant_id,j.definition_id)
    WHERE (j.tenant_id,j.id)=(job_leases.tenant_id,job_leases.job_run_id) AND (
        (d.job_type='investment.shadow.simulation.execute.v1'
         AND d.payload_schema_name='shadow_execution_request.v1' AND d.payload_schema_version=1)
        OR (d.job_type='SHADOW_T1_SETTLEMENT' AND d.payload_schema_name='investment.shadow-settlement-continuation'
            AND d.payload_schema_version=1 AND EXISTS (
            SELECT 1 FROM dayu_platform.shadow_settlement_obligations o
            JOIN dayu_platform.settlement_job_request_receipts r
              ON (r.tenant_id,r.job_run_id,r.request_identity_sha256,r.request_receipt_id,r.request_receipt_version,r.request_receipt_sha256)
               = (o.tenant_id,o.continuation_job_run_id,o.continuation_request_identity_sha256,
                  o.job_request_receipt_id,o.job_request_receipt_version,o.job_request_receipt_sha256)
            WHERE (o.tenant_id,o.continuation_job_run_id,o.continuation_job_definition_id)=(j.tenant_id,j.id,j.definition_id)
              AND o.enqueue_state='CONFIRMED' AND o.continuation_generation=0))
    )
));
