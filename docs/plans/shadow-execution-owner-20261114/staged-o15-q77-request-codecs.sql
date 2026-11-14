-- 代 0 Q77 私有候选。Job 指纹与既有 Python 算法逐字节一致。
-- 回执 UUID 与内容域是本候选的新定义；不重算冻结 Q21 的业务请求身份。
CREATE FUNCTION dayu_platform._stage_o15_job_utc_isoformat_v1(p_value timestamptz)
RETURNS text LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER CALLED ON NULL INPUT
SET search_path=pg_catalog,dayu_platform SET TimeZone='UTC' AS $body$
DECLARE utc_value timestamp;
BEGIN
    IF p_value IS NULL OR NOT pg_catalog.isfinite(p_value) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_JOB_REQUEST_IDENTITY_MISMATCH';
    END IF;
    utc_value := p_value AT TIME ZONE 'UTC';
    IF EXTRACT(YEAR FROM utc_value) NOT BETWEEN 1 AND 9999 THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_JOB_REQUEST_IDENTITY_MISMATCH';
    END IF;
    RETURN pg_catalog.to_char(utc_value,'YYYY-MM-DD"T"HH24:MI:SS')
        || CASE WHEN EXTRACT(MICROSECONDS FROM utc_value)::bigint % 1000000 <> 0
                THEN pg_catalog.to_char(utc_value,'.US') ELSE '' END || '+00:00';
END;
$body$;

CREATE FUNCTION dayu_platform._stage_o15_job_request_fingerprint_v1(p dayu_platform.settlement_job_request_receipts)
RETURNS character(64) LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER CALLED ON NULL INPUT
SET search_path=pg_catalog,dayu_platform SET TimeZone='UTC' AS $body$
DECLARE document json; invalid_key boolean; material bytea;
BEGIN
    IF ROW(p.job_type,p.payload_schema_name,p.payload_schema_version,p.max_attempts,p.retry_base_seconds,
           p.retry_max_seconds,p.lease_duration_seconds,p.canonical_job_document_schema_name,
           p.canonical_job_document_schema_version)
        IS DISTINCT FROM ROW('SHADOW_T1_SETTLEMENT','investment.shadow-settlement-continuation',1,1,30,30,900,
                            'investment.shadow-settlement-continuation',1)
       OR (p.original_available_at<p.deadline_at AND pg_catalog.octet_length(p.payload_bytes) BETWEEN 1 AND 65536
           AND pg_catalog.encode(pg_catalog.sha256(p.payload_bytes),'hex')=p.payload_sha256) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_JOB_REQUEST_IDENTITY_MISMATCH';
    END IF;

    document := dayu_platform.parse_pg_retained_canonical_document_v1(p.payload_bytes);
    WITH RECURSIVE members(value, has_sensitive_key) AS (
        SELECT document, false
        UNION ALL
        SELECT next_member.value, next_member.has_sensitive_key
        FROM members m CROSS JOIN LATERAL (
            SELECT k.value, pg_catalog.translate(k.key,'ABCDEFGHIJKLMNOPQRSTUVWXYZK','abcdefghijklmnopqrstuvwxyzk')
                           COLLATE pg_catalog."C" IN ('password','secret','token','authorization','cookie','api_key')
            FROM pg_catalog.json_each(CASE WHEN pg_catalog.json_typeof(m.value)='object' THEN m.value ELSE '{}'::json END) k
            UNION ALL
            SELECT a.value, false
            FROM pg_catalog.json_array_elements(
                CASE WHEN pg_catalog.json_typeof(m.value)='array' THEN m.value ELSE '[]'::json END
            ) a
        ) next_member(value, has_sensitive_key)
    )
    SELECT COALESCE(pg_catalog.bool_or(has_sensitive_key),false) INTO invalid_key FROM members;
    IF invalid_key OR pg_catalog.json_typeof(document)<>'object' THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_JOB_REQUEST_IDENTITY_MISMATCH';
    END IF;

    material := dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_object(
        'job_type',p.job_type,'payload_schema_name',p.payload_schema_name,'payload_schema_version',p.payload_schema_version,
        'max_attempts',p.max_attempts,'retry_base_seconds',p.retry_base_seconds,'retry_max_seconds',p.retry_max_seconds,
        'lease_duration_seconds',p.lease_duration_seconds,'request_payload_schema_name',p.canonical_job_document_schema_name,
        'request_payload_schema_version',p.canonical_job_document_schema_version,'request_payload_sha256',p.payload_sha256::text,
        'available_at',dayu_platform._stage_o15_job_utc_isoformat_v1(p.original_available_at),
        'deadline_at',dayu_platform._stage_o15_job_utc_isoformat_v1(p.deadline_at)
    ),1);
    RETURN pg_catalog.encode(pg_catalog.sha256(material),'hex')::character(64);
END;
$body$;

