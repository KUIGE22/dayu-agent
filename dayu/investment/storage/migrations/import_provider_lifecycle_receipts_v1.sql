-- 通过受限入口持有原调用行锁并读取原发行前像。应用角色无需获得 UPDATE 或编码器权限。
CREATE FUNCTION dayu_platform.lock_q32_native_issuer_v1(
    p_tenant uuid, p_invocation uuid, p_version bigint, p_intent text
) RETURNS TABLE (
    correlation_id uuid, reserved_host_run_id text, send_authority_id uuid, send_authority_fence bigint,
    send_authority_issued_at timestamptz, send_authority_expires_at timestamptz,
    send_authority_request_fingerprint text, start_dispatch_version bigint, sink_key_sha256 text,
    binding_fingerprint text, send_authority_fingerprint text, tenant_id uuid, job_run_id uuid,
    original_invocation_attempt_id uuid, original_invocation_attempt_fence bigint,
    original_invocation_attempt_token_sha256 text, event_sha256 text, occurred_at timestamptz, event_bytes bytea
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $issuer$
BEGIN
    IF pg_catalog.current_setting('transaction_isolation') <> 'read committed'
       OR pg_catalog.current_setting('transaction_read_only') <> 'off'
       OR pg_catalog.current_setting('session_replication_role') <> 'origin' THEN
        RAISE EXCEPTION USING ERRCODE='25001', MESSAGE='Q32_TX_MODE';
    END IF;
    IF p_tenant IS NULL
       OR NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::uuid IS DISTINCT FROM p_tenant THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='Q32_TENANT_MISMATCH';
    END IF;
    RETURN QUERY
        SELECT a.id AS correlation_id, a.reserved_host_run_id, a.send_authority_id, a.send_authority_fence,
               a.send_authority_issued_at, a.send_authority_expires_at, a.send_authority_request_fingerprint::text,
               a.start_dispatch_version, i.sink_key_sha256::text, i.binding_fingerprint::text, a.send_authority_fingerprint::text,
               i.tenant_id, i.job_run_id, i.original_invocation_attempt_id, i.original_invocation_attempt_fence,
               i.original_invocation_attempt_token_sha256::text, e.event_sha256::text, e.occurred_at,
               CASE WHEN pg_catalog.octet_length(e.event_bytes)=pg_catalog.octet_length(f.expected_frame)
                    THEN CASE WHEN e.event_bytes=f.expected_frame
                                   AND pg_catalog.encode(pg_catalog.sha256(f.expected_frame),'hex')=e.event_sha256
                              THEN e.event_bytes END
               END AS event_bytes
        FROM (
            SELECT invocation.tenant_id, invocation.invocation_id, invocation.invocation_version,
                   invocation.intent_sha256, invocation.role, invocation.state, invocation.job_run_id,
                   invocation.correlation_id, invocation.reserved_host_run_id, invocation.sink_key_sha256,
                   invocation.binding_fingerprint, invocation.original_invocation_attempt_id,
                   invocation.original_invocation_attempt_fence, invocation.original_invocation_attempt_token_sha256,
                   invocation.send_authority_id, invocation.send_authority_fence,
                   invocation.send_authority_issued_at, invocation.send_authority_expires_at,
                   invocation.send_authority_request_fingerprint, invocation.send_authority_fingerprint,
                   invocation.authority_sink_key_sha256, invocation.start_dispatch_version, invocation.row_version
            FROM dayu_platform.agent_research_invocations AS invocation
            WHERE (invocation.tenant_id, invocation.invocation_id, invocation.invocation_version, invocation.intent_sha256)
                = (p_tenant, p_invocation, p_version, p_intent)
            FOR UPDATE
        ) i
        JOIN dayu_platform.agent_run_correlations a ON (
            a.tenant_id,a.job_run_id,a.id,a.reserved_host_run_id,a.original_invocation_attempt_id,
            a.original_invocation_attempt_fence,a.original_invocation_attempt_token_sha256,a.send_authority_id,
            a.send_authority_fence,a.send_authority_issued_at,a.send_authority_expires_at,a.send_authority_request_fingerprint,
            a.send_authority_fingerprint,a.sink_key_sha256,a.start_dispatch_version
        )=(i.tenant_id,i.job_run_id,i.correlation_id,i.reserved_host_run_id,i.original_invocation_attempt_id,
            i.original_invocation_attempt_fence,i.original_invocation_attempt_token_sha256,i.send_authority_id,
            i.send_authority_fence,i.send_authority_issued_at,i.send_authority_expires_at,i.send_authority_request_fingerprint,
            i.send_authority_fingerprint,i.authority_sink_key_sha256,i.start_dispatch_version)
        JOIN dayu_platform.agent_research_invocation_events e ON
            (e.tenant_id,e.invocation_id,e.invocation_version,e.intent_sha256)
            =(i.tenant_id,i.invocation_id,i.invocation_version,i.intent_sha256)
        CROSS JOIN LATERAL (
            SELECT dayu_platform.provider_send_authority_encoder_v1(
                a.send_authority_request_fingerprint::text,1,a.id,a.reserved_host_run_id,
                a.send_authority_id,a.send_authority_fence,
                (EXTRACT(EPOCH FROM a.send_authority_expires_at)*1000000)::bigint,a.start_dispatch_version,
                i.sink_key_sha256::text,i.binding_fingerprint::text,
                (EXTRACT(EPOCH FROM a.send_authority_issued_at)*1000000)::bigint
            ) AS expected_frame
        ) f
        WHERE i.role='PRIMARY' AND i.authority_sink_key_sha256=i.sink_key_sha256
          AND a.send_authority_fence=1 AND a.start_dispatch_version=0
          AND a.send_authority_issued_at>=timestamptz '1970-01-01 00:00:00+00'
          AND a.send_authority_issued_at<a.send_authority_expires_at
          AND a.send_authority_expires_at<=timestamptz '9999-12-31 23:59:59.999999+00'
          AND (
               (a.send_authority_state='ISSUED' AND i.state='SEND_AUTHORITY_ISSUED' AND i.row_version=1)
               OR (a.send_authority_state='CONSUMED' AND (
                    (i.state='SEND_AUTHORITY_CONSUMED' AND i.row_version>=2)
                    OR (i.state='OUTCOME_COMMITTED' AND i.row_version>=3)
               ))
          )
          AND e.event_ordinal=1 AND e.event_kind='SEND_AUTHORITY_ISSUED'
          AND e.event_sha256=a.send_authority_fingerprint AND e.occurred_at=a.send_authority_issued_at
          AND pg_catalog.pg_current_xact_id() IS NOT NULL;
END;
$issuer$;
ALTER FUNCTION dayu_platform.lock_q32_native_issuer_v1(uuid,uuid,bigint,text)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform.lock_q32_native_issuer_v1(uuid,uuid,bigint,text)
    FROM PUBLIC, dayu_platform_app, dayu_platform_audit, dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.lock_q32_native_issuer_v1(uuid,uuid,bigint,text)
    TO dayu_platform_app;

-- Q32 首写准入：来源、锁、写入及逐字段回读共享同一数据库事务。
CREATE FUNCTION dayu_platform.import_provider_lifecycle_receipts_v1(
    p_tenant uuid, p_invocation uuid, p_invocation_ver bigint,
    p_intent_sha256 bytea, p_rows jsonb
) RETURNS bigint
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $q32$
DECLARE
    v_intent text := pg_catalog.encode(p_intent_sha256,'hex');
    v_transaction xid8;
    v_source record;
    v_envelope json;
    v_history bytea;
    v_manifest text;
    v_expected jsonb;
    v_actual jsonb;
    v_count bigint;
BEGIN
    -- 1. 会话模式必须先于租户、锁和来源读取检查。
    IF pg_catalog.current_setting('transaction_isolation') <> 'read committed'
       OR pg_catalog.current_setting('transaction_read_only') <> 'off'
       OR pg_catalog.current_setting('session_replication_role') <> 'origin' THEN
        RAISE EXCEPTION USING ERRCODE='25001', MESSAGE='Q32_TX_MODE';
    END IF;
    -- 2. UUID 比较允许 GUC 使用大写十六进制。
    IF NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid IS DISTINCT FROM p_tenant
       OR p_tenant IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='Q32_TENANT_MISMATCH';
    END IF;
    -- 3. 原调用锁持续至调用方事务结束；函数不能提交。
    PERFORM i.invocation_id FROM dayu_platform.agent_research_invocations i
    WHERE tenant_id=p_tenant AND invocation_id=p_invocation AND invocation_version=p_invocation_ver AND intent_sha256=v_intent FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='Q32_SOURCE_MISSING';
    END IF;
    v_transaction := pg_catalog.pg_current_xact_id();
    -- 4. 九条源前置及完整父键交叉验证只在此处定义。
    SELECT i.sink_key_sha256, i.binding_fingerprint, i.send_authority_fingerprint, q.envelope_bytes
    INTO v_source
    FROM (SELECT * FROM dayu_platform.agent_research_invocations WHERE tenant_id=p_tenant AND invocation_id=p_invocation AND invocation_version=p_invocation_ver AND intent_sha256=v_intent) i
    JOIN dayu_platform.agent_research_invocation_results r USING (tenant_id, invocation_id, invocation_version, intent_sha256)
    JOIN dayu_platform.agent_run_outcome_commits q ON (
        q.tenant_id,q.job_run_id,q.correlation_id,q.reserved_host_run_id,q.sink_key_sha256,
        q.original_invocation_attempt_id,q.original_invocation_attempt_fence,q.original_invocation_attempt_token_sha256,
        q.completing_attempt_id,q.envelope_sha256,q.result_document_sha256
    )=(i.tenant_id,i.job_run_id,i.correlation_id,i.reserved_host_run_id,i.sink_key_sha256,
        i.original_invocation_attempt_id,i.original_invocation_attempt_fence,i.original_invocation_attempt_token_sha256,
        r.completing_attempt_id,r.generic_envelope_sha256,r.generic_result_document_sha256)

    JOIN dayu_platform.agent_run_correlations a ON (
        a.tenant_id,a.job_run_id,a.id,a.reserved_host_run_id,a.original_invocation_attempt_id,
        a.original_invocation_attempt_fence,a.original_invocation_attempt_token_sha256,a.send_authority_id,
        a.send_authority_fence,a.send_authority_issued_at,a.send_authority_expires_at,a.send_authority_request_fingerprint,
        a.send_authority_fingerprint,a.sink_key_sha256,a.start_dispatch_version
    )=(i.tenant_id,i.job_run_id,i.correlation_id,i.reserved_host_run_id,i.original_invocation_attempt_id,
        i.original_invocation_attempt_fence,i.original_invocation_attempt_token_sha256,i.send_authority_id,
        i.send_authority_fence,i.send_authority_issued_at,i.send_authority_expires_at,i.send_authority_request_fingerprint,
        i.send_authority_fingerprint,i.authority_sink_key_sha256,i.start_dispatch_version)

    WHERE i.role='PRIMARY' AND i.state IN ('SEND_AUTHORITY_CONSUMED','OUTCOME_COMMITTED')
      AND a.send_authority_state='CONSUMED' AND i.authority_sink_key_sha256=i.sink_key_sha256
      AND r.original_invocation_attempt_id=i.original_invocation_attempt_id AND r.sink_key_sha256=i.sink_key_sha256
      AND r.host_outcome='RESULT_COMMITTED' AND q.host_outcome=r.host_outcome AND r.result_bytes=q.result_document_bytes
      AND r.consumption_disposition='USABLE' AND pg_catalog.pg_current_xact_id_if_assigned()=v_transaction;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='Q32_SOURCE_INTEGRITY', DETAIL='Q32_PRECONDITIONS';
    END IF;
    IF p_rows IS NULL OR pg_catalog.jsonb_typeof(p_rows) <> 'array' THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='Q32_SOURCE_INTEGRITY';
    END IF;
    IF pg_catalog.jsonb_array_length(p_rows)=0 THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='Q32_SOURCE_INTEGRITY';
    END IF;
    -- 在原调用锁下，从 O01 保留的 C1 字节重新推导完整历史。
    v_envelope := dayu_platform.parse_pg_retained_canonical_document_v1(v_source.envelope_bytes);
    v_history := dayu_platform.decode_pg_retained_canonical_base64_v1(
        v_envelope->>'lifecycle_receipt_set_canonical_bytes');
    v_manifest := v_envelope->>'lifecycle_receipt_set_sha256';
    IF v_manifest IS DISTINCT FROM pg_catalog.encode(pg_catalog.sha256(
        pg_catalog.convert_to('dayu.agent.provider-receipt-set/v1','UTF8')
        || pg_catalog.decode('00','hex') || v_history),'hex') THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='Q32_SOURCE_INTEGRITY';
    END IF;
    IF EXISTS (
        WITH retained AS (
            SELECT e.value AS entry, e.value->'receipt' AS receipt
            FROM pg_catalog.json_array_elements(
                dayu_platform.parse_pg_retained_canonical_document_v1(v_history)->'entries') e
        ), projected AS (
            SELECT entry, receipt, receipt->>'lifecycle_state' AS state,
                   dayu_platform.parse_pg_retained_canonical_document_v1(
                       dayu_platform.decode_pg_retained_canonical_base64_v1(
                           receipt->>'usage_observation_bytes'))->>'kind' AS usage_kind
            FROM retained
        )
        SELECT 1
        FROM pg_catalog.jsonb_populate_recordset(
            NULL::dayu_platform.model_provider_request_receipts,p_rows) r
        FULL JOIN projected c ON r.lifecycle_ordinal = (c.entry->>'lifecycle_ordinal')::integer
        WHERE r.lifecycle_ordinal IS NULL OR c.entry IS NULL
           OR ROW(
                r.tenant_id, r.invocation_id, r.invocation_version, r.intent_sha256,
                r.request_ordinal, r.host_lifecycle_state, r.normalized_lifecycle_code, r.usage_classification,
                r.adapter_version, r.adapter_sha256, r.host_manifest_root_sha256, r.sink_key_sha256,
                r.binding_fingerprint, r.authority_fingerprint, r.provider_operation_identity_state,
                r.provider_operation_id, r.provider_operation_identity_sha256, r.raw_receipt_bytes,
                r.receipt_sha256, EXTRACT(EPOCH FROM r.occurred_at) * 1000000
           ) IS DISTINCT FROM ROW(
                p_tenant, p_invocation, p_invocation_ver, v_intent,
                (c.receipt->>'request_ordinal')::integer, c.state, c.state,
                CASE
                    WHEN c.state='DONE' AND c.usage_kind='COMPLETE' THEN 'TERMINAL_USAGE'
                    WHEN c.state='DONE' THEN 'TERMINAL_NO_USAGE'
                    WHEN c.usage_kind IN ('COMPLETE','PARTIAL') THEN 'USAGE_CANDIDATE'
                    WHEN c.usage_kind='UNAVAILABLE' THEN 'UNKNOWN_USAGE'
                    ELSE 'NO_USAGE_YET'
                END,
                1, pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(
                    'DAYU_O21_C1_SUCCESS_LIFECYCLE_IMPORT_CANDIDATE_V1','UTF8')),'hex'),
                v_manifest, v_source.sink_key_sha256, v_source.binding_fingerprint,
                v_source.send_authority_fingerprint, c.entry->>'provider_operation_identity_state',
                c.receipt->>'provider_request_id', c.entry->>'provider_operation_identity_sha256',
                dayu_platform.encode_pg_retained_json_value_v1(c.receipt,1),
                c.entry->>'receipt_sha256', (c.receipt->>'occurred_at_utc_us')::numeric
           )
    ) THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='Q32_SOURCE_INTEGRITY';
    END IF;
    SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(r) ORDER BY request_ordinal,lifecycle_ordinal)
    INTO v_expected FROM pg_catalog.jsonb_populate_recordset(
        NULL::dayu_platform.model_provider_request_receipts,p_rows) r;
    SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(r) ORDER BY request_ordinal,lifecycle_ordinal)
    INTO v_actual FROM dayu_platform.model_provider_request_receipts r WHERE tenant_id=p_tenant AND invocation_id=p_invocation AND invocation_version=p_invocation_ver AND intent_sha256=v_intent;
    IF v_actual IS NOT NULL THEN
        IF v_actual IS DISTINCT FROM v_expected THEN
            RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='Q32_READBACK_DRIFT';
        END IF;
        RETURN 0;
    END IF;
    -- 5. 异常块给 INSERT 独立子事务；唯一冲突不留下部分行。
    BEGIN
        INSERT INTO dayu_platform.model_provider_request_receipts (tenant_id, invocation_id, invocation_version, intent_sha256,
    request_ordinal, lifecycle_ordinal, host_lifecycle_state, normalized_lifecycle_code,
    usage_classification, adapter_version, adapter_sha256, host_manifest_root_sha256,
    sink_key_sha256, binding_fingerprint, authority_fingerprint, provider_operation_identity_state,
    provider_operation_id, provider_operation_identity_sha256, raw_receipt_bytes, receipt_sha256,
    occurred_at)
        SELECT tenant_id, invocation_id, invocation_version, intent_sha256,
    request_ordinal, lifecycle_ordinal, host_lifecycle_state, normalized_lifecycle_code,
    usage_classification, adapter_version, adapter_sha256, host_manifest_root_sha256,
    sink_key_sha256, binding_fingerprint, authority_fingerprint, provider_operation_identity_state,
    provider_operation_id, provider_operation_identity_sha256, raw_receipt_bytes, receipt_sha256,
    occurred_at FROM pg_catalog.jsonb_populate_recordset(
            NULL::dayu_platform.model_provider_request_receipts,p_rows);
        GET DIAGNOSTICS v_count = ROW_COUNT;
        -- 6. 逐字段回读含全部 21 列，拒绝触发器改写及缺行。
        SELECT pg_catalog.jsonb_agg(pg_catalog.to_jsonb(r) ORDER BY request_ordinal,lifecycle_ordinal)
        INTO v_actual FROM dayu_platform.model_provider_request_receipts r WHERE tenant_id=p_tenant AND invocation_id=p_invocation AND invocation_version=p_invocation_ver AND intent_sha256=v_intent;
        IF v_count <> pg_catalog.jsonb_array_length(p_rows) OR v_actual IS DISTINCT FROM v_expected THEN
            RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='Q32_READBACK_DRIFT';
        END IF;
    EXCEPTION WHEN unique_violation THEN
        RAISE EXCEPTION USING ERRCODE='23505', MESSAGE='Q32_ROW_CONFLICT';
    END;
    RETURN 1;
