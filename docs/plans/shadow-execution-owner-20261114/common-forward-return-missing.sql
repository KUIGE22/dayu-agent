-- Isolated O41 MISSING candidate. A separately provisioned, immutable registration
-- approves exact forward coverage bytes and benchmark for one frozen Q53 policy boundary.
-- The original Q09 wire has no benchmark field. A positive return method is not installed here.
CREATE TABLE dayu_platform.staged_forward_market_bindings_v1 (
    tenant_id uuid NOT NULL,
    experiment_id uuid NOT NULL,
    experiment_version bigint NOT NULL,
    experiment_config_sha256 char(64) NOT NULL,
    outcome_snapshot_id uuid NOT NULL,
    outcome_snapshot_version bigint NOT NULL,
    outcome_snapshot_sha256 char(64) NOT NULL,
    policy_bytes_sha256 char(64) NOT NULL CHECK (policy_bytes_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    benchmark_security_id uuid NOT NULL REFERENCES dayu_platform.securities(id) ON DELETE RESTRICT,
    market_event_snapshot_id uuid NOT NULL,
    market_event_snapshot_version bigint NOT NULL,
    market_event_snapshot_sha256 char(64) NOT NULL,
    calendar_snapshot_sha256 char(64) NOT NULL CHECK (calendar_snapshot_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    corporate_action_snapshot_sha256 char(64) NOT NULL CHECK (corporate_action_snapshot_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    fx_snapshot_sha256 char(64) NOT NULL CHECK (fx_snapshot_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    market_bytes_sha256 char(64) NOT NULL CHECK (market_bytes_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    market_receipt_sha256 char(64) NOT NULL CHECK (market_receipt_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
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
ALTER TABLE dayu_platform.staged_forward_market_bindings_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_platform.staged_forward_market_bindings_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY staged_forward_market_read_v1 ON dayu_platform.staged_forward_market_bindings_v1
FOR SELECT TO dayu_platform_function_owner
USING (tenant_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid);
REVOKE ALL ON dayu_platform.staged_forward_market_bindings_v1
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_platform_function_owner;
GRANT SELECT ON dayu_platform.staged_forward_market_bindings_v1 TO dayu_platform_function_owner;

CREATE TRIGGER staged_forward_market_no_change_v1 BEFORE UPDATE OR DELETE
ON dayu_platform.staged_forward_market_bindings_v1 FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER staged_forward_market_no_truncate_v1 BEFORE TRUNCATE
ON dayu_platform.staged_forward_market_bindings_v1 FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.staged_forward_market_bindings_v1 ENABLE ALWAYS TRIGGER staged_forward_market_no_change_v1;
ALTER TABLE dayu_platform.staged_forward_market_bindings_v1 ENABLE ALWAYS TRIGGER staged_forward_market_no_truncate_v1;

CREATE FUNCTION dayu_platform._common_forward_snapshot_hash_v1(p_row dayu_platform.common_forward_return_snapshots)
RETURNS char(64) LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET TimeZone='UTC'
AS $body$
    SELECT dayu_platform._outcome_cut_hash_v1('DAYU_STAGED_COMMON_FORWARD_SNAPSHOT_V1',
        to_jsonb(p_row)-'forward_snapshot_sha256');
$body$;

CREATE FUNCTION dayu_platform._common_forward_missing_source_v1(
    p_common dayu_platform.common_outcome_snapshots,
    p_unit dayu_platform.quant_experiment_units,
    p_binding dayu_platform.staged_forward_market_bindings_v1
) RETURNS json
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    market dayu_platform.quant_market_event_snapshots%ROWTYPE;
    artifact record;
    document json;
    identity json;
    receipt json;
    roster json[];
    retained json;
    covered_tickers bigint;
    visible_tickers bigint;
    invalid constant text:='COMMON_FORWARD_SOURCE_INVALID';
BEGIN
    SELECT m.* INTO STRICT market FROM dayu_platform.quant_market_event_snapshots m
    WHERE (m.tenant_id,m.market_event_snapshot_id,m.market_event_snapshot_version,m.market_event_snapshot_sha256)
        =(p_binding.tenant_id,p_binding.market_event_snapshot_id,p_binding.market_event_snapshot_version,
          p_binding.market_event_snapshot_sha256)
      AND m.state='SEALED' AND m.sealed_at<=p_common.cut_sealed_at;
    IF market.market_event_snapshot_sha256 IS DISTINCT FROM p_common.market_snapshot_sha256
       OR ROW(market.calendar_snapshot_sha256,p_binding.calendar_snapshot_sha256,
              p_binding.corporate_action_snapshot_sha256,p_binding.fx_snapshot_sha256) IS DISTINCT FROM
          ROW(p_common.calendar_snapshot_sha256,p_common.calendar_snapshot_sha256,
              p_common.corporate_action_snapshot_sha256,p_common.fx_snapshot_sha256)
       OR market.as_of_at IS DISTINCT FROM p_common.as_of_at OR market.cutoff_at IS DISTINCT FROM p_common.cutoff_at
       OR p_unit.security_id IS NOT DISTINCT FROM p_binding.benchmark_security_id THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT a.artifact_id,a.artifact_version,a.artifact_content_sha256,a.schema_name,a.schema_version,
           a.producer_receipt_schema_name,a.producer_receipt_schema_version,a.producer_receipt_sha256,
           a.content_mode,a.media_type,a.inline_bytes,a.producer_receipt_bytes
    INTO STRICT artifact FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256)
        =(market.tenant_id,market.artifact_id,market.artifact_version,market.artifact_content_sha256)
      AND (a.schema_name,a.schema_version,a.content_mode,a.media_type,a.state)
        =('investment.market-price-input',1,'INLINE','application/json','SEALED')
      AND a.sealed_at<=p_common.cut_sealed_at;
    IF encode(sha256(artifact.inline_bytes),'hex') IS DISTINCT FROM p_binding.market_bytes_sha256::text
       OR encode(sha256(artifact.producer_receipt_bytes),'hex') IS DISTINCT FROM p_binding.market_receipt_sha256::text
       OR artifact.producer_receipt_sha256 IS DISTINCT FROM p_binding.market_receipt_sha256 THEN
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
       OR (receipt->>'issued_at')::timestamptz>p_common.cut_sealed_at
       OR document->'coverage'->>'complete_records_root_sha256' IS DISTINCT FROM
            dayu_platform._outcome_cut_hash_v1('DAYU_STAGED_FORWARD_COVERAGE_RECORDS_V1',
                (document->'coverage'->'records')::jsonb)::text
       OR NOT EXISTS (SELECT 1 FROM json_array_elements(document->'coverage'->'time_ranges') t
           WHERE (t->>'start')::timestamptz<=p_common.return_observation_start_at
             AND (t->>'end')::timestamptz>=p_common.return_observation_end_at)
       OR 2<>(SELECT count(*) FROM json_array_elements(document->'coverage'->'securities') s
           WHERE (s->>'security_id')::uuid IN (p_unit.security_id,p_binding.benchmark_security_id))
       OR 2<>(SELECT count(DISTINCT s->>'security_id') FROM json_array_elements(document->'coverage'->'securities') s
           WHERE (s->>'security_id')::uuid IN (p_unit.security_id,p_binding.benchmark_security_id)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOREACH retained IN ARRAY roster LOOP
        IF NOT EXISTS (
            SELECT 1 FROM dayu_platform.quant_artifacts a
            WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256,a.schema_name,a.schema_version,
                   a.producer_receipt_schema_name,a.producer_receipt_schema_version,a.producer_receipt_sha256)
                =(market.tenant_id,(retained->>'artifact_id')::uuid,(retained->>'artifact_version')::bigint,
                  retained->>'artifact_content_sha256',retained->>'schema_name',(retained->>'schema_version')::int,
                  retained->>'producer_receipt_schema_name',(retained->>'producer_receipt_schema_version')::int,
                  retained->>'producer_receipt_sha256')
              AND retained->>'tenant_id'=market.tenant_id::text AND a.state='SEALED' AND a.sealed_at<=p_common.cut_sealed_at
        ) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END LOOP;
    -- This slice intentionally rejects any possible pair. It never silently treats
    -- an unimplemented positive, stale-only, or noncomparable return as missing.
    SELECT count(DISTINCT q->>'security_id'),count(DISTINCT q->>'security_id') FILTER (
        WHERE (q->>'published_at')::timestamptz<=p_common.cutoff_at)
    INTO covered_tickers,visible_tickers
    FROM json_array_elements(document->'quotes') q
    WHERE (q->>'security_id')::uuid IN (p_unit.security_id,p_binding.benchmark_security_id)
      AND (q->>'event_at')::timestamptz BETWEEN p_common.return_observation_start_at AND p_common.return_observation_end_at;
    IF visible_tickers=2 THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='COMMON_FORWARD_PRESENT_UNAVAILABLE';
    END IF;
    IF covered_tickers=2 THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='COMMON_FORWARD_STALE_UNAVAILABLE';
    END IF;
    RETURN json_build_array(json_build_object(
        'role','FORWARD_MARKET_COVERAGE','market_event_snapshot_id',market.market_event_snapshot_id,
        'market_event_snapshot_version',market.market_event_snapshot_version,
        'market_event_snapshot_sha256',market.market_event_snapshot_sha256,'artifact',identity,
        'artifact_wire_sha256',p_binding.market_bytes_sha256));
EXCEPTION WHEN no_data_found OR too_many_rows OR invalid_text_representation OR datetime_field_overflow THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._seal_common_forward_return_snapshot_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash char(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_hash char(64),
    p_unit uuid,p_unit_version bigint,p_unit_hash char(64)
) RETURNS dayu_platform.common_forward_return_snapshots
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    unit dayu_platform.quant_experiment_units%ROWTYPE;
    policy record;
    binding dayu_platform.staged_forward_market_bindings_v1%ROWTYPE;
    policy_wire json;
    source_wire json;
    expected dayu_platform.common_forward_return_snapshots%ROWTYPE;
    stored dayu_platform.common_forward_return_snapshots%ROWTYPE;
    invalid constant text:='COMMON_FORWARD_BOUNDARY_INVALID';
BEGIN
    IF p_tenant IS NULL OR p_tenant IS DISTINCT FROM NULLIF(current_setting('app.tenant_id',true),'')::uuid
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash)
    FOR UPDATE;
    IF common.snapshot_state NOT IN ('CUT_SEALED','SEALED') OR common.cut_sealed_at IS NULL
       OR common.expected_forward_snapshot_count<1 OR common.cost_set_state<>'SEALED'
       OR common.return_anchor_kind<>'OUTCOME_AS_OF'
       OR common.return_observation_end_at IS DISTINCT FROM common.as_of_at
       OR extract(epoch FROM common.return_observation_end_at-common.return_observation_start_at)
            IS DISTINCT FROM common.return_window_seconds::numeric THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- Match O41's Q53 -> Q12 lock order. NOWAIT prevents an inverse sibling
    -- finalizer lock acquisition from making this path deadlock.
    SELECT u.* INTO STRICT unit FROM dayu_platform.quant_experiment_units u
    WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,u.unit_id,u.unit_version,u.unit_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_unit,p_unit_version,p_unit_hash)
      AND u.eligibility_result='ELIGIBLE'
      AND (u.horizon_id,u.policy_snapshot_id,u.policy_snapshot_version,u.policy_snapshot_sha256)
         =(common.horizon_id,common.policy_snapshot_id,common.policy_snapshot_version,common.policy_snapshot_sha256)
    FOR SHARE NOWAIT;
    SELECT p.policy_bytes,p.threshold_policy_version,p.threshold_policy_sha256,p.return_method_version,
           p.return_window_seconds,p.return_anchor_kind,p.return_anchor_timezone,p.brief_policy_version,
           p.brief_policy_sha256,p.billing_limitation_mode
    INTO STRICT policy FROM dayu_platform.quant_policy_snapshots p
    WHERE (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
        =(p_tenant,common.policy_snapshot_id,common.policy_snapshot_version,common.policy_snapshot_sha256)
      AND p.state='SEALED' AND p.sealed_at<=common.cut_sealed_at
    FOR SHARE NOWAIT;
    SELECT b.* INTO STRICT binding FROM dayu_platform.staged_forward_market_bindings_v1 b
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.outcome_snapshot_id,b.outcome_snapshot_version,b.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash);
    policy_wire:=dayu_platform.parse_pg_retained_canonical_document_v1(policy.policy_bytes);
    IF encode(sha256(policy.policy_bytes),'hex') IS DISTINCT FROM binding.policy_bytes_sha256::text
       OR (to_jsonb(policy)-'policy_bytes') IS DISTINCT FROM jsonb_build_object(
            'threshold_policy_version',common.threshold_policy_version,'threshold_policy_sha256',common.threshold_policy_sha256,
            'return_method_version',common.return_method_version,'return_window_seconds',common.return_window_seconds,
            'return_anchor_kind',common.return_anchor_kind,'return_anchor_timezone',common.return_anchor_timezone,
            'brief_policy_version',common.brief_policy_version,'brief_policy_sha256',common.brief_policy_sha256,
            'billing_limitation_mode',common.billing_limitation_mode)
       OR (to_jsonb(policy)-'policy_bytes') IS DISTINCT FROM (
            SELECT jsonb_object_agg(j.key,j.value) FROM jsonb_each(policy_wire::jsonb) j
            WHERE (to_jsonb(policy)-'policy_bytes') ? j.key
       ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    source_wire:=dayu_platform._common_forward_missing_source_v1(common,unit,binding);
    expected:=jsonb_populate_record(NULL::dayu_platform.common_forward_return_snapshots,
        to_jsonb(unit)||to_jsonb(common)||jsonb_build_object(
            'benchmark_security_id',binding.benchmark_security_id,
            'forward_snapshot_id',dayu_platform._economic_uuid_v1_internal(
                dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
                    'DAYU_STAGED_COMMON_FORWARD_ID_V1',p_tenant,p_experiment,p_experiment_version,p_experiment_hash,
                    p_snapshot,p_snapshot_version,p_snapshot_hash,p_unit,p_unit_version,p_unit_hash,
                    common.evaluation_policy_sha256),1)),
            'forward_snapshot_version',1,'observation_start_at',common.return_observation_start_at,
            'observation_end_at',common.return_observation_end_at,'timezone_name',common.return_anchor_timezone,
            'source_item_count',json_array_length(source_wire),
            'source_manifest_bytes',dayu_platform.encode_pg_retained_json_value_v1(source_wire,1),
            'source_manifest_root_sha256',dayu_platform._outcome_cut_hash_v1('DAYU_STAGED_COMMON_FORWARD_SOURCES_V1',source_wire::jsonb),
            'missing_reason','FORWARD_SOURCE_ABSENT','state','SEALED','row_version',1,
            'created_at',NULL,'sealed_at',NULL));
    SELECT f.* INTO stored FROM dayu_platform.common_forward_return_snapshots f
    WHERE (f.tenant_id,f.experiment_id,f.experiment_version,f.experiment_config_sha256,
           f.decision_batch_id,f.decision_batch_version,f.decision_batch_sha256,
           f.unit_id,f.unit_version,f.unit_sha256,f.candidate_id,f.security_id,
           f.outcome_snapshot_id,f.outcome_snapshot_version,f.outcome_snapshot_sha256,f.evaluation_policy_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,
          unit.decision_batch_id,unit.decision_batch_version,unit.decision_batch_sha256,
          p_unit,p_unit_version,p_unit_hash,unit.candidate_id,unit.security_id,
          p_snapshot,p_snapshot_version,p_snapshot_hash,common.evaluation_policy_sha256);
    IF FOUND THEN
        expected.created_at:=stored.created_at;
        expected.sealed_at:=stored.created_at;
        expected.forward_snapshot_sha256:=dayu_platform._common_forward_snapshot_hash_v1(expected);
        IF stored.created_at<common.cut_sealed_at OR stored IS DISTINCT FROM expected THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        RETURN stored;
    END IF;
    IF common.snapshot_state IS DISTINCT FROM 'CUT_SEALED' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    expected.created_at:=clock_timestamp();
    expected.sealed_at:=expected.created_at;
    IF expected.created_at<common.cut_sealed_at THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    expected.forward_snapshot_sha256:=dayu_platform._common_forward_snapshot_hash_v1(expected);
    INSERT INTO dayu_platform.common_forward_return_snapshots AS f SELECT (expected).*
        RETURNING f.* INTO STRICT stored;
    IF stored IS DISTINCT FROM expected THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN stored;
EXCEPTION WHEN no_data_found OR too_many_rows OR invalid_text_representation THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform.seal_common_forward_return_snapshot_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash char(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_hash char(64),
    p_unit uuid,p_unit_version bigint,p_unit_hash char(64)
) RETURNS dayu_platform.common_forward_return_snapshots
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    RETURN dayu_platform._seal_common_forward_return_snapshot_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_hash,
        p_snapshot,p_snapshot_version,p_snapshot_hash,p_unit,p_unit_version,p_unit_hash);
END;
$body$;

ALTER FUNCTION dayu_platform._common_forward_snapshot_hash_v1(dayu_platform.common_forward_return_snapshots)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._common_forward_missing_source_v1(dayu_platform.common_outcome_snapshots,
    dayu_platform.quant_experiment_units,dayu_platform.staged_forward_market_bindings_v1) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._seal_common_forward_return_snapshot_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.seal_common_forward_return_snapshot_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION
    dayu_platform._common_forward_snapshot_hash_v1(dayu_platform.common_forward_return_snapshots),
    dayu_platform._common_forward_missing_source_v1(dayu_platform.common_outcome_snapshots,
        dayu_platform.quant_experiment_units,dayu_platform.staged_forward_market_bindings_v1),
    dayu_platform._seal_common_forward_return_snapshot_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character),
    dayu_platform.seal_common_forward_return_snapshot_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION
    dayu_platform.seal_common_forward_return_snapshot_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character)
    TO dayu_platform_system_executor;

