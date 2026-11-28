-- P-REAL DRAFT / NOT ISSUED / NOT VERIFIED
-- source: docs/plans/shadow-execution-owner-20261114/staged-o20-consumed-send-intent-binding.sql
-- source-sha256: 399a3e4d48eec5821f7ef50fdb57509384467bf16150b0c4c1d8725ef3fa7514
-- changes: schema/role/error-prefix renamed only
-- see manifest.json and preal_lint.py in this directory
-- Install transactionally after the original Q30, P-REAL registration and recovery event reader.
CREATE DOMAIN o20_f_runtime.sha256_hex_v1 AS text COLLATE pg_catalog."C"
    CHECK (VALUE ~ '^[0-9a-f]{64}$');

CREATE TABLE dayu_platform.staged_o20_consumed_send_intent_bindings_v1 (
    tenant_id uuid NOT NULL CHECK (tenant_id <> '00000000-0000-0000-0000-000000000000'),
    invocation_id uuid NOT NULL CHECK (invocation_id <> '00000000-0000-0000-0000-000000000000'),
    invocation_version bigint NOT NULL CHECK (invocation_version > 0),
    intent_sha256 char(64) NOT NULL CHECK (intent_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'),
    event_ordinal bigint NOT NULL CHECK (event_ordinal = 2),
    event_sha256 char(64) NOT NULL CHECK (event_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'),

    f_transport_sha256 o20_f_runtime.sha256_hex_v1 NOT NULL,
    origin_sha256 o20_f_runtime.sha256_hex_v1 NOT NULL,
    writer_binding_sha256 o20_f_runtime.sha256_hex_v1 NOT NULL,
    operation_receipt_ordinal bigint NOT NULL CHECK (operation_receipt_ordinal > 0),
    operation_receipt_sha256 o20_f_runtime.sha256_hex_v1 NOT NULL,
    request_sha256 o20_f_runtime.sha256_hex_v1 NOT NULL,
    result_sha256 o20_f_runtime.sha256_hex_v1 NOT NULL,
    writer_epoch bigint NOT NULL CHECK (writer_epoch = operation_receipt_ordinal),
    post_root_sha256 o20_f_runtime.sha256_hex_v1 NOT NULL,
    request_ordinal bigint NOT NULL CHECK (request_ordinal = 0),
    lifecycle_ordinal bigint NOT NULL CHECK (lifecycle_ordinal = 0),
    provider_request_fingerprint o20_f_runtime.sha256_hex_v1 NOT NULL,
    send_intent_receipt_bytes bytea NOT NULL CHECK (octet_length(send_intent_receipt_bytes) BETWEEN 1 AND 8192),
    send_intent_receipt_sha256 o20_f_runtime.sha256_hex_v1 NOT NULL,

    CONSTRAINT o20_binding_leaf_digest CHECK (
        send_intent_receipt_sha256 = pg_catalog.encode(pg_catalog.sha256(
            pg_catalog.convert_to('dayu.agent.provider-receipt/v1', 'UTF8')
            || pg_catalog.decode('00', 'hex') || send_intent_receipt_bytes
        ), 'hex')
    ),
    PRIMARY KEY (tenant_id, invocation_id, invocation_version),
    CONSTRAINT o20_binding_exact_q30_fk FOREIGN KEY
        (tenant_id, invocation_id, invocation_version, intent_sha256, event_ordinal, event_sha256)
        REFERENCES dayu_platform.agent_research_invocation_events
        (tenant_id, invocation_id, invocation_version, intent_sha256, event_ordinal, event_sha256)
        MATCH FULL ON UPDATE NO ACTION ON DELETE RESTRICT NOT DEFERRABLE
);

ALTER TABLE dayu_platform.staged_o20_consumed_send_intent_bindings_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_platform.staged_o20_consumed_send_intent_bindings_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_read ON dayu_platform.staged_o20_consumed_send_intent_bindings_v1
    FOR SELECT TO dayu_platform_function_owner
    USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);
CREATE POLICY tenant_insert ON dayu_platform.staged_o20_consumed_send_intent_bindings_v1
    FOR INSERT TO dayu_platform_function_owner
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);

CREATE TRIGGER deny_change BEFORE UPDATE OR DELETE
    ON dayu_platform.staged_o20_consumed_send_intent_bindings_v1
    FOR EACH ROW EXECUTE FUNCTION o20_f_runtime.reject_change_v1();
CREATE TRIGGER deny_truncate BEFORE TRUNCATE
    ON dayu_platform.staged_o20_consumed_send_intent_bindings_v1
    FOR EACH STATEMENT EXECUTE FUNCTION o20_f_runtime.reject_change_v1();
ALTER TABLE dayu_platform.staged_o20_consumed_send_intent_bindings_v1 ENABLE ALWAYS TRIGGER deny_change;
ALTER TABLE dayu_platform.staged_o20_consumed_send_intent_bindings_v1 ENABLE ALWAYS TRIGGER deny_truncate;

REVOKE ALL ON TABLE dayu_platform.staged_o20_consumed_send_intent_bindings_v1
    FROM PUBLIC, dayu_platform_app, dayu_platform_audit, dayu_platform_system_executor,
         o20_job_recovery, o20_host_relay, dayu_platform_function_owner;
