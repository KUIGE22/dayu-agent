-- 首笔全量零费用 BUY 的原 O14 交易及 G04 投影。调用方持有真实 ADMISSION 和资源锁。
CREATE FUNCTION dayu_shadow_execution._buy_fill_g04_transaction_plan_v1(
    p_fill dayu_platform.shadow_fills,p_transaction dayu_platform.shadow_ledger_transactions,
    p_postings dayu_platform.shadow_ledger_postings[]
) RETURNS json LANGUAGE plpgsql VOLATILE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    debit_post dayu_platform.shadow_ledger_postings%ROWTYPE;
    credit_post dayu_platform.shadow_ledger_postings%ROWTYPE;
    role text;
    expected_amount numeric;
    debit_kind text;
    credit_kind text;
    source_fields json;
    invalid constant text:='SHADOW_BUY_FILL_LEDGER_PLAN_INVALID';
BEGIN
    IF pg_catalog.cardinality(p_postings) IS DISTINCT FROM 2 OR pg_catalog.array_lower(p_postings,1) IS DISTINCT FROM 1
       OR pg_catalog.array_ndims(p_postings) IS DISTINCT FROM 1 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    debit_post:=p_postings[1];
    credit_post:=p_postings[2];
    SELECT v.role,v.amount,v.debit_kind,v.credit_kind INTO STRICT role,expected_amount,debit_kind,credit_kind
    FROM (VALUES
        (0,'FILL_CASH','FILL_CASH_BUY',p_fill.notional_minor,'SYSTEM_EQUITY','CASH_RESERVED'),
        (1,'FILL_POSITION','FILL_POSITION_BUY',p_fill.quantity,'POSITION_AVAILABLE','SYSTEM_EQUITY'),
        (2,'T1_CREATE','T1_CREATE',p_fill.quantity,'SETTLEMENT_OBLIGATION','POSITION_AVAILABLE')
    ) v(ordinal,kind,role,amount,debit_kind,credit_kind)
    WHERE (v.ordinal,v.kind)=(p_transaction.economic_transaction_ordinal,p_transaction.transaction_kind);
    IF (p_fill.fill_side='BUY' AND p_fill.fill_ordinal=0
        AND p_transaction.transaction_version=1 AND p_transaction.effect_effect_kind='FILL'
        AND p_transaction.effect_effect_ordinal=0 AND p_transaction.economic_commit_ordinal=3
        AND p_transaction.transaction_amount_minor=expected_amount
        AND expected_amount>0 AND expected_amount<1e26::numeric AND expected_amount=pg_catalog.trunc(expected_amount)
        AND p_transaction.currency COLLATE pg_catalog."C" ~ '^[A-Z]{3}$'
        AND ROW(p_transaction.tenant_id,p_transaction.experiment_id,p_transaction.experiment_version,
                p_transaction.experiment_config_sha256,p_transaction.arm_id,p_transaction.arm_code,
                p_transaction.portfolio_id,p_transaction.portfolio_version,p_transaction.portfolio_sha256,
                p_transaction.effect_decision_batch_id,p_transaction.effect_decision_batch_version,
                p_transaction.effect_decision_batch_sha256,p_transaction.effect_unit_id,p_transaction.effect_unit_version,
                p_transaction.effect_unit_sha256,p_transaction.effect_candidate_id,p_transaction.effect_security_id,
                p_transaction.effect_execution_window_id,p_transaction.effect_effect_kind,p_transaction.effect_effect_ordinal,
                p_transaction.effect_effect_bundle_id,p_transaction.effect_effect_bundle_version,
                p_transaction.security_id,p_transaction.created_at)
            = ROW(p_fill.tenant_id,p_fill.experiment_id,p_fill.experiment_version,p_fill.experiment_config_sha256,
                p_fill.arm_id,p_fill.arm_code,p_fill.portfolio_id,p_fill.portfolio_version,p_fill.portfolio_sha256,
                p_fill.decision_batch_id,p_fill.decision_batch_version,p_fill.decision_batch_sha256,
                p_fill.unit_id,p_fill.unit_version,p_fill.unit_sha256,p_fill.candidate_id,p_fill.security_id,
                p_fill.execution_window_id,p_fill.bundle_effect_kind,p_fill.bundle_effect_ordinal,
                p_fill.execution_effect_bundle_id,p_fill.effect_bundle_version,p_fill.security_id,p_fill.occurred_at)
        AND p_transaction.effect_effect_bundle_sha256 IS NOT DISTINCT FROM p_fill.effect_bundle_sha256
        AND debit_post.posting_ordinal=0 AND credit_post.posting_ordinal=1
        AND (debit_post.account_kind,credit_post.account_kind)=(debit_kind,credit_kind)
        AND (debit_post.debit,debit_post.credit,credit_post.debit,credit_post.credit)=(expected_amount,0,0,expected_amount)
        AND (debit_post.currency,debit_post.security_id,credit_post.currency,credit_post.security_id)
            = (p_transaction.currency,p_transaction.security_id,p_transaction.currency,p_transaction.security_id)
        AND (p_transaction.economic_transaction_ordinal<>0 OR debit_post.system_account_code='TRADE_CLEARING')
        AND (p_transaction.economic_transaction_ordinal<>1 OR credit_post.system_account_code='TRADE_CLEARING')
        AND (p_transaction.economic_transaction_ordinal<>2 OR
            (debit_post.obligation_fill_id,debit_post.obligation_fill_ordinal,debit_post.obligation_fill_sha256)
                = (p_fill.fill_id,p_fill.fill_ordinal,p_fill.fill_sha256))) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._ledger_assert_fill_source_v2(p_fill);
    PERFORM dayu_platform._ledger_native_assert_hashes_v1_internal(p_transaction,'FILL',role,p_postings);

    -- 原 G04 FILL source 的 23 个字段，原叶摘要独立校验，不在此身份内。
    source_fields:=pg_catalog.json_build_object(
        'arm_code',p_fill.arm_code,'arm_id',p_fill.arm_id,'candidate_id',p_fill.candidate_id,
        'decision_batch_id',p_fill.decision_batch_id,'decision_batch_sha256',p_fill.decision_batch_sha256,
        'decision_batch_version',p_fill.decision_batch_version,'execution_window_id',p_fill.execution_window_id,
        'experiment_config_sha256',p_fill.experiment_config_sha256,'experiment_id',p_fill.experiment_id,
        'experiment_version',p_fill.experiment_version,'fill_id',p_fill.fill_id,'fill_ordinal',p_fill.fill_ordinal,
        'order_id',p_fill.order_id,'order_sha256',p_fill.order_sha256,'order_version',p_fill.order_version,
        'portfolio_id',p_fill.portfolio_id,'portfolio_sha256',p_fill.portfolio_sha256,'portfolio_version',p_fill.portfolio_version,
        'security_id',p_fill.security_id,'tenant_id',p_fill.tenant_id,'unit_id',p_fill.unit_id,
        'unit_sha256',p_fill.unit_sha256,'unit_version',p_fill.unit_version);
    RETURN pg_catalog.json_build_object(
        'economic_transaction_ordinal',p_transaction.economic_transaction_ordinal,'role',role,
        'source_child_ordinal',p_fill.fill_ordinal,'ledger_transaction_id',p_transaction.ledger_transaction_id,
        'transaction_version',p_transaction.transaction_version,
        'source_identity',pg_catalog.json_build_object('kind','FILL','fields',source_fields),
        'amount',pg_catalog.trunc(expected_amount)::text,'currency',p_transaction.currency,'security_id',p_transaction.security_id,
        'resource_identity',pg_catalog.json_build_object(
            'debit',dayu_platform._ledger_resource_projection_v2(debit_post,'FILL',role)::json,
            'credit',dayu_platform._ledger_resource_projection_v2(credit_post,'FILL',role)::json));
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._plan_buy_fill_ledger_v1(
    p_effect dayu_platform.execution_effect_bundles,p_fill dayu_platform.shadow_fills,
    p_lot dayu_platform.shadow_position_lots,p_reservation dayu_platform.shadow_reservations
) RETURNS TABLE (
    transaction_rows dayu_platform.shadow_ledger_transactions[],
    posting_rows dayu_platform.shadow_ledger_postings[],
    transaction_plan json
)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    actual_reservation dayu_platform.shadow_reservations%ROWTYPE;
    reserve_tx dayu_platform.shadow_ledger_transactions%ROWTYPE;
    reserve_debit dayu_platform.shadow_ledger_postings%ROWTYPE;
    reservation_member dayu_platform.shadow_admission_reservation_memberships%ROWTYPE;
    identity jsonb;
    scope_identity jsonb;
    post_base jsonb;
    cash_resource jsonb;
    position_resource jsonb;
    clearing_resource constant jsonb:='{"account_kind":"SYSTEM_EQUITY","system_account_code":"TRADE_CLEARING"}';
    tx dayu_platform.shadow_ledger_transactions%ROWTYPE;
    debit_post dayu_platform.shadow_ledger_postings%ROWTYPE;
    credit_post dayu_platform.shadow_ledger_postings%ROWTYPE;
    tx_id uuid;
    spec record;
    hashed record;
    plans json[]:=ARRAY[]::json[];
    invalid constant text:='SHADOW_BUY_FILL_LEDGER_PLAN_INVALID';
