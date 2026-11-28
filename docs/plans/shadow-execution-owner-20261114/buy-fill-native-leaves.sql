-- 首笔全量零费用 BUY 的候选原生叶。计划阶段 current effect SHA 和实际 lot 投影为空。
CREATE FUNCTION dayu_shadow_execution._plan_buy_fill_native_leaves_v1(
    p_order dayu_platform.shadow_orders,p_policy dayu_platform.quant_policy_snapshots,
    p_operation_key char(64),p_quantity numeric,p_price numeric,p_notional numeric,p_fee numeric,
    p_market_sha char(64),p_simulation_sha char(64),p_market_date date,p_time timestamptz
) RETURNS TABLE (
    fill_row dayu_platform.shadow_fills,fee_row dayu_platform.shadow_fee_accruals,
    lot_row dayu_platform.shadow_position_lots,lot_creation_bytes bytea,effect_identity json
)
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    order_doc jsonb;
    order_key json;
    fill_source jsonb;
    fill_doc jsonb;
    lot_source jsonb;
    lot_id_bytes bytea;
    uuid_digest bytea;
    fx_id uuid;
    current_ref json;
    lot_native json;
    field_tokens json;
    field_count bigint;
    invalid constant text:='SHADOW_BUY_FILL_NATIVE_LEAF_INVALID';
