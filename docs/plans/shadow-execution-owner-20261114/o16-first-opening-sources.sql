-- 复核首次单证券 Q0 开仓的输入来源。执行报价仍使用已批准的 BUY/FILL 配置。
CREATE FUNCTION dayu_platform._read_o16_first_opening_sources_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character,
    p_batch uuid,p_batch_version bigint,p_batch_sha character,
    p_unit uuid,p_unit_version bigint,p_unit_sha character,p_candidate uuid,p_security uuid,
    p_portfolio uuid,p_portfolio_version bigint,p_portfolio_sha character
) RETURNS TABLE (
    unit dayu_platform.quant_experiment_units,
    slot dayu_platform.quant_decision_slots,
    portfolio dayu_platform.shadow_portfolios,
    opening_commit dayu_platform.shadow_projection_receipts,
    cash dayu_platform.shadow_cash_accounts,
    lots dayu_platform.shadow_position_lots[],
    transactions dayu_platform.shadow_ledger_transactions[],
    postings dayu_platform.shadow_ledger_postings[],
    opening_at timestamptz,
    policy dayu_platform.quant_policy_snapshots,
    policy_artifact json,
    weight_artifact json,
    weight_document json,
    target_weight_ppm integer,
    normalized_weight_plan_sha256 character,
    fee_projection jsonb,
    market_artifact json,
    market_event_snapshot_sha256 character,
    calendar_artifact json,
    unit_policy_artifact json,
    fill_reference_quote json,
    fill_reference_raw_bytes bytea,
    fill_reference_price_minor numeric,
    lot_size numeric,
    fill_reference_config_hash character,
    fill_reference_knowledge_cutoff_at timestamptz
)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    population record;
    opening_source record;
    sealed dayu_o08_policy_source.seal_receipts_v1%ROWTYPE;
    approval dayu_o08_policy_source.approvals_v1%ROWTYPE;
    verified_policy record;
    weights record;
    approved_market record;
    policy_scope character(64);
    policy_document json;
    weight_entry json;
    unit_weights json;
    invalid constant text:='O16_FIRST_OPENING_SOURCE_INVALID';
BEGIN
    -- 第一个调用完成 owner 检查、RR 约束和 Q10→Q13→Q12 锁定。
    SELECT * INTO STRICT population FROM dayu_platform._read_o26_eligible_population_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,
        p_batch,p_batch_version,p_batch_sha,p_unit,p_unit_version,p_unit_sha,p_candidate,p_security);
    IF (population.batch).expected_unit_count IS DISTINCT FROM 1 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    unit:=population.unit;
    slot:=population.slots[1];
    SELECT * INTO STRICT opening_source FROM dayu_platform._read_o26_eligible_opening_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,slot.arm_id,slot.arm_code,
        p_portfolio,p_portfolio_version,p_portfolio_sha);
    IF EXISTS (
        SELECT 1 FROM unnest(opening_source.lots) l
        WHERE l.security_id IS DISTINCT FROM p_security
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    portfolio:=opening_source.portfolio;
    opening_commit:=opening_source.opening;
    cash:=opening_source.cash;
    lots:=opening_source.lots;
    transactions:=opening_source.transactions;
    postings:=opening_source.postings;
    opening_at:=opening_source.as_of_at;

    -- 以当前 Q10/Q12 的全键读取原 O08 守卫封存的策略及批准来源。
    SELECT r.* INTO STRICT sealed FROM dayu_o08_policy_source.seal_receipts_v1 r
    WHERE (r.tenant_id,r.policy_snapshot_id,r.policy_snapshot_version,r.policy_snapshot_sha256)
        =(p_tenant,unit.policy_snapshot_id,unit.policy_snapshot_version,unit.policy_snapshot_sha256);
    policy:=sealed.sealed_policy;
    policy_scope:=dayu_platform._staged_o08_policy_scope_v1(
        p_tenant,unit.policy_snapshot_id,unit.policy_snapshot_version);
    SELECT * INTO STRICT verified_policy FROM dayu_platform._read_staged_o08_policy_source_v1(
        p_tenant,sealed.aggregate_artifact_id,sealed.aggregate_artifact_version,
        sealed.aggregate_content_sha256,policy_scope);
    IF verified_policy.policy_bytes IS DISTINCT FROM policy.policy_bytes
       OR verified_policy.producer_receipt_sha256 IS DISTINCT FROM sealed.aggregate_receipt_sha256
       OR policy.currency IS DISTINCT FROM portfolio.base_currency
       OR policy.sealed_at>opening_at THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    policy_artifact:=verified_policy.aggregate_identity;
    policy_document:=dayu_platform.parse_pg_retained_canonical_document_v1(policy.policy_bytes);
    SELECT a.* INTO STRICT approval FROM dayu_o08_policy_source.approvals_v1 a
    WHERE (a.tenant_id,a.policy_scope_sha256)=(p_tenant,policy_scope);
    weight_artifact:=policy_document->'strategy_weight_source';
    SELECT * INTO STRICT weights FROM dayu_o08_policy_source._read_inline_v1(
        p_tenant,weight_artifact,approval.direct_sources->0->>'inline_bytes_sha256',
        'investment.strategy-weight-source',approval.approved_at);
    weight_document:=weights.document;
    unit_weights:=weight_document->'strategy_weight_plan';
    SELECT value INTO STRICT weight_entry FROM json_array_elements(unit_weights)
    WHERE (value->>'security_id')::uuid=p_security;
    IF json_array_length(unit_weights) IS DISTINCT FROM 1
       OR policy_document->>'strategy_profile' IS DISTINCT FROM 'NAV_DECLARED_WEIGHT_PENDING_AWARE_V1' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    target_weight_ppm:=(weight_entry->>'target_weight_ppm')::integer;
    -- 保留 Q09 原权重承诺，同时从经审核的 W01 行派生 R21 的规范 UUID 清单。
    normalized_weight_plan_sha256:=dayu_platform._economic_hash_v1_internal(
        'DAYU_BASELINE_TARGET_WEIGHT_PLAN_V1',dayu_platform.encode_pg_retained_json_value_v1(
            json_build_array(json_build_object('security_id',p_security,'target_weight_ppm',target_weight_ppm)),1));
    fee_projection:=dayu_platform.fee_policy_projection_json_v1(policy)::jsonb;

    SELECT * INTO STRICT approved_market FROM dayu_shadow_execution._read_shadow_q0_approved_market_v1(
        p_tenant,p_unit,p_unit_version,p_unit_sha,slot.decision_slot_id);
    market_artifact:=approved_market.market_artifact;
    market_event_snapshot_sha256:=approved_market.market_event_snapshot_sha256;
    calendar_artifact:=approved_market.calendar_artifact;
    unit_policy_artifact:=approved_market.unit_policy_artifact;
    fill_reference_quote:=approved_market.quote;
    fill_reference_raw_bytes:=approved_market.quote_raw_bytes;
    fill_reference_price_minor:=approved_market.reference_price_minor;
    lot_size:=approved_market.lot_size;
    fill_reference_config_hash:=approved_market.config_hash;
    fill_reference_knowledge_cutoff_at:=approved_market.knowledge_cutoff_at;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._read_o16_first_opening_sources_v1(
    uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,uuid,uuid,uuid,bigint,character
) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_o16_first_opening_sources_v1(
    uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,uuid,uuid,uuid,bigint,character
) FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
