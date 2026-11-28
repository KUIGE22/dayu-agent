-- 原 G04 按 Q73 成员序号生成 SELL 准入预留交易。Q18 实际摘要只绑定到物理分录。
CREATE FUNCTION dayu_shadow_execution._plan_sell_admission_ledger_v1(
    p_effect dayu_platform.execution_effect_bundles,p_admission dayu_platform.shadow_admission_receipts,
    p_members dayu_platform.shadow_admission_reservation_memberships[],p_reservations dayu_platform.shadow_reservations[],
    p_cash dayu_platform.shadow_cash_accounts,p_lot dayu_platform.shadow_position_lots
)
RETURNS TABLE (
    transactions dayu_platform.shadow_ledger_transactions[],
    postings dayu_platform.shadow_ledger_postings[],
    transaction_plan json
)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    portfolio_fields constant text[]:=ARRAY[
        'tenant_id','experiment_id','experiment_version','experiment_config_sha256','arm_id','arm_code',
        'portfolio_id','portfolio_version','portfolio_sha256'];
    subject_fields constant text[]:=portfolio_fields||ARRAY[
        'decision_batch_id','decision_batch_version','decision_batch_sha256','unit_id','unit_version','unit_sha256',
        'candidate_id','security_id','execution_window_id'];
    portfolio_scope jsonb;
    subject_scope jsonb;
    effect_fx jsonb;
    reservation_fx jsonb;
    member dayu_platform.shadow_admission_reservation_memberships%ROWTYPE;
    reservation dayu_platform.shadow_reservations%ROWTYPE;
    tx dayu_platform.shadow_ledger_transactions%ROWTYPE;
    debit_post dayu_platform.shadow_ledger_postings%ROWTYPE;
    credit_post dayu_platform.shadow_ledger_postings%ROWTYPE;
    hashed record;
    source_plan json;
    resources json;
    plans json[]:=ARRAY[]::json[];
    posting_scope jsonb;
    available_account jsonb;
    role_name text;
    transaction_id uuid;
    fee_amount numeric:=(p_members[2]).required_amount;
    invalid constant text:='SHADOW_SELL_ADMISSION_LEDGER_INVALID';
