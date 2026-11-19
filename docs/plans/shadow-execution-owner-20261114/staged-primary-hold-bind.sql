-- Install in the same administrator transaction as staged-primary-hold-bind-owners.sql.
-- The provisioner replaces the single marker with verified lowerhex byte literals.

CREATE FUNCTION dayu_platform._staged_primary_bind_deliveries_v1() RETURNS bytea[]
LANGUAGE SQL IMMUTABLE PARALLEL SAFE
SET search_path = pg_catalog
AS $sql$
    SELECT ARRAY[NULL::bytea /* PRIMARY_HOLD_BIND_DELIVERY_LITERALS */]
$sql$;

CREATE FUNCTION dayu_platform._staged_primary_bind_json_v1(value jsonb) RETURNS text
LANGUAGE plpgsql IMMUTABLE STRICT PARALLEL SAFE
SET search_path = pg_catalog
AS $fn$
DECLARE
    scalar text;
    rendered text;
BEGIN
    CASE pg_catalog.jsonb_typeof(value)
    WHEN 'object' THEN
        SELECT '{' || coalesce(pg_catalog.string_agg(
            pg_catalog.to_json(field.key)::text || ':' || dayu_platform._staged_primary_bind_json_v1(field.value),
            ',' ORDER BY field.key COLLATE "C"), '') || '}'
        INTO rendered FROM pg_catalog.jsonb_each(value) AS field;
        IF EXISTS (SELECT 1 FROM pg_catalog.jsonb_object_keys(value) AS k(key) WHERE NOT (k.key IS NFC NORMALIZED)) THEN
            RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='PRIMARY_HOLD_BIND_INPUT_INVALID';
        END IF;
    WHEN 'array' THEN
        SELECT '[' || coalesce(pg_catalog.string_agg(
            dayu_platform._staged_primary_bind_json_v1(field.value), ',' ORDER BY field.ordinal), '') || ']'
        INTO rendered FROM pg_catalog.jsonb_array_elements(value) WITH ORDINALITY AS field(value, ordinal);
    WHEN 'string' THEN
        scalar := value #>> '{}';
        IF NOT (scalar IS NFC NORMALIZED) THEN
            RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='PRIMARY_HOLD_BIND_INPUT_INVALID';
        END IF;
        rendered := pg_catalog.to_json(scalar)::text;
    WHEN 'number' THEN
        scalar := value #>> '{}';
        IF scalar COLLATE "C" !~ '^(0|-?[1-9][0-9]*)$' THEN
            RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='PRIMARY_HOLD_BIND_INPUT_INVALID';
        END IF;
        rendered := scalar;
    WHEN 'boolean' THEN
        rendered := value #>> '{}';
    WHEN 'null' THEN
        rendered := 'null';
    END CASE;
    RETURN rendered;
END
$fn$;

CREATE FUNCTION dayu_platform._staged_primary_bind_utf8_v1(value jsonb) RETURNS bytea
LANGUAGE SQL IMMUTABLE STRICT PARALLEL SAFE
SET search_path = pg_catalog
AS $sql$
    SELECT pg_catalog.convert_to(dayu_platform._staged_primary_bind_json_v1(value), 'UTF8')
$sql$;

CREATE FUNCTION dayu_platform._staged_primary_bind_parse_v1(p_raw bytea) RETURNS jsonb
LANGUAGE plpgsql IMMUTABLE STRICT PARALLEL SAFE
SET search_path = pg_catalog
AS $fn$
DECLARE
    parsed jsonb;
BEGIN
    IF pg_catalog.octet_length(p_raw) NOT BETWEEN 2 AND 1048576 THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='PRIMARY_HOLD_BIND_INPUT_INVALID';
    END IF;
    parsed := pg_catalog.convert_from(p_raw, 'UTF8')::jsonb;
    IF pg_catalog.jsonb_typeof(parsed) <> 'object'
       OR dayu_platform._staged_primary_bind_utf8_v1(parsed) IS DISTINCT FROM p_raw THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='PRIMARY_HOLD_BIND_INPUT_INVALID';
    END IF;
    RETURN parsed;
END
$fn$;

CREATE FUNCTION dayu_platform._staged_primary_bind_domain_v1(p_domain text, p_raw bytea) RETURNS bytea
LANGUAGE SQL IMMUTABLE STRICT PARALLEL SAFE
SET search_path = pg_catalog
AS $sql$
    SELECT pg_catalog.convert_to(p_domain, 'UTF8') || pg_catalog.decode('00','hex') || p_raw
$sql$;

CREATE FUNCTION dayu_platform._staged_primary_bind_sha_v1(value bytea) RETURNS text
LANGUAGE SQL IMMUTABLE STRICT PARALLEL SAFE
SET search_path = pg_catalog
AS $sql$
    SELECT pg_catalog.encode(pg_catalog.sha256(value), 'hex')
$sql$;

CREATE FUNCTION dayu_platform._staged_primary_bind_uuid_v1(value uuid) RETURNS text
LANGUAGE SQL IMMUTABLE STRICT PARALLEL SAFE
SET search_path = pg_catalog
AS $sql$
    SELECT pg_catalog.replace(value::text, '-', '')
$sql$;

CREATE FUNCTION dayu_platform._staged_primary_bind_uuid8_v1(value text) RETURNS uuid
LANGUAGE SQL IMMUTABLE STRICT PARALLEL SAFE
SET search_path = pg_catalog
AS $sql$
    WITH raw AS (SELECT pg_catalog.substring(pg_catalog.decode(value,'hex'),1,16) AS bytes)
    SELECT pg_catalog.encode(pg_catalog.set_byte(
        pg_catalog.set_byte(bytes,6,(pg_catalog.get_byte(bytes,6) & 15) | 128),
        8,(pg_catalog.get_byte(bytes,8) & 63) | 128),'hex')::uuid
    FROM raw
$sql$;

CREATE FUNCTION dayu_platform._staged_primary_bind_us_v1(value timestamptz) RETURNS bigint
LANGUAGE SQL IMMUTABLE STRICT PARALLEL SAFE
SET search_path = pg_catalog
AS $sql$
    SELECT (EXTRACT(EPOCH FROM value)*1000000)::bigint
$sql$;