END;
$q32$;
ALTER FUNCTION dayu_platform.import_provider_lifecycle_receipts_v1(uuid,uuid,bigint,bytea,jsonb)
    OWNER TO dayu_platform_function_owner;
GRANT INSERT (tenant_id, invocation_id, invocation_version, intent_sha256,
    request_ordinal, lifecycle_ordinal, host_lifecycle_state, normalized_lifecycle_code,
    usage_classification, adapter_version, adapter_sha256, host_manifest_root_sha256,
    sink_key_sha256, binding_fingerprint, authority_fingerprint, provider_operation_identity_state,
    provider_operation_id, provider_operation_identity_sha256, raw_receipt_bytes, receipt_sha256,
    occurred_at) ON dayu_platform.model_provider_request_receipts
    TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform.import_provider_lifecycle_receipts_v1(uuid,uuid,bigint,bytea,jsonb)
    FROM PUBLIC, dayu_platform_app, dayu_platform_audit, dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.import_provider_lifecycle_receipts_v1(uuid,uuid,bigint,bytea,jsonb)
    TO dayu_platform_app;

-- Python 解码与持久证据比对的实际读取列；不覆盖未来新增列。
GRANT SELECT (
    authority_sink_key_sha256, binding_fingerprint, correlation_id, intent_sha256,
    invocation_id, invocation_version, job_run_id, original_invocation_attempt_fence,
    original_invocation_attempt_id, original_invocation_attempt_token_sha256, reserved_host_run_id, role,
    row_version, send_authority_expires_at, send_authority_fence, send_authority_fingerprint,
    send_authority_id, send_authority_issued_at, send_authority_request_fingerprint, sink_key_sha256,
    start_dispatch_version, state, tenant_id)
    ON dayu_platform.agent_research_invocations TO dayu_platform_app;
