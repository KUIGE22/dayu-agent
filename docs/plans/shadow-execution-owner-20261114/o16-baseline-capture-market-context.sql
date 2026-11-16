-- 首次合成 Q0 基线需要已封存的经济捕获以及同一原生决策范围内的行情来源。
CREATE FUNCTION dayu_platform._staged_o16_baseline_source_set_v1(p_tenant uuid,p_path json[],p_sources json[])
RETURNS json LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on AS $body$
DECLARE
    schema constant json:='{"schema_name":"investment.baseline-input-snapshot","schema_version":1}';
    result json;
BEGIN
    result:=json_build_object('declared_count',cardinality(p_sources),'sources',to_json(p_sources),'sources_root_sha256',
        dayu_platform._economic_hash_v1_internal('DAYU_WHOLE_SOURCE_SET_V1',
            dayu_platform.encode_pg_retained_json_value_v1(json_build_object('tenant_id',p_tenant,
                'enclosing_schema',schema,'field_path',to_json(p_path),'declared_count',cardinality(p_sources),
                'sources',to_json(p_sources)),1)));
    PERFORM dayu_platform.check_pg_retained_whole_source_set_v1(result,p_tenant,schema,p_path);
    RETURN result;
END;
$body$;
ALTER FUNCTION dayu_platform._staged_o16_baseline_source_set_v1(uuid,json[],json[])
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._staged_o16_baseline_source_set_v1(uuid,json[],json[])
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE FUNCTION dayu_platform._read_staged_o16_baseline_capture_market_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character,
    p_batch uuid,p_batch_version bigint,p_batch_sha character,
    p_unit uuid,p_unit_version bigint,p_unit_sha character,p_candidate uuid,p_security uuid,
    p_portfolio uuid,p_portfolio_version bigint,p_portfolio_sha character
) RETURNS TABLE (baseline_scope json,input_artifact_id uuid,unit_row json,own_economic_capture json,
    funding json,opening json,settlement_account json,policy json,strategy_weights json,knowledge json,
    mark_selection json,reference_selection json,historical_instrument json,execution_instrument json,
    market_sources json,derived_nav_minor numeric,first_capture_at timestamptz,programme json,currency_unit json,
    declared_weight json,current_settled_quantity numeric,economic_target_quantity numeric,raw_settled_target_quantity numeric,
    input_snapshot_sources json,unit_source_evidence json,unit_population json,retained_capture json,
    native_policy dayu_platform.quant_policy_snapshots,native_unit dayu_platform.quant_experiment_units,
    lot_size numeric,reference_price_minor numeric,available_cash_minor numeric)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' SET DateStyle='ISO,YMD' AS $body$
DECLARE
    ctx record;
    captured dayu_platform.quant_artifacts%ROWTYPE;
    retained json;
    scope_row dayu_platform.baseline_allocation_batches%ROWTYPE;
    ids record;
    mark record;
    ref record;
    settlement record;
    population record;
    sources json[];
    direct_roster json[];
    programme_path json[]:=ARRAY[json_build_object('kind','FIELD','name','programme'),
                                json_build_object('kind','FIELD','name','evidence_sources')];
