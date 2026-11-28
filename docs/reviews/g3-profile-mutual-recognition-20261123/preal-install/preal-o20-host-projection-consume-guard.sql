-- P-REAL DRAFT / NOT ISSUED / NOT VERIFIED
-- source: docs/plans/shadow-execution-owner-20261114/staged-o20-host-projection-consume-guard.sql
-- source-sha256: a559b808c3f1b4a1a42a5e59d52457a53dd28bc14089aca84d8034911c19814a
-- changes: schema/role/profile renamed only
-- see manifest.json and preal_lint.py in this directory
-- Host 提交后投影及消费前守卫；在原消费函数之后、同一安装事务中执行。
CREATE TABLE dayu_platform.o20_host_send_projections_v1 (
    tenant_id uuid NOT NULL CHECK (tenant_id <> '00000000-0000-0000-0000-000000000000'::uuid),
    job_run_id uuid NOT NULL CHECK (job_run_id <> '00000000-0000-0000-0000-000000000000'::uuid),
    invocation_id uuid NOT NULL CHECK (invocation_id <> '00000000-0000-0000-0000-000000000000'::uuid),
    invocation_version bigint NOT NULL CHECK (invocation_version > 0),
    intent_sha256 o20_f_runtime.sha256_hex_v1 NOT NULL,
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
    profile text NOT NULL CHECK (profile ~ '^DAYU_PRODUCTION_V[0-9]+$'),
    recorded_at timestamptz NOT NULL CHECK (isfinite(recorded_at)),
    PRIMARY KEY (tenant_id, invocation_id, invocation_version),
    CONSTRAINT o20_host_projection_leaf_digest CHECK (
        send_intent_receipt_sha256 = pg_catalog.encode(pg_catalog.sha256(
            pg_catalog.convert_to('dayu.agent.provider-receipt/v1', 'UTF8')
            || pg_catalog.decode('00', 'hex') || send_intent_receipt_bytes
        ), 'hex')
    )
);
ALTER TABLE dayu_platform.o20_host_send_projections_v1 OWNER TO dayu_platform_function_owner;
ALTER TABLE dayu_platform.o20_host_send_projections_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_platform.o20_host_send_projections_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_read ON dayu_platform.o20_host_send_projections_v1
    FOR SELECT TO dayu_platform_function_owner
    USING (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);
CREATE POLICY tenant_insert ON dayu_platform.o20_host_send_projections_v1
    FOR INSERT TO dayu_platform_function_owner
    WITH CHECK (tenant_id = nullif(current_setting('app.tenant_id', true), '')::uuid);
CREATE TRIGGER deny_change BEFORE UPDATE OR DELETE ON dayu_platform.o20_host_send_projections_v1
    FOR EACH ROW EXECUTE FUNCTION o20_f_runtime.reject_change_v1();
CREATE TRIGGER deny_truncate BEFORE TRUNCATE ON dayu_platform.o20_host_send_projections_v1
    FOR EACH STATEMENT EXECUTE FUNCTION o20_f_runtime.reject_change_v1();
ALTER TABLE dayu_platform.o20_host_send_projections_v1 ENABLE ALWAYS TRIGGER deny_change;
ALTER TABLE dayu_platform.o20_host_send_projections_v1 ENABLE ALWAYS TRIGGER deny_truncate;
REVOKE ALL ON TABLE dayu_platform.o20_host_send_projections_v1
    FROM PUBLIC, dayu_platform_app, dayu_platform_audit, dayu_platform_system_executor,
         o20_job_recovery, o20_host_relay, dayu_platform_function_owner;
GRANT SELECT, INSERT ON TABLE dayu_platform.o20_host_send_projections_v1 TO dayu_platform_function_owner;
GRANT USAGE ON SCHEMA dayu_o20_api TO o20_host_relay;

CREATE FUNCTION dayu_o20_api.record_host_send_projection_v1(
    p_tenant uuid, p_job uuid, p_invocation uuid, p_version bigint, p_intent text,
    p_writer_binding text, p_operation_ordinal bigint, p_operation_hash text,
    p_request_hash text, p_result_hash text, p_writer_epoch bigint, p_post_root text,
    p_request_ordinal bigint, p_lifecycle_ordinal bigint, p_provider_fingerprint text,
    p_receipt_bytes bytea, p_receipt_hash text
)
RETURNS text
LANGUAGE plpgsql VOLATILE SECURITY DEFINER PARALLEL UNSAFE CALLED ON NULL INPUT
SET search_path = pg_catalog
SET row_security = on
AS $relay$
DECLARE
    expected dayu_platform.o20_host_send_projections_v1%ROWTYPE;
    retained dayu_platform.o20_host_send_projections_v1%ROWTYPE;
    v_profile text;
    inserted boolean := false;
