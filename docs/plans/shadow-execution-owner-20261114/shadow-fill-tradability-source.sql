-- 原 Q02 持久 INLINE 字节读取和候选 TRADABILITY v1 的实际来源核对。
-- 安装在原 Q02 读取权限之后。选择器另需受保护的来源审批入口。
CREATE FUNCTION dayu_shadow_execution._read_shadow_fill_inline_artifact_v1(p_tenant uuid,p_source json)
RETURNS bytea
LANGUAGE plpgsql STABLE SECURITY DEFINER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    stored record;
    content_sha char(64);
    invalid constant text:='SHADOW_FILL_INLINE_ARTIFACT_INVALID';
BEGIN
    IF p_tenant IS NULL OR p_tenant='00000000-0000-0000-0000-000000000000'::uuid
       OR p_tenant IS DISTINCT FROM NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid
       OR pg_catalog.pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    PERFORM dayu_platform._rr_t_sealedartifactidentityv1_f2d51428(p_source);
    IF (p_source->>'tenant_id' = p_tenant::text AND p_source->>'schema_version'='1'
        AND p_source->>'schema_name' IN ('investment.artifact-resource-bytes',
            'investment.shadow-tradability-raw-record','investment.shadow-tradability-input',
            'investment.shadow-market-calendar')) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;

    SELECT a.inline_bytes,a.media_type,a.producer_receipt_bytes INTO STRICT stored
    FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256,a.schema_name,a.schema_version,a.state,
           a.producer_receipt_schema_name,a.producer_receipt_schema_version,a.producer_receipt_sha256)
        = (p_tenant,(p_source->>'artifact_id')::uuid,(p_source->>'artifact_version')::bigint,
           (p_source->>'artifact_content_sha256')::char(64),p_source->>'schema_name',1,'SEALED',
           p_source->>'producer_receipt_schema_name',(p_source->>'producer_receipt_schema_version')::integer,
           (p_source->>'producer_receipt_sha256')::char(64))
      AND a.content_mode='INLINE';
    IF (pg_catalog.octet_length(stored.inline_bytes) BETWEEN 1 AND 268435456
        AND pg_catalog.octet_length(stored.producer_receipt_bytes) BETWEEN 1 AND 402653184
        AND pg_catalog.encode(pg_catalog.sha256(stored.producer_receipt_bytes),'hex')
            =p_source->>'producer_receipt_sha256') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;

    CASE p_source->>'schema_name'
    WHEN 'investment.artifact-resource-bytes' THEN
        IF stored.media_type<>'application/octet-stream' THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
        END IF;
        content_sha:=dayu_platform._economic_hash_v1_internal('DAYU_ARTIFACT_RESOURCE_BYTES_CONTENT_V1',stored.inline_bytes);
        PERFORM dayu_platform.check_pg_retained_original_receipt_v1(pg_catalog.json_build_object(
            'source',p_source,'media_type',stored.media_type,'content_mode','INLINE',
            'producer_receipt_bytes_hex',pg_catalog.encode(stored.producer_receipt_bytes,'hex')));
    WHEN 'investment.shadow-tradability-raw-record' THEN
        IF stored.media_type NOT IN ('application/octet-stream','application/json') THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
        END IF;
        content_sha:=pg_catalog.encode(pg_catalog.sha256(stored.inline_bytes),'hex');
    ELSE
        IF stored.media_type<>'application/json' THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
        END IF;
        content_sha:=pg_catalog.encode(pg_catalog.sha256(stored.inline_bytes),'hex');
    END CASE;
    IF content_sha::text IS DISTINCT FROM p_source->>'artifact_content_sha256' THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;
    RETURN stored.inline_bytes;
EXCEPTION WHEN no_data_found OR too_many_rows OR check_violation OR invalid_text_representation
               OR invalid_parameter_value OR numeric_value_out_of_range THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._read_shadow_fill_source_slice_v1(p_tenant uuid,p_raw json)