BEGIN
    SELECT * INTO STRICT ctx FROM dayu_platform._read_o16_first_opening_context_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha,
        p_unit,p_unit_version,p_unit_sha,p_candidate,p_security,p_portfolio,p_portfolio_version,p_portfolio_sha);
    SELECT * INTO STRICT captured FROM dayu_platform._seal_staged_o16_economic_capture_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha,
        p_unit,p_unit_version,p_unit_sha,p_candidate,p_security,p_portfolio,p_portfolio_version,p_portfolio_sha,false);
    retained:=dayu_platform.parse_pg_retained_canonical_document_v1(captured.inline_bytes);
    retained_capture:=retained;
    own_economic_capture:=json_build_object('tenant_id',captured.tenant_id,'artifact_id',captured.artifact_id,
        'artifact_version',captured.artifact_version,'artifact_content_sha256',captured.artifact_content_sha256,
        'schema_name',captured.schema_name,'schema_version',captured.schema_version,'state',captured.state,
        'producer_receipt_schema_name',captured.producer_receipt_schema_name,
        'producer_receipt_schema_version',captured.producer_receipt_schema_version,
        'producer_receipt_sha256',captured.producer_receipt_sha256);
    PERFORM dayu_platform._rr_t_sealedartifactidentityv1_f2d51428(own_economic_capture);
    scope_row:=json_populate_record(NULL::dayu_platform.baseline_allocation_batches,
        json_build_object('tenant_id',p_tenant,'experiment_id',p_experiment,'experiment_version',p_experiment_version,
        'experiment_config_sha256',p_experiment_sha,'decision_batch_id',p_batch,'decision_batch_version',p_batch_version,
        'decision_batch_sha256',p_batch_sha,'arm_id',(ctx.slot).arm_id,'arm_code',(ctx.slot).arm_code,
        'portfolio_id',p_portfolio,'portfolio_version',p_portfolio_version,'portfolio_sha256',p_portfolio_sha,
        'baseline_version',1));
    SELECT * INTO STRICT ids FROM dayu_platform._derive_o16_baseline_ids_v2(scope_row);
    input_artifact_id:=ids.input_artifact_id;
    baseline_scope:=json_build_object('tenant_id',p_tenant,'experiment',retained->'scope'->'experiment',
        'decision_batch',dayu_platform._encode_o16_opening_physical_row_v1(13,to_json(ctx.batch)),
        'arm',retained->'scope'->'arm','portfolio',retained->'economic_head',
        'baseline_allocation_batch_id',ids.baseline_id,'baseline_version',1);
    PERFORM dayu_platform._rr_t_baselinescopev1_7f26c0f2(baseline_scope);
    unit_row:=dayu_platform._encode_o16_opening_physical_row_v1(12,to_json(ctx.unit));
    SELECT * INTO STRICT mark FROM dayu_platform._read_o16_r21_valuation_marks_v1(p_tenant,p_unit,p_unit_version,p_unit_sha);
    SELECT * INTO STRICT ref FROM dayu_platform._read_o16_r21_prior_close_v1(
        p_tenant,p_unit,p_unit_version,p_unit_sha,(ctx.slot).decision_slot_id);
    SELECT * INTO STRICT settlement FROM dayu_platform._resolve_o16_r21_opening_settlement_v1(
        p_tenant,p_unit,p_unit_version,p_unit_sha,(ctx.slot).decision_slot_id,p_portfolio,p_portfolio_version,p_portfolio_sha);
    funding:=retained->'funding';
    opening:=retained->'opening';
    knowledge:=ref.market_knowledge;
    historical_instrument:=ctx.unit_policy_context->'historical_instrument';
    execution_instrument:=ctx.unit_policy_context->'execution_instrument';
    IF mark.security_id IS DISTINCT FROM p_security OR ref.security_id IS DISTINCT FROM p_security
       OR mark.market_knowledge::jsonb IS DISTINCT FROM knowledge::jsonb
       OR (ref.selected_quote->'instrument')::jsonb IS DISTINCT FROM historical_instrument::jsonb
       OR (mark.selected_quote->'instrument')::jsonb IS DISTINCT FROM historical_instrument::jsonb
       OR settlement.funding_artifact::jsonb IS DISTINCT FROM funding::jsonb
       OR settlement.opening_artifact::jsonb IS DISTINCT FROM opening::jsonb
       OR settlement.settlement_cash_account_id IS DISTINCT FROM (ctx.cash).cash_account_id THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_BASELINE_CAPTURE_MARKET_INVALID';
    END IF;
    PERFORM dayu_platform._rr_t_knowledgewindowv1_a9ed219d(knowledge);
    PERFORM dayu_platform._rr_t_instrumentselectionv1_46ccea60(historical_instrument);
    PERFORM dayu_platform._rr_t_instrumentselectionv1_46ccea60(execution_instrument);
    mark_selection:=json_build_object('source',mark.market_artifact,'record_ordinal',mark.quote_ordinal,
        'purpose','MARK','security_id',p_security);
    reference_selection:=json_build_object('source',ref.market_artifact,'record_ordinal',ref.selected_quote->'ordinal',
        'purpose','OFFICIAL_UNADJUSTED_CLOSE','security_id',p_security);
    PERFORM dayu_platform._rr_t_quoteselectionv1_56413326(mark_selection);
    PERFORM dayu_platform._rr_t_quoteselectionv1_56413326(reference_selection);
    settlement_account:=json_build_object('opening',opening,'funding_cash_ordinal',settlement.funding_ordinal,
        'cash_account',retained->'cash_accounts'->'rows'->0);
    PERFORM dayu_platform._rr_t_accountselectionv1_2de9c9b7(settlement_account);
    policy:=ctx.policy_artifact;
    strategy_weights:=ctx.weight_artifact;
    first_capture_at:=captured.created_at;
    -- 首开仓无未结算持仓。按确认过的 Q16 余额、全部 Q17 数量及已审 Q06 估值计算。
    SELECT (ctx.cash).balance_minor + coalesce(sum(l.quantity*mark.mark_price_minor),0),
           coalesce(sum(l.settled_quantity),0)
      INTO derived_nav_minor,current_settled_quantity FROM unnest(ctx.lots) l;
    PERFORM dayu_platform._rr_t_i38nonnegative_2d32fd02(to_json(derived_nav_minor));
    PERFORM dayu_platform._rr_t_i38nonnegative_2d32fd02(to_json(current_settled_quantity));
    IF ctx.target_weight_ppm<>0 AND ref.reference_price_minor=0 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_BASELINE_REFERENCE_UNAVAILABLE';
    END IF;
    economic_target_quantity:=CASE WHEN ctx.target_weight_ppm=0 THEN 0
        ELSE div(derived_nav_minor*ctx.target_weight_ppm,1000000*ref.reference_price_minor) END;
    PERFORM dayu_platform._rr_t_i38nonnegative_2d32fd02(to_json(economic_target_quantity));
    raw_settled_target_quantity:=economic_target_quantity;
    declared_weight:=ctx.weight_document->'strategy_weight_plan'->0;
    PERFORM dayu_platform._rr_t_weightentryv1_4a59e019(declared_weight);
    currency_unit:=ctx.unit_policy_context->'currency_unit';
    PERFORM dayu_platform._rr_t_currencyunitv1_6fd1494e(currency_unit);
    programme:=ctx.weight_document->'programme';
    PERFORM dayu_platform.check_pg_retained_whole_source_set_v1(programme->'evidence_sources',p_tenant,
        ctx.weight_document->'header'->'schema',programme_path);
    sources:=ARRAY(SELECT value FROM json_array_elements(programme->'evidence_sources'->'sources') WITH ORDINALITY s
                  ORDER BY s.ordinality);
    programme:=jsonb_set(programme::jsonb,ARRAY['evidence_sources'],
        dayu_platform._staged_o16_baseline_source_set_v1(p_tenant,programme_path,sources)::jsonb,false)::json;
    PERFORM dayu_platform._rr_t_strategyprogrammev1_5910048c(programme);
    -- 按市场工件、两份原审核回执的来源顺序和执行策略的独立映射生成本阶段市场清单。
    direct_roster:=ARRAY[
        dayu_platform.binding_pg_retained_source_v1(mark.market_artifact,'MARKET_PRICE',0),
        dayu_platform.binding_pg_retained_source_v1(ref.market_artifact,'MARKET_PRICE',1)]
        ||ARRAY(SELECT value FROM json_array_elements(mark.market_source_refs) WITH ORDINALITY s ORDER BY s.ordinality)
        ||ARRAY(SELECT value FROM json_array_elements(ref.market_source_refs) WITH ORDINALITY s ORDER BY s.ordinality)
        ||ARRAY[dayu_platform.binding_pg_retained_source_v1(execution_instrument->'source','INSTRUMENT',0),
                dayu_platform.binding_pg_retained_source_v1(ref.session_schedule_artifact,'CALENDAR',0)];
    sources:=dayu_platform.firstunique_pg_retained_roster_v1(direct_roster);
    market_sources:=dayu_platform._staged_o16_baseline_source_set_v1(p_tenant,
        ARRAY[json_build_object('kind','FIELD','name','market_sources')],sources);
    SELECT * INTO STRICT population FROM dayu_platform._read_staged_o16_unit_sources_v1(ctx.unit,
        ref.market_artifact,ref.data_snapshot_sha256,mark.market_artifact,mark.valuation_snapshot_sha256,knowledge);
    input_snapshot_sources:=population.input_snapshot_sources;
    unit_source_evidence:=population.unit_source_evidence;
    unit_population:=population.unit_population;
    native_policy:=ctx.policy;
    native_unit:=ctx.unit;
    lot_size:=ctx.lot_size;
    reference_price_minor:=ref.reference_price_minor;
    available_cash_minor:=(ctx.cash).balance_minor-(ctx.cash).reserved_minor;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_BASELINE_CAPTURE_MARKET_INVALID';
END;
$body$;
ALTER FUNCTION dayu_platform._read_staged_o16_baseline_capture_market_v1(
    uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,uuid,uuid,uuid,bigint,character)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_staged_o16_baseline_capture_market_v1(
    uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,uuid,uuid,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
