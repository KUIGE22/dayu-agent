-- SELL 准入资源行。预像只含独立成员字段，原 Q66 封存后才计算衍生摘要。
CREATE FUNCTION dayu_shadow_execution._seal_sell_admission_reservation_v1(p_row dayu_platform.shadow_reservations)
RETURNS dayu_platform.shadow_reservations
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    columns constant text[] := ARRAY[
        'tenant_id','experiment_id','experiment_version','experiment_config_sha256',
        'decision_batch_id','decision_batch_version','decision_batch_sha256','arm_id','arm_code',
        'portfolio_id','portfolio_version','portfolio_sha256','unit_id','unit_version','unit_sha256',
        'candidate_id','security_id','execution_window_id','reservation_id','effect_key_sha256',
        'resource_kind','reservation_purpose','cash_account_id','cash_currency','position_lot_id',
        'position_security_id','position_lot_creation_sha256','resource_identity_sha256','initial_amount',
        'created_decision_batch_id','created_decision_batch_version','created_decision_batch_sha256',
        'created_unit_id','created_unit_version','created_unit_sha256','created_candidate_id','created_security_id',
        'created_execution_window_id','created_effect_kind','created_effect_ordinal','created_effect_bundle_id',
        'created_effect_bundle_version','created_effect_bundle_sha256','created_at'];
    preimage json;
BEGIN
    -- 原 Q18 编解码器提供同名同型字段。按冻结的 44 个创建字段顺序挑选。
    SELECT json_agg(f.value ORDER BY c.ordinal) INTO preimage
    FROM unnest(columns) WITH ORDINALITY c(name,ordinal)
    JOIN json_array_elements(dayu_platform._economic_q018_full_json_v1_internal(p_row)::json) f(value)
      ON f.value->>'name'=c.name
    HAVING count(*)=cardinality(columns) AND count(DISTINCT c.name)=cardinality(columns);
    IF preimage IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_SELL_ADMISSION_RESERVATION_INVALID';
    END IF;
    p_row.reservation_creation_sha256:=dayu_platform._economic_hash_v1_internal(
        'DAYU_ADMISSION_RESERVATION_CREATION_V1',dayu_platform.encode_pg_retained_json_value_v1(preimage,1));
    p_row.projection_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_ADMISSION_RESERVATION_FULL_PROJECTION_V1',
        convert_to(dayu_platform._economic_q018_hash_json_v1_internal(p_row),'UTF8'));
    RETURN p_row;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._sell_admission_reservation_delta_v1(e dayu_platform.execution_effect_bundles,
    r dayu_platform.shadow_reservations,m dayu_platform.shadow_admission_reservation_memberships) RETURNS json
LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT jsonb_set(jsonb_set(d.delta,'{source,source_child_ordinal}',to_jsonb(m.membership_ordinal)),
        '{source,member_ordinal}',to_jsonb(m.membership_ordinal))::json
    FROM (SELECT dayu_shadow_execution._buy_admission_reservation_delta_v1(e,r,m)::jsonb AS delta) d
$body$;

CREATE FUNCTION dayu_shadow_execution._assert_stored_sell_admission_effect_v1(p_effect dayu_platform.execution_effect_bundles)
RETURNS void LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
BEGIN
    IF (p_effect.tenant_id::text=current_setting('app.tenant_id',true) AND pg_my_temp_schema()=0
        AND p_effect.effect_kind='ADMISSION' AND p_effect.effect_ordinal=0 AND p_effect.effect_bundle_version=1
        AND p_effect.expected_admission_reservation_membership_count=2 AND p_effect.expected_reservation_delta_count IN (1,2)
        AND p_effect.effect_bundle_sha256=dayu_platform._economic_hash_v1_internal('DAYU_EFFECT_BUNDLE_SOURCE_V1',
            convert_to(dayu_platform._economic_q066_hash_json_v1_internal(p_effect),'UTF8'))
        AND EXISTS (SELECT 1 FROM dayu_platform.execution_effect_bundles e
            WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version)
                =(p_effect.tenant_id,p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version)
              AND e IS NOT DISTINCT FROM p_effect)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_SELL_ADMISSION_EFFECT_INVALID';
    END IF;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._plan_sell_admission_reservation_rows_v1(
    p_effect dayu_platform.execution_effect_bundles,p_risk dayu_platform.risk_verdicts,
    p_cash dayu_platform.shadow_cash_accounts,p_lot dayu_platform.shadow_position_lots,p_fee numeric
) RETURNS TABLE (reservations dayu_platform.shadow_reservations[],admission dayu_platform.shadow_admission_receipts,
    members dayu_platform.shadow_admission_reservation_memberships[],reservation_deltas json[])
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    planned record;
    reservation dayu_platform.shadow_reservations;
    member dayu_platform.shadow_admission_reservation_memberships;
    raw_members jsonb;
    fx jsonb;
    manifest json;
    delta json;
    admission_id uuid;
    root character(64);
    invalid constant text:='SHADOW_SELL_ADMISSION_RESERVATION_ROWS_INVALID';