RETURNS bytea
LANGUAGE plpgsql STABLE SECURITY DEFINER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    carrier bytea;
    raw_slice bytea;
    byte_offset bigint;
    byte_length bigint;
    carrier_length integer;
    invalid constant text:='SHADOW_FILL_SOURCE_SLICE_INVALID';
BEGIN
    PERFORM dayu_platform._rr_t_sourceslicerawrecordv1_56ebf0c1(p_raw);
    IF (p_raw->'source'->>'schema_name' IN ('investment.artifact-resource-bytes',
                                          'investment.shadow-tradability-raw-record')) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;
    byte_offset:=(p_raw->>'byte_offset')::bigint;
    byte_length:=(p_raw->>'byte_length')::bigint;
    carrier:=dayu_shadow_execution._read_shadow_fill_inline_artifact_v1(p_tenant,p_raw->'source');
    carrier_length:=pg_catalog.octet_length(carrier);
    -- 先减后加，切片边界验证后才转换为 PostgreSQL substring 的整数。
    IF byte_offset>=carrier_length OR byte_length<=0 OR byte_length>carrier_length-byte_offset THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;
    raw_slice:=pg_catalog.substr(carrier,byte_offset::integer+1,byte_length::integer);
    IF pg_catalog.encode(pg_catalog.sha256(raw_slice),'hex') IS DISTINCT FROM p_raw->>'raw_sha256' THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;
    RETURN raw_slice;
EXCEPTION WHEN check_violation OR invalid_text_representation OR invalid_parameter_value OR numeric_value_out_of_range THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._select_shadow_fill_tradability_v1(
    p_tenant uuid,p_source json,p_config_calendar json,p_security uuid,p_window uuid,
    p_window_start timestamptz,p_window_end timestamptz,p_cutoff timestamptz,p_config_sha char(64)
) RETURNS TABLE (
    record_ordinal bigint,tradable boolean,event_at timestamptz,published_at timestamptz,
    source_record json,raw_record_bytes bytea,source_roster json
)
LANGUAGE plpgsql STABLE SECURITY DEFINER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    doc json;
    item json;
    raw_doc json;
    knowledge json;
    raw_source json;
    raw_bytes bytea;
    raw_identity bytea;
    conflicting_keys boolean;
    roster json[]:=ARRAY[]::json[];
    source_ordinal bigint;
    item_event timestamptz;
    item_published timestamptz;
    semantic_ordinal bigint:=0;
    winner_identity bytea;
    raw_ordinal bigint;
    winner_raw_ordinal bigint;
    invalid constant text:='SHADOW_FILL_TRADABILITY_SOURCE_INVALID';
