-- 原 G04 的首笔完整零费用 BUY 清单。当前 Q66 SHA 不进入任何先验子项。
CREATE FUNCTION dayu_shadow_execution._build_buy_fill_child_manifest_v1(
    p_effect dayu_platform.execution_effect_bundles,p_fill dayu_platform.shadow_fills,
    p_fee dayu_platform.shadow_fee_accruals,p_lot dayu_platform.shadow_position_lots,p_obligation uuid,
    p_member dayu_platform.shadow_admission_reservation_memberships,
    p_old_reservation dayu_platform.shadow_reservations,p_new_reservation dayu_platform.shadow_reservations,
    p_old_cash dayu_platform.shadow_cash_accounts,p_new_cash dayu_platform.shadow_cash_accounts,
    p_order_child json,p_checkpoint_child json,p_transactions dayu_platform.shadow_ledger_transactions[],
    p_postings dayu_platform.shadow_ledger_postings[],p_transaction_plan json
) RETURNS bytea LANGUAGE sql STABLE SECURITY INVOKER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    WITH ids AS (
        SELECT dayu_shadow_execution._buy_fill_effect_identity_v1(p_effect) AS operation
    ), scope AS (
        SELECT operation,dayu_shadow_execution._buy_fill_effect_scope_v1(operation) AS portfolio,
            operation-ARRAY['effect_kind','effect_ordinal','execution_effect_bundle_id','effect_bundle_version'] AS unit
        FROM ids
    ), delta AS (
        SELECT pg_catalog.json_build_object(
            'member',pg_catalog.to_jsonb(p_member)||pg_catalog.jsonb_build_object(
                'required_amount',dayu_platform.knowledge_numeric_json_v1(p_member.required_amount)::json,
                'created_at',dayu_platform.fee_timestamp_json_v1(p_member.created_at)::json),
            'reservation_identity',(pg_catalog.to_jsonb(p_old_reservation)-ARRAY[
                'filled_amount','released_amount','remaining_amount','state','projection_sha256','row_version','closed_at',
                'last_decision_batch_id','last_decision_batch_version','last_decision_batch_sha256','last_unit_id',
                'last_unit_version','last_unit_sha256','last_candidate_id','last_security_id','last_execution_window_id',
                'last_effect_kind','last_effect_ordinal','last_effect_bundle_id','last_effect_bundle_version','last_effect_bundle_sha256'
            ])||pg_catalog.jsonb_build_object('initial_amount',dayu_platform.knowledge_numeric_json_v1(p_old_reservation.initial_amount)::json,
                'created_at',dayu_platform.fee_timestamp_json_v1(p_old_reservation.created_at)::json),
            'before',pg_catalog.json_build_object(
                'filled',dayu_platform.knowledge_numeric_json_v1(p_old_reservation.filled_amount)::json,
                'released',dayu_platform.knowledge_numeric_json_v1(p_old_reservation.released_amount)::json,
                'remaining',dayu_platform.knowledge_numeric_json_v1(p_old_reservation.remaining_amount)::json,
                'state',p_old_reservation.state,'row_version',p_old_reservation.row_version,'closed_at',NULL),
            'after',pg_catalog.json_build_object(
                'filled',dayu_platform.knowledge_numeric_json_v1(p_new_reservation.filled_amount)::json,
                'released',dayu_platform.knowledge_numeric_json_v1(p_new_reservation.released_amount)::json,
                'remaining',dayu_platform.knowledge_numeric_json_v1(p_new_reservation.remaining_amount)::json,
                'state',p_new_reservation.state,'row_version',p_new_reservation.row_version,
                'closed_at',dayu_platform.knowledge_timestamp_json_v1(p_new_reservation.closed_at)::json),
            'source_kind','FILL_SURPLUS','source',pg_catalog.json_build_object(
                'operation',scope.operation,'source_child_ordinal',p_fill.fill_ordinal,
                'member_ordinal',p_member.membership_ordinal,'original_effect',NULL),
            'consumed_delta',dayu_platform.knowledge_numeric_json_v1(p_new_reservation.filled_amount-p_old_reservation.filled_amount)::json,
            'released_delta',dayu_platform.knowledge_numeric_json_v1(p_new_reservation.released_amount-p_old_reservation.released_amount)::json
        ) AS content FROM scope
    )
    SELECT dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_object(
        'schema',pg_catalog.json_build_object('schema_name','investment.effect-child-manifest-ledger-v2','schema_version',1),
        'operation',s.operation,'transaction_plan',p_transaction_plan,
        'families',pg_catalog.json_build_object(
            'order_events',pg_catalog.json_build_array(p_order_child),
            'fills',pg_catalog.json_build_array(pg_catalog.json_build_object('child_ordinal',0,
                'identity',s.unit||pg_catalog.jsonb_build_object('fill_id',p_fill.fill_id),
                'detail',pg_catalog.json_build_object('fill_ordinal',p_fill.fill_ordinal))),
            'fees',pg_catalog.json_build_array(pg_catalog.json_build_object('child_ordinal',0,
                'identity',s.unit||pg_catalog.jsonb_build_object('order_id',p_fill.order_id,'order_version',p_fill.order_version,
                    'fee_ordinal',p_fee.fee_ordinal),
                'detail',pg_catalog.json_build_object('fill_id',p_fill.fill_id,'fill_ordinal',p_fill.fill_ordinal,
                    'fee_ordinal',p_fee.fee_ordinal))),
            'admission_members','[]'::json,
            'reservation_deltas',pg_catalog.json_build_array(pg_catalog.json_build_object('child_ordinal',0,
                'identity',s.unit||pg_catalog.jsonb_build_object('reservation_id',p_old_reservation.reservation_id),
                'detail',pg_catalog.json_build_object('delta',d.content))),
            'ledger_transactions',(SELECT pg_catalog.json_agg(pg_catalog.json_build_object(
                'child_ordinal',t.economic_transaction_ordinal,'identity',s.portfolio||pg_catalog.jsonb_build_object(
                    'ledger_transaction_id',t.ledger_transaction_id,'transaction_version',t.transaction_version,'security_id',t.security_id),
                'detail',pg_catalog.json_build_object('plan',p_transaction_plan->t.economic_transaction_ordinal,
                    'transaction_fingerprint',t.transaction_fingerprint)) ORDER BY t.economic_transaction_ordinal)
                FROM pg_catalog.unnest(p_transactions) t),
            'ledger_postings',(SELECT pg_catalog.json_agg(pg_catalog.json_build_object(
                'child_ordinal',t.economic_transaction_ordinal*2+p.posting_ordinal,
                'identity',s.portfolio||pg_catalog.jsonb_build_object('ledger_transaction_id',p.ledger_transaction_id,
                    'transaction_version',p.transaction_version,'security_id',p.security_id,'posting_ordinal',p.posting_ordinal),
                'detail',pg_catalog.json_build_object('posting_ordinal',p.posting_ordinal,'posting_sha256',p.posting_sha256))
                ORDER BY t.economic_transaction_ordinal,p.posting_ordinal)
                FROM pg_catalog.unnest(p_postings) p JOIN pg_catalog.unnest(p_transactions) t
                    USING (ledger_transaction_id,transaction_version)),
            'settlement_obligations',pg_catalog.json_build_array(pg_catalog.json_build_object('child_ordinal',0,
                'identity',s.unit||pg_catalog.jsonb_build_object('obligation_id',p_obligation),
                'detail',pg_catalog.json_build_object('obligation_id',p_obligation,'created_fill_id',p_fill.fill_id))),
            'checkpoints',pg_catalog.json_build_array(p_checkpoint_child),
            'reversal_manifests','[]'::json,'cash_created','[]'::json,
            'cash_updated',pg_catalog.json_build_array(pg_catalog.json_build_object('child_ordinal',0,
                'identity',s.portfolio||pg_catalog.jsonb_build_object('cash_account_id',p_old_cash.cash_account_id),
                'detail',pg_catalog.json_build_object('before_version',p_old_cash.row_version,'after_version',p_new_cash.row_version,
                    'before_balance_minor',dayu_platform.knowledge_numeric_json_v1(p_old_cash.balance_minor)::json,
                    'after_balance_minor',dayu_platform.knowledge_numeric_json_v1(p_new_cash.balance_minor)::json,
                    'before_reserved_minor',dayu_platform.knowledge_numeric_json_v1(p_old_cash.reserved_minor)::json,
                    'after_reserved_minor',dayu_platform.knowledge_numeric_json_v1(p_new_cash.reserved_minor)::json))),
            'lots_created',pg_catalog.json_build_array(pg_catalog.json_build_object('child_ordinal',0,
                'identity',s.portfolio||pg_catalog.jsonb_build_object('lot_id',p_lot.lot_id,'security_id',p_lot.security_id),
                'detail',pg_catalog.json_build_object('creation_origin',p_lot.creation_origin,
                    'initial_quantity',dayu_platform.knowledge_numeric_json_v1(p_lot.quantity)::json,
                    'initial_settled_quantity',dayu_platform.knowledge_numeric_json_v1(p_lot.settled_quantity)::json))),
            'lots_updated','[]'::json)),1)
    FROM scope s CROSS JOIN delta d;
$body$;

ALTER FUNCTION dayu_shadow_execution._build_buy_fill_child_manifest_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills,dayu_platform.shadow_fee_accruals,
    dayu_platform.shadow_position_lots,uuid,dayu_platform.shadow_admission_reservation_memberships,
    dayu_platform.shadow_reservations,dayu_platform.shadow_reservations,dayu_platform.shadow_cash_accounts,
    dayu_platform.shadow_cash_accounts,json,json,dayu_platform.shadow_ledger_transactions[],
    dayu_platform.shadow_ledger_postings[],json) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._build_buy_fill_child_manifest_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills,dayu_platform.shadow_fee_accruals,
    dayu_platform.shadow_position_lots,uuid,dayu_platform.shadow_admission_reservation_memberships,
    dayu_platform.shadow_reservations,dayu_platform.shadow_reservations,dayu_platform.shadow_cash_accounts,
    dayu_platform.shadow_cash_accounts,json,json,dayu_platform.shadow_ledger_transactions[],
    dayu_platform.shadow_ledger_postings[],json) FROM PUBLIC;
