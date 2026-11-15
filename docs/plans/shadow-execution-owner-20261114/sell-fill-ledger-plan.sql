-- 首笔全量 SELL 的 G04 只读计划。调用方锁定并复核历史准入、首笔前缀、资源和价格/费用来源。
-- 正费用行按 G04 的证券/现金键构造。原 fee_positive_population_exact_v1 的空值规则与其冲突。
CREATE FUNCTION dayu_shadow_execution._plan_first_full_sell_fill_ledger_v1(
    p_effect dayu_platform.execution_effect_bundles,p_fill dayu_platform.shadow_fills,
    p_fee dayu_platform.shadow_fee_accruals,p_order_before dayu_platform.shadow_orders,
    p_members dayu_platform.shadow_admission_reservation_memberships[],
    p_reservations dayu_platform.shadow_reservations[],
    p_cash_before dayu_platform.shadow_cash_accounts,p_lot_before dayu_platform.shadow_position_lots
) RETURNS TABLE(
    transaction_rows dayu_platform.shadow_ledger_transactions[],
    posting_rows dayu_platform.shadow_ledger_postings[],
    transaction_plan json,reservation_deltas json
)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    portfolio_fields constant text[]:=ARRAY[
        'tenant_id','experiment_id','experiment_version','experiment_config_sha256','arm_id','arm_code',
        'portfolio_id','portfolio_version','portfolio_sha256'];
    unit_fields constant text[]:=ARRAY[
        'decision_batch_id','decision_batch_version','decision_batch_sha256','unit_id','unit_version','unit_sha256',
        'candidate_id','security_id','execution_window_id'];
    effect_doc jsonb:=to_jsonb(p_effect);
    fill_doc jsonb:=to_jsonb(p_fill);
    fee_doc jsonb:=to_jsonb(p_fee);
    portfolio_scope jsonb;
    subject_scope jsonb;
    effect_fx jsonb;
    effect_source jsonb;
    fill_source jsonb;
    fee_source jsonb;
    cash_available jsonb;
    cash_reserved jsonb;
    position_reserved jsonb;
    reservation_resource jsonb;
    clearing constant jsonb:='{"account_kind":"SYSTEM_EQUITY","system_account_code":"TRADE_CLEARING"}';
    fee_expense constant jsonb:='{"account_kind":"SYSTEM_FEE","system_account_code":"FEE_EXPENSE"}';
    fee_payable constant jsonb:='{"account_kind":"SYSTEM_EQUITY","system_account_code":"FEE_PAYABLE"}';
    member dayu_platform.shadow_admission_reservation_memberships%ROWTYPE;
    reservation dayu_platform.shadow_reservations%ROWTYPE;
    tx dayu_platform.shadow_ledger_transactions%ROWTYPE;
    debit_post dayu_platform.shadow_ledger_postings%ROWTYPE;
    credit_post dayu_platform.shadow_ledger_postings%ROWTYPE;
    posting_scope jsonb;
    tx_id uuid;
    hashed record;
    spec record;
    tx_ordinal integer:=0;
    fee_amount numeric:=p_fee.incremental_fee_minor;
    ceiling numeric:=(p_members[2]).required_amount;
    release_amount numeric;
    consumed numeric;
    released numeric;
    plans json[]:=ARRAY[]::json[];
    deltas json[]:=ARRAY[]::json[];
    invalid constant text:='SHADOW_SELL_FILL_LEDGER_PLAN_INVALID';
