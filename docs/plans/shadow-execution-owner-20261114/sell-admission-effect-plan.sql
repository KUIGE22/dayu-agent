-- 原 G04 清单包含两个类型成员。零费用不产生现金变动、预约或分录。
CREATE FUNCTION dayu_shadow_execution._plan_sell_order_v1(
    p_effect dayu_platform.execution_effect_bundles,p_admission dayu_platform.shadow_admission_receipts
) RETURNS TABLE (
    created_order dayu_platform.shadow_orders,accepted_order dayu_platform.shadow_orders,
    events dayu_platform.shadow_order_events[]
)
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    preimage record;
    first_event dayu_platform.shadow_order_events%ROWTYPE;
    next_event dayu_platform.shadow_order_events%ROWTYPE;
    payload jsonb;
BEGIN
    created_order:=ROW(
        p_admission.tenant_id,p_admission.experiment_id,p_admission.experiment_version,p_admission.experiment_config_sha256,
        p_admission.decision_batch_id,p_admission.decision_batch_version,p_admission.decision_batch_sha256,
        p_admission.arm_id,p_admission.arm_code,p_admission.portfolio_id,p_admission.portfolio_version,p_admission.portfolio_sha256,
        p_admission.unit_id,p_admission.unit_version,p_admission.unit_sha256,p_admission.candidate_id,p_admission.security_id,
        p_admission.execution_window_id,p_admission.admission_id,p_admission.effect_key_sha256,
        p_admission.reservation_manifest_root_sha256,dayu_platform._economic_uuid_v1_internal(
            convert_to('ADMISSION_SELL_ORDER_V1:'||p_effect.effect_key_sha256::text,'UTF8')),
        1,NULL,p_admission.current_quantity,p_admission.accepted_target_quantity,p_admission.accepted_delta_quantity,
        p_admission.side,p_admission.ordered_quantity,p_admission.lot_size,0,'CREATED',
        p_effect.decision_batch_id,p_effect.decision_batch_version,p_effect.decision_batch_sha256,
        p_effect.unit_id,p_effect.unit_version,p_effect.unit_sha256,p_effect.candidate_id,p_effect.security_id,
        p_effect.execution_window_id,p_effect.effect_kind,p_effect.effect_ordinal,p_effect.execution_effect_bundle_id,
        p_effect.effect_bundle_version,p_effect.effect_bundle_sha256,
        p_effect.decision_batch_id,p_effect.decision_batch_version,p_effect.decision_batch_sha256,
        p_effect.unit_id,p_effect.unit_version,p_effect.unit_sha256,p_effect.candidate_id,p_effect.security_id,
        p_effect.execution_window_id,p_effect.effect_kind,p_effect.effect_ordinal,p_effect.execution_effect_bundle_id,
        p_effect.effect_bundle_version,p_effect.effect_bundle_sha256,NULL,1,p_effect.created_at,NULL
    );
    SELECT * INTO STRICT preimage FROM dayu_shadow_execution._buy_admission_order_preimages_v6(created_order);
    created_order.order_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_ADMISSION_ORDER_CREATION_V6',
        preimage.creation_preimage);
    SELECT * INTO STRICT preimage FROM dayu_shadow_execution._buy_admission_order_preimages_v6(created_order);
    created_order.projection_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_ADMISSION_ORDER_PROJECTION_V6',
        preimage.projection_preimage);
    accepted_order:=created_order;
    accepted_order.state:='ACCEPTED';
    accepted_order.row_version:=2;
    SELECT * INTO STRICT preimage FROM dayu_shadow_execution._buy_admission_order_preimages_v6(accepted_order);
    accepted_order.projection_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_ADMISSION_ORDER_PROJECTION_V6',
        preimage.projection_preimage);

    first_event:=dayu_shadow_execution._build_buy_admission_order_event_v1(created_order,NULL,NULL);
    payload:=jsonb_set(convert_from(first_event.event_bytes,'UTF8')::jsonb,'{schema}',
        to_jsonb('investment.shadow-sell-admission-order-event-candidate/v1'::text));
    first_event.event_bytes:=dayu_platform.encode_pg_retained_json_value_v1(payload::json,1);
    first_event.event_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_SELL_ADMISSION_ORDER_EVENT_CANDIDATE_V1',
        first_event.event_bytes);
    next_event:=dayu_shadow_execution._build_buy_admission_order_event_v1(accepted_order,created_order,first_event);
    payload:=jsonb_set(convert_from(next_event.event_bytes,'UTF8')::jsonb,'{schema}',
        to_jsonb('investment.shadow-sell-admission-order-event-candidate/v1'::text));
    next_event.event_bytes:=dayu_platform.encode_pg_retained_json_value_v1(payload::json,1);
    next_event.event_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_SELL_ADMISSION_ORDER_EVENT_CANDIDATE_V1',
        next_event.event_bytes);
    events:=ARRAY[first_event,next_event];
    RETURN NEXT;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._build_sell_admission_child_manifest_v1(
    p_effect dayu_platform.execution_effect_bundles,p_cash dayu_platform.shadow_cash_accounts,
    p_lot dayu_platform.shadow_position_lots,p_members dayu_platform.shadow_admission_reservation_memberships[],
    p_deltas json[],p_order uuid,p_txs dayu_platform.shadow_ledger_transactions[],
    p_posts dayu_platform.shadow_ledger_postings[],p_plan json
) RETURNS bytea
LANGUAGE sql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    WITH key AS (
        SELECT dayu_shadow_execution._buy_fill_effect_identity_v1(p_effect) AS operation,
               ($4[1]).required_amount AS quantity,($4[2]).required_amount AS fee
    ), scope AS (
        SELECT operation,dayu_shadow_execution._buy_fill_effect_scope_v1(operation) AS portfolio,
               operation-ARRAY['effect_kind','effect_ordinal','execution_effect_bundle_id','effect_bundle_version'] AS unit,
               quantity,fee FROM key
    ), tx AS (
        SELECT t.*,s.portfolio||jsonb_build_object('ledger_transaction_id',t.ledger_transaction_id,
            'transaction_version',t.transaction_version,'security_id',t.security_id) AS child_key
        FROM unnest(p_txs) t CROSS JOIN scope s
    )
    SELECT dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema',json_build_object('schema_name','investment.effect-child-manifest-ledger-v2','schema_version',1),
        'operation',s.operation,
        'families',json_build_object(
            'order_events',(SELECT json_agg(json_build_object('child_ordinal',v.ordinal,
                'identity',s.unit||jsonb_build_object('order_id',p_order,'order_version',1,'event_ordinal',v.ordinal),
                'detail',json_build_object('event_ordinal',v.ordinal,'event_kind',v.kind)) ORDER BY v.ordinal)
                FROM (VALUES (0,'CREATED'),(1,'ACCEPTED')) v(ordinal,kind)),
            'fills','[]'::json,'fees','[]'::json,
            'admission_members',(SELECT json_agg(json_build_object('child_ordinal',m.membership_ordinal,
                'identity',s.unit||jsonb_build_object('admission_id',m.admission_id,'membership_ordinal',m.membership_ordinal),
                'detail',json_build_object('membership_ordinal',m.membership_ordinal,
                    'reservation_purpose',m.reservation_purpose,'resource_kind',m.resource_kind,
                    'required_amount',dayu_platform.knowledge_numeric_json_v1(m.required_amount)::json))
                ORDER BY m.membership_ordinal) FROM unnest(p_members) m),
            'reservation_deltas',(SELECT json_agg(json_build_object('child_ordinal',m.membership_ordinal,
                'identity',s.unit||jsonb_build_object('reservation_id',m.reservation_id),
                'detail',json_build_object('delta',p_deltas[m.membership_ordinal+1])) ORDER BY m.membership_ordinal)
                FROM unnest(p_members) m WHERE m.required_amount>0),
            'ledger_transactions',(SELECT json_agg(json_build_object('child_ordinal',t.economic_transaction_ordinal,
                'identity',t.child_key,'detail',json_build_object('plan',p_plan->t.economic_transaction_ordinal,
                    'transaction_fingerprint',t.transaction_fingerprint)) ORDER BY t.economic_transaction_ordinal) FROM tx t),
            'ledger_postings',(SELECT json_agg(json_build_object(
                'child_ordinal',t.economic_transaction_ordinal*2+p.posting_ordinal,
                'identity',t.child_key||jsonb_build_object('posting_ordinal',p.posting_ordinal),
                'detail',json_build_object('posting_ordinal',p.posting_ordinal,'posting_sha256',p.posting_sha256))
                ORDER BY t.economic_transaction_ordinal,p.posting_ordinal)
                FROM tx t JOIN unnest(p_posts) p USING (ledger_transaction_id,transaction_version)),
            'settlement_obligations','[]'::json,'checkpoints','[]'::json,'reversal_manifests','[]'::json,'cash_created','[]'::json,
            'cash_updated',CASE WHEN s.fee=0 THEN '[]'::json ELSE json_build_array(json_build_object('child_ordinal',0,
                'identity',s.portfolio||jsonb_build_object('cash_account_id',p_cash.cash_account_id),
                'detail',json_build_object('before_version',p_cash.row_version,'after_version',p_cash.row_version+1,
                    'before_balance_minor',dayu_platform.knowledge_numeric_json_v1(p_cash.balance_minor)::json,
                    'after_balance_minor',dayu_platform.knowledge_numeric_json_v1(p_cash.balance_minor)::json,
                    'before_reserved_minor',dayu_platform.knowledge_numeric_json_v1(p_cash.reserved_minor)::json,
                    'after_reserved_minor',dayu_platform.knowledge_numeric_json_v1(p_cash.reserved_minor+s.fee)::json))) END,
            'lots_created','[]'::json,
            'lots_updated',json_build_array(json_build_object('child_ordinal',0,
                'identity',s.portfolio||jsonb_build_object('lot_id',p_lot.lot_id,'security_id',p_lot.security_id),
                'detail',json_build_object('before_version',p_lot.row_version,'after_version',p_lot.row_version+1,
                    'before_quantity',dayu_platform.knowledge_numeric_json_v1(p_lot.quantity)::json,
                    'after_quantity',dayu_platform.knowledge_numeric_json_v1(p_lot.quantity)::json,
                    'before_settled_quantity',dayu_platform.knowledge_numeric_json_v1(p_lot.settled_quantity)::json,
                    'after_settled_quantity',dayu_platform.knowledge_numeric_json_v1(p_lot.settled_quantity)::json,
                    'before_reserved_quantity',dayu_platform.knowledge_numeric_json_v1(p_lot.reserved_quantity)::json,
                    'after_reserved_quantity',dayu_platform.knowledge_numeric_json_v1(p_lot.reserved_quantity+s.quantity)::json)))),
        'transaction_plan',p_plan),1)
    FROM scope s
$body$;

ALTER FUNCTION dayu_shadow_execution._plan_sell_order_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.shadow_admission_receipts) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._build_sell_admission_child_manifest_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.shadow_cash_accounts,dayu_platform.shadow_position_lots,
    dayu_platform.shadow_admission_reservation_memberships[],json[],uuid,dayu_platform.shadow_ledger_transactions[],
    dayu_platform.shadow_ledger_postings[],json) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._plan_sell_order_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.shadow_admission_receipts),
    dayu_shadow_execution._build_sell_admission_child_manifest_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.shadow_cash_accounts,dayu_platform.shadow_position_lots,
    dayu_platform.shadow_admission_reservation_memberships[],json[],uuid,dayu_platform.shadow_ledger_transactions[],
    dayu_platform.shadow_ledger_postings[],json)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
