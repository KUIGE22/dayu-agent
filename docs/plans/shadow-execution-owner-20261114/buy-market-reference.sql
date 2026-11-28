-- 首笔合成 BUY 的官方收盘参考价候选。仅消费原生持久请求和 Q23。
-- 原 retained receipt 与市场 extractor 校验字节和引用清单；上游签名信任、递归父工件和 Q09 完整认证另有门槛。
GRANT SELECT (reference_price_minor, lot_size)
ON dayu_platform.baseline_allocation_lines TO dayu_platform_function_owner;
GRANT SELECT (id, currency)
ON dayu_platform.securities TO dayu_platform_function_owner;
GRANT SELECT (
    tenant_id, input_snapshot_id, input_snapshot_version, input_snapshot_sha256,
    data_snapshot_id, data_snapshot_version, data_snapshot_sha256,
    market_event_snapshot_id, market_event_snapshot_version, market_event_snapshot_sha256, state
) ON dayu_platform.quant_input_snapshots TO dayu_platform_function_owner;
GRANT SELECT (
    tenant_id, data_snapshot_id, data_snapshot_version, data_snapshot_sha256,
    artifact_id, artifact_version, artifact_content_sha256,
    as_of_at, cutoff_at, calendar_snapshot_sha256, timezone_name, state
) ON dayu_platform.quant_data_snapshots TO dayu_platform_function_owner;
GRANT SELECT (
    tenant_id, market_event_snapshot_id, market_event_snapshot_version, market_event_snapshot_sha256,
    as_of_at, cutoff_at, calendar_snapshot_sha256, state
) ON dayu_platform.quant_market_event_snapshots TO dayu_platform_function_owner;
GRANT SELECT (
    tenant_id, artifact_id, artifact_version, artifact_content_sha256, schema_name, schema_version,
    state, content_mode, media_type, inline_bytes, producer_receipt_schema_name,
    producer_receipt_schema_version, producer_receipt_sha256, producer_receipt_bytes
) ON dayu_platform.quant_artifacts TO dayu_platform_function_owner;

CREATE FUNCTION dayu_shadow_execution._check_buy_market_reference_v1(p_tenant uuid, p_request uuid)
RETURNS TABLE (market_artifact_sha256 char(64), quote_price_minor numeric, quote_event_at timestamptz)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, dayu_shadow_execution, dayu_platform, pg_temp
SET row_security = on
SET TimeZone = 'UTC'
AS $reference$
DECLARE
    selected record;
    document json;
    receipt json;
    roster json[];
    quote json;