BEGIN
    IF (p_order.arm_code='Q0' AND p_order.state='ACCEPTED' AND p_order.side='BUY'
        AND p_order.order_version=1 AND p_order.row_version=2 AND p_order.filled_quantity=0
        AND p_order.closed_at IS NULL AND p_order.ordered_quantity=p_quantity
        AND p_order.ordered_quantity=p_order.accepted_delta_quantity AND p_order.lot_size>0
        AND p_quantity>0 AND p_quantity<1e26::numeric AND p_quantity=pg_catalog.trunc(p_quantity)
        AND pg_catalog.mod(p_quantity,p_order.lot_size)=0
        AND p_price>0 AND p_price=pg_catalog.trunc(p_price) AND p_notional=p_quantity*p_price
        AND p_notional>0 AND p_notional<1e26::numeric AND p_fee=0
        AND p_policy.tenant_id=p_order.tenant_id AND p_policy.state='SEALED'
        AND p_policy.currency COLLATE pg_catalog."C" ~ '^[A-Z]{3}$'
        AND p_fee=dayu_platform.fee_cumulative_v1(p_policy,'BUY',p_quantity,p_notional)
        AND p_operation_key COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND p_market_sha COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND p_simulation_sha COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND pg_catalog.isfinite(p_market_date) AND pg_catalog.isfinite(p_time) AND p_time>=p_order.created_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    fx_id:=dayu_platform._economic_uuid_v1_internal(pg_catalog.convert_to(p_operation_key||':EFFECT','UTF8'));
    order_doc:=pg_catalog.to_jsonb(p_order);
    SELECT pg_catalog.json_agg(t.field ORDER BY m.ordinal) INTO order_key
    FROM pg_catalog.json_array_elements(dayu_shadow_execution._buy_fill_key_native_v1(p_order)) t(field)
    JOIN (VALUES (1,'tenant_id'),(2,'experiment_id'),(3,'experiment_version'),(4,'experiment_config_sha256'),
        (5,'decision_batch_id'),(6,'decision_batch_version'),(7,'decision_batch_sha256'),(8,'arm_id'),(9,'arm_code'),
        (10,'portfolio_id'),(11,'portfolio_version'),(12,'portfolio_sha256'),(13,'unit_id'),(14,'unit_version'),
        (15,'unit_sha256'),(16,'candidate_id'),(17,'security_id'),(18,'execution_window_id'),
        (19,'order_id'),(20,'order_version'),(21,'order_sha256')) m(ordinal,name) ON t.field->>'name'=m.name;

    fill_row:=pg_catalog.jsonb_populate_record(NULL::dayu_platform.shadow_fills,order_doc||pg_catalog.jsonb_build_object(
        'fill_side','BUY','fill_id',dayu_platform._economic_uuid_v1_internal(
            pg_catalog.convert_to(p_operation_key||':FILL','UTF8')),'fill_ordinal',0,
        'bundle_effect_kind','FILL','bundle_effect_ordinal',0,'execution_effect_bundle_id',fx_id,'effect_bundle_version',1,
        'effect_bundle_sha256',NULL,'quantity',p_quantity,'price_minor',p_price,'notional_minor',p_notional,
        'market_snapshot_sha256',p_market_sha,'simulation_policy_sha256',p_simulation_sha,'occurred_at',p_time));
    fill_doc:=pg_catalog.to_jsonb(fill_row);
    fill_source:=(fill_doc-ARRAY['effect_bundle_sha256','fill_sha256'])||pg_catalog.jsonb_build_object(
        'quantity',dayu_platform.knowledge_numeric_json_v1(p_quantity)::json,
        'price_minor',dayu_platform.knowledge_numeric_json_v1(p_price)::json,
        'notional_minor',dayu_platform.knowledge_numeric_json_v1(p_notional)::json,
        'occurred_at',dayu_platform.fee_timestamp_json_v1(p_time)::json);
    fill_row.fill_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_SHADOW_FILL_SOURCE_LEAF_V1',
        dayu_platform.encode_pg_retained_json_value_v1(fill_source::json,1));
    PERFORM dayu_platform._ledger_assert_fill_source_v2(fill_row);
    fee_row:=pg_catalog.jsonb_populate_record(NULL::dayu_platform.shadow_fee_accruals,
        pg_catalog.to_jsonb(fill_row)||pg_catalog.jsonb_build_object('fee_ordinal',0,
            'cumulative_notional_minor',p_notional,'cumulative_fee_minor',0,'incremental_fee_minor',0,
            'fee_policy_sha256',p_policy.fee_tax_slippage_sha256));
    fee_row.fee_sha256:=dayu_platform.fee_leaf_sha256_v1(fee_row,fill_row,p_policy);

    -- F2 lot UUID 的域直接参与 SHA256，不能用另一 UUID 域再包装。
    IF pg_catalog.json_array_length(order_key) IS DISTINCT FROM 21 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    lot_id_bytes:=dayu_platform.encode_pg_retained_json_value_v1((order_key::jsonb||pg_catalog.jsonb_build_array(
        dayu_shadow_execution._admission_pre_e_entry_v5('fill_id','uuid',
            dayu_platform.knowledge_text_json_v1(fill_row.fill_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('fill_ordinal','integer','0')))::json,1);
    uuid_digest:=pg_catalog.substring(pg_catalog.sha256(pg_catalog.convert_to('DAYU_FILL_LOT_ID_V1','UTF8')
        ||pg_catalog.decode('00','hex')||lot_id_bytes),1,16);
    uuid_digest:=pg_catalog.set_byte(uuid_digest,6,(pg_catalog.get_byte(uuid_digest,6)&15)|128);
    uuid_digest:=pg_catalog.set_byte(uuid_digest,8,(pg_catalog.get_byte(uuid_digest,8)&63)|128);

    SELECT pg_catalog.jsonb_object_agg(t.key,t.value) INTO lot_source FROM pg_catalog.jsonb_each(fill_doc) t
    WHERE t.key IN ('tenant_id','experiment_id','experiment_version','experiment_config_sha256','arm_id','arm_code',
        'portfolio_id','portfolio_version','portfolio_sha256','security_id');
    SELECT pg_catalog.jsonb_object_agg(t.key,t.value)::json INTO effect_identity FROM pg_catalog.jsonb_each(fill_doc||
        pg_catalog.jsonb_build_object('effect_kind','FILL','effect_ordinal',0)) t
    WHERE t.key IN ('tenant_id','experiment_id','experiment_version','experiment_config_sha256','decision_batch_id',
        'decision_batch_version','decision_batch_sha256','arm_id','arm_code','portfolio_id','portfolio_version',
        'portfolio_sha256','unit_id','unit_version','unit_sha256','candidate_id','security_id','execution_window_id',
        'effect_kind','effect_ordinal','execution_effect_bundle_id','effect_bundle_version');
    SELECT lot_source||pg_catalog.jsonb_object_agg(l.prefix||t.key,t.value) INTO lot_source
    FROM pg_catalog.jsonb_each((effect_identity::jsonb-'execution_effect_bundle_id')||
        pg_catalog.jsonb_build_object('effect_bundle_id',fx_id)) t
    CROSS JOIN (VALUES ('created_'),('last_')) l(prefix)
    WHERE t.key IN ('decision_batch_id','decision_batch_version','decision_batch_sha256','unit_id','unit_version',
        'unit_sha256','candidate_id','security_id','execution_window_id','effect_kind','effect_ordinal',
        'effect_bundle_id','effect_bundle_version');
    lot_row:=pg_catalog.jsonb_populate_record(NULL::dayu_platform.shadow_position_lots,lot_source||pg_catalog.jsonb_build_object(
        'lot_id',pg_catalog.encode(uuid_digest,'hex')::uuid,'acquired_market_date',p_market_date,'creation_origin','EXECUTION',
        'creating_order_id',p_order.order_id,'creating_order_version',p_order.order_version,'creating_order_sha256',p_order.order_sha256,
        'creating_fill_id',fill_row.fill_id,'creating_fill_ordinal',0,'creating_fill_sha256',fill_row.fill_sha256,
        'quantity',p_quantity,'settled_quantity',0,'reserved_quantity',0,'unit_cost_minor',p_price,'currency',p_policy.currency,
        'row_version',1,'created_at',p_time));
    current_ref:=pg_catalog.json_build_object('kind','CURRENT_PARENT_EFFECT','version',1,
        'source_field','effect_bundle_sha256','identity',effect_identity);
    lot_native:=dayu_shadow_execution._admission_pre_e_native_v5(lot_row);
    SELECT pg_catalog.json_agg(pg_catalog.json_build_object('name',e.value->>'name','sql_type',e.value->>'sql_type',
        'value',CASE WHEN e.value->>'name'='created_effect_bundle_sha256' THEN current_ref
            ELSE pg_catalog.json_build_object('kind','LITERAL','native',e.value->'value') END) ORDER BY e.ordinality),
        pg_catalog.count(*)
    INTO field_tokens,field_count FROM pg_catalog.json_array_elements(lot_native) WITH ORDINALITY e(value,ordinality)
    WHERE e.value->>'name' NOT IN ('lot_creation_sha256','settled_quantity','reserved_quantity','projection_sha256','row_version')
      AND e.value->>'name' NOT LIKE 'last\_%' ESCAPE '\';
    IF field_count<>37 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    lot_creation_bytes:=dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_object(
        'schema','investment.first-buy.lot-creation','version',1,'fields',field_tokens),1);
    lot_row.lot_creation_sha256:=dayu_platform._economic_hash_v1_internal(
        'DAYU_INITIAL_BUY_LOT_CREATION_F2_V1',lot_creation_bytes);
    RETURN NEXT;
END;
$body$;

-- 实际 E 在同事务存在后，只补真实外键和原 Q017 55 字段投影。
CREATE FUNCTION dayu_shadow_execution._bind_buy_fill_native_leaves_v1(
    p_effect dayu_platform.execution_effect_bundles,p_fill dayu_platform.shadow_fills,
    p_fee dayu_platform.shadow_fee_accruals,p_lot dayu_platform.shadow_position_lots
) RETURNS TABLE (fill_row dayu_platform.shadow_fills,fee_row dayu_platform.shadow_fee_accruals,
                 lot_row dayu_platform.shadow_position_lots)
LANGUAGE plpgsql STABLE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE actual dayu_platform.execution_effect_bundles%ROWTYPE;
BEGIN
    SELECT e.* INTO STRICT actual FROM dayu_platform.execution_effect_bundles e
    WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version)
        = (p_effect.tenant_id,p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version);
    IF actual IS DISTINCT FROM p_effect OR actual.effect_kind IS DISTINCT FROM 'FILL'
       OR actual.effect_bundle_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_BUNDLE_SOURCE_V1',pg_catalog.convert_to(dayu_platform._economic_q066_hash_json_v1_internal(actual),'UTF8'))
       OR (p_fill.tenant_id,p_fill.execution_effect_bundle_id,p_fill.effect_bundle_version,p_fill.bundle_effect_ordinal)
          IS DISTINCT FROM (actual.tenant_id,actual.execution_effect_bundle_id,actual.effect_bundle_version,actual.effect_ordinal)
       OR (p_fee.tenant_id,p_fee.fill_id,p_fee.fill_ordinal,p_fee.fill_sha256,p_fee.execution_effect_bundle_id,p_fee.effect_bundle_version)
          IS DISTINCT FROM (p_fill.tenant_id,p_fill.fill_id,p_fill.fill_ordinal,p_fill.fill_sha256,
                           p_fill.execution_effect_bundle_id,p_fill.effect_bundle_version)
       OR (p_lot.tenant_id,p_lot.creating_fill_id,p_lot.creating_fill_ordinal,p_lot.creating_fill_sha256,
           p_lot.created_effect_bundle_id,p_lot.last_effect_bundle_id) IS DISTINCT FROM
          (p_fill.tenant_id,p_fill.fill_id,p_fill.fill_ordinal,p_fill.fill_sha256,actual.execution_effect_bundle_id,
           actual.execution_effect_bundle_id)
       OR pg_catalog.num_nonnulls(p_fill.effect_bundle_sha256,p_fee.effect_bundle_sha256,
            p_lot.created_effect_bundle_sha256,p_lot.last_effect_bundle_sha256,p_lot.projection_sha256)<>0 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_BUY_FILL_NATIVE_LEAF_INVALID';
    END IF;
    fill_row:=p_fill;
    fee_row:=p_fee;
    lot_row:=p_lot;
    fill_row.effect_bundle_sha256:=actual.effect_bundle_sha256;
    fee_row.effect_bundle_sha256:=actual.effect_bundle_sha256;
    lot_row.created_effect_bundle_sha256:=actual.effect_bundle_sha256;
    lot_row.last_effect_bundle_sha256:=actual.effect_bundle_sha256;
    lot_row.projection_sha256:=dayu_platform._economic_hash_v1_internal(
        'DAYU_LOT_FULL_PROJECTION_V1',pg_catalog.convert_to(dayu_platform._economic_q017_hash_json_v1_internal(lot_row),'UTF8'));
    PERFORM dayu_platform._ledger_assert_fill_source_v2(fill_row);
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_BUY_FILL_NATIVE_LEAF_INVALID';
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._plan_buy_fill_native_leaves_v1(
    dayu_platform.shadow_orders,dayu_platform.quant_policy_snapshots,char(64),numeric,numeric,numeric,numeric,
    char(64),char(64),date,timestamptz) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._bind_buy_fill_native_leaves_v1(dayu_platform.execution_effect_bundles,
    dayu_platform.shadow_fills,dayu_platform.shadow_fee_accruals,dayu_platform.shadow_position_lots)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._plan_buy_fill_native_leaves_v1(
    dayu_platform.shadow_orders,dayu_platform.quant_policy_snapshots,char(64),numeric,numeric,numeric,numeric,
    char(64),char(64),date,timestamptz),
    dayu_shadow_execution._bind_buy_fill_native_leaves_v1(dayu_platform.execution_effect_bundles,
    dayu_platform.shadow_fills,dayu_platform.shadow_fee_accruals,dayu_platform.shadow_position_lots)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
