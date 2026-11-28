-- 单元和整批输入共用原 P08 封套与 V2 指纹。调用方提供已经锁定并验证的父项。
CREATE FUNCTION dayu_platform._encode_staged_o16_baseline_input_v1(
    p_tenant uuid,p_context json,p_units json,p_expected_bytes bytea
) RETURNS TABLE (document json,canonical_bytes bytea,input_fingerprint character)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    ctx record;
    retained json;
    unit_row json;
    unit_roster json[]:=ARRAY[]::json[];
    roster json[];
    top_sources json;
    capture_authority json;
    authority_binding text;
    authority_bytes bytea;
    stamp text;
    profile json;
    logical_input json;
    schema constant json:='{"schema_name":"investment.baseline-input-snapshot","schema_version":1}';
    authority_schema constant json:='{"schema_name":"investment.shadow-capture-authority","schema_version":1}';
    decoder constant json:='{"schema_name":"investment.baseline-input-snapshot-decoder","schema_version":1}';
    algorithm constant json:='{"schema_name":"investment.o16-baseline-materialization","schema_version":2}';
    binding_sha constant text:='3cfb3fb2a17bd19625b1c678891fcabb0d7ba591ce2cd3ee52ee11b1a922ae10';
BEGIN
    SELECT * INTO STRICT ctx FROM json_to_record(p_context) AS verified(
        baseline_scope json,programme json,knowledge json,input_snapshot_sources json,
        policy json,strategy_weights json,own_economic_capture json,market_sources json,
        funding json,opening json,derived_nav_minor numeric,currency_unit json,first_capture_at timestamptz,retained_capture json);
    retained:=ctx.retained_capture;
    stamp:=to_char(ctx.first_capture_at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"');
    PERFORM dayu_platform._rr_t_timestampv1_4a121f84(to_json(stamp));
    IF retained->>'captured_at' IS DISTINCT FROM stamp THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_BASELINE_CAPTURE_AUTHORITY_INVALID';
    END IF;
    FOR unit_row IN SELECT value FROM json_array_elements(p_units) LOOP
        PERFORM dayu_platform._rr_t_baselineunitv1_a527129b(unit_row);
        unit_roster:=unit_roster||ARRAY[dayu_platform.binding_pg_retained_source_v1(
            unit_row->'mark'->'value'->'source','MARKET_PRICE',3)];
        IF unit_row->'reference'->>'kind'='VALUE' THEN
            unit_roster:=array_append(unit_roster,dayu_platform.binding_pg_retained_source_v1(
                unit_row->'reference'->'value'->'source','MARKET_PRICE',4));
        END IF;
        unit_roster:=unit_roster||ARRAY[
            dayu_platform.binding_pg_retained_source_v1(unit_row->'historical_instrument'->'value'->'source','INSTRUMENT',5),
            dayu_platform.binding_pg_retained_source_v1(unit_row->'execution_instrument'->'value'->'source','INSTRUMENT',6)];
    END LOOP;
    -- 原直接来源顺序在前，追加各个已经独立验证的来源集合。按身份和角色保留首次出现。
    roster:=dayu_platform.firstunique_pg_retained_roster_v1(ARRAY[
        dayu_platform.binding_pg_retained_source_v1(ctx.own_economic_capture,'OWN_CAPTURE',0),
        dayu_platform.binding_pg_retained_source_v1(ctx.policy,'POLICY',1),
        dayu_platform.binding_pg_retained_source_v1(ctx.strategy_weights,'STRATEGY_WEIGHTS',2)
        ]||unit_roster||ARRAY[
        dayu_platform.binding_pg_retained_source_v1(ctx.knowledge->'calendar','CALENDAR',7),
        dayu_platform.binding_pg_retained_source_v1(ctx.knowledge->'timezone_material','TIMEZONE_MATERIAL',8),
        dayu_platform.binding_pg_retained_source_v1(ctx.funding,'FUNDING',9),
        dayu_platform.binding_pg_retained_source_v1(ctx.opening,'OPENING',10)]
        ||ARRAY(SELECT value FROM json_array_elements(ctx.input_snapshot_sources->'sources') WITH ORDINALITY s ORDER BY s.ordinality)
        ||ARRAY(SELECT value FROM json_array_elements(ctx.market_sources->'sources') WITH ORDINALITY s ORDER BY s.ordinality)
        ||ARRAY(SELECT r.value FROM json_array_elements(p_units) WITH ORDINALITY u
                 CROSS JOIN LATERAL json_array_elements(u.value->'source_evidence'->'sources') WITH ORDINALITY r
                 ORDER BY u.ordinality,r.ordinality)
        ||ARRAY(SELECT value FROM json_array_elements(ctx.programme->'evidence_sources'->'sources') WITH ORDINALITY s ORDER BY s.ordinality));
    top_sources:=dayu_platform._staged_o16_baseline_source_set_v1(p_tenant,
        ARRAY[json_build_object('kind','FIELD','name','sources')],roster);
    authority_binding:=dayu_platform._economic_hash_v1_internal('DAYU_STAGED_O16_CAPTURE_AUTHORITY_SCHEMA_V1',
        dayu_platform.encode_pg_retained_json_value_v1(json_build_array(authority_schema,'BASELINE',
            'tenant_id','scope','first_capture_at','economic_head','native_rowset_root_sha256','source_root_manifest_sha256'),1));
    authority_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema_name',authority_schema->'schema_name','schema_version',1,'tenant_id',p_tenant,
        'scope',retained->'scope','capture_kind','BASELINE','first_capture_at',stamp,'economic_head',retained->'economic_head',
        'native_rowset_root_sha256',dayu_platform._economic_hash_v1_internal('DAYU_STAGED_O16_RETAINED_ECONOMIC_ROWS_V1',
            dayu_platform.encode_pg_retained_json_value_v1(json_build_array(retained->'economic_head',retained->'cash_accounts',
                retained->'position_lots',retained->'reservations',retained->'economic_commits',retained->'settlement_obligations',
                retained->'settlement_events',retained->'orders',retained->'admissions',retained->'reservation_memberships',
                retained->'order_events',retained->'fills',retained->'fee_accruals',retained->'projection_receipts',
                retained->'supporting_rows'),1)),
        'source_root_manifest_sha256',dayu_platform._economic_hash_v1_internal('DAYU_STAGED_O16_BASELINE_SOURCE_ROOTS_V1',
            dayu_platform.encode_pg_retained_json_value_v1(to_json(
                 ARRAY[ctx.input_snapshot_sources->'sources_root_sha256',ctx.market_sources->'sources_root_sha256']
                 ||ARRAY(SELECT value->'source_evidence'->'sources_root_sha256'
                         FROM json_array_elements(p_units) WITH ORDINALITY u ORDER BY u.ordinality)
                 ||ARRAY[ctx.programme->'evidence_sources'->'sources_root_sha256',top_sources->'sources_root_sha256']),1))),1);
    capture_authority:=json_build_object('owner_name','investment.shadow-capture-owner','record_schema',authority_schema,
        'semantic_schema_binding_sha256',authority_binding,'byte_length',octet_length(authority_bytes),
        'raw_sha256',encode(sha256(authority_bytes),'hex'),
        'canonical_bytes_base64',replace(encode(authority_bytes,'base64'),chr(10),''));
    profile:=json_build_object('profile_name','BASELINE_INPUT_V1','profile_version',1,'profile_binding_sha256',binding_sha,
        'producer_configuration_sha256',dayu_platform._economic_hash_v1_internal('DAYU_STAGED_O16_BASELINE_PROFILE_V1',
            dayu_platform.encode_pg_retained_json_value_v1(json_build_array(decoder,algorithm,authority_binding,ctx.policy),1)));
    document:=json_build_object('header',json_build_object('schema',schema,'tenant_id',p_tenant,'profile',profile),
        'scope',ctx.baseline_scope,'programme',ctx.programme,'knowledge',ctx.knowledge,'units',p_units,
        'input_snapshot_sources',ctx.input_snapshot_sources,'policy',ctx.policy,'strategy_weights',ctx.strategy_weights,
        'own_economic_capture',ctx.own_economic_capture,'market_sources',ctx.market_sources,'funding',ctx.funding,'opening',ctx.opening,
        'derived_nav_minor',ctx.derived_nav_minor,'currency_unit',ctx.currency_unit,'sources',top_sources,
        'first_capture_at',stamp,'capture_authority',capture_authority,'source_decoder',decoder,'source_algorithm',algorithm);
    PERFORM dayu_platform._rr_t_payloadheaderv1_8ccd490c(document->'header');
    canonical_bytes:=dayu_platform.encode_pg_retained_json_value_v1(document,1);
    -- 仅在专用入口按锁定真源重建并逐字节验收。局部哈希自洽不能绕过该比较。
    IF p_expected_bytes IS NOT NULL AND p_expected_bytes IS DISTINCT FROM canonical_bytes THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='O16_BASELINE_CAPTURE_AUTHORITY_INVALID';
    END IF;
    logical_input:=json_build_object('schema',schema,'semantic_schema_binding_sha256',binding_sha,
        'byte_length',octet_length(canonical_bytes),'raw_sha256',encode(sha256(canonical_bytes),'hex'),
        'canonical_bytes_base64',replace(encode(canonical_bytes,'base64'),chr(10),''));
    input_fingerprint:=dayu_platform._economic_hash_v1_internal('DAYU_O16_BASELINE_INPUT_FINGERPRINT_V2',
        convert_to('[]','UTF8')||decode('00','hex')||dayu_platform.encode_pg_retained_json_value_v1(
            json_build_object('logical_input',logical_input,'storage',json_build_object('kind','INLINE')),1));
    RETURN NEXT;
