-- 成交草案使用原行类型。没有 Q48 当日终态和 Q66 摘要前，不产生可写父行。
CREATE TYPE dayu_shadow_execution.sell_fill_candidate_plan_v1 AS (
    effect_shell dayu_platform.execution_effect_bundles,economic_anchor dayu_platform.shadow_projection_receipts,
    fill_row dayu_platform.shadow_fills,fee_row dayu_platform.shadow_fee_accruals,order_event dayu_platform.shadow_order_events,
    transaction_rows dayu_platform.shadow_ledger_transactions[],posting_rows dayu_platform.shadow_ledger_postings[],
    transaction_plan json,reservation_deltas json,cash_after dayu_platform.shadow_cash_accounts,
    lot_after dayu_platform.shadow_position_lots,reservations_after dayu_platform.shadow_reservations[],operation_bytes bytea
);
ALTER TYPE dayu_shadow_execution.sell_fill_candidate_plan_v1 OWNER TO dayu_platform_function_owner;
REVOKE ALL ON TYPE dayu_shadow_execution.sell_fill_candidate_plan_v1
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;

-- 只消费已锁、已核验的来源。计算候选行及分录，不写入。
CREATE FUNCTION dayu_shadow_execution._project_sell_fill_candidate_v1(
    p_admission_effect dayu_platform.execution_effect_bundles,p_order dayu_platform.shadow_orders,
    p_events dayu_platform.shadow_order_events[],p_portfolio dayu_platform.shadow_portfolios,
    p_cash dayu_platform.shadow_cash_accounts,p_lot dayu_platform.shadow_position_lots,
    p_members dayu_platform.shadow_admission_reservation_memberships[],p_reservations dayu_platform.shadow_reservations[],
    p_policy dayu_platform.quant_policy_snapshots,p_operation_key character,p_pre_e bytea,
    p_price numeric,p_market_sha character,p_simulation_sha character,p_time timestamptz
) RETURNS dayu_shadow_execution.sell_fill_candidate_plan_v1
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    draft dayu_shadow_execution.sell_fill_candidate_plan_v1;
    leaves record;
    ledger record;
    fee_ceiling numeric:=(p_members[2]).required_amount;
    fee_release numeric;
    fee_units numeric;
    sold_quantity numeric;
    notional numeric;
    after_fields jsonb;
    reservation dayu_platform.shadow_reservations;
    planned_fill numeric;
    planned_release numeric;
    reservation_count integer;
    transaction_count integer;
    invalid constant text:='SHADOW_SELL_FILL_CANDIDATE_INVALID';
BEGIN
    IF (p_admission_effect.effect_kind='ADMISSION' AND p_order.admission_effect_key_sha256=p_admission_effect.effect_key_sha256
        AND (p_portfolio.head_economic_commit_ordinal,p_portfolio.head_economic_manifest_root_sha256,p_portfolio.head_economic_commit_sha256)
            =(p_admission_effect.economic_commit_ordinal,p_admission_effect.economic_manifest_root_sha256,p_admission_effect.economic_commit_sha256)
        AND p_pre_e IS NOT NULL) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    draft.operation_bytes:=p_pre_e;
    SELECT s.* INTO STRICT leaves FROM dayu_shadow_execution._plan_sell_fill_native_leaves_v1(
        p_order,p_events,p_policy,p_operation_key,p_price,
        p_market_sha,p_simulation_sha,p_time) s;
    draft.fill_row:=leaves.fill_row;
    draft.fee_row:=leaves.fee_row;
    draft.order_event:=leaves.order_event;
    sold_quantity:=(draft.fill_row).quantity;
    notional:=(draft.fill_row).notional_minor;
    fee_units:=(draft.fee_row).incremental_fee_minor;
    fee_release:=fee_ceiling-fee_units;
    IF (fee_units>=0 AND fee_release>=0 AND p_cash.reserved_minor>=fee_ceiling
        AND p_cash.balance_minor>=p_cash.reserved_minor AND p_cash.balance_minor+notional-fee_units<1e38::numeric
        AND p_lot.settled_quantity>=sold_quantity AND p_lot.reserved_quantity>=sold_quantity) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    draft.economic_anchor:=dayu_platform._economic_plan_authority_v1_internal(
        p_portfolio,p_operation_key,'FILL',draft.operation_bytes,p_time);
    reservation_count:=cardinality(p_reservations);
    transaction_count:=2+2*(fee_units>0)::integer+(fee_release>0)::integer;
    draft.effect_shell:=jsonb_populate_record(NULL::dayu_platform.execution_effect_bundles,
        leaves.effect_identity::jsonb||jsonb_build_object(
            'proposal_id',(p_admission_effect).proposal_id,'proposal_version',(p_admission_effect).proposal_version,
            'proposal_sha256',(p_admission_effect).proposal_sha256,'risk_verdict_id',(p_admission_effect).risk_verdict_id,
            'verdict_sha256',(p_admission_effect).verdict_sha256,'effect_key_sha256',p_operation_key,
            'economic_commit_ordinal',(draft.economic_anchor).economic_commit_ordinal,
            'economic_manifest_root_sha256',(draft.economic_anchor).economic_manifest_root_sha256,
            'economic_commit_sha256',(draft.economic_anchor).economic_commit_sha256,'created_at',p_time,
            'expected_order_event_count',1,'expected_fill_count',1,'expected_fee_accrual_count',1,
            'expected_admission_reservation_membership_count',0,'expected_reservation_delta_count',reservation_count,
            'expected_ledger_transaction_count',transaction_count,'expected_ledger_posting_count',2*transaction_count,
            'expected_settlement_obligation_count',0,'expected_reversal_manifest_count',0,
            'expected_cash_created_count',0,'expected_cash_updated_count',1,
            'expected_lot_created_count',0,'expected_lot_updated_count',1));
    -- 终态 Q48 的原生清单尚不能封存，父行和子项摘要因此不生成。
    SELECT s.* INTO STRICT ledger FROM dayu_shadow_execution._plan_first_full_sell_fill_ledger_v1(
        draft.effect_shell,draft.fill_row,draft.fee_row,p_order,p_members,p_reservations,
        p_cash,p_lot) s;
    draft.transaction_rows:=ledger.transaction_rows;
    draft.posting_rows:=ledger.posting_rows;
    draft.transaction_plan:=ledger.transaction_plan;
    draft.reservation_deltas:=ledger.reservation_deltas;
    IF (cardinality(draft.transaction_rows),cardinality(draft.posting_rows),json_array_length(draft.reservation_deltas))
        IS DISTINCT FROM (transaction_count,2*transaction_count,reservation_count) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    after_fields:=dayu_shadow_execution._buy_fill_transition_last_fx_v1(draft.effect_shell)
        ||jsonb_build_object('projection_sha256',NULL);
    draft.cash_after:=jsonb_populate_record(p_cash,after_fields||jsonb_build_object(
        'balance_minor',(p_cash).balance_minor+notional-fee_units,
        'reserved_minor',(p_cash).reserved_minor-fee_ceiling,
        'row_version',(p_cash).row_version+1,'ledger_cursor',(p_cash).ledger_cursor+1));
    draft.lot_after:=jsonb_populate_record(p_lot,after_fields||jsonb_build_object(
        'settled_quantity',(p_lot).settled_quantity-sold_quantity,
        'reserved_quantity',(p_lot).reserved_quantity-sold_quantity,
        'row_version',(p_lot).row_version+1));
    draft.reservations_after:=ARRAY[]::dayu_platform.shadow_reservations[];
    FOREACH reservation IN ARRAY p_reservations LOOP
        IF reservation.reservation_purpose='SELL_QUANTITY' THEN
            planned_fill:=sold_quantity;
            planned_release:=0;
        ELSE
            planned_fill:=fee_units;
            planned_release:=fee_release;
        END IF;
        draft.reservations_after:=array_append(draft.reservations_after,jsonb_populate_record(reservation,
            after_fields||jsonb_build_object('filled_amount',planned_fill,'released_amount',planned_release,
                'remaining_amount',0,'state',CASE WHEN planned_release>0 THEN 'RELEASED' ELSE 'CONSUMED' END,
                'closed_at',p_time,'row_version',reservation.row_version+1)));
    END LOOP;
    RETURN draft;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

