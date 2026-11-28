-- Isolated F2 first terminal zero-fee BUY plan. Requires the existing native PRE_E encoders.
-- F2-state-root-schema-WORKING.json SHA-256 fd21b9f67bf8a5691d53a34d82384808ff0ddeee6414e37e77691be9e9fc2cda.
-- The private caller owns the portfolio lock, full typed population capture and actual postflight.
CREATE FUNCTION dayu_shadow_execution._buy_fill_effect_identity_v1(p_effect dayu_platform.execution_effect_bundles)
RETURNS jsonb LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp
AS $body$
    SELECT pg_catalog.jsonb_build_object(
        'tenant_id',p_effect.tenant_id,'experiment_id',p_effect.experiment_id,
        'experiment_version',p_effect.experiment_version,'experiment_config_sha256',p_effect.experiment_config_sha256,
        'decision_batch_id',p_effect.decision_batch_id,'decision_batch_version',p_effect.decision_batch_version,
        'decision_batch_sha256',p_effect.decision_batch_sha256,'arm_id',p_effect.arm_id,'arm_code',p_effect.arm_code,
        'portfolio_id',p_effect.portfolio_id,'portfolio_version',p_effect.portfolio_version,'portfolio_sha256',p_effect.portfolio_sha256,
        'unit_id',p_effect.unit_id,'unit_version',p_effect.unit_version,'unit_sha256',p_effect.unit_sha256,
        'candidate_id',p_effect.candidate_id,'security_id',p_effect.security_id,'execution_window_id',p_effect.execution_window_id,
        'effect_kind',p_effect.effect_kind,'effect_ordinal',p_effect.effect_ordinal,
        'execution_effect_bundle_id',p_effect.execution_effect_bundle_id,'effect_bundle_version',p_effect.effect_bundle_version)
$body$;

CREATE FUNCTION dayu_shadow_execution._buy_fill_effect_scope_v1(p_identity jsonb)
RETURNS jsonb LANGUAGE sql IMMUTABLE STRICT SECURITY INVOKER
SET search_path=pg_catalog,pg_temp
AS $body$
    SELECT p_identity - ARRAY['decision_batch_id','decision_batch_version','decision_batch_sha256',
        'unit_id','unit_version','unit_sha256','candidate_id','security_id','execution_window_id','effect_kind',
        'effect_ordinal','execution_effect_bundle_id','effect_bundle_version']
$body$;

-- Normalize only explicit current rows. Typed historical SHA and true NULL remain literal.
CREATE FUNCTION dayu_shadow_execution._buy_fill_state_record_v1(
    p_native_fields json,p_identity jsonb,p_pk jsonb,p_table text,p_row_version bigint,
    p_created_current boolean,p_last_current boolean
) RETURNS json LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp
AS $body$
DECLARE
    native_row jsonb;
    row_scope jsonb;
    role_prefix text;
    uses_current_effect boolean;
    effect_keys jsonb;
    historical_sha jsonb;
    fx_count bigint;
    field_count bigint;
    fields json;
    scope_keys constant text[]:=ARRAY['tenant_id','experiment_id','experiment_version','experiment_config_sha256',
        'arm_id','arm_code','portfolio_id','portfolio_version','portfolio_sha256'];
    effect_suffix constant text[]:=ARRAY['decision_batch_id','decision_batch_version','decision_batch_sha256',
        'unit_id','unit_version','unit_sha256','candidate_id','security_id','execution_window_id','effect_kind',
        'effect_ordinal','effect_bundle_id','effect_bundle_version'];
    invalid constant text:='SHADOW_BUY_FILL_STATE_INVALID';
