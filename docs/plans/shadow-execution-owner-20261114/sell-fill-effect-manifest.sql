-- Q0 首笔全量 SELL 的私有 Q66 封存层。调用方持有锁并提供完整的 Q16/Q17 前像。
-- 原 G04 的账本次序及额度由 SELL 计划产生。此处将同一前像和后像编码为原生子项。
CREATE FUNCTION dayu_shadow_execution._seal_sell_fill_effect_v1(
    p_draft dayu_shadow_execution.sell_fill_candidate_plan_v1,
    p_admission_effect dayu_platform.execution_effect_bundles,
    p_order_before dayu_platform.shadow_orders,
    p_checkpoint_before dayu_platform.unit_arm_continuation_checkpoints,
    p_cash_population dayu_platform.shadow_cash_accounts[],
    p_lot_population dayu_platform.shadow_position_lots[],
    p_members dayu_platform.shadow_admission_reservation_memberships[],
    p_reservations_before dayu_platform.shadow_reservations[]
) RETURNS dayu_platform.execution_effect_bundles
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    effect dayu_platform.execution_effect_bundles:=p_draft.effect_shell;
    fill_row dayu_platform.shadow_fills:=p_draft.fill_row;
    fee_row dayu_platform.shadow_fee_accruals:=p_draft.fee_row;
    order_event dayu_platform.shadow_order_events:=p_draft.order_event;
    cash_after dayu_platform.shadow_cash_accounts:=p_draft.cash_after;
    lot_after dayu_platform.shadow_position_lots:=p_draft.lot_after;
    cash_before dayu_platform.shadow_cash_accounts;
    lot_before dayu_platform.shadow_position_lots;
    member dayu_platform.shadow_admission_reservation_memberships;
    reservation_before dayu_platform.shadow_reservations;
    reservation_after dayu_platform.shadow_reservations;
    operation jsonb:=dayu_shadow_execution._buy_fill_effect_identity_v1(effect);
    portfolio_scope jsonb:=dayu_shadow_execution._buy_fill_effect_scope_v1(operation);
    unit_scope jsonb:=operation-ARRAY['effect_kind','effect_ordinal','execution_effect_bundle_id','effect_bundle_version'];
    last_fx jsonb:=dayu_shadow_execution._buy_fill_transition_last_fx_v1(effect)
        ||jsonb_build_object('projection_sha256',NULL);
    fee_ceiling numeric:=(p_members[2]).required_amount;
    fee_amount numeric:=fee_row.incremental_fee_minor;
    sold_quantity numeric:=fill_row.quantity;
    expected_consumed numeric;
    expected_released numeric;
    checkpoint_child json;
    ledger_children jsonb;
    families jsonb;
    delta_children jsonb:='[]'::jsonb;
    delta_index integer:=0;
    reservation_identity jsonb;
    delta jsonb;
    expected_delta jsonb;
    records_before json;
    records_after json;
    invalid constant text:='SHADOW_SELL_FILL_EFFECT_MANIFEST_INVALID';