BEGIN
    IF (p_effect.tenant_id::text=current_setting('app.tenant_id',true) AND pg_my_temp_schema()=0
        AND p_effect.effect_kind='ADMISSION' AND p_effect.effect_ordinal=0
        AND p_effect.execution_effect_bundle_id IS NOT NULL AND p_effect.effect_bundle_version=1
        AND p_effect.expected_admission_reservation_membership_count=2
        AND p_effect.expected_reservation_delta_count=1+(p_fee>0)::integer
        AND p_effect.economic_commit_ordinal>0 AND isfinite(p_effect.created_at)
        AND p_effect.economic_manifest_root_sha256::text COLLATE "C"~'^[0-9a-f]{64}$'
        AND p_effect.economic_commit_sha256::text COLLATE "C"~'^[0-9a-f]{64}$'
        AND (p_effect.tenant_id,p_effect.experiment_id,p_effect.experiment_version,p_effect.experiment_config_sha256,
             p_effect.decision_batch_id,p_effect.decision_batch_version,p_effect.decision_batch_sha256,
             p_effect.arm_id,p_effect.arm_code,p_effect.portfolio_id,p_effect.portfolio_version,p_effect.portfolio_sha256,
             p_effect.unit_id,p_effect.unit_version,p_effect.unit_sha256,p_effect.candidate_id,p_effect.security_id,
             p_effect.proposal_id,p_effect.proposal_version,p_effect.proposal_sha256,p_effect.risk_verdict_id,p_effect.verdict_sha256)
          =(p_risk.tenant_id,p_risk.experiment_id,p_risk.experiment_version,p_risk.experiment_config_sha256,
            p_risk.decision_batch_id,p_risk.decision_batch_version,p_risk.decision_batch_sha256,
            p_risk.arm_id,p_risk.arm_code,p_risk.portfolio_id,p_risk.portfolio_version,p_risk.portfolio_sha256,
            p_risk.unit_id,p_risk.unit_version,p_risk.unit_sha256,p_risk.candidate_id,p_risk.security_id,
            p_risk.proposal_id,p_risk.proposal_version,p_risk.proposal_sha256,p_risk.risk_verdict_id,p_risk.verdict_sha256)
        AND EXISTS (SELECT 1 FROM dayu_platform.risk_verdicts v WHERE (v.tenant_id,v.risk_verdict_id)
            =(p_risk.tenant_id,p_risk.risk_verdict_id) AND v IS NOT DISTINCT FROM p_risk)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT jsonb_agg(to_jsonb(m) ORDER BY m.membership_ordinal) INTO raw_members
    FROM dayu_shadow_execution._plan_sell_admission_members_v1(p_risk,p_effect.execution_window_id,
        p_effect.effect_key_sha256,p_cash,p_lot,-p_risk.accepted_delta_quantity,p_fee) m;
    IF jsonb_array_length(raw_members) IS DISTINCT FROM 2 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    admission_id:=dayu_platform._economic_uuid_v1_internal(dayu_platform.encode_pg_retained_json_value_v1(
        json_build_array('DAYU_STAGED_SELL_ADMISSION_ID_V1',p_effect.effect_key_sha256),1));
    root:=dayu_platform._economic_hash_v1_internal('DAYU_STAGED_SELL_ADMISSION_MEMBER_MANIFEST_V1',
        dayu_platform.encode_pg_retained_json_value_v1(json_build_array(p_effect.tenant_id,p_effect.execution_window_id,
            p_effect.effect_key_sha256,admission_id,raw_members),1));
    admission:=jsonb_populate_record(NULL::dayu_platform.shadow_admission_receipts,to_jsonb(p_effect)||jsonb_build_object(
        'current_quantity',p_risk.current_quantity,'accepted_target_quantity',p_risk.accepted_target_quantity,
        'accepted_delta_quantity',p_risk.accepted_delta_quantity,'side','SELL','ordered_quantity',-p_risk.accepted_delta_quantity,
        'lot_size',p_risk.lot_size,'expected_reservation_member_count',2,'admission_id',admission_id,
        'reservation_manifest_root_sha256',root));
    SELECT jsonb_object_agg(prefix.name||field.key,field.value) INTO fx
    FROM jsonb_each(jsonb_build_object('decision_batch_id',p_effect.decision_batch_id,
        'decision_batch_version',p_effect.decision_batch_version,'decision_batch_sha256',p_effect.decision_batch_sha256,
        'unit_id',p_effect.unit_id,'unit_version',p_effect.unit_version,'unit_sha256',p_effect.unit_sha256,
        'candidate_id',p_effect.candidate_id,'security_id',p_effect.security_id,'execution_window_id',p_effect.execution_window_id,
        'effect_kind',p_effect.effect_kind,'effect_ordinal',p_effect.effect_ordinal,'effect_bundle_id',p_effect.execution_effect_bundle_id,
        'effect_bundle_version',p_effect.effect_bundle_version,'effect_bundle_sha256',p_effect.effect_bundle_sha256)) field
    CROSS JOIN (VALUES ('created_'),('last_')) prefix(name);

    IF p_effect.effect_bundle_sha256 IS NOT NULL THEN
        PERFORM dayu_shadow_execution._assert_stored_sell_admission_effect_v1(p_effect);
        admission.admission_fingerprint:=dayu_shadow_execution._buy_admission_receipt_hash_v1(admission);
        manifest:=dayu_platform.parse_pg_retained_canonical_document_v1(p_effect.child_manifest_bytes);
        IF json_array_length(manifest->'families'->'reservation_deltas') IS DISTINCT FROM p_effect.expected_reservation_delta_count
           OR json_array_length(manifest->'families'->'admission_members') IS DISTINCT FROM 2 THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END IF;
    reservations:=ARRAY[]::dayu_platform.shadow_reservations[];
    members:=ARRAY[]::dayu_platform.shadow_admission_reservation_memberships[];
    reservation_deltas:=ARRAY[]::json[];
    FOR planned IN
        SELECT m.* FROM jsonb_to_recordset(raw_members) m(membership_ordinal integer,reservation_purpose text,
            resource_kind text,required_amount numeric,resource_identity_sha256 character(64),
            reservation_effect_key_sha256 character(64),reservation_id uuid,cash_account_id uuid,cash_currency character(3),
            position_lot_id uuid,position_security_id uuid,position_lot_creation_sha256 character(64))
        ORDER BY m.membership_ordinal
    LOOP
        member:=jsonb_populate_record(NULL::dayu_platform.shadow_admission_reservation_memberships,
            to_jsonb(admission)||jsonb_build_object('admission_effect_key_sha256',p_effect.effect_key_sha256,
                'membership_ordinal',planned.membership_ordinal,'reservation_purpose',planned.reservation_purpose,
                'resource_kind',planned.resource_kind,'required_amount',planned.required_amount));
        IF planned.required_amount>0 THEN
            reservation:=jsonb_populate_record(NULL::dayu_platform.shadow_reservations,to_jsonb(p_effect)||fx||jsonb_build_object(
                'reservation_id',planned.reservation_id,'effect_key_sha256',planned.reservation_effect_key_sha256,
                'resource_kind',planned.resource_kind,'reservation_purpose',planned.reservation_purpose,
                'cash_account_id',planned.cash_account_id,'cash_currency',planned.cash_currency,
                'position_lot_id',planned.position_lot_id,'position_security_id',planned.position_security_id,
                'position_lot_creation_sha256',planned.position_lot_creation_sha256,
                'resource_identity_sha256',planned.resource_identity_sha256,'initial_amount',planned.required_amount,
                'filled_amount',0,'released_amount',0,'remaining_amount',planned.required_amount,'state','HELD','row_version',1));
            member:=jsonb_populate_record(member,jsonb_build_object('reservation_id',reservation.reservation_id,
                'reservation_effect_key_sha256',reservation.effect_key_sha256,'reservation_resource_kind',reservation.resource_kind,
                'reservation_resource_identity_sha256',reservation.resource_identity_sha256,
                'reservation_projection_receipt_id',dayu_platform._economic_uuid_v1_internal(convert_to(
                    p_effect.effect_key_sha256::text||':RESERVATION:'||reservation.reservation_id::text||':1','UTF8')),
                'reservation_projection_receipt_version',1,'reservation_observed_row_version',1,
                'reservation_cash_account_id',reservation.cash_account_id,'reservation_cash_currency',reservation.cash_currency,
                'reservation_position_lot_id',reservation.position_lot_id,'reservation_position_security_id',reservation.position_security_id,
                'reservation_position_lot_creation_sha256',reservation.position_lot_creation_sha256));
            delta:=dayu_shadow_execution._sell_admission_reservation_delta_v1(p_effect,reservation,member);
            IF manifest IS NOT NULL THEN
                IF (manifest->'families'->'reservation_deltas'->cardinality(reservation_deltas)->'detail'->'delta')::jsonb
                   IS DISTINCT FROM delta::jsonb THEN
                    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
                END IF;
                reservation:=dayu_shadow_execution._seal_sell_admission_reservation_v1(reservation);
            END IF;
            reservations:=array_append(reservations,reservation);
            reservation_deltas:=array_append(reservation_deltas,delta);
        END IF;
        members:=array_append(members,member);
    END LOOP;
    RETURN NEXT;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._seal_sell_admission_member_row_v1(p_effect dayu_platform.execution_effect_bundles,
    p_admission dayu_platform.shadow_admission_receipts,p_member dayu_platform.shadow_admission_reservation_memberships,
    p_reservation dayu_platform.shadow_reservations,p_observation dayu_platform.shadow_projection_receipts
) RETURNS dayu_platform.shadow_admission_reservation_memberships
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    staged dayu_platform.shadow_admission_reservation_memberships;
    observed dayu_platform.shadow_projection_receipts;
    manifest json;
    invalid constant text:='SHADOW_SELL_ADMISSION_MEMBER_INVALID';
BEGIN
    PERFORM dayu_shadow_execution._assert_stored_sell_admission_effect_v1(p_effect);
    IF (p_admission.side='SELL' AND p_admission.expected_reservation_member_count=2
        AND (p_admission.tenant_id,p_admission.execution_effect_bundle_id,p_admission.effect_bundle_version,
             p_admission.effect_bundle_sha256,p_admission.effect_key_sha256)
          =(p_effect.tenant_id,p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version,
            p_effect.effect_bundle_sha256,p_effect.effect_key_sha256)
        AND p_admission.admission_fingerprint=dayu_shadow_execution._buy_admission_receipt_hash_v1(p_admission)
        AND EXISTS (SELECT 1 FROM dayu_platform.shadow_admission_receipts a WHERE (a.tenant_id,a.admission_id)
            =(p_admission.tenant_id,p_admission.admission_id) AND a IS NOT DISTINCT FROM p_admission)
        AND ((p_member.membership_ordinal=0 AND p_member.reservation_purpose='SELL_QUANTITY'
                AND p_member.resource_kind='QUANTITY' AND p_member.required_amount=p_admission.ordered_quantity)
          OR (p_member.membership_ordinal=1 AND p_member.reservation_purpose='SELL_FEE_CASH_CEILING'
                AND p_member.resource_kind='CASH' AND p_member.required_amount>=0))) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    staged:=jsonb_populate_record(NULL::dayu_platform.shadow_admission_reservation_memberships,to_jsonb(p_admission)||
        jsonb_build_object('admission_effect_key_sha256',p_admission.effect_key_sha256,
            'membership_ordinal',p_member.membership_ordinal,'reservation_purpose',p_member.reservation_purpose,
            'resource_kind',p_member.resource_kind,'required_amount',p_member.required_amount));
    manifest:=dayu_platform.parse_pg_retained_canonical_document_v1(p_effect.child_manifest_bytes);
    IF (manifest->'families'->'admission_members'->p_member.membership_ordinal->'detail')::jsonb IS DISTINCT FROM
        jsonb_build_object('membership_ordinal',p_member.membership_ordinal,'reservation_purpose',p_member.reservation_purpose,
            'resource_kind',p_member.resource_kind,'required_amount',dayu_platform.knowledge_numeric_json_v1(p_member.required_amount)::jsonb) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    IF p_member.required_amount>0 THEN
        IF ((p_reservation.tenant_id,p_reservation.created_effect_bundle_id,p_reservation.created_effect_bundle_version,
             p_reservation.created_effect_bundle_sha256,p_reservation.state,p_reservation.row_version,p_reservation.initial_amount,
             p_reservation.remaining_amount,p_reservation.filled_amount,p_reservation.released_amount,
             p_reservation.reservation_purpose,p_reservation.resource_kind)
          =(p_effect.tenant_id,p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version,p_effect.effect_bundle_sha256,
            'HELD',1::bigint,p_member.required_amount,p_member.required_amount,0::numeric,0::numeric,
            p_member.reservation_purpose,p_member.resource_kind)
            AND p_reservation IS NOT DISTINCT FROM dayu_shadow_execution._seal_sell_admission_reservation_v1(p_reservation)
            AND EXISTS (SELECT 1 FROM dayu_platform.shadow_reservations r WHERE (r.tenant_id,r.reservation_id)
                =(p_reservation.tenant_id,p_reservation.reservation_id) AND r IS NOT DISTINCT FROM p_reservation)) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        observed:=jsonb_populate_record(NULL::dayu_platform.shadow_projection_receipts,to_jsonb(p_effect)||jsonb_build_object(
            'projection_receipt_id',dayu_platform._economic_uuid_v1_internal(convert_to(p_effect.effect_key_sha256::text
                ||':RESERVATION:'||p_reservation.reservation_id::text||':1','UTF8')),
            'projection_receipt_version',1,'subject_kind','RESERVATION','economic_operation_key_sha256',p_effect.effect_key_sha256,
            'observed_row_version',p_reservation.row_version,'observed_projection_sha256',p_reservation.projection_sha256,
            'reservation_decision_batch_id',p_reservation.decision_batch_id,'reservation_decision_batch_version',p_reservation.decision_batch_version,
            'reservation_decision_batch_sha256',p_reservation.decision_batch_sha256,'reservation_unit_id',p_reservation.unit_id,
            'reservation_unit_version',p_reservation.unit_version,'reservation_unit_sha256',p_reservation.unit_sha256,
            'reservation_candidate_id',p_reservation.candidate_id,'reservation_security_id',p_reservation.security_id,
            'reservation_execution_window_id',p_reservation.execution_window_id,'reservation_id',p_reservation.reservation_id,
            'reservation_effect_key_sha256',p_reservation.effect_key_sha256,'reservation_resource_kind',p_reservation.resource_kind,
            'reservation_purpose',p_reservation.reservation_purpose,'reservation_cash_account_id',p_reservation.cash_account_id,
            'reservation_cash_currency',p_reservation.cash_currency,'reservation_position_lot_id',p_reservation.position_lot_id,
            'reservation_position_security_id',p_reservation.position_security_id,
            'reservation_position_lot_creation_sha256',p_reservation.position_lot_creation_sha256,
            'reservation_resource_identity_sha256',p_reservation.resource_identity_sha256,
            'reservation_creation_sha256',p_reservation.reservation_creation_sha256,'observed_at',p_effect.created_at));
        observed.projection_receipt_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_SHADOW_PROJECTION_RECEIPT_V1',
            convert_to(dayu_platform._economic_q074_hash_json_v1_internal(observed),'UTF8'));
        IF observed IS DISTINCT FROM p_observation OR NOT EXISTS (SELECT 1 FROM dayu_platform.shadow_projection_receipts q
            WHERE (q.tenant_id,q.projection_receipt_id,q.projection_receipt_version)
                =(observed.tenant_id,observed.projection_receipt_id,observed.projection_receipt_version)
              AND q IS NOT DISTINCT FROM observed) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        staged:=jsonb_populate_record(staged,jsonb_build_object(
            'reservation_id',observed.reservation_id,'reservation_effect_key_sha256',observed.reservation_effect_key_sha256,
            'reservation_resource_kind',observed.reservation_resource_kind,'reservation_resource_identity_sha256',observed.reservation_resource_identity_sha256,
            'reservation_projection_receipt_id',observed.projection_receipt_id,'reservation_projection_receipt_version',observed.projection_receipt_version,
            'reservation_observed_row_version',observed.observed_row_version,'reservation_cash_account_id',observed.reservation_cash_account_id,
            'reservation_cash_currency',observed.reservation_cash_currency,'reservation_position_lot_id',observed.reservation_position_lot_id,
            'reservation_position_security_id',observed.reservation_position_security_id,
            'reservation_position_lot_creation_sha256',observed.reservation_position_lot_creation_sha256));
        IF (manifest->'families'->'reservation_deltas'->p_member.membership_ordinal->'detail'->'delta')::jsonb IS DISTINCT FROM
            dayu_shadow_execution._sell_admission_reservation_delta_v1(p_effect,p_reservation,staged)::jsonb THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    ELSIF NOT (p_reservation IS NULL AND p_observation IS NULL AND p_effect.expected_reservation_delta_count=1) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    IF staged IS DISTINCT FROM p_member THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF p_member.required_amount>0 THEN
        staged.reservation_creation_sha256:=observed.reservation_creation_sha256;
        staged.reservation_observed_projection_sha256:=observed.observed_projection_sha256;
        staged.reservation_projection_receipt_sha256:=observed.projection_receipt_sha256;
    END IF;
    staged.member_sha256:=dayu_shadow_execution._buy_admission_member_hash_v1(staged);
    RETURN staged;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._seal_sell_admission_reservation_v1(dayu_platform.shadow_reservations)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._sell_admission_reservation_delta_v1(dayu_platform.execution_effect_bundles,
    dayu_platform.shadow_reservations,dayu_platform.shadow_admission_reservation_memberships) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._assert_stored_sell_admission_effect_v1(dayu_platform.execution_effect_bundles)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._plan_sell_admission_reservation_rows_v1(dayu_platform.execution_effect_bundles,
    dayu_platform.risk_verdicts,dayu_platform.shadow_cash_accounts,dayu_platform.shadow_position_lots,numeric)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._seal_sell_admission_member_row_v1(dayu_platform.execution_effect_bundles,
    dayu_platform.shadow_admission_receipts,dayu_platform.shadow_admission_reservation_memberships,
    dayu_platform.shadow_reservations,dayu_platform.shadow_projection_receipts) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._seal_sell_admission_reservation_v1(dayu_platform.shadow_reservations),
    dayu_shadow_execution._sell_admission_reservation_delta_v1(dayu_platform.execution_effect_bundles,
        dayu_platform.shadow_reservations,dayu_platform.shadow_admission_reservation_memberships),
    dayu_shadow_execution._assert_stored_sell_admission_effect_v1(dayu_platform.execution_effect_bundles),
    dayu_shadow_execution._plan_sell_admission_reservation_rows_v1(dayu_platform.execution_effect_bundles,
        dayu_platform.risk_verdicts,dayu_platform.shadow_cash_accounts,dayu_platform.shadow_position_lots,numeric),
    dayu_shadow_execution._seal_sell_admission_member_row_v1(dayu_platform.execution_effect_bundles,
        dayu_platform.shadow_admission_receipts,dayu_platform.shadow_admission_reservation_memberships,
        dayu_platform.shadow_reservations,dayu_platform.shadow_projection_receipts)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