BEGIN
    SELECT jsonb_object_agg(k,to_jsonb(p_effect)->k) INTO portfolio_scope FROM unnest(portfolio_fields) fields(k);
    SELECT jsonb_object_agg(k,to_jsonb(p_effect)->k) INTO subject_scope FROM unnest(subject_fields) fields(k);
    effect_fx:=jsonb_build_object(
        'decision_batch_id',p_effect.decision_batch_id,'decision_batch_version',p_effect.decision_batch_version,
        'decision_batch_sha256',p_effect.decision_batch_sha256,'unit_id',p_effect.unit_id,
        'unit_version',p_effect.unit_version,'unit_sha256',p_effect.unit_sha256,'candidate_id',p_effect.candidate_id,
        'security_id',p_effect.security_id,'execution_window_id',p_effect.execution_window_id,'effect_kind',p_effect.effect_kind,
        'effect_ordinal',p_effect.effect_ordinal,'effect_bundle_id',p_effect.execution_effect_bundle_id,
        'effect_bundle_version',p_effect.effect_bundle_version,'effect_bundle_sha256',p_effect.effect_bundle_sha256);
    IF (NOT EXISTS (SELECT 1 FROM jsonb_each(subject_scope) s WHERE s.value='null'::jsonb)
        AND to_jsonb(p_cash)@>portfolio_scope AND to_jsonb(p_lot)@>portfolio_scope
        AND to_jsonb(p_admission)@>subject_scope AND p_lot.security_id=p_effect.security_id
        AND p_cash.cash_account_id IS NOT NULL AND p_lot.lot_id IS NOT NULL
        AND p_cash.currency=p_lot.currency AND p_cash.currency COLLATE "C"~'^[A-Z]{3}$'
        AND p_lot.lot_creation_sha256 COLLATE "C"~'^[0-9a-f]{64}$'
        AND p_effect.effect_key_sha256 COLLATE "C"~'^[0-9a-f]{64}$'
        AND p_effect.effect_kind='ADMISSION' AND p_effect.effect_ordinal=0
        AND p_effect.execution_effect_bundle_id IS NOT NULL AND p_effect.effect_bundle_version=1
        AND p_effect.economic_commit_ordinal>=2
        AND p_effect.economic_manifest_root_sha256 COLLATE "C"~'^[0-9a-f]{64}$'
        AND p_effect.economic_commit_sha256 COLLATE "C"~'^[0-9a-f]{64}$'
        AND (p_effect.effect_bundle_sha256 IS NULL OR p_effect.effect_bundle_sha256 COLLATE "C"~'^[0-9a-f]{64}$')
        AND isfinite(p_effect.created_at)
        AND (p_admission.effect_kind,p_admission.effect_ordinal,p_admission.execution_effect_bundle_id,
             p_admission.effect_bundle_version,p_admission.effect_key_sha256,p_admission.created_at,
             p_admission.proposal_id,p_admission.proposal_version,p_admission.proposal_sha256,
             p_admission.risk_verdict_id,p_admission.verdict_sha256)
            =(p_effect.effect_kind,p_effect.effect_ordinal,p_effect.execution_effect_bundle_id,
              p_effect.effect_bundle_version,p_effect.effect_key_sha256,p_effect.created_at,
              p_effect.proposal_id,p_effect.proposal_version,p_effect.proposal_sha256,
              p_effect.risk_verdict_id,p_effect.verdict_sha256)
        AND p_admission.effect_bundle_sha256 IS NOT DISTINCT FROM p_effect.effect_bundle_sha256
        AND p_admission.side='SELL' AND p_admission.admission_id IS NOT NULL
        AND p_admission.expected_reservation_member_count=2
        AND p_admission.ordered_quantity>0
        AND p_admission.accepted_delta_quantity=-p_admission.ordered_quantity
        AND p_admission.accepted_target_quantity=p_admission.current_quantity+p_admission.accepted_delta_quantity
        AND array_ndims(p_members)=1 AND array_lower(p_members,1)=1 AND cardinality(p_members)=2
        AND fee_amount>=0
        AND array_ndims(p_reservations)=1 AND array_lower(p_reservations,1)=1
        AND cardinality(p_reservations)=1+(fee_amount>0)::integer) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    transactions:=ARRAY[]::dayu_platform.shadow_ledger_transactions[];
    postings:=ARRAY[]::dayu_platform.shadow_ledger_postings[];
    FOR ordinal IN 0..1 LOOP
        member:=p_members[ordinal+1];
        IF (to_jsonb(member)@>subject_scope AND member.created_at=p_effect.created_at
            AND (member.admission_id,member.admission_effect_key_sha256,member.membership_ordinal)
               =(p_admission.admission_id,p_admission.effect_key_sha256,ordinal)
            AND member.reservation_manifest_root_sha256 IS NOT DISTINCT FROM p_admission.reservation_manifest_root_sha256
            AND (CASE ordinal
                WHEN 0 THEN (member.reservation_purpose,member.resource_kind,member.required_amount)
                    =('SELL_QUANTITY','QUANTITY',p_admission.ordered_quantity)
                ELSE (member.reservation_purpose,member.resource_kind)=('SELL_FEE_CASH_CEILING','CASH')
            END)) IS NOT TRUE THEN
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
        reservation_fx:=to_jsonb(reservation);
        IF (to_jsonb(reservation)@>subject_scope AND member.reservation_id IS NOT NULL
            AND (reservation.reservation_id,reservation.effect_key_sha256,reservation.reservation_purpose,
                 reservation.resource_kind,reservation.resource_identity_sha256,reservation.created_at,reservation.state,
                 reservation.initial_amount,reservation.filled_amount,reservation.released_amount,reservation.remaining_amount,
                 reservation.row_version)
               =(member.reservation_id,member.reservation_effect_key_sha256,member.reservation_purpose,
                 member.resource_kind,member.reservation_resource_identity_sha256,p_effect.created_at,'HELD',
                 member.required_amount,0,0,member.required_amount,1)
            AND (reservation.cash_account_id,reservation.cash_currency,reservation.position_lot_id,
                 reservation.position_security_id,reservation.position_lot_creation_sha256)
                IS NOT DISTINCT FROM (member.reservation_cash_account_id,member.reservation_cash_currency,
                 member.reservation_position_lot_id,member.reservation_position_security_id,member.reservation_position_lot_creation_sha256)
            AND (member.reservation_resource_kind,member.reservation_projection_receipt_version,
                 member.reservation_observed_row_version)=(member.resource_kind,1,reservation.row_version)
            AND member.reservation_projection_receipt_id IS NOT NULL AND reservation.closed_at IS NULL
            AND reservation.effect_key_sha256 COLLATE "C"~'^[0-9a-f]{64}$'
            AND reservation.resource_identity_sha256 COLLATE "C"~'^[0-9a-f]{64}$'
            AND (member.reservation_creation_sha256 IS NULL OR member.reservation_creation_sha256=reservation.reservation_creation_sha256)
            AND (member.reservation_observed_projection_sha256 IS NULL OR member.reservation_observed_projection_sha256=reservation.projection_sha256)
            AND (CASE WHEN p_effect.effect_bundle_sha256 IS NULL
                THEN reservation.reservation_creation_sha256 IS NULL AND reservation.projection_sha256 IS NULL
                ELSE reservation.reservation_creation_sha256 COLLATE "C"~'^[0-9a-f]{64}$'
                    AND reservation.projection_sha256 COLLATE "C"~'^[0-9a-f]{64}$' END)
            AND member.required_amount>0 AND member.required_amount<1e26 AND member.required_amount=trunc(member.required_amount)
            AND NOT EXISTS (SELECT 1 FROM jsonb_each(effect_fx) f
                WHERE reservation_fx->('created_'||f.key) IS DISTINCT FROM f.value
                   OR reservation_fx->('last_'||f.key) IS DISTINCT FROM f.value)
        ) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;

        IF ordinal=0 THEN
            IF ((reservation.position_lot_id,reservation.position_security_id,reservation.position_lot_creation_sha256)
                =(p_lot.lot_id,p_lot.security_id,p_lot.lot_creation_sha256)
                AND reservation.cash_account_id IS NULL AND reservation.cash_currency IS NULL) IS NOT TRUE THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            role_name:='RESERVE_QUANTITY';
            available_account:=jsonb_build_object(
                'account_kind','POSITION_AVAILABLE','position_lot_id',p_lot.lot_id,
                'position_security_id',p_lot.security_id,'position_lot_creation_sha256',p_lot.lot_creation_sha256);
        ELSE
            IF ((reservation.cash_account_id,reservation.cash_currency)=(p_cash.cash_account_id,p_cash.currency)
                AND num_nonnulls(reservation.position_lot_id,reservation.position_security_id,reservation.position_lot_creation_sha256)=0)
                IS NOT TRUE THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            role_name:='RESERVE_CASH';
            available_account:=jsonb_build_object(
                'account_kind','CASH_AVAILABLE','cash_account_id',p_cash.cash_account_id,'cash_currency',p_cash.currency);
        END IF;

        transaction_id:=dayu_platform._economic_uuid_v1_internal(convert_to(
            'ADMISSION_SELL_RESERVE_TX_V1:'||p_effect.effect_key_sha256::text||':'||ordinal::text,'UTF8'));
        posting_scope:=portfolio_scope||jsonb_build_object('ledger_transaction_id',transaction_id,'transaction_version',1,
            'created_at',p_effect.created_at,'currency',p_cash.currency,'security_id',p_effect.security_id);
        tx:=jsonb_populate_record(NULL::dayu_platform.shadow_ledger_transactions,
            posting_scope||jsonb_build_object(
                'economic_commit_ordinal',p_effect.economic_commit_ordinal,'economic_manifest_root_sha256',p_effect.economic_manifest_root_sha256,
                'economic_commit_sha256',p_effect.economic_commit_sha256,'economic_transaction_ordinal',ordinal,
                'transaction_kind','RESERVE','transaction_amount_minor',member.required_amount)
            ||(SELECT jsonb_object_agg('effect_'||f.key,f.value) FROM jsonb_each(effect_fx) f));
        credit_post:=jsonb_populate_record(NULL::dayu_platform.shadow_ledger_postings,
            posting_scope||available_account||jsonb_build_object('posting_ordinal',1,'debit',0,'credit',member.required_amount));
        debit_post:=jsonb_populate_record(credit_post,jsonb_build_object(
            'account_kind',CASE ordinal WHEN 0 THEN 'POSITION_RESERVED' ELSE 'CASH_RESERVED' END,
            'posting_ordinal',0,'debit',member.required_amount,'credit',0,
            'reservation_decision_batch_id',member.decision_batch_id,'reservation_decision_batch_version',member.decision_batch_version,
            'reservation_decision_batch_sha256',member.decision_batch_sha256,'reservation_unit_id',member.unit_id,
            'reservation_unit_version',member.unit_version,'reservation_unit_sha256',member.unit_sha256,
            'reservation_candidate_id',member.candidate_id,'reservation_security_id',member.security_id,
            'reservation_execution_window_id',member.execution_window_id,'reservation_id',member.reservation_id,
            'reservation_effect_key_sha256',member.reservation_effect_key_sha256,'reservation_purpose',member.reservation_purpose,
            'reservation_resource_kind',member.resource_kind,'reservation_resource_identity_sha256',member.reservation_resource_identity_sha256,
            'reservation_cash_account_id',reservation.cash_account_id,'reservation_cash_currency',reservation.cash_currency,
            'reservation_position_lot_id',reservation.position_lot_id,'reservation_position_security_id',reservation.position_security_id,
            'reservation_position_lot_creation_sha256',reservation.position_lot_creation_sha256,
            'reservation_creation_sha256',reservation.reservation_creation_sha256));
        SELECT * INTO STRICT hashed FROM dayu_platform._ledger_build_native_hashes_v1_internal(
            tx,ARRAY[debit_post,credit_post],'ADMISSION',role_name);
        transactions:=array_append(transactions,hashed.transaction_row);
        postings:=postings||hashed.posting_rows;

        source_plan:=json_build_object('kind','ADMISSION_MEMBER','fields',json_build_object(
            'admission_id',member.admission_id,'arm_code',member.arm_code,'arm_id',member.arm_id,'candidate_id',member.candidate_id,
            'decision_batch_id',member.decision_batch_id,'decision_batch_sha256',member.decision_batch_sha256,
            'decision_batch_version',member.decision_batch_version,'execution_window_id',member.execution_window_id,
            'experiment_config_sha256',member.experiment_config_sha256,'experiment_id',member.experiment_id,
            'experiment_version',member.experiment_version,'membership_ordinal',member.membership_ordinal,
            'portfolio_id',member.portfolio_id,'portfolio_sha256',member.portfolio_sha256,'portfolio_version',member.portfolio_version,
            'reservation_purpose',member.reservation_purpose,'reservation_resource_identity_sha256',member.reservation_resource_identity_sha256,
            'resource_kind',member.resource_kind,'security_id',member.security_id,'tenant_id',member.tenant_id,
            'unit_id',member.unit_id,'unit_sha256',member.unit_sha256,'unit_version',member.unit_version));
        resources:=json_build_object(
            'debit',dayu_platform._ledger_resource_projection_v2(debit_post,'ADMISSION',role_name)::json,
            'credit',dayu_platform._ledger_resource_projection_v2(credit_post,'ADMISSION',role_name)::json);
        plans:=array_append(plans,json_build_object(
            'economic_transaction_ordinal',ordinal,'role',role_name,'source_child_ordinal',member.membership_ordinal,
            'ledger_transaction_id',transaction_id,'transaction_version',1,'source_identity',source_plan,
            'amount',trunc(member.required_amount)::text,'currency',p_cash.currency,'security_id',member.security_id,
            'resource_identity',resources));
    END LOOP;
    transaction_plan:=to_json(plans);
    RETURN NEXT;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._plan_sell_admission_ledger_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.shadow_admission_receipts,
    dayu_platform.shadow_admission_reservation_memberships[],dayu_platform.shadow_reservations[],
    dayu_platform.shadow_cash_accounts,dayu_platform.shadow_position_lots
) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._plan_sell_admission_ledger_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.shadow_admission_receipts,
    dayu_platform.shadow_admission_reservation_memberships[],dayu_platform.shadow_reservations[],
    dayu_platform.shadow_cash_accounts,dayu_platform.shadow_position_lots
) FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
