-- 首笔 BUY 的配置绑定报价。保留原市场工件验证，并使用独立审批核对实际字节和来源。
-- 安装于 BUY 人口/市场读取、FILL 配置、来源审批及共享 SOURCE_SLICE 读取之后。
GRANT SELECT (artifact_id,artifact_version,artifact_content_sha256)
ON dayu_platform.quant_market_event_snapshots TO dayu_platform_function_owner;
GRANT SELECT (policy_bytes,currency,sealed_at)
ON dayu_platform.quant_policy_snapshots TO dayu_platform_function_owner;

CREATE FUNCTION dayu_shadow_execution._resolve_shadow_fill_market_source_v1(p_tenant uuid,p_request uuid)
RETURNS TABLE (quote json,quote_raw_bytes bytea,market_artifact json,market_event_snapshot_sha256 char(64))
LANGUAGE plpgsql STABLE SECURITY DEFINER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_fill_control,dayu_platform,pg_temp
SET row_security=on
SET TimeZone='UTC'
AS $body$
DECLARE
    config dayu_fill_control.producer_config_v1%ROWTYPE;
    stored record;
    config_doc json;
    document json;
    receipt json;
    roster json[];
    source json;
    market_source json;
    calendar_source json;
    config_window json;
    market_window json;
    policy_max_age json;
    raw_record json;
    window_start timestamptz;
    window_end timestamptz;
    cutoff timestamptz;
    max_age_us bigint;
    purpose text;
    session_date text;
    invalid constant text:='SHADOW_FILL_MARKET_SOURCE_INVALID';