-- 原六参入口完成认证后才调用。最后一次复核覆盖造行时间。
CREATE FUNCTION dayu_shadow_execution._plan_sell_fill_candidate_v1(
    p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint
) RETURNS dayu_shadow_execution.sell_fill_candidate_plan_v1
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    locked record;
    draft dayu_shadow_execution.sell_fill_candidate_plan_v1;
BEGIN
    SELECT s.* INTO STRICT locked FROM dayu_shadow_execution._plan_locked_initial_sell_fill_v1(
        p_tenant,p_request,p_job,p_attempt,p_fence) s;
    draft:=dayu_shadow_execution._project_sell_fill_candidate_v1(
        locked.admission_effect,locked.order_before,locked.order_events,locked.portfolio_before,
        locked.cash_before,locked.lot_before,locked.members,locked.reservations,locked.policy,
        locked.operation_key,locked.pre_e_bytes,locked.price_minor,locked.market_snapshot_sha256,
        locked.simulation_policy_sha256,locked.occurred_at);
    IF ((draft.fill_row).quantity,(draft.fill_row).notional_minor,(draft.fee_row).incremental_fee_minor)
        IS DISTINCT FROM (locked.quantity,locked.notional_minor,locked.incremental_fee_minor) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_SELL_FILL_CANDIDATE_INVALID';
    END IF;
    PERFORM dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    RETURN draft;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_SELL_FILL_CANDIDATE_INVALID';
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._project_sell_fill_candidate_v1(dayu_platform.execution_effect_bundles,
    dayu_platform.shadow_orders,dayu_platform.shadow_order_events[],dayu_platform.shadow_portfolios,
    dayu_platform.shadow_cash_accounts,dayu_platform.shadow_position_lots,dayu_platform.shadow_admission_reservation_memberships[],
    dayu_platform.shadow_reservations[],dayu_platform.quant_policy_snapshots,character,bytea,numeric,character,character,timestamptz)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._plan_sell_fill_candidate_v1(uuid,uuid,uuid,uuid,bigint)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._project_sell_fill_candidate_v1(dayu_platform.execution_effect_bundles,
    dayu_platform.shadow_orders,dayu_platform.shadow_order_events[],dayu_platform.shadow_portfolios,
    dayu_platform.shadow_cash_accounts,dayu_platform.shadow_position_lots,dayu_platform.shadow_admission_reservation_memberships[],
    dayu_platform.shadow_reservations[],dayu_platform.quant_policy_snapshots,character,bytea,numeric,character,character,timestamptz),
    dayu_shadow_execution._plan_sell_fill_candidate_v1(uuid,uuid,uuid,uuid,bigint)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
