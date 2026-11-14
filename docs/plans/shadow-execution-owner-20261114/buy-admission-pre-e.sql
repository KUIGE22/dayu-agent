-- 首笔正额 BUY 的 v5 前像候选。依赖冻结矩阵生成的私有原生字段编码器。
-- 本路径使用单项版本组和原 77 字段 Q48 行。v5 的额外历史封套尚无定稿。
GRANT SELECT (lot_rounding,caution_cap_ppm,risk_t1_fallback_sha256,threshold_policy_version,threshold_policy_sha256,
              return_method_version,return_window_seconds,return_anchor_kind,return_anchor_timezone,
              brief_policy_version,brief_policy_sha256,billing_limitation_mode,row_version,created_at)
ON dayu_platform.quant_policy_snapshots TO dayu_platform_function_owner;
GRANT SELECT (delta_quantity,side,risk_direction,lot_size,reference_price_minor,required_cash_minor,no_trade_reason,created_at)
ON dayu_platform.baseline_allocation_lines TO dayu_platform_function_owner;

CREATE FUNCTION dayu_shadow_execution._admission_pre_e_entry_v5(p_name text,p_type text,p_value text)
RETURNS json LANGUAGE sql IMMUTABLE STRICT SECURITY INVOKER
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on
AS $body$
    SELECT pg_catalog.json_build_object('name',p_name,'sql_type',p_type,'value',p_value::json)
$body$;