GRANT SELECT (
    id, job_run_id, original_invocation_attempt_fence, original_invocation_attempt_id,
    original_invocation_attempt_token_sha256, reserved_host_run_id, send_authority_expires_at, send_authority_fence,
    send_authority_fingerprint, send_authority_id, send_authority_issued_at, send_authority_request_fingerprint,
    send_authority_state, sink_key_sha256, start_dispatch_version, tenant_id)
    ON dayu_platform.agent_run_correlations TO dayu_platform_app;
GRANT SELECT (
    event_bytes, event_kind, event_ordinal, event_sha256,
    intent_sha256, invocation_id, invocation_version, occurred_at,
    tenant_id)
    ON dayu_platform.agent_research_invocation_events TO dayu_platform_app;
GRANT SELECT (
    intent_sha256, invocation_id, invocation_version, tenant_id,
    usage_observation_sha256)
    ON dayu_platform.agent_research_invocation_results TO dayu_platform_app;
GRANT SELECT (
    committed_at, completing_attempt_fence, completing_attempt_id, completing_attempt_token_sha256,
    correlation_id, envelope_bytes, envelope_sha256, host_outcome,
    job_run_id, original_invocation_attempt_fence, original_invocation_attempt_id, original_invocation_attempt_token_sha256,
    reserved_host_run_id, result_document_bytes, result_document_sha256, result_schema_name,
    result_schema_version, sink_key_sha256, tenant_id)
    ON dayu_platform.agent_run_outcome_commits TO dayu_platform_app;