GRANT SELECT, INSERT ON TABLE dayu_platform.staged_o20_consumed_send_intent_bindings_v1
    TO dayu_platform_function_owner;

CREATE FUNCTION o20_f_runtime.snapshot_recovery_binding_v1(
    p_tenant uuid, p_job uuid, p_invocation uuid, p_version bigint, p_intent bytea, p_max_event_bytes bigint
)
RETURNS TABLE (
    issued_event_bytes bytea, dispatch_event_bytes bytea, dispatch_occurred_at timestamptz,
    binding dayu_platform.staged_o20_consumed_send_intent_bindings_v1,
    original_attempt_id uuid, original_attempt_fence bigint, original_attempt_token_sha256 text,
    original_correlation_id uuid, original_run_id text, issuer_id uuid, issuer_fence bigint,
    issuer_expires_utc_us bigint, issuer_issued_utc_us bigint, issuer_dispatch_version bigint,
    issuer_sink_sha256 text, issuer_request_fingerprint text, issuer_binding_fingerprint text,
    issuer_authority_fingerprint text
)
LANGUAGE plpgsql STABLE SECURITY DEFINER PARALLEL UNSAFE CALLED ON NULL INPUT
SET search_path = pg_catalog
SET row_security = on
AS $reader$
DECLARE
    event_row record;
    issue_bytes bytea;
    dispatch_bytes bytea;
    dispatch_time timestamptz;
    dispatch_hash text;
    retained dayu_platform.staged_o20_consumed_send_intent_bindings_v1%ROWTYPE;
    has_binding boolean;
BEGIN
    FOR event_row IN
        SELECT * FROM o20_f_runtime.snapshot_recovery_events_v1(
            p_tenant, p_job, p_invocation, p_version, p_intent, p_max_event_bytes
        )
    LOOP
        IF event_row.event_ordinal = 1 THEN
            issue_bytes := event_row.event_bytes;
        ELSE
            dispatch_bytes := event_row.event_bytes;
            dispatch_time := event_row.occurred_at;
            dispatch_hash := event_row.event_sha256;
        END IF;
    END LOOP;

    SELECT b.* INTO retained
    FROM dayu_platform.staged_o20_consumed_send_intent_bindings_v1 AS b
    WHERE (b.tenant_id, b.invocation_id, b.invocation_version) = (p_tenant, p_invocation, p_version);
    has_binding := FOUND;
    IF dispatch_bytes IS NULL AND NOT has_binding THEN
        RETURN;
    END IF;
    IF NOT has_binding OR dispatch_bytes IS NULL OR issue_bytes IS NULL
        OR retained.intent_sha256::text IS DISTINCT FROM encode(p_intent, 'hex')
        OR retained.event_ordinal IS DISTINCT FROM 2::bigint
        OR retained.event_sha256::text IS DISTINCT FROM dispatch_hash
    THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = 'O20_RECOVERY_BINDING_INTEGRITY';
    END IF;
    RETURN QUERY SELECT issue_bytes, dispatch_bytes, dispatch_time, retained,
        i.original_invocation_attempt_id, i.original_invocation_attempt_fence::bigint,
        i.original_invocation_attempt_token_sha256::text, i.correlation_id, i.reserved_host_run_id::text,
        i.send_authority_id, i.send_authority_fence::bigint,
        (extract(epoch FROM i.send_authority_expires_at) * 1000000)::bigint,
        (extract(epoch FROM i.send_authority_issued_at) * 1000000)::bigint,
        i.start_dispatch_version::bigint, i.authority_sink_key_sha256::text,
        i.send_authority_request_fingerprint::text, i.binding_fingerprint::text,
        i.send_authority_fingerprint::text
    FROM dayu_platform.agent_research_invocations AS i
    JOIN dayu_platform.agent_run_correlations AS c
      ON (c.tenant_id, c.job_run_id, c.id) = (i.tenant_id, i.job_run_id, i.correlation_id)
    WHERE (i.tenant_id, i.job_run_id, i.invocation_id, i.invocation_version, i.intent_sha256)
        = (p_tenant, p_job, p_invocation, p_version, encode(p_intent, 'hex'))
      AND i.send_authority_id IS NOT NULL
      AND ROW(i.send_authority_id, i.send_authority_fence, i.send_authority_issued_at, i.send_authority_expires_at,
              i.send_authority_request_fingerprint, i.send_authority_fingerprint,
              i.start_dispatch_version, i.authority_sink_key_sha256)
          = ROW(c.send_authority_id, c.send_authority_fence, c.send_authority_issued_at, c.send_authority_expires_at,
                c.send_authority_request_fingerprint, c.send_authority_fingerprint,
                c.start_dispatch_version, c.sink_key_sha256);
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = 'O20_RECOVERY_ISSUER_INTEGRITY';
    END IF;
END;
$reader$;

ALTER FUNCTION o20_f_runtime.snapshot_recovery_binding_v1(uuid,uuid,uuid,bigint,bytea,bigint)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION o20_f_runtime.snapshot_recovery_binding_v1(uuid,uuid,uuid,bigint,bytea,bigint)
    FROM PUBLIC, o20_host_relay, o20_job_recovery;
GRANT EXECUTE ON FUNCTION o20_f_runtime.snapshot_recovery_binding_v1(uuid,uuid,uuid,bigint,bytea,bigint)
    TO o20_job_recovery;
