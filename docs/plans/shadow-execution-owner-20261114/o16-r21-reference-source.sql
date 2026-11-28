-- Q03 参考价独立审核。完整交易日期清单决定上一个已收盘时段。
CREATE TABLE dayu_platform.staged_r21_reference_approvals_v1 (
    tenant_id uuid NOT NULL,
    data_snapshot_id uuid NOT NULL,
    data_snapshot_version bigint NOT NULL,
    data_snapshot_sha256 char(64) NOT NULL,
    manifest_sha256 char(64) NOT NULL CHECK (manifest_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    market_bytes_sha256 char(64) NOT NULL CHECK (market_bytes_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    source_roster_sha256 char(64) NOT NULL CHECK (source_roster_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    approved_at timestamptz NOT NULL CHECK (isfinite(approved_at)),
    PRIMARY KEY (tenant_id,data_snapshot_id,data_snapshot_version),
    FOREIGN KEY (tenant_id,data_snapshot_id,data_snapshot_version,data_snapshot_sha256)
        REFERENCES dayu_platform.quant_data_snapshots(tenant_id,data_snapshot_id,data_snapshot_version,data_snapshot_sha256)
        MATCH FULL ON UPDATE RESTRICT ON DELETE RESTRICT
);
ALTER TABLE dayu_platform.staged_r21_reference_approvals_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_platform.staged_r21_reference_approvals_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY staged_r21_reference_read_v1 ON dayu_platform.staged_r21_reference_approvals_v1
FOR SELECT TO dayu_platform_function_owner USING (tenant_id::text=current_setting('app.tenant_id',true));
REVOKE ALL ON dayu_platform.staged_r21_reference_approvals_v1
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT SELECT ON dayu_platform.staged_r21_reference_approvals_v1 TO dayu_platform_function_owner;
GRANT SELECT (manifest_bytes) ON dayu_platform.quant_data_snapshots TO dayu_platform_function_owner;

CREATE TRIGGER staged_r21_reference_no_change_v1 BEFORE UPDATE OR DELETE
ON dayu_platform.staged_r21_reference_approvals_v1
FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER staged_r21_reference_no_truncate_v1 BEFORE TRUNCATE
ON dayu_platform.staged_r21_reference_approvals_v1
FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.staged_r21_reference_approvals_v1 ENABLE ALWAYS TRIGGER staged_r21_reference_no_change_v1;
ALTER TABLE dayu_platform.staged_r21_reference_approvals_v1 ENABLE ALWAYS TRIGGER staged_r21_reference_no_truncate_v1;

CREATE FUNCTION dayu_platform._read_o16_r21_prior_close_v1(
    p_tenant uuid,p_unit uuid,p_unit_version bigint,p_unit_sha character,p_slot uuid
) RETURNS TABLE (
    security_id uuid,reference_price_minor numeric,reference_currency char(3),reference_at timestamptz,
    calendar_session_ordinal integer,raw_bytes bytea,market_artifact json,session_schedule_artifact json,
    data_snapshot_sha256 character,
    selected_quote json,market_knowledge json,market_source_refs json,reference_observation json
)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    selected record;
    manifest json;
    document json;
    receipt json;
    policy_document json;
    calendar_artifact json;
    native_calendar json;
    schedule json;
    expected_days jsonb;
    calendar_day json;
    open_at timestamptz;
    close_at timestamptz;
    current_date_key date;
    previous_date_key date;
    first_date_key date;
    previous_close_at timestamptz;
    open_count integer:=0;
    found_later_session boolean:=false;
    quote json;
    candidates json[];
    coverage json;
    assertion json;
    covered_record json;
    record_bytes bytea;
    expected_record json;
    absent_branch boolean;
    raw json;
    instrument_artifact json;
    instrument_document json;
    published_at timestamptz;
    window_start timestamptz;
    window_end timestamptz;
    invalid constant text:='O16_R21_REFERENCE_SOURCE_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR p_tenant IS NULL
       OR current_setting('app.tenant_id',true) IS DISTINCT FROM p_tenant::text
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin' OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='O16_R21_REFERENCE_REQUIRES_REPEATABLE_READ';
    END IF;
    SELECT d.data_snapshot_sha256,d.artifact_id,d.artifact_version,d.artifact_content_sha256,d.manifest_bytes,
           d.as_of_at,d.cutoff_at,d.calendar_snapshot_sha256,d.timezone_name,d.sealed_at,
           a.manifest_sha256,a.market_bytes_sha256,a.source_roster_sha256,
           u.security_id,p.currency,p.policy_bytes,s.execution_window_id,
           u.eligibility_result,u.ineligible_reason,u.eligibility_policy_version,u.eligibility_policy_sha256,
           u.eligibility_input_sha256,u.eligibility_receipt_id,u.eligibility_receipt_version,u.eligibility_receipt_sha256
    INTO STRICT selected
    FROM dayu_platform.quant_experiment_units u
    LEFT JOIN dayu_platform.quant_decision_slots s ON
        (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
         s.decision_batch_id,s.decision_batch_version,s.decision_batch_sha256,
         s.unit_id,s.unit_version,s.unit_sha256,s.candidate_id,s.security_id,s.decision_slot_id)
        =(u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
          u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256,
          u.unit_id,u.unit_version,u.unit_sha256,u.candidate_id,u.security_id,p_slot)
    JOIN dayu_platform.quant_input_snapshots i ON
        (i.tenant_id,i.input_snapshot_id,i.input_snapshot_version,i.input_snapshot_sha256,
         i.market_event_snapshot_id,i.market_event_snapshot_version,i.market_event_snapshot_sha256)
        =(u.tenant_id,u.input_snapshot_id,u.input_snapshot_version,u.input_snapshot_sha256,
          u.market_event_snapshot_id,u.market_event_snapshot_version,u.market_event_snapshot_sha256)
    JOIN dayu_platform.quant_data_snapshots d ON
        (d.tenant_id,d.data_snapshot_id,d.data_snapshot_version,d.data_snapshot_sha256)
        =(i.tenant_id,i.data_snapshot_id,i.data_snapshot_version,i.data_snapshot_sha256)
    JOIN dayu_platform.staged_r21_reference_approvals_v1 a ON
        (a.tenant_id,a.data_snapshot_id,a.data_snapshot_version,a.data_snapshot_sha256)
        =(d.tenant_id,d.data_snapshot_id,d.data_snapshot_version,d.data_snapshot_sha256)
    JOIN dayu_platform.quant_policy_snapshots p
      ON (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
       = (u.tenant_id,u.policy_snapshot_id,u.policy_snapshot_version,u.policy_snapshot_sha256)
    JOIN dayu_o08_policy_source.seal_receipts_v1 sealed
      ON (sealed.tenant_id,sealed.policy_snapshot_id,sealed.policy_snapshot_version,sealed.policy_snapshot_sha256)
       = (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
     AND sealed.sealed_policy IS NOT DISTINCT FROM p
    WHERE (u.tenant_id,u.unit_id,u.unit_version,u.unit_sha256)=(p_tenant,p_unit,p_unit_version,p_unit_sha)
      AND (
          (p_slot IS NOT NULL AND s.arm_code IN ('Q0','A1','A2')
           AND u.unit_state='ELIGIBLE' AND u.eligibility_result='ELIGIBLE')
          OR (p_slot IS NULL AND
              (u.unit_state,u.eligibility_result,u.row_version,u.last_transition_source_kind,u.ineligible_reason)
                =('INELIGIBLE','INELIGIBLE',1,'ELIGIBILITY_RESOLUTION','REFERENCE_QUOTE_MISSING')
              AND num_nonnulls(u.eligibility_policy_version,u.eligibility_policy_sha256,u.eligibility_input_sha256,
                               u.eligibility_receipt_id,u.eligibility_receipt_version,u.eligibility_receipt_sha256)=6
              AND NOT EXISTS (SELECT 1 FROM dayu_platform.quant_decision_slots other
                  WHERE (other.tenant_id,other.unit_id,other.unit_version,other.unit_sha256)
                       =(u.tenant_id,u.unit_id,u.unit_version,u.unit_sha256)))
      )
      AND d.state='SEALED' AND i.state='SEALED' AND p.state='SEALED'
      AND d.sealed_at<=i.sealed_at AND d.sealed_at<=a.approved_at AND p.sealed_at<=i.sealed_at;

    IF octet_length(selected.manifest_bytes) NOT BETWEEN 1 AND 65536
       OR encode(sha256(selected.manifest_bytes),'hex') IS DISTINCT FROM selected.manifest_sha256::text THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    absent_branch:=p_slot IS NULL;
    manifest:=dayu_platform.parse_pg_retained_canonical_document_v1(selected.manifest_bytes);
    IF manifest::jsonb-ARRAY['market_artifact','close_calendar'] IS DISTINCT FROM
        '{"schema_name":"investment.staged-r21-reference-selection","schema_version":1}'::jsonb THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    market_artifact:=manifest->'market_artifact';
    session_schedule_artifact:=manifest->'close_calendar';
    IF ROW((market_artifact->>'artifact_id')::uuid,(market_artifact->>'artifact_version')::bigint,
           market_artifact->>'artifact_content_sha256') IS DISTINCT FROM
       ROW(selected.artifact_id,selected.artifact_version,selected.artifact_content_sha256::text) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT source.document,source.receipt INTO STRICT document,receipt
    FROM dayu_platform._read_o16_reviewed_market_document_v1(
        p_tenant,market_artifact,selected.market_bytes_sha256,selected.source_roster_sha256,selected.sealed_at) source;
    policy_document:=dayu_platform.parse_pg_retained_canonical_document_v1(selected.policy_bytes);
    calendar_artifact:=document->'knowledge'->'calendar';
    window_start:=(policy_document->'knowledge'->'window'->>'window_start')::timestamptz;
    window_end:=(policy_document->'knowledge'->'window'->>'window_end')::timestamptz;
    IF (document->'knowledge')::jsonb IS DISTINCT FROM (policy_document->'knowledge')::jsonb
       OR (NOT absent_branch AND
           (document->'knowledge'->'window'->>'execution_window_id')::uuid IS DISTINCT FROM selected.execution_window_id)
       OR document->'knowledge'->>'timezone_name' IS DISTINCT FROM selected.timezone_name
       OR calendar_artifact->>'artifact_content_sha256' IS DISTINCT FROM selected.calendar_snapshot_sha256::text
       OR (document->'knowledge'->>'as_of_at')::timestamptz IS DISTINCT FROM selected.as_of_at
       OR (document->'knowledge'->>'cutoff_at')::timestamptz IS DISTINCT FROM selected.cutoff_at
       OR (selected.cutoff_at<=selected.as_of_at AND selected.as_of_at<=window_start AND window_start<window_end) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- 已审核的开闭市日完整投影须与 O08 原生日历匹配。
    SELECT dayu_platform.parse_pg_retained_canonical_document_v1(a.inline_bytes) INTO STRICT native_calendar
    FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256,a.producer_receipt_sha256)
       =(p_tenant,(calendar_artifact->>'artifact_id')::uuid,(calendar_artifact->>'artifact_version')::bigint,
         selected.calendar_snapshot_sha256,calendar_artifact->>'producer_receipt_sha256')
      AND a.state='SEALED' AND a.schema_name='investment.shadow-market-calendar' AND a.schema_version=1
      AND encode(sha256(a.inline_bytes),'hex')=a.artifact_content_sha256::text;
    IF native_calendar::jsonb-'days' IS DISTINCT FROM jsonb_build_object(
            'schema','investment.shadow-market-calendar.v1','timezone',selected.timezone_name)
       OR json_typeof(native_calendar->'days') IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._rr_t_sealedartifactidentityv1_f2d51428(session_schedule_artifact);
    SELECT dayu_platform.parse_pg_retained_canonical_document_v1(a.inline_bytes) INTO STRICT schedule
    FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256,
           a.producer_receipt_schema_name,a.producer_receipt_schema_version,a.producer_receipt_sha256)
       =(p_tenant,(session_schedule_artifact->>'artifact_id')::uuid,(session_schedule_artifact->>'artifact_version')::bigint,
         session_schedule_artifact->>'artifact_content_sha256',session_schedule_artifact->>'producer_receipt_schema_name',
         (session_schedule_artifact->>'producer_receipt_schema_version')::integer,
         session_schedule_artifact->>'producer_receipt_sha256')
      AND session_schedule_artifact->>'tenant_id'=p_tenant::text
      AND session_schedule_artifact->>'schema_name'='investment.staged-r21-close-calendar'
      AND session_schedule_artifact->>'schema_version'='1'
      AND a.state='SEALED' AND a.content_mode='INLINE' AND a.media_type='application/json'
      AND a.schema_name='investment.staged-r21-close-calendar' AND a.schema_version=1
      AND a.sealed_at<=selected.sealed_at AND octet_length(a.inline_bytes) BETWEEN 1 AND 131072
      AND encode(sha256(a.inline_bytes),'hex')=a.artifact_content_sha256::text
      AND encode(sha256(a.producer_receipt_bytes),'hex')=a.producer_receipt_sha256::text;
    IF schedule::jsonb-'days' IS DISTINCT FROM jsonb_build_object(
           'schema_name','investment.staged-r21-close-calendar','schema_version',1,
           'calendar',calendar_artifact,'timezone_name',selected.timezone_name)
       OR json_typeof(schedule->'days') IS DISTINCT FROM 'array'
       OR json_array_length(schedule->'days') NOT BETWEEN 2 AND 366 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    expected_days:='[]'::jsonb;
    FOR calendar_day IN SELECT value FROM json_array_elements(schedule->'days') LOOP
        current_date_key:=(calendar_day->>'market_date')::date;
        IF calendar_day->>'market_date' IS DISTINCT FROM to_char(current_date_key,'YYYY-MM-DD')
           OR current_date_key IS NULL OR (previous_date_key IS NOT NULL AND current_date_key<>previous_date_key+1) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        first_date_key:=coalesce(first_date_key,current_date_key);
        previous_date_key:=current_date_key;
        IF calendar_day->>'state'='CLOSED' THEN
            IF calendar_day::jsonb-ARRAY['market_date','state']<>'{}'::jsonb THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            CONTINUE;
        END IF;
        open_at:=(calendar_day->>'open_at')::timestamptz;
        close_at:=(calendar_day->>'close_at')::timestamptz;
        IF (calendar_day->>'state'='OPEN' AND calendar_day::jsonb-ARRAY['market_date','state','open_at','close_at']='{}'::jsonb
            AND isfinite(open_at) AND isfinite(close_at) AND open_at<close_at
            AND (open_at AT TIME ZONE selected.timezone_name)::date=current_date_key
            AND (close_at AT TIME ZONE selected.timezone_name)::date=current_date_key
            AND (previous_close_at IS NULL OR previous_close_at<open_at)) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        expected_days:=expected_days||jsonb_build_array(jsonb_build_object(
            'market_date',calendar_day->>'market_date','open_pg_us',dayu_platform.knowledge_timestamp_json_v1(open_at)::jsonb));
        previous_close_at:=close_at;
        IF close_at<=selected.as_of_at THEN
            reference_at:=close_at;
            calendar_session_ordinal:=open_count;
        ELSE
            found_later_session:=true;
        END IF;
        open_count:=open_count+1;
    END LOOP;
    IF expected_days IS DISTINCT FROM (native_calendar->'days')::jsonb
       OR first_date_key>(selected.as_of_at AT TIME ZONE selected.timezone_name)::date
       OR previous_date_key<(window_end AT TIME ZONE selected.timezone_name)::date
       OR reference_at IS NULL OR NOT found_later_session THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    security_id:=selected.security_id;
    SELECT ARRAY(SELECT q.value FROM json_array_elements(document->'quotes') q
        WHERE q.value->>'security_id'=security_id::text AND q.value->>'purpose'='OFFICIAL_UNADJUSTED_CLOSE'
          AND (q.value->>'event_at')::timestamptz=reference_at
          AND (q.value->'calendar_session'->>'record_ordinal')::integer=calendar_session_ordinal) INTO candidates;
    data_snapshot_sha256:=selected.data_snapshot_sha256;
    market_knowledge:=document->'knowledge';
    market_source_refs:=receipt->'source_refs';
    reference_currency:=selected.currency;
    IF absent_branch THEN
        coverage:=document->'coverage';
        assertion:=coverage->'coverage_assertion';
        IF cardinality(candidates)<>0
           OR assertion->>'kind' IS DISTINCT FROM 'INLINE'
           OR json_array_length(coverage->'records') IS DISTINCT FROM json_array_length(document->'quotes')
           OR (SELECT count(*) FROM json_array_elements(coverage->'securities') c
               WHERE c.value->>'security_id'=security_id::text)<>1
           OR NOT EXISTS (SELECT 1 FROM json_array_elements(coverage->'time_ranges') r
                          WHERE (r.value->>'start')::timestamptz<=reference_at
                            AND (r.value->>'end')::timestamptz>=selected.cutoff_at) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        -- 审核覆盖前像绑定确切证券、目的、完整记录根及本次知识切点。
        record_bytes:=dayu_platform.decode_pg_retained_canonical_base64_v1(assertion->>'bytes_base64');
        IF (octet_length(record_bytes),encode(sha256(record_bytes),'hex')) IS DISTINCT FROM
                ((assertion->>'byte_length')::bigint,assertion->>'raw_sha256')
           OR dayu_platform.parse_pg_retained_canonical_document_v1(record_bytes)::jsonb IS DISTINCT FROM
              jsonb_build_object('schema_name','investment.staged-r21-prior-close-coverage','schema_version',1,
                  'tenant_id',p_tenant,'security_id',security_id,'purpose','OFFICIAL_UNADJUSTED_CLOSE',
                  'reference_at',to_char(reference_at,'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
                  'knowledge',market_knowledge,'records_count',coverage->'complete_record_count',
                  'records_root_sha256',coverage->'complete_records_root_sha256') THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        -- 从完整原记录复核零命中。不能只扫描可被截短的 quotes 投影。
        FOR covered_record IN SELECT value FROM json_array_elements(coverage->'records') LOOP
            SELECT q.value INTO STRICT quote FROM json_array_elements(document->'quotes') q
            WHERE (q.value->'source_record')::jsonb=covered_record::jsonb;
            raw:=covered_record->'raw_record';
            record_bytes:=dayu_platform.decode_pg_retained_canonical_base64_v1(raw->>'bytes_base64');
            expected_record:=json_build_object('security_id',security_id,'currency',reference_currency,
                'price_minor',(quote->>'price_minor')::numeric,'event_at',quote->>'event_at','published_at',quote->>'published_at');
            IF quote->>'security_id' IS DISTINCT FROM security_id::text
               OR quote->>'purpose' IS DISTINCT FROM 'OFFICIAL_UNADJUSTED_CLOSE'
               OR (quote->>'event_at')::timestamptz=reference_at
               OR ((quote->>'event_at')::timestamptz <= (quote->>'published_at')::timestamptz
                   AND (quote->>'published_at')::timestamptz<=selected.cutoff_at
                   AND (quote->'currency_unit')::jsonb=(policy_document->'currency_unit')::jsonb) IS NOT TRUE
               OR (covered_record->'source_record_schema')::jsonb IS DISTINCT FROM
                   '{"schema_name":"investment.staged-r21-reference-record","schema_version":1}'::jsonb
               OR raw->>'kind' IS DISTINCT FROM 'INLINE'
               OR (octet_length(record_bytes),encode(sha256(record_bytes),'hex')) IS DISTINCT FROM
                   ((raw->>'byte_length')::bigint,raw->>'raw_sha256')
               OR dayu_platform.parse_pg_retained_canonical_document_v1(record_bytes)::jsonb IS DISTINCT FROM expected_record::jsonb
               OR 1<>(SELECT count(*) FROM json_array_elements(coverage->'records') c
                      WHERE c.value::jsonb=covered_record::jsonb) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
        END LOOP;
        reference_observation:=json_build_object('kind','MISSING','security_id',security_id,'purpose','OFFICIAL_UNADJUSTED_CLOSE',
            'market_artifact',market_artifact,'session_schedule_artifact',session_schedule_artifact,
            'reference_at',to_char(reference_at,'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
            'coverage_assertion_sha256',assertion->'raw_sha256',
            'ineligible_reason',selected.ineligible_reason,
            'eligibility_receipt_id',selected.eligibility_receipt_id,
            'eligibility_receipt_version',selected.eligibility_receipt_version,
            'eligibility_receipt_sha256',selected.eligibility_receipt_sha256,
            'eligibility_input_sha256',selected.eligibility_input_sha256,
            'eligibility_policy_version',selected.eligibility_policy_version,
            'eligibility_policy_sha256',selected.eligibility_policy_sha256);
        RETURN NEXT;
        RETURN;
    END IF;
    IF cardinality(candidates)<>1 THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    quote:=candidates[1];
    reference_price_minor:=(quote->>'price_minor')::numeric;
    raw:=quote->'source_record'->'raw_record';
    published_at:=(quote->>'published_at')::timestamptz;
    IF (reference_price_minor>=0 AND reference_price_minor=trunc(reference_price_minor)
        AND (quote->'currency_unit')::jsonb=(policy_document->'currency_unit')::jsonb
        AND quote->'quantity_unit'->>'security_id'=security_id::text
        AND (quote->'quantity_unit'->>'integer_unit_multiplier')::numeric=1
        AND published_at BETWEEN reference_at AND selected.cutoff_at
        AND published_at<=(receipt->>'issued_at')::timestamptz
        AND extract(epoch FROM selected.as_of_at-reference_at)*1000000<=
             (policy_document->>'reference_max_age_microseconds')::bigint
        AND 1=(SELECT count(*) FROM json_array_elements(document->'coverage'->'securities') c
               WHERE c.value->>'security_id'=security_id::text)
        AND EXISTS (SELECT 1 FROM json_array_elements(document->'coverage'->'time_ranges') r
                    WHERE reference_at BETWEEN (r.value->>'start')::timestamptz AND (r.value->>'end')::timestamptz)
        AND 1=(SELECT count(*) FROM json_array_elements(document->'coverage'->'records') r
               WHERE r.value::jsonb=(quote->'source_record')::jsonb)) IS NOT TRUE
       OR (quote->'calendar_session'->'source')::jsonb IS DISTINCT FROM calendar_artifact::jsonb
       OR quote->'calendar_session'->>'calendar_session_id'
           IS DISTINCT FROM to_char(reference_at AT TIME ZONE selected.timezone_name,'YYYY-MM-DD')
       OR (quote->'source_record'->'source_record_schema')::jsonb IS DISTINCT FROM
            '{"schema_name":"investment.staged-r21-reference-record","schema_version":1}'::jsonb
       OR raw->>'kind' IS DISTINCT FROM 'INLINE' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- 历史报价的证券映射独立于当前执行整手；完整映射来自已审核报价的原来源清单。
    instrument_artifact:=quote->'instrument'->'source';
    SELECT dayu_platform.parse_pg_retained_canonical_document_v1(a.inline_bytes) INTO STRICT instrument_document
    FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256,a.producer_receipt_sha256)
       =(p_tenant,(instrument_artifact->>'artifact_id')::uuid,(instrument_artifact->>'artifact_version')::bigint,
         instrument_artifact->>'artifact_content_sha256',instrument_artifact->>'producer_receipt_sha256')
      AND a.state='SEALED' AND a.schema_name='investment.shadow-instrument-map' AND a.schema_version=1
      AND a.content_mode='INLINE' AND encode(sha256(a.inline_bytes),'hex')=a.artifact_content_sha256::text;
    IF instrument_document->>'mapping_id' IS DISTINCT FROM quote->'instrument'->>'mapping_id'
       OR instrument_document->>'mapping_version' IS DISTINCT FROM quote->'instrument'->>'mapping_version'
       OR 1<>(SELECT count(*) FROM json_array_elements(instrument_document->'records') e
              WHERE e.value->>'security_id'=security_id::text
                AND e.value->>'ordinal'=quote->'instrument'->>'record_ordinal') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    raw_bytes:=dayu_platform.decode_pg_retained_canonical_base64_v1(raw->>'bytes_base64');
    IF octet_length(raw_bytes) IS DISTINCT FROM (raw->>'byte_length')::bigint
       OR encode(sha256(raw_bytes),'hex') IS DISTINCT FROM raw->>'raw_sha256'
       OR dayu_platform.parse_pg_retained_canonical_document_v1(raw_bytes)::jsonb IS DISTINCT FROM
         jsonb_build_object('security_id',security_id,'currency',reference_currency,'price_minor',reference_price_minor,
                            'event_at',quote->>'event_at','published_at',quote->>'published_at') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    selected_quote:=quote;
    reference_observation:=json_build_object('kind','VALUE','value',reference_price_minor);
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN check_violation THEN
    IF SQLERRM<>'O16_R21_MARKET_ARTIFACT_INVALID' THEN RAISE; END IF;
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_platform._read_o16_r21_prior_close_v1(uuid,uuid,bigint,character,uuid)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_o16_r21_prior_close_v1(uuid,uuid,bigint,character,uuid)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