BEGIN
    config:=dayu_fill_control._resolve_fill_request_config_v1(p_tenant,p_request);
    SELECT dayu_platform.parse_pg_retained_canonical_document_v1(c.config_bytes) INTO STRICT config_doc
    FROM dayu_shadow_execution._read_sealed_shadow_fill_config_v1(
        p_tenant,config.config_artifact_id,config.config_artifact_version,config.config_artifact_content_sha256) AS c
    WHERE c.config_sha256=config.config_hash;
    market_source:=config_doc->'selection'->'market_price_source';
    calendar_source:=config_doc->'calendar';
    config_window:=config_doc->'window';
    window_start:=(config_window->>'window_start')::timestamptz;
    window_end:=(config_window->>'window_end')::timestamptz;
    cutoff:=(config_window->>'knowledge_cutoff')::timestamptz;
    max_age_us:=(config_doc->'selection'->>'max_quote_age_us')::bigint;
    purpose:=config_doc->'selection'->>'quote_purpose';

    SELECT a.inline_bytes,a.producer_receipt_bytes,a.artifact_content_sha256,a.media_type,a.content_mode,
           m.market_event_snapshot_sha256,m.as_of_at,m.cutoff_at,m.calendar_snapshot_sha256,
           d.timezone_name,u.security_id,s.currency,slot.execution_window_id,p.policy_bytes
    INTO STRICT stored
    FROM dayu_shadow_execution._read_single_buy_population_v1(p_tenant,p_request) AS population
    CROSS JOIN LATERAL (SELECT (population.line).*) AS l
    JOIN dayu_platform.quant_experiment_units AS u USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,
        unit_sha256,candidate_id,security_id
    )
    JOIN dayu_platform.quant_decision_slots AS slot USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,
        unit_sha256,candidate_id,security_id,arm_id,arm_code
    )
    JOIN dayu_platform.quant_input_snapshots AS i USING (
        tenant_id,input_snapshot_id,input_snapshot_version,input_snapshot_sha256,
        market_event_snapshot_id,market_event_snapshot_version,market_event_snapshot_sha256
    )
    JOIN dayu_platform.quant_data_snapshots AS d USING (
        tenant_id,data_snapshot_id,data_snapshot_version,data_snapshot_sha256
    )
    JOIN dayu_platform.quant_market_event_snapshots AS m USING (
        tenant_id,market_event_snapshot_id,market_event_snapshot_version,market_event_snapshot_sha256
    )
    JOIN dayu_platform.quant_artifacts AS a
      ON (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256)
       = (m.tenant_id,m.artifact_id,m.artifact_version,m.artifact_content_sha256)
    JOIN dayu_platform.baseline_allocation_batches AS b
      ON (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
          b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256,
          b.arm_id,b.arm_code,b.portfolio_id,b.portfolio_version,b.portfolio_sha256,
          b.baseline_allocation_batch_id,b.baseline_version,b.baseline_sha256)
       = (l.tenant_id,l.experiment_id,l.experiment_version,l.experiment_config_sha256,
          l.decision_batch_id,l.decision_batch_version,l.decision_batch_sha256,
          l.arm_id,l.arm_code,l.portfolio_id,l.portfolio_version,l.portfolio_sha256,
          l.baseline_allocation_batch_id,l.baseline_version,l.baseline_sha256)
     AND b.state='SEALED'
    JOIN dayu_platform.quant_policy_snapshots AS p
      ON (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
       = (u.tenant_id,u.policy_snapshot_id,u.policy_snapshot_version,u.policy_snapshot_sha256)
     AND (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
       = (b.tenant_id,b.policy_snapshot_id,b.policy_snapshot_version,b.policy_snapshot_sha256)
    JOIN dayu_platform.securities AS s ON s.id=u.security_id AND s.currency=p.currency
    WHERE i.state='SEALED' AND d.state='SEALED' AND m.state='SEALED'
      AND p.state='SEALED' AND p.sealed_at IS NOT NULL
      AND (d.as_of_at,d.cutoff_at,d.calendar_snapshot_sha256)=(m.as_of_at,m.cutoff_at,m.calendar_snapshot_sha256)
      AND a.content_mode='INLINE' AND a.media_type='application/json'
      AND (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256,a.schema_name,a.schema_version,
           a.state,a.producer_receipt_schema_name,a.producer_receipt_schema_version,a.producer_receipt_sha256)
        = (p_tenant,(market_source->>'artifact_id')::uuid,(market_source->>'artifact_version')::bigint,
           (market_source->>'artifact_content_sha256')::char(64),market_source->>'schema_name',
           (market_source->>'schema_version')::integer,market_source->>'state',market_source->>'producer_receipt_schema_name',
           (market_source->>'producer_receipt_schema_version')::integer,(market_source->>'producer_receipt_sha256')::char(64));

    PERFORM dayu_shadow_execution._assert_shadow_fill_source_approval_v1(p_tenant,market_source,config.config_hash);
    document:=dayu_platform.parse_pg_retained_canonical_document_v1(stored.inline_bytes);
    receipt:=dayu_platform.check_pg_retained_original_receipt_v1(pg_catalog.json_build_object(
        'source',market_source,'producer_receipt_bytes_hex',pg_catalog.encode(stored.producer_receipt_bytes,'hex'),
        'media_type',stored.media_type,'content_mode',stored.content_mode));
    roster:=dayu_platform.sources_pg_retained_market_price_input_v1(document,market_source,receipt);
    market_window:=document->'knowledge'->'window';
    policy_max_age:=dayu_platform.parse_pg_retained_canonical_document_v1(stored.policy_bytes)->'reference_max_age_microseconds';
    PERFORM dayu_platform._rr_t_i64nonnegative_aea0c137(policy_max_age);
    IF dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.to_json(roster),1)
         IS DISTINCT FROM dayu_platform.encode_pg_retained_json_value_v1(receipt->'source_refs',1)
       OR dayu_platform.hash_pg_retained_candidate_business_content_v1(market_source,document,'INLINE',NULL,roster)
         IS DISTINCT FROM stored.artifact_content_sha256::text
       OR (document->'knowledge'->>'as_of_at')::timestamptz IS DISTINCT FROM stored.as_of_at
       OR (document->'knowledge'->>'cutoff_at')::timestamptz IS DISTINCT FROM stored.cutoff_at
       OR document->'knowledge'->>'timezone_name' IS DISTINCT FROM stored.timezone_name
       OR market_window::jsonb IS DISTINCT FROM (config_window::jsonb-'knowledge_cutoff')
       OR (config_window->>'execution_window_id')::uuid IS DISTINCT FROM stored.execution_window_id
       OR (document->'knowledge'->'calendar')::jsonb IS DISTINCT FROM calendar_source::jsonb
       OR calendar_source->>'artifact_content_sha256' IS DISTINCT FROM stored.calendar_snapshot_sha256::text
       OR cutoff>LEAST(stored.as_of_at,stored.cutoff_at)
       OR max_age_us>(policy_max_age #>> ARRAY[]::text[])::bigint THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;
    FOREACH source IN ARRAY roster LOOP
        PERFORM dayu_shadow_execution._assert_shadow_fill_source_approval_v1(
            p_tenant,dayu_platform.intrinsic_pg_retained_source_v1(source),config.config_hash);
    END LOOP;
    market_artifact:=market_source;
    market_event_snapshot_sha256:=stored.market_event_snapshot_sha256;

    -- 原报价校验已要求 ordinal 连续且唯一。只有一个精确来源工件，排序无需再比较工件键。
    SELECT q.value INTO quote
    FROM pg_catalog.json_array_elements(document->'quotes') AS q
    CROSS JOIN LATERAL (
        SELECT (q.value->>'event_at')::timestamptz AS event_at,(q.value->>'published_at')::timestamptz AS published_at
    ) AS timing
    WHERE q.value->>'security_id'=stored.security_id::text AND q.value->>'purpose'=purpose
      AND timing.event_at>=window_start AND timing.event_at<window_end
      AND timing.event_at<=cutoff AND timing.published_at<=cutoff
      AND EXTRACT(EPOCH FROM (cutoff-timing.event_at))*1000000<=max_age_us
    ORDER BY timing.event_at DESC,timing.published_at DESC,(q.value->>'ordinal')::bigint DESC LIMIT 1;
    IF NOT FOUND THEN
        RETURN NEXT;
        RETURN;
    END IF;

    session_date:=quote->'calendar_session'->>'calendar_session_id';
    IF ((quote->>'price_minor')::numeric>0
        AND quote->'currency_unit'->>'currency'=stored.currency::text
        AND quote->'quantity_unit'->>'security_id'=stored.security_id::text
        AND (quote->'quantity_unit'->>'integer_unit_multiplier')::numeric=1
        AND (quote->>'event_at')::timestamptz<=(quote->>'published_at')::timestamptz
        AND (quote->'calendar_session'->'source')::jsonb=calendar_source::jsonb
        AND session_date COLLATE pg_catalog."C" ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$'
        AND pg_catalog.to_char(session_date::date,'YYYY-MM-DD')=session_date) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;

    -- 原市场文档承诺报价及原始记录。该层只核对并返回确切字节，不解释供应商原始记录字段。
    raw_record:=quote->'source_record'->'raw_record';
    IF raw_record->>'kind'='INLINE' THEN
        quote_raw_bytes:=dayu_platform.decode_pg_retained_canonical_base64_v1(raw_record->>'bytes_base64');
    ELSE
        quote_raw_bytes:=dayu_shadow_execution._read_shadow_fill_source_slice_v1(p_tenant,raw_record);
    END IF;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR invalid_text_representation
            OR datetime_field_overflow OR invalid_datetime_format THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._resolve_shadow_fill_market_source_v1(uuid,uuid)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._resolve_shadow_fill_market_source_v1(uuid,uuid)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
