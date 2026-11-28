-- First full SELL: derive the native leaf bytes from a locked order and authenticated quote.
-- The caller owns source authentication, reservation sufficiency, effect sealing and writes.
CREATE FUNCTION dayu_shadow_execution._sell_fill_order_event_v1(
    p_order dayu_platform.shadow_orders,p_fill dayu_platform.shadow_fills
) RETURNS dayu_platform.shadow_order_events
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    order_key jsonb;
    event_row dayu_platform.shadow_order_events;
BEGIN
    SELECT pg_catalog.jsonb_agg(f ORDER BY ordinal) INTO order_key
    FROM pg_catalog.json_array_elements(dayu_shadow_execution._buy_fill_key_native_v1(p_order))
         WITH ORDINALITY a(f,ordinal)
    WHERE f->>'name' IN ('tenant_id','experiment_id','experiment_version','experiment_config_sha256',
        'decision_batch_id','decision_batch_version','decision_batch_sha256','arm_id','arm_code',
        'portfolio_id','portfolio_version','portfolio_sha256','unit_id','unit_version','unit_sha256',
        'candidate_id','security_id','execution_window_id','order_id','order_version','order_sha256');
    IF pg_catalog.jsonb_array_length(order_key) IS DISTINCT FROM 21 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_SELL_FILL_NATIVE_LEAF_INVALID';
    END IF;
    event_row:=pg_catalog.jsonb_populate_record(NULL::dayu_platform.shadow_order_events,
        pg_catalog.to_jsonb(p_fill)||pg_catalog.jsonb_build_object('event_ordinal',2,'event_kind','FILLED'));
    event_row.event_bytes:=dayu_platform.encode_pg_retained_json_value_v1((order_key||pg_catalog.jsonb_build_array(
        dayu_shadow_execution._admission_pre_e_entry_v5('fill_id','uuid',dayu_platform.knowledge_text_json_v1(p_fill.fill_id::text)),
        dayu_shadow_execution._admission_pre_e_entry_v5('fill_ordinal','integer',dayu_platform.knowledge_int4_json_v1(p_fill.fill_ordinal)),
        dayu_shadow_execution._admission_pre_e_entry_v5('fill_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_fill.fill_sha256)),
        dayu_shadow_execution._admission_pre_e_entry_v5('event_ordinal','integer','2'),
        dayu_shadow_execution._admission_pre_e_entry_v5('event_kind','varchar(24)','"FILLED"'),
        dayu_shadow_execution._admission_pre_e_entry_v5('cumulative_quantity','numeric(38,0)',dayu_platform.knowledge_numeric_json_v1(p_fill.quantity)),
        dayu_shadow_execution._admission_pre_e_entry_v5('occurred_at','timestamptz',dayu_platform.knowledge_timestamp_json_v1(p_fill.occurred_at))
    ))::json,1);
    event_row.event_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_FILL_ORDER_EVENT_V1',event_row.event_bytes);
    RETURN event_row;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._plan_sell_fill_native_leaves_v1(
    p_order dayu_platform.shadow_orders,p_events dayu_platform.shadow_order_events[],
    p_policy dayu_platform.quant_policy_snapshots,p_operation_key character,p_price numeric,
    p_market_sha character,p_intent_sha character,p_time timestamptz
) RETURNS TABLE (
    fill_row dayu_platform.shadow_fills,fee_row dayu_platform.shadow_fee_accruals,
    order_event dayu_platform.shadow_order_events,order_event_child json,effect_identity json
)
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    order_doc jsonb:=pg_catalog.to_jsonb(p_order);
    created_order dayu_platform.shadow_orders;
    created_event dayu_platform.shadow_order_events;
    accepted_event dayu_platform.shadow_order_events;
    preimage record;
    effect_draft dayu_platform.execution_effect_bundles;
    effect_scope jsonb;
    admission_event_schema constant jsonb:='"investment.shadow-sell-admission-order-event-candidate/v1"'::jsonb;
    fill_source jsonb;
    notional numeric;
    cumulative_fee numeric;
    invalid constant text:='SHADOW_SELL_FILL_NATIVE_LEAF_INVALID';
BEGIN
    IF (p_order.arm_code IN ('Q0','A1','A2') AND p_order.side='SELL' AND p_order.state='ACCEPTED'
        AND p_order.order_version=1 AND p_order.row_version=2 AND p_order.filled_quantity=0
        AND p_order.closed_at IS NULL AND p_order.created_effect_kind='ADMISSION' AND p_order.created_effect_ordinal=0
        AND (p_order.last_effect_bundle_id,p_order.last_effect_bundle_version,p_order.last_effect_bundle_sha256,
             p_order.last_effect_kind,p_order.last_effect_ordinal)
            =(p_order.created_effect_bundle_id,p_order.created_effect_bundle_version,p_order.created_effect_bundle_sha256,
              p_order.created_effect_kind,p_order.created_effect_ordinal)
        AND p_order.accepted_delta_quantity=p_order.accepted_target_quantity-p_order.current_quantity
        AND p_order.accepted_target_quantity>=0 AND p_order.ordered_quantity=-p_order.accepted_delta_quantity
        AND p_order.ordered_quantity>0 AND p_order.lot_size>0
        AND pg_catalog.mod(p_order.ordered_quantity,NULLIF(p_order.lot_size,0))=0
        AND pg_catalog.array_ndims(p_events)=1 AND pg_catalog.array_lower(p_events,1)=1
        AND pg_catalog.cardinality(p_events)=2
        AND p_policy.tenant_id=p_order.tenant_id AND p_policy.state='SEALED' AND p_policy.sealed_at IS NOT NULL
        AND p_policy.currency COLLATE "C"~'^[A-Z]{3}$'
        AND p_operation_key::text COLLATE "C"~'^[0-9a-f]{64}$'
        AND p_operation_key IS DISTINCT FROM p_order.admission_effect_key_sha256
        AND p_market_sha::text COLLATE "C"~'^[0-9a-f]{64}$' AND p_intent_sha::text COLLATE "C"~'^[0-9a-f]{64}$'
        AND p_price>0 AND p_price<1e38::numeric AND p_price=pg_catalog.trunc(p_price)
        AND pg_catalog.isfinite(p_time) AND p_time>=p_order.created_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT * INTO STRICT preimage FROM dayu_shadow_execution._buy_admission_order_preimages_v6(p_order);
    IF p_order.order_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_ADMISSION_ORDER_CREATION_V6',preimage.creation_preimage)
       OR p_order.projection_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_ADMISSION_ORDER_PROJECTION_V6',preimage.projection_preimage) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    created_order:=p_order;
    created_order.state:='CREATED';
    created_order.row_version:=1;
    SELECT * INTO STRICT preimage FROM dayu_shadow_execution._buy_admission_order_preimages_v6(created_order);
    created_order.projection_sha256:=dayu_platform._economic_hash_v1_internal(
        'DAYU_ADMISSION_ORDER_PROJECTION_V6',preimage.projection_preimage);
    -- The SELL admission producer wraps the common order codec in its own schema and hash domain.
    created_event:=dayu_shadow_execution._build_buy_admission_order_event_v1(created_order,NULL,NULL);
    created_event.event_bytes:=dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.jsonb_set(
        pg_catalog.convert_from(created_event.event_bytes,'UTF8')::jsonb,'{schema}',admission_event_schema)::json,1);
    created_event.event_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_SELL_ADMISSION_ORDER_EVENT_CANDIDATE_V1',created_event.event_bytes);
    accepted_event:=dayu_shadow_execution._build_buy_admission_order_event_v1(p_order,created_order,created_event);
    accepted_event.event_bytes:=dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.jsonb_set(
        pg_catalog.convert_from(accepted_event.event_bytes,'UTF8')::jsonb,'{schema}',admission_event_schema)::json,1);
    accepted_event.event_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_SELL_ADMISSION_ORDER_EVENT_CANDIDATE_V1',accepted_event.event_bytes);
    IF p_events[1] IS DISTINCT FROM created_event OR p_events[2] IS DISTINCT FROM accepted_event
       OR (p_time>=accepted_event.occurred_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    notional:=p_order.ordered_quantity*p_price;
    IF (notional>0 AND notional<1e38::numeric) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    cumulative_fee:=dayu_platform.fee_cumulative_v1(p_policy,'SELL',p_order.ordered_quantity,notional);
    effect_draft:=pg_catalog.jsonb_populate_record(NULL::dayu_platform.execution_effect_bundles,
        order_doc||pg_catalog.jsonb_build_object('effect_kind','FILL','effect_ordinal',0,'effect_bundle_version',1,
        'execution_effect_bundle_id',dayu_platform._economic_uuid_v1_internal(pg_catalog.convert_to(p_operation_key||':EFFECT','UTF8'))));
    effect_identity:=dayu_shadow_execution._buy_fill_effect_identity_v1(effect_draft)::json;
    effect_scope:=effect_identity::jsonb-ARRAY['effect_kind','effect_ordinal','execution_effect_bundle_id','effect_bundle_version'];
    fill_row:=pg_catalog.jsonb_populate_record(NULL::dayu_platform.shadow_fills,order_doc||pg_catalog.jsonb_build_object(
        'fill_side','SELL','fill_id',dayu_platform._economic_uuid_v1_internal(pg_catalog.convert_to(p_operation_key||':FILL','UTF8')),
        'fill_ordinal',0,'bundle_effect_kind','FILL','bundle_effect_ordinal',0,
        'execution_effect_bundle_id',effect_draft.execution_effect_bundle_id,'effect_bundle_version',1,
        'effect_bundle_sha256',NULL,'quantity',p_order.ordered_quantity,'price_minor',p_price,'notional_minor',notional,
        'market_snapshot_sha256',p_market_sha,'simulation_policy_sha256',p_intent_sha,'occurred_at',p_time));
    fill_source:=(pg_catalog.to_jsonb(fill_row)-ARRAY['effect_bundle_sha256','fill_sha256'])||pg_catalog.jsonb_build_object(
        'quantity',dayu_platform.knowledge_numeric_json_v1(fill_row.quantity)::json,
        'price_minor',dayu_platform.knowledge_numeric_json_v1(p_price)::json,
        'notional_minor',dayu_platform.knowledge_numeric_json_v1(notional)::json,
        'occurred_at',dayu_platform.fee_timestamp_json_v1(p_time)::json);
    fill_row.fill_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_SHADOW_FILL_SOURCE_LEAF_V1',
        dayu_platform.encode_pg_retained_json_value_v1(fill_source::json,1));
    PERFORM dayu_platform._ledger_assert_fill_source_v2(fill_row);
    fee_row:=pg_catalog.jsonb_populate_record(NULL::dayu_platform.shadow_fee_accruals,
        pg_catalog.to_jsonb(fill_row)||pg_catalog.jsonb_build_object('fee_ordinal',0,'cumulative_notional_minor',notional,
            'cumulative_fee_minor',cumulative_fee,'incremental_fee_minor',cumulative_fee,'fee_policy_sha256',p_policy.fee_tax_slippage_sha256));
    fee_row.fee_sha256:=dayu_platform.fee_leaf_sha256_v1(fee_row,fill_row,p_policy);
    order_event:=dayu_shadow_execution._sell_fill_order_event_v1(p_order,fill_row);
    order_event_child:=pg_catalog.json_build_object('child_ordinal',0,'identity',effect_scope||pg_catalog.jsonb_build_object(
        'order_id',p_order.order_id,'order_version',p_order.order_version,'event_ordinal',2),
        'detail',pg_catalog.json_build_object('event_ordinal',2,'event_kind','FILLED'));
    RETURN NEXT;
