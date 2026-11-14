-- 候选首笔 BUY Q18 哈希。复用原 65 列投影编码并保留其字节。
-- 只计算调用者已准备的 native 行。实际 Q66/Q18 关联和写入仍由原事务验证。
CREATE FUNCTION dayu_shadow_execution._seal_buy_admission_reservation_v1(
    p_row dayu_platform.shadow_reservations
)
RETURNS TABLE (reservation dayu_platform.shadow_reservations,projection_preimage bytea)
LANGUAGE plpgsql IMMUTABLE SECURITY DEFINER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp
SET row_security=on
SET TimeZone='UTC'
AS $body$
DECLARE
    creation_preimage bytea;
BEGIN
    IF (
        p_row.reservation_creation_sha256 IS NULL AND p_row.projection_sha256 IS NULL
        AND p_row.tenant_id IS NOT NULL AND p_row.experiment_id IS NOT NULL AND p_row.experiment_version>0
        AND p_row.experiment_config_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND p_row.decision_batch_id IS NOT NULL AND p_row.decision_batch_version>0
        AND p_row.decision_batch_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND p_row.arm_id IS NOT NULL AND p_row.arm_code IS NOT NULL
        AND p_row.portfolio_id IS NOT NULL AND p_row.portfolio_version>0
        AND p_row.portfolio_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND p_row.unit_id IS NOT NULL AND p_row.unit_version>0
        AND p_row.unit_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND p_row.candidate_id IS NOT NULL AND p_row.security_id IS NOT NULL AND p_row.execution_window_id IS NOT NULL
        AND p_row.reservation_id IS NOT NULL AND p_row.effect_key_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND p_row.resource_kind='CASH' AND p_row.reservation_purpose='BUY_CASH_CEILING'
        AND p_row.cash_account_id IS NOT NULL AND p_row.cash_currency COLLATE pg_catalog."C" ~ '^[A-Z]{3}$'
        AND p_row.position_lot_id IS NULL AND p_row.position_security_id IS NULL AND p_row.position_lot_creation_sha256 IS NULL
        AND p_row.resource_identity_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND p_row.initial_amount>0 AND p_row.initial_amount<100000000000000000000000000000000000000::numeric
        AND p_row.initial_amount=pg_catalog.trunc(p_row.initial_amount)
        AND p_row.filled_amount=0 AND p_row.released_amount=0 AND p_row.remaining_amount=p_row.initial_amount
        AND p_row.state='HELD' AND p_row.row_version=1 AND pg_catalog.isfinite(p_row.created_at) AND p_row.closed_at IS NULL
        AND ROW(p_row.created_decision_batch_id,p_row.created_decision_batch_version,p_row.created_decision_batch_sha256,
                p_row.created_unit_id,p_row.created_unit_version,p_row.created_unit_sha256,p_row.created_candidate_id,
                p_row.created_security_id,p_row.created_execution_window_id)
          = ROW(p_row.decision_batch_id,p_row.decision_batch_version,p_row.decision_batch_sha256,
                p_row.unit_id,p_row.unit_version,p_row.unit_sha256,p_row.candidate_id,p_row.security_id,p_row.execution_window_id)
        AND p_row.created_effect_kind='ADMISSION' AND p_row.created_effect_ordinal=0
        AND p_row.created_effect_bundle_id IS NOT NULL AND p_row.created_effect_bundle_version=1
        AND p_row.created_effect_bundle_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND ROW(p_row.last_decision_batch_id,p_row.last_decision_batch_version,p_row.last_decision_batch_sha256,
                p_row.last_unit_id,p_row.last_unit_version,p_row.last_unit_sha256,p_row.last_candidate_id,
                p_row.last_security_id,p_row.last_execution_window_id,p_row.last_effect_kind,p_row.last_effect_ordinal,
                p_row.last_effect_bundle_id,p_row.last_effect_bundle_version,p_row.last_effect_bundle_sha256)
          = ROW(p_row.created_decision_batch_id,p_row.created_decision_batch_version,p_row.created_decision_batch_sha256,
                p_row.created_unit_id,p_row.created_unit_version,p_row.created_unit_sha256,p_row.created_candidate_id,
                p_row.created_security_id,p_row.created_execution_window_id,p_row.created_effect_kind,p_row.created_effect_ordinal,
                p_row.created_effect_bundle_id,p_row.created_effect_bundle_version,p_row.created_effect_bundle_sha256)
    ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SHADOW_BUY_ADMISSION_RESERVATION_INVALID';
    END IF;

    -- v5 创建前像的 44 个字段按原 native 列顺序排列。
    creation_preimage:=dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_array(
        pg_catalog.json_build_object('name','tenant_id','sql_type','uuid',
            'value',dayu_platform.knowledge_text_json_v1(p_row.tenant_id::text)::json),
        pg_catalog.json_build_object('name','experiment_id','sql_type','uuid',
            'value',dayu_platform.knowledge_text_json_v1(p_row.experiment_id::text)::json),
        pg_catalog.json_build_object('name','experiment_version','sql_type','bigint',
            'value',dayu_platform.knowledge_int8_json_v1(p_row.experiment_version)::json),
        pg_catalog.json_build_object('name','experiment_config_sha256','sql_type','char(64)',
            'value',dayu_platform.knowledge_bpchar_json_v1(p_row.experiment_config_sha256)::json),
        pg_catalog.json_build_object('name','decision_batch_id','sql_type','uuid',
            'value',dayu_platform.knowledge_text_json_v1(p_row.decision_batch_id::text)::json),
        pg_catalog.json_build_object('name','decision_batch_version','sql_type','bigint',
            'value',dayu_platform.knowledge_int8_json_v1(p_row.decision_batch_version)::json),
        pg_catalog.json_build_object('name','decision_batch_sha256','sql_type','char(64)',
            'value',dayu_platform.knowledge_bpchar_json_v1(p_row.decision_batch_sha256)::json),
        pg_catalog.json_build_object('name','arm_id','sql_type','uuid',
            'value',dayu_platform.knowledge_text_json_v1(p_row.arm_id::text)::json),
        pg_catalog.json_build_object('name','arm_code','sql_type','varchar(2)',
            'value',dayu_platform.knowledge_text_json_v1(p_row.arm_code)::json),
        pg_catalog.json_build_object('name','portfolio_id','sql_type','uuid',
            'value',dayu_platform.knowledge_text_json_v1(p_row.portfolio_id::text)::json),
        pg_catalog.json_build_object('name','portfolio_version','sql_type','bigint',
            'value',dayu_platform.knowledge_int8_json_v1(p_row.portfolio_version)::json),
        pg_catalog.json_build_object('name','portfolio_sha256','sql_type','char(64)',
            'value',dayu_platform.knowledge_bpchar_json_v1(p_row.portfolio_sha256)::json),
        pg_catalog.json_build_object('name','unit_id','sql_type','uuid',
            'value',dayu_platform.knowledge_text_json_v1(p_row.unit_id::text)::json),
        pg_catalog.json_build_object('name','unit_version','sql_type','bigint',
            'value',dayu_platform.knowledge_int8_json_v1(p_row.unit_version)::json),
        pg_catalog.json_build_object('name','unit_sha256','sql_type','char(64)',
            'value',dayu_platform.knowledge_bpchar_json_v1(p_row.unit_sha256)::json),
        pg_catalog.json_build_object('name','candidate_id','sql_type','uuid',
            'value',dayu_platform.knowledge_text_json_v1(p_row.candidate_id::text)::json),
        pg_catalog.json_build_object('name','security_id','sql_type','uuid',
            'value',dayu_platform.knowledge_text_json_v1(p_row.security_id::text)::json),
        pg_catalog.json_build_object('name','execution_window_id','sql_type','uuid',
            'value',dayu_platform.knowledge_text_json_v1(p_row.execution_window_id::text)::json),
        pg_catalog.json_build_object('name','reservation_id','sql_type','uuid',
            'value',dayu_platform.knowledge_text_json_v1(p_row.reservation_id::text)::json),
        pg_catalog.json_build_object('name','effect_key_sha256','sql_type','char(64)',
            'value',dayu_platform.knowledge_bpchar_json_v1(p_row.effect_key_sha256)::json),
        pg_catalog.json_build_object('name','resource_kind','sql_type','varchar(8)',
            'value',dayu_platform.knowledge_text_json_v1(p_row.resource_kind)::json),
        pg_catalog.json_build_object('name','reservation_purpose','sql_type','varchar(32)',
            'value',dayu_platform.knowledge_text_json_v1(p_row.reservation_purpose)::json),
        pg_catalog.json_build_object('name','cash_account_id','sql_type','uuid',
            'value',dayu_platform.knowledge_text_json_v1(p_row.cash_account_id::text)::json),
        pg_catalog.json_build_object('name','cash_currency','sql_type','char(3)',
            'value',dayu_platform.knowledge_bpchar_json_v1(p_row.cash_currency)::json),
        pg_catalog.json_build_object('name','position_lot_id','sql_type','uuid',
            'value',dayu_platform.knowledge_text_json_v1(p_row.position_lot_id::text)::json),
        pg_catalog.json_build_object('name','position_security_id','sql_type','uuid',
            'value',dayu_platform.knowledge_text_json_v1(p_row.position_security_id::text)::json),
        pg_catalog.json_build_object('name','position_lot_creation_sha256','sql_type','char(64)',
            'value',dayu_platform.knowledge_bpchar_json_v1(p_row.position_lot_creation_sha256)::json),
        pg_catalog.json_build_object('name','resource_identity_sha256','sql_type','char(64)',
            'value',dayu_platform.knowledge_bpchar_json_v1(p_row.resource_identity_sha256)::json),
        pg_catalog.json_build_object('name','initial_amount','sql_type','numeric(38,0)',
            'value',dayu_platform.knowledge_numeric_json_v1(p_row.initial_amount)::json),
        pg_catalog.json_build_object('name','created_decision_batch_id','sql_type','uuid',
            'value',dayu_platform.knowledge_text_json_v1(p_row.created_decision_batch_id::text)::json),
        pg_catalog.json_build_object('name','created_decision_batch_version','sql_type','bigint',
            'value',dayu_platform.knowledge_int8_json_v1(p_row.created_decision_batch_version)::json),
        pg_catalog.json_build_object('name','created_decision_batch_sha256','sql_type','char(64)',
            'value',dayu_platform.knowledge_bpchar_json_v1(p_row.created_decision_batch_sha256)::json),
        pg_catalog.json_build_object('name','created_unit_id','sql_type','uuid',
            'value',dayu_platform.knowledge_text_json_v1(p_row.created_unit_id::text)::json),
        pg_catalog.json_build_object('name','created_unit_version','sql_type','bigint',
            'value',dayu_platform.knowledge_int8_json_v1(p_row.created_unit_version)::json),
        pg_catalog.json_build_object('name','created_unit_sha256','sql_type','char(64)',
            'value',dayu_platform.knowledge_bpchar_json_v1(p_row.created_unit_sha256)::json),
        pg_catalog.json_build_object('name','created_candidate_id','sql_type','uuid',
            'value',dayu_platform.knowledge_text_json_v1(p_row.created_candidate_id::text)::json),
        pg_catalog.json_build_object('name','created_security_id','sql_type','uuid',
            'value',dayu_platform.knowledge_text_json_v1(p_row.created_security_id::text)::json),
        pg_catalog.json_build_object('name','created_execution_window_id','sql_type','uuid',
            'value',dayu_platform.knowledge_text_json_v1(p_row.created_execution_window_id::text)::json),
        pg_catalog.json_build_object('name','created_effect_kind','sql_type','varchar(24)',
            'value',dayu_platform.knowledge_text_json_v1(p_row.created_effect_kind)::json),
        pg_catalog.json_build_object('name','created_effect_ordinal','sql_type','integer',
            'value',dayu_platform.knowledge_int4_json_v1(p_row.created_effect_ordinal)::json),
        pg_catalog.json_build_object('name','created_effect_bundle_id','sql_type','uuid',
            'value',dayu_platform.knowledge_text_json_v1(p_row.created_effect_bundle_id::text)::json),
        pg_catalog.json_build_object('name','created_effect_bundle_version','sql_type','bigint',
            'value',dayu_platform.knowledge_int8_json_v1(p_row.created_effect_bundle_version)::json),
        pg_catalog.json_build_object('name','created_effect_bundle_sha256','sql_type','char(64)',
            'value',dayu_platform.knowledge_bpchar_json_v1(p_row.created_effect_bundle_sha256)::json),
        pg_catalog.json_build_object('name','created_at','sql_type','timestamptz',
            'value',dayu_platform.knowledge_timestamp_json_v1(p_row.created_at)::json)
    ),1);
    reservation:=p_row;
    reservation.reservation_creation_sha256:=dayu_platform._economic_hash_v1_internal(
        'DAYU_ADMISSION_RESERVATION_CREATION_V1',creation_preimage);
    projection_preimage:=pg_catalog.convert_to(
        dayu_platform._economic_q018_hash_json_v1_internal(reservation),'UTF8');
    -- 初始 ADMISSION 行的候选域。原 Q18 函数仅定义前像，旧行及 FILL 投影域另有版本。
    reservation.projection_sha256:=dayu_platform._economic_hash_v1_internal(
        'DAYU_ADMISSION_RESERVATION_FULL_PROJECTION_V1',projection_preimage);
    RETURN NEXT;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._seal_buy_admission_reservation_v1(dayu_platform.shadow_reservations)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._seal_buy_admission_reservation_v1(dayu_platform.shadow_reservations)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
