-- 原生 SELL 准入的两个 Q73 资源分支。上层 owner 提供已经锁定并复核的 Q42/Q16/Q17。
CREATE FUNCTION dayu_shadow_execution._plan_sell_admission_members_v1(
    p_risk dayu_platform.risk_verdicts,p_window uuid,p_parent_key character,
    p_cash dayu_platform.shadow_cash_accounts,p_lot dayu_platform.shadow_position_lots,
    p_quantity numeric,p_fee numeric
) RETURNS TABLE (
    membership_ordinal integer,reservation_purpose text,resource_kind text,required_amount numeric,
    resource_identity_sha256 character,reservation_effect_key_sha256 character,reservation_id uuid,
    cash_account_id uuid,cash_currency character,position_lot_id uuid,position_security_id uuid,
    position_lot_creation_sha256 character
)
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog, pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    limit_m constant numeric := 1e38;
BEGIN
    IF (p_risk.verdict='ACCEPT' AND p_risk.risk_verdict_id IS NOT NULL
        AND p_risk.verdict_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'
        AND p_risk.experiment_version>0 AND p_risk.portfolio_version>0
        AND p_risk.experiment_config_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'
        AND p_risk.portfolio_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'
        AND p_risk.arm_code IN ('Q0','A1','A2')
        AND p_window IS NOT NULL AND p_parent_key COLLATE "C" ~ '^[0-9a-f]{64}$'
        AND p_quantity>0 AND p_quantity<limit_m AND p_quantity=trunc(p_quantity)
        AND p_fee>=0 AND p_fee<limit_m AND p_fee=trunc(p_fee)
        AND p_risk.lot_size>0 AND p_risk.lot_size<limit_m AND p_risk.lot_size=trunc(p_risk.lot_size)
        AND p_risk.current_quantity>=p_quantity AND p_risk.current_quantity<limit_m
        AND p_risk.current_quantity=trunc(p_risk.current_quantity)
        AND p_risk.accepted_target_quantity=p_risk.current_quantity-p_quantity
        AND p_risk.accepted_delta_quantity=-p_quantity
        AND (p_cash.tenant_id,p_cash.experiment_id,p_cash.experiment_version,p_cash.experiment_config_sha256,
             p_cash.arm_id,p_cash.arm_code,p_cash.portfolio_id,p_cash.portfolio_version,p_cash.portfolio_sha256)
            =(p_risk.tenant_id,p_risk.experiment_id,p_risk.experiment_version,p_risk.experiment_config_sha256,
              p_risk.arm_id,p_risk.arm_code,p_risk.portfolio_id,p_risk.portfolio_version,p_risk.portfolio_sha256)
        AND (p_lot.tenant_id,p_lot.experiment_id,p_lot.experiment_version,p_lot.experiment_config_sha256,
             p_lot.arm_id,p_lot.arm_code,p_lot.portfolio_id,p_lot.portfolio_version,p_lot.portfolio_sha256,p_lot.security_id)
            =(p_risk.tenant_id,p_risk.experiment_id,p_risk.experiment_version,p_risk.experiment_config_sha256,
              p_risk.arm_id,p_risk.arm_code,p_risk.portfolio_id,p_risk.portfolio_version,p_risk.portfolio_sha256,p_risk.security_id)
        AND p_lot.lot_id IS NOT NULL AND p_cash.cash_account_id IS NOT NULL
        AND p_lot.lot_creation_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'
        AND p_lot.currency=p_cash.currency AND p_cash.currency COLLATE "C" ~ '^[A-Z]{3}$'
        AND p_lot.quantity>=p_quantity AND p_lot.quantity<limit_m
        AND p_lot.quantity=trunc(p_lot.quantity)
        AND p_lot.settled_quantity BETWEEN 0 AND least(p_lot.quantity,p_risk.current_quantity)
        AND p_lot.settled_quantity=trunc(p_lot.settled_quantity)
        AND p_lot.reserved_quantity BETWEEN 0 AND p_lot.settled_quantity
        AND p_lot.reserved_quantity=trunc(p_lot.reserved_quantity)
        AND p_lot.settled_quantity-p_lot.reserved_quantity>=p_quantity
        AND p_cash.balance_minor>=0 AND p_cash.balance_minor<limit_m
        AND p_cash.balance_minor=trunc(p_cash.balance_minor)
        AND p_cash.reserved_minor BETWEEN 0 AND p_cash.balance_minor
        AND p_cash.reserved_minor=trunc(p_cash.reserved_minor)
        AND p_cash.balance_minor-p_cash.reserved_minor>=p_fee) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_SELL_ADMISSION_MEMBERS_INVALID';
    END IF;
    IF mod(p_quantity,p_risk.lot_size)<>0 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_SELL_ADMISSION_MEMBERS_INVALID';
    END IF;

    FOR ordinal IN 0..1 LOOP
        membership_ordinal:=ordinal;
        reservation_effect_key_sha256:=NULL;
        reservation_id:=NULL;
        IF ordinal=0 THEN
            reservation_purpose:='SELL_QUANTITY';
            resource_kind:='QUANTITY';
            required_amount:=p_quantity;
            cash_account_id:=NULL;
            cash_currency:=NULL;
            position_lot_id:=p_lot.lot_id;
            position_security_id:=p_lot.security_id;
            position_lot_creation_sha256:=p_lot.lot_creation_sha256;
            resource_identity_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_ADMISSION_RESOURCE_IDENTITY_V1',
                dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
                    dayu_shadow_execution._admission_pre_e_entry_v5('tenant_id','uuid',dayu_platform.knowledge_text_json_v1(p_lot.tenant_id::text)),
                    dayu_shadow_execution._admission_pre_e_entry_v5('experiment_id','uuid',dayu_platform.knowledge_text_json_v1(p_lot.experiment_id::text)),
                    dayu_shadow_execution._admission_pre_e_entry_v5('experiment_version','bigint',dayu_platform.knowledge_int8_json_v1(p_lot.experiment_version)),
                    dayu_shadow_execution._admission_pre_e_entry_v5('experiment_config_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_lot.experiment_config_sha256)),
                    dayu_shadow_execution._admission_pre_e_entry_v5('arm_id','uuid',dayu_platform.knowledge_text_json_v1(p_lot.arm_id::text)),
                    dayu_shadow_execution._admission_pre_e_entry_v5('arm_code','varchar(2)',dayu_platform.knowledge_text_json_v1(p_lot.arm_code::text)),
                    dayu_shadow_execution._admission_pre_e_entry_v5('portfolio_id','uuid',dayu_platform.knowledge_text_json_v1(p_lot.portfolio_id::text)),
                    dayu_shadow_execution._admission_pre_e_entry_v5('portfolio_version','bigint',dayu_platform.knowledge_int8_json_v1(p_lot.portfolio_version)),
                    dayu_shadow_execution._admission_pre_e_entry_v5('portfolio_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(p_lot.portfolio_sha256)),
                    dayu_shadow_execution._admission_pre_e_entry_v5('resource_kind','varchar(8)',dayu_platform.knowledge_text_json_v1(resource_kind)),
                    dayu_shadow_execution._admission_pre_e_entry_v5('cash_account_id','uuid','null'),
                    dayu_shadow_execution._admission_pre_e_entry_v5('cash_currency','char(3)','null'),
                    dayu_shadow_execution._admission_pre_e_entry_v5('position_lot_id','uuid',dayu_platform.knowledge_text_json_v1(position_lot_id::text)),
                    dayu_shadow_execution._admission_pre_e_entry_v5('position_security_id','uuid',dayu_platform.knowledge_text_json_v1(position_security_id::text)),
                    dayu_shadow_execution._admission_pre_e_entry_v5('position_lot_creation_sha256','char(64)',dayu_platform.knowledge_bpchar_json_v1(position_lot_creation_sha256))),1));
        ELSE
            reservation_purpose:='SELL_FEE_CASH_CEILING';
            resource_kind:='CASH';
            required_amount:=p_fee;
            cash_account_id:=NULL;
            cash_currency:=NULL;
            position_lot_id:=NULL;
            position_security_id:=NULL;
            position_lot_creation_sha256:=NULL;
            resource_identity_sha256:=NULL;
            IF p_fee>0 THEN
                cash_account_id:=p_cash.cash_account_id;
                cash_currency:=p_cash.currency;
                resource_identity_sha256:=dayu_shadow_execution._buy_admission_cash_resource_hash_v1(p_cash);
            END IF;
        END IF;
        IF required_amount>0 THEN
            reservation_effect_key_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_STAGED_SELL_RESERVATION_KEY_V1',
                dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
                    p_risk.tenant_id,p_window,p_parent_key,membership_ordinal,reservation_purpose),1));
            reservation_id:=dayu_platform._economic_uuid_v1_internal(
                dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
                    'DAYU_STAGED_SELL_RESERVATION_ID_V1',reservation_effect_key_sha256),1));
        END IF;
        RETURN NEXT;
    END LOOP;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._plan_sell_admission_members_v1(dayu_platform.risk_verdicts,uuid,character,
    dayu_platform.shadow_cash_accounts,dayu_platform.shadow_position_lots,numeric,numeric)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._plan_sell_admission_members_v1(dayu_platform.risk_verdicts,uuid,character,
    dayu_platform.shadow_cash_accounts,dayu_platform.shadow_position_lots,numeric,numeric)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