CREATE FUNCTION dayu_shadow_execution._plan_locked_buy_admission_pre_e_v5(
    p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint
) RETURNS TABLE (
    pre_e_bytes bytea,intent_root char(64),operation_key char(64),effect_id uuid,admission_id uuid,reservation_id uuid,
    order_id uuid,ledger_transaction_id uuid,reserve_amount_minor numeric,resource_identity_sha256 char(64),
    line dayu_platform.trade_proposal_lines,risk dayu_platform.risk_verdicts,
    checkpoint_before dayu_platform.unit_arm_continuation_checkpoints,portfolio_before dayu_platform.shadow_portfolios,
    cash_before dayu_platform.shadow_cash_accounts,lots_before dayu_platform.shadow_position_lots[]
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_fill_control,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    request_row dayu_shadow_execution.shadow_execution_requests%ROWTYPE;
    simulation dayu_platform.quant_artifacts%ROWTYPE;
    captured record;
    source record;
    treatment_source record;
    source_snapshot json;
    reserve_wire json;
    simulation_wire json;
    lots_wire json;
    receipts_wire json;
    families_wire json;
BEGIN
    SELECT * INTO STRICT captured FROM dayu_shadow_execution._capture_locked_buy_admission_v1(
        p_tenant,p_request,p_job,p_attempt,p_fence);
    request_row:=dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    simulation:=captured.simulation_artifact;
    simulation_wire:=dayu_platform.parse_pg_retained_canonical_document_v1(simulation.inline_bytes);
    checkpoint_before:=captured.checkpoint_before;
    portfolio_before:=captured.portfolio_before;
    cash_before:=captured.cash_before;
    lots_before:=captured.lots_before;
    reserve_amount_minor:=(captured.reserve_plan->>'reserve_amount_minor')::numeric;
    resource_identity_sha256:=(captured.reserve_plan->>'resource_identity_sha256')::char(64);
    reserve_wire:=pg_catalog.convert_from((captured.reserve_plan->>'intent_bytes')::bytea,'UTF8')::json;

    -- 实际来源在资源锁后重选。Q09 同时绑定 Q12、Q22 和已核对费用的计划。
    SELECT pop.proposal,pop.line,pop.risk,m AS baseline,t AS treatment,p AS policy
    INTO STRICT source
    FROM dayu_shadow_execution._read_single_buy_population_v1(p_tenant,p_request) AS pop
    CROSS JOIN LATERAL (SELECT (pop.line).*) AS l
    JOIN dayu_platform.quant_experiment_units AS u USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id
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
    JOIN dayu_platform.treatment_lines AS t USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,arm_id,arm_code,
        portfolio_id,portfolio_version,portfolio_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id,
        baseline_allocation_batch_id,baseline_version,baseline_sha256,baseline_line_ordinal,baseline_line_sha256,
        treatment_line_id,treatment_line_version,treatment_line_sha256
    )
    JOIN dayu_platform.quant_policy_snapshots p
      ON (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
       = (u.tenant_id,u.policy_snapshot_id,u.policy_snapshot_version,u.policy_snapshot_sha256)
     AND (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
       = (b.tenant_id,b.policy_snapshot_id,b.policy_snapshot_version,b.policy_snapshot_sha256)
    WHERE b.state='SEALED' AND b.expected_line_count=1 AND p.state='SEALED'
      AND (m.line_ordinal,m.line_sha256)=(l.baseline_line_ordinal,l.baseline_line_sha256)
      AND (p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256,p.fee_tax_slippage_sha256)
        = ((reserve_wire->'policy'->>'id')::uuid,(reserve_wire->'policy'->>'version')::bigint,
           reserve_wire->'policy'->>'sha256',reserve_wire->'policy'->>'fee_sha256');
    line:=source.line;
    risk:=source.risk;
    SELECT * INTO STRICT treatment_source
    FROM dayu_shadow_execution._read_buy_checkpoint_treatment_source_v1(p_tenant,p_request);
    IF treatment_source.proposal_line IS DISTINCT FROM line
       OR treatment_source.execution_window_id IS DISTINCT FROM checkpoint_before.execution_window_id
       OR (line.line_sha256,risk.verdict_sha256) IS DISTINCT FROM
          (reserve_wire->'line'->>'sha256',reserve_wire->'risk'->>'sha256')
       OR (simulation_wire->'market'->'artifact'->>'artifact_content_sha256',
           (simulation_wire->'market'->'quote'->>'price_minor')::numeric,
           dayu_platform.knowledge_timestamp_json_v1((simulation_wire->'market'->'quote'->>'event_at')::timestamptz)::json #>> '{}')
          IS DISTINCT FROM (reserve_wire->'market'->>'artifact_sha256',
                            (reserve_wire->'market'->>'price_minor')::numeric,reserve_wire->'market'->>'event_at')
       OR simulation.state IS DISTINCT FROM 'SEALED' OR pg_catalog.cardinality(captured.reservations_before)<>0 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_BUY_ADMISSION_PRE_E_INVALID';
    END IF;
    source_snapshot:=pg_catalog.json_build_array(
        dayu_shadow_execution._admission_pre_e_native_v5(source.policy),
        dayu_shadow_execution._admission_pre_e_native_v5(source.proposal),
        pg_catalog.json_build_array(dayu_shadow_execution._admission_pre_e_native_v5(line)),
        dayu_shadow_execution._admission_pre_e_native_v5(risk),
        dayu_shadow_execution._admission_pre_e_native_v5(source.baseline),
        dayu_shadow_execution._admission_pre_e_native_v5(source.treatment));
    SELECT COALESCE(pg_catalog.json_agg(dayu_shadow_execution._admission_pre_e_native_v5(l) ORDER BY l.lot_id),'[]'::json)
    INTO lots_wire FROM pg_catalog.unnest(lots_before) l
    WHERE l.security_id=line.security_id AND l.currency=cash_before.currency;
    SELECT pg_catalog.json_agg(dayu_shadow_execution._admission_pre_e_native_v5(r)
                               ORDER BY r.projection_receipt_id,r.projection_receipt_version)
    INTO receipts_wire FROM pg_catalog.unnest(captured.economic_before::dayu_platform.shadow_projection_receipts[]) r;
    IF receipts_wire IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_BUY_ADMISSION_PRE_E_INVALID';
    END IF;

    SELECT pg_catalog.json_agg(dayu_shadow_execution._admission_pre_e_entry_v5(
        n.name,'integer',dayu_platform.knowledge_int4_json_v1(n.amount)) ORDER BY n.ordinal)
    INTO families_wire FROM (VALUES
        (1,'expected_order_event_count',2),(2,'expected_fill_count',0),(3,'expected_fee_accrual_count',0),
        (4,'expected_admission_reservation_membership_count',1),(5,'expected_reservation_delta_count',1),
        (6,'expected_ledger_transaction_count',1),(7,'expected_ledger_posting_count',2),
        (8,'expected_settlement_obligation_count',0),(9,'expected_checkpoint_count',0),
        (10,'expected_reversal_manifest_count',0),(11,'expected_cash_created_count',0),
        (12,'expected_cash_updated_count',1),(13,'expected_lot_created_count',0),(14,'expected_lot_updated_count',0)
    ) n(ordinal,name,amount);
    pre_e_bytes:=dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_array(
        pg_catalog.json_build_array(dayu_shadow_execution._admission_pre_e_entry_v5('schema_version','integer','5')),
        pg_catalog.json_build_array(
            dayu_shadow_execution._admission_pre_e_entry_v5('tenant_id','uuid',dayu_platform.knowledge_text_json_v1(p_tenant::text)),
            dayu_shadow_execution._admission_pre_e_entry_v5('request_id','uuid',dayu_platform.knowledge_text_json_v1(p_request::text)),
            dayu_shadow_execution._admission_pre_e_entry_v5('request_record_sha256','char(64)',
                dayu_platform.knowledge_bpchar_json_v1(request_row.request_record_sha256))),
        pg_catalog.json_build_array(
            dayu_shadow_execution._admission_pre_e_entry_v5('tenant_id','uuid',dayu_platform.knowledge_text_json_v1(simulation.tenant_id::text)),
            dayu_shadow_execution._admission_pre_e_entry_v5('artifact_id','uuid',dayu_platform.knowledge_text_json_v1(simulation.artifact_id::text)),
            dayu_shadow_execution._admission_pre_e_entry_v5('artifact_version','bigint',dayu_platform.knowledge_int8_json_v1(simulation.artifact_version)),
            dayu_shadow_execution._admission_pre_e_entry_v5('content_sha256','char(64)',
                dayu_platform.knowledge_bpchar_json_v1(simulation.artifact_content_sha256)),
            dayu_shadow_execution._admission_pre_e_entry_v5('schema_name','varchar(96)',dayu_platform.knowledge_text_json_v1(simulation.schema_name)),
            dayu_shadow_execution._admission_pre_e_entry_v5('schema_version','integer',dayu_platform.knowledge_int4_json_v1(simulation.schema_version)),
            dayu_shadow_execution._admission_pre_e_entry_v5('state','varchar(8)',dayu_platform.knowledge_text_json_v1(simulation.state))),
        source_snapshot->0,source_snapshot->1,source_snapshot->2,source_snapshot->3,source_snapshot->4,source_snapshot->5,
        dayu_shadow_execution._admission_pre_e_native_v5(portfolio_before),
        pg_catalog.json_build_array(dayu_shadow_execution._admission_pre_e_native_v5(cash_before)),
        lots_wire,'[]'::json,receipts_wire,
        pg_catalog.json_build_array(pg_catalog.json_build_array(
            dayu_shadow_execution._admission_pre_e_entry_v5('membership_ordinal','integer','0'),
            dayu_shadow_execution._admission_pre_e_entry_v5('reservation_purpose','varchar(32)','"BUY_CASH_CEILING"'),
            dayu_shadow_execution._admission_pre_e_entry_v5('resource_kind','varchar(8)','"CASH"'),
            dayu_shadow_execution._admission_pre_e_entry_v5('required_amount','numeric(38,0)',
                dayu_platform.knowledge_numeric_json_v1(reserve_amount_minor)),
            dayu_shadow_execution._admission_pre_e_entry_v5('cash_account_id','uuid',dayu_platform.knowledge_text_json_v1(cash_before.cash_account_id::text)),
            dayu_shadow_execution._admission_pre_e_entry_v5('cash_currency','char(3)',dayu_platform.knowledge_bpchar_json_v1(cash_before.currency)),
            dayu_shadow_execution._admission_pre_e_entry_v5('position_lot_id','uuid','null'),
            dayu_shadow_execution._admission_pre_e_entry_v5('position_security_id','uuid','null'),
            dayu_shadow_execution._admission_pre_e_entry_v5('position_lot_creation_sha256','char(64)','null'),
            dayu_shadow_execution._admission_pre_e_entry_v5('resource_identity_sha256','char(64)',
                dayu_platform.knowledge_bpchar_json_v1(resource_identity_sha256)))),
        families_wire,
        pg_catalog.json_build_array(pg_catalog.json_build_array(
            dayu_shadow_execution._admission_pre_e_entry_v5('member_ordinal','integer','0'),
            dayu_shadow_execution._admission_pre_e_entry_v5('role','varchar(32)','"RESERVE_CASH"'),
            dayu_shadow_execution._admission_pre_e_entry_v5('kind','varchar(16)','"RESERVE"'),
            dayu_shadow_execution._admission_pre_e_entry_v5('amount','numeric(38,0)',dayu_platform.knowledge_numeric_json_v1(reserve_amount_minor)),
            dayu_shadow_execution._admission_pre_e_entry_v5('currency','char(3)',dayu_platform.knowledge_bpchar_json_v1(cash_before.currency)),
            dayu_shadow_execution._admission_pre_e_entry_v5('security_id','uuid',dayu_platform.knowledge_text_json_v1(line.security_id::text)),
            dayu_shadow_execution._admission_pre_e_entry_v5('debit_account_kind','varchar(32)','"CASH_RESERVED"'),
            dayu_shadow_execution._admission_pre_e_entry_v5('credit_account_kind','varchar(32)','"CASH_AVAILABLE"'))),
        dayu_platform._economic_q048_full_json_v1_internal(checkpoint_before)::json
    ),1);
    intent_root:=dayu_platform._economic_hash_v1_internal('DAYU_ADMISSION_PRE_E_INTENT_V5',pre_e_bytes);
    operation_key:=dayu_platform._economic_hash_v1_internal('DAYU_ADMISSION_OPERATION_KEY_V5',
        pg_catalog.convert_to(intent_root::text,'UTF8'));
    effect_id:=dayu_platform._economic_uuid_v1_internal(pg_catalog.convert_to('ADMISSION_EFFECT_V5:'||intent_root,'UTF8'));
    admission_id:=dayu_platform._economic_uuid_v1_internal(pg_catalog.convert_to('ADMISSION_RECEIPT_V5:'||intent_root,'UTF8'));
    reservation_id:=dayu_platform._economic_uuid_v1_internal(pg_catalog.convert_to('ADMISSION_RESERVATION_V5:'||intent_root||':0','UTF8'));
    order_id:=dayu_platform._economic_uuid_v1_internal(pg_catalog.convert_to('ADMISSION_ORDER_V6:'||intent_root,'UTF8'));
    ledger_transaction_id:=dayu_platform._economic_uuid_v1_internal(pg_catalog.convert_to('ADMISSION_RESERVE_TX_V8:'||intent_root||':0','UTF8'));
    PERFORM dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_BUY_ADMISSION_PRE_E_INVALID';
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._admission_pre_e_entry_v5(text,text,text) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._plan_locked_buy_admission_pre_e_v5(uuid,uuid,uuid,uuid,bigint)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._admission_pre_e_entry_v5(text,text,text),
    dayu_shadow_execution._plan_locked_buy_admission_pre_e_v5(uuid,uuid,uuid,uuid,bigint)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
