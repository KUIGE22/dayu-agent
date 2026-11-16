-- 共享已审阅的 Q02 原始市场记录及精确来源闭包；审核范围由外层读取器绑定。
CREATE FUNCTION dayu_platform._read_o16_reviewed_market_document_v1(
    p_tenant uuid,p_artifact json,p_market_bytes_sha character,p_roster_sha character,p_snapshot_at timestamptz
) RETURNS TABLE (document json,receipt json)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    market record;
    roster json[];
    observed_roster jsonb;
    invalid constant text:='O16_R21_MARKET_ARTIFACT_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR p_tenant IS NULL
       OR p_tenant::text IS DISTINCT FROM current_setting('app.tenant_id',true) OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    PERFORM dayu_platform._rr_t_sealedartifactidentityv1_f2d51428(p_artifact);
    SELECT a.inline_bytes,a.producer_receipt_bytes,a.sealed_at,a.media_type,a.content_mode INTO STRICT market
    FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256,a.schema_name,a.schema_version,
           a.producer_receipt_schema_name,a.producer_receipt_schema_version,a.producer_receipt_sha256)
        =(p_tenant,(p_artifact->>'artifact_id')::uuid,(p_artifact->>'artifact_version')::bigint,
          p_artifact->>'artifact_content_sha256','investment.market-price-input',1,
          p_artifact->>'producer_receipt_schema_name',(p_artifact->>'producer_receipt_schema_version')::integer,
          p_artifact->>'producer_receipt_sha256')
      AND (p_artifact->>'tenant_id',p_artifact->>'schema_name',p_artifact->>'schema_version')
        =(p_tenant::text,'investment.market-price-input','1')
      AND a.content_mode='INLINE' AND a.media_type='application/json' AND a.state='SEALED'
      AND a.sealed_at<=p_snapshot_at;
    document:=dayu_platform.parse_pg_retained_canonical_document_v1(market.inline_bytes);
    receipt:=dayu_platform.check_pg_retained_original_receipt_v1(json_build_object(
        'source',p_artifact,'producer_receipt_bytes_hex',encode(market.producer_receipt_bytes,'hex'),
        'media_type',market.media_type,'content_mode',market.content_mode));
    roster:=dayu_platform.sources_pg_retained_market_price_input_v1(document,p_artifact,receipt);
    IF encode(sha256(market.inline_bytes),'hex') IS DISTINCT FROM p_market_bytes_sha::text
       OR dayu_platform.hash_pg_retained_candidate_business_content_v1(p_artifact,document,'INLINE',NULL,roster)
          IS DISTINCT FROM p_artifact->>'artifact_content_sha256'
       OR dayu_platform.encode_pg_retained_json_value_v1(to_json(roster),1) IS DISTINCT FROM
            dayu_platform.encode_pg_retained_json_value_v1(receipt->'source_refs',1)
       OR (document->'coverage'->>'complete_record_count')::bigint IS DISTINCT FROM
            json_array_length(document->'coverage'->'records')::bigint
       OR document->'coverage'->>'complete_records_root_sha256' IS DISTINCT FROM
            dayu_platform._economic_hash_v1_internal('DAYU_STAGED_Q06_R21_COVERAGE_RECORDS_V1',
                dayu_platform.encode_pg_retained_json_value_v1(document->'coverage'->'records',1))::text
       OR ((receipt->>'issued_at')::timestamptz<=market.sealed_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT jsonb_agg(jsonb_build_array(parent.identity,encode(sha256(a.inline_bytes),'hex')) ORDER BY parent.ordinal)
    INTO observed_roster
    FROM unnest(roster) WITH ORDINALITY parent(identity,ordinal)
    JOIN dayu_platform.quant_artifacts a ON (
        a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256,a.schema_name,a.schema_version,
        a.producer_receipt_schema_name,a.producer_receipt_schema_version,a.producer_receipt_sha256
    )=(p_tenant,(parent.identity->>'artifact_id')::uuid,(parent.identity->>'artifact_version')::bigint,
       parent.identity->>'artifact_content_sha256',parent.identity->>'schema_name',
       (parent.identity->>'schema_version')::integer,parent.identity->>'producer_receipt_schema_name',
       (parent.identity->>'producer_receipt_schema_version')::integer,parent.identity->>'producer_receipt_sha256')
    WHERE parent.identity->>'tenant_id'=p_tenant::text AND a.state='SEALED' AND a.content_mode='INLINE'
      AND a.inline_bytes IS NOT NULL AND encode(sha256(a.producer_receipt_bytes),'hex')=a.producer_receipt_sha256::text
      AND a.sealed_at<=market.sealed_at;
    IF jsonb_array_length(observed_roster) IS DISTINCT FROM cardinality(roster)
       OR dayu_platform._economic_hash_v1_internal(
          'DAYU_STAGED_Q06_R21_SOURCE_ROSTER_V1',dayu_platform.encode_pg_retained_json_value_v1(observed_roster::json,1))
          IS DISTINCT FROM p_roster_sha THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_platform._read_o16_reviewed_market_document_v1(uuid,json,character,character,timestamptz)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_o16_reviewed_market_document_v1(uuid,json,character,character,timestamptz)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

-- 独立审核的 Q06 估值选价。Q02 原始记录、Q05/Q03 截点和选择清单均须匹配。
CREATE TABLE dayu_platform.staged_r21_mark_approvals_v1 (
    tenant_id uuid NOT NULL,
    valuation_snapshot_id uuid NOT NULL,
    valuation_snapshot_version bigint NOT NULL,
    valuation_snapshot_sha256 char(64) NOT NULL,
    values_sha256 char(64) NOT NULL CHECK (values_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    market_bytes_sha256 char(64) NOT NULL CHECK (market_bytes_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    source_roster_sha256 char(64) NOT NULL CHECK (source_roster_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    approved_at timestamptz NOT NULL CHECK (isfinite(approved_at)),
    PRIMARY KEY (tenant_id,valuation_snapshot_id,valuation_snapshot_version),
    FOREIGN KEY (tenant_id,valuation_snapshot_id,valuation_snapshot_version,valuation_snapshot_sha256)
        REFERENCES dayu_platform.quant_valuation_snapshots (
            tenant_id,valuation_snapshot_id,valuation_snapshot_version,valuation_snapshot_sha256
        ) MATCH FULL ON UPDATE RESTRICT ON DELETE RESTRICT
);
ALTER TABLE dayu_platform.staged_r21_mark_approvals_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_platform.staged_r21_mark_approvals_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY staged_r21_mark_read_v1 ON dayu_platform.staged_r21_mark_approvals_v1
    FOR SELECT TO dayu_platform_function_owner
    USING (tenant_id::text=current_setting('app.tenant_id',true));
REVOKE ALL ON dayu_platform.staged_r21_mark_approvals_v1
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT SELECT ON dayu_platform.staged_r21_mark_approvals_v1 TO dayu_platform_function_owner;
GRANT SELECT ON dayu_platform.quant_valuation_snapshots TO dayu_platform_function_owner;
GRANT SELECT (sealed_at) ON dayu_platform.quant_input_snapshots,dayu_platform.quant_data_snapshots,
    dayu_platform.quant_market_event_snapshots TO dayu_platform_function_owner;

CREATE TRIGGER staged_r21_mark_no_change_v1 BEFORE UPDATE OR DELETE
ON dayu_platform.staged_r21_mark_approvals_v1
FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER staged_r21_mark_no_truncate_v1 BEFORE TRUNCATE
ON dayu_platform.staged_r21_mark_approvals_v1
FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.staged_r21_mark_approvals_v1 ENABLE ALWAYS TRIGGER staged_r21_mark_no_change_v1;
ALTER TABLE dayu_platform.staged_r21_mark_approvals_v1 ENABLE ALWAYS TRIGGER staged_r21_mark_no_truncate_v1;

CREATE FUNCTION dayu_platform._read_o16_r21_valuation_marks_v1(
    p_tenant uuid,p_unit uuid,p_unit_version bigint,p_unit_sha character
) RETURNS TABLE (
    security_id uuid,mark_price_minor numeric,mark_currency char(3),marked_at timestamptz,
    quote_ordinal bigint,raw_bytes bytea,market_artifact json,valuation_snapshot_sha256 character,
    selected_quote json,market_knowledge json,market_source_refs json
)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    selected record;
    manifest json;
    document json;
    receipt json;
    calendar_document json;
    calendar_day json;
    policy_document json;
    entry json;
    quote json;
    raw json;
    old_security uuid;
    invalid constant text:='O16_R21_VALUATION_SOURCE_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR p_tenant IS NULL
       OR current_setting('app.tenant_id',true) IS DISTINCT FROM p_tenant::text
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin' OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='O16_R21_VALUATION_REQUIRES_REPEATABLE_READ';
    END IF;
    SELECT v.valuation_snapshot_id,v.valuation_snapshot_version,v.valuation_snapshot_sha256,v.values_bytes,
           v.input_snapshot_id,v.input_snapshot_version,v.input_snapshot_sha256,
           v.market_event_snapshot_id,v.market_event_snapshot_version,v.market_event_snapshot_sha256,
           v.currency,v.valuation_method,v.sealed_at,r.values_sha256,r.market_bytes_sha256,r.source_roster_sha256,
           r.approved_at,d.as_of_at,d.cutoff_at,d.calendar_snapshot_sha256,d.timezone_name,p.policy_bytes
      INTO STRICT selected
    FROM dayu_platform.quant_experiment_units u
    JOIN dayu_platform.quant_valuation_snapshots v USING
         (tenant_id,valuation_snapshot_id,valuation_snapshot_version,valuation_snapshot_sha256,
          input_snapshot_id,input_snapshot_version,input_snapshot_sha256,
          market_event_snapshot_id,market_event_snapshot_version,market_event_snapshot_sha256)
    JOIN dayu_platform.staged_r21_mark_approvals_v1 r USING
         (tenant_id,valuation_snapshot_id,valuation_snapshot_version,valuation_snapshot_sha256)
    JOIN dayu_platform.quant_input_snapshots i USING
         (tenant_id,input_snapshot_id,input_snapshot_version,input_snapshot_sha256,
          market_event_snapshot_id,market_event_snapshot_version,market_event_snapshot_sha256)
    JOIN dayu_platform.quant_data_snapshots d USING (tenant_id,data_snapshot_id,data_snapshot_version,data_snapshot_sha256)
    JOIN dayu_platform.quant_market_event_snapshots m USING
         (tenant_id,market_event_snapshot_id,market_event_snapshot_version,market_event_snapshot_sha256)
    JOIN dayu_platform.quant_policy_snapshots p
      ON (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
       = (u.tenant_id,u.policy_snapshot_id,u.policy_snapshot_version,u.policy_snapshot_sha256)
    JOIN dayu_o08_policy_source.seal_receipts_v1 s
      ON (s.tenant_id,s.policy_snapshot_id,s.policy_snapshot_version,s.policy_snapshot_sha256)
       = (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
     AND s.sealed_policy IS NOT DISTINCT FROM p
    WHERE (u.tenant_id,u.unit_id,u.unit_version,u.unit_sha256)=(p_tenant,p_unit,p_unit_version,p_unit_sha)
      AND ((u.unit_state,u.eligibility_result)=('ELIGIBLE','ELIGIBLE')
           OR (u.unit_state,u.eligibility_result,u.ineligible_reason)
               =('INELIGIBLE','INELIGIBLE','REFERENCE_QUOTE_MISSING'))
      AND v.state='SEALED' AND v.row_version=1 AND v.valuation_method='REVIEWED_R21_MARK_V1'
      AND i.state='SEALED' AND d.state='SEALED' AND m.state='SEALED'
      AND GREATEST(i.sealed_at,d.sealed_at,m.sealed_at)<=v.sealed_at AND v.sealed_at<=r.approved_at
      AND (m.as_of_at,m.cutoff_at,m.calendar_snapshot_sha256)=(d.as_of_at,d.cutoff_at,d.calendar_snapshot_sha256)
      AND p.state='SEALED' AND p.currency=v.currency AND p.sealed_at<=v.sealed_at;

    IF octet_length(selected.values_bytes) NOT BETWEEN 1 AND 65536
       OR encode(sha256(selected.values_bytes),'hex') IS DISTINCT FROM selected.values_sha256::text
       OR selected.valuation_snapshot_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_STAGED_Q06_R21_MARK_V1',dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
                p_tenant,selected.valuation_snapshot_id,selected.valuation_snapshot_version,
                selected.input_snapshot_id,selected.input_snapshot_version,selected.input_snapshot_sha256,
                selected.market_event_snapshot_id,selected.market_event_snapshot_version,selected.market_event_snapshot_sha256,
                selected.valuation_method,selected.currency,selected.values_sha256),1)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    manifest:=dayu_platform.parse_pg_retained_canonical_document_v1(selected.values_bytes);
    IF manifest::jsonb-ARRAY['market_artifact','marks'] IS DISTINCT FROM
          '{"schema_name":"investment.staged-r21-mark-selection","schema_version":1}'::jsonb
       OR json_typeof(manifest->'marks') IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    market_artifact:=manifest->'market_artifact';
    SELECT source.document,source.receipt INTO STRICT document,receipt
    FROM dayu_platform._read_o16_reviewed_market_document_v1(
        p_tenant,market_artifact,selected.market_bytes_sha256,selected.source_roster_sha256,selected.sealed_at) source;
    policy_document:=dayu_platform.parse_pg_retained_canonical_document_v1(selected.policy_bytes);
    IF document->'knowledge'->>'timezone_name' IS DISTINCT FROM selected.timezone_name
       OR document->'knowledge'->'calendar'->>'artifact_content_sha256' IS DISTINCT FROM selected.calendar_snapshot_sha256::text
       OR (document->'knowledge'->>'as_of_at')::timestamptz IS DISTINCT FROM selected.as_of_at
       OR (document->'knowledge'->>'cutoff_at')::timestamptz IS DISTINCT FROM selected.cutoff_at
       OR (document->'knowledge')::jsonb IS DISTINCT FROM (policy_document->'knowledge')::jsonb THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT dayu_platform.parse_pg_retained_canonical_document_v1(a.inline_bytes) INTO STRICT calendar_document
    FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256,a.producer_receipt_sha256)
      = (p_tenant,(document->'knowledge'->'calendar'->>'artifact_id')::uuid,
         (document->'knowledge'->'calendar'->>'artifact_version')::bigint,
         selected.calendar_snapshot_sha256,document->'knowledge'->'calendar'->>'producer_receipt_sha256')
      AND a.schema_name='investment.shadow-market-calendar' AND a.schema_version=1
      AND a.state='SEALED' AND encode(sha256(a.inline_bytes),'hex')=a.artifact_content_sha256::text;
    IF calendar_document::jsonb-'days' IS DISTINCT FROM jsonb_build_object(
            'schema','investment.shadow-market-calendar.v1','timezone',selected.timezone_name)
       OR json_typeof(calendar_document->'days') IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    valuation_snapshot_sha256:=selected.valuation_snapshot_sha256;
    mark_currency:=selected.currency;
    FOR entry IN SELECT e.value FROM json_array_elements(manifest->'marks') e LOOP
        security_id:=(entry->>'security_id')::uuid;
        quote_ordinal:=(entry->>'quote_ordinal')::bigint;
        SELECT q.value INTO STRICT quote FROM json_array_elements(document->'quotes') q
        WHERE q.value->>'security_id'=security_id::text AND q.value->>'purpose'='MARK'
          AND (q.value->>'ordinal')::bigint=quote_ordinal;
        marked_at:=(quote->>'event_at')::timestamptz;
        mark_price_minor:=(quote->>'price_minor')::numeric;
        raw:=quote->'source_record'->'raw_record';
        SELECT c.value INTO STRICT calendar_day
        FROM json_array_elements(calendar_document->'days') WITH ORDINALITY c(value,ordinal)
        WHERE c.ordinal-1=(quote->'calendar_session'->>'record_ordinal')::bigint;
        IF (old_security IS NOT NULL AND old_security>=security_id)
           OR entry::jsonb IS DISTINCT FROM jsonb_build_object(
               'security_id',security_id,'quote_ordinal',quote_ordinal,'raw_sha256',raw->>'raw_sha256')
           OR (mark_price_minor>=0 AND mark_price_minor=trunc(mark_price_minor)
               AND (quote->'currency_unit')::jsonb=(policy_document->'currency_unit')::jsonb
               AND quote->'quantity_unit'->>'security_id'=security_id::text
               AND (quote->'quantity_unit'->>'integer_unit_multiplier')::numeric=1
               AND (quote->>'published_at')::timestamptz BETWEEN marked_at AND selected.cutoff_at
               AND (quote->>'published_at')::timestamptz<=(receipt->>'issued_at')::timestamptz
               AND 1=(SELECT count(*) FROM json_array_elements(document->'coverage'->'securities') c
                      WHERE c.value->>'security_id'=security_id::text)
               AND EXISTS (SELECT 1 FROM json_array_elements(document->'coverage'->'time_ranges') r
                           WHERE marked_at BETWEEN (r.value->>'start')::timestamptz AND (r.value->>'end')::timestamptz)
               AND extract(epoch FROM selected.as_of_at-marked_at)*1000000<=
                    (policy_document->>'mark_max_age_microseconds')::bigint
               AND 1=(SELECT count(*) FROM json_array_elements(document->'coverage'->'records') r
                      WHERE r.value::jsonb=(quote->'source_record')::jsonb)) IS NOT TRUE
           OR (quote->'calendar_session'->'source')::jsonb IS DISTINCT FROM (document->'knowledge'->'calendar')::jsonb
           OR calendar_day->>'market_date' IS DISTINCT FROM quote->'calendar_session'->>'calendar_session_id'
           OR calendar_day->>'market_date' IS DISTINCT FROM
                to_char(marked_at AT TIME ZONE selected.timezone_name,'YYYY-MM-DD')
           OR (((dayu_platform.knowledge_timestamp_json_v1(marked_at)::jsonb)#>>'{}')::numeric >=
                (calendar_day->>'open_pg_us')::numeric) IS NOT TRUE
           OR (quote->'source_record'->'source_record_schema')::jsonb IS DISTINCT FROM
               '{"schema_name":"investment.staged-r21-mark-record","schema_version":1}'::jsonb
           OR raw->>'kind' IS DISTINCT FROM 'INLINE' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        raw_bytes:=dayu_platform.decode_pg_retained_canonical_base64_v1(raw->>'bytes_base64');
        IF octet_length(raw_bytes) IS DISTINCT FROM (raw->>'byte_length')::bigint
           OR encode(sha256(raw_bytes),'hex') IS DISTINCT FROM raw->>'raw_sha256'
           OR dayu_platform.parse_pg_retained_canonical_document_v1(raw_bytes)::jsonb IS DISTINCT FROM
               jsonb_build_object('security_id',security_id,'currency',mark_currency,'price_minor',mark_price_minor,
                                  'event_at',quote->>'event_at','published_at',quote->>'published_at') THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        old_security:=security_id;
        selected_quote:=quote;
        market_knowledge:=document->'knowledge';
        market_source_refs:=receipt->'source_refs';
        RETURN NEXT;
    END LOOP;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN check_violation THEN
    IF SQLERRM<>'O16_R21_MARKET_ARTIFACT_INVALID' THEN RAISE; END IF;
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._read_o16_r21_valuation_marks_v1(uuid,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_o16_r21_valuation_marks_v1(uuid,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
