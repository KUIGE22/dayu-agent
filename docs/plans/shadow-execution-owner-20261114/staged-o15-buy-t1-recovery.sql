-- 在原 Job 已终态后核对已经提交的结算。仍用原 O15 重放验证原生父链。
CREATE FUNCTION dayu_platform.read_committed_settlement_continuation_v1(
    p_tenant uuid,p_job uuid,p_obligation uuid,p_request_identity char(64)
) RETURNS TABLE(
    economic_commit_ordinal bigint,economic_manifest_root_sha256 char(64),economic_commit_sha256 char(64),
    ledger_transaction_id uuid,transaction_fingerprint char(64),event_ordinal bigint,event_sha256 char(64),
    knowledge_commit_ordinal bigint,knowledge_commit_sha256 char(64),settled_at timestamptz
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_platform,dayu_shadow_execution,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE loc dayu_platform.shadow_settlement_obligations%ROWTYPE;
    ob dayu_platform.shadow_settlement_obligations%ROWTYPE;
    r dayu_platform.settlement_job_request_receipts%ROWTYPE;
    cp dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    result record;
BEGIN
    PERFORM dayu_shadow_execution._assert_application_v1(p_tenant);
    IF pg_catalog.pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF p_job IS NULL OR p_obligation IS NULL
       OR (p_request_identity COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_JOB_RECOVERY_CONFLICT';
    END IF;

    PERFORM 1 FROM dayu_platform.job_runs j
    WHERE (j.tenant_id,j.id)=(p_tenant,p_job) AND j.state IN ('succeeded','failed','cancelled')
    FOR SHARE;
    IF NOT FOUND THEN RETURN; END IF;

    SELECT x.* INTO STRICT loc FROM dayu_platform.shadow_settlement_obligations x
    WHERE (x.tenant_id,x.continuation_job_run_id,x.obligation_id,x.continuation_request_identity_sha256)
        = (p_tenant,p_job,p_obligation,p_request_identity)
      AND x.continuation_generation=0 AND x.enqueue_state='CONFIRMED';
    IF loc.economic_state IS DISTINCT FROM 'SETTLED' THEN RETURN; END IF;

    -- 与分派使用相同顺序。只允许已锁定的 SETTLED 进入原 O15 的终态重放。
    PERFORM dayu_platform._stage_o15_try_dispatch_knowledge_locks_v1(loc);
    ob:=dayu_platform._stage_o15_lock_confirmation_v1(p_tenant,p_obligation);
    IF ob IS DISTINCT FROM loc OR ob.economic_state IS DISTINCT FROM 'SETTLED' THEN
        RAISE EXCEPTION USING ERRCODE='40001', MESSAGE='SETTLEMENT_JOB_RECOVERY_CHANGED';
    END IF;
    SELECT x.* INTO STRICT r FROM dayu_platform.settlement_job_request_receipts x
    WHERE (x.tenant_id,x.job_run_id,x.request_identity_sha256)=(p_tenant,p_job,p_request_identity);
    PERFORM dayu_platform._stage_o15_gen0_readback_v1(ob,r);
    SELECT * INTO STRICT result FROM dayu_platform._normal_settlement_economic_v1_internal(p_tenant,p_obligation);
    SELECT x.* INTO STRICT cp FROM dayu_platform.unit_arm_continuation_checkpoints x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.decision_batch_id,
           x.decision_batch_version,x.decision_batch_sha256,x.arm_id,x.arm_code,x.portfolio_id,x.portfolio_version,
           x.portfolio_sha256,x.unit_id,x.unit_version,x.unit_sha256,x.candidate_id,x.security_id,x.execution_window_id)
        = (ob.tenant_id,ob.experiment_id,ob.experiment_version,ob.experiment_config_sha256,ob.decision_batch_id,
           ob.decision_batch_version,ob.decision_batch_sha256,ob.arm_id,ob.arm_code,ob.portfolio_id,ob.portfolio_version,
           ob.portfolio_sha256,ob.unit_id,ob.unit_version,ob.unit_sha256,ob.candidate_id,ob.security_id,ob.execution_window_id);

    IF (result.current_obligation) IS DISTINCT FROM ob OR (result.operation_event).event_kind IS DISTINCT FROM 'SETTLED'
       OR cp.state IS DISTINCT FROM 'SETTLED' OR cp.failure_code IS NOT NULL
       OR cp.closed_at IS DISTINCT FROM (result.operation_event).created_at
       OR cp.checkpoint_sha256 IS DISTINCT FROM dayu_platform._normal_settlement_q048_hash_v1_internal(cp)
       OR ROW(cp.last_decision_batch_id,cp.last_decision_batch_version,cp.last_decision_batch_sha256,
              cp.last_unit_id,cp.last_unit_version,cp.last_unit_sha256,cp.last_candidate_id,cp.last_security_id,
              cp.last_execution_window_id,cp.last_effect_kind,cp.last_effect_ordinal,cp.last_effect_bundle_id,
              cp.last_effect_bundle_version,cp.last_effect_bundle_sha256)
          IS DISTINCT FROM ROW((result.effect_bundle).decision_batch_id,(result.effect_bundle).decision_batch_version,
              (result.effect_bundle).decision_batch_sha256,(result.effect_bundle).unit_id,(result.effect_bundle).unit_version,
              (result.effect_bundle).unit_sha256,(result.effect_bundle).candidate_id,(result.effect_bundle).security_id,
              (result.effect_bundle).execution_window_id,(result.effect_bundle).effect_kind,
              (result.effect_bundle).effect_ordinal,(result.effect_bundle).execution_effect_bundle_id,
              (result.effect_bundle).effect_bundle_version,(result.effect_bundle).effect_bundle_sha256)
       OR num_nonnulls((result.authority).economic_commit_ordinal,(result.authority).economic_manifest_root_sha256,
              (result.authority).economic_commit_sha256,(result.ledger_transaction).ledger_transaction_id,
              (result.ledger_transaction).transaction_fingerprint,(result.operation_event).event_ordinal,
              (result.operation_event).event_sha256,(result.knowledge_commit).knowledge_commit_ordinal,
              (result.knowledge_commit).knowledge_commit_sha256,(result.operation_event).created_at)<>10 THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_JOB_RECOVERY_CONFLICT';
    END IF;
    RETURN QUERY SELECT (result.authority).economic_commit_ordinal,(result.authority).economic_manifest_root_sha256,
        (result.authority).economic_commit_sha256,(result.ledger_transaction).ledger_transaction_id,
        (result.ledger_transaction).transaction_fingerprint,(result.operation_event).event_ordinal,
        (result.operation_event).event_sha256,(result.knowledge_commit).knowledge_commit_ordinal,
        (result.knowledge_commit).knowledge_commit_sha256,(result.operation_event).created_at;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_JOB_RECOVERY_CONFLICT';
END;
$body$;

ALTER FUNCTION dayu_platform.read_committed_settlement_continuation_v1(uuid,uuid,uuid,char(64))
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform.read_committed_settlement_continuation_v1(uuid,uuid,uuid,char(64))
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.read_committed_settlement_continuation_v1(uuid,uuid,uuid,char(64))
TO dayu_platform_app;
