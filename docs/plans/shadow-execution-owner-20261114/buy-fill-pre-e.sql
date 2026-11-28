-- 从已提交的 ADMISSION 和当前受信领取生成首笔全量零费用 BUY 的 FILL 前计划。
-- 计划使用 F2 候选规则，未接入原公开 execute，也不写 FILL 或经济行。
CREATE FUNCTION dayu_shadow_execution._plan_locked_buy_fill_pre_e_v1(
    p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint
) RETURNS TABLE (
    operation_bytes bytea,operation_key char(64),effect_shell dayu_platform.execution_effect_bundles,
    economic_anchor dayu_platform.shadow_projection_receipts,fill_leaf dayu_platform.shadow_fills,
    fee_leaf dayu_platform.shadow_fee_accruals,lot_leaf dayu_platform.shadow_position_lots,lot_creation_bytes bytea,
    portfolio_before dayu_platform.shadow_portfolios,cash_before dayu_platform.shadow_cash_accounts,
    lots_before dayu_platform.shadow_position_lots[],reservation_before dayu_platform.shadow_reservations,
    order_before dayu_platform.shadow_orders,checkpoint_before dayu_platform.unit_arm_continuation_checkpoints,
    next_open_at timestamptz,settlement_deadline_at timestamptz,
    cash_after_markers dayu_platform.shadow_cash_accounts[],lots_after_markers dayu_platform.shadow_position_lots[],
    reservation_after_marker dayu_platform.shadow_reservations
)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_fill_control,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    request_row dayu_shadow_execution.shadow_execution_requests%ROWTYPE;
    economic record;
    leaves record;
    roots record;
    all_cash dayu_platform.shadow_cash_accounts[];
    input_doc json;
    source_doc json;
    original_effect dayu_platform.execution_effect_bundles%ROWTYPE;