BEGIN
    identity:=dayu_shadow_execution._buy_fill_effect_identity_v1(p_effect);
    scope_identity:=dayu_shadow_execution._buy_fill_effect_scope_v1(identity);
    IF ((p_effect.effect_kind,p_effect.effect_ordinal,p_effect.effect_bundle_version,p_effect.economic_commit_ordinal)=('FILL',0,1,3)
        AND p_effect.arm_code='Q0' AND p_effect.expected_ledger_transaction_count=3 AND p_effect.expected_ledger_posting_count=6
        AND p_effect.effect_key_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND p_effect.execution_effect_bundle_id=dayu_platform._economic_uuid_v1_internal(
            pg_catalog.convert_to(p_effect.effect_key_sha256||':EFFECT','UTF8'))
        AND p_fill.fill_id=dayu_platform._economic_uuid_v1_internal(
            pg_catalog.convert_to(p_effect.effect_key_sha256||':FILL','UTF8'))
        AND pg_catalog.to_jsonb(p_lot) @> scope_identity
        AND pg_catalog.to_jsonb(p_reservation) @> scope_identity
        AND (p_lot.creation_origin,p_lot.security_id,p_lot.creating_order_id,p_lot.creating_order_version,p_lot.creating_order_sha256,
             p_lot.creating_fill_id,p_lot.creating_fill_ordinal,p_lot.creating_fill_sha256,p_lot.quantity,
             p_lot.settled_quantity,p_lot.reserved_quantity,p_lot.currency,p_lot.row_version,p_lot.created_at)
            = ('EXECUTION',p_fill.security_id,p_fill.order_id,p_fill.order_version,p_fill.order_sha256,
               p_fill.fill_id,0,p_fill.fill_sha256,p_fill.quantity,0,0,p_reservation.cash_currency,1,p_effect.created_at)
        AND (p_lot.created_effect_kind,p_lot.created_effect_ordinal,p_lot.created_effect_bundle_id,p_lot.created_effect_bundle_version)
            = (p_effect.effect_kind,p_effect.effect_ordinal,p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version)
        AND p_lot.created_effect_bundle_sha256 IS NOT DISTINCT FROM p_effect.effect_bundle_sha256
        AND p_lot.lot_creation_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND (p_reservation.resource_kind,p_reservation.reservation_purpose,p_reservation.state,p_reservation.row_version,
             p_reservation.filled_amount,p_reservation.released_amount,p_reservation.remaining_amount,p_reservation.initial_amount)
            = ('CASH','BUY_CASH_CEILING','HELD',1,0,0,p_fill.notional_minor,p_fill.notional_minor)
        AND p_reservation.closed_at IS NULL AND p_reservation.created_effect_kind='ADMISSION') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT r.* INTO STRICT actual_reservation FROM dayu_platform.shadow_reservations r
    WHERE (r.tenant_id,r.reservation_id)=(p_reservation.tenant_id,p_reservation.reservation_id);
    IF actual_reservation IS DISTINCT FROM p_reservation THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT m.* INTO STRICT reservation_member
    FROM dayu_platform.shadow_orders o
    JOIN dayu_platform.shadow_admission_reservation_memberships m ON
        (m.tenant_id,m.admission_id,m.admission_effect_key_sha256,m.reservation_manifest_root_sha256)
        = (o.tenant_id,o.admission_id,o.admission_effect_key_sha256,o.admission_reservation_manifest_root_sha256)
    WHERE (o.tenant_id,o.order_id,o.order_version,o.order_sha256)=(p_fill.tenant_id,p_fill.order_id,p_fill.order_version,p_fill.order_sha256)
      AND (o.state,o.side,o.filled_quantity,o.ordered_quantity)=('ACCEPTED','BUY',0,p_fill.quantity)
      AND (m.membership_ordinal,m.reservation_id,m.reservation_creation_sha256,m.reservation_effect_key_sha256,
           m.reservation_resource_identity_sha256,m.required_amount,m.reservation_cash_account_id,m.reservation_cash_currency)
          = (0,actual_reservation.reservation_id,actual_reservation.reservation_creation_sha256,actual_reservation.effect_key_sha256,
             actual_reservation.resource_identity_sha256,p_fill.notional_minor,actual_reservation.cash_account_id,actual_reservation.cash_currency);
    SELECT t.* INTO STRICT reserve_tx FROM dayu_platform.shadow_ledger_transactions t
    WHERE (t.tenant_id,t.effect_effect_bundle_id,t.effect_effect_bundle_version,t.effect_effect_bundle_sha256)
        = (actual_reservation.tenant_id,actual_reservation.created_effect_bundle_id,actual_reservation.created_effect_bundle_version,
           actual_reservation.created_effect_bundle_sha256)
      AND (t.transaction_kind,t.economic_transaction_ordinal,t.transaction_amount_minor,t.currency,t.security_id)
          = ('RESERVE',0,actual_reservation.initial_amount,actual_reservation.cash_currency,p_fill.security_id);
    PERFORM dayu_shadow_execution._verify_committed_buy_admission_ledger_v1(reserve_tx.tenant_id,reserve_tx.effect_effect_bundle_id,
        reserve_tx.effect_effect_bundle_version,reserve_tx.ledger_transaction_id,reserve_tx.transaction_version);
    SELECT p.* INTO STRICT reserve_debit FROM dayu_platform.shadow_ledger_postings p
    WHERE (p.tenant_id,p.ledger_transaction_id,p.transaction_version,p.transaction_fingerprint,p.posting_ordinal)
        = (reserve_tx.tenant_id,reserve_tx.ledger_transaction_id,reserve_tx.transaction_version,reserve_tx.transaction_fingerprint,0)
      AND (p.account_kind,p.reservation_id,p.reservation_creation_sha256,p.reservation_effect_key_sha256,
           p.reservation_resource_identity_sha256,p.cash_account_id,p.cash_currency)
          = ('CASH_RESERVED',reservation_member.reservation_id,reservation_member.reservation_creation_sha256,
             reservation_member.reservation_effect_key_sha256,reservation_member.reservation_resource_identity_sha256,
             reservation_member.reservation_cash_account_id,reservation_member.reservation_cash_currency);
    -- CASH_RESERVED 沿用 ADMISSION 真分录资源，FILL 的 original resource 投影包含真实 creation SHA。
    cash_resource:=dayu_platform._ledger_resource_projection_v2(reserve_debit,'FILL','FILL_CASH_BUY')::jsonb;
    position_resource:=pg_catalog.jsonb_build_object('account_kind','POSITION_AVAILABLE','position_lot_id',p_lot.lot_id,
        'position_security_id',p_lot.security_id,'position_lot_creation_sha256',p_lot.lot_creation_sha256);
    transaction_rows:=ARRAY[]::dayu_platform.shadow_ledger_transactions[];
    posting_rows:=ARRAY[]::dayu_platform.shadow_ledger_postings[];
    FOR spec IN SELECT v.* FROM (VALUES
        (0,'FILL_CASH','FILL_CASH_BUY',p_fill.notional_minor,clearing_resource,cash_resource),
        (1,'FILL_POSITION','FILL_POSITION_BUY',p_fill.quantity,position_resource,clearing_resource)
    ) v(ordinal,kind,role,amount,debit_resource,credit_resource) ORDER BY v.ordinal LOOP
        tx_id:=dayu_platform._economic_uuid_v1_internal(
            pg_catalog.convert_to(p_effect.effect_key_sha256||':LEDGER:'||spec.ordinal::text||':'||spec.role,'UTF8'));
        post_base:=scope_identity||pg_catalog.jsonb_build_object('ledger_transaction_id',tx_id,'transaction_version',1,
            'currency',actual_reservation.cash_currency,'security_id',p_fill.security_id,'created_at',p_effect.created_at);
        tx:=pg_catalog.jsonb_populate_record(NULL::dayu_platform.shadow_ledger_transactions,
            post_base||pg_catalog.jsonb_build_object(
                'economic_commit_ordinal',p_effect.economic_commit_ordinal,'economic_manifest_root_sha256',p_effect.economic_manifest_root_sha256,
                'economic_commit_sha256',p_effect.economic_commit_sha256,'economic_transaction_ordinal',spec.ordinal,
                'transaction_kind',spec.kind,'transaction_amount_minor',spec.amount,
                'effect_decision_batch_id',p_effect.decision_batch_id,'effect_decision_batch_version',p_effect.decision_batch_version,
                'effect_decision_batch_sha256',p_effect.decision_batch_sha256,'effect_unit_id',p_effect.unit_id,
                'effect_unit_version',p_effect.unit_version,'effect_unit_sha256',p_effect.unit_sha256,
                'effect_candidate_id',p_effect.candidate_id,'effect_security_id',p_effect.security_id,
                'effect_execution_window_id',p_effect.execution_window_id,'effect_effect_kind',p_effect.effect_kind,
                'effect_effect_ordinal',p_effect.effect_ordinal,'effect_effect_bundle_id',p_effect.execution_effect_bundle_id,
                'effect_effect_bundle_version',p_effect.effect_bundle_version,'effect_effect_bundle_sha256',p_effect.effect_bundle_sha256));
        debit_post:=pg_catalog.jsonb_populate_record(NULL::dayu_platform.shadow_ledger_postings,
            spec.debit_resource||post_base||pg_catalog.jsonb_build_object('posting_ordinal',0,'debit',spec.amount,'credit',0));
        credit_post:=pg_catalog.jsonb_populate_record(NULL::dayu_platform.shadow_ledger_postings,
            spec.credit_resource||post_base||pg_catalog.jsonb_build_object('posting_ordinal',1,'debit',0,'credit',spec.amount));
        SELECT * INTO STRICT hashed FROM dayu_platform._ledger_build_native_hashes_v1_internal(
            tx,ARRAY[debit_post,credit_post],'FILL',spec.role);
        transaction_rows:=pg_catalog.array_append(transaction_rows,hashed.transaction_row);
        posting_rows:=posting_rows||hashed.posting_rows;
        plans:=pg_catalog.array_append(plans,dayu_shadow_execution._buy_fill_g04_transaction_plan_v1(
            p_fill,hashed.transaction_row,hashed.posting_rows));
    END LOOP;
    transaction_plan:=pg_catalog.array_to_json(plans);
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._buy_fill_g04_transaction_plan_v1(
    dayu_platform.shadow_fills,dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_postings[])
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._plan_buy_fill_ledger_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills,dayu_platform.shadow_position_lots,dayu_platform.shadow_reservations)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._buy_fill_g04_transaction_plan_v1(
    dayu_platform.shadow_fills,dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_postings[]),
    dayu_shadow_execution._plan_buy_fill_ledger_v1(dayu_platform.execution_effect_bundles,dayu_platform.shadow_fills,
        dayu_platform.shadow_position_lots,dayu_platform.shadow_reservations)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
