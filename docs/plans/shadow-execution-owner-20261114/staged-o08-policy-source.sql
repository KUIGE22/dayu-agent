-- Independently reviewed, bounded INTERNAL_PRODUCER source for staged O08.
-- The Genesis component registry remains a separate issuer proof. This file
-- never rewrites a retained walker or writes Q02/Q09.
DO $install$
BEGIN
    IF current_user<>session_user OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=session_user AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='STAGED_O08_POLICY_SOURCE_INSTALL_DENIED';
    END IF;
END;
$install$;

CREATE ROLE dayu_o08_policy_source_reviewer NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE SCHEMA dayu_o08_policy_source;
REVOKE ALL ON SCHEMA dayu_o08_policy_source FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT USAGE ON SCHEMA dayu_o08_policy_source TO dayu_platform_function_owner,dayu_o08_policy_source_reviewer;

CREATE FUNCTION dayu_platform._staged_o08_policy_scope_v1(uuid,uuid,bigint) RETURNS character
LANGUAGE sql IMMUTABLE STRICT SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
    SELECT encode(sha256(convert_to('DAYU_STAGED_O08_POLICY_SCOPE_V1','UTF8')||decode('00','hex')||
        dayu_platform.encode_pg_retained_json_value_v1(json_build_array($1,$2,$3),1)),'hex')::character(64);
$body$;
ALTER FUNCTION dayu_platform._staged_o08_policy_scope_v1(uuid,uuid,bigint) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._staged_o08_policy_scope_v1(uuid,uuid,bigint)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_o08_policy_source_reviewer;

