-- 首次合成开仓基线需要已封存的经济捕获以及同一原生决策范围内的行情来源。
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

-- 仅在同一锁定开仓切点，连接原 Q17、Q74 及已核验的创设分录。
CREATE FUNCTION dayu_platform._select_staged_o16_opening_sell_lot_v1(
    p_opening dayu_platform.shadow_projection_receipts,p_lots dayu_platform.shadow_position_lots[],
    p_transactions dayu_platform.shadow_ledger_transactions[],p_postings dayu_platform.shadow_ledger_postings[],
    p_security uuid,p_lot_size numeric
) RETURNS json LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' SET DateStyle='ISO,YMD' AS $body$
DECLARE
    lot dayu_platform.shadow_position_lots%ROWTYPE;
    receipt dayu_platform.shadow_projection_receipts%ROWTYPE;
    transaction_row dayu_platform.shadow_ledger_transactions%ROWTYPE;
    lineage json[];
    invalid constant text:='O16_BASELINE_SELL_LOT_LINEAGE_REQUIRED';
BEGIN
    SELECT l.* INTO lot FROM unnest(p_lots) l
    WHERE l.security_id=p_security AND l.settled_quantity-l.reserved_quantity>=p_lot_size
    ORDER BY l.acquired_market_date,l.lot_id LIMIT 1;
    IF NOT FOUND THEN RETURN json_build_object('kind','ABSENT'); END IF;

    SELECT r.* INTO STRICT receipt FROM dayu_platform.shadow_projection_receipts r
    WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,
           r.arm_id,r.arm_code,r.portfolio_id,r.portfolio_version,r.portfolio_sha256)
        =(lot.tenant_id,lot.experiment_id,lot.experiment_version,lot.experiment_config_sha256,
          lot.arm_id,lot.arm_code,lot.portfolio_id,lot.portfolio_version,lot.portfolio_sha256)
      AND (r.subject_kind,r.lot_id,r.economic_operation_key_sha256)=('LOT',lot.lot_id,p_opening.economic_operation_key_sha256);
    IF (receipt.lot_security_id,receipt.lot_creation_sha256,receipt.observed_row_version,receipt.observed_projection_sha256,
        receipt.economic_commit_ordinal,receipt.economic_manifest_root_sha256,receipt.economic_commit_sha256,
        receipt.observed_at,receipt.created_at,receipt.projection_receipt_version)
       IS DISTINCT FROM (lot.security_id,lot.lot_creation_sha256,lot.row_version,lot.projection_sha256,
           p_opening.economic_commit_ordinal,p_opening.economic_manifest_root_sha256,p_opening.economic_commit_sha256,
           p_opening.created_at,p_opening.created_at,1)
       OR receipt.projection_receipt_id IS DISTINCT FROM dayu_platform._economic_uuid_v1_internal(
           convert_to(p_opening.economic_operation_key_sha256::text||':LOT:'||lot.lot_id::text||':'||lot.row_version::text,'UTF8'))
       OR receipt.projection_receipt_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
           'DAYU_SHADOW_PROJECTION_RECEIPT_V1',convert_to(dayu_platform._economic_q074_hash_json_v1_internal(receipt),'UTF8')) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT t.* INTO STRICT transaction_row FROM unnest(p_transactions) t
    JOIN unnest(p_postings) p USING (tenant_id,ledger_transaction_id,transaction_version)
    WHERE (p.posting_ordinal,p.account_kind,p.position_lot_id,p.position_security_id,p.position_lot_creation_sha256)
        =(0,'POSITION_AVAILABLE',lot.lot_id,lot.security_id,lot.lot_creation_sha256)
      AND (t.transaction_kind,t.economic_commit_ordinal,t.economic_manifest_root_sha256,t.economic_commit_sha256)
        =('OPENING',p_opening.economic_commit_ordinal,p_opening.economic_manifest_root_sha256,p_opening.economic_commit_sha256);
    lineage:=ARRAY[dayu_platform._encode_o16_opening_physical_row_v1(19,to_json(transaction_row))]
        ||ARRAY(SELECT dayu_platform._encode_o16_opening_physical_row_v1(20,to_json(p)) FROM unnest(p_postings) p
                 WHERE (p.tenant_id,p.ledger_transaction_id,p.transaction_version)
                    =(transaction_row.tenant_id,transaction_row.ledger_transaction_id,transaction_row.transaction_version)
                 ORDER BY p.posting_ordinal);
    IF cardinality(lineage)<>3 THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    RETURN json_build_object('kind','SELECTED','lot',dayu_platform._encode_o16_opening_physical_row_v1(17,to_json(lot)),
        'creation_lineage',to_json(lineage),
        'projection_receipt',dayu_platform._encode_o16_opening_physical_row_v1(74,to_json(receipt)),
        'available_quantity',lot.settled_quantity-lot.reserved_quantity);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_platform._select_staged_o16_opening_sell_lot_v1(dayu_platform.shadow_projection_receipts,
    dayu_platform.shadow_position_lots[],dayu_platform.shadow_ledger_transactions[],dayu_platform.shadow_ledger_postings[],uuid,numeric)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._select_staged_o16_opening_sell_lot_v1(dayu_platform.shadow_projection_receipts,
    dayu_platform.shadow_position_lots[],dayu_platform.shadow_ledger_transactions[],dayu_platform.shadow_ledger_postings[],uuid,numeric)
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
    input_snapshot_sources json,unit_source_evidence json,unit_population json,retained_capture json,selected_sell_lot json,
    native_policy dayu_platform.quant_policy_snapshots,native_unit dayu_platform.quant_experiment_units,
    native_portfolio dayu_platform.shadow_portfolios,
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
    selected_sell_lot:=CASE WHEN raw_settled_target_quantity<current_settled_quantity THEN
        dayu_platform._select_staged_o16_opening_sell_lot_v1(ctx.opening_commit,ctx.lots,ctx.transactions,
            ctx.postings,p_security,ctx.lot_size) ELSE json_build_object('kind','ABSENT') END;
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
    native_portfolio:=ctx.portfolio;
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
