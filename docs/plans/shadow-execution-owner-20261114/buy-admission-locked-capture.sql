-- 由已完成原 token 认证的私有 producer 在原事务调用。返回首笔 BUY 的实际锁后前像。
CREATE FUNCTION dayu_shadow_execution._capture_locked_buy_admission_v1(
    p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint
) RETURNS TABLE (
    simulation_artifact dayu_platform.quant_artifacts,
    checkpoint_before dayu_platform.unit_arm_continuation_checkpoints,
    portfolio_before dayu_platform.shadow_portfolios,
    cash_before dayu_platform.shadow_cash_accounts,
    lots_before dayu_platform.shadow_position_lots[],
    reservations_before dayu_platform.shadow_reservations[],
    economic_before dayu_platform.shadow_projection_receipts[],
    reserve_plan json
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_fill_control,dayu_platform,pg_temp
SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    observed record;
    reread record;
    slot record;
    planned record;
    cash_id uuid;
    plan_document jsonb;
    lock_key bigint;
BEGIN
    PERFORM dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    SELECT * INTO STRICT observed FROM dayu_shadow_execution._read_single_buy_population_v1(p_tenant,p_request);
    SELECT s.decision_slot_id,s.execution_window_id INTO STRICT slot
    FROM dayu_platform.quant_decision_slots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.decision_batch_id,s.decision_batch_version,s.decision_batch_sha256,
           s.unit_id,s.unit_version,s.unit_sha256,s.candidate_id,s.security_id,s.arm_id,s.arm_code)
        = ((observed.line).tenant_id,(observed.line).experiment_id,(observed.line).experiment_version,
           (observed.line).experiment_config_sha256,(observed.line).decision_batch_id,(observed.line).decision_batch_version,
           (observed.line).decision_batch_sha256,(observed.line).unit_id,(observed.line).unit_version,
           (observed.line).unit_sha256,(observed.line).candidate_id,(observed.line).security_id,
           (observed.line).arm_id,(observed.line).arm_code);
    -- 首笔 BUY 的 producer 候选共享同一 slot/window 操作锁；开仓组合与资源使用原行锁。
    lock_key:=pg_catalog.hashtextextended(
        'DAYU_BUY_ADMISSION_SLOT_V1:'||p_tenant::text||':'||slot.decision_slot_id::text||':'||slot.execution_window_id::text,0);
    PERFORM pg_catalog.pg_advisory_xact_lock(lock_key);
    SELECT (c.checkpoint).* INTO STRICT checkpoint_before
    FROM dayu_shadow_execution._capture_buy_admission_checkpoint_before_v1(
        observed.line,observed.risk,slot.execution_window_id) AS c;
    SELECT * INTO STRICT planned FROM dayu_shadow_execution._plan_locked_buy_owner_admission_v1(
        p_tenant,p_request,p_job,p_attempt,p_fence);
    SELECT * INTO STRICT reread FROM dayu_shadow_execution._read_single_buy_population_v1(p_tenant,p_request);
    IF pg_catalog.row_to_json(observed)::text IS DISTINCT FROM pg_catalog.row_to_json(reread)::text THEN
        RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='SHADOW_BUY_ADMISSION_INPUT_CHANGED';
    END IF;
    reserve_plan:=pg_catalog.row_to_json(planned);
    plan_document:=pg_catalog.convert_from(planned.intent_bytes,'UTF8')::jsonb;
    cash_id:=(plan_document->'cash'->>'id')::uuid;
    SELECT p.* INTO STRICT portfolio_before FROM dayu_platform.shadow_portfolios p
    WHERE (p.tenant_id,p.portfolio_id,p.portfolio_version,p.portfolio_sha256)
        = (p_tenant,(observed.line).portfolio_id,(observed.line).portfolio_version,(observed.line).portfolio_sha256);
    SELECT c.* INTO STRICT cash_before FROM dayu_platform.shadow_cash_accounts c
    WHERE (c.tenant_id,c.portfolio_id,c.portfolio_version,c.portfolio_sha256,c.cash_account_id)
        = (p_tenant,portfolio_before.portfolio_id,portfolio_before.portfolio_version,portfolio_before.portfolio_sha256,cash_id);
    SELECT COALESCE(pg_catalog.array_agg(l ORDER BY l.lot_id),ARRAY[]::dayu_platform.shadow_position_lots[])
    INTO lots_before FROM dayu_platform.shadow_position_lots l
    WHERE (l.tenant_id,l.portfolio_id,l.portfolio_version,l.portfolio_sha256)
        = (p_tenant,portfolio_before.portfolio_id,portfolio_before.portfolio_version,portfolio_before.portfolio_sha256);
    SELECT COALESCE(pg_catalog.array_agg(r ORDER BY r.reservation_id),ARRAY[]::dayu_platform.shadow_reservations[])
    INTO reservations_before FROM dayu_platform.shadow_reservations r
    WHERE (r.tenant_id,r.portfolio_id,r.portfolio_version,r.portfolio_sha256)
        = (p_tenant,portfolio_before.portfolio_id,portfolio_before.portfolio_version,portfolio_before.portfolio_sha256);
    SELECT COALESCE(pg_catalog.array_agg(r ORDER BY r.authority_commit_ordinal,r.projection_receipt_id),
                    ARRAY[]::dayu_platform.shadow_projection_receipts[])
    INTO economic_before FROM dayu_platform.shadow_projection_receipts r
    WHERE (r.tenant_id,r.portfolio_id,r.portfolio_version,r.portfolio_sha256)
        = (p_tenant,portfolio_before.portfolio_id,portfolio_before.portfolio_version,portfolio_before.portfolio_sha256);
    IF pg_catalog.cardinality(reservations_before)<>0 OR portfolio_before.head_economic_commit_ordinal<>1
       OR (plan_document->'slot'->>'window')::uuid IS DISTINCT FROM slot.execution_window_id
       OR (plan_document->'slot'->>'id')::uuid IS DISTINCT FROM slot.decision_slot_id THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_BUY_ADMISSION_BEFORE_INVALID';
    END IF;
    simulation_artifact:=dayu_shadow_execution._seal_shadow_buy_simulation_intent_v1(
        p_tenant,p_request,p_job,p_attempt,p_fence);
    IF dayu_platform.parse_pg_retained_canonical_document_v1(simulation_artifact.inline_bytes)->>'decision'
       IS DISTINCT FROM 'CANDIDATE' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_BUY_ADMISSION_SIMULATION_INVALID';
    END IF;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_BUY_ADMISSION_BEFORE_INVALID';
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._capture_locked_buy_admission_v1(uuid,uuid,uuid,uuid,bigint)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._capture_locked_buy_admission_v1(uuid,uuid,uuid,uuid,bigint)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