BEGIN
    request_row:=dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    SELECT * INTO STRICT economic FROM dayu_shadow_execution._plan_locked_initial_buy_fill_v1(
        p_tenant,p_request,p_job,p_attempt,p_fence);
    IF (economic.fill_ordinal=0 AND economic.incremental_fee_minor=0 AND economic.reservation_released_minor=0
        AND economic.reservation_remaining_minor=0 AND economic.reservation_consumed_minor=economic.notional_minor
        AND (economic.portfolio_before).head_economic_commit_ordinal=2
        AND (economic.order_before).ordered_quantity=economic.quantity
        AND (economic.simulation).state='SEALED') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_BUY_FILL_PRE_E_UNSUPPORTED';
    END IF;
    original_effect:=economic.admission_effect;
    portfolio_before:=economic.portfolio_before;
    cash_before:=economic.cash_before;
    lots_before:=economic.lots_before;
    reservation_before:=economic.reservation_before;
    order_before:=economic.order_before;
    checkpoint_before:=economic.checkpoint_before;
    next_open_at:=economic.next_open_at;
    settlement_deadline_at:=economic.settlement_deadline_at;
    source_doc:=dayu_platform.parse_pg_retained_canonical_document_v1((economic.simulation).inline_bytes);
    -- 只绑定可在当前 effect 前得到的已认证来源、策略、金额及到期语义。
    input_doc:=pg_catalog.json_build_object(
        'schema','investment.first-buy.fill-source-candidate','version',1,
        'simulation_artifact',pg_catalog.json_build_object('artifact_id',(economic.simulation).artifact_id,
            'artifact_version',(economic.simulation).artifact_version,
            'artifact_content_sha256',(economic.simulation).artifact_content_sha256,'document',source_doc),
        'unit_policy_artifact',economic.unit_policy_artifact,'market_snapshot_sha256',economic.market_snapshot_sha256,
        'simulation_policy_sha256',economic.simulation_policy_sha256,
        'quantity',dayu_platform.knowledge_numeric_json_v1(economic.quantity)::json,
        'price_minor',dayu_platform.knowledge_numeric_json_v1(economic.price_minor)::json,
        'notional_minor',dayu_platform.knowledge_numeric_json_v1(economic.notional_minor)::json,
        'market_date',dayu_platform.c9_native_date_json_v1(economic.market_date)::json,
        'next_open_at',dayu_platform.knowledge_timestamp_json_v1(next_open_at)::json,
        'settlement_deadline_at',dayu_platform.knowledge_timestamp_json_v1(settlement_deadline_at)::json);
    operation_bytes:=dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_object(
        'schema','investment.first-buy.operation-key','version',1,
        'request',dayu_shadow_execution._buy_fill_key_native_v1(request_row),
        'risk',dayu_shadow_execution._admission_pre_e_native_v5(economic.risk),
        'order_before',dayu_shadow_execution._buy_fill_key_native_v1(order_before),
        'simulation_intent',input_doc,'fill_ordinal',0,'effect_kind','FILL'),1);
    operation_key:=dayu_platform._economic_hash_v1_internal('DAYU_INITIAL_BUY_FILL_OPERATION_KEY_V1',operation_bytes);
    SELECT * INTO STRICT leaves FROM dayu_shadow_execution._plan_buy_fill_native_leaves_v1(
        order_before,economic.policy,operation_key,economic.quantity,economic.price_minor,economic.notional_minor,
        economic.incremental_fee_minor,economic.market_snapshot_sha256,economic.simulation_policy_sha256,
        economic.market_date,economic.occurred_at);
    fill_leaf:=leaves.fill_row;
    fee_leaf:=leaves.fee_row;
    lot_leaf:=leaves.lot_row;
    lot_creation_bytes:=leaves.lot_creation_bytes;
    economic_anchor:=dayu_platform._economic_plan_authority_v1_internal(
        portfolio_before,operation_key,'FILL',operation_bytes,economic.occurred_at);
    effect_shell:=pg_catalog.jsonb_populate_record(NULL::dayu_platform.execution_effect_bundles,
        leaves.effect_identity::jsonb||pg_catalog.jsonb_build_object(
            'proposal_id',original_effect.proposal_id,'proposal_version',original_effect.proposal_version,
            'proposal_sha256',original_effect.proposal_sha256,'risk_verdict_id',original_effect.risk_verdict_id,
            'verdict_sha256',original_effect.verdict_sha256,'effect_key_sha256',operation_key,
            'economic_commit_ordinal',economic_anchor.economic_commit_ordinal,
            'economic_manifest_root_sha256',economic_anchor.economic_manifest_root_sha256,
            'economic_commit_sha256',economic_anchor.economic_commit_sha256,'created_at',economic.occurred_at,
            'expected_order_event_count',1,'expected_fill_count',1,'expected_fee_accrual_count',1,
            'expected_admission_reservation_membership_count',0,'expected_reservation_delta_count',1,
            'expected_ledger_transaction_count',3,'expected_ledger_posting_count',6,
            'expected_settlement_obligation_count',1,'expected_checkpoint_count',1,'expected_reversal_manifest_count',0,
            'expected_cash_created_count',0,'expected_cash_updated_count',1,'expected_lot_created_count',1,
            'expected_lot_updated_count',0,'expected_child_count',17));
    SELECT pg_catalog.array_agg(c ORDER BY c.cash_account_id) INTO all_cash FROM dayu_platform.shadow_cash_accounts c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,c.arm_id,c.arm_code,
           c.portfolio_id,c.portfolio_version,c.portfolio_sha256)
        = (portfolio_before.tenant_id,portfolio_before.experiment_id,portfolio_before.experiment_version,
           portfolio_before.experiment_config_sha256,portfolio_before.arm_id,portfolio_before.arm_code,
           portfolio_before.portfolio_id,portfolio_before.portfolio_version,portfolio_before.portfolio_sha256);
    IF all_cash IS DISTINCT FROM ARRAY[cash_before] THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_BUY_FILL_PRE_E_CASH_POPULATION';
    END IF;
    SELECT * INTO STRICT roots FROM dayu_shadow_execution._plan_buy_fill_state_roots_v1(
        effect_shell,all_cash,lots_before,reservation_before,lot_leaf,economic.notional_minor,0,3);
    cash_after_markers:=roots.cash_after_markers;
    lots_after_markers:=roots.lots_after_markers;
    reservation_after_marker:=roots.reservation_after_marker;
    effect_shell.cash_projection_before_root_sha256:=roots.cash_before_root;
    effect_shell.cash_projection_after_root_sha256:=roots.cash_after_root;
    effect_shell.lot_projection_before_root_sha256:=roots.lot_before_root;
    effect_shell.lot_projection_after_root_sha256:=roots.lot_after_root;
    PERFORM dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_BUY_FILL_PRE_E_INVALID';
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._plan_locked_buy_fill_pre_e_v1(uuid,uuid,uuid,uuid,bigint)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._plan_locked_buy_fill_pre_e_v1(uuid,uuid,uuid,uuid,bigint)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