CREATE TABLE dayu_o08_policy_source.approvals_v1 (
    tenant_id uuid NOT NULL REFERENCES dayu_platform.organizations(id),
    policy_snapshot_id uuid NOT NULL CHECK (policy_snapshot_id<>'00000000-0000-0000-0000-000000000000'),
    policy_snapshot_version bigint NOT NULL CHECK (policy_snapshot_version>0),
    policy_scope_sha256 character(64) NOT NULL CHECK (policy_scope_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    aggregate_identity jsonb NOT NULL,
    aggregate_raw_sha256 character(64) NOT NULL CHECK (aggregate_raw_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    producer_id uuid NOT NULL CHECK (producer_id<>'00000000-0000-0000-0000-000000000000'),
    producer_profile_binding_sha256 character(64) NOT NULL CHECK (producer_profile_binding_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    producer_configuration_sha256 character(64) NOT NULL CHECK (producer_configuration_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    direct_sources jsonb NOT NULL,
    policy_sources jsonb NOT NULL,
    unit_instrument_sources jsonb NOT NULL,
    review_id uuid NOT NULL UNIQUE CHECK (review_id<>'00000000-0000-0000-0000-000000000000'),
    review_sha256 character(64) NOT NULL CHECK (review_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    approved_at timestamptz NOT NULL,
    PRIMARY KEY (tenant_id,policy_snapshot_id,policy_snapshot_version),
    UNIQUE (tenant_id,policy_scope_sha256),
    CHECK (jsonb_typeof(aggregate_identity)='object' AND jsonb_typeof(direct_sources)='array'
           AND jsonb_typeof(policy_sources)='array' AND jsonb_typeof(unit_instrument_sources)='array'),
    CHECK (octet_length((aggregate_identity::text)||direct_sources::text||policy_sources::text||
                        unit_instrument_sources::text) BETWEEN 1 AND 262144)
);
ALTER TABLE dayu_o08_policy_source.approvals_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_o08_policy_source.approvals_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY o08_approval_owner_read_v1 ON dayu_o08_policy_source.approvals_v1 FOR SELECT
TO dayu_platform_function_owner USING (tenant_id::text=current_setting('app.tenant_id',true));
CREATE POLICY o08_approval_reviewer_append_v1 ON dayu_o08_policy_source.approvals_v1 FOR INSERT
TO dayu_o08_policy_source_reviewer WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));
REVOKE ALL ON TABLE dayu_o08_policy_source.approvals_v1
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,
        dayu_platform_function_owner,dayu_o08_policy_source_reviewer;
GRANT SELECT ON TABLE dayu_o08_policy_source.approvals_v1 TO dayu_platform_function_owner;
GRANT INSERT (tenant_id,policy_snapshot_id,policy_snapshot_version,aggregate_identity,aggregate_raw_sha256,producer_id,
    producer_profile_binding_sha256,producer_configuration_sha256,direct_sources,policy_sources,unit_instrument_sources,
    review_id,review_sha256) ON dayu_o08_policy_source.approvals_v1 TO dayu_o08_policy_source_reviewer;

CREATE FUNCTION dayu_o08_policy_source._guard_approval_v1() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    entry jsonb;
    invalid constant text:='STAGED_O08_POLICY_SOURCE_APPROVAL_INVALID';
BEGIN
    IF TG_OP<>'INSERT' THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    IF NEW.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR current_setting('role',true) IS DISTINCT FROM 'none' OR pg_my_temp_schema()<>0
       OR NOT EXISTS (
           SELECT 1 FROM pg_roles r JOIN pg_auth_members m ON m.member=r.oid
           WHERE r.rolname=session_user AND r.rolcanlogin AND r.rolinherit
             AND NOT (r.rolsuper OR r.rolbypassrls OR r.rolreplication OR r.rolcreaterole OR r.rolcreatedb)
             AND m.roleid='dayu_o08_policy_source_reviewer'::regrole
             AND m.inherit_option AND NOT (m.set_option OR m.admin_option)
             AND NOT EXISTS (SELECT 1 FROM pg_auth_members x WHERE x.member=r.oid AND x.roleid<>m.roleid)
       ) THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='STAGED_O08_POLICY_SOURCE_REVIEW_DENIED'; END IF;
    PERFORM dayu_platform._rr_t_sealedartifactidentityv1_f2d51428(NEW.aggregate_identity::json);
    IF NEW.aggregate_identity->>'tenant_id' IS DISTINCT FROM NEW.tenant_id::text
       OR NEW.aggregate_identity->>'schema_name' IS DISTINCT FROM 'investment.execution-policy-input'
       OR NEW.aggregate_identity->>'schema_version' IS DISTINCT FROM '1'
       OR jsonb_array_length(NEW.direct_sources) IS DISTINCT FROM 4
       OR jsonb_array_length(NEW.policy_sources) IS DISTINCT FROM 8
       OR (jsonb_array_length(NEW.unit_instrument_sources) BETWEEN 1 AND 16) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOR entry IN SELECT value FROM jsonb_array_elements(NEW.direct_sources||NEW.policy_sources||NEW.unit_instrument_sources) LOOP
        IF jsonb_typeof(entry) IS DISTINCT FROM 'object'
           OR (SELECT count(*) FROM jsonb_object_keys(entry))<>2
           OR entry->'source' IS NULL OR jsonb_typeof(entry->'inline_bytes_sha256') IS DISTINCT FROM 'string'
           OR (entry->>'inline_bytes_sha256' COLLATE "C" ~ '^[0-9a-f]{64}$') IS NOT TRUE
           OR entry->'source'->>'tenant_id' IS DISTINCT FROM NEW.tenant_id::text THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        PERFORM dayu_platform._rr_t_sealedartifactidentityv1_f2d51428((entry->'source')::json);
    END LOOP;
    IF (SELECT count(DISTINCT ROW(value->'source'->>'artifact_id',value->'source'->>'artifact_version'))
          FROM jsonb_array_elements(NEW.direct_sources||NEW.policy_sources||NEW.unit_instrument_sources))
       IS DISTINCT FROM (12+jsonb_array_length(NEW.unit_instrument_sources))::bigint THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    NEW.policy_scope_sha256:=dayu_platform._staged_o08_policy_scope_v1(
        NEW.tenant_id,NEW.policy_snapshot_id,NEW.policy_snapshot_version);
    NEW.approved_at:=clock_timestamp();
    RETURN NEW;
END;
$body$;
REVOKE ALL ON FUNCTION dayu_o08_policy_source._guard_approval_v1() FROM PUBLIC;
CREATE TRIGGER o08_approval_insert_v1 BEFORE INSERT ON dayu_o08_policy_source.approvals_v1
    FOR EACH ROW EXECUTE FUNCTION dayu_o08_policy_source._guard_approval_v1();
CREATE TRIGGER o08_approval_no_change_v1 BEFORE UPDATE OR DELETE ON dayu_o08_policy_source.approvals_v1
    FOR EACH ROW EXECUTE FUNCTION dayu_o08_policy_source._guard_approval_v1();
CREATE TRIGGER o08_approval_no_truncate_v1 BEFORE TRUNCATE ON dayu_o08_policy_source.approvals_v1
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_o08_policy_source._guard_approval_v1();
ALTER TABLE dayu_o08_policy_source.approvals_v1 ENABLE ALWAYS TRIGGER o08_approval_insert_v1;
ALTER TABLE dayu_o08_policy_source.approvals_v1 ENABLE ALWAYS TRIGGER o08_approval_no_change_v1;
ALTER TABLE dayu_o08_policy_source.approvals_v1 ENABLE ALWAYS TRIGGER o08_approval_no_truncate_v1;

-- Original FullCanonicalDocument grammar at the unbound THRESHOLD slot only.
-- Use the original scalar/rule codecs with the reviewed closed four-key body.
CREATE FUNCTION dayu_o08_policy_source._check_threshold_v1(p_envelope json) RETURNS void
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
DECLARE
    raw bytea;
    document json;
    invalid constant text:='STAGED_O08_POLICY_SOURCE_INVALID';
BEGIN
    IF json_typeof(p_envelope) IS DISTINCT FROM 'object'
       OR (SELECT count(*) FROM json_each(p_envelope))<>5
       OR (p_envelope->'schema')::jsonb IS DISTINCT FROM
            '{"schema_name":"investment.shadow-threshold-policy","schema_version":1}'::jsonb THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._rr_t_h_44bd7ae6(p_envelope->'semantic_schema_binding_sha256');
    PERFORM dayu_platform._rr_t_canonicalbase64_3e3c31d0(p_envelope->'canonical_bytes_base64');
    PERFORM dayu_platform._rr_t_i64nonnegative_aea0c137(p_envelope->'byte_length');
    PERFORM dayu_platform._rr_t_h_44bd7ae6(p_envelope->'raw_sha256');
    raw:=dayu_platform.decode_pg_retained_canonical_base64_v1(p_envelope->>'canonical_bytes_base64');
    IF octet_length(raw) IS DISTINCT FROM (p_envelope->>'byte_length')::bigint
       OR encode(sha256(raw),'hex') IS DISTINCT FROM p_envelope->>'raw_sha256' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    document:=dayu_platform.parse_pg_retained_canonical_document_v1(raw);
    IF json_typeof(document) IS DISTINCT FROM 'object' OR (SELECT count(*) FROM json_each(document))<>4
       OR document->>'schema_name' IS DISTINCT FROM 'investment.shadow-threshold-policy' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._rr_t_literalinteger_1_d381db59(document->'schema_version');
    PERFORM dayu_platform._rr_t_i64positive_e9bd5965(document->'threshold_policy_version');
    PERFORM dayu_platform._rr_t_sequence_briefthresholdrulev1_50443a6d(document->'rules');
END;
$body$;
ALTER FUNCTION dayu_o08_policy_source._check_threshold_v1(json) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_o08_policy_source._check_threshold_v1(json) FROM PUBLIC;

DO $derive$
DECLARE
    original text;
    replacement text;
    threshold_call constant text:='PERFORM dayu_platform._rr_t_fullcanonicaldocumentv1_48e33ebe(p_value->''threshold_policy'');';
BEGIN
    SELECT p.prosrc INTO STRICT original FROM pg_proc p
    WHERE p.oid=to_regprocedure('dayu_platform._rr_t_executionpolicypayloadv1_416b918a(json)')
      AND p.proowner='dayu_platform_function_owner'::regrole
      AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')=
            '2b57f74adc1063a8bfa4b6caae6da6f2bfbe77daf624bed8c01bc3780944be96';
    IF cardinality(string_to_array(original,threshold_call)) IS DISTINCT FROM 2 THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='STAGED_O08_POLICY_SOURCE_CATALOG_INVALID';
    END IF;
    replacement:=replace(original,threshold_call,
        'PERFORM dayu_o08_policy_source._check_threshold_v1(p_value->''threshold_policy'');');
    EXECUTE format('CREATE FUNCTION dayu_platform._check_staged_o08_full34_v1(p_value json) RETURNS void
        LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on AS %L',replacement);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='STAGED_O08_POLICY_SOURCE_CATALOG_INVALID';
END;
$derive$;
ALTER FUNCTION dayu_platform._check_staged_o08_full34_v1(json) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._check_staged_o08_full34_v1(json)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_o08_policy_source_reviewer;

GRANT SELECT (tenant_id,artifact_id,artifact_version,artifact_content_sha256,schema_name,schema_version,state,media_type,
    content_mode,inline_bytes,resource_reference_bytes,producer_receipt_schema_name,producer_receipt_schema_version,
    producer_receipt_sha256,producer_receipt_bytes,row_version,created_at,sealed_at) ON dayu_platform.quant_artifacts
TO dayu_platform_function_owner;

CREATE FUNCTION dayu_o08_policy_source._read_inline_v1(
    p_tenant uuid,p_identity json,p_raw_sha text,p_expected_schema text,p_approved_at timestamptz
) RETURNS TABLE(raw_bytes bytea,receipt_bytes bytea,document json,created_at timestamptz,sealed_at timestamptz)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    stored record;
    invalid constant text:='STAGED_O08_POLICY_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._rr_t_sealedartifactidentityv1_f2d51428(p_identity);
    IF p_identity->>'tenant_id' IS DISTINCT FROM p_tenant::text
       OR p_identity->>'schema_name' IS DISTINCT FROM p_expected_schema
       OR p_identity->>'schema_version' IS DISTINCT FROM '1' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT a.inline_bytes,a.producer_receipt_bytes,a.created_at,a.sealed_at INTO STRICT stored
    FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256,a.schema_name,a.schema_version,a.state,
           a.producer_receipt_schema_name,a.producer_receipt_schema_version,a.producer_receipt_sha256)
        =(p_tenant,(p_identity->>'artifact_id')::uuid,(p_identity->>'artifact_version')::bigint,
           (p_identity->>'artifact_content_sha256')::character(64),p_expected_schema,1,'SEALED',
           p_identity->>'producer_receipt_schema_name',(p_identity->>'producer_receipt_schema_version')::integer,
           (p_identity->>'producer_receipt_sha256')::character(64))
      AND a.media_type='application/json' AND a.content_mode='INLINE' AND a.resource_reference_bytes IS NULL AND a.row_version=2
      AND octet_length(a.inline_bytes) BETWEEN 1 AND 131072
      AND octet_length(a.producer_receipt_bytes) BETWEEN 1 AND 131072;
    IF (isfinite(stored.created_at) AND isfinite(stored.sealed_at)
        AND stored.created_at<=stored.sealed_at AND stored.sealed_at<=p_approved_at) IS NOT TRUE
       OR encode(sha256(stored.inline_bytes),'hex') IS DISTINCT FROM p_raw_sha
       OR encode(sha256(stored.producer_receipt_bytes),'hex') IS DISTINCT FROM p_identity->>'producer_receipt_sha256' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    raw_bytes:=stored.inline_bytes;
    receipt_bytes:=stored.producer_receipt_bytes;
    document:=dayu_platform.parse_pg_retained_canonical_document_v1(raw_bytes);
    created_at:=stored.created_at;
    sealed_at:=stored.sealed_at;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_o08_policy_source._read_inline_v1(uuid,json,text,text,timestamptz) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_o08_policy_source._read_inline_v1(uuid,json,text,text,timestamptz) FROM PUBLIC;

CREATE FUNCTION dayu_o08_policy_source._native_receipt_v1(
    p_approval dayu_o08_policy_source.approvals_v1,p_identity json,p_receipt_bytes bytea,p_document json,
    p_created_at timestamptz,p_sealed_at timestamptz
) RETURNS json LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET TimeZone='UTC'
AS $body$
DECLARE
    receipt json;
    auth json;
    producer jsonb;
    invalid constant text:='STAGED_O08_POLICY_SOURCE_INVALID';
BEGIN
    receipt:=dayu_platform.check_pg_retained_original_receipt_v1(json_build_object(
        'source',p_identity,'media_type','application/json','content_mode','INLINE',
        'producer_receipt_bytes_hex',encode(p_receipt_bytes,'hex')));
    producer:=(receipt->'producer')::jsonb;
    auth:=receipt->'authentication';
    IF (producer-'producer_id') IS DISTINCT FROM (p_document->'header'->'profile')::jsonb
       OR producer->>'producer_id' IS DISTINCT FROM p_approval.producer_id::text
       OR producer->>'profile_binding_sha256' IS DISTINCT FROM p_approval.producer_profile_binding_sha256::text
       OR producer->>'producer_configuration_sha256' IS DISTINCT FROM p_approval.producer_configuration_sha256::text
       OR auth->>'kind' IS DISTINCT FROM 'INTERNAL_PRODUCER'
       OR auth->>'authority_route' IS DISTINCT FROM 'investment.staged-o08-policy-source'
       OR auth->>'authority_binding_sha256' IS DISTINCT FROM p_approval.policy_scope_sha256::text
       OR auth->>'execution_schema_name' IS DISTINCT FROM 'investment.staged-o08-policy-source-execution'
       OR auth->>'execution_schema_version' IS DISTINCT FROM '1'
       OR ((receipt->>'issued_at')::timestamptz BETWEEN p_created_at AND p_sealed_at) IS NOT TRUE
       OR dayu_platform.decode_pg_retained_canonical_base64_v1(auth->>'execution_bytes_base64')
            IS DISTINCT FROM dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
                p_approval.tenant_id,p_approval.policy_snapshot_id,p_approval.policy_snapshot_version),1) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN receipt;
END;
$body$;
ALTER FUNCTION dayu_o08_policy_source._native_receipt_v1(
    dayu_o08_policy_source.approvals_v1,json,bytea,json,timestamptz,timestamptz)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_o08_policy_source._native_receipt_v1(
    dayu_o08_policy_source.approvals_v1,json,bytea,json,timestamptz,timestamptz) FROM PUBLIC;

CREATE FUNCTION dayu_o08_policy_source._assert_direct_leaf_v1(
    p_approval dayu_o08_policy_source.approvals_v1,p_identity json,p_raw bytea,p_receipt bytea
) RETURNS void LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
BEGIN
    IF p_identity->>'producer_receipt_schema_name' IS DISTINCT FROM 'investment.staged-o08-direct-source-receipt'
       OR p_identity->>'producer_receipt_schema_version' IS DISTINCT FROM '1'
       OR encode(sha256(p_raw),'hex') IS DISTINCT FROM p_identity->>'artifact_content_sha256'
       OR p_receipt IS DISTINCT FROM dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
            'schema_name','investment.staged-o08-direct-source-receipt','schema_version',1,
            'tenant_id',p_approval.tenant_id,'artifact_id',p_identity->'artifact_id',
            'artifact_version',p_identity->'artifact_version','artifact_content_sha256',p_identity->'artifact_content_sha256',
            'producer_id',p_approval.producer_id,'policy_scope_sha256',p_approval.policy_scope_sha256::text,
            'authentication','INTERNAL_PRODUCER'),1) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='STAGED_O08_POLICY_SOURCE_INVALID';
    END IF;