CREATE FUNCTION dayu_platform._staged_primary_bind_iso_v1(value timestamptz) RETURNS text
LANGUAGE SQL STABLE STRICT PARALLEL SAFE
SET search_path = pg_catalog
AS $sql$
    SELECT pg_catalog.to_char(value AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS') ||
        CASE WHEN fraction = '000000' THEN '' ELSE '.' || fraction END || '+00:00'
    FROM (SELECT pg_catalog.to_char(value AT TIME ZONE 'UTC', 'US') AS fraction) AS micros
$sql$;

CREATE FUNCTION dayu_platform._staged_primary_bind_frame_v1(p_domain text, VARIADIC p_fields bytea[]) RETURNS text
LANGUAGE SQL IMMUTABLE STRICT PARALLEL SAFE
SET search_path = pg_catalog
AS $sql$
    SELECT dayu_platform._staged_primary_bind_sha_v1(dayu_platform.canonical_frame_v1(
        pg_catalog.convert_to(p_domain,'UTF8')) ||
        pg_catalog.string_agg(dayu_platform.canonical_frame_v1(field.value), ''::bytea ORDER BY field.ordinal))
    FROM pg_catalog.unnest(p_fields) WITH ORDINALITY AS field(value, ordinal)
$sql$;

CREATE FUNCTION dayu_platform._staged_primary_hold_fingerprints_v1(
    p_tenant uuid, p_budget_key bytea, p_subject_id uuid, p_subject_version bigint, p_subject_sha256 text,
    p_invocation_id uuid, p_invocation_version bigint, p_hold_minor numeric
) RETURNS TABLE(reservation_id uuid, reservation_fingerprint text, effect_fingerprint text)
LANGUAGE plpgsql IMMUTABLE STRICT PARALLEL SAFE SECURITY DEFINER
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $fn$
DECLARE
    tenant_hex bytea := pg_catalog.convert_to(dayu_platform._staged_primary_bind_uuid_v1(p_tenant),'UTF8');
    invocation_hex bytea := pg_catalog.convert_to(dayu_platform._staged_primary_bind_uuid_v1(p_invocation_id),'UTF8');
    subject_hex bytea := pg_catalog.convert_to(dayu_platform._staged_primary_bind_uuid_v1(p_subject_id),'UTF8');
    subject_version bytea := pg_catalog.convert_to(p_subject_version::text,'UTF8');
    subject_sha bytea := pg_catalog.convert_to(p_subject_sha256,'UTF8');
    reservation_hex bytea;
    amount bytea;
BEGIN
    IF p_tenant = '00000000-0000-0000-0000-000000000000'::uuid
       OR p_subject_id = '00000000-0000-0000-0000-000000000000'::uuid
       OR p_invocation_id = '00000000-0000-0000-0000-000000000000'::uuid
       OR p_subject_version <> 1 OR p_invocation_version <> 1
       OR p_subject_sha256 COLLATE "C" !~ '^[0-9a-f]{64}$'
       OR p_hold_minor NOT BETWEEN 0 AND 99999999999999999999999999999999999999
       OR pg_catalog.trunc(p_hold_minor) <> p_hold_minor THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='PRIMARY_HOLD_BIND_INPUT_INVALID';
    END IF;
    amount := pg_catalog.convert_to(pg_catalog.trim_scale(p_hold_minor)::text,'UTF8');
    reservation_id := dayu_platform._staged_primary_bind_uuid8_v1(
        dayu_platform._staged_primary_bind_frame_v1('dayu.investment.staged-primary-reservation-id/v1',
            tenant_hex,p_budget_key,subject_sha,invocation_hex,'1'::bytea));
    reservation_hex := pg_catalog.convert_to(dayu_platform._staged_primary_bind_uuid_v1(reservation_id),'UTF8');
    reservation_fingerprint := dayu_platform._staged_primary_bind_frame_v1(
        'dayu.investment.staged-primary-hold-reservation/v1',
        tenant_hex,p_budget_key,subject_hex,subject_version,subject_sha,invocation_hex,'1'::bytea,reservation_hex,amount);
    effect_fingerprint := dayu_platform._staged_primary_bind_frame_v1(
        'dayu.investment.staged-primary-hold-effect/v1',
        tenant_hex,p_budget_key,subject_hex,subject_version,subject_sha,reservation_hex,
        pg_catalog.convert_to(reservation_fingerprint,'UTF8'),'0'::bytea,'HOLD_COMMITTED'::bytea,amount);
    RETURN NEXT;
END
$fn$;

CREATE FUNCTION dayu_platform._staged_primary_bind_document_v1(p_schema text, p_raw bytea) RETURNS jsonb
LANGUAGE SQL IMMUTABLE STRICT PARALLEL SAFE
SET search_path = pg_catalog
AS $sql$
    SELECT pg_catalog.jsonb_build_object(
        'canonical_bytes', pg_catalog.replace(pg_catalog.encode(p_raw,'base64'), E'\n',''),
        'schema_name', p_schema, 'schema_version', 1, 'sha256', dayu_platform._staged_primary_bind_sha_v1(p_raw))
$sql$;

CREATE FUNCTION dayu_platform._staged_primary_bind_unwrap_v1(p_document jsonb, p_schema text) RETURNS bytea
LANGUAGE plpgsql IMMUTABLE STRICT PARALLEL SAFE
SET search_path = pg_catalog
AS $fn$
DECLARE
    raw bytea;
BEGIN
    raw := pg_catalog.decode(p_document->>'canonical_bytes', 'base64');
    IF p_document IS DISTINCT FROM dayu_platform._staged_primary_bind_document_v1(p_schema, raw) THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='PRIMARY_HOLD_BIND_INPUT_INVALID';
    END IF;
    PERFORM dayu_platform._staged_primary_bind_parse_v1(raw);
    RETURN raw;
END
$fn$;

CREATE FUNCTION dayu_platform._resolve_staged_primary_bind_delivery_v1(p_tenant uuid,p_job uuid,p_key text)
RETURNS bytea
LANGUAGE SQL IMMUTABLE STRICT PARALLEL SAFE
SET search_path = pg_catalog
AS $sql$
    SELECT raw FROM pg_catalog.unnest(dayu_platform._staged_primary_bind_deliveries_v1()) AS item(raw)
    CROSS JOIN LATERAL (SELECT dayu_platform._staged_primary_bind_parse_v1(item.raw) AS body) AS parsed
    WHERE parsed.body->>'tenant_id' = dayu_platform._staged_primary_bind_uuid_v1(p_tenant)
      AND parsed.body->>'job_run_id' = dayu_platform._staged_primary_bind_uuid_v1(p_job)
      AND (parsed.body->>'idempotency_key') COLLATE "C" = p_key COLLATE "C"
$sql$;

CREATE FUNCTION dayu_platform._staged_primary_bind_verified_grant_v1(
    p_delivery bytea, p_job dayu_platform.job_runs, p_definition dayu_platform.job_definitions
) RETURNS bytea
LANGUAGE plpgsql STABLE
SET search_path = pg_catalog
AS $fn$
DECLARE
    delivery jsonb := dayu_platform._staged_primary_bind_parse_v1(p_delivery);
    grant_body bytea;
    approved jsonb;
    payload_body bytea;
    expected_payload jsonb;
    descriptor constant jsonb := '{"job_type":"fixture_research_primary","payload_schema_name":"fixture.research-primary","payload_schema_version":1,"max_attempts":1,"retry_base_seconds":1,"retry_max_seconds":1,"lease_duration_seconds":300}';
    expected_fingerprint text;
    locator text;
BEGIN
    IF p_delivery IS NULL OR p_job.id IS NULL OR p_definition.id IS NULL
       OR (SELECT count(*) FROM pg_catalog.jsonb_object_keys(delivery)) <> 9
       OR NOT (delivery ?& ARRAY['definition_id','grant_document','grant_sha256','idempotency_key','job_payload',
                                 'job_run_id','registered_descriptor','request_fingerprint','tenant_id'])
       OR (p_job.tenant_id,p_job.definition_id) IS DISTINCT FROM (p_definition.tenant_id,p_definition.id)
       OR (delivery->>'tenant_id', delivery->>'job_run_id', delivery->>'definition_id', delivery->>'idempotency_key',
           delivery->>'request_fingerprint') IS DISTINCT FROM (
            dayu_platform._staged_primary_bind_uuid_v1(p_job.tenant_id),
            dayu_platform._staged_primary_bind_uuid_v1(p_job.id),
            dayu_platform._staged_primary_bind_uuid_v1(p_definition.id), p_job.idempotency_key, p_job.request_fingerprint::text)
       OR delivery->'registered_descriptor' IS DISTINCT FROM descriptor
       OR (p_job.request_payload_schema_name,p_job.request_payload_schema_version)
          IS DISTINCT FROM ('fixture.research-primary'::text,1)
       OR ROW(p_definition.job_type,p_definition.payload_schema_name,p_definition.payload_schema_version,
              p_definition.max_attempts,p_definition.retry_base_seconds,p_definition.retry_max_seconds,
              p_definition.lease_duration_seconds) IS DISTINCT FROM ROW(
                 'fixture_research_primary'::text,'fixture.research-primary'::text,1,1,1,1,300) THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='PRIMARY_HOLD_BIND_IDENTITY_CONFLICT';
    END IF;

    grant_body := dayu_platform._staged_primary_bind_unwrap_v1(
        delivery->'grant_document','investment.staged-primary-hold-bind-grant');
    payload_body := dayu_platform._staged_primary_bind_unwrap_v1(delivery->'job_payload','fixture.research-primary');
    approved := dayu_platform._staged_primary_bind_parse_v1(grant_body);
    IF grant_body IS NULL OR payload_body IS NULL
       OR delivery->>'grant_sha256' IS DISTINCT FROM dayu_platform._staged_primary_bind_sha_v1(grant_body)
       OR approved->>'tenant_id' IS DISTINCT FROM delivery->>'tenant_id'
       OR (SELECT count(*) FROM pg_catalog.jsonb_object_keys(approved)) <> 23
       OR NOT (approved ?& ARRAY[
          'accepted_budget_policy_snapshot','accepted_model_snapshot','accepted_prompt_snapshot','accepted_schema_snapshot',
          'budget_account','currency_minor_exponent','decision_batch','evidence_bundle','execution_contract_sha256',
          'experiment','input_snapshot','logical_model','model_policy_version','physical_model','pricing_snapshot',
          'provider_account_digest','provider_account_version','provider_billing_account_id','provider_code','route_digest',
          'tenant_id','toolset_sha256','unit'])
       OR NOT ((approved->>'execution_contract_sha256') COLLATE "C" ~ '^[0-9a-f]{64}$'
           AND (approved->>'toolset_sha256') COLLATE "C" ~ '^[0-9a-f]{64}$'
           AND approved->'model_policy_version' = '1'::jsonb) THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='PRIMARY_HOLD_BIND_INPUT_INVALID';
    END IF;
    FOR locator IN SELECT pg_catalog.unnest(ARRAY[
        'accepted_model_snapshot','accepted_prompt_snapshot','accepted_schema_snapshot'
    ]) LOOP
        IF dayu_platform._staged_primary_bind_unwrap_v1(approved->locator,approved->locator->>'schema_name') IS NULL THEN
            RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='PRIMARY_HOLD_BIND_INPUT_INVALID';
        END IF;
    END LOOP;
    SELECT pg_catalog.jsonb_object_agg(part.key,
        CASE WHEN pg_catalog.right(part.key,3) = '_id' THEN part.value::uuid::text ELSE part.value END)
    INTO expected_payload
    FROM pg_catalog.jsonb_each_text((approved->'experiment') || (approved->'decision_batch') || (approved->'unit') ||
        pg_catalog.jsonb_build_object('tenant_id', approved->>'tenant_id',
                                      'approved_grant_sha256', delivery->>'grant_sha256')) AS part;
    expected_fingerprint := dayu_platform._staged_primary_bind_sha_v1(dayu_platform._staged_primary_bind_utf8_v1(
        descriptor || pg_catalog.jsonb_build_object(
            'request_payload_schema_name',p_job.request_payload_schema_name,
            'request_payload_schema_version',p_job.request_payload_schema_version,
            'request_payload_sha256',dayu_platform._staged_primary_bind_sha_v1(payload_body),
            'available_at',dayu_platform._staged_primary_bind_iso_v1(p_job.original_available_at),
            'deadline_at',dayu_platform._staged_primary_bind_iso_v1(p_job.deadline_at))));
    IF (SELECT count(*) FROM pg_catalog.jsonb_object_keys(expected_payload)) <> 13
       OR payload_body IS DISTINCT FROM dayu_platform._staged_primary_bind_utf8_v1(expected_payload)
       OR payload_body IS DISTINCT FROM p_job.payload_bytes
       OR dayu_platform._staged_primary_bind_sha_v1(payload_body) IS DISTINCT FROM p_job.payload_sha256::text
       OR expected_fingerprint IS DISTINCT FROM p_job.request_fingerprint::text THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='PRIMARY_HOLD_BIND_IDENTITY_CONFLICT';
    END IF;
    RETURN grant_body;
END
$fn$;

CREATE FUNCTION dayu_platform._staged_primary_bind_body_v1(
    p_arc dayu_platform.agent_run_correlations, p_authorized_us bigint, p_deadline_us bigint, p_timeout bigint,
    p_approved jsonb, p_static bytea, p_invocation uuid, p_reservation uuid, p_hold_sha text, p_request_sha text
) RETURNS TABLE(intent_sha text, sink_sha text, event_bytes bytea, binding_sha text)
LANGUAGE plpgsql IMMUTABLE STRICT PARALLEL SAFE
SET search_path = pg_catalog
AS $fn$
DECLARE
    common jsonb := pg_catalog.jsonb_build_object(
        'tenant_id',dayu_platform._staged_primary_bind_uuid_v1(p_arc.tenant_id),
        'job_run_id',dayu_platform._staged_primary_bind_uuid_v1(p_arc.job_run_id),
        'correlation_id',dayu_platform._staged_primary_bind_uuid_v1(p_arc.id),
        'reserved_host_run_id',p_arc.reserved_host_run_id,'schema_version',1);
    original_attempt text := dayu_platform._staged_primary_bind_uuid_v1(p_arc.original_invocation_attempt_id);
    reservation_key jsonb := pg_catalog.jsonb_build_object(
        'reservation_id',dayu_platform._staged_primary_bind_uuid_v1(p_reservation),'reservation_fingerprint',p_hold_sha);
    invocation_key jsonb := pg_catalog.jsonb_build_object(
        'invocation_id',dayu_platform._staged_primary_bind_uuid_v1(p_invocation),'invocation_version',1);
    auth_body jsonb;
    intent jsonb;
    raw_intent bytea;
    bound bytea;
BEGIN
    sink_sha := dayu_platform._staged_primary_bind_sha_v1(dayu_platform._staged_primary_bind_domain_v1(
        'dayu.agent.sink-key/v1',dayu_platform._staged_primary_bind_utf8_v1(common)));
    auth_body := common || pg_catalog.jsonb_build_object(
        'original_attempt_id',original_attempt,'current_attempt_id',original_attempt,
        'deadline_at_utc_us',p_deadline_us,'host_timeout_ms',p_timeout,'start_dispatch_version',0,
        'transaction_now_utc_us',p_authorized_us);
    auth_body := auth_body || pg_catalog.jsonb_build_object(
        'authorization_decision_sha256',dayu_platform._staged_primary_bind_sha_v1(dayu_platform._staged_primary_bind_domain_v1(
            'dayu.agent.authorization-decision/v1',dayu_platform._staged_primary_bind_utf8_v1(auth_body))));
    intent := common || invocation_key || pg_catalog.jsonb_build_object(
        'original_attempt_id',original_attempt,
        'experiment',p_approved->'experiment','decision_batch',p_approved->'decision_batch','unit',p_approved->'unit',
        'input_snapshot',p_approved->'input_snapshot','evidence_bundle',p_approved->'evidence_bundle',
        'execution_contract_sha256',p_approved->>'execution_contract_sha256','toolset_sha256',p_approved->>'toolset_sha256',
        'model_snapshot_sha256',p_approved->'accepted_model_snapshot'->>'sha256',
        'prompt_snapshot_sha256',p_approved->'accepted_prompt_snapshot'->>'sha256',
        'schema_snapshot_sha256',p_approved->'accepted_schema_snapshot'->>'sha256',
        'pricing_snapshot',p_approved->'pricing_snapshot','budget_account',p_approved->'budget_account',
        'reservation',reservation_key,'sink_key_sha256',sink_sha,'request_fingerprint',p_request_sha,
        'static_plan_sha256',dayu_platform._staged_primary_bind_sha_v1(dayu_platform._staged_primary_bind_domain_v1(
            'dayu.agent.static-plan/v1',p_static)));
    intent := intent || pg_catalog.jsonb_build_object(
        'intent_idempotency_fingerprint',dayu_platform._staged_primary_bind_sha_v1(dayu_platform._staged_primary_bind_domain_v1(
            'dayu.agent.intent-idempotency/v1',dayu_platform._staged_primary_bind_utf8_v1(intent))));
    raw_intent := dayu_platform._staged_primary_bind_utf8_v1(intent);
    intent_sha := dayu_platform._staged_primary_bind_sha_v1(dayu_platform._staged_primary_bind_domain_v1(
        'dayu.agent.invocation-intent/v1',raw_intent));
    bound := dayu_platform._staged_primary_bind_utf8_v1(invocation_key || pg_catalog.jsonb_build_object(
        'authorized_run',auth_body,'budget_account',p_approved->'budget_account','reservation',reservation_key,
        'intent_canonical_bytes',pg_catalog.replace(pg_catalog.encode(raw_intent,'base64'), E'\n',''),
        'intent_sha256',intent_sha,'schema_version',1,'sink_key_sha256',sink_sha));
    IF pg_catalog.octet_length(raw_intent) > 65536 OR pg_catalog.octet_length(bound) > 1048576 THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='PRIMARY_HOLD_BIND_INPUT_INVALID';
    END IF;
    event_bytes := dayu_platform._staged_primary_bind_domain_v1('dayu.agent.invocation-binding/v1',bound);
    binding_sha := dayu_platform._staged_primary_bind_sha_v1(event_bytes);
    RETURN NEXT;
END
$fn$;

CREATE FUNCTION dayu_platform.bind_staged_primary_with_hold_v1(
    p_tenant_id uuid,p_job_run_id uuid,p_original_attempt_id uuid,p_lease_fence bigint,
    p_lease_token_bytes bytea,p_correlation_id uuid,p_static_plan_body bytea
) RETURNS TABLE(
    budget_account dayu_platform.model_budget_accounts,
    reservation dayu_platform.model_budget_reservations,
    hold_effect dayu_platform.model_budget_effects,
    invocation dayu_platform.agent_research_invocations,
    bound_event dayu_platform.agent_research_invocation_events,
    result_kind text
)
LANGUAGE plpgsql VOLATILE PARALLEL UNSAFE SECURITY DEFINER
SET search_path = pg_catalog, dayu_platform
SET row_security = on
AS $fn$
DECLARE
    unauthorized constant text := 'PRIMARY_HOLD_BIND_NOT_AUTHORIZED';
    invalid constant text := 'PRIMARY_HOLD_BIND_INPUT_INVALID';
    predecessor constant text := 'PRIMARY_HOLD_BIND_PREDECESSOR_INVALID';
    conflict constant text := 'PRIMARY_HOLD_BIND_IDENTITY_CONFLICT';
    exceeded constant text := 'PRIMARY_HOLD_BIND_BUDGET_EXCEEDED';
    unavailable constant text := 'PRIMARY_HOLD_BIND_HISTORY_UNAVAILABLE';
    zero_uuid constant uuid := '00000000-0000-0000-0000-000000000000';
    epoch_min constant timestamptz := '1970-01-01 00:00:00+00';
    epoch_max constant timestamptz := '9999-12-31 23:59:59.999999+00';
    tenant_hex text := dayu_platform._staged_primary_bind_uuid_v1(p_tenant_id);
    token_sha text;
    v_arc dayu_platform.agent_run_correlations;
    v_job dayu_platform.job_runs;
    v_definition dayu_platform.job_definitions;
    v_attempt dayu_platform.job_attempts;
    v_lease dayu_platform.job_leases;
    delivery_raw bytea;
    delivery jsonb;
    grant_raw bytea;
    approved jsonb;
    parent record;
    locked_budget record;
    locked_invocation record;
    written record;
    locator dayu_platform.agent_research_invocations;
    existing_invocation dayu_platform.agent_research_invocations;
    existing_event dayu_platform.agent_research_invocation_events;
    issued_event dayu_platform.agent_research_invocation_events;
    expected_account dayu_platform.model_budget_accounts;
    expected_reservation dayu_platform.model_budget_reservations;
    expected_effect dayu_platform.model_budget_effects;
    expected_invocation dayu_platform.agent_research_invocations;
    expected_event dayu_platform.agent_research_invocation_events;
    auth_bytes bytea;
    request_sha text;
    price_body bytea;
    policy_raw bytea;
    policy_node jsonb;
    budget_key bytea;
    subject_id uuid;
    subject_sha text;
    invocation_id uuid;
    hold_amount numeric;
    v_history boolean;
    stamp timestamptz;
    stamp_us bigint;
    deadline_us bigint;
    timeout_ms bigint;
    hold_ids record;
    codec record;
    error_state text;
    error_message text;
BEGIN
    -- SQL LOGIN is authoritative. The tenant GUC can only narrow that identity.
    IF (current_user = 'dayu_platform_function_owner'
        AND pg_catalog.current_setting('role',true) = 'dayu_staged_primary_bind_executor'
        AND pg_catalog.current_setting('session_replication_role',true) = 'origin'
        AND pg_catalog.current_setting('transaction_isolation',true) = 'read committed'
        AND pg_catalog.current_setting('transaction_read_only',true) = 'off'
        AND pg_catalog.current_setting('log_parameter_max_length',true) = '0'
        AND pg_catalog.current_setting('log_parameter_max_length_on_error',true) = '0'
        AND pg_catalog.pg_my_temp_schema() = 0
        AND pg_catalog.current_setting('app.tenant_id',true) COLLATE "C" = p_tenant_id::text COLLATE "C"
        AND session_user::text COLLATE "C" = 'dayu_staged_primary_bind_' || tenant_hex
        AND EXISTS (
            SELECT FROM pg_catalog.pg_roles login_role
            JOIN pg_catalog.pg_auth_members m ON m.member=login_role.oid
            JOIN pg_catalog.pg_roles executor_role ON executor_role.oid=m.roleid
            WHERE login_role.rolname=session_user AND login_role.rolcanlogin
              AND NOT (login_role.rolinherit OR login_role.rolsuper OR login_role.rolbypassrls
                   OR login_role.rolcreaterole OR login_role.rolcreatedb OR login_role.rolreplication)
              AND login_role.rolconnlimit=-1 AND login_role.rolvaliduntil IS NULL
              AND executor_role.rolname='dayu_staged_primary_bind_executor'
              AND NOT (executor_role.rolcanlogin OR executor_role.rolinherit OR executor_role.rolsuper
                   OR executor_role.rolbypassrls OR executor_role.rolcreaterole
                   OR executor_role.rolcreatedb OR executor_role.rolreplication)
              AND executor_role.rolconnlimit=-1 AND executor_role.rolvaliduntil IS NULL
              AND NOT m.inherit_option AND m.set_option AND NOT m.admin_option
              AND (SELECT count(*) FROM pg_catalog.pg_auth_members m2 WHERE m2.member=login_role.oid)=1
              AND NOT EXISTS (SELECT FROM pg_catalog.pg_auth_members m3
                  WHERE m3.roleid=login_role.oid OR m3.member=executor_role.oid)
        )
    ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE=unauthorized;
    END IF;
    IF (p_tenant_id <> zero_uuid AND p_job_run_id <> zero_uuid AND p_original_attempt_id <> zero_uuid
        AND p_correlation_id <> zero_uuid AND p_lease_fence > 0
        AND pg_catalog.octet_length(p_lease_token_bytes) = 64
        AND pg_catalog.encode(p_lease_token_bytes,'escape') COLLATE "C" ~ '^[0-9a-f]{64}$'
        AND p_static_plan_body IS NOT NULL) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE=invalid;
    END IF;
    token_sha := dayu_platform._staged_primary_bind_sha_v1(p_lease_token_bytes);
    p_lease_token_bytes := NULL;
    PERFORM dayu_platform._staged_primary_bind_parse_v1(p_static_plan_body);

    -- Tenant, Job, current and historical attempts, leases and all correlation rows.
    SELECT c.* INTO v_arc FROM dayu_platform.reconcile_agent_run_correlation_v2(p_tenant_id,p_job_run_id) c
    WHERE c.id = p_correlation_id;
    IF NOT FOUND OR (v_arc.tenant_id,v_arc.job_run_id,v_arc.original_invocation_attempt_id,
                     v_arc.original_invocation_attempt_fence,v_arc.original_invocation_attempt_token_sha256::text)
       IS DISTINCT FROM (p_tenant_id,p_job_run_id,p_original_attempt_id,p_lease_fence,token_sha) THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='JOB_LEASE_LOST';
    END IF;
    SELECT j.* INTO STRICT v_job FROM dayu_platform.job_runs j
    WHERE (j.tenant_id,j.id)=(p_tenant_id,p_job_run_id);
    SELECT d.* INTO STRICT v_definition FROM dayu_platform.job_definitions d
    WHERE (d.tenant_id,d.id)=(p_tenant_id,v_job.definition_id);
    SELECT a.* INTO v_attempt FROM dayu_platform.job_attempts a
    WHERE (a.tenant_id,a.job_run_id,a.id,a.fence,a.lease_token_sha256::text)=
          (p_tenant_id,p_job_run_id,p_original_attempt_id,p_lease_fence,token_sha);
    SELECT l.* INTO v_lease FROM dayu_platform.job_leases l
    WHERE (l.tenant_id,l.job_run_id,l.attempt_id,l.fence,l.token_sha256::text)=
          (p_tenant_id,p_job_run_id,p_original_attempt_id,p_lease_fence,token_sha);
    IF v_attempt.id IS NULL OR v_lease.id IS NULL OR v_arc.attempt_id IS DISTINCT FROM p_original_attempt_id
       OR v_arc.idempotency_key IS DISTINCT FROM v_job.idempotency_key
       OR v_arc.reserved_host_run_id IS DISTINCT FROM 'run_' || dayu_platform._staged_primary_bind_uuid_v1(p_original_attempt_id)
       OR (v_lease.acquired_at BETWEEN epoch_min AND epoch_max
           AND v_lease.expires_at BETWEEN epoch_min AND epoch_max
           AND v_attempt.lease_expires_at BETWEEN epoch_min AND epoch_max
           AND v_lease.acquired_at < v_lease.expires_at
           AND v_lease.acquired_at < v_attempt.lease_expires_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='JOB_LEASE_LOST';
    END IF;

    delivery_raw := dayu_platform._resolve_staged_primary_bind_delivery_v1(p_tenant_id,p_job_run_id,v_job.idempotency_key);
    grant_raw := dayu_platform._staged_primary_bind_verified_grant_v1(delivery_raw,v_job,v_definition);
    delivery := dayu_platform._staged_primary_bind_parse_v1(delivery_raw);
    approved := dayu_platform._staged_primary_bind_parse_v1(grant_raw);

    -- Take Q12 FOR UPDATE and Q24/Q25 FOR SHARE by approved immutable full keys.
    SELECT p.* INTO STRICT parent FROM dayu_platform._lock_staged_primary_bind_parents_v1(grant_raw) p;
    IF parent.q12_tenant_id IS DISTINCT FROM p_tenant_id OR parent.q24_tenant_id IS DISTINCT FROM p_tenant_id
       OR parent.q25_tenant_id IS DISTINCT FROM p_tenant_id THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE=predecessor;
    END IF;
    IF pg_catalog.jsonb_build_object('experiment_id',dayu_platform._staged_primary_bind_uuid_v1(parent.q12_experiment_id),
            'experiment_version',parent.q12_experiment_version,'experiment_config_sha256',parent.q12_experiment_config_sha256::text)
            IS DISTINCT FROM approved->'experiment'
       OR pg_catalog.jsonb_build_object('decision_batch_id',dayu_platform._staged_primary_bind_uuid_v1(parent.q12_decision_batch_id),
            'decision_batch_version',parent.q12_decision_batch_version,'decision_batch_sha256',parent.q12_decision_batch_sha256::text)
            IS DISTINCT FROM approved->'decision_batch'
       OR pg_catalog.jsonb_build_object('unit_id',dayu_platform._staged_primary_bind_uuid_v1(parent.q12_unit_id),
            'unit_version',parent.q12_unit_version,'unit_sha256',parent.q12_unit_sha256::text,
            'candidate_id',dayu_platform._staged_primary_bind_uuid_v1(parent.q12_candidate_id),
            'security_id',dayu_platform._staged_primary_bind_uuid_v1(parent.q12_security_id)) IS DISTINCT FROM approved->'unit'
       OR pg_catalog.jsonb_build_object('input_snapshot_id',dayu_platform._staged_primary_bind_uuid_v1(parent.q12_input_snapshot_id),
            'input_snapshot_version',parent.q12_input_snapshot_version,'input_snapshot_sha256',parent.q12_input_snapshot_sha256::text)
            IS DISTINCT FROM approved->'input_snapshot'
       OR pg_catalog.jsonb_build_object('evidence_bundle_id',dayu_platform._staged_primary_bind_uuid_v1(parent.q12_evidence_bundle_id),
            'evidence_bundle_version',parent.q12_evidence_bundle_version,'evidence_bundle_sha256',parent.q12_evidence_bundle_sha256::text)
            IS DISTINCT FROM approved->'evidence_bundle'
       OR pg_catalog.jsonb_build_object('pricing_snapshot_id',dayu_platform._staged_primary_bind_uuid_v1(parent.q25_pricing_snapshot_id),
            'pricing_snapshot_version',parent.q25_pricing_snapshot_version,'pricing_snapshot_sha256',parent.q25_pricing_snapshot_sha256::text)
            IS DISTINCT FROM approved->'pricing_snapshot'
       OR (parent.q24_provider_billing_account_id,parent.q24_provider_account_version,
           parent.q24_provider_account_digest::text,parent.q24_route_digest::text,parent.q24_provider_code::text,
           parent.q25_logical_model::text,parent.q25_physical_model::text,parent.q25_currency_minor_exponent::integer)
          IS DISTINCT FROM ((approved->>'provider_billing_account_id')::uuid,(approved->>'provider_account_version')::bigint,
           approved->>'provider_account_digest',approved->>'route_digest',approved->>'provider_code',
           approved->>'logical_model',approved->>'physical_model',(approved->>'currency_minor_exponent')::integer)
       OR (parent.q25_provider_billing_account_id,parent.q25_provider_account_version,
           parent.q25_provider_account_digest::text,parent.q25_route_digest::text)
          IS DISTINCT FROM (parent.q24_provider_billing_account_id,parent.q24_provider_account_version,
           parent.q24_provider_account_digest::text,parent.q24_route_digest::text)
       OR (parent.q12_eligibility_result='ELIGIBLE' AND parent.q12_ineligible_reason IS NULL
           AND parent.q12_eligibility_policy_version > 0 AND parent.q12_eligibility_receipt_version = 1
           AND parent.q12_eligibility_receipt_id IS NOT NULL
           AND parent.q12_eligibility_policy_sha256::text COLLATE "C" ~ '^[0-9a-f]{64}$'
           AND parent.q12_eligibility_input_sha256::text COLLATE "C" ~ '^[0-9a-f]{64}$'
           AND parent.q12_eligibility_receipt_sha256::text COLLATE "C" ~ '^[0-9a-f]{64}$'
           AND parent.q25_state='SEALED' AND parent.q25_row_version=1
           AND parent.q25_created_at BETWEEN epoch_min AND epoch_max
           AND parent.q25_sealed_at BETWEEN parent.q25_created_at AND epoch_max
           AND parent.q25_sealed_at < parent.q25_effective_until
           AND parent.q25_effective_from BETWEEN epoch_min AND epoch_max
           AND parent.q25_effective_until BETWEEN epoch_min AND epoch_max) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE=predecessor;
    END IF;
    price_body := dayu_platform._staged_primary_bind_utf8_v1(pg_catalog.jsonb_build_object(
        'schema_name','investment.configured-pricing-snapshot','schema_version',1,
        'tenant_id',tenant_hex,'pricing_snapshot_id',dayu_platform._staged_primary_bind_uuid_v1(parent.q25_pricing_snapshot_id),
        'pricing_snapshot_version',parent.q25_pricing_snapshot_version,
        'provider_billing_account_id',dayu_platform._staged_primary_bind_uuid_v1(parent.q24_provider_billing_account_id),
        'provider_account_version',parent.q24_provider_account_version,
        'provider_account_digest',parent.q24_provider_account_digest::text,'route_digest',parent.q24_route_digest::text,
        'provider_code',parent.q24_provider_code,'logical_model',parent.q25_logical_model,'physical_model',parent.q25_physical_model,
        'currency',parent.q25_currency::text,'currency_minor_exponent',parent.q25_currency_minor_exponent,
        'uncached_input_rate_per_million',parent.q25_uncached_input_rate_per_million::text,
        'cached_read_input_rate_per_million',parent.q25_cached_read_input_rate_per_million::text,
        'cache_creation_input_rate_per_million',parent.q25_cache_creation_input_rate_per_million::text,
        'cache_creation_rate_mode',parent.q25_cache_creation_rate_mode,
        'ordinary_output_rate_per_million',parent.q25_ordinary_output_rate_per_million::text,
        'reasoning_rate_per_million',parent.q25_reasoning_rate_per_million::text,'formula_version',parent.q25_formula_version,
        'effective_from_utc_us',dayu_platform._staged_primary_bind_us_v1(parent.q25_effective_from),
        'effective_until_utc_us',dayu_platform._staged_primary_bind_us_v1(parent.q25_effective_until),
        'config_source_sha256',parent.q25_config_source_sha256::text));
    IF dayu_platform._staged_primary_bind_sha_v1(price_body) IS DISTINCT FROM parent.q25_pricing_snapshot_sha256::text
       OR dayu_platform._staged_primary_bind_utf8_v1(pg_catalog.jsonb_build_object(
           'schema_version',1,'tenant_id',tenant_hex,
           'definition_id',delivery->>'definition_id','job_run_id',delivery->>'job_run_id',
           'registered_descriptor',delivery->'registered_descriptor','payload',delivery->'job_payload',
           'request_fingerprint',delivery->>'request_fingerprint','experiment',approved->'experiment',
           'decision_batch',approved->'decision_batch','unit',approved->'unit',
           'accepted_model_snapshot',approved->'accepted_model_snapshot',
           'accepted_prompt_snapshot',approved->'accepted_prompt_snapshot',
           'accepted_schema_snapshot',approved->'accepted_schema_snapshot',
           'accepted_budget_policy_snapshot',approved->'accepted_budget_policy_snapshot',
           'accepted_pricing_snapshot',dayu_platform._staged_primary_bind_document_v1(
               'investment.configured-pricing-snapshot',price_body))) IS DISTINCT FROM p_static_plan_body THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE=conflict;
    END IF;

    policy_raw := dayu_platform._staged_primary_bind_unwrap_v1(
        approved->'accepted_budget_policy_snapshot','investment.staged-primary-budget-policy');
    policy_node := dayu_platform._staged_primary_bind_parse_v1(policy_raw);
    IF (policy_node->>'admission_upper_bound_minor' COLLATE "C" ~ '^(0|[1-9][0-9]{0,37})$'
        AND policy_node = pg_catalog.jsonb_build_object(
            'admission_upper_bound_minor',policy_node->>'admission_upper_bound_minor',
            'currency',approved->'budget_account'->>'currency','currency_minor_exponent',parent.q25_currency_minor_exponent,
            'max_provider_requests',1,'schema_name','investment.staged-primary-budget-policy','schema_version',1)
        AND dayu_platform._staged_primary_bind_sha_v1(dayu_platform._staged_primary_bind_domain_v1(
            'dayu.investment.staged-primary-budget-policy/v1',policy_raw)) = approved->'budget_account'->>'budget_policy_sha256'
        AND approved->'budget_account'->>'currency' = parent.q25_currency::text) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE=predecessor;
    END IF;
    hold_amount := (policy_node->>'admission_upper_bound_minor')::numeric;
    budget_key := dayu_platform._staged_primary_bind_utf8_v1(approved->'budget_account');
    subject_id := parent.q12_unit_id;
    subject_sha := dayu_platform._staged_primary_bind_frame_v1('dayu.investment.primary-budget-subject/v1',
        pg_catalog.convert_to(tenant_hex,'UTF8'),dayu_platform._staged_primary_bind_utf8_v1(approved->'experiment'),
        dayu_platform._staged_primary_bind_utf8_v1(approved->'decision_batch'),
        dayu_platform._staged_primary_bind_utf8_v1(approved->'unit'),'PRIMARY'::bytea,'1'::bytea);
    invocation_id := dayu_platform._staged_primary_bind_uuid8_v1(dayu_platform._staged_primary_bind_frame_v1(
        'dayu.investment.staged-primary-invocation-id/v1', pg_catalog.convert_to(tenant_hex,'UTF8'),
        pg_catalog.convert_to(subject_sha,'UTF8'),
        pg_catalog.convert_to(dayu_platform._staged_primary_bind_uuid_v1(p_job_run_id),'UTF8'),
        pg_catalog.convert_to(dayu_platform._staged_primary_bind_uuid_v1(p_correlation_id),'UTF8'),'1'::bytea));
    SELECT h.* INTO STRICT hold_ids FROM dayu_platform._staged_primary_hold_fingerprints_v1(
        p_tenant_id,budget_key,subject_id,1,subject_sha,invocation_id,1,hold_amount) h;

    -- This locator is nonlocking. Never chase a different Job's Q29 after acquiring budget locks.
    SELECT i.* INTO locator FROM dayu_platform.agent_research_invocations i
    WHERE (i.tenant_id,i.experiment_id,i.experiment_version,i.experiment_config_sha256,
           i.decision_batch_id,i.decision_batch_version,i.decision_batch_sha256,
           i.unit_id,i.unit_version,i.unit_sha256,i.candidate_id,i.security_id)
        = (parent.q12_tenant_id,parent.q12_experiment_id,parent.q12_experiment_version,parent.q12_experiment_config_sha256,
           parent.q12_decision_batch_id,parent.q12_decision_batch_version,parent.q12_decision_batch_sha256,
           parent.q12_unit_id,parent.q12_unit_version,parent.q12_unit_sha256,parent.q12_candidate_id,parent.q12_security_id)
      AND i.role='PRIMARY';
    IF FOUND AND (locator.job_run_id,locator.correlation_id,locator.invocation_id,locator.invocation_version,
                  locator.reservation_id,locator.reservation_fingerprint::text)
        IS DISTINCT FROM (p_job_run_id,p_correlation_id,invocation_id,1::bigint,
                          hold_ids.reservation_id,hold_ids.reservation_fingerprint) THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE=conflict;
    END IF;
    SELECT b.* INTO STRICT locked_budget FROM dayu_platform._lock_staged_primary_budget_v1(
        dayu_platform._staged_primary_bind_utf8_v1((approved->'budget_account') ||
            pg_catalog.jsonb_build_object('tenant_id',tenant_hex)),subject_id,1,subject_sha) b;
    budget_account := locked_budget.budget_account;
    reservation := locked_budget.reservation;
    hold_effect := locked_budget.hold_effect;
    SELECT i.* INTO STRICT locked_invocation FROM dayu_platform._lock_staged_primary_invocation_v1(grant_raw) i;
    invocation := locked_invocation.invocation;
    bound_event := locked_invocation.bound_event;
    issued_event := locked_invocation.issued_event;
    v_history := invocation.invocation_id IS NOT NULL;
    IF (locator.invocation_id IS NOT NULL) IS DISTINCT FROM v_history
       OR (v_history AND invocation.invocation_id IS DISTINCT FROM locator.invocation_id)
       OR (NOT v_history AND (reservation.reservation_id IS NOT NULL OR hold_effect.reservation_id IS NOT NULL
           OR bound_event.invocation_id IS NOT NULL OR issued_event.invocation_id IS NOT NULL)) THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE=predecessor;
    END IF;
    IF budget_account.tenant_id IS DISTINCT FROM p_tenant_id
       OR pg_catalog.jsonb_build_object('budget_account_id',dayu_platform._staged_primary_bind_uuid_v1(budget_account.budget_account_id),
           'budget_account_version',budget_account.budget_account_version,
           'budget_policy_sha256',budget_account.budget_policy_sha256::text,'currency',budget_account.currency::text,
           'period_start_utc_us',dayu_platform._staged_primary_bind_us_v1(budget_account.period_start),
           'period_end_utc_us',dayu_platform._staged_primary_bind_us_v1(budget_account.period_end))
           IS DISTINCT FROM approved->'budget_account'
       OR (budget_account.provider_billing_account_id,budget_account.provider_account_version,
           budget_account.provider_account_digest::text,budget_account.route_digest::text,budget_account.currency_minor_exponent)
          IS DISTINCT FROM (parent.q24_provider_billing_account_id,parent.q24_provider_account_version,
           parent.q24_provider_account_digest::text,parent.q24_route_digest::text,parent.q25_currency_minor_exponent) THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE=predecessor;
    END IF;

    IF v_history THEN
        IF reservation.reservation_id IS NULL OR hold_effect.reservation_id IS NULL OR bound_event.invocation_id IS NULL THEN
            RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE=predecessor;
        END IF;
        IF (reservation.state,reservation.row_version) IS DISTINCT FROM ('HOLD_COMMITTED'::varchar,0::bigint)
           OR COALESCE((invocation.state,invocation.row_version) IN (
               ('BOUND_HOLD_COMMITTED'::varchar,0::bigint),('SEND_AUTHORITY_ISSUED'::varchar,1::bigint)),false) IS FALSE THEN
            RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE=unavailable;
        END IF;
        stamp := bound_event.occurred_at;
    ELSE
        IF (v_arc.state='reserved' AND v_arc.invocation_authority_slot_active
            AND v_arc.start_dispatch_version=0 AND v_arc.send_authority_state='UNISSUED'
            AND ROW(v_arc.send_authority_id,v_arc.send_authority_fence,v_arc.send_authority_issued_at,
                    v_arc.send_authority_expires_at,v_arc.send_authority_request_fingerprint,
                    v_arc.send_authority_fingerprint,v_arc.sink_key_sha256) IS NULL
            AND v_job.state='leased' AND v_job.cancel_requested_at IS NULL
            AND v_definition.status='active') IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='JOB_STATE_CONFLICT';
        END IF;
        IF (v_attempt.attempt_number=v_job.current_attempt_number AND v_attempt.state='leased'
            AND v_lease.released_at IS NULL AND v_lease.release_reason IS NULL) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='JOB_LEASE_LOST';
        END IF;
        IF (parent.q12_unit_state='ELIGIBLE' AND parent.q24_state='ACTIVE'
            AND budget_account.state='ACTIVE' AND budget_account.freeze_reason IS NULL
            AND budget_account.period_start BETWEEN epoch_min AND epoch_max
            AND budget_account.period_end BETWEEN epoch_min AND epoch_max
            AND budget_account.period_start < budget_account.period_end
            AND budget_account.effective_committed_minor =
                budget_account.terminal_charged_minor + budget_account.applied_adjustment_minor) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE=predecessor;
        END IF;
        IF (hold_amount > 0
            AND budget_account.row_version BETWEEN 0 AND 9223372036854775806
            AND budget_account.open_hold_minor + hold_amount BETWEEN 0 AND 99999999999999999999999999999999999999
            AND hold_amount <= budget_account.limit_minor - budget_account.effective_committed_minor
                               - budget_account.open_hold_minor) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE=exceeded;
        END IF;
        stamp := pg_catalog.clock_timestamp();
        IF (v_lease.acquired_at <= stamp AND stamp < v_attempt.lease_expires_at) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='JOB_LEASE_LOST';
        END IF;
        IF (v_arc.created_at <= stamp AND v_arc.updated_at <= stamp
            AND parent.q25_sealed_at <= stamp AND parent.q25_effective_from <= stamp AND stamp < parent.q25_effective_until
            AND budget_account.created_at <= stamp AND budget_account.period_start <= stamp AND stamp < budget_account.period_end)
            IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE=predecessor;
        END IF;
    END IF;
    IF (stamp BETWEEN epoch_min AND epoch_max AND v_job.deadline_at BETWEEN epoch_min AND epoch_max) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE=predecessor;
    END IF;
    stamp_us := dayu_platform._staged_primary_bind_us_v1(stamp);
    deadline_us := dayu_platform._staged_primary_bind_us_v1(v_job.deadline_at);
    IF deadline_us - stamp_us < 30001000 THEN
        IF v_history THEN
            RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE=predecessor;
        END IF;
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE='JOB_DEADLINE_EXCEEDED';
    END IF;
    timeout_ms := LEAST(600000,(deadline_us-stamp_us-30000000)/1000);
    SELECT c.* INTO STRICT codec FROM dayu_platform._staged_primary_bind_body_v1(
        v_arc,stamp_us,deadline_us,timeout_ms,approved,p_static_plan_body,invocation_id,hold_ids.reservation_id,
        hold_ids.reservation_fingerprint,v_job.request_fingerprint::text) c;

    expected_reservation := ROW(
        p_tenant_id,budget_account.budget_account_id,budget_account.budget_account_version,
        budget_account.period_start,budget_account.period_end,budget_account.currency,budget_account.budget_policy_sha256,
        hold_ids.reservation_id,hold_ids.reservation_fingerprint,subject_id,1,subject_sha,
        hold_amount,0,0,'HOLD_COMMITTED',0,stamp,NULL)::dayu_platform.model_budget_reservations;
    expected_effect := ROW(
        p_tenant_id,budget_account.budget_account_id,budget_account.budget_account_version,
        budget_account.period_start,budget_account.period_end,budget_account.currency,budget_account.budget_policy_sha256,
        hold_ids.reservation_id,hold_ids.reservation_fingerprint,subject_id,1,subject_sha,0,'HOLD_COMMITTED',
        hold_amount,hold_ids.effect_fingerprint,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,stamp)::dayu_platform.model_budget_effects;
    expected_invocation := ROW(
        p_tenant_id,parent.q12_experiment_id,parent.q12_experiment_version,parent.q12_experiment_config_sha256,
        parent.q12_decision_batch_id,parent.q12_decision_batch_version,parent.q12_decision_batch_sha256,
        parent.q12_unit_id,parent.q12_unit_version,parent.q12_unit_sha256,parent.q12_candidate_id,parent.q12_security_id,
        parent.q12_evidence_bundle_id,parent.q12_evidence_bundle_version,parent.q12_evidence_bundle_sha256,
        invocation_id,1,codec.intent_sha,'PRIMARY',p_job_run_id,p_correlation_id,
        v_arc.reserved_host_run_id,p_original_attempt_id,p_lease_fence,token_sha,
        NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,
        1,parent.q25_pricing_snapshot_id,parent.q25_pricing_snapshot_version,parent.q25_pricing_snapshot_sha256,
        parent.q24_provider_billing_account_id,parent.q24_provider_account_version,parent.q24_provider_account_digest,
        parent.q24_route_digest,parent.q25_logical_model,parent.q25_physical_model,
        budget_account.budget_account_id,budget_account.budget_account_version,budget_account.period_start,
        budget_account.period_end,budget_account.currency,budget_account.budget_policy_sha256,
        hold_ids.reservation_id,hold_ids.reservation_fingerprint,subject_id,1,subject_sha,
        codec.sink_sha,codec.binding_sha,'BOUND_HOLD_COMMITTED',0,stamp)::dayu_platform.agent_research_invocations;
    expected_event := ROW(
        p_tenant_id,invocation_id,1,codec.intent_sha,0,'BOUND',codec.event_bytes,
        codec.binding_sha,stamp)::dayu_platform.agent_research_invocation_events;

    IF v_history THEN
        existing_invocation := invocation;
        IF invocation.state = 'SEND_AUTHORITY_ISSUED' THEN
            request_sha := dayu_platform._staged_primary_bind_sha_v1(dayu_platform.bound_agent_send_authority_request_encoder_v1(
                p_tenant_id::text,p_job_run_id,p_original_attempt_id,p_lease_fence,token_sha,1,p_correlation_id,
                v_arc.reserved_host_run_id,invocation_id,1,codec.sink_sha,codec.binding_sha,timeout_ms));
            IF (v_arc.send_authority_state IN ('ISSUED','REVOKED') AND v_arc.send_authority_id <> zero_uuid
                AND v_arc.send_authority_fence=1 AND v_arc.start_dispatch_version=0
                AND v_arc.send_authority_issued_at BETWEEN stamp AND epoch_max
                AND v_arc.send_authority_expires_at BETWEEN v_arc.send_authority_issued_at AND epoch_max
                AND v_arc.send_authority_expires_at > v_arc.send_authority_issued_at
                AND v_arc.send_authority_request_fingerprint::text=request_sha
                AND v_arc.sink_key_sha256::text=codec.sink_sha
                AND ROW(v_arc.send_authority_id,v_arc.send_authority_fence,v_arc.send_authority_issued_at,
                        v_arc.send_authority_expires_at,v_arc.send_authority_request_fingerprint,
                        v_arc.send_authority_fingerprint,v_arc.sink_key_sha256,v_arc.start_dispatch_version)
                    = ROW(invocation.send_authority_id,invocation.send_authority_fence,invocation.send_authority_issued_at,
                          invocation.send_authority_expires_at,invocation.send_authority_request_fingerprint,
                          invocation.send_authority_fingerprint,invocation.authority_sink_key_sha256,
                          invocation.start_dispatch_version)) IS NOT TRUE THEN
                RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE=predecessor;
            END IF;
            auth_bytes := dayu_platform.provider_send_authority_encoder_v1(
                request_sha,1,p_correlation_id,v_arc.reserved_host_run_id,v_arc.send_authority_id,1,
                dayu_platform._staged_primary_bind_us_v1(v_arc.send_authority_expires_at),0,
                codec.sink_sha,codec.binding_sha,dayu_platform._staged_primary_bind_us_v1(v_arc.send_authority_issued_at));
            IF dayu_platform._staged_primary_bind_sha_v1(auth_bytes) IS DISTINCT FROM v_arc.send_authority_fingerprint::text
               OR issued_event IS DISTINCT FROM ROW(p_tenant_id,invocation_id,1,codec.intent_sha,1,
                   'SEND_AUTHORITY_ISSUED',auth_bytes,v_arc.send_authority_fingerprint,
                   v_arc.send_authority_issued_at)::dayu_platform.agent_research_invocation_events THEN
                RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE=predecessor;
            END IF;
            existing_invocation.state := 'BOUND_HOLD_COMMITTED';
            existing_invocation.row_version := 0;
            existing_invocation.send_authority_id := NULL;
            existing_invocation.send_authority_fence := NULL;
            existing_invocation.send_authority_issued_at := NULL;
            existing_invocation.send_authority_expires_at := NULL;
            existing_invocation.send_authority_request_fingerprint := NULL;
            existing_invocation.send_authority_fingerprint := NULL;
            existing_invocation.authority_sink_key_sha256 := NULL;
            existing_invocation.start_dispatch_version := NULL;
        ELSIF (v_arc.send_authority_state <> 'UNISSUED'
            OR ROW(v_arc.send_authority_id,v_arc.send_authority_fence,v_arc.send_authority_issued_at,
                    v_arc.send_authority_expires_at,v_arc.send_authority_request_fingerprint,
                    v_arc.send_authority_fingerprint,v_arc.sink_key_sha256) IS NOT NULL
            OR issued_event.invocation_id IS NOT NULL) THEN
            RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE=predecessor;
        END IF;
        IF reservation IS DISTINCT FROM expected_reservation OR hold_effect IS DISTINCT FROM expected_effect
           OR existing_invocation IS DISTINCT FROM expected_invocation OR bound_event IS DISTINCT FROM expected_event
           OR hold_amount <= 0 THEN
            RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE=predecessor;
        END IF;
        result_kind := 'EXACT_REPLAY';
        RETURN NEXT;
        RETURN;
    END IF;

    expected_account := budget_account;
    expected_account.open_hold_minor := budget_account.open_hold_minor + hold_amount;
    expected_account.row_version := budget_account.row_version + 1;
    SELECT w.* INTO STRICT written FROM dayu_platform.admit_model_budget_v1(
        budget_account,expected_reservation,expected_effect,invocation_id,1) w;
    budget_account := written.budget_account;
    reservation := written.reservation;
    hold_effect := written.hold_effect;
    IF budget_account IS DISTINCT FROM expected_account OR reservation IS DISTINCT FROM expected_reservation
       OR hold_effect IS DISTINCT FROM expected_effect THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE=predecessor;
    END IF;
    SELECT w.* INTO STRICT written FROM dayu_platform.bind_agent_invocation_v1(
        reservation,hold_effect,expected_invocation,expected_event) w;
    invocation := written.invocation;
    bound_event := written.bound_event;
    IF invocation IS DISTINCT FROM expected_invocation OR bound_event IS DISTINCT FROM expected_event THEN
        RAISE EXCEPTION USING ERRCODE='P0001', MESSAGE=predecessor;
    END IF;
    result_kind := 'BOUND';
    RETURN NEXT;
EXCEPTION
    WHEN OTHERS THEN
        GET STACKED DIAGNOSTICS error_state=RETURNED_SQLSTATE,error_message=MESSAGE_TEXT;
        IF error_state='P0001' AND error_message COLLATE "C" IN (
            invalid,predecessor,conflict,exceeded,unavailable,'JOB_LEASE_LOST','JOB_DEADLINE_EXCEEDED','JOB_STATE_CONFLICT'
        ) THEN
            RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=error_message,DETAIL='',HINT='';
        ELSIF error_state='42501' AND error_message=unauthorized THEN
            RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=unauthorized,DETAIL='',HINT='';
        ELSIF error_state='23505' THEN
            RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=conflict,DETAIL='',HINT='';
        ELSIF error_state IN ('23503','23514','P0002','P0003') OR (
            error_state='P0001' AND error_message COLLATE "C" IN (
                'JOB_NOT_FOUND','AGENT_CORRELATION_JOB_ATTEMPT_LINEAGE_INVALID',
                'AGENT_CORRELATION_ACTIVE_AUTHORITY_AMBIGUOUS','AGENT_CORRELATION_SLOT_LIFECYCLE_UNBOUND'
            )) THEN
            RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=predecessor,DETAIL='',HINT='';
        ELSIF error_state IN ('22021','22P02','22023','22P05') THEN
            RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE=invalid,DETAIL='',HINT='';
        ELSIF error_state IN ('40001','40P01') THEN
            RAISE EXCEPTION USING ERRCODE=error_state,MESSAGE='JOB_REPOSITORY_FAILURE',DETAIL='',HINT='';
        END IF;
        RAISE EXCEPTION USING ERRCODE='P0001',MESSAGE='JOB_REPOSITORY_FAILURE',DETAIL='',HINT='';
END
$fn$;

-- Bind every literal to actual installed source before the candidate transaction can commit.
DO $install$
DECLARE
    signature text;
    routine oid;
    uid oid := 'dayu_platform_function_owner'::regrole::oid;
    executor oid := 'dayu_staged_primary_bind_executor'::regrole::oid;
    budget_owner oid := 'dayu_staged_primary_budget_owner'::regrole::oid;
    extra_role oid;
    raw bytea;
    parsed jsonb;
    grant_raw bytea;
    approved jsonb;
    previous_tenant uuid;
    previous_job uuid;
    previous_key text;
    tenant uuid;
    job_id uuid;
    job_key text;
    v_job dayu_platform.job_runs;
    v_definition dayu_platform.job_definitions;
    parent record;
    prior_context text := pg_catalog.current_setting('app.tenant_id',true);
    prior_path text := pg_catalog.current_setting('search_path');
    approved_count integer := 0;
    install_invalid constant text := 'STAGED_PRIMARY_HOLD_BIND_INSTALL_INVALID';
BEGIN
    IF (current_user=session_user AND pg_catalog.current_setting('role',true)='none'
        AND pg_catalog.current_setting('server_version_num')='160014'
        AND pg_catalog.current_setting('server_encoding')='UTF8'
        AND pg_catalog.current_setting('session_replication_role')='origin'
        AND pg_catalog.current_setting('transaction_isolation')='read committed'
        AND pg_catalog.current_setting('transaction_read_only')='off'
        AND pg_catalog.pg_my_temp_schema()=0
        AND EXISTS (SELECT FROM pg_catalog.pg_roles r WHERE r.rolname=current_user AND r.rolsuper)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=install_invalid;
    END IF;
    PERFORM pg_catalog.set_config('search_path','pg_catalog,pg_temp',true);
    IF pg_catalog.to_regprocedure('dayu_platform._lock_staged_primary_bind_parents_v1(bytea)') IS NULL
       OR pg_catalog.to_regprocedure('dayu_platform._lock_staged_primary_budget_v1(bytea,uuid,bigint,text)') IS NULL
       OR pg_catalog.to_regprocedure('dayu_platform._lock_staged_primary_invocation_v1(bytea)') IS NULL
       OR pg_catalog.to_regprocedure('dayu_platform.admit_model_budget_v1(dayu_platform.model_budget_accounts,dayu_platform.model_budget_reservations,dayu_platform.model_budget_effects,uuid,bigint)') IS NULL
       OR pg_catalog.to_regprocedure('dayu_platform.bind_agent_invocation_v1(dayu_platform.model_budget_reservations,dayu_platform.model_budget_effects,dayu_platform.agent_research_invocations,dayu_platform.agent_research_invocation_events)') IS NULL
       OR pg_catalog.to_regprocedure('dayu_platform.canonical_frame_v1(bytea)') IS NULL
       OR pg_catalog.to_regprocedure('dayu_platform.reconcile_agent_run_correlation_v2(uuid,uuid)') IS NULL
       OR pg_catalog.to_regprocedure('dayu_platform.issue_bound_agent_send_authority_v1(uuid,uuid,uuid,bigint,text,integer,uuid,text,uuid,bigint,text,text,bigint,text)') IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=install_invalid;
    END IF;

    FOREACH signature IN ARRAY ARRAY[
        'dayu_platform._staged_primary_bind_deliveries_v1()',
        'dayu_platform._staged_primary_bind_json_v1(jsonb)',
        'dayu_platform._staged_primary_bind_utf8_v1(jsonb)',
        'dayu_platform._staged_primary_bind_parse_v1(bytea)',
        'dayu_platform._staged_primary_bind_domain_v1(text,bytea)',
        'dayu_platform._staged_primary_bind_sha_v1(bytea)',
        'dayu_platform._staged_primary_bind_uuid_v1(uuid)',
        'dayu_platform._staged_primary_bind_uuid8_v1(text)',
        'dayu_platform._staged_primary_bind_us_v1(timestamptz)',
        'dayu_platform._staged_primary_bind_iso_v1(timestamptz)',
        'dayu_platform._staged_primary_bind_frame_v1(text,bytea[])',
        'dayu_platform._staged_primary_hold_fingerprints_v1(uuid,bytea,uuid,bigint,text,uuid,bigint,numeric)',
        'dayu_platform._staged_primary_bind_document_v1(text,bytea)',
        'dayu_platform._staged_primary_bind_unwrap_v1(jsonb,text)',
        'dayu_platform._resolve_staged_primary_bind_delivery_v1(uuid,uuid,text)',
        'dayu_platform._staged_primary_bind_verified_grant_v1(bytea,dayu_platform.job_runs,dayu_platform.job_definitions)',
        'dayu_platform._staged_primary_bind_body_v1(dayu_platform.agent_run_correlations,bigint,bigint,bigint,jsonb,bytea,uuid,uuid,text,text)',
        'dayu_platform.bind_staged_primary_with_hold_v1(uuid,uuid,uuid,bigint,bytea,uuid,bytea)'
    ] LOOP
        routine := pg_catalog.to_regprocedure(signature)::oid;
        EXECUTE pg_catalog.format('ALTER FUNCTION %s OWNER TO dayu_platform_function_owner',signature);
        EXECUTE pg_catalog.format(
            'REVOKE ALL ON FUNCTION %s FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,' ||
            'dayu_staged_primary_bind_executor,dayu_staged_primary_parent_reader,' ||
            'dayu_staged_primary_budget_owner,dayu_staged_primary_invocation_owner',signature);
        extra_role := NULL;
        IF signature LIKE 'dayu_platform.bind_staged_primary_with_hold_v1(%' THEN
            extra_role := executor;
            EXECUTE pg_catalog.format('GRANT EXECUTE ON FUNCTION %s TO dayu_staged_primary_bind_executor',signature);
        ELSIF signature LIKE 'dayu_platform._staged_primary_hold_fingerprints_v1(%' THEN
            extra_role := budget_owner;
            EXECUTE pg_catalog.format('GRANT EXECUTE ON FUNCTION %s TO dayu_staged_primary_budget_owner',signature);
        END IF;
        IF NOT EXISTS (
            SELECT FROM pg_catalog.pg_proc p
            WHERE p.oid=routine AND p.proowner=uid
              AND (SELECT count(*) FROM pg_catalog.aclexplode(p.proacl)) = CASE WHEN extra_role IS NULL THEN 1 ELSE 2 END
              AND NOT EXISTS (
                  SELECT FROM pg_catalog.aclexplode(p.proacl) a
                  WHERE (a.grantor=uid AND a.privilege_type='EXECUTE' AND NOT a.is_grantable
                         AND (a.grantee=uid OR a.grantee=extra_role)) IS NOT TRUE
              )
        ) THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=install_invalid;
        END IF;
    END LOOP;

    -- Resolver contents are an ordered, bounded set of approved exact Job rows.
    FOREACH raw IN ARRAY dayu_platform._staged_primary_bind_deliveries_v1() LOOP
        CONTINUE WHEN raw IS NULL;
        approved_count := approved_count + 1;
        parsed := dayu_platform._staged_primary_bind_parse_v1(raw);
        tenant := (parsed->>'tenant_id')::uuid;
        job_id := (parsed->>'job_run_id')::uuid;
        job_key := parsed->>'idempotency_key';
        IF tenant IS NULL OR job_id IS NULL OR job_key IS NULL OR job_key='' OR
           (previous_tenant IS NOT NULL AND
            (previous_tenant,previous_job,previous_key COLLATE "C") >= (tenant,job_id,job_key COLLATE "C")) THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=install_invalid;
        END IF;
        previous_tenant := tenant;
        previous_job := job_id;
        previous_key := job_key;
        PERFORM pg_catalog.set_config('app.tenant_id',tenant::text,true);
        PERFORM 1 FROM dayu_platform.organizations o WHERE o.id=tenant FOR KEY SHARE OF o;
        SELECT j.* INTO STRICT v_job FROM dayu_platform.job_runs j
        WHERE (j.tenant_id,j.id,j.idempotency_key)=(tenant,job_id,job_key) FOR UPDATE OF j;
        SELECT d.* INTO STRICT v_definition FROM dayu_platform.job_definitions d
        WHERE (d.tenant_id,d.id)=(tenant,v_job.definition_id);
        grant_raw := dayu_platform._staged_primary_bind_verified_grant_v1(raw,v_job,v_definition);
        SELECT p.* INTO STRICT parent FROM dayu_platform._lock_staged_primary_bind_parents_v1(grant_raw) p;
        approved := dayu_platform._staged_primary_bind_parse_v1(grant_raw);
        IF (parent.q12_tenant_id,parent.q24_tenant_id,parent.q25_tenant_id,parent.q12_unit_id,
            parent.q25_pricing_snapshot_id,parent.q25_pricing_snapshot_sha256::text)
            IS DISTINCT FROM (tenant,tenant,tenant,(approved->'unit'->>'unit_id')::uuid,
                              (approved->'pricing_snapshot'->>'pricing_snapshot_id')::uuid,
                              approved->'pricing_snapshot'->>'pricing_snapshot_sha256')
           OR parent.q25_state IS DISTINCT FROM 'SEALED' THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=install_invalid;
        END IF;
    END LOOP;
    IF approved_count = 0 THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=install_invalid;
    END IF;
    PERFORM pg_catalog.set_config('app.tenant_id',coalesce(prior_context,''),true);
    PERFORM pg_catalog.set_config('search_path',prior_path,true);
END
$install$;