CREATE FUNCTION dayu_platform._stage_o15_q77_seal_v1(p dayu_platform.settlement_job_request_receipts)
RETURNS dayu_platform.settlement_job_request_receipts
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER CALLED ON NULL INPUT
SET search_path=pg_catalog,dayu_platform SET TimeZone='UTC' AS $body$
DECLARE material bytea; id_source bytea; content json;
    -- Python str.strip() 识别的 29 个空白码点，包括控制区和非 ASCII 空格。
    whitespace constant text := U&'\0009\000A\000B\000C\000D\001C\001D\001E\001F\0020\0085\00A0\1680'
        || U&'\2000\2001\2002\2003\2004\2005\2006\2007\2008\2009\200A\2028\2029\202F\205F\3000';
BEGIN
    IF p.request_receipt_id IS NOT NULL OR p.request_receipt_sha256 IS NOT NULL
       OR p.request_receipt_version IS DISTINCT FROM 1 OR p.tenant_id IS NULL OR p.job_run_id IS NULL
       OR p.job_definition_id IS NULL OR p.created_at IS NULL OR p.request_identity_sha256 IS NULL
       OR p.idempotency_key IS NULL OR p.idempotency_key='' OR p.idempotency_key IS NOT NFC NORMALIZED
       OR pg_catalog.btrim(p.idempotency_key,whitespace)<>p.idempotency_key
       OR p.request_identity_sha256 COLLATE pg_catalog."C" !~ '^[0-9a-f]{64}$'
       OR p.request_fingerprint IS DISTINCT FROM dayu_platform._stage_o15_job_request_fingerprint_v1(p) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_JOB_REQUEST_IDENTITY_MISMATCH';
    END IF;

    id_source := pg_catalog.convert_to('DAYU_STAGED_O15_Q77_RECEIPT_ID_V1','UTF8') || pg_catalog.decode('00','hex')
        || pg_catalog.uuid_send(p.tenant_id) || pg_catalog.uuid_send(p.job_run_id)
        || pg_catalog.decode(p.request_identity_sha256::text,'hex') || pg_catalog.int8send(p.request_receipt_version);
    p.request_receipt_id := dayu_platform._economic_uuid_v1_internal(id_source);
    content := pg_catalog.json_build_object(
        'tenant_id',p.tenant_id,'job_run_id',p.job_run_id,'job_definition_id',p.job_definition_id,
        'job_type',p.job_type,'payload_schema_name',p.payload_schema_name,'payload_schema_version',p.payload_schema_version,
        'max_attempts',p.max_attempts,'retry_base_seconds',p.retry_base_seconds,'retry_max_seconds',p.retry_max_seconds,
        'lease_duration_seconds',p.lease_duration_seconds,'idempotency_key',p.idempotency_key,
        'canonical_job_document_schema_name',p.canonical_job_document_schema_name,
        'canonical_job_document_schema_version',p.canonical_job_document_schema_version,
        'payload_bytes_hex','','payload_sha256',p.payload_sha256::text,
        'original_available_at',dayu_platform._stage_o15_job_utc_isoformat_v1(p.original_available_at),
        'deadline_at',dayu_platform._stage_o15_job_utc_isoformat_v1(p.deadline_at),
        'request_fingerprint',p.request_fingerprint::text,'request_identity_sha256',p.request_identity_sha256::text,
        'request_receipt_id',p.request_receipt_id,'request_receipt_version',p.request_receipt_version,
        'created_at',dayu_platform._stage_o15_job_utc_isoformat_v1(p.created_at)
    );
    -- Hex 只含 ASCII 十六进制字符。替换唯一空字段，保持同一规范原像并避免逐字重编码长字符串。
    material := pg_catalog.convert_to('DAYU_STAGED_O15_Q77_RECEIPT_CONTENT_V1','UTF8') || pg_catalog.decode('00','hex')
        || pg_catalog.convert_to(pg_catalog.replace(
            pg_catalog.convert_from(dayu_platform.encode_pg_retained_json_value_v1(content,1),'UTF8'),
            '"payload_bytes_hex":""',
            '"payload_bytes_hex":"' || pg_catalog.encode(p.payload_bytes,'hex') || '"'
        ),'UTF8');
    p.request_receipt_sha256 := pg_catalog.encode(pg_catalog.sha256(material),'hex');
    RETURN p;
END;
$body$;

ALTER FUNCTION dayu_platform._stage_o15_job_utc_isoformat_v1(timestamptz) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._stage_o15_job_request_fingerprint_v1(dayu_platform.settlement_job_request_receipts) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._stage_o15_q77_seal_v1(dayu_platform.settlement_job_request_receipts) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._stage_o15_job_utc_isoformat_v1(timestamptz),
    dayu_platform._stage_o15_job_request_fingerprint_v1(dayu_platform.settlement_job_request_receipts),
    dayu_platform._stage_o15_q77_seal_v1(dayu_platform.settlement_job_request_receipts)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