END;
$body$;
ALTER FUNCTION dayu_o08_policy_source._assert_direct_leaf_v1(dayu_o08_policy_source.approvals_v1,json,bytea,bytea)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_o08_policy_source._assert_direct_leaf_v1(dayu_o08_policy_source.approvals_v1,json,bytea,bytea)
    FROM PUBLIC;

CREATE FUNCTION dayu_platform._read_staged_o08_policy_source_v1(
    p_tenant uuid,p_artifact uuid,p_artifact_version bigint,p_content_sha character,p_policy_scope_sha character
) RETURNS TABLE(
    policy_bytes bytea,aggregate_identity json,producer_receipt_sha256 character,direct_sources json,policy_sources json
)
LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    approval dayu_o08_policy_source.approvals_v1%ROWTYPE;
    aggregate record;
    parent record;
    leaf record;
    receipt json;
    parent_receipt json;
    document json;
    parent_sources json[];
    unit_sources json[];
    direct json[]:=ARRAY[]::json[];
    components json[]:=ARRAY[]::json[];
    roster json[];
    direct_documents json[]:=ARRAY[]::json[];
    direct_receipts json[]:=ARRAY[]::json[];
    identities json[];
    entry jsonb;
    identity json;
    source json;
    threshold_raw bytea;
    threshold_document json;
    strategy_plan json;
    strategy_plan_sha text;
    strategy_securities text[];
    unit_securities text[];
    strategy_ordered boolean;
    unit_ordered boolean;
    strategy_total numeric;
    position integer;
    component_hash text;
    roles constant text[]:=ARRAY['STRATEGY_WEIGHTS','UNIT_POLICY_MANIFEST','CALENDAR','TIMEZONE_MATERIAL'];
    schemas constant text[]:=ARRAY['investment.strategy-weight-source','investment.execution-unit-policy-manifest',
        'investment.shadow-market-calendar','investment.shadow-timezone-material'];
    kinds constant text[]:=ARRAY['EXECUTION','FEE','RISK','THRESHOLD','RETURN','BRIEF','BILLING','LIMITS'];
    invalid constant text:='STAGED_O08_POLICY_SOURCE_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR p_tenant IS NULL
       OR p_tenant::text IS DISTINCT FROM current_setting('app.tenant_id',true) OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    SELECT a.* INTO approval FROM dayu_o08_policy_source.approvals_v1 a
    WHERE (a.tenant_id,a.policy_scope_sha256)=(p_tenant,p_policy_scope_sha);
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='STAGED_O08_POLICY_SOURCE_APPROVAL_UNAVAILABLE';
    END IF;
    aggregate_identity:=approval.aggregate_identity::json;
    IF ((aggregate_identity->>'artifact_id')::uuid,(aggregate_identity->>'artifact_version')::bigint,
        aggregate_identity->>'artifact_content_sha256')
       IS DISTINCT FROM (p_artifact,p_artifact_version,p_content_sha::text)
       OR approval.policy_scope_sha256 IS DISTINCT FROM dayu_platform._staged_o08_policy_scope_v1(
          p_tenant,approval.policy_snapshot_id,approval.policy_snapshot_version) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT * INTO STRICT aggregate FROM dayu_o08_policy_source._read_inline_v1(
        p_tenant,aggregate_identity,approval.aggregate_raw_sha256::text,'investment.execution-policy-input',approval.approved_at);
    document:=aggregate.document;
    PERFORM dayu_platform._check_staged_o08_full34_v1(document);
    receipt:=dayu_o08_policy_source._native_receipt_v1(approval,aggregate_identity,aggregate.receipt_bytes,document,
        aggregate.created_at,aggregate.sealed_at);
    IF document->'header'->>'tenant_id' IS DISTINCT FROM p_tenant::text
       OR (document->'header'->'schema')::jsonb IS DISTINCT FROM
          '{"schema_name":"investment.execution-policy-input","schema_version":1}'::jsonb
       OR (document->'risk_t1_fallback'->'schema')::jsonb IS DISTINCT FROM
          '{"schema_name":"investment.risk-t1-fallback-policy","schema_version":1}'::jsonb
       OR (document->'brief_policy'->'schema')::jsonb IS DISTINCT FROM
          '{"schema_name":"investment.human-brief-policy","schema_version":1}'::jsonb
       OR document->>'risk_t1_fallback_sha256' IS DISTINCT FROM document->'risk_t1_fallback'->>'raw_sha256'
       OR document->>'brief_policy_sha256' IS DISTINCT FROM document->'brief_policy'->>'raw_sha256'
       OR document->'knowledge'->>'timezone_name' IS DISTINCT FROM 'UTC'
       OR ((document->'knowledge'->>'as_of_at')::timestamptz <=
           (document->'knowledge'->>'cutoff_at')::timestamptz) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    threshold_raw:=dayu_platform.decode_pg_retained_canonical_base64_v1(document->'threshold_policy'->>'canonical_bytes_base64');
    threshold_document:=dayu_platform.parse_pg_retained_canonical_document_v1(threshold_raw);
    IF document->>'threshold_policy_version' IS DISTINCT FROM threshold_document->>'threshold_policy_version'
       OR document->>'threshold_policy_sha256' IS DISTINCT FROM encode(sha256(
            convert_to('DAYU_SHADOW_THRESHOLD_POLICY_SEMANTIC_V1','UTF8')||decode('00','hex')||threshold_raw),'hex') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    identities:=ARRAY[document->'strategy_weight_source',document->'unit_policy_manifest',
                      document->'knowledge'->'calendar',document->'knowledge'->'timezone_material'];
    FOR position IN 1..4 LOOP
        entry:=approval.direct_sources->(position-1);
        identity:=identities[position];
        IF identity::jsonb IS DISTINCT FROM entry->'source' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        SELECT * INTO STRICT parent FROM dayu_o08_policy_source._read_inline_v1(
            p_tenant,identity,entry->>'inline_bytes_sha256',schemas[position],approval.approved_at);
        IF position<=2 THEN
            parent_receipt:=dayu_o08_policy_source._native_receipt_v1(approval,identity,parent.receipt_bytes,parent.document,
                parent.created_at,parent.sealed_at);
        ELSE
            PERFORM dayu_o08_policy_source._assert_direct_leaf_v1(approval,identity,parent.raw_bytes,parent.receipt_bytes);
            parent_receipt:=NULL;
        END IF;
        direct:=array_append(direct,dayu_platform.binding_pg_retained_source_v1(identity,roles[position],position-1));
        direct_documents:=array_append(direct_documents,parent.document);
        direct_receipts:=array_append(direct_receipts,parent_receipt);
    END LOOP;

    -- The staged strategy profile admits a reviewed local programme with no
    -- external evidence. Native non-empty strategy extraction remains closed.
    PERFORM dayu_platform._rr_t_strategyweightpayloadv1_bc6ce0cb(direct_documents[1]);
    PERFORM dayu_platform.check_pg_retained_whole_source_set_v1(direct_documents[1]->'programme'->'evidence_sources',
        p_tenant,direct_documents[1]->'header'->'schema',ARRAY[json_build_object('kind','FIELD','name','programme'),
            json_build_object('kind','FIELD','name','evidence_sources')]);
    PERFORM dayu_platform.check_pg_retained_whole_source_set_v1(direct_documents[1]->'sources',
        p_tenant,direct_documents[1]->'header'->'schema',ARRAY[json_build_object('kind','FIELD','name','sources')]);
    IF direct_documents[1]->'header'->>'tenant_id' IS DISTINCT FROM p_tenant::text
       OR (direct_documents[1]->'header'->'schema')::jsonb IS DISTINCT FROM
            '{"schema_name":"investment.strategy-weight-source","schema_version":1}'::jsonb
       OR (direct_documents[1]->'programme'->'declaration'->'schema')::jsonb IS DISTINCT FROM
            '{"schema_name":"investment.nav-weight-programme-declaration","schema_version":1}'::jsonb
       OR (direct_documents[1]->'programme'->'evidence_sources'->'sources')::jsonb IS DISTINCT FROM '[]'::jsonb
       OR (direct_documents[1]->'sources'->'sources')::jsonb IS DISTINCT FROM '[]'::jsonb
       OR (direct_receipts[1]->'source_refs')::jsonb IS DISTINCT FROM '[]'::jsonb
       OR dayu_platform.hash_pg_retained_candidate_business_content_v1(
          identities[1],direct_documents[1],'INLINE',NULL,ARRAY[]::json[])
          IS DISTINCT FROM identities[1]->>'artifact_content_sha256' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    parent_sources:=dayu_platform.sources_pg_retained_execution_unit_policy_manifest_v1(
        direct_documents[2],identities[2],direct_receipts[2]);
    IF dayu_platform.encode_pg_retained_json_value_v1(to_json(parent_sources),1) IS DISTINCT FROM
          dayu_platform.encode_pg_retained_json_value_v1(direct_receipts[2]->'source_refs',1)
       OR dayu_platform.hash_pg_retained_candidate_business_content_v1(
          identities[2],direct_documents[2],'INLINE',NULL,parent_sources)
          IS DISTINCT FROM identities[2]->>'artifact_content_sha256'
       OR json_array_length(direct_documents[2]->'unit_policies') IS DISTINCT FROM (document->>'unit_policy_count')::bigint
       OR (document->>'unit_policy_count')::bigint<1
       OR document->>'unit_policy_manifest_root_sha256' IS DISTINCT FROM identities[2]->>'artifact_content_sha256'
       OR (direct_documents[2]->'currency_unit')::jsonb IS DISTINCT FROM (document->'currency_unit')::jsonb
       OR (direct_documents[2]->'knowledge')::jsonb IS DISTINCT FROM (document->'knowledge')::jsonb
       OR (direct_documents[2]->'strategy_weights_source')::jsonb IS DISTINCT FROM identities[1]::jsonb THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- The reviewed staged W01 profile commits the canonical array itself.
    strategy_plan:=direct_documents[1]->'strategy_weight_plan';
    strategy_plan_sha:=encode(sha256(dayu_platform.encode_pg_retained_json_value_v1(strategy_plan,1)),'hex');
    IF strategy_plan_sha IS DISTINCT FROM direct_documents[1]->>'target_weight_plan_root_sha256'
       OR strategy_plan_sha IS DISTINCT FROM document->>'target_weight_plan_root_sha256' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid,DETAIL='STRATEGY_WEIGHT_PLAN_ROOT_MISMATCH';
    END IF;
    SELECT array_agg(w.security_id ORDER BY w.ordinality),sum(w.weight::numeric),
           bool_and(w.previous_security IS NULL OR w.previous_security COLLATE "C"<w.security_id COLLATE "C")
    INTO strategy_securities,strategy_total,strategy_ordered
    FROM (
        SELECT weight.value->>'security_id' AS security_id,(weight.value->>'target_weight_ppm')::integer AS weight,
               weight.ordinality,lag(weight.value->>'security_id') OVER (ORDER BY weight.ordinality) AS previous_security
        FROM json_array_elements(strategy_plan) WITH ORDINALITY weight
    ) w;
    SELECT array_agg(encode(uuid_send((u.value->>'security_id')::uuid),'hex') ORDER BY u.ordinality),
           bool_and((u.value->>'ordinal')::bigint=u.ordinality-1)
    INTO unit_securities,unit_ordered
    FROM json_array_elements(direct_documents[2]->'unit_policies') WITH ORDINALITY u;
    IF strategy_ordered IS NOT TRUE OR unit_ordered IS NOT TRUE OR strategy_securities IS DISTINCT FROM unit_securities THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid,DETAIL='STRATEGY_WEIGHT_UNIT_ROSTER_MISMATCH';
    END IF;
    -- The original W01 item codec bounds every weight to [0, 1000000].
    IF (strategy_total BETWEEN 0 AND 1000000) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid,DETAIL='STRATEGY_WEIGHT_PLAN_TOTAL_INVALID';
    END IF;
    unit_sources:=ARRAY[direct[1]];
    FOR entry IN SELECT value FROM jsonb_array_elements(approval.unit_instrument_sources) LOOP
        identity:=(entry->'source')::json;
        SELECT * INTO STRICT leaf FROM dayu_o08_policy_source._read_inline_v1(
            p_tenant,identity,entry->>'inline_bytes_sha256','investment.shadow-instrument-map',approval.approved_at);
        PERFORM dayu_o08_policy_source._assert_direct_leaf_v1(approval,identity,leaf.raw_bytes,leaf.receipt_bytes);
        -- This staged map has one security record. Every historical and
        -- execution reference to it must use that exact mapping and record.
        IF (
            SELECT count(*)>0 AND bool_and((
                (instrument_ref.value->'mapping_version')::jsonb='1'::jsonb
                AND (instrument_ref.value->'record_ordinal')::jsonb='0'::jsonb
                AND leaf.document::jsonb=jsonb_build_object(
                    'schema_name','investment.shadow-instrument-map','schema_version',1,
                    'mapping_id',instrument_ref.value->'mapping_id','mapping_version',1,
                    'records',jsonb_build_array(jsonb_build_object(
                        'ordinal',0,'security_id',unit.value->'security_id')))) IS TRUE)
            FROM json_array_elements(direct_documents[2]->'unit_policies') unit
            CROSS JOIN LATERAL (VALUES (unit.value->'historical_instrument'),
                                       (unit.value->'execution_instrument')) instrument_ref(value)
            WHERE (instrument_ref.value->'source')::jsonb=identity::jsonb
        ) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        unit_sources:=array_append(unit_sources,
            dayu_platform.binding_pg_retained_source_v1(identity,'INSTRUMENT',cardinality(unit_sources)));
    END LOOP;
    unit_sources:=unit_sources||ARRAY[
        dayu_platform.binding_pg_retained_source_v1(identities[3],'CALENDAR',cardinality(unit_sources)),
        dayu_platform.binding_pg_retained_source_v1(identities[4],'TIMEZONE_MATERIAL',cardinality(unit_sources)+1)];
    IF dayu_platform.encode_pg_retained_json_value_v1(to_json(unit_sources),1) IS DISTINCT FROM
          dayu_platform.encode_pg_retained_json_value_v1(to_json(parent_sources),1)
       OR (direct_documents[4])::jsonb IS DISTINCT FROM '{"timezone_name":"UTC"}'::jsonb
       OR json_typeof(direct_documents[3]) IS DISTINCT FROM 'object'
       OR (SELECT count(*) FROM json_each(direct_documents[3]))<>3
       OR direct_documents[3]->>'schema' IS DISTINCT FROM 'investment.shadow-market-calendar.v1'
       OR direct_documents[3]->>'timezone' IS DISTINCT FROM 'UTC'
       OR json_typeof(direct_documents[3]->'days') IS DISTINCT FROM 'array'
       OR (json_array_length(direct_documents[3]->'days') BETWEEN 1 AND 366) IS NOT TRUE
       OR EXISTS (
         SELECT 1 FROM (
           SELECT day.value,lag(day.value->>'market_date') OVER (ORDER BY day.ordinality) AS previous_day
           FROM json_array_elements(direct_documents[3]->'days') WITH ORDINALITY AS day
         ) d WHERE json_typeof(d.value) IS DISTINCT FROM 'object'
           OR (SELECT count(*) FROM json_each(d.value))<>2
           OR (d.value->>'market_date' COLLATE "C" ~ '^[0-9]{4}-[0-9]{2}-[0-9]{2}$') IS NOT TRUE
           OR (d.value->>'open_pg_us' COLLATE "C" ~ '^-?(0|[1-9][0-9]{0,17})$') IS NOT TRUE
           OR (d.value->>'market_date')::date <= d.previous_day::date
           OR (timestamp '2000-01-01'+(d.value->>'open_pg_us')::bigint*interval '1 microsecond')::date
                  IS DISTINCT FROM (d.value->>'market_date')::date
       ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    FOR position IN 1..8 LOOP
        entry:=approval.policy_sources->(position-1);
        identity:=(entry->'source')::json;
        SELECT * INTO STRICT parent FROM dayu_o08_policy_source._read_inline_v1(
            p_tenant,identity,entry->>'inline_bytes_sha256','investment.shadow-policy-component',approval.approved_at);
        IF (parent.document->>'tenant_id',parent.document->>'schema_name',parent.document->>'schema_version',
            parent.document->>'kind') IS DISTINCT FROM
           (p_tenant::text,'investment.shadow-policy-component','1',kinds[position])
           OR identity->>'producer_receipt_schema_name' IS DISTINCT FROM 'investment.artifact-producer-receipt'
           OR identity->>'producer_receipt_schema_version' IS DISTINCT FROM '1' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        -- Exact Genesis8 INLINE bytes; the registry verifies publisher origin independently.
        component_hash:=encode(sha256(convert_to('DAYU_PG_RETAINED_BUSINESS_CONTENT_V1','UTF8')||decode('00','hex')||
            dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
                'schema_name','investment.shadow-policy-component','schema_version',1,
                'profile_name','SHADOW_SOURCE_BOOTSTRAP_V1','profile_version',1),1)||decode('00','hex')||
            dayu_platform.encode_pg_retained_json_value_v1(json_build_object('logical_document',parent.document,
                'storage',json_build_object('kind','INLINE'),'source_refs','[]'::json),1)),'hex');
        IF component_hash IS DISTINCT FROM identity->>'artifact_content_sha256' THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        components:=array_append(components,
            dayu_platform.binding_pg_retained_source_v1(identity,'POLICY_SOURCE',position+3));
    END LOOP;
    roster:=dayu_platform.firstunique_pg_retained_roster_v1(direct||components);
    IF cardinality(roster) IS DISTINCT FROM 12 OR dayu_platform.encode_pg_retained_json_value_v1(to_json(roster),1)
            IS DISTINCT FROM dayu_platform.encode_pg_retained_json_value_v1(document->'sources'->'sources',1)
       OR dayu_platform.encode_pg_retained_json_value_v1(to_json(roster),1)
            IS DISTINCT FROM dayu_platform.encode_pg_retained_json_value_v1(receipt->'source_refs',1)
       OR dayu_platform.hash_pg_retained_candidate_business_content_v1(
          aggregate_identity,document,'INLINE',NULL,roster) IS DISTINCT FROM p_content_sha::text THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform.check_pg_retained_whole_source_set_v1(document->'sources',p_tenant,
        document->'header'->'schema',ARRAY[json_build_object('kind','FIELD','name','sources')]);
    policy_bytes:=aggregate.raw_bytes;
    producer_receipt_sha256:=(aggregate_identity->>'producer_receipt_sha256')::character(64);
    direct_sources:=to_json(direct);
    policy_sources:=to_json(components);
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN check_violation THEN
    IF SQLERRM=invalid THEN RAISE; END IF;
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_platform._read_staged_o08_policy_source_v1(uuid,uuid,bigint,character,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_staged_o08_policy_source_v1(uuid,uuid,bigint,character,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_o08_policy_source_reviewer;