BEGIN
    IF (p_source->>'schema_name'='investment.shadow-tradability-input' AND p_source->>'schema_version'='1'
        AND p_security<>'00000000-0000-0000-0000-000000000000'::uuid
        AND p_window<>'00000000-0000-0000-0000-000000000000'::uuid
        AND pg_catalog.isfinite(p_window_start) AND pg_catalog.isfinite(p_window_end) AND pg_catalog.isfinite(p_cutoff)
        AND p_window_start<p_window_end AND p_config_sha COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;
    PERFORM dayu_shadow_execution._assert_shadow_fill_source_approval_v1(p_tenant,p_source,p_config_sha);
    doc:=dayu_platform.parse_pg_retained_canonical_document_v1(
        dayu_shadow_execution._read_shadow_fill_inline_artifact_v1(p_tenant,p_source));
    IF pg_catalog.json_typeof(doc) IS DISTINCT FROM 'object'
       OR (SELECT pg_catalog.count(*) FROM pg_catalog.json_each(doc))<>5
       OR EXISTS (SELECT 1 FROM pg_catalog.json_each(doc) WHERE key NOT IN ('schema','tenant_id','knowledge','records','sources'))
       OR (doc->'schema')::jsonb IS DISTINCT FROM pg_catalog.jsonb_build_object(
           'schema_name','investment.shadow-tradability-input','schema_version',1)
       OR doc->>'tenant_id' IS DISTINCT FROM p_tenant::text
       OR pg_catalog.json_typeof(doc->'records') IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;
    IF pg_catalog.json_array_length(doc->'records')>1048576 THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;
    knowledge:=doc->'knowledge';
    PERFORM dayu_platform._rr_t_knowledgewindowv1_a9ed219d(knowledge);
    PERFORM dayu_platform._rr_t_sealedartifactidentityv1_f2d51428(p_config_calendar);
    IF (knowledge->'calendar')::jsonb IS DISTINCT FROM p_config_calendar::jsonb
       OR knowledge->'window'->>'execution_window_id' IS DISTINCT FROM p_window::text
       OR (knowledge->'window'->>'window_start')::timestamptz IS DISTINCT FROM p_window_start
       OR (knowledge->'window'->>'window_end')::timestamptz IS DISTINCT FROM p_window_end
       OR (knowledge->>'cutoff_at')::timestamptz IS DISTINCT FROM p_cutoff
       OR (knowledge->>'as_of_at')::timestamptz>p_cutoff THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;
    PERFORM dayu_shadow_execution._assert_shadow_fill_source_approval_v1(
        p_tenant,knowledge->'calendar',p_config_sha);
    PERFORM dayu_shadow_execution._assert_shadow_fill_source_approval_v1(
        p_tenant,knowledge->'timezone_material',p_config_sha);

    FOR item IN SELECT value FROM pg_catalog.json_array_elements(doc->'records') LOOP
        IF pg_catalog.json_typeof(item) IS DISTINCT FROM 'object'
           OR (SELECT pg_catalog.count(*) FROM pg_catalog.json_each(item))<>7
           OR EXISTS (SELECT 1 FROM pg_catalog.json_each(item)
               WHERE key NOT IN ('ordinal','security_id','execution_window_id','tradable','event_at','published_at','source_record'))
           OR pg_catalog.json_typeof(item->'tradable') IS DISTINCT FROM 'boolean' THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
        END IF;
        PERFORM dayu_platform._rr_t_i64nonnegative_aea0c137(item->'ordinal');
        PERFORM dayu_platform._rr_t_uuid_2a898bc9(item->'security_id');
        PERFORM dayu_platform._rr_t_uuid_2a898bc9(item->'execution_window_id');
        PERFORM dayu_platform._rr_t_timestampv1_4a121f84(item->'event_at');
        PERFORM dayu_platform._rr_t_timestampv1_4a121f84(item->'published_at');
        PERFORM dayu_platform._rr_t_sourcerecordv1_1aa24c83(item->'source_record');
        source_ordinal:=(item->>'ordinal')::bigint;
        raw_ordinal:=(item->'source_record'->>'record_ordinal')::bigint;
        item_event:=(item->>'event_at')::timestamptz;
        item_published:=(item->>'published_at')::timestamptz;
        IF source_ordinal<>semantic_ordinal OR item_event>item_published
           OR item->'source_record'->'raw_record'->>'kind' IS DISTINCT FROM 'SOURCE_SLICE'
           OR (item->'source_record'->'source_record_schema')::jsonb IS DISTINCT FROM pg_catalog.jsonb_build_object(
               'schema_name','investment.shadow-tradability-raw-record','schema_version',1) THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
        END IF;

        raw_source:=item->'source_record'->'raw_record'->'source';
        PERFORM dayu_shadow_execution._assert_shadow_fill_source_approval_v1(p_tenant,raw_source,p_config_sha);
        raw_bytes:=dayu_shadow_execution._read_shadow_fill_source_slice_v1(p_tenant,item->'source_record'->'raw_record');
        raw_doc:=dayu_platform.parse_pg_retained_canonical_document_v1(raw_bytes);
        IF raw_doc::jsonb IS DISTINCT FROM pg_catalog.jsonb_build_object(
            'schema',item->'source_record'->'source_record_schema','source_record_key',item->'source_record'->'source_record_key',
            'security_id',item->'security_id','execution_window_id',item->'execution_window_id','tradable',item->'tradable',
            'event_at',item->'event_at','published_at',item->'published_at') THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
        END IF;
        roster:=pg_catalog.array_append(roster,dayu_platform.binding_pg_retained_source_v1(
            raw_source,'RAW_SOURCE',pg_catalog.cardinality(roster)));
        semantic_ordinal:=semantic_ordinal+1;

        IF item->>'security_id'=p_security::text AND item->>'execution_window_id'=p_window::text
           AND item_event>=p_window_start AND item_event<p_window_end
           AND item_event<=p_cutoff AND item_published<=p_cutoff THEN
            raw_identity:=dayu_platform.encode_pg_retained_json_value_v1(raw_source,1);
            IF record_ordinal IS NULL OR (item_event,item_published,raw_identity,raw_ordinal)
                >(event_at,published_at,winner_identity,winner_raw_ordinal) THEN
                record_ordinal:=source_ordinal;
                tradable:=(item->>'tradable')::boolean;
                event_at:=item_event;
                published_at:=item_published;
                winner_identity:=raw_identity;
                winner_raw_ordinal:=raw_ordinal;
                source_record:=item->'source_record';
                raw_record_bytes:=raw_bytes;
            END IF;
        END IF;
    END LOOP;

    -- 完整记录已逐条验证。一次分组检测同一选择键指向不同原记录的冲突。
    SELECT EXISTS (
        SELECT 1
        FROM pg_catalog.json_array_elements(doc->'records') AS item_rows(value)
        WHERE value->>'security_id'=p_security::text AND value->>'execution_window_id'=p_window::text
          AND (value->>'event_at')::timestamptz>=p_window_start
          AND (value->>'event_at')::timestamptz<p_window_end
          AND (value->>'event_at')::timestamptz<=p_cutoff AND (value->>'published_at')::timestamptz<=p_cutoff
        GROUP BY (value->>'event_at')::timestamptz,(value->>'published_at')::timestamptz,
            dayu_platform.encode_pg_retained_json_value_v1(value->'source_record'->'raw_record'->'source',1),
            (value->'source_record'->>'record_ordinal')::bigint
        HAVING pg_catalog.count(DISTINCT dayu_platform.encode_pg_retained_json_value_v1(value->'source_record',1))>1
    ) INTO conflicting_keys;
    IF conflicting_keys THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;

    roster:=pg_catalog.array_append(roster,dayu_platform.binding_pg_retained_source_v1(
        knowledge->'calendar','CALENDAR',pg_catalog.cardinality(roster)));
    roster:=pg_catalog.array_append(roster,dayu_platform.binding_pg_retained_source_v1(
        knowledge->'timezone_material','TIMEZONE_MATERIAL',pg_catalog.cardinality(roster)));
    source_roster:=pg_catalog.to_json(dayu_platform.firstunique_pg_retained_roster_v1(roster));
    IF dayu_platform.encode_pg_retained_json_value_v1(source_roster,1) IS DISTINCT FROM
            dayu_platform.encode_pg_retained_json_value_v1(doc->'sources'->'sources',1) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform.check_pg_retained_whole_source_set_v1(doc->'sources',p_tenant,doc->'schema',
        ARRAY[pg_catalog.json_build_object('kind','FIELD','name','sources')]);
    IF record_ordinal IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;
    RETURN NEXT;
EXCEPTION WHEN check_violation OR invalid_text_representation OR invalid_parameter_value
               OR numeric_value_out_of_range OR datetime_field_overflow THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._read_shadow_fill_inline_artifact_v1(uuid,json)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._read_shadow_fill_source_slice_v1(uuid,json)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._select_shadow_fill_tradability_v1(
    uuid,json,json,uuid,uuid,timestamptz,timestamptz,timestamptz,char(64))
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._read_shadow_fill_inline_artifact_v1(uuid,json),
    dayu_shadow_execution._read_shadow_fill_source_slice_v1(uuid,json),
    dayu_shadow_execution._select_shadow_fill_tradability_v1(
        uuid,json,json,uuid,uuid,timestamptz,timestamptz,timestamptz,char(64))
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
