-- 从持久配置、领取和原日历推导模拟候选。所有返回字段来自同一来源语句的快照。
CREATE FUNCTION dayu_shadow_execution._read_shadow_fill_calendar_session_v1(
    p_tenant uuid,p_config_hash char(64),p_calendar json,p_quote json,p_deadline_us bigint
) RETURNS TABLE (market_date date,next_open_at timestamptz,settlement_deadline_at timestamptz)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,dayu_platform,dayu_shadow_execution,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    body json;
    day_entry json;
    session json:=p_quote->'calendar_session';
    session_ordinal bigint;
    ordinal bigint:=0;
    day_date date;
    previous_date date;
    day_open timestamptz;
    previous_open timestamptz;
    selected_open timestamptz;
    quote_at timestamptz;
    open_us numeric;
    invalid constant text:='SHADOW_FILL_CALENDAR_INVALID';
BEGIN
    PERFORM dayu_shadow_execution._assert_shadow_fill_source_approval_v1(p_tenant,p_calendar,p_config_hash);
    IF (session->'source')::jsonb IS DISTINCT FROM p_calendar::jsonb
       OR p_deadline_us IS NULL OR p_deadline_us<=0 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._rr_t_i64nonnegative_aea0c137(session->'record_ordinal');
    session_ordinal:=(session->>'record_ordinal')::bigint;
    quote_at:=(p_quote->>'event_at')::timestamptz;
    body:=dayu_platform.parse_pg_retained_canonical_document_v1(
        dayu_shadow_execution._read_shadow_fill_inline_artifact_v1(p_tenant,p_calendar));
    IF pg_catalog.json_typeof(body) IS DISTINCT FROM 'object' OR
       ((body::jsonb-ARRAY['schema','timezone','days'])='{}'::jsonb
        AND body->>'schema'='investment.shadow-market-calendar.v1'
        AND pg_catalog.json_typeof(body->'timezone')='string'
        AND pg_catalog.json_typeof(body->'days')='array') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOR day_entry IN SELECT value FROM pg_catalog.json_array_elements(body->'days') LOOP
        IF ((day_entry::jsonb-ARRAY['market_date','open_pg_us'])='{}'::jsonb
            AND pg_catalog.json_typeof(day_entry->'market_date')='string'
            AND (day_entry->>'market_date') COLLATE pg_catalog."C" ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
            AND pg_catalog.json_typeof(day_entry->'open_pg_us')='string'
            AND (day_entry->>'open_pg_us') COLLATE pg_catalog."C" ~ '^(0|-?[1-9][0-9]{0,18})$') IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        day_date:=(day_entry->>'market_date')::date;
        open_us:=(day_entry->>'open_pg_us')::numeric;
        IF open_us NOT BETWEEN -211813488000000000::numeric AND 9223371331199999999::numeric
           OR (previous_date IS NOT NULL AND day_date<=previous_date) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        day_open:=timestamptz '2000-01-01 00:00:00+00'
            +(pg_catalog.floor(open_us/86400000000)::bigint::text||' days')::interval
            +((open_us-pg_catalog.floor(open_us/86400000000)*86400000000)::bigint::text||' microseconds')::interval;
        IF (previous_open IS NOT NULL AND day_open<=previous_open)
           OR pg_catalog.to_char(day_open AT TIME ZONE (body->>'timezone'),'YYYY-MM-DD') IS DISTINCT FROM
              day_entry->>'market_date' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        IF ordinal=session_ordinal THEN
            IF session->>'calendar_session_id' IS DISTINCT FROM day_entry->>'market_date' THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            market_date:=day_date;
            selected_open:=day_open;
        ELSIF previous_open=selected_open THEN
            next_open_at:=day_open;
        END IF;
        previous_date:=day_date;
        previous_open:=day_open;
        ordinal:=ordinal+1;
    END LOOP;
    IF (quote_at>=selected_open AND quote_at<next_open_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    settlement_deadline_at:=next_open_at+(p_deadline_us::text||' microseconds')::interval;
    IF NOT pg_catalog.isfinite(settlement_deadline_at) OR settlement_deadline_at<=next_open_at THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN NEXT;
EXCEPTION WHEN invalid_parameter_value OR invalid_datetime_format OR datetime_field_overflow
            OR interval_field_overflow OR numeric_value_out_of_range THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._select_shadow_fill_sources_snapshot_v1(p_tenant uuid,p_request uuid)
RETURNS TABLE (
    config_sha256 char(64),decision text,quote json,quote_raw_bytes bytea,market_artifact json,
    market_event_snapshot_sha256 char(64),tradability json,tradability_raw_bytes bytea,
    market_date date,next_open_at timestamptz,settlement_deadline_at timestamptz
)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_fill_control,dayu_platform,pg_temp
SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    cfg dayu_fill_control.producer_config_v1%ROWTYPE;
    config_doc json;
    scope_security uuid;
    trading record;
    market record;
    session record;
BEGIN
    cfg:=dayu_fill_control._resolve_fill_request_config_v1(p_tenant,p_request);
    config_sha256:=cfg.config_hash;
    SELECT dayu_platform.parse_pg_retained_canonical_document_v1(s.config_bytes) INTO STRICT config_doc
    FROM dayu_shadow_execution._read_sealed_shadow_fill_config_v1(
        p_tenant,cfg.config_artifact_id,cfg.config_artifact_version,cfg.config_artifact_content_sha256) s;
    SELECT (p.line).security_id INTO STRICT scope_security
    FROM dayu_shadow_execution._read_single_buy_population_v1(p_tenant,p_request) p;

    SELECT * INTO STRICT trading FROM dayu_shadow_execution._select_shadow_fill_tradability_v1(
        p_tenant,config_doc->'selection'->'tradability_source',config_doc->'calendar',scope_security,
        (config_doc->'window'->>'execution_window_id')::uuid,(config_doc->'window'->>'window_start')::timestamptz,
        (config_doc->'window'->>'window_end')::timestamptz,(config_doc->'window'->>'knowledge_cutoff')::timestamptz,
        config_sha256);
    tradability:=pg_catalog.json_build_object('record_ordinal',trading.record_ordinal,'tradable',trading.tradable,
        'security_id',scope_security,'execution_window_id',config_doc->'window'->>'execution_window_id',
        'event_at',trading.event_at,'published_at',trading.published_at,'source_record',trading.source_record);
    tradability_raw_bytes:=trading.raw_record_bytes;
    SELECT * INTO STRICT market FROM dayu_shadow_execution._resolve_shadow_fill_market_source_v1(p_tenant,p_request);
    quote:=market.quote;
    quote_raw_bytes:=market.quote_raw_bytes;
    market_artifact:=market.market_artifact;
    market_event_snapshot_sha256:=market.market_event_snapshot_sha256;
    decision:='NO_FILL';
    IF quote IS NOT NULL THEN
        SELECT * INTO STRICT session FROM dayu_shadow_execution._read_shadow_fill_calendar_session_v1(
            p_tenant,config_sha256,config_doc->'calendar',quote,
            (config_doc->'settlement'->>'deadline_after_open_us')::bigint);
        market_date:=session.market_date;
        next_open_at:=session.next_open_at;
        settlement_deadline_at:=session.settlement_deadline_at;
        IF trading.tradable IS TRUE THEN decision:='CANDIDATE'; END IF;
    END IF;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_FILL_SOURCE_POPULATION_INVALID';
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._select_shadow_fill_sources_v1(
    p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint,p_raw_lease_token text
) RETURNS TABLE (
    config_sha256 char(64),decision text,quote json,quote_raw_bytes bytea,market_artifact json,
    market_event_snapshot_sha256 char(64),tradability json,tradability_raw_bytes bytea,
    market_date date,next_open_at timestamptz,settlement_deadline_at timestamptz
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
BEGIN
    PERFORM dayu_shadow_execution._admit_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence,p_raw_lease_token);
    RETURN QUERY SELECT s.* FROM dayu_shadow_execution._select_shadow_fill_sources_snapshot_v1(p_tenant,p_request) s;
    PERFORM dayu_shadow_execution._admit_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence,p_raw_lease_token);
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._read_shadow_fill_calendar_session_v1(uuid,char(64),json,json,bigint)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._select_shadow_fill_sources_snapshot_v1(uuid,uuid)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._select_shadow_fill_sources_v1(uuid,uuid,uuid,uuid,bigint,text)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._read_shadow_fill_calendar_session_v1(uuid,char(64),json,json,bigint),
    dayu_shadow_execution._select_shadow_fill_sources_snapshot_v1(uuid,uuid),
    dayu_shadow_execution._select_shadow_fill_sources_v1(uuid,uuid,uuid,uuid,bigint,text)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