END;
$body$;
ALTER FUNCTION dayu_platform._encode_staged_o16_baseline_input_v1(uuid,json,json,bytea)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._encode_staged_o16_baseline_input_v1(uuid,json,json,bytea)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

-- O16 私有首开仓闭合分支，按原 P08 字段和 V2 指纹构造。原通用保留解析器不变。
CREATE FUNCTION dayu_platform._build_staged_o16_baseline_input_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character,
    p_batch uuid,p_batch_version bigint,p_batch_sha character,
    p_unit uuid,p_unit_version bigint,p_unit_sha character,p_candidate uuid,p_security uuid,
    p_portfolio uuid,p_portfolio_version bigint,p_portfolio_sha character,p_expected_bytes bytea DEFAULT NULL
) RETURNS TABLE (input_artifact_id uuid,document json,canonical_bytes bytea,input_fingerprint character,
    native_policy dayu_platform.quant_policy_snapshots,native_unit dayu_platform.quant_experiment_units,
    native_portfolio dayu_platform.shadow_portfolios,
    lot_size numeric,reference_price_minor numeric,available_cash_minor numeric)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    ctx record;
    unit json;
BEGIN
    SELECT * INTO STRICT ctx FROM dayu_platform._read_staged_o16_baseline_capture_market_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_batch,p_batch_version,p_batch_sha,
        p_unit,p_unit_version,p_unit_sha,p_candidate,p_security,p_portfolio,p_portfolio_version,p_portfolio_sha);
    unit:=json_build_object(
        'ordinal',0,'unit',ctx.unit_row,'declared_weight',ctx.declared_weight,
        'mark',json_build_object('kind','VALUE','value',ctx.mark_selection),
        'reference',json_build_object('kind','VALUE','value',ctx.reference_selection),
        'historical_instrument',json_build_object('kind','VALUE','value',ctx.historical_instrument),
        'execution_instrument',json_build_object('kind','VALUE','value',ctx.execution_instrument),
        'current_settled_quantity',ctx.current_settled_quantity,'unsettled_quantity',0,
        'pending_buy_quantity',0,'pending_sell_quantity',0,
        'economic_target_quantity',json_build_object('kind','VALUE','value',ctx.economic_target_quantity),
        'raw_settled_target_quantity',json_build_object('kind','VALUE','value',ctx.raw_settled_target_quantity),
        'settlement_account',ctx.settlement_account,'selected_sell_lot',ctx.selected_sell_lot,
        'source_evidence',ctx.unit_source_evidence);
    SELECT encoded.document,encoded.canonical_bytes,encoded.input_fingerprint
    INTO STRICT document,canonical_bytes,input_fingerprint
    FROM dayu_platform._encode_staged_o16_baseline_input_v1(
        p_tenant,to_json(ctx),json_build_array(unit),p_expected_bytes) encoded;
    input_artifact_id:=ctx.input_artifact_id;
    native_policy:=ctx.native_policy;
    native_unit:=ctx.native_unit;
    native_portfolio:=ctx.native_portfolio;
    lot_size:=ctx.lot_size;
    reference_price_minor:=ctx.reference_price_minor;
    available_cash_minor:=ctx.available_cash_minor;
    RETURN NEXT;
END;
$body$;
ALTER FUNCTION dayu_platform._build_staged_o16_baseline_input_v1(
    uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,uuid,uuid,uuid,bigint,character,bytea)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._build_staged_o16_baseline_input_v1(
    uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,uuid,uuid,uuid,bigint,character,bytea)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