BEGIN
    IF session_user <> 'o20_host_relay' OR current_setting('role') <> 'none'
        OR current_setting('session_replication_role') <> 'origin'
        OR pg_my_temp_schema() <> 0
        OR NOT EXISTS (
            SELECT FROM pg_catalog.pg_roles r WHERE r.rolname = session_user AND r.rolcanlogin
              AND NOT (r.rolsuper OR r.rolinherit OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls)
              AND NOT EXISTS (SELECT FROM pg_catalog.pg_auth_members m WHERE r.oid IN (m.member, m.roleid))
        )
    THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'O20_HOST_PROJECTION_RELAY_REQUIRED';
    END IF;
    BEGIN
        IF p_tenant IS NULL OR nullif(current_setting('app.tenant_id', true), '')::uuid IS DISTINCT FROM p_tenant THEN
            RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'O20_HOST_PROJECTION_TENANT_REQUIRED';
        END IF;
    EXCEPTION WHEN invalid_text_representation THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'O20_HOST_PROJECTION_TENANT_REQUIRED';
    END;
    SELECT l.profile INTO v_profile FROM o20_f_runtime.install_ledger l
    JOIN pg_catalog.pg_database d ON (l.database_oid, l.database_name) = (d.oid, d.datname)
    WHERE d.datname = current_database() AND l.tenant_id = p_tenant
      AND (l.relay_oid, l.relay_name) = (session_user::regrole::oid, session_user)
      AND l.profile ~ '^DAYU_PRODUCTION_V[0-9]+$';
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'O20_HOST_PROJECTION_RELAY_REQUIRED';
    END IF;
    expected := ROW(p_tenant, p_job, p_invocation, p_version, p_intent,
        p_writer_binding, p_operation_ordinal, p_operation_hash, p_request_hash, p_result_hash,
        p_writer_epoch, p_post_root, p_request_ordinal, p_lifecycle_ordinal, p_provider_fingerprint,
        p_receipt_bytes, p_receipt_hash, v_profile, clock_timestamp());
    SELECT h.* INTO retained FROM dayu_platform.o20_host_send_projections_v1 h
    WHERE (h.tenant_id, h.invocation_id, h.invocation_version) = (p_tenant, p_invocation, p_version);
    IF NOT FOUND THEN
        INSERT INTO dayu_platform.o20_host_send_projections_v1 SELECT (expected).*
        ON CONFLICT (tenant_id, invocation_id, invocation_version) DO NOTHING;
        inserted := FOUND;
        SELECT h.* INTO STRICT retained FROM dayu_platform.o20_host_send_projections_v1 h
        WHERE (h.tenant_id, h.invocation_id, h.invocation_version) = (p_tenant, p_invocation, p_version);
    END IF;
    expected.recorded_at := retained.recorded_at;
    IF expected IS DISTINCT FROM retained THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = 'O20_HOST_PROJECTION_CONFLICT';
    END IF;
    RETURN CASE WHEN inserted THEN 'INSERTED' ELSE 'REPLAYED' END;
END;
$relay$;
ALTER FUNCTION dayu_o20_api.record_host_send_projection_v1(
    uuid,uuid,uuid,bigint,text,text,bigint,text,text,text,bigint,text,bigint,bigint,text,bytea,text
) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_o20_api.record_host_send_projection_v1(
    uuid,uuid,uuid,bigint,text,text,bigint,text,text,text,bigint,text,bigint,bigint,text,bytea,text
) FROM PUBLIC, dayu_platform_app, dayu_platform_audit, dayu_platform_system_executor,
       o20_job_recovery, o20_host_relay;
GRANT EXECUTE ON FUNCTION dayu_o20_api.record_host_send_projection_v1(
    uuid,uuid,uuid,bigint,text,text,bigint,text,text,text,bigint,text,bigint,bigint,text,bytea,text
) TO o20_host_relay;

ALTER FUNCTION o20_f_runtime.consume_issued_send_authority_v1(
    uuid,uuid,bigint,text,dayu_platform.staged_o20_consumed_send_intent_bindings_v1,bigint
) RENAME TO _consume_issued_send_authority_core_v1;
DO $private_core$
DECLARE
    grantee_name text;