GRANT SELECT, UPDATE (row_version) ON dayu_platform.quant_experiment_units TO dayu_platform_function_owner;
GRANT SELECT ON dayu_platform.quant_market_event_snapshots TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,artifact_id,artifact_version,artifact_content_sha256,schema_name,schema_version,
    producer_receipt_schema_name,producer_receipt_schema_version,producer_receipt_sha256,content_mode,
    media_type,inline_bytes,producer_receipt_bytes,state,sealed_at)
    ON dayu_platform.quant_artifacts TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256,
    policy_bytes,threshold_policy_version,threshold_policy_sha256,return_method_version,
    return_window_seconds,return_anchor_kind,return_anchor_timezone,
    brief_policy_version,brief_policy_sha256,billing_limitation_mode,state,sealed_at)
    ON dayu_platform.quant_policy_snapshots TO dayu_platform_function_owner;
GRANT UPDATE (row_version) ON dayu_platform.quant_policy_snapshots TO dayu_platform_function_owner;
GRANT SELECT, INSERT ON dayu_platform.common_forward_return_snapshots TO dayu_platform_function_owner;

CREATE TRIGGER common_forward_no_change_v1 BEFORE UPDATE OR DELETE
ON dayu_platform.common_forward_return_snapshots FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER common_forward_no_truncate_v1 BEFORE TRUNCATE
ON dayu_platform.common_forward_return_snapshots FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.common_forward_return_snapshots ENABLE ALWAYS TRIGGER common_forward_no_change_v1;
ALTER TABLE dayu_platform.common_forward_return_snapshots ENABLE ALWAYS TRIGGER common_forward_no_truncate_v1;

-- The frozen app ACL does not read Q53 base rows. Expose only this same-tenant
-- visibility predicate to the existing Q67 readers; do not broaden Q53 SELECT.
CREATE FUNCTION dayu_platform._common_forward_parent_is_sealed_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash char(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_hash char(64)
) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
    SELECT p_tenant::text=current_setting('app.tenant_id',true)
      AND pg_my_temp_schema()=0
      AND EXISTS (
        SELECT 1 FROM dayu_platform.common_outcome_snapshots s
        WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
               s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash)
          AND s.snapshot_state='SEALED'
    );
$body$;
ALTER FUNCTION dayu_platform._common_forward_parent_is_sealed_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._common_forward_parent_is_sealed_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform._common_forward_parent_is_sealed_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    TO dayu_platform_app,dayu_platform_audit;

CREATE POLICY common_forward_sealed_parent_read_v1 ON dayu_platform.common_forward_return_snapshots AS RESTRICTIVE
FOR SELECT TO dayu_platform_app,dayu_platform_audit
USING (state='SEALED' AND dayu_platform._common_forward_parent_is_sealed_v1(
    tenant_id,experiment_id,experiment_version,experiment_config_sha256,
    outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256
));