BEGIN
    SELECT pg_catalog.jsonb_object_agg(f->>'name',f->'value'),pg_catalog.count(DISTINCT f->>'name') INTO native_row,field_count
    FROM pg_catalog.json_array_elements(p_native_fields) f;
    SELECT pg_catalog.jsonb_object_agg(k,native_row->k) INTO row_scope FROM pg_catalog.unnest(scope_keys) k;
    IF field_count IS DISTINCT FROM (CASE p_table WHEN 'Q016' THEN 46::bigint WHEN 'Q017' THEN 56::bigint END)
       OR row_scope IS DISTINCT FROM dayu_shadow_execution._buy_fill_effect_scope_v1(p_identity)
       OR (p_row_version>=0 AND p_created_current IS NOT NULL AND p_last_current IS NOT NULL
           AND (NOT p_created_current OR p_last_current)) IS NOT TRUE
       OR (native_row->>'row_version')::bigint IS DISTINCT FROM p_row_version
       OR p_pk IS DISTINCT FROM pg_catalog.jsonb_build_object('tenant_id',native_row->'tenant_id',
            CASE p_table WHEN 'Q016' THEN 'cash_account_id' ELSE 'lot_id' END,
            CASE p_table WHEN 'Q016' THEN native_row->'cash_account_id' ELSE native_row->'lot_id' END)
       OR EXISTS (SELECT 1 FROM pg_catalog.jsonb_each(p_pk) x WHERE x.value='null'::jsonb) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    FOREACH role_prefix IN ARRAY ARRAY['created_','last_'] LOOP
        uses_current_effect:=CASE role_prefix WHEN 'created_' THEN p_created_current ELSE p_last_current END;
        SELECT pg_catalog.jsonb_object_agg(CASE WHEN k='effect_bundle_id' THEN 'execution_effect_bundle_id' ELSE k END,
                                           native_row->(role_prefix||k)),
               pg_catalog.count(*) FILTER (WHERE native_row->(role_prefix||k) IS DISTINCT FROM 'null'::jsonb)
        INTO effect_keys,fx_count FROM pg_catalog.unnest(effect_suffix) k;
        historical_sha:=native_row->(role_prefix||'effect_bundle_sha256');
        IF uses_current_effect THEN
            IF row_scope||effect_keys IS DISTINCT FROM p_identity OR historical_sha IS DISTINCT FROM 'null'::jsonb THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
        ELSIF row_scope||effect_keys IS NOT DISTINCT FROM p_identity
            OR ((fx_count=0 AND historical_sha='null'::jsonb) OR
                (fx_count=13 AND pg_catalog.jsonb_typeof(historical_sha)='string'
                 AND (historical_sha#>>'{}') COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$')) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END LOOP;
    IF p_last_current THEN
        IF native_row->'projection_sha256' IS DISTINCT FROM 'null'::jsonb THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    ELSIF ((native_row->>'projection_sha256') COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT pg_catalog.json_agg(pg_catalog.json_build_object('name',f->'name','sql_type',f->'sql_type','value',
        CASE
        WHEN (f->>'name'='created_effect_bundle_sha256' AND p_created_current)
             OR (f->>'name'='last_effect_bundle_sha256' AND p_last_current)
            THEN pg_catalog.json_build_object('kind','CURRENT_PARENT_EFFECT','version',1,
                'source_field','effect_bundle_sha256','identity',p_identity)
        WHEN f->>'name'='projection_sha256' AND p_last_current
            THEN pg_catalog.json_build_object('kind','CURRENT_ROW_PROJECTION','version',1,
                'table',p_table,'pk',p_pk,'observed_row_version',p_row_version,'identity',p_identity)
        ELSE pg_catalog.json_build_object('kind','LITERAL','native',f->'value')
        END) ORDER BY ord)
    INTO fields FROM pg_catalog.json_array_elements(p_native_fields) WITH ORDINALITY x(f,ord);
    RETURN pg_catalog.json_build_object('fields',fields);
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._buy_fill_state_root_v1(p_family text,p_scope jsonb,p_records json)
RETURNS char(64) LANGUAGE sql IMMUTABLE STRICT SECURITY INVOKER
SET search_path=pg_catalog,pg_temp
AS $body$
    SELECT dayu_platform._economic_hash_v1_internal('DAYU_FILL_STATE_SET_V1',
        dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_object(
            'schema','investment.first-buy.state-set','version',1,'family',p_family,'scope',p_scope,'records',p_records),1))
$body$;

CREATE FUNCTION dayu_shadow_execution._buy_fill_cash_projection_sha256_v1(p_cash dayu_platform.shadow_cash_accounts)
RETURNS char(64) LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp
AS $body$
DECLARE
    fields json;
BEGIN
    IF (p_cash.last_effect_kind='FILL' AND p_cash.last_effect_bundle_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$')
       IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_BUY_FILL_STATE_INVALID';
    END IF;
    SELECT pg_catalog.json_agg(pg_catalog.json_build_object('name',f->'name','sql_type',f->'sql_type','value',
            pg_catalog.json_build_object('kind','LITERAL','native',f->'value')) ORDER BY ord)
    INTO fields
    FROM pg_catalog.json_array_elements(dayu_shadow_execution._admission_pre_e_native_v5(p_cash)) WITH ORDINALITY x(f,ord)
    WHERE f->>'name'<>'projection_sha256';
    RETURN dayu_platform._economic_hash_v1_internal('DAYU_FILL_CASH_FULL_PROJECTION_V1',
        dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_object(
            'schema','investment.first-buy.cash-projection','version',1,'fields',fields),1));
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._plan_buy_fill_state_roots_v1(
    p_effect dayu_platform.execution_effect_bundles,p_cash_before dayu_platform.shadow_cash_accounts[],
    p_lots_before dayu_platform.shadow_position_lots[],p_reservation_before dayu_platform.shadow_reservations,
    p_lot_new dayu_platform.shadow_position_lots,p_notional numeric,p_released numeric,p_tx_count integer
) RETURNS TABLE(
    cash_after_markers dayu_platform.shadow_cash_accounts[],lots_after_markers dayu_platform.shadow_position_lots[],
    reservation_after_marker dayu_platform.shadow_reservations,cash_before_root char(64),cash_after_root char(64),
    lot_before_root char(64),lot_after_root char(64)
)
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp
AS $body$
DECLARE
    identity jsonb;
    scope jsonb;
    last_fx jsonb;
    cash_old dayu_platform.shadow_cash_accounts%ROWTYPE;
    cash_new dayu_platform.shadow_cash_accounts%ROWTYPE;
    old_records json;
    new_records json;
    invalid constant text:='SHADOW_BUY_FILL_STATE_INVALID';
BEGIN
    identity:=dayu_shadow_execution._buy_fill_effect_identity_v1(p_effect);
    scope:=dayu_shadow_execution._buy_fill_effect_scope_v1(identity);
    IF (p_effect.effect_kind='FILL' AND p_effect.effect_ordinal=0 AND p_effect.effect_bundle_version=1
        AND p_effect.effect_bundle_sha256 IS NULL AND pg_catalog.isfinite(p_effect.created_at)
        AND p_effect.experiment_version>0 AND p_effect.decision_batch_version>0
        AND p_effect.portfolio_version>0 AND p_effect.unit_version>0
        AND p_effect.experiment_config_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND p_effect.decision_batch_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND p_effect.portfolio_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND p_effect.unit_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND p_effect.arm_code='Q0' AND p_notional>0 AND p_notional<1e26::numeric
        AND p_notional=pg_catalog.trunc(p_notional) AND p_released>=0 AND p_released<1e26::numeric
        AND p_released=pg_catalog.trunc(p_released) AND p_tx_count=3+(p_released>0)::integer) IS NOT TRUE
       OR EXISTS (SELECT 1 FROM pg_catalog.jsonb_each(identity) x WHERE x.value='null'::jsonb)
       OR p_cash_before IS NULL OR pg_catalog.array_ndims(p_cash_before) IS DISTINCT FROM 1
       OR pg_catalog.array_lower(p_cash_before,1) IS DISTINCT FROM 1 OR p_lots_before IS NULL
       OR (pg_catalog.cardinality(p_lots_before)>0 AND (pg_catalog.array_ndims(p_lots_before) IS DISTINCT FROM 1
            OR pg_catalog.array_lower(p_lots_before,1) IS DISTINCT FROM 1))
       OR (SELECT pg_catalog.count(DISTINCT ROW(c.tenant_id,c.cash_account_id)) FROM pg_catalog.unnest(p_cash_before) c)
            IS DISTINCT FROM pg_catalog.cardinality(p_cash_before)::bigint
       OR (SELECT pg_catalog.count(DISTINCT ROW(l.tenant_id,l.lot_id)) FROM pg_catalog.unnest(p_lots_before) l)
            IS DISTINCT FROM pg_catalog.cardinality(p_lots_before)::bigint THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT c.* INTO STRICT cash_old FROM pg_catalog.unnest(p_cash_before) c
    WHERE c.cash_account_id=p_reservation_before.cash_account_id;
    IF (ROW(p_reservation_before.tenant_id,p_reservation_before.experiment_id,p_reservation_before.experiment_version,
            p_reservation_before.experiment_config_sha256,p_reservation_before.decision_batch_id,
            p_reservation_before.decision_batch_version,p_reservation_before.decision_batch_sha256,
            p_reservation_before.arm_id,p_reservation_before.arm_code,p_reservation_before.portfolio_id,
            p_reservation_before.portfolio_version,p_reservation_before.portfolio_sha256,p_reservation_before.unit_id,
            p_reservation_before.unit_version,p_reservation_before.unit_sha256,p_reservation_before.candidate_id,
            p_reservation_before.security_id,p_reservation_before.execution_window_id)
        = ROW(p_effect.tenant_id,p_effect.experiment_id,p_effect.experiment_version,p_effect.experiment_config_sha256,
              p_effect.decision_batch_id,p_effect.decision_batch_version,p_effect.decision_batch_sha256,p_effect.arm_id,
              p_effect.arm_code,p_effect.portfolio_id,p_effect.portfolio_version,p_effect.portfolio_sha256,p_effect.unit_id,
              p_effect.unit_version,p_effect.unit_sha256,p_effect.candidate_id,p_effect.security_id,p_effect.execution_window_id)
        AND p_reservation_before.resource_kind='CASH' AND p_reservation_before.reservation_purpose='BUY_CASH_CEILING'
        AND p_reservation_before.state='HELD' AND p_reservation_before.row_version=1
        AND p_reservation_before.filled_amount=0 AND p_reservation_before.released_amount=0
        AND p_reservation_before.initial_amount=p_reservation_before.remaining_amount
        AND p_reservation_before.remaining_amount=p_notional+p_released
        AND p_reservation_before.closed_at IS NULL AND p_reservation_before.created_at<=p_effect.created_at
        AND p_reservation_before.reservation_id IS NOT NULL
        AND p_reservation_before.reservation_creation_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND p_reservation_before.projection_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND ROW(p_reservation_before.created_effect_kind,p_reservation_before.created_effect_ordinal,
                p_reservation_before.created_effect_bundle_version)=ROW('ADMISSION',0,1::bigint)
        AND p_reservation_before.created_effect_bundle_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND ROW(p_reservation_before.created_decision_batch_id,p_reservation_before.created_decision_batch_version,
                p_reservation_before.created_decision_batch_sha256,p_reservation_before.created_unit_id,
                p_reservation_before.created_unit_version,p_reservation_before.created_unit_sha256,
                p_reservation_before.created_candidate_id,p_reservation_before.created_security_id,
                p_reservation_before.created_execution_window_id)
          = ROW(p_effect.decision_batch_id,p_effect.decision_batch_version,p_effect.decision_batch_sha256,
                p_effect.unit_id,p_effect.unit_version,p_effect.unit_sha256,p_effect.candidate_id,
                p_effect.security_id,p_effect.execution_window_id)
        AND ROW(p_reservation_before.last_decision_batch_id,p_reservation_before.last_decision_batch_version,
                p_reservation_before.last_decision_batch_sha256,p_reservation_before.last_unit_id,
                p_reservation_before.last_unit_version,p_reservation_before.last_unit_sha256,
                p_reservation_before.last_candidate_id,p_reservation_before.last_security_id,
                p_reservation_before.last_execution_window_id,p_reservation_before.last_effect_kind,
                p_reservation_before.last_effect_ordinal,p_reservation_before.last_effect_bundle_id,
                p_reservation_before.last_effect_bundle_version,p_reservation_before.last_effect_bundle_sha256)
          = ROW(p_effect.decision_batch_id,p_effect.decision_batch_version,p_effect.decision_batch_sha256,
                p_effect.unit_id,p_effect.unit_version,p_effect.unit_sha256,p_effect.candidate_id,p_effect.security_id,
                p_effect.execution_window_id,'ADMISSION',0,p_reservation_before.created_effect_bundle_id,
                1::bigint,p_reservation_before.created_effect_bundle_sha256)
        AND ROW(cash_old.last_decision_batch_id,cash_old.last_decision_batch_version,cash_old.last_decision_batch_sha256,
                cash_old.last_unit_id,cash_old.last_unit_version,cash_old.last_unit_sha256,cash_old.last_candidate_id,
                cash_old.last_security_id,cash_old.last_execution_window_id,cash_old.last_effect_kind,
                cash_old.last_effect_ordinal,cash_old.last_effect_bundle_id,cash_old.last_effect_bundle_version,
                cash_old.last_effect_bundle_sha256)
          = ROW(p_reservation_before.last_decision_batch_id,p_reservation_before.last_decision_batch_version,
                p_reservation_before.last_decision_batch_sha256,p_reservation_before.last_unit_id,
                p_reservation_before.last_unit_version,p_reservation_before.last_unit_sha256,
                p_reservation_before.last_candidate_id,p_reservation_before.last_security_id,
                p_reservation_before.last_execution_window_id,p_reservation_before.last_effect_kind,
                p_reservation_before.last_effect_ordinal,p_reservation_before.last_effect_bundle_id,
                p_reservation_before.last_effect_bundle_version,p_reservation_before.last_effect_bundle_sha256)
        AND p_reservation_before.cash_currency=cash_old.currency AND p_reservation_before.position_lot_id IS NULL
        AND p_reservation_before.position_security_id IS NULL AND p_reservation_before.position_lot_creation_sha256 IS NULL
        AND cash_old.balance_minor>=cash_old.reserved_minor AND cash_old.reserved_minor>=p_notional+p_released
        AND cash_old.row_version>=0 AND cash_old.row_version<9223372036854775807
        AND cash_old.ledger_cursor>=0 AND cash_old.ledger_cursor<9223372036854775807
        AND p_lot_new.lot_id IS NOT NULL AND p_lot_new.creation_origin='EXECUTION'
        AND p_lot_new.security_id=p_effect.security_id AND p_lot_new.currency=cash_old.currency
        AND pg_catalog.isfinite(p_lot_new.acquired_market_date) AND p_lot_new.row_version=1
        AND p_lot_new.creating_order_id IS NOT NULL AND p_lot_new.creating_order_version=1
        AND p_lot_new.creating_order_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND p_lot_new.creating_fill_id IS NOT NULL AND p_lot_new.creating_fill_ordinal=0
        AND p_lot_new.creating_fill_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND p_lot_new.quantity>0 AND p_lot_new.settled_quantity=0 AND p_lot_new.reserved_quantity=0
        AND p_lot_new.unit_cost_minor>0 AND p_lot_new.quantity*p_lot_new.unit_cost_minor=p_notional
        AND p_lot_new.lot_creation_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND p_lot_new.created_at=p_effect.created_at) IS NOT TRUE
       OR EXISTS (SELECT 1 FROM pg_catalog.unnest(p_lots_before) l WHERE l.lot_id=p_lot_new.lot_id) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT pg_catalog.jsonb_object_agg('last_'||CASE key WHEN 'execution_effect_bundle_id' THEN 'effect_bundle_id' ELSE key END,value)
        ||'{"last_effect_bundle_sha256":null,"projection_sha256":null}'::jsonb INTO last_fx
    FROM pg_catalog.jsonb_each(identity - ARRAY(SELECT pg_catalog.jsonb_object_keys(scope))) x;
    cash_new:=pg_catalog.jsonb_populate_record(cash_old,last_fx);
    cash_new.balance_minor:=cash_old.balance_minor-p_notional;
    cash_new.reserved_minor:=cash_old.reserved_minor-p_notional-p_released;
    cash_new.ledger_cursor:=cash_old.ledger_cursor+1;
    cash_new.row_version:=cash_old.row_version+1;
    reservation_after_marker:=pg_catalog.jsonb_populate_record(p_reservation_before,last_fx);
    reservation_after_marker.filled_amount:=p_reservation_before.filled_amount+p_notional;
    reservation_after_marker.released_amount:=p_reservation_before.released_amount+p_released;
    reservation_after_marker.remaining_amount:=0;
    -- D §8.3: a terminal reservation with released surplus is RELEASED.
    reservation_after_marker.state:=CASE WHEN p_released>0 THEN 'RELEASED' ELSE 'CONSUMED' END;
    reservation_after_marker.row_version:=p_reservation_before.row_version+1;
    reservation_after_marker.closed_at:=p_effect.created_at;

    SELECT pg_catalog.array_agg(CASE WHEN c.cash_account_id=cash_old.cash_account_id THEN cash_new ELSE c END
                                ORDER BY c.tenant_id,c.cash_account_id),
           pg_catalog.json_agg(dayu_shadow_execution._buy_fill_state_record_v1(
                dayu_shadow_execution._admission_pre_e_native_v5(c),identity,
                pg_catalog.jsonb_build_object('tenant_id',c.tenant_id,'cash_account_id',c.cash_account_id),
                'Q016',c.row_version,false,false) ORDER BY c.tenant_id,c.cash_account_id)
    INTO cash_after_markers,old_records FROM pg_catalog.unnest(p_cash_before) c;
    SELECT pg_catalog.json_agg(dayu_shadow_execution._buy_fill_state_record_v1(
            dayu_shadow_execution._admission_pre_e_native_v5(c),identity,
            pg_catalog.jsonb_build_object('tenant_id',c.tenant_id,'cash_account_id',c.cash_account_id),
            'Q016',c.row_version,false,c.cash_account_id=cash_old.cash_account_id) ORDER BY c.tenant_id,c.cash_account_id)
    INTO new_records FROM pg_catalog.unnest(cash_after_markers) c;
    cash_before_root:=dayu_shadow_execution._buy_fill_state_root_v1('CASH',scope,old_records);
    cash_after_root:=dayu_shadow_execution._buy_fill_state_root_v1('CASH',scope,new_records);

    SELECT COALESCE(pg_catalog.json_agg(dayu_shadow_execution._buy_fill_state_record_v1(
            dayu_platform._economic_q017_full_json_v1_internal(l)::json,identity,
            pg_catalog.jsonb_build_object('tenant_id',l.tenant_id,'lot_id',l.lot_id),
            'Q017',l.row_version,false,false) ORDER BY l.tenant_id,l.lot_id),'[]'::json)
    INTO old_records FROM pg_catalog.unnest(p_lots_before) l;
    SELECT pg_catalog.array_agg(l ORDER BY l.tenant_id,l.lot_id),
           pg_catalog.json_agg(dayu_shadow_execution._buy_fill_state_record_v1(
                dayu_platform._economic_q017_full_json_v1_internal(l)::json,identity,
                pg_catalog.jsonb_build_object('tenant_id',l.tenant_id,'lot_id',l.lot_id),
                'Q017',l.row_version,l.lot_id=p_lot_new.lot_id,l.lot_id=p_lot_new.lot_id) ORDER BY l.tenant_id,l.lot_id)
    INTO lots_after_markers,new_records FROM pg_catalog.unnest(pg_catalog.array_append(p_lots_before,p_lot_new)) l;
    lot_before_root:=dayu_shadow_execution._buy_fill_state_root_v1('LOT',scope,old_records);
    lot_after_root:=dayu_shadow_execution._buy_fill_state_root_v1('LOT',scope,new_records);
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._buy_fill_effect_identity_v1(dayu_platform.execution_effect_bundles)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._buy_fill_effect_scope_v1(jsonb) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._buy_fill_state_record_v1(json,jsonb,jsonb,text,bigint,boolean,boolean)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._buy_fill_state_root_v1(text,jsonb,json) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._buy_fill_cash_projection_sha256_v1(dayu_platform.shadow_cash_accounts)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._plan_buy_fill_state_roots_v1(dayu_platform.execution_effect_bundles,
    dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_position_lots[],dayu_platform.shadow_reservations,
    dayu_platform.shadow_position_lots,numeric,numeric,integer) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION
    dayu_shadow_execution._buy_fill_effect_identity_v1(dayu_platform.execution_effect_bundles),
    dayu_shadow_execution._buy_fill_effect_scope_v1(jsonb),
    dayu_shadow_execution._buy_fill_state_record_v1(json,jsonb,jsonb,text,bigint,boolean,boolean),
    dayu_shadow_execution._buy_fill_state_root_v1(text,jsonb,json),
    dayu_shadow_execution._buy_fill_cash_projection_sha256_v1(dayu_platform.shadow_cash_accounts),
    dayu_shadow_execution._plan_buy_fill_state_roots_v1(dayu_platform.execution_effect_bundles,
        dayu_platform.shadow_cash_accounts[],dayu_platform.shadow_position_lots[],dayu_platform.shadow_reservations,
        dayu_platform.shadow_position_lots,numeric,numeric,integer)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
