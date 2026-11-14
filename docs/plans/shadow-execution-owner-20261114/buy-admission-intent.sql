-- 私有首笔 BUY 预留意图。所有输入从真实 claim 与持锁原生前像取得。
-- 预留意图可作候选 O44 业务原像。原 Q66 子清单及其实际父行由写入者另行验证。
CREATE FUNCTION dayu_shadow_execution._plan_locked_buy_admission_v1(
    p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint,p_raw_lease_token text
) RETURNS TABLE (
    intent_bytes bytea,intent_sha256 char(64),operation_key_sha256 char(64),
    effect_id uuid,admission_id uuid,reservation_id uuid,order_id uuid,ledger_transaction_id uuid,
    resource_identity_sha256 char(64),reserve_amount_minor numeric,reserve_source json,reserve_resources json
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $intent$
DECLARE
    request_row dayu_shadow_execution.shadow_execution_requests%ROWTYPE;
    initial_inputs record;
    inputs record;
    funds record;
    slot record;
    portfolio dayu_platform.shadow_portfolios%ROWTYPE;
    cash dayu_platform.shadow_cash_accounts%ROWTYPE;
    positions json;
    scope_identity json;
    resource_fields json;
    reserve_plan record;
BEGIN
    SELECT * INTO STRICT initial_inputs FROM dayu_shadow_execution._read_buy_claim_economic_inputs_v1(
        p_tenant,p_request,p_job,p_attempt,p_fence,p_raw_lease_token);
    -- 资金入口持有原 Job 与 Q15/Q16/Q17 锁，并验证原开仓经济链和分录。
    SELECT * INTO STRICT funds FROM dayu_shadow_execution._read_locked_buy_funding_v1(
        p_tenant,p_request,p_job,p_attempt,p_fence,p_raw_lease_token);
    SELECT * INTO STRICT inputs FROM dayu_shadow_execution._read_buy_claim_economic_inputs_v1(
        p_tenant,p_request,p_job,p_attempt,p_fence,p_raw_lease_token);
    -- 同金额的报价或费率变更也要在持锁复读时拒绝。
    IF pg_catalog.row_to_json(initial_inputs)::text IS DISTINCT FROM pg_catalog.row_to_json(inputs)::text
       OR funds.reserve_ceiling_minor IS DISTINCT FROM inputs.reserve_ceiling_minor THEN
        RAISE EXCEPTION USING ERRCODE='40001', MESSAGE='SHADOW_BUY_ADMISSION_INPUT_CHANGED';
    END IF;
    request_row:=dayu_shadow_execution._admit_execution_claim_v1(
        p_tenant,p_request,p_job,p_attempt,p_fence,p_raw_lease_token);
    SELECT x.decision_slot_id,x.execution_window_id,x.slot_policy_sha256,x.slot_sha256
    INTO STRICT slot FROM dayu_platform.quant_decision_slots x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
           x.decision_batch_id,x.decision_batch_version,x.decision_batch_sha256,x.unit_id,x.unit_version,
           x.unit_sha256,x.candidate_id,x.security_id,x.arm_id,x.arm_code)
        = ((inputs.line).tenant_id,(inputs.line).experiment_id,(inputs.line).experiment_version,
           (inputs.line).experiment_config_sha256,(inputs.line).decision_batch_id,
           (inputs.line).decision_batch_version,(inputs.line).decision_batch_sha256,(inputs.line).unit_id,
           (inputs.line).unit_version,(inputs.line).unit_sha256,(inputs.line).candidate_id,
           (inputs.line).security_id,(inputs.line).arm_id,(inputs.line).arm_code);
    SELECT x.* INTO STRICT portfolio FROM dayu_platform.shadow_portfolios x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
           x.arm_id,x.arm_code,x.portfolio_id,x.portfolio_version,x.portfolio_sha256)
        = ((inputs.line).tenant_id,(inputs.line).experiment_id,(inputs.line).experiment_version,
           (inputs.line).experiment_config_sha256,(inputs.line).arm_id,(inputs.line).arm_code,
           (inputs.line).portfolio_id,(inputs.line).portfolio_version,(inputs.line).portfolio_sha256);
    SELECT x.* INTO STRICT cash FROM dayu_platform.shadow_cash_accounts x
    WHERE (x.tenant_id,x.portfolio_id,x.portfolio_version,x.portfolio_sha256,x.cash_account_id)
        = (p_tenant,portfolio.portfolio_id,portfolio.portfolio_version,portfolio.portfolio_sha256,funds.cash_account_id);
    IF (portfolio.head_economic_commit_ordinal,portfolio.head_economic_commit_sha256,
        cash.balance_minor,cash.reserved_minor,cash.row_version,cash.projection_sha256,cash.currency)
       IS DISTINCT FROM (funds.portfolio_economic_ordinal,funds.portfolio_economic_sha256,
        funds.cash_balance_minor,funds.cash_reserved_minor,funds.cash_row_version,funds.cash_projection_sha256,inputs.currency)
    THEN RAISE EXCEPTION USING ERRCODE='40001', MESSAGE='SHADOW_BUY_ADMISSION_INPUT_CHANGED'; END IF;

    SELECT COALESCE(pg_catalog.json_agg(pg_catalog.json_build_object(
        'id',x.lot_id,'security',x.security_id,'creation',x.lot_creation_sha256,'projection',x.projection_sha256,
        'version',x.row_version,'quantity',dayu_platform.knowledge_numeric_json_v1(x.quantity)::json,'settled',dayu_platform.knowledge_numeric_json_v1(x.settled_quantity)::json,'reserved',dayu_platform.knowledge_numeric_json_v1(x.reserved_quantity)::json,
        'unit_cost_minor',dayu_platform.knowledge_numeric_json_v1(x.unit_cost_minor)::json,'market_date',x.acquired_market_date,'currency',x.currency
    ) ORDER BY x.lot_id),'[]'::json) INTO positions
    FROM dayu_platform.shadow_position_lots x
    WHERE (x.tenant_id,x.portfolio_id,x.portfolio_version,x.portfolio_sha256)
        = (p_tenant,portfolio.portfolio_id,portfolio.portfolio_version,portfolio.portfolio_sha256);
    scope_identity:=pg_catalog.json_build_object(
        'tenant_id',p_tenant,'experiment_id',portfolio.experiment_id,'experiment_version',portfolio.experiment_version,
        'experiment_config_sha256',portfolio.experiment_config_sha256,'arm_id',portfolio.arm_id,
        'arm_code',portfolio.arm_code,'portfolio_id',portfolio.portfolio_id,
        'portfolio_version',portfolio.portfolio_version,'portfolio_sha256',portfolio.portfolio_sha256);
    -- 固定现金分支的资源身份采用 v5 矩阵的 15 项顺序和原标量编码。
    SELECT pg_catalog.json_agg(pg_catalog.json_build_object('name',v.name,'sql_type',v.sql_type,'value',v.value)
        ORDER BY v.ordinal) INTO resource_fields
    FROM (VALUES
        (1,'tenant_id','uuid',dayu_platform.knowledge_text_json_v1(p_tenant::text)::json),
        (2,'experiment_id','uuid',dayu_platform.knowledge_text_json_v1(portfolio.experiment_id::text)::json),
        (3,'experiment_version','bigint',dayu_platform.knowledge_int8_json_v1(portfolio.experiment_version)::json),
        (4,'experiment_config_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(portfolio.experiment_config_sha256)::json),
        (5,'arm_id','uuid',dayu_platform.knowledge_text_json_v1(portfolio.arm_id::text)::json),
        (6,'arm_code','varchar(2)',dayu_platform.knowledge_text_json_v1(portfolio.arm_code)::json),
        (7,'portfolio_id','uuid',dayu_platform.knowledge_text_json_v1(portfolio.portfolio_id::text)::json),
        (8,'portfolio_version','bigint',dayu_platform.knowledge_int8_json_v1(portfolio.portfolio_version)::json),
        (9,'portfolio_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(portfolio.portfolio_sha256)::json),
        (10,'resource_kind','varchar(8)',dayu_platform.knowledge_text_json_v1('CASH')::json),
        (11,'cash_account_id','uuid',dayu_platform.knowledge_text_json_v1(cash.cash_account_id::text)::json),
        (12,'cash_currency','char(3)',dayu_platform.knowledge_bpchar_json_v1(cash.currency)::json),
        (13,'position_lot_id','uuid','null'::json),
        (14,'position_security_id','uuid','null'::json),
        (15,'position_lot_creation_sha256','char(64)','null'::json)
    ) v(ordinal,name,sql_type,value);
    resource_identity_sha256:=dayu_platform._economic_hash_v1_internal(
        'DAYU_ADMISSION_RESOURCE_IDENTITY_V1',dayu_platform.encode_pg_retained_json_value_v1(resource_fields,1));
    reserve_amount_minor:=inputs.reserve_ceiling_minor;
    -- 写入意图不依赖 lease、fence、当前时钟或将来的 Q66/Q18/Q74。
    intent_bytes:=dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_object(
        'schema_version',1,
        'request',pg_catalog.json_build_object('id',p_request,'sha256',request_row.request_record_sha256,
            'job_id',p_job,'payload_sha256',request_row.job_payload_sha256),
        'slot',pg_catalog.json_build_object('id',slot.decision_slot_id,'window',slot.execution_window_id,
            'policy_sha256',slot.slot_policy_sha256,'sha256',slot.slot_sha256),
        'proposal',pg_catalog.json_build_object('id',(inputs.proposal).proposal_id,
            'version',(inputs.proposal).proposal_version,'sha256',(inputs.proposal).proposal_sha256),
        'line',pg_catalog.json_build_object('ordinal',(inputs.line).line_ordinal,'sha256',(inputs.line).line_sha256,
            'unit_id',(inputs.line).unit_id,'unit_version',(inputs.line).unit_version,
            'unit_sha256',(inputs.line).unit_sha256,'candidate_id',(inputs.line).candidate_id,
            'security_id',(inputs.line).security_id,'baseline_line_sha256',(inputs.line).baseline_line_sha256,
            'treatment_line_sha256',(inputs.line).treatment_line_sha256),
        'risk',pg_catalog.json_build_object('id',(inputs.risk).risk_verdict_id,'sha256',(inputs.risk).verdict_sha256,
            'current_quantity',dayu_platform.knowledge_numeric_json_v1((inputs.risk).current_quantity)::json,'target_quantity',dayu_platform.knowledge_numeric_json_v1((inputs.risk).accepted_target_quantity)::json,
            'quantity',dayu_platform.knowledge_numeric_json_v1((inputs.risk).accepted_delta_quantity)::json,'lot_size',dayu_platform.knowledge_numeric_json_v1((inputs.risk).lot_size)::json),
        'policy',pg_catalog.json_build_object('id',inputs.policy_snapshot_id,'version',inputs.policy_snapshot_version,
            'sha256',inputs.policy_snapshot_sha256,'fee_sha256',inputs.fee_tax_slippage_sha256),
        'market',pg_catalog.json_build_object('artifact_sha256',inputs.market_artifact_sha256,
            'event_at',dayu_platform.knowledge_timestamp_json_v1(inputs.quote_event_at)::json,
            'price_minor',dayu_platform.knowledge_numeric_json_v1(inputs.quote_price_minor)::json,'slippage_ppm',inputs.slippage_ppm,
            'upper_price_minor',dayu_platform.knowledge_numeric_json_v1(inputs.upper_price_minor)::json,'upper_notional_minor',dayu_platform.knowledge_numeric_json_v1(inputs.upper_notional_minor)::json,
            'cumulative_fee_minor',dayu_platform.knowledge_numeric_json_v1(inputs.cumulative_fee_minor)::json),
        'portfolio',pg_catalog.json_build_object('scope',scope_identity,'row_version',portfolio.row_version,
            'ordinal',portfolio.head_economic_commit_ordinal,'manifest_sha256',portfolio.head_economic_manifest_root_sha256,
            'commit_sha256',portfolio.head_economic_commit_sha256),
        'cash',pg_catalog.json_build_object('id',cash.cash_account_id,'currency',cash.currency,
            'balance_minor',dayu_platform.knowledge_numeric_json_v1(cash.balance_minor)::json,'reserved_minor',dayu_platform.knowledge_numeric_json_v1(cash.reserved_minor)::json,'row_version',cash.row_version,
            'projection_sha256',cash.projection_sha256,'ledger_cursor',cash.ledger_cursor),
        'positions',positions,
        'reservation',pg_catalog.json_build_object('ordinal',0,'purpose','BUY_CASH_CEILING','resource_kind','CASH',
            'resource_identity_sha256',resource_identity_sha256,'amount_minor',dayu_platform.knowledge_numeric_json_v1(reserve_amount_minor)::json)
    ),1);
    intent_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_BUY_ADMISSION_RESERVE_INTENT_V1',intent_bytes);
    operation_key_sha256:=dayu_platform._economic_hash_v1_internal(
        'DAYU_BUY_ADMISSION_RESERVE_OPERATION_V1',pg_catalog.convert_to(intent_sha256::text,'UTF8'));
    effect_id:=dayu_platform._economic_uuid_v1_internal(
        pg_catalog.convert_to('BUY_ADMISSION_EFFECT_V1:'||intent_sha256::text,'UTF8'));
    admission_id:=dayu_platform._economic_uuid_v1_internal(
        pg_catalog.convert_to('BUY_ADMISSION_RECEIPT_V1:'||intent_sha256::text,'UTF8'));
    reservation_id:=dayu_platform._economic_uuid_v1_internal(
        pg_catalog.convert_to('BUY_ADMISSION_RESERVATION_V1:'||intent_sha256::text||':0','UTF8'));
    order_id:=dayu_platform._economic_uuid_v1_internal(
        pg_catalog.convert_to('BUY_ADMISSION_ORDER_V1:'||intent_sha256::text,'UTF8'));
    ledger_transaction_id:=dayu_platform._economic_uuid_v1_internal(
        pg_catalog.convert_to('BUY_ADMISSION_RESERVE_TX_V1:'||intent_sha256::text||':0','UTF8'));
    SELECT * INTO STRICT reserve_plan FROM dayu_shadow_execution._plan_buy_reserve_source_v1(
        inputs.line,cash,slot.execution_window_id,operation_key_sha256,admission_id,reservation_id,resource_identity_sha256);
    reserve_source:=reserve_plan.reserve_source;
    reserve_resources:=reserve_plan.reserve_resources;
    PERFORM dayu_shadow_execution._admit_execution_claim_v1(
        p_tenant,p_request,p_job,p_attempt,p_fence,p_raw_lease_token);
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SHADOW_BUY_ADMISSION_INPUT_INVALID';
END;
$intent$;

ALTER FUNCTION dayu_shadow_execution._plan_locked_buy_admission_v1(uuid,uuid,uuid,uuid,bigint,text)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._plan_locked_buy_admission_v1(uuid,uuid,uuid,uuid,bigint,text)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
