-- P-REAL DRAFT / NOT ISSUED / NOT VERIFIED
-- source: docs/plans/shadow-execution-owner-20261114/staged-o20-q32-binding-reader.sql
-- source-sha256: e020a1f969277c88e3a6acd28f2e16fd396c9b0d7b3cf43bfc89efae68e57eb9
-- changes: schema/role/error-prefix renamed only
-- see manifest.json and preal_lint.py in this directory
-- Restricted Q32 reader. Install after the consumed send-intent binding asset.
CREATE SCHEMA dayu_o20_api AUTHORIZATION dayu_platform_function_owner;
REVOKE ALL ON SCHEMA dayu_o20_api
    FROM PUBLIC, dayu_platform_app, dayu_platform_audit, dayu_platform_system_executor,
         o20_job_recovery, o20_host_relay;
GRANT USAGE ON SCHEMA dayu_o20_api TO dayu_platform_app;

CREATE FUNCTION dayu_o20_api.read_consumed_send_intent_binding_v1(
    p_tenant uuid, p_invocation uuid, p_version bigint, p_intent_sha256 text
)
RETURNS TABLE (
    event_bytes bytea, event_sha256 text, occurred_at timestamptz,
    f_transport_sha256 text, origin_sha256 text, writer_binding_sha256 text,
    operation_receipt_ordinal bigint, operation_receipt_sha256 text,
    request_sha256 text, result_sha256 text, writer_epoch bigint, post_root_sha256 text,
    request_ordinal bigint, lifecycle_ordinal bigint, provider_request_fingerprint text,
    send_intent_receipt_bytes bytea, send_intent_receipt_sha256 text
)
LANGUAGE plpgsql STABLE SECURITY DEFINER PARALLEL UNSAFE CALLED ON NULL INPUT
SET search_path = pg_catalog
SET row_security = on
AS $reader$
BEGIN
    IF p_tenant IS NULL
        OR NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::uuid IS DISTINCT FROM p_tenant
    THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'O20_Q32_BINDING_TENANT_REQUIRED';
    END IF;
    IF p_tenant = '00000000-0000-0000-0000-000000000000'::uuid
        OR p_invocation IS NULL OR p_invocation = '00000000-0000-0000-0000-000000000000'::uuid
        OR p_version IS NULL OR p_version <= 0
        OR p_intent_sha256 IS NULL
        OR p_intent_sha256 COLLATE pg_catalog."C" !~ '^[0-9a-f]{64}$'
    THEN
        RAISE EXCEPTION USING ERRCODE = '22023', MESSAGE = 'O20_Q32_BINDING_INPUT_INVALID';
    END IF;

    RETURN QUERY
    SELECT e.event_bytes, e.event_sha256::text, e.occurred_at,
           b.f_transport_sha256::text, b.origin_sha256::text,
           b.writer_binding_sha256::text, b.operation_receipt_ordinal,
           b.operation_receipt_sha256::text, b.request_sha256::text,
           b.result_sha256::text, b.writer_epoch, b.post_root_sha256::text,
           b.request_ordinal, b.lifecycle_ordinal, b.provider_request_fingerprint::text,
           b.send_intent_receipt_bytes, b.send_intent_receipt_sha256::text
    FROM dayu_platform.agent_research_invocation_events AS e
    JOIN dayu_platform.staged_o20_consumed_send_intent_bindings_v1 AS b USING
        (tenant_id, invocation_id, invocation_version, intent_sha256, event_ordinal, event_sha256)
    WHERE (e.tenant_id, e.invocation_id, e.invocation_version, e.intent_sha256)
        = (p_tenant, p_invocation, p_version, p_intent_sha256)
      AND e.event_ordinal = 2
      AND e.event_kind = 'DISPATCHED';
END;
$reader$;

ALTER FUNCTION dayu_o20_api.read_consumed_send_intent_binding_v1(uuid,uuid,bigint,text)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_o20_api.read_consumed_send_intent_binding_v1(uuid,uuid,bigint,text)
    FROM PUBLIC, dayu_platform_app, dayu_platform_audit, dayu_platform_system_executor,
         o20_job_recovery, o20_host_relay;
GRANT EXECUTE ON FUNCTION dayu_o20_api.read_consumed_send_intent_binding_v1(uuid,uuid,bigint,text)
    TO dayu_platform_app;
