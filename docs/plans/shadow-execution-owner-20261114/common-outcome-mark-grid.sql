-- Independently approved arm-neutral valuation inputs. One candidate mode:
-- official unadjusted close, a single currency, and reviewed no-action history.
DO $install$
BEGIN
    IF CURRENT_USER<>SESSION_USER OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=SESSION_USER AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='OUTCOME_MARK_GRID_INSTALL_DENIED';
    END IF;
END;
$install$;

CREATE TABLE dayu_platform.staged_outcome_mark_grid_approvals_v1 (
    tenant_id uuid NOT NULL,
    experiment_id uuid NOT NULL,
    experiment_version bigint NOT NULL,
    experiment_config_sha256 char(64) NOT NULL,
    outcome_snapshot_id uuid NOT NULL,
    outcome_snapshot_version bigint NOT NULL,
    outcome_snapshot_sha256 char(64) NOT NULL,
    market_event_snapshot_id uuid NOT NULL,
    market_event_snapshot_version bigint NOT NULL,
    market_event_snapshot_sha256 char(64) NOT NULL,
    policy_bytes_sha256 char(64) NOT NULL CHECK (policy_bytes_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    market_manifest_sha256 char(64) NOT NULL CHECK (market_manifest_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    market_bytes_sha256 char(64) NOT NULL CHECK (market_bytes_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    market_receipt_sha256 char(64) NOT NULL CHECK (market_receipt_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    source_roster_sha256 char(64) NOT NULL CHECK (source_roster_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    scope_bytes bytea NOT NULL CHECK (octet_length(scope_bytes) BETWEEN 1 AND 65536),
    review_id uuid NOT NULL CHECK (review_id<>'00000000-0000-0000-0000-000000000000'::uuid),
    review_sha256 char(64) NOT NULL CHECK (review_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    approved_at timestamptz NOT NULL,
    PRIMARY KEY (tenant_id,outcome_snapshot_id,outcome_snapshot_version),
    FOREIGN KEY (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
                 outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
        REFERENCES dayu_platform.common_outcome_snapshots (
            tenant_id,experiment_id,experiment_version,experiment_config_sha256,
            outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256
        ) MATCH FULL ON UPDATE RESTRICT ON DELETE RESTRICT,
    FOREIGN KEY (tenant_id,market_event_snapshot_id,market_event_snapshot_version,market_event_snapshot_sha256)
        REFERENCES dayu_platform.quant_market_event_snapshots (
            tenant_id,market_event_snapshot_id,market_event_snapshot_version,market_event_snapshot_sha256
        ) MATCH FULL ON UPDATE RESTRICT ON DELETE RESTRICT
);
ALTER TABLE dayu_platform.staged_outcome_mark_grid_approvals_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_platform.staged_outcome_mark_grid_approvals_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY staged_outcome_mark_grid_tenant_read_v1
ON dayu_platform.staged_outcome_mark_grid_approvals_v1 FOR SELECT TO dayu_platform_function_owner
USING (tenant_id::text=current_setting('app.tenant_id',true));
REVOKE ALL ON dayu_platform.staged_outcome_mark_grid_approvals_v1
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_platform_function_owner;
GRANT SELECT ON dayu_platform.staged_outcome_mark_grid_approvals_v1 TO dayu_platform_function_owner;
GRANT SELECT ON dayu_platform.quant_market_event_snapshots TO dayu_platform_function_owner;
GRANT SELECT (id,currency) ON dayu_platform.securities TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,artifact_id,artifact_version,artifact_content_sha256,schema_name,schema_version,state,media_type,
    content_mode,inline_bytes,producer_receipt_schema_name,producer_receipt_schema_version,producer_receipt_sha256,
    producer_receipt_bytes,sealed_at) ON dayu_platform.quant_artifacts TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256,state,sealed_at,policy_bytes,
    currency,threshold_policy_version,threshold_policy_sha256,return_method_version,return_window_seconds,
    return_anchor_kind,return_anchor_timezone,brief_policy_version,brief_policy_sha256,billing_limitation_mode)
    ON dayu_platform.quant_policy_snapshots TO dayu_platform_function_owner;

CREATE TRIGGER staged_outcome_mark_grid_no_change_v1 BEFORE UPDATE OR DELETE
ON dayu_platform.staged_outcome_mark_grid_approvals_v1 FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER staged_outcome_mark_grid_no_truncate_v1 BEFORE TRUNCATE
ON dayu_platform.staged_outcome_mark_grid_approvals_v1 FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.staged_outcome_mark_grid_approvals_v1 ENABLE ALWAYS TRIGGER staged_outcome_mark_grid_no_change_v1;
ALTER TABLE dayu_platform.staged_outcome_mark_grid_approvals_v1 ENABLE ALWAYS TRIGGER staged_outcome_mark_grid_no_truncate_v1;

CREATE FUNCTION dayu_platform._derive_approved_outcome_mark_grid_v1(
    p_common dayu_platform.common_outcome_snapshots,
    p_approval dayu_platform.staged_outcome_mark_grid_approvals_v1
) RETURNS TABLE(mark_ordinal bigint,security_id uuid,mark_at timestamptz,price_minor numeric,currency char(3),
    quote_ordinal bigint,raw_sha256 char(64),mark_grid_sha256 char(64))
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    policy record;
    policy_echo jsonb;
    policy_wire json;
    scope jsonb;
    market dayu_platform.quant_market_event_snapshots%ROWTYPE;
    artifact record;
    wanted record;
    identity json;
    receipt json;
    document json;
    roster json[];
    approved_roster jsonb:='[]'::jsonb;
    retained json;
    raw json;
    raw_bytes bytea;
    quote json;
    security_keys uuid[];
    mark_times timestamptz[];
    coverage_keys uuid[];
    identity_scope jsonb;
    boundary_scope jsonb;
    evidence_at timestamptz:=p_approval.approved_at;
    invalid constant text:='OUTCOME_MARK_GRID_SOURCE_INVALID';
BEGIN
    IF (p_common.snapshot_state IN ('DRAFT','CUT_SEALED','SEALED') AND
        p_common.cost_set_state='SEALED' AND p_common.return_anchor_kind='OUTCOME_AS_OF' AND
        isfinite(p_common.as_of_at) AND isfinite(p_common.cutoff_at) AND
        p_common.return_observation_end_at=p_common.as_of_at AND
        p_common.as_of_at<=p_common.cutoff_at AND
        extract(epoch FROM p_common.as_of_at-p_common.return_observation_start_at)=p_common.return_window_seconds AND
        p_common.valuation_method='REVIEWED_OFFICIAL_CLOSE_V1' AND
        isfinite(evidence_at) AND p_common.cutoff_at<=evidence_at AND
        (p_common.cut_sealed_at IS NULL OR evidence_at<=p_common.cut_sealed_at)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT p.policy_bytes,p.currency,p.threshold_policy_version,p.threshold_policy_sha256,p.return_method_version,
           p.return_window_seconds,p.return_anchor_kind,p.return_anchor_timezone,p.brief_policy_version,
           p.brief_policy_sha256,p.billing_limitation_mode
      INTO STRICT policy FROM dayu_platform.quant_policy_snapshots p
    JOIN dayu_platform.quant_experiments e
      USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,
           p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
          p_common.policy_snapshot_id,p_common.policy_snapshot_version,p_common.policy_snapshot_sha256)
      AND e.state='FROZEN' AND p.state='SEALED' AND p.sealed_at<=evidence_at AND e.cost_base_currency=p.currency;
    policy_wire:=dayu_platform.parse_pg_retained_canonical_document_v1(policy.policy_bytes);
    policy_echo:=to_jsonb(policy)-ARRAY['policy_bytes','currency'];
    IF (encode(sha256(policy.policy_bytes),'hex')=p_approval.policy_bytes_sha256::text
        AND policy_wire::jsonb @> policy_echo
        AND policy_echo=jsonb_build_object(
            'threshold_policy_version',p_common.threshold_policy_version,'threshold_policy_sha256',p_common.threshold_policy_sha256,
            'return_method_version',p_common.return_method_version,'return_window_seconds',p_common.return_window_seconds,
            'return_anchor_kind',p_common.return_anchor_kind,'return_anchor_timezone',p_common.return_anchor_timezone,
            'brief_policy_version',p_common.brief_policy_version,'brief_policy_sha256',p_common.brief_policy_sha256,
            'billing_limitation_mode',p_common.billing_limitation_mode)
        AND policy_wire->'currency_unit'->>'currency'=policy.currency::text
        AND (policy_wire->'currency_unit'->'minor_unit_exponent')::jsonb='2'::jsonb) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    currency:=policy.currency;

    scope:=dayu_platform.parse_pg_retained_canonical_document_v1(p_approval.scope_bytes)::jsonb;
    IF scope-ARRAY['securities','mark_times'] IS DISTINCT FROM jsonb_build_object(
          'schema_name','investment.staged-outcome-mark-scope','schema_version',1,
          'corporate_actions','REVIEWED_NONE','fx','IDENTITY','currency',currency)
       OR jsonb_typeof(scope->'securities') IS DISTINCT FROM 'array'
       OR jsonb_typeof(scope->'mark_times') IS DISTINCT FROM 'array'
       OR jsonb_array_length(scope->'securities') NOT BETWEEN 1 AND 256
       OR jsonb_array_length(scope->'mark_times') NOT BETWEEN 1 AND 366
       OR jsonb_array_length(scope->'securities')*jsonb_array_length(scope->'mark_times')>4096 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT array_agg(s.value::uuid ORDER BY s.idx) INTO security_keys
    FROM jsonb_array_elements_text(scope->'securities') WITH ORDINALITY s(value,idx);
    SELECT array_agg(t.value::timestamptz ORDER BY t.idx) INTO mark_times
    FROM jsonb_array_elements_text(scope->'mark_times') WITH ORDINALITY t(value,idx);
    IF scope->'securities' IS DISTINCT FROM to_jsonb(security_keys)
       OR security_keys IS DISTINCT FROM ARRAY(SELECT DISTINCT s FROM unnest(security_keys) s ORDER BY s)
       OR scope->'mark_times' IS DISTINCT FROM (
            SELECT jsonb_agg(to_char(t.at AT TIME ZONE 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"') ORDER BY t.idx)
            FROM unnest(mark_times) WITH ORDINALITY t(at,idx))
       OR mark_times IS DISTINCT FROM ARRAY(SELECT DISTINCT t FROM unnest(mark_times) t ORDER BY t)
       OR EXISTS (SELECT 1 FROM unnest(mark_times) t WHERE NOT isfinite(t))
       OR (SELECT count(DISTINCT (t AT TIME ZONE p_common.return_anchor_timezone)::date) FROM unnest(mark_times)t)
            <>cardinality(mark_times)
       OR mark_times[1]<p_common.return_observation_start_at
       OR mark_times[cardinality(mark_times)] IS DISTINCT FROM p_common.as_of_at THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- Both independently reviewed axes commit the exact cut identity and same sample scope.
    identity_scope:=jsonb_build_array(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,
        p_common.experiment_config_sha256,p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,
        p_common.outcome_snapshot_sha256,p_common.evaluation_policy_sha256,scope);
    IF p_common.corporate_action_snapshot_sha256 IS DISTINCT FROM
        dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_MARK_REVIEWED_NO_ACTIONS_V1',identity_scope)
       OR p_common.fx_snapshot_sha256 IS DISTINCT FROM
        dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_MARK_IDENTITY_FX_V1',identity_scope) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='OUTCOME_MARK_GRID_AXIS_AUTHORITY_UNAVAILABLE';
    END IF;

    SELECT m.* INTO STRICT market FROM dayu_platform.quant_market_event_snapshots m
    WHERE (m.tenant_id,m.market_event_snapshot_id,m.market_event_snapshot_version,m.market_event_snapshot_sha256)
        =(p_approval.tenant_id,p_approval.market_event_snapshot_id,p_approval.market_event_snapshot_version,
          p_approval.market_event_snapshot_sha256)
      AND m.state='SEALED' AND m.sealed_at<=evidence_at;
    IF ROW(market.market_event_snapshot_sha256,market.calendar_snapshot_sha256,market.as_of_at,market.cutoff_at,
           market.event_policy_sha256,encode(sha256(market.manifest_bytes),'hex'))
       IS DISTINCT FROM ROW(p_common.market_snapshot_sha256,p_common.calendar_snapshot_sha256,
                           p_common.as_of_at,p_common.cutoff_at,p_common.policy_snapshot_sha256,
                           p_approval.market_manifest_sha256::text) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT a.artifact_id,a.artifact_version,a.artifact_content_sha256,a.schema_name,a.schema_version,
           a.producer_receipt_schema_name,a.producer_receipt_schema_version,a.producer_receipt_sha256,
           a.content_mode,a.media_type,a.inline_bytes,a.producer_receipt_bytes,a.sealed_at
    INTO STRICT artifact FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256)
        =(market.tenant_id,market.artifact_id,market.artifact_version,market.artifact_content_sha256)
      AND (a.schema_name,a.schema_version,a.content_mode,a.media_type,a.state)
        =('investment.market-price-input',1,'INLINE','application/json','SEALED')
      AND a.sealed_at<=market.sealed_at;
    IF encode(sha256(artifact.inline_bytes),'hex') IS DISTINCT FROM p_approval.market_bytes_sha256::text
       OR encode(sha256(artifact.producer_receipt_bytes),'hex') IS DISTINCT FROM p_approval.market_receipt_sha256::text
       OR artifact.producer_receipt_sha256 IS DISTINCT FROM p_approval.market_receipt_sha256 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    identity:=json_build_object('tenant_id',market.tenant_id,'artifact_id',artifact.artifact_id,
        'artifact_version',artifact.artifact_version,'artifact_content_sha256',artifact.artifact_content_sha256,
        'schema_name',artifact.schema_name,'schema_version',artifact.schema_version,'state','SEALED',
        'producer_receipt_schema_name',artifact.producer_receipt_schema_name,
        'producer_receipt_schema_version',artifact.producer_receipt_schema_version,
        'producer_receipt_sha256',artifact.producer_receipt_sha256);
    document:=dayu_platform.parse_pg_retained_canonical_document_v1(artifact.inline_bytes);
    receipt:=dayu_platform.check_pg_retained_original_receipt_v1(json_build_object(
        'source',identity,'producer_receipt_bytes_hex',encode(artifact.producer_receipt_bytes,'hex'),
        'media_type',artifact.media_type,'content_mode',artifact.content_mode));
    roster:=dayu_platform.sources_pg_retained_market_price_input_v1(document,identity,receipt);
    SELECT array_agg((s->>'security_id')::uuid ORDER BY (s->>'security_id')::uuid) INTO coverage_keys
    FROM json_array_elements(document->'coverage'->'securities') s;
    IF dayu_platform.encode_pg_retained_json_value_v1(to_json(roster),1)
            IS DISTINCT FROM dayu_platform.encode_pg_retained_json_value_v1(receipt->'source_refs',1)
       OR dayu_platform.hash_pg_retained_candidate_business_content_v1(identity,document,'INLINE',NULL,roster)
            IS DISTINCT FROM artifact.artifact_content_sha256::text
       OR (document->'knowledge'->>'as_of_at')::timestamptz IS DISTINCT FROM market.as_of_at
       OR (document->'knowledge'->>'cutoff_at')::timestamptz IS DISTINCT FROM market.cutoff_at
       OR document->'knowledge'->>'timezone_name' IS DISTINCT FROM p_common.return_anchor_timezone
       OR document->'knowledge'->'calendar'->>'artifact_content_sha256' IS DISTINCT FROM market.calendar_snapshot_sha256::text
       OR (document->'coverage'->'source_profile')::jsonb IS DISTINCT FROM (document->'header'->'profile')::jsonb
       OR (document->'coverage'->>'complete_record_count')::bigint IS DISTINCT FROM
            json_array_length(document->'coverage'->'records')::bigint
       OR (receipt->>'issued_at')::timestamptz>artifact.sealed_at
       OR coverage_keys IS DISTINCT FROM security_keys
       OR NOT EXISTS (SELECT 1 FROM json_array_elements(document->'coverage'->'time_ranges') t
           WHERE (t->>'start')::timestamptz<=p_common.return_observation_start_at
             AND (t->>'end')::timestamptz>=p_common.as_of_at) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOREACH retained IN ARRAY roster LOOP
        SELECT approved_roster||jsonb_build_array(jsonb_build_array(retained::jsonb,encode(sha256(a.inline_bytes),'hex')))
        INTO STRICT approved_roster FROM dayu_platform.quant_artifacts a
        WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256,a.schema_name,a.schema_version,
               a.producer_receipt_schema_name,a.producer_receipt_schema_version,a.producer_receipt_sha256)
            =(market.tenant_id,(retained->>'artifact_id')::uuid,(retained->>'artifact_version')::bigint,
              retained->>'artifact_content_sha256',retained->>'schema_name',(retained->>'schema_version')::int,
              retained->>'producer_receipt_schema_name',(retained->>'producer_receipt_schema_version')::int,
              retained->>'producer_receipt_sha256')
          AND retained->>'tenant_id'=market.tenant_id::text AND a.state='SEALED' AND a.sealed_at<=artifact.sealed_at
          AND a.content_mode='INLINE' AND a.inline_bytes IS NOT NULL
          AND encode(sha256(a.producer_receipt_bytes),'hex')=a.producer_receipt_sha256::text;
    END LOOP;
    IF p_approval.source_roster_sha256 IS DISTINCT FROM
        dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_MARK_SOURCE_ROSTER_V1',approved_roster) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF EXISTS (
        SELECT 1 FROM json_array_elements(document->'quotes') q
        WHERE (q.value->>'security_id')::uuid=ANY(security_keys)
          AND (q.value->>'event_at')::timestamptz=ANY(mark_times)
          AND q.value->>'purpose'='OFFICIAL_UNADJUSTED_CLOSE'
        GROUP BY q.value->>'security_id'
        HAVING count(DISTINCT (q.value->'quantity_unit')::jsonb)<>1
            OR count(DISTINCT (q.value->'instrument')::jsonb)<>1
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    boundary_scope:=jsonb_build_array(p_common.policy_snapshot_id,p_common.policy_snapshot_version,
        p_common.policy_snapshot_sha256,p_common.return_anchor_kind,p_common.return_anchor_timezone,
        dayu_platform.knowledge_timestamp_json_v1(p_common.return_observation_start_at)::jsonb,
        dayu_platform.knowledge_timestamp_json_v1(p_common.as_of_at)::jsonb,
        dayu_platform.knowledge_timestamp_json_v1(p_common.cutoff_at)::jsonb,p_common.valuation_method);
    mark_grid_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_APPROVED_MARK_GRID_V1',
        jsonb_build_array(identity_scope,to_jsonb(p_approval)-'scope_bytes',p_common.market_snapshot_sha256,
            p_common.calendar_snapshot_sha256,p_common.corporate_action_snapshot_sha256,p_common.fx_snapshot_sha256,
            boundary_scope));
    mark_ordinal:=0;
    FOR wanted IN
        SELECT t.at,s.id,x.currency AS security_currency
        FROM unnest(mark_times) t(at) CROSS JOIN unnest(security_keys) s(id)
        LEFT JOIN dayu_platform.securities x ON x.id=s.id
        ORDER BY t.at,s.id
    LOOP
        SELECT q.value INTO STRICT quote FROM json_array_elements(document->'quotes') q
        WHERE (q.value->>'security_id')::uuid=wanted.id
          AND (q.value->>'event_at')::timestamptz=wanted.at
          AND q.value->>'purpose'='OFFICIAL_UNADJUSTED_CLOSE';
        IF (wanted.security_currency=currency
            AND (quote->>'price_minor')::numeric>0
            AND (quote->'currency_unit')::jsonb=(policy_wire->'currency_unit')::jsonb
            AND (quote->'quantity_unit'->>'security_id')::uuid=wanted.id
            AND (quote->'quantity_unit'->>'integer_unit_multiplier')::numeric=1
            AND (quote->>'published_at')::timestamptz BETWEEN wanted.at AND p_common.cutoff_at
            AND (quote->>'published_at')::timestamptz<=(receipt->>'issued_at')::timestamptz
            AND (quote->'calendar_session'->'source')::jsonb=(document->'knowledge'->'calendar')::jsonb
            AND quote->'calendar_session'->>'calendar_session_id'=
                to_char(wanted.at AT TIME ZONE p_common.return_anchor_timezone,'YYYY-MM-DD')
            AND 1=(SELECT count(*) FROM json_array_elements(document->'coverage'->'records') r
                   WHERE r.value::jsonb=(quote->'source_record')::jsonb)) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        raw:=quote->'source_record'->'raw_record';
        IF raw->>'kind' IS DISTINCT FROM 'INLINE' THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='OUTCOME_MARK_GRID_SOURCE_SLICE_UNAVAILABLE';
        END IF;
        raw_bytes:=dayu_platform.decode_pg_retained_canonical_base64_v1(raw->>'bytes_base64');
        IF octet_length(raw_bytes) NOT BETWEEN 1 AND 65536
           OR octet_length(raw_bytes) IS DISTINCT FROM (raw->>'byte_length')::bigint
           OR encode(sha256(raw_bytes),'hex') IS DISTINCT FROM raw->>'raw_sha256' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        security_id:=wanted.id;
        mark_at:=wanted.at;
        price_minor:=(quote->>'price_minor')::numeric;
        quote_ordinal:=(quote->>'ordinal')::bigint;
        raw_sha256:=raw->>'raw_sha256';
        RETURN NEXT;
        mark_ordinal:=mark_ordinal+1;
    END LOOP;
EXCEPTION WHEN no_data_found OR too_many_rows OR invalid_text_representation
               OR invalid_parameter_value OR datetime_field_overflow OR invalid_datetime_format THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._validate_outcome_mark_grid_approval_v1()
RETURNS trigger LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
BEGIN
    IF CURRENT_USER<>SESSION_USER OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=SESSION_USER AND rolsuper)
       OR NEW.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='OUTCOME_MARK_GRID_APPROVAL_DENIED';
    END IF;
    PERFORM 1 FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256)
    FOR UPDATE;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256,
          NEW.outcome_snapshot_id,NEW.outcome_snapshot_version,NEW.outcome_snapshot_sha256)
      AND s.snapshot_state='DRAFT' AND s.row_version=0 FOR UPDATE;
    NEW.approved_at:=clock_timestamp();
    PERFORM 1 FROM dayu_platform._derive_approved_outcome_mark_grid_v1(common,NEW);
    RETURN NEW;
EXCEPTION WHEN no_data_found THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='OUTCOME_MARK_GRID_APPROVAL_REQUIRES_DRAFT';
END;
$body$;
CREATE TRIGGER staged_outcome_mark_grid_validate_v1 BEFORE INSERT ON dayu_platform.staged_outcome_mark_grid_approvals_v1
FOR EACH ROW EXECUTE FUNCTION dayu_platform._validate_outcome_mark_grid_approval_v1();
ALTER TABLE dayu_platform.staged_outcome_mark_grid_approvals_v1 ENABLE ALWAYS TRIGGER staged_outcome_mark_grid_validate_v1;

CREATE FUNCTION dayu_platform._read_approved_outcome_mark_grid_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha char(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_sha char(64)
) RETURNS TABLE(mark_ordinal bigint,security_id uuid,mark_at timestamptz,price_minor numeric,currency char(3),
    quote_ordinal bigint,raw_sha256 char(64),mark_grid_sha256 char(64))
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    approval dayu_platform.staged_outcome_mark_grid_approvals_v1%ROWTYPE;
BEGIN
    IF p_tenant IS NULL OR p_tenant::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation') NOT IN ('repeatable read','serializable') THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='OUTCOME_MARK_GRID_REQUIRES_STABLE_SNAPSHOT';
    END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_snapshot,p_snapshot_version,p_snapshot_sha)
      AND s.snapshot_state IN ('CUT_SEALED','SEALED') AND s.cut_sealed_at IS NOT NULL;
    SELECT a.* INTO approval FROM dayu_platform.staged_outcome_mark_grid_approvals_v1 a
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,
           a.outcome_snapshot_id,a.outcome_snapshot_version,a.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_snapshot,p_snapshot_version,p_snapshot_sha);
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='OUTCOME_MARK_GRID_APPROVAL_UNAVAILABLE';
    END IF;
    RETURN QUERY SELECT m.* FROM dayu_platform._derive_approved_outcome_mark_grid_v1(common,approval) m;
EXCEPTION WHEN no_data_found THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='OUTCOME_MARK_GRID_BOUNDARY_INVALID';
END;
$body$;
ALTER FUNCTION dayu_platform._derive_approved_outcome_mark_grid_v1(
    dayu_platform.common_outcome_snapshots,dayu_platform.staged_outcome_mark_grid_approvals_v1)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._validate_outcome_mark_grid_approval_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_approved_outcome_mark_grid_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._derive_approved_outcome_mark_grid_v1(
    dayu_platform.common_outcome_snapshots,dayu_platform.staged_outcome_mark_grid_approvals_v1),
    dayu_platform._validate_outcome_mark_grid_approval_v1(),
    dayu_platform._read_approved_outcome_mark_grid_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