BEGIN
    -- 冻结 v6 和 395 的被调用例程有独立 search_path。隔离读取连接须没有临时 schema。
    IF pg_catalog.pg_my_temp_schema() <> 0 THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = 'SHADOW_MARKET_REFERENCE_SESSION_INVALID';
    END IF;
    SELECT a.artifact_content_sha256, a.inline_bytes, a.producer_receipt_bytes, a.media_type, a.content_mode,
           pg_catalog.json_build_object(
               'tenant_id', a.tenant_id, 'artifact_id', a.artifact_id, 'artifact_version', a.artifact_version,
               'artifact_content_sha256', a.artifact_content_sha256, 'schema_name', a.schema_name,
               'schema_version', a.schema_version, 'state', a.state,
               'producer_receipt_schema_name', a.producer_receipt_schema_name,
               'producer_receipt_schema_version', a.producer_receipt_schema_version,
               'producer_receipt_sha256', a.producer_receipt_sha256
           ) AS identity,
           d.as_of_at, d.cutoff_at, d.calendar_snapshot_sha256, d.timezone_name,
           v.security_id, b.reference_price_minor, b.lot_size AS baseline_lot_size, v.lot_size AS risk_lot_size,
           s.currency, slot.execution_window_id
    INTO STRICT selected
    FROM dayu_shadow_execution._read_single_buy_population_v1(p_tenant, p_request) AS population
    CROSS JOIN LATERAL (SELECT (population.line).*) AS l
    JOIN dayu_platform.quant_experiment_units AS u USING (
        tenant_id, experiment_id, experiment_version, experiment_config_sha256,
        decision_batch_id, decision_batch_version, decision_batch_sha256,
        unit_id, unit_version, unit_sha256, candidate_id, security_id
    )
    JOIN dayu_platform.quant_decision_slots AS slot USING (
        tenant_id, experiment_id, experiment_version, experiment_config_sha256,
        decision_batch_id, decision_batch_version, decision_batch_sha256,
        unit_id, unit_version, unit_sha256, candidate_id, security_id, arm_id, arm_code
    )
    JOIN dayu_platform.quant_input_snapshots AS i USING (
        tenant_id, input_snapshot_id, input_snapshot_version, input_snapshot_sha256,
        market_event_snapshot_id, market_event_snapshot_version, market_event_snapshot_sha256
    )
    JOIN dayu_platform.quant_data_snapshots AS d USING (
        tenant_id, data_snapshot_id, data_snapshot_version, data_snapshot_sha256
    )
    JOIN dayu_platform.quant_market_event_snapshots AS m
        ON (m.tenant_id, m.market_event_snapshot_id, m.market_event_snapshot_version, m.market_event_snapshot_sha256,
            m.as_of_at, m.cutoff_at, m.calendar_snapshot_sha256) =
           (i.tenant_id, i.market_event_snapshot_id, i.market_event_snapshot_version, i.market_event_snapshot_sha256,
            d.as_of_at, d.cutoff_at, d.calendar_snapshot_sha256)
    JOIN dayu_platform.quant_artifacts AS a
        ON (a.tenant_id, a.artifact_id, a.artifact_version, a.artifact_content_sha256) =
           (d.tenant_id, d.artifact_id, d.artifact_version, d.artifact_content_sha256)
    JOIN dayu_platform.baseline_allocation_lines AS b
        ON (b.tenant_id, b.baseline_allocation_batch_id, b.baseline_version, b.baseline_sha256,
            b.line_ordinal, b.line_sha256) =
           (l.tenant_id, l.baseline_allocation_batch_id, l.baseline_version, l.baseline_sha256,
            l.baseline_line_ordinal, l.baseline_line_sha256)
    JOIN dayu_platform.securities AS s ON s.id = u.security_id
    CROSS JOIN LATERAL (SELECT (population.risk).*) AS v
    WHERE i.state = 'SEALED' AND d.state = 'SEALED' AND m.state = 'SEALED' AND a.state = 'SEALED'
      AND a.schema_name = 'investment.market-price-input' AND a.schema_version = 1
      AND a.content_mode = 'INLINE' AND a.media_type = 'application/json';

    document := dayu_platform.parse_pg_retained_canonical_document_v1(selected.inline_bytes);
    receipt := dayu_platform.check_pg_retained_original_receipt_v1(pg_catalog.json_build_object(
        'source', selected.identity, 'producer_receipt_bytes_hex', pg_catalog.encode(selected.producer_receipt_bytes, 'hex'),
        'media_type', selected.media_type, 'content_mode', selected.content_mode
    ));
    roster := dayu_platform.sources_pg_retained_market_price_input_v1(document, selected.identity, receipt);
    IF dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.to_json(roster), 1)
           IS DISTINCT FROM dayu_platform.encode_pg_retained_json_value_v1(receipt->'source_refs', 1)
       OR dayu_platform.hash_pg_retained_candidate_business_content_v1(
            selected.identity, document, 'INLINE', NULL, roster
          ) IS DISTINCT FROM selected.artifact_content_sha256::text
       OR (document->'knowledge'->>'as_of_at')::timestamptz IS DISTINCT FROM selected.as_of_at
       OR (document->'knowledge'->>'cutoff_at')::timestamptz IS DISTINCT FROM selected.cutoff_at
       OR document->'knowledge'->>'timezone_name' IS DISTINCT FROM selected.timezone_name
       OR document->'knowledge'->'window'->>'execution_window_id' IS DISTINCT FROM selected.execution_window_id::text
       OR (document->'knowledge'->'window'->>'window_start')::timestamptz >=
          (document->'knowledge'->'window'->>'window_end')::timestamptz
       OR document->'knowledge'->'calendar'->>'artifact_content_sha256' IS DISTINCT FROM selected.calendar_snapshot_sha256::text
    THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'SHADOW_MARKET_REFERENCE_MISMATCH';
    END IF;

    SELECT q.value INTO STRICT quote
    FROM pg_catalog.json_array_elements(document->'quotes') AS q
    WHERE q.value->>'security_id' = selected.security_id::text AND q.value->>'purpose' = 'OFFICIAL_UNADJUSTED_CLOSE';
    IF (quote->>'price_minor')::numeric <= 0
       OR (quote->>'price_minor')::numeric IS DISTINCT FROM selected.reference_price_minor
       OR quote->'currency_unit'->>'currency' IS DISTINCT FROM selected.currency::text
       OR quote->'quantity_unit'->>'security_id' IS DISTINCT FROM selected.security_id::text
       OR (quote->'quantity_unit'->>'integer_unit_multiplier')::numeric <> 1
       OR selected.risk_lot_size IS DISTINCT FROM selected.baseline_lot_size
       OR (quote->>'event_at')::timestamptz > selected.as_of_at
       OR (quote->>'event_at')::timestamptz > (quote->>'published_at')::timestamptz
       OR (quote->>'published_at')::timestamptz > selected.cutoff_at
       OR quote->'calendar_session'->'source'->>'artifact_content_sha256' IS DISTINCT FROM selected.calendar_snapshot_sha256::text
    THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'SHADOW_MARKET_REFERENCE_MISMATCH';
    END IF;
    RETURN QUERY SELECT selected.artifact_content_sha256, (quote->>'price_minor')::numeric,
                        (quote->>'event_at')::timestamptz;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'SHADOW_MARKET_REFERENCE_MISMATCH';
END;
$reference$;

ALTER FUNCTION dayu_shadow_execution._check_buy_market_reference_v1(uuid, uuid)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._check_buy_market_reference_v1(uuid, uuid)
FROM PUBLIC, dayu_platform_app, dayu_platform_audit, dayu_platform_system_executor;