END;
$body$;

-- Bind the effect SHA after Q66 hashing. Positive Q47 suffixes reference fully planned G04 Q19 rows.
CREATE FUNCTION dayu_shadow_execution._bind_sell_fill_native_leaves_v1(
    p_effect dayu_platform.execution_effect_bundles,p_order dayu_platform.shadow_orders,
    p_fill dayu_platform.shadow_fills,p_fee dayu_platform.shadow_fee_accruals,
    p_order_event dayu_platform.shadow_order_events,p_fee_accrual dayu_platform.shadow_ledger_transactions,
    p_fee_settlement dayu_platform.shadow_ledger_transactions
) RETURNS TABLE (
    order_row dayu_platform.shadow_orders,order_event dayu_platform.shadow_order_events,
    fill_row dayu_platform.shadow_fills,fee_row dayu_platform.shadow_fee_accruals
)
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    identity jsonb:=dayu_shadow_execution._buy_fill_effect_identity_v1(p_effect);
    scope jsonb:=identity-ARRAY['effect_kind','effect_ordinal','execution_effect_bundle_id','effect_bundle_version'];
    portfolio_scope jsonb:=dayu_shadow_execution._buy_fill_effect_scope_v1(identity);
    order_doc jsonb:=pg_catalog.to_jsonb(p_order);
    fill_doc jsonb:=pg_catalog.to_jsonb(p_fill);
    fee_draft dayu_platform.shadow_fee_accruals;
    pair record;
    tx dayu_platform.shadow_ledger_transactions;
    tx_doc jsonb;
    last_fx jsonb:=dayu_shadow_execution._buy_fill_transition_last_fx_v1(p_effect);
    fee_fx jsonb;
    preimage record;
    invalid constant text:='SHADOW_SELL_FILL_NATIVE_LEAF_INVALID';
