-- FILL config v1 的持久字节和父键校验。安装在已有 Q02 读取权限之后。
-- 发行者权限和原来源的语义校验由受保护的发布与请求绑定路径执行。
CREATE FUNCTION dayu_shadow_execution._read_sealed_shadow_fill_config_v1(
    p_tenant uuid,p_artifact uuid,p_version bigint,p_content_sha char(64)
)
RETURNS TABLE(config_bytes bytea,config_sha256 char(64),issuer_profile_sha256 char(64),source_roster json)
LANGUAGE plpgsql STABLE SECURITY DEFINER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    stored record;
    doc jsonb;
    issuer_receipt jsonb;
    producer jsonb;
    selection jsonb;
    execution_window jsonb;
    settlement jsonb;
    issuer_profile jsonb;
    expected_sources json[];
    source json;
    source_count bigint;
    invalid constant text:='SHADOW_FILL_CONFIG_SOURCE_INVALID';
    config_schema constant text:='investment.shadow-fill-simulation-config';
    receipt_schema constant text:='investment.shadow-fill-simulation-config-receipt';
BEGIN
    IF p_tenant IS NULL OR p_tenant='00000000-0000-0000-0000-000000000000'::uuid
       OR p_tenant IS DISTINCT FROM NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid
       OR pg_catalog.pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    SELECT a.inline_bytes,a.producer_receipt_bytes,a.producer_receipt_sha256
    INTO STRICT stored FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256)
        = (p_tenant,p_artifact,p_version,p_content_sha)
      AND a.schema_name=config_schema AND a.schema_version=1 AND a.state='SEALED'
      AND a.content_mode='INLINE' AND a.media_type='application/json'
      AND a.producer_receipt_schema_name=receipt_schema AND a.producer_receipt_schema_version=1;
    IF pg_catalog.encode(pg_catalog.sha256(stored.inline_bytes),'hex') IS DISTINCT FROM p_content_sha::text
       OR pg_catalog.encode(pg_catalog.sha256(stored.producer_receipt_bytes),'hex')
           IS DISTINCT FROM stored.producer_receipt_sha256::text THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;
    config_bytes:=stored.inline_bytes;
    config_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_FILL_PRODUCER_CONFIG_V1',config_bytes);
    doc:=dayu_platform.parse_pg_retained_canonical_document_v1(config_bytes)::jsonb;
    issuer_receipt:=dayu_platform.parse_pg_retained_canonical_document_v1(stored.producer_receipt_bytes)::jsonb;
    producer:=doc->'producer';
    selection:=doc->'selection';
    execution_window:=doc->'window';
    settlement:=doc->'settlement';
    issuer_profile:=issuer_receipt->'profile';
    IF (
        (doc - ARRAY['schema','tenant_id','config_version','producer','selection','window','calendar',
                     'source_set','settlement'])='{}'::jsonb
        AND doc->'schema'=pg_catalog.jsonb_build_object('schema_name',config_schema,'schema_version',1)
        AND doc->'tenant_id'=pg_catalog.to_jsonb(p_tenant)
        AND (producer - ARRAY['rule_version','body_sha256','cost_component_sha256','cost_rule',
                              'simulation_method'])='{}'::jsonb
        AND producer->'cost_rule'='"TRADE_PRICE_FEE_EXPENSE_V1"'::jsonb
        AND producer->'simulation_method'='"REFERENCE_PRICE_SHADOW_V1"'::jsonb
        AND producer->'cost_component_sha256'=
            '"c375d09cc9e731b92c626c8772b370deba773cbabecaacc93e156771aab99902"'::jsonb
        AND (selection - ARRAY['max_quote_age_us','max_fill_quantity_per_event','no_quote_behavior',
                               'tradability_required','market_price_source','tradability_source',
                               'quote_purpose','calendar_session_id_scheme'])='{}'::jsonb
        AND selection->'no_quote_behavior'='"NO_FILL"'::jsonb AND selection->'tradability_required'='true'::jsonb
        AND selection->'quote_purpose' IN ('"MARK"'::jsonb,'"OFFICIAL_UNADJUSTED_CLOSE"'::jsonb)
        AND selection->'calendar_session_id_scheme'='"ISO_MARKET_DATE_V1"'::jsonb
        AND (execution_window - ARRAY['execution_window_id','window_start','window_end','knowledge_cutoff'])='{}'::jsonb
        AND (settlement - 'deadline_after_open_us')='{}'::jsonb
        AND (issuer_receipt - ARRAY['schema','tenant_id','profile','artifact','producer_body_sha256',
                                    'config_hash'])='{}'::jsonb
        AND issuer_receipt->'schema'=pg_catalog.jsonb_build_object('schema_name',receipt_schema,'schema_version',1)
        AND issuer_receipt->'tenant_id'=pg_catalog.to_jsonb(p_tenant)
        AND issuer_receipt->'artifact'=pg_catalog.jsonb_build_object(
            'tenant_id',p_tenant,'artifact_id',p_artifact,'artifact_version',p_version,
            'artifact_content_sha256',p_content_sha::text,'schema_name',config_schema,'schema_version',1,'state','SEALED')
        AND issuer_receipt->'producer_body_sha256'=producer->'body_sha256'
        AND issuer_receipt->'config_hash'=pg_catalog.to_jsonb(config_sha256::text)
        AND (issuer_profile - ARRAY['profile_name','profile_version','profile_binding_sha256',
                                    'producer_configuration_sha256'])='{}'::jsonb
        AND issuer_profile->'profile_name'='"SHADOW_FILL_CONFIG_V1"'::jsonb AND issuer_profile->'profile_version'='1'::jsonb
        AND issuer_profile->'producer_configuration_sha256'=pg_catalog.to_jsonb(config_sha256::text)
    ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._rr_t_i64positive_e9bd5965((doc->'config_version')::json);
    PERFORM dayu_platform._rr_t_i64positive_e9bd5965((producer->'rule_version')::json);
    PERFORM dayu_platform._rr_t_h_44bd7ae6((producer->'body_sha256')::json);
    PERFORM dayu_platform._rr_t_h_44bd7ae6((issuer_profile->'profile_binding_sha256')::json);
    PERFORM dayu_platform._rr_t_i64nonnegative_aea0c137((selection->'max_quote_age_us')::json);
    PERFORM dayu_platform._rr_t_i38positive_0a455c49((selection->'max_fill_quantity_per_event')::json);
    PERFORM dayu_platform._rr_t_i64positive_e9bd5965((settlement->'deadline_after_open_us')::json);
    PERFORM dayu_platform._rr_t_uuid_2a898bc9((execution_window->'execution_window_id')::json);
    PERFORM dayu_platform._rr_t_timestampv1_4a121f84((execution_window->'window_start')::json);
    PERFORM dayu_platform._rr_t_timestampv1_4a121f84((execution_window->'window_end')::json);
    PERFORM dayu_platform._rr_t_timestampv1_4a121f84((execution_window->'knowledge_cutoff')::json);
    IF (execution_window->>'window_start')::timestamptz>=(execution_window->>'window_end')::timestamptz
       OR (execution_window->>'execution_window_id')::uuid='00000000-0000-0000-0000-000000000000'::uuid THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;

    expected_sources:=ARRAY[
        dayu_platform.binding_pg_retained_source_v1((selection->'market_price_source')::json,'MARKET_PRICE',0),
        dayu_platform.binding_pg_retained_source_v1((selection->'tradability_source')::json,'TRADABILITY',1),
        dayu_platform.binding_pg_retained_source_v1((doc->'calendar')::json,'CALENDAR',2)];
    source_roster:=doc->'source_set'->'sources';
    IF source_roster::jsonb IS DISTINCT FROM pg_catalog.to_jsonb(expected_sources)
       OR (doc->'source_set'->'declared_count') IS DISTINCT FROM '3'::jsonb THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform.check_pg_retained_whole_source_set_v1(
        (doc->'source_set')::json,p_tenant,(doc->'schema')::json,
        ARRAY[pg_catalog.json_build_object('kind','FIELD','name','source_set')]);
    FOREACH source IN ARRAY expected_sources LOOP
        IF (source->>'tenant_id' = p_tenant::text AND source->>'schema_version'='1'
            AND source->>'schema_name'=CASE source->>'role'
                WHEN 'MARKET_PRICE' THEN 'investment.market-price-input'
                WHEN 'TRADABILITY' THEN 'investment.shadow-tradability-input'
                WHEN 'CALENDAR' THEN 'investment.shadow-market-calendar' END) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
        END IF;
        SELECT count(*) INTO source_count FROM dayu_platform.quant_artifacts a
        WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256,a.schema_name,a.schema_version,
               a.state,a.producer_receipt_schema_name,a.producer_receipt_schema_version,a.producer_receipt_sha256)
            = (p_tenant,(source->>'artifact_id')::uuid,(source->>'artifact_version')::bigint,
               (source->>'artifact_content_sha256')::char(64),source->>'schema_name',(source->>'schema_version')::integer,
               source->>'state',source->>'producer_receipt_schema_name',(source->>'producer_receipt_schema_version')::integer,
               (source->>'producer_receipt_sha256')::char(64))
          AND pg_catalog.encode(pg_catalog.sha256(a.producer_receipt_bytes),'hex')=a.producer_receipt_sha256::text
          AND (source->>'role'<>'CALENDAR' OR (
              a.content_mode='INLINE' AND a.media_type='application/json'
              AND pg_catalog.encode(pg_catalog.sha256(a.inline_bytes),'hex')=a.artifact_content_sha256::text));
        IF source_count<>1 THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid; END IF;
    END LOOP;
    issuer_profile_sha256:=(issuer_profile->>'profile_binding_sha256')::char(64);
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR check_violation OR invalid_parameter_value
            OR invalid_text_representation OR character_not_in_repertoire OR untranslatable_character THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._read_sealed_shadow_fill_config_v1(uuid,uuid,bigint,char(64))
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._read_sealed_shadow_fill_config_v1(uuid,uuid,bigint,char(64))
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