BEGIN
    FOR grantee_name IN
        SELECT CASE WHEN a.grantee = 0 THEN 'PUBLIC' ELSE quote_ident(r.rolname) END
        FROM pg_catalog.pg_proc p
        CROSS JOIN LATERAL pg_catalog.aclexplode(COALESCE(p.proacl, acldefault('f', p.proowner))) a
        LEFT JOIN pg_catalog.pg_roles r ON r.oid = a.grantee
        WHERE p.oid = 'o20_f_runtime._consume_issued_send_authority_core_v1(uuid,uuid,bigint,text,dayu_platform.staged_o20_consumed_send_intent_bindings_v1,bigint)'::regprocedure
          AND a.grantee <> p.proowner AND a.privilege_type = 'EXECUTE'
    LOOP
        EXECUTE 'REVOKE ALL ON FUNCTION o20_f_runtime._consume_issued_send_authority_core_v1(uuid,uuid,bigint,text,dayu_platform.staged_o20_consumed_send_intent_bindings_v1,bigint) FROM ' || grantee_name || ' CASCADE';
    END LOOP;
END;
$private_core$;

CREATE FUNCTION o20_f_runtime.consume_issued_send_authority_v1(
    p_job uuid, p_attempt uuid, p_fence bigint, p_token_sha256 text,
    p_binding dayu_platform.staged_o20_consumed_send_intent_bindings_v1, p_max_event_bytes bigint
)
RETURNS dayu_platform.agent_research_invocation_events
LANGUAGE plpgsql VOLATILE SECURITY INVOKER PARALLEL UNSAFE CALLED ON NULL INPUT
SET search_path = pg_catalog
SET row_security = on
AS $guard$
BEGIN
    IF current_user <> 'dayu_platform_function_owner' THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'O20_CONSUMPTION_OWNER_REQUIRED';
    END IF;
    BEGIN
        IF p_binding.tenant_id IS NULL
            OR nullif(current_setting('app.tenant_id', true), '')::uuid IS DISTINCT FROM p_binding.tenant_id
        THEN
            RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = 'O20_HOST_PROJECTION_MISMATCH';
        END IF;
    EXCEPTION WHEN invalid_text_representation THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = 'O20_HOST_PROJECTION_MISMATCH';
    END;
    IF NOT EXISTS (
        SELECT FROM dayu_platform.o20_host_send_projections_v1 h
        WHERE (h.tenant_id, h.job_run_id, h.invocation_id, h.invocation_version, h.intent_sha256::text)
            = (p_binding.tenant_id, p_job, p_binding.invocation_id, p_binding.invocation_version, p_binding.intent_sha256::text)
          AND ROW(h.writer_binding_sha256, h.operation_receipt_ordinal, h.operation_receipt_sha256,
                  h.request_sha256, h.result_sha256, h.writer_epoch, h.post_root_sha256,
                  h.request_ordinal, h.lifecycle_ordinal, h.provider_request_fingerprint,
                  h.send_intent_receipt_bytes, h.send_intent_receipt_sha256)
              IS NOT DISTINCT FROM ROW(p_binding.writer_binding_sha256, p_binding.operation_receipt_ordinal,
                  p_binding.operation_receipt_sha256, p_binding.request_sha256, p_binding.result_sha256,
                  p_binding.writer_epoch, p_binding.post_root_sha256, p_binding.request_ordinal,
                  p_binding.lifecycle_ordinal, p_binding.provider_request_fingerprint,
                  p_binding.send_intent_receipt_bytes, p_binding.send_intent_receipt_sha256)
    ) THEN
        RAISE EXCEPTION USING ERRCODE = '55000', MESSAGE = 'O20_HOST_PROJECTION_MISMATCH';
    END IF;
    RETURN o20_f_runtime._consume_issued_send_authority_core_v1(
        p_job, p_attempt, p_fence, p_token_sha256, p_binding, p_max_event_bytes
    );
END;
$guard$;
ALTER FUNCTION o20_f_runtime.consume_issued_send_authority_v1(
    uuid,uuid,bigint,text,dayu_platform.staged_o20_consumed_send_intent_bindings_v1,bigint
) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION o20_f_runtime.consume_issued_send_authority_v1(
    uuid,uuid,bigint,text,dayu_platform.staged_o20_consumed_send_intent_bindings_v1,bigint
) FROM PUBLIC, dayu_platform_app, dayu_platform_audit, dayu_platform_system_executor,
       o20_job_recovery, o20_host_relay;