BEGIN
    SELECT jsonb_object_agg(k,effect_doc->k) INTO portfolio_scope FROM unnest(portfolio_fields) s(k);
    SELECT jsonb_object_agg(k,effect_doc->k) INTO subject_scope FROM unnest(portfolio_fields||unit_fields) s(k);
    SELECT jsonb_object_agg('effect_'||k,effect_doc->k) INTO effect_fx FROM unnest(unit_fields||ARRAY[
        'effect_kind','effect_ordinal','effect_bundle_version','effect_bundle_sha256']) s(k);
    effect_fx:=effect_fx||jsonb_build_object('effect_effect_bundle_id',p_effect.execution_effect_bundle_id);
    effect_source:=subject_scope||jsonb_build_object(
        'effect_kind',p_effect.effect_kind,'effect_ordinal',p_effect.effect_ordinal,
        'execution_effect_bundle_id',p_effect.execution_effect_bundle_id,'effect_bundle_version',p_effect.effect_bundle_version);
    fill_source:=subject_scope||jsonb_build_object(
        'order_id',p_fill.order_id,'order_version',p_fill.order_version,'order_sha256',p_fill.order_sha256,
        'fill_id',p_fill.fill_id,'fill_ordinal',p_fill.fill_ordinal);
    fee_source:=fill_source||jsonb_build_object('fee_ordinal',p_fee.fee_ordinal);

    IF (NOT EXISTS (SELECT 1 FROM jsonb_each(subject_scope) s WHERE s.value='null'::jsonb)
        AND fill_doc@>subject_scope AND fee_doc@>subject_scope AND to_jsonb(p_order_before)@>subject_scope
        AND to_jsonb(p_cash_before)@>portfolio_scope AND to_jsonb(p_lot_before)@>portfolio_scope
        AND (p_effect.effect_kind,p_effect.effect_ordinal,p_effect.effect_bundle_version)=('FILL',0,1)
        AND p_effect.effect_key_sha256 COLLATE "C"~'^[0-9a-f]{64}$'
        AND p_effect.economic_commit_ordinal>=3
        AND p_effect.economic_manifest_root_sha256 COLLATE "C"~'^[0-9a-f]{64}$'
        AND p_effect.economic_commit_sha256 COLLATE "C"~'^[0-9a-f]{64}$'
        AND (p_effect.effect_bundle_sha256 IS NULL OR p_effect.effect_bundle_sha256 COLLATE "C"~'^[0-9a-f]{64}$')
        AND p_effect.execution_effect_bundle_id=dayu_platform._economic_uuid_v1_internal(
            convert_to(p_effect.effect_key_sha256::text||':EFFECT','UTF8'))
        AND p_fill.fill_id=dayu_platform._economic_uuid_v1_internal(
            convert_to(p_effect.effect_key_sha256::text||':FILL','UTF8'))
        AND (p_order_before.state,p_order_before.side,p_order_before.filled_quantity,p_order_before.ordered_quantity)
            =('ACCEPTED','SELL',0,p_fill.quantity)
        AND p_order_before.closed_at IS NULL AND p_order_before.row_version=2 AND p_order_before.order_version=1
        AND p_order_before.accepted_delta_quantity=-p_fill.quantity
        AND p_order_before.lot_size>0 AND mod(p_fill.quantity,nullif(p_order_before.lot_size,0))=0
        AND p_order_before.admission_id IS NOT NULL
        AND (p_fill.order_id,p_fill.order_version,p_fill.order_sha256)=
            (p_order_before.order_id,p_order_before.order_version,p_order_before.order_sha256)
        AND (p_fill.fill_side,p_fill.fill_ordinal,p_fill.bundle_effect_kind,p_fill.bundle_effect_ordinal,
             p_fill.execution_effect_bundle_id,p_fill.effect_bundle_version,p_fill.occurred_at)
            =('SELL',0,p_effect.effect_kind,p_effect.effect_ordinal,p_effect.execution_effect_bundle_id,
              p_effect.effect_bundle_version,p_effect.created_at)
        AND p_fill.effect_bundle_sha256 IS NOT DISTINCT FROM p_effect.effect_bundle_sha256
        AND p_fill.quantity>0 AND p_fill.quantity<1e26::numeric AND p_fill.quantity=trunc(p_fill.quantity)
        AND p_fill.price_minor>0 AND p_fill.price_minor=trunc(p_fill.price_minor)
        AND p_fill.notional_minor=p_fill.quantity*p_fill.price_minor AND p_fill.notional_minor<1e26::numeric
        AND isfinite(p_effect.created_at) AND p_effect.created_at>=p_order_before.created_at
        AND fee_doc@>fill_source
        AND (p_fee.fill_sha256,p_fee.fee_ordinal,p_fee.bundle_effect_kind,p_fee.bundle_effect_ordinal,
             p_fee.execution_effect_bundle_id,p_fee.effect_bundle_version,p_fee.occurred_at,
             p_fee.cumulative_notional_minor,p_fee.cumulative_fee_minor)
            =(p_fill.fill_sha256,0,p_effect.effect_kind,p_effect.effect_ordinal,p_effect.execution_effect_bundle_id,
              p_effect.effect_bundle_version,p_effect.created_at,p_fill.notional_minor,fee_amount)
        AND p_fee.effect_bundle_sha256 IS NOT DISTINCT FROM p_effect.effect_bundle_sha256
        AND p_fee.fee_sha256 COLLATE "C"~'^[0-9a-f]{64}$'
        AND p_fee.fee_policy_sha256 COLLATE "C"~'^[0-9a-f]{64}$'
        AND NOT EXISTS (SELECT 1 FROM jsonb_each(fee_doc) f
            WHERE (starts_with(f.key,'fee_accrual_') OR starts_with(f.key,'fee_settlement_')
                   OR f.key='fee_currency') AND f.value<>'null'::jsonb)
        AND p_cash_before.cash_account_id IS NOT NULL AND p_cash_before.currency=p_lot_before.currency
        AND p_cash_before.currency COLLATE "C"~'^[A-Z]{3}$'
        AND p_cash_before.balance_minor>=p_cash_before.reserved_minor
        AND (p_lot_before.security_id,p_lot_before.currency)=(p_fill.security_id,p_cash_before.currency)
        AND p_lot_before.lot_id IS NOT NULL AND p_lot_before.lot_creation_sha256 COLLATE "C"~'^[0-9a-f]{64}$'
        AND p_lot_before.quantity>=p_lot_before.settled_quantity
        AND p_lot_before.settled_quantity>=p_lot_before.reserved_quantity
        AND p_lot_before.reserved_quantity>=p_fill.quantity
        AND array_ndims(p_members)=1 AND array_lower(p_members,1)=1 AND cardinality(p_members)=2
        AND ceiling>=0 AND ceiling<1e26::numeric AND ceiling=trunc(ceiling)
        AND fee_amount>=0 AND fee_amount<=ceiling AND p_cash_before.reserved_minor>=ceiling
        AND array_ndims(p_reservations)=1 AND array_lower(p_reservations,1)=1
        AND cardinality(p_reservations)=1+(ceiling>0)::integer) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._ledger_assert_fill_source_v2(p_fill);
    release_amount:=ceiling-fee_amount;
    cash_available:=jsonb_build_object(
        'account_kind','CASH_AVAILABLE','cash_account_id',p_cash_before.cash_account_id,'cash_currency',p_cash_before.currency);

    -- 原 G04 只枚举有物理 Q18 的成员，按成员序号构造两笔预留的全量变动。
    FOR ordinal IN 0..1 LOOP
        member:=p_members[ordinal+1];
        IF (to_jsonb(member)@>subject_scope
            AND (member.admission_id,member.admission_effect_key_sha256,member.reservation_manifest_root_sha256,
                 member.membership_ordinal,member.reservation_purpose,member.resource_kind,member.required_amount)
                =(p_order_before.admission_id,p_order_before.admission_effect_key_sha256,
                  p_order_before.admission_reservation_manifest_root_sha256,ordinal,
                  CASE ordinal WHEN 0 THEN 'SELL_QUANTITY' ELSE 'SELL_FEE_CASH_CEILING' END,
                  CASE ordinal WHEN 0 THEN 'QUANTITY' ELSE 'CASH' END,
                  CASE ordinal WHEN 0 THEN p_fill.quantity ELSE ceiling END)) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        IF member.required_amount=0 THEN
            IF num_nonnulls(member.reservation_id,member.reservation_effect_key_sha256,member.reservation_resource_kind,
                member.reservation_resource_identity_sha256,member.reservation_creation_sha256,
                member.reservation_projection_receipt_id,member.reservation_projection_receipt_version,
                member.reservation_observed_row_version,member.reservation_observed_projection_sha256,
                member.reservation_projection_receipt_sha256,member.reservation_cash_account_id,member.reservation_cash_currency,
                member.reservation_position_lot_id,member.reservation_position_security_id,
                member.reservation_position_lot_creation_sha256)<>0 THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            CONTINUE;
        END IF;

        reservation:=p_reservations[ordinal+1];
        IF (to_jsonb(reservation)@>subject_scope
            AND (reservation.reservation_id,reservation.effect_key_sha256,reservation.reservation_purpose,
                 reservation.resource_kind,reservation.resource_identity_sha256,reservation.reservation_creation_sha256,
                 reservation.projection_sha256,reservation.row_version,reservation.state,reservation.initial_amount,
                 reservation.filled_amount,reservation.released_amount,reservation.remaining_amount)
                =(member.reservation_id,member.reservation_effect_key_sha256,member.reservation_purpose,
                  member.reservation_resource_kind,member.reservation_resource_identity_sha256,member.reservation_creation_sha256,
                  member.reservation_observed_projection_sha256,member.reservation_observed_row_version,'HELD',member.required_amount,
                  0,0,member.required_amount)
            AND member.reservation_resource_kind=member.resource_kind AND reservation.row_version=1
            AND reservation.closed_at IS NULL AND reservation.created_at=member.created_at
            AND (reservation.created_effect_kind,reservation.created_effect_ordinal,reservation.created_effect_bundle_id,
                 reservation.created_effect_bundle_version,reservation.created_effect_bundle_sha256)
                =('ADMISSION',0,p_order_before.created_effect_bundle_id,p_order_before.created_effect_bundle_version,
                  p_order_before.created_effect_bundle_sha256)
            AND (reservation.last_effect_kind,reservation.last_effect_ordinal,reservation.last_effect_bundle_id,
                 reservation.last_effect_bundle_version,reservation.last_effect_bundle_sha256)
                =(reservation.created_effect_kind,reservation.created_effect_ordinal,reservation.created_effect_bundle_id,
                  reservation.created_effect_bundle_version,reservation.created_effect_bundle_sha256)
            AND (reservation.cash_account_id,reservation.cash_currency,reservation.position_lot_id,
                 reservation.position_security_id,reservation.position_lot_creation_sha256)
                IS NOT DISTINCT FROM (member.reservation_cash_account_id,member.reservation_cash_currency,
                 member.reservation_position_lot_id,member.reservation_position_security_id,member.reservation_position_lot_creation_sha256)
            AND CASE ordinal WHEN 0 THEN
                (reservation.position_lot_id,reservation.position_security_id,reservation.position_lot_creation_sha256)
                    =(p_lot_before.lot_id,p_lot_before.security_id,p_lot_before.lot_creation_sha256)
                AND num_nonnulls(reservation.cash_account_id,reservation.cash_currency)=0
                ELSE (reservation.cash_account_id,reservation.cash_currency)=(p_cash_before.cash_account_id,p_cash_before.currency)
                AND num_nonnulls(reservation.position_lot_id,reservation.position_security_id,reservation.position_lot_creation_sha256)=0
                END) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;

        SELECT jsonb_object_agg('reservation_'||k,to_jsonb(reservation)->k) INTO reservation_resource
        FROM unnest(unit_fields||ARRAY['resource_kind','resource_identity_sha256','cash_account_id','cash_currency',
            'position_lot_id','position_security_id','position_lot_creation_sha256']) s(k);
        reservation_resource:=reservation_resource||jsonb_build_object(
            'reservation_id',reservation.reservation_id,'reservation_effect_key_sha256',reservation.effect_key_sha256,
            'reservation_purpose',reservation.reservation_purpose,'reservation_creation_sha256',reservation.reservation_creation_sha256);
        IF ordinal=0 THEN
            position_reserved:=reservation_resource||jsonb_build_object(
                'account_kind','POSITION_RESERVED','position_lot_id',p_lot_before.lot_id,
                'position_security_id',p_lot_before.security_id,'position_lot_creation_sha256',p_lot_before.lot_creation_sha256);
            consumed:=p_fill.quantity;
            released:=0;
        ELSE
            cash_reserved:=reservation_resource||cash_available||jsonb_build_object('account_kind','CASH_RESERVED');
            consumed:=fee_amount;
            released:=release_amount;
        END IF;
        deltas:=array_append(deltas,json_build_object('member_ordinal',ordinal,'source_kind','FILL_SURPLUS','source_child_ordinal',0,
            'basis',json_build_object('before_filled','0','before_released','0',
                'before_remaining',trunc(reservation.remaining_amount)::text,
                'consumed_delta',trunc(consumed)::text,'released_delta',trunc(released)::text,
                'after_filled',trunc(consumed)::text,'after_released',trunc(released)::text,'after_remaining','0',
                'release_transaction_amount',trunc(released)::text)));
    END LOOP;

    transaction_rows:=ARRAY[]::dayu_platform.shadow_ledger_transactions[];
    posting_rows:=ARRAY[]::dayu_platform.shadow_ledger_postings[];
    FOR spec IN SELECT v.* FROM (VALUES
        (0,'FILL_CASH','FILL_CASH_SELL',p_fill.notional_minor,cash_available,clearing,
            jsonb_build_object('kind','FILL','fields',fill_source)),
        (1,'FILL_POSITION','FILL_POSITION_SELL',p_fill.quantity,clearing,position_reserved,
            jsonb_build_object('kind','FILL','fields',fill_source)),
        (2,'FEE_ACCRUAL','FEE_ACCRUAL',fee_amount,fee_expense,fee_payable,
            jsonb_build_object('kind','FEE','fields',fee_source)),
        (3,'FEE_SETTLEMENT','FEE_SETTLEMENT',fee_amount,fee_payable,cash_reserved,
            jsonb_build_object('kind','FEE','fields',fee_source)),
        (4,'RELEASE','RELEASE_CASH',release_amount,cash_available,cash_reserved,
            jsonb_build_object('kind','RESERVATION_DELTA','operation',effect_source,'member_ordinal',1,'source_child_ordinal',0))
    ) v(sequence,kind,role_name,amount,debit_resource,credit_resource,source) WHERE v.amount>0 ORDER BY v.sequence LOOP
        tx_id:=dayu_platform._economic_uuid_v1_internal(
            convert_to(p_effect.effect_key_sha256::text||':LEDGER:'||tx_ordinal::text||':'||spec.role_name,'UTF8'));
        posting_scope:=portfolio_scope||jsonb_build_object('ledger_transaction_id',tx_id,'transaction_version',1,
            'currency',p_cash_before.currency,'security_id',p_fill.security_id,'created_at',p_effect.created_at);
        tx:=jsonb_populate_record(NULL::dayu_platform.shadow_ledger_transactions,
            posting_scope||effect_fx||jsonb_build_object(
                'economic_commit_ordinal',p_effect.economic_commit_ordinal,
                'economic_manifest_root_sha256',p_effect.economic_manifest_root_sha256,
                'economic_commit_sha256',p_effect.economic_commit_sha256,'economic_transaction_ordinal',tx_ordinal,
                'transaction_kind',spec.kind,'transaction_amount_minor',spec.amount));
        debit_post:=jsonb_populate_record(NULL::dayu_platform.shadow_ledger_postings,
            posting_scope||spec.debit_resource||jsonb_build_object('posting_ordinal',0,'debit',spec.amount,'credit',0));
        credit_post:=jsonb_populate_record(NULL::dayu_platform.shadow_ledger_postings,
            posting_scope||spec.credit_resource||jsonb_build_object('posting_ordinal',1,'debit',0,'credit',spec.amount));
        SELECT * INTO STRICT hashed FROM dayu_platform._ledger_build_native_hashes_v1_internal(
            tx,ARRAY[debit_post,credit_post],'FILL',spec.role_name);
        transaction_rows:=array_append(transaction_rows,hashed.transaction_row);
        posting_rows:=posting_rows||hashed.posting_rows;
        plans:=array_append(plans,json_build_object(
            'economic_transaction_ordinal',tx_ordinal,'role',spec.role_name,'source_child_ordinal',0,
            'ledger_transaction_id',tx_id,'transaction_version',1,'source_identity',spec.source,
            'amount',trunc(spec.amount)::text,'currency',p_cash_before.currency,'security_id',p_fill.security_id,
            'resource_identity',json_build_object(
                'debit',dayu_platform._ledger_resource_projection_v2(debit_post,'FILL',spec.role_name)::json,
                'credit',dayu_platform._ledger_resource_projection_v2(credit_post,'FILL',spec.role_name)::json)));
        tx_ordinal:=tx_ordinal+1;
    END LOOP;
    IF (p_effect.expected_ledger_transaction_count IS NOT NULL AND p_effect.expected_ledger_transaction_count<>tx_ordinal)
       OR (p_effect.expected_ledger_posting_count IS NOT NULL AND p_effect.expected_ledger_posting_count<>2*tx_ordinal) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    transaction_plan:=array_to_json(plans);
    reservation_deltas:=array_to_json(deltas);
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._plan_first_full_sell_fill_ledger_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills,dayu_platform.shadow_fee_accruals,dayu_platform.shadow_orders,
    dayu_platform.shadow_admission_reservation_memberships[],dayu_platform.shadow_reservations[],
    dayu_platform.shadow_cash_accounts,dayu_platform.shadow_position_lots
) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._plan_first_full_sell_fill_ledger_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills,dayu_platform.shadow_fee_accruals,dayu_platform.shadow_orders,
    dayu_platform.shadow_admission_reservation_memberships[],dayu_platform.shadow_reservations[],
    dayu_platform.shadow_cash_accounts,dayu_platform.shadow_position_lots
) FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