BEGIN
    IF (p_effect.effect_kind='FILL' AND p_effect.effect_ordinal=0 AND p_effect.effect_bundle_version=1
        AND p_effect.expected_fill_count=1 AND p_effect.expected_fee_accrual_count=1 AND p_effect.expected_order_event_count=1
        AND p_effect.expected_lot_created_count=0 AND p_effect.expected_settlement_obligation_count=0
        AND p_effect.effect_bundle_sha256=dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_BUNDLE_SOURCE_V1',pg_catalog.convert_to(dayu_platform._economic_q066_hash_json_v1_internal(p_effect),'UTF8'))
        AND p_order.side='SELL' AND p_order.state='ACCEPTED' AND p_order.row_version=2
        AND p_fill.fill_side='SELL' AND p_fill.fill_ordinal=0 AND p_fill.quantity=p_order.ordered_quantity
        AND (p_fill.order_id,p_fill.order_version,p_fill.order_sha256)=(p_order.order_id,p_order.order_version,p_order.order_sha256)
        AND (p_fill.bundle_effect_kind,p_fill.bundle_effect_ordinal,p_fill.execution_effect_bundle_id,p_fill.effect_bundle_version)
            =(p_effect.effect_kind,p_effect.effect_ordinal,p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version)
        AND p_fill.occurred_at=p_effect.created_at AND p_fill.occurred_at>=p_order.created_at
        AND p_fee.fee_ordinal=0 AND p_fee.cumulative_notional_minor=p_fill.notional_minor
        AND p_fee.cumulative_fee_minor=p_fee.incremental_fee_minor AND p_fee.incremental_fee_minor>=0
        AND p_fee.fee_policy_sha256::text COLLATE "C"~'^[0-9a-f]{64}$'
        AND p_fee.fee_sha256::text COLLATE "C"~'^[0-9a-f]{64}$'
        AND pg_catalog.num_nonnulls(p_fill.effect_bundle_sha256,p_fee.effect_bundle_sha256,p_order_event.effect_bundle_sha256)=0)
       IS NOT TRUE OR EXISTS (
           SELECT 1 FROM pg_catalog.jsonb_each(scope) s
           WHERE s.value IS DISTINCT FROM order_doc->s.key OR s.value IS DISTINCT FROM fill_doc->s.key
       ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._ledger_assert_fill_source_v2(p_fill);
    fee_draft:=pg_catalog.jsonb_populate_record(NULL::dayu_platform.shadow_fee_accruals,
        fill_doc||pg_catalog.jsonb_build_object('fee_ordinal',0,'cumulative_notional_minor',p_fill.notional_minor,
            'cumulative_fee_minor',p_fee.incremental_fee_minor,'incremental_fee_minor',p_fee.incremental_fee_minor,
            'fee_policy_sha256',p_fee.fee_policy_sha256,'fee_sha256',p_fee.fee_sha256));
    order_event:=dayu_shadow_execution._sell_fill_order_event_v1(p_order,p_fill);
    IF p_fee IS DISTINCT FROM fee_draft OR p_order_event IS DISTINCT FROM order_event THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    IF p_fee.incremental_fee_minor=0 THEN
        IF NOT (p_fee_accrual IS NULL AND p_fee_settlement IS NULL) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    ELSE
        IF (p_fee_accrual.ledger_transaction_id<>p_fee_settlement.ledger_transaction_id
            AND p_fee_accrual.currency=p_fee_settlement.currency) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        FOR pair IN SELECT * FROM (VALUES
            ('fee_accrual','FEE_ACCRUAL',2,p_fee_accrual),('fee_settlement','FEE_SETTLEMENT',3,p_fee_settlement)
        ) AS pairs(prefix,kind,ordinal,transaction_row) LOOP
            tx:=pair.transaction_row;
            tx_doc:=pg_catalog.to_jsonb(tx);
            IF (tx.transaction_kind=pair.kind AND tx.economic_transaction_ordinal=pair.ordinal
                AND tx.transaction_version=1 AND tx.ledger_transaction_id IS NOT NULL
                AND tx.transaction_fingerprint::text COLLATE "C"~'^[0-9a-f]{64}$'
                AND tx.transaction_amount_minor=p_fee.incremental_fee_minor
                AND tx.currency COLLATE "C"~'^[A-Z]{3}$' AND tx.security_id=p_fill.security_id
                AND tx.created_at=p_effect.created_at
                AND (tx.economic_commit_ordinal,tx.economic_manifest_root_sha256,tx.economic_commit_sha256)
                    =(p_effect.economic_commit_ordinal,p_effect.economic_manifest_root_sha256,p_effect.economic_commit_sha256)
                AND pg_catalog.num_nonnulls(tx.reverse_of_transaction_id,tx.reverse_of_version,tx.reverse_of_fingerprint)=0)
                IS NOT TRUE OR EXISTS (
                    SELECT 1 FROM pg_catalog.jsonb_each(portfolio_scope) s WHERE s.value IS DISTINCT FROM tx_doc->s.key
                ) OR EXISTS (
                    SELECT 1 FROM pg_catalog.jsonb_each(last_fx) s
                    WHERE s.value IS DISTINCT FROM tx_doc->('effect_'||pg_catalog.substr(s.key,6))
                ) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            SELECT pg_catalog.jsonb_object_agg(pair.prefix||'_'||s.key,s.value) INTO fee_fx
            FROM pg_catalog.jsonb_each(tx_doc) s WHERE pg_catalog.left(s.key,7)='effect_';
            fee_draft:=pg_catalog.jsonb_populate_record(fee_draft,fee_fx||pg_catalog.jsonb_build_object(
                pair.prefix||'_transaction_id',tx.ledger_transaction_id,pair.prefix||'_version',tx.transaction_version,
                pair.prefix||'_fingerprint',tx.transaction_fingerprint,pair.prefix||'_kind',tx.transaction_kind,
                pair.prefix||'_amount_minor',tx.transaction_amount_minor,'fee_currency',tx.currency));
        END LOOP;
    END IF;

    fill_row:=p_fill;
    fill_row.effect_bundle_sha256:=p_effect.effect_bundle_sha256;
    fee_row:=fee_draft;
    fee_row.effect_bundle_sha256:=p_effect.effect_bundle_sha256;
    order_event.effect_bundle_sha256:=p_effect.effect_bundle_sha256;
    order_row:=pg_catalog.jsonb_populate_record(p_order,last_fx);
    order_row.state:='FILLED';
    order_row.filled_quantity:=p_fill.quantity;
    order_row.closed_at:=p_fill.occurred_at;
    order_row.row_version:=p_order.row_version+1;
    SELECT * INTO STRICT preimage FROM dayu_shadow_execution._buy_admission_order_preimages_v6(order_row);
    order_row.projection_sha256:=dayu_platform._economic_hash_v1_internal(
        'DAYU_ADMISSION_ORDER_PROJECTION_V6',preimage.projection_preimage);
    RETURN NEXT;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._sell_fill_order_event_v1(
    dayu_platform.shadow_orders,dayu_platform.shadow_fills) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._plan_sell_fill_native_leaves_v1(dayu_platform.shadow_orders,
    dayu_platform.shadow_order_events[],dayu_platform.quant_policy_snapshots,character,numeric,character,character,timestamptz)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._bind_sell_fill_native_leaves_v1(dayu_platform.execution_effect_bundles,
    dayu_platform.shadow_orders,dayu_platform.shadow_fills,dayu_platform.shadow_fee_accruals,dayu_platform.shadow_order_events,
    dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_transactions) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._sell_fill_order_event_v1(dayu_platform.shadow_orders,dayu_platform.shadow_fills),
    dayu_shadow_execution._plan_sell_fill_native_leaves_v1(dayu_platform.shadow_orders,dayu_platform.shadow_order_events[],
        dayu_platform.quant_policy_snapshots,character,numeric,character,character,timestamptz),
    dayu_shadow_execution._bind_sell_fill_native_leaves_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_orders,
        dayu_platform.shadow_fills,dayu_platform.shadow_fee_accruals,dayu_platform.shadow_order_events,
        dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_transactions)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