BEGIN
    IF (effect.arm_code IN ('Q0','A1','A2') AND (effect.effect_kind,effect.effect_ordinal,effect.effect_bundle_version)=('FILL',0,1)
        AND num_nonnulls(effect.effect_bundle_sha256,effect.child_manifest_bytes,effect.child_manifest_root_sha256,
                         effect.cash_projection_before_root_sha256,effect.cash_projection_after_root_sha256,
                         effect.lot_projection_before_root_sha256,effect.lot_projection_after_root_sha256)=0
        AND NOT EXISTS (SELECT 1 FROM jsonb_each(operation) f WHERE f.value='null'::jsonb)
        AND (effect.expected_order_event_count,effect.expected_fill_count,effect.expected_fee_accrual_count,
             effect.expected_admission_reservation_membership_count,effect.expected_settlement_obligation_count,
             effect.expected_reversal_manifest_count,effect.expected_cash_created_count,effect.expected_cash_updated_count,
             effect.expected_lot_created_count,effect.expected_lot_updated_count)=(1,1,1,0,0,0,0,1,0,1)
        AND (effect.expected_checkpoint_count IS NULL OR effect.expected_checkpoint_count=1)
        AND (fill_row.fill_side,fill_row.fill_ordinal,fee_row.fee_ordinal,order_event.event_ordinal,order_event.event_kind)
            =('SELL',0,0,2,'FILLED')
        AND to_jsonb(fill_row)@>unit_scope AND to_jsonb(fee_row)@>unit_scope
        AND (fill_row.execution_effect_bundle_id,fill_row.effect_bundle_version,fill_row.occurred_at)
            =(effect.execution_effect_bundle_id,1,effect.created_at)
        AND (fee_row.execution_effect_bundle_id,fee_row.effect_bundle_version,fee_row.fill_id,fee_row.fill_ordinal,
             fee_row.fill_sha256,fee_row.occurred_at)
            =(effect.execution_effect_bundle_id,1,fill_row.fill_id,0,fill_row.fill_sha256,effect.created_at)
        AND fill_row.effect_bundle_sha256 IS NULL AND fee_row.effect_bundle_sha256 IS NULL
        AND fee_row.cumulative_fee_minor=fee_amount AND fee_amount>=0 AND fee_ceiling>=fee_amount
        AND order_event IS NOT DISTINCT FROM dayu_shadow_execution._sell_fill_order_event_v1(p_order_before,fill_row)
        AND (array_lower(p_members,1),cardinality(p_members))=(1,2)
        AND ((p_members[1]).membership_ordinal,(p_members[1]).reservation_purpose,(p_members[1]).required_amount,
             (p_members[2]).membership_ordinal,(p_members[2]).reservation_purpose)
            =(0,'SELL_QUANTITY',sold_quantity,1,'SELL_FEE_CASH_CEILING')
        AND cardinality(p_reservations_before)=effect.expected_reservation_delta_count
        AND cardinality(p_draft.reservations_after)=effect.expected_reservation_delta_count
        AND json_typeof(p_draft.reservation_deltas)='array'
        AND json_array_length(p_draft.reservation_deltas)=effect.expected_reservation_delta_count
        AND json_typeof(p_draft.transaction_plan)='array'
        AND json_array_length(p_draft.transaction_plan)=effect.expected_ledger_transaction_count
        AND cardinality(p_draft.transaction_rows)=effect.expected_ledger_transaction_count
        AND cardinality(p_draft.posting_rows)=effect.expected_ledger_posting_count
        AND effect.expected_ledger_transaction_count=2+2*(fee_amount>0)::integer+(fee_ceiling>fee_amount)::integer
        AND effect.expected_ledger_posting_count=2*effect.expected_ledger_transaction_count
        AND effect.expected_reservation_delta_count=1+(fee_ceiling>0)::integer) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT c.* INTO STRICT cash_before FROM unnest(p_cash_population) c WHERE c.cash_account_id=cash_after.cash_account_id;
    SELECT l.* INTO STRICT lot_before FROM unnest(p_lot_population) l WHERE l.lot_id=lot_after.lot_id;
    IF (SELECT count(DISTINCT c.cash_account_id) FROM unnest(p_cash_population) c)
            IS DISTINCT FROM cardinality(p_cash_population)::bigint
       OR (SELECT count(DISTINCT l.lot_id) FROM unnest(p_lot_population) l)
            IS DISTINCT FROM cardinality(p_lot_population)::bigint
       OR (cash_before.reserved_minor>=fee_ceiling AND lot_before.security_id=effect.security_id
           AND lot_before.settled_quantity>=sold_quantity AND lot_before.reserved_quantity>=sold_quantity) IS NOT TRUE
       OR cash_after IS DISTINCT FROM jsonb_populate_record(cash_before,last_fx||jsonb_build_object(
            'balance_minor',cash_before.balance_minor+fill_row.notional_minor-fee_amount,
            'reserved_minor',cash_before.reserved_minor-fee_ceiling,
            'row_version',cash_before.row_version+1,'ledger_cursor',cash_before.ledger_cursor+1))
       OR lot_after IS DISTINCT FROM jsonb_populate_record(lot_before,last_fx||jsonb_build_object(
            'settled_quantity',lot_before.settled_quantity-sold_quantity,
            'reserved_quantity',lot_before.reserved_quantity-sold_quantity,'row_version',lot_before.row_version+1)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    FOREACH member IN ARRAY p_members LOOP
        IF member.required_amount=0 THEN
            CONTINUE;
        END IF;
        SELECT r.* INTO STRICT reservation_before FROM unnest(p_reservations_before) r WHERE r.reservation_id=member.reservation_id;
        SELECT r.* INTO STRICT reservation_after FROM unnest(p_draft.reservations_after) r WHERE r.reservation_id=member.reservation_id;
        expected_consumed:=CASE member.membership_ordinal WHEN 0 THEN sold_quantity ELSE fee_amount END;
        expected_released:=member.required_amount-expected_consumed;
        delta:=(p_draft.reservation_deltas->delta_index)::jsonb;
        expected_delta:=jsonb_build_object(
            'member_ordinal',member.membership_ordinal,'source_kind','FILL_SURPLUS','source_child_ordinal',fill_row.fill_ordinal,
            'basis',jsonb_build_object('before_filled','0','before_released','0',
                'before_remaining',trunc(member.required_amount)::text,'consumed_delta',trunc(expected_consumed)::text,
                'released_delta',trunc(expected_released)::text,'after_filled',trunc(expected_consumed)::text,
                'after_released',trunc(expected_released)::text,'after_remaining','0',
                'release_transaction_amount',trunc(expected_released)::text));
        IF delta IS DISTINCT FROM expected_delta
           OR (to_jsonb(member)@>unit_scope AND to_jsonb(reservation_before)@>unit_scope
               AND (member.admission_id,member.admission_effect_key_sha256)
                  =(p_order_before.admission_id,p_admission_effect.effect_key_sha256)
               AND (reservation_before.reservation_purpose,reservation_before.effect_key_sha256,
                    reservation_before.projection_sha256,reservation_before.row_version)
                  =(member.reservation_purpose,member.reservation_effect_key_sha256,
                    member.reservation_observed_projection_sha256,member.reservation_observed_row_version)
               AND (reservation_before.state,reservation_before.initial_amount,reservation_before.filled_amount,
                    reservation_before.released_amount,reservation_before.remaining_amount)
                  =('HELD',member.required_amount,0,0,member.required_amount)
               AND reservation_before.closed_at IS NULL) IS NOT TRUE
           OR reservation_after IS DISTINCT FROM jsonb_populate_record(reservation_before,last_fx||jsonb_build_object(
                'filled_amount',expected_consumed,'released_amount',expected_released,'remaining_amount',0,
                'state',CASE WHEN expected_released>0 THEN 'RELEASED' ELSE 'CONSUMED' END,
                'row_version',reservation_before.row_version+1,'closed_at',effect.created_at)) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        reservation_identity:=to_jsonb(reservation_before)-ARRAY[
            'filled_amount','released_amount','remaining_amount','state','projection_sha256','row_version','closed_at',
            'last_decision_batch_id','last_decision_batch_version','last_decision_batch_sha256','last_unit_id',
            'last_unit_version','last_unit_sha256','last_candidate_id','last_security_id','last_execution_window_id',
            'last_effect_kind','last_effect_ordinal','last_effect_bundle_id','last_effect_bundle_version','last_effect_bundle_sha256']
            ||jsonb_build_object('initial_amount',dayu_platform.knowledge_numeric_json_v1(reservation_before.initial_amount)::json,
                'created_at',dayu_platform.fee_timestamp_json_v1(reservation_before.created_at)::json);
        delta_children:=delta_children||jsonb_build_array(jsonb_build_object('child_ordinal',delta_index,
            'identity',unit_scope||jsonb_build_object('reservation_id',reservation_before.reservation_id),
            'detail',jsonb_build_object('delta',jsonb_build_object(
                'member',to_jsonb(member)||jsonb_build_object(
                    'required_amount',dayu_platform.knowledge_numeric_json_v1(member.required_amount)::json,
                    'created_at',dayu_platform.fee_timestamp_json_v1(member.created_at)::json),
                'reservation_identity',reservation_identity,
                'before',jsonb_build_object('filled',delta->'basis'->'before_filled','released',delta->'basis'->'before_released',
                    'remaining',delta->'basis'->'before_remaining','state',reservation_before.state,
                    'row_version',reservation_before.row_version,'closed_at',NULL),
                'after',jsonb_build_object('filled',delta->'basis'->'after_filled','released',delta->'basis'->'after_released',
                    'remaining',delta->'basis'->'after_remaining','state',reservation_after.state,
                    'row_version',reservation_after.row_version,
                    'closed_at',dayu_platform.knowledge_timestamp_json_v1(reservation_after.closed_at)::json),
                'source_kind',delta->'source_kind','source',jsonb_build_object(
                    'operation',operation,'source_child_ordinal',delta->'source_child_ordinal',
                    'member_ordinal',delta->'member_ordinal','original_effect',NULL),
                'consumed_delta',delta->'basis'->'consumed_delta','released_delta',delta->'basis'->'released_delta'))));
        delta_index:=delta_index+1;
    END LOOP;

    effect.expected_checkpoint_count:=1;
    SELECT p.checkpoint_child INTO STRICT checkpoint_child
    FROM dayu_shadow_execution._plan_sell_fill_t0_checkpoint_v1(p_checkpoint_before,p_admission_effect,effect,p_order_before,fill_row) p;
    ledger_children:=dayu_shadow_execution._sell_fill_fee_ledger_children_v1(
        effect,p_draft.transaction_rows,p_draft.posting_rows,p_draft.transaction_plan);
    IF (delta_index,jsonb_array_length(ledger_children->'ledger_transactions'),jsonb_array_length(ledger_children->'ledger_postings'))
       IS DISTINCT FROM (effect.expected_reservation_delta_count,effect.expected_ledger_transaction_count,
                         effect.expected_ledger_posting_count) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    families:=jsonb_build_object(
        'order_events',jsonb_build_array(jsonb_build_object('child_ordinal',0,
            'identity',unit_scope||jsonb_build_object(
                'order_id',order_event.order_id,'order_version',order_event.order_version,'event_ordinal',order_event.event_ordinal),
            'detail',jsonb_build_object('event_ordinal',order_event.event_ordinal,'event_kind',order_event.event_kind))),
        'fills',jsonb_build_array(jsonb_build_object('child_ordinal',0,
            'identity',unit_scope||jsonb_build_object('fill_id',fill_row.fill_id),
            'detail',jsonb_build_object('fill_ordinal',fill_row.fill_ordinal))),
        'fees',jsonb_build_array(jsonb_build_object('child_ordinal',0,
            'identity',unit_scope||jsonb_build_object(
                'order_id',fill_row.order_id,'order_version',fill_row.order_version,'fee_ordinal',fee_row.fee_ordinal),
            'detail',jsonb_build_object('fill_id',fill_row.fill_id,'fill_ordinal',fill_row.fill_ordinal,'fee_ordinal',fee_row.fee_ordinal))),
        'admission_members','[]'::jsonb,'reservation_deltas',delta_children,
        'ledger_transactions',ledger_children->'ledger_transactions','ledger_postings',ledger_children->'ledger_postings',
        'settlement_obligations','[]'::jsonb,'checkpoints',jsonb_build_array(checkpoint_child),
        'reversal_manifests','[]'::jsonb,'cash_created','[]'::jsonb,
        'cash_updated',jsonb_build_array(jsonb_build_object('child_ordinal',0,
            'identity',portfolio_scope||jsonb_build_object('cash_account_id',cash_before.cash_account_id),
            'detail',jsonb_build_object('before_version',cash_before.row_version,'after_version',cash_after.row_version,
                'before_balance_minor',dayu_platform.knowledge_numeric_json_v1(cash_before.balance_minor)::json,
                'after_balance_minor',dayu_platform.knowledge_numeric_json_v1(cash_after.balance_minor)::json,
                'before_reserved_minor',dayu_platform.knowledge_numeric_json_v1(cash_before.reserved_minor)::json,
                'after_reserved_minor',dayu_platform.knowledge_numeric_json_v1(cash_after.reserved_minor)::json))),
        'lots_created','[]'::jsonb,
        'lots_updated',jsonb_build_array(jsonb_build_object('child_ordinal',0,
            'identity',portfolio_scope||jsonb_build_object('lot_id',lot_before.lot_id,'security_id',lot_before.security_id),
            'detail',jsonb_build_object('before_version',lot_before.row_version,'after_version',lot_after.row_version,
                'before_quantity',dayu_platform.knowledge_numeric_json_v1(lot_before.quantity)::json,
                'after_quantity',dayu_platform.knowledge_numeric_json_v1(lot_after.quantity)::json,
                'before_settled_quantity',dayu_platform.knowledge_numeric_json_v1(lot_before.settled_quantity)::json,
                'after_settled_quantity',dayu_platform.knowledge_numeric_json_v1(lot_after.settled_quantity)::json,
                'before_reserved_quantity',dayu_platform.knowledge_numeric_json_v1(lot_before.reserved_quantity)::json,
                'after_reserved_quantity',dayu_platform.knowledge_numeric_json_v1(lot_after.reserved_quantity)::json))));
    SELECT sum(jsonb_array_length(f.value))::integer INTO effect.expected_child_count FROM jsonb_each(families) f;
    effect.child_manifest_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema',json_build_object('schema_name','investment.effect-child-manifest-ledger-v2','schema_version',1),
        'operation',operation,'transaction_plan',p_draft.transaction_plan,'families',families),1);
    effect.child_manifest_root_sha256:=dayu_platform._economic_hash_v1_internal(
        'DAYU_EFFECT_CHILD_MANIFEST_V2',effect.child_manifest_bytes);

    SELECT json_agg(dayu_shadow_execution._buy_fill_state_record_v1(dayu_shadow_execution._admission_pre_e_native_v5(c),operation,
               jsonb_build_object('tenant_id',c.tenant_id,'cash_account_id',c.cash_account_id),
               'Q016',c.row_version,false,false) ORDER BY c.tenant_id,c.cash_account_id),
           json_agg(dayu_shadow_execution._buy_fill_state_record_v1(
               dayu_shadow_execution._admission_pre_e_native_v5(CASE WHEN c.cash_account_id=cash_before.cash_account_id THEN cash_after ELSE c END),
               operation,jsonb_build_object('tenant_id',c.tenant_id,'cash_account_id',c.cash_account_id),'Q016',
               CASE WHEN c.cash_account_id=cash_before.cash_account_id THEN cash_after.row_version ELSE c.row_version END,
               false,c.cash_account_id=cash_before.cash_account_id) ORDER BY c.tenant_id,c.cash_account_id)
    INTO records_before,records_after FROM unnest(p_cash_population) c;
    effect.cash_projection_before_root_sha256:=dayu_shadow_execution._buy_fill_state_root_v1('CASH',portfolio_scope,records_before);
    effect.cash_projection_after_root_sha256:=dayu_shadow_execution._buy_fill_state_root_v1('CASH',portfolio_scope,records_after);

    SELECT json_agg(dayu_shadow_execution._buy_fill_state_record_v1(dayu_platform._economic_q017_full_json_v1_internal(l)::json,operation,
               jsonb_build_object('tenant_id',l.tenant_id,'lot_id',l.lot_id),'Q017',l.row_version,false,false) ORDER BY l.tenant_id,l.lot_id),
           json_agg(dayu_shadow_execution._buy_fill_state_record_v1(dayu_platform._economic_q017_full_json_v1_internal(
               CASE WHEN l.lot_id=lot_before.lot_id THEN lot_after ELSE l END)::json,operation,
               jsonb_build_object('tenant_id',l.tenant_id,'lot_id',l.lot_id),'Q017',
               CASE WHEN l.lot_id=lot_before.lot_id THEN lot_after.row_version ELSE l.row_version END,
               false,l.lot_id=lot_before.lot_id) ORDER BY l.tenant_id,l.lot_id)
    INTO records_before,records_after FROM unnest(p_lot_population) l;
    effect.lot_projection_before_root_sha256:=dayu_shadow_execution._buy_fill_state_root_v1('LOT',portfolio_scope,records_before);
    effect.lot_projection_after_root_sha256:=dayu_shadow_execution._buy_fill_state_root_v1('LOT',portfolio_scope,records_after);
    effect.effect_bundle_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_EFFECT_BUNDLE_SOURCE_V1',
        convert_to(dayu_platform._economic_q066_hash_json_v1_internal(effect),'UTF8'));
    RETURN effect;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._seal_sell_fill_effect_v1(
    dayu_shadow_execution.sell_fill_candidate_plan_v1,dayu_platform.execution_effect_bundles,dayu_platform.shadow_orders,
    dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_position_lots[],
    dayu_platform.shadow_admission_reservation_memberships[],dayu_platform.shadow_reservations[])
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._seal_sell_fill_effect_v1(
    dayu_shadow_execution.sell_fill_candidate_plan_v1,dayu_platform.execution_effect_bundles,dayu_platform.shadow_orders,
    dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_position_lots[],
    dayu_platform.shadow_admission_reservation_memberships[],dayu_platform.shadow_reservations[])
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
