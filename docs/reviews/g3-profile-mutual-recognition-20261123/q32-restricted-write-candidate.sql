-- Q32 受限写入候选，依赖同目录的 q32-source-lock-candidate.sql。
CREATE ROLE dayu_q32_column_grantor NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
GRANT USAGE ON SCHEMA dayu_platform, dayu_q32_source_candidate TO dayu_q32_column_grantor;
GRANT INSERT (tenant_id, invocation_id, invocation_version, intent_sha256,
    request_ordinal, lifecycle_ordinal, host_lifecycle_state, normalized_lifecycle_code,
    usage_classification, adapter_version, adapter_sha256, host_manifest_root_sha256,
    sink_key_sha256, binding_fingerprint, authority_fingerprint, provider_operation_identity_state,
    provider_operation_id, provider_operation_identity_sha256, raw_receipt_bytes, receipt_sha256,
    occurred_at) ON dayu_platform.model_provider_request_receipts TO dayu_q32_column_grantor WITH GRANT OPTION;

CREATE TABLE dayu_q32_source_candidate.approved_projection (
    tenant_id uuid NOT NULL,
    job_run_id uuid NOT NULL,
    invocation_id uuid NOT NULL,
    invocation_version bigint NOT NULL,
    intent_sha256 text NOT NULL,
    envelope_sha256 text NOT NULL,
    f_transport_sha256 text NOT NULL,
    origin_sha256 text NOT NULL,
    receipt_rows jsonb NOT NULL CHECK (jsonb_typeof(receipt_rows)='array'),
    deployment_sha256 text NOT NULL CHECK (deployment_sha256 ~ '^[0-9a-f]{64}$'),
    cutoff_sha256 text NOT NULL CHECK (cutoff_sha256 ~ '^[0-9a-f]{64}$'),
    issuer_oid oid NOT NULL,
    PRIMARY KEY (tenant_id, job_run_id, invocation_id, invocation_version, intent_sha256)
);
REVOKE ALL ON dayu_q32_source_candidate.approved_projection FROM PUBLIC;
GRANT SELECT, UPDATE (tenant_id) ON dayu_q32_source_candidate.approved_projection TO dayu_platform_function_owner;
GRANT INSERT ON dayu_q32_source_candidate.approved_projection TO dayu_platform_function_owner;

CREATE FUNCTION dayu_q32_source_candidate.issue_approval_v1(
    p_tenant uuid, p_job uuid, p_invocation uuid, p_version bigint, p_intent text,
    p_source_xact text, p_envelope text, p_f_sha text, p_origin text, p_rows jsonb,
    p_deployment text, p_cutoff text
) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER
SET search_path TO pg_catalog, pg_temp
SET row_security TO on
SET "app.tenant_id" TO ''
AS $issue$
DECLARE
    v_source record;
    v_issuer oid := session_user::regrole::oid;
BEGIN
    IF p_source_xact IS NULL OR p_source_xact IS DISTINCT FROM pg_current_xact_id_if_assigned()::text THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='Q32_SOURCE_XACT_REQUIRED';
    END IF;
    SELECT s.* INTO STRICT v_source
    FROM dayu_q32_source_candidate.lock_source_v1(p_tenant,p_job,p_invocation,p_version,p_intent) s;
    PERFORM set_config('app.tenant_id',p_tenant::text,true);
    IF NOT EXISTS (
        SELECT FROM dayu_q32_source_candidate.authorization g
        JOIN pg_database d ON d.oid=g.database_oid
        WHERE d.datname=current_database() AND g.executor_oid=v_issuer AND g.purpose='APPROVE'
          AND (g.tenant_id,g.job_run_id,g.invocation_id,g.invocation_version,g.intent_sha256)
            =(p_tenant,p_job,p_invocation,p_version,p_intent)
    ) THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='Q32_APPROVAL_SCOPE_DENIED';
    END IF;
    IF p_envelope IS DISTINCT FROM (v_source.outcome).envelope_sha256::text
       OR NOT EXISTS (
           SELECT FROM dayu_platform.staged_o20_consumed_send_intent_bindings_v1 b
           WHERE (b.tenant_id,b.invocation_id,b.invocation_version,b.intent_sha256)
               =(p_tenant,p_invocation,p_version,p_intent)
             AND (b.f_transport_sha256,b.origin_sha256)=(p_f_sha,p_origin)
       ) THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='Q32_PROJECTION_CONFLICT';
    END IF;
    INSERT INTO dayu_q32_source_candidate.approved_projection
    VALUES (p_tenant,p_job,p_invocation,p_version,p_intent,p_envelope,p_f_sha,p_origin,p_rows,
            p_deployment,p_cutoff,v_issuer)
    ON CONFLICT DO NOTHING;
    IF NOT EXISTS (
        SELECT FROM dayu_q32_source_candidate.approved_projection a
        WHERE (a.tenant_id,a.job_run_id,a.invocation_id,a.invocation_version,a.intent_sha256)
            =(p_tenant,p_job,p_invocation,p_version,p_intent)
          AND (a.envelope_sha256,a.f_transport_sha256,a.origin_sha256,a.receipt_rows,
               a.deployment_sha256,a.cutoff_sha256,a.issuer_oid)
            =(p_envelope,p_f_sha,p_origin,p_rows,p_deployment,p_cutoff,v_issuer)
    ) THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='Q32_PROJECTION_CONFLICT';
    END IF;
END
$issue$;
ALTER FUNCTION dayu_q32_source_candidate.issue_approval_v1(uuid,uuid,uuid,bigint,text,text,text,text,text,jsonb,text,text)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_q32_source_candidate.issue_approval_v1(uuid,uuid,uuid,bigint,text,text,text,text,text,jsonb,text,text)
    FROM PUBLIC;

CREATE TYPE dayu_q32_source_candidate.write_result_v1 AS (
    disposition text, sink_key_sha256 text, envelope_sha256 text, lifecycle_count integer
);

CREATE FUNCTION dayu_q32_source_candidate.apply_approved_projection_v1(
    p_tenant uuid, p_job uuid, p_invocation uuid, p_version bigint, p_intent text,
    p_source_xact text, p_rows jsonb, p_apply boolean
) RETURNS dayu_q32_source_candidate.write_result_v1
LANGUAGE plpgsql SECURITY DEFINER
SET search_path TO pg_catalog, pg_temp
SET row_security TO on
SET "app.tenant_id" TO ''
AS $apply$
DECLARE
    v_source record;
    v_approved jsonb;
    v_expected jsonb;
    v_existing jsonb;
    v_count integer;
    v_written integer;
BEGIN
    IF p_source_xact IS NULL OR p_source_xact IS DISTINCT FROM pg_current_xact_id_if_assigned()::text THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='Q32_SOURCE_XACT_REQUIRED';
    END IF;
    SELECT s.* INTO STRICT v_source
    FROM dayu_q32_source_candidate.lock_source_v1(p_tenant,p_job,p_invocation,p_version,p_intent) s;
    PERFORM set_config('app.tenant_id',p_tenant::text,true);
    IF NOT EXISTS (
        SELECT FROM dayu_q32_source_candidate.authorization g
        JOIN pg_database d ON d.oid=g.database_oid
        WHERE d.datname=current_database() AND g.executor_oid=session_user::regrole::oid AND g.purpose='EXECUTE'
          AND (g.tenant_id,g.job_run_id,g.invocation_id,g.invocation_version,g.intent_sha256)
            =(p_tenant,p_job,p_invocation,p_version,p_intent)
    ) THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='Q32_WRITE_SCOPE_DENIED';
    END IF;
    SELECT a.receipt_rows INTO v_approved
    FROM dayu_q32_source_candidate.approved_projection a
    JOIN dayu_platform.staged_o20_consumed_send_intent_bindings_v1 b
        ON (b.tenant_id,b.invocation_id,b.invocation_version,b.intent_sha256)
        =(a.tenant_id,a.invocation_id,a.invocation_version,a.intent_sha256)
    WHERE (a.tenant_id,a.job_run_id,a.invocation_id,a.invocation_version,a.intent_sha256)
        =(p_tenant,p_job,p_invocation,p_version,p_intent)
      AND (a.envelope_sha256,a.f_transport_sha256,a.origin_sha256)
        =((v_source.outcome).envelope_sha256,b.f_transport_sha256,b.origin_sha256)
      AND a.issuer_oid <> session_user::regrole::oid
    FOR SHARE OF a;
    IF NOT FOUND OR p_rows IS DISTINCT FROM v_approved OR jsonb_array_length(v_approved)=0 THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='Q32_PROJECTION_CONFLICT';
    END IF;

    SELECT count(*)::integer, jsonb_agg(to_jsonb(r) ORDER BY r.request_ordinal,r.lifecycle_ordinal)
      INTO v_count,v_expected
    FROM jsonb_populate_recordset(NULL::dayu_platform.model_provider_request_receipts,v_approved) r
    WHERE (r.tenant_id,r.invocation_id,r.invocation_version,r.intent_sha256,r.sink_key_sha256,
           r.binding_fingerprint,r.authority_fingerprint)
        =(p_tenant,p_invocation,p_version,p_intent,(v_source.outcome).sink_key_sha256,
          v_source.source_binding_sha256,v_source.source_authority_sha256);
    IF v_count <> jsonb_array_length(v_approved) THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='Q32_PROJECTION_CONFLICT';
    END IF;
    SELECT jsonb_agg(to_jsonb(r) ORDER BY r.request_ordinal,r.lifecycle_ordinal) INTO v_existing
    FROM dayu_platform.model_provider_request_receipts r
    WHERE (r.tenant_id,r.invocation_id,r.invocation_version,r.intent_sha256)=(p_tenant,p_invocation,p_version,p_intent);
    IF v_existing IS NOT NULL THEN
        IF v_existing IS DISTINCT FROM v_expected THEN
            RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='Q32_PROJECTION_CONFLICT';
        END IF;
        RETURN ('REPLAYED'::text,(v_source.outcome).sink_key_sha256::text,(v_source.outcome).envelope_sha256::text,v_count);
    END IF;
    IF NOT p_apply THEN
        RETURN ('NEEDS_INSERT'::text,(v_source.outcome).sink_key_sha256::text,(v_source.outcome).envelope_sha256::text,v_count);
    END IF;

    INSERT INTO dayu_platform.model_provider_request_receipts (tenant_id, invocation_id, invocation_version, intent_sha256,
    request_ordinal, lifecycle_ordinal, host_lifecycle_state, normalized_lifecycle_code,
    usage_classification, adapter_version, adapter_sha256, host_manifest_root_sha256,
    sink_key_sha256, binding_fingerprint, authority_fingerprint, provider_operation_identity_state,
    provider_operation_id, provider_operation_identity_sha256, raw_receipt_bytes, receipt_sha256,
    occurred_at)
    SELECT tenant_id, invocation_id, invocation_version, intent_sha256,
    request_ordinal, lifecycle_ordinal, host_lifecycle_state, normalized_lifecycle_code,
    usage_classification, adapter_version, adapter_sha256, host_manifest_root_sha256,
    sink_key_sha256, binding_fingerprint, authority_fingerprint, provider_operation_identity_state,
    provider_operation_id, provider_operation_identity_sha256, raw_receipt_bytes, receipt_sha256,
    occurred_at
    FROM jsonb_populate_recordset(NULL::dayu_platform.model_provider_request_receipts,v_approved);
    GET DIAGNOSTICS v_written=ROW_COUNT;
    SELECT jsonb_agg(to_jsonb(r) ORDER BY r.request_ordinal,r.lifecycle_ordinal) INTO v_existing
    FROM dayu_platform.model_provider_request_receipts r
    WHERE (r.tenant_id,r.invocation_id,r.invocation_version,r.intent_sha256)=(p_tenant,p_invocation,p_version,p_intent);
    IF v_written <> v_count OR v_existing IS DISTINCT FROM v_expected THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='Q32_PROJECTION_CONFLICT';
    END IF;
    RETURN ('INSERTED'::text,(v_source.outcome).sink_key_sha256::text,(v_source.outcome).envelope_sha256::text,v_count);
END
$apply$;
ALTER FUNCTION dayu_q32_source_candidate.apply_approved_projection_v1(uuid,uuid,uuid,bigint,text,text,jsonb,boolean)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_q32_source_candidate.apply_approved_projection_v1(uuid,uuid,uuid,bigint,text,text,jsonb,boolean)
    FROM PUBLIC;
GRANT EXECUTE ON FUNCTION dayu_q32_source_candidate.apply_approved_projection_v1(uuid,uuid,uuid,bigint,text,text,jsonb,boolean)
    TO dayu_q32_column_grantor;

CREATE FUNCTION dayu_q32_source_candidate.import_projection_v1(
    p_tenant uuid, p_job uuid, p_invocation uuid, p_version bigint, p_intent text, p_source_xact text, p_rows jsonb
) RETURNS dayu_q32_source_candidate.write_result_v1
LANGUAGE plpgsql SECURITY DEFINER
SET search_path TO pg_catalog, pg_temp
AS $dispatch$
DECLARE
    v_reply dayu_q32_source_candidate.write_result_v1;
BEGIN
    IF current_user <> 'dayu_q32_column_grantor'
       OR NOT EXISTS (SELECT FROM pg_roles r WHERE r.rolname=current_user
           AND NOT (r.rolcanlogin OR r.rolinherit OR r.rolsuper OR r.rolcreatedb OR r.rolcreaterole
                    OR r.rolreplication OR r.rolbypassrls)
           AND NOT EXISTS (SELECT FROM pg_auth_members m WHERE r.oid IN (m.member,m.roleid))) THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='Q32_GRANTOR_SCOPE_DENIED';
    END IF;
    v_reply := dayu_q32_source_candidate.apply_approved_projection_v1(
        p_tenant,p_job,p_invocation,p_version,p_intent,p_source_xact,p_rows,false);
    IF v_reply.disposition='REPLAYED' THEN
        RETURN v_reply;
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('DAYU_Q32_TEMPORARY_COLUMN_GRANT_V1',0));
    IF has_any_column_privilege('dayu_platform_function_owner','dayu_platform.model_provider_request_receipts','INSERT') THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='Q32_OWNER_ACL_CONFLICT';
    END IF;
    GRANT INSERT (tenant_id, invocation_id, invocation_version, intent_sha256,
    request_ordinal, lifecycle_ordinal, host_lifecycle_state, normalized_lifecycle_code,
    usage_classification, adapter_version, adapter_sha256, host_manifest_root_sha256,
    sink_key_sha256, binding_fingerprint, authority_fingerprint, provider_operation_identity_state,
    provider_operation_id, provider_operation_identity_sha256, raw_receipt_bytes, receipt_sha256,
    occurred_at) ON dayu_platform.model_provider_request_receipts TO dayu_platform_function_owner;
    v_reply := dayu_q32_source_candidate.apply_approved_projection_v1(
        p_tenant,p_job,p_invocation,p_version,p_intent,p_source_xact,p_rows,true);
    REVOKE INSERT (tenant_id, invocation_id, invocation_version, intent_sha256,
    request_ordinal, lifecycle_ordinal, host_lifecycle_state, normalized_lifecycle_code,
    usage_classification, adapter_version, adapter_sha256, host_manifest_root_sha256,
    sink_key_sha256, binding_fingerprint, authority_fingerprint, provider_operation_identity_state,
    provider_operation_id, provider_operation_identity_sha256, raw_receipt_bytes, receipt_sha256,
    occurred_at) ON dayu_platform.model_provider_request_receipts FROM dayu_platform_function_owner;
    IF v_reply.disposition<>'INSERTED'
       OR has_any_column_privilege('dayu_platform_function_owner','dayu_platform.model_provider_request_receipts','INSERT') THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='Q32_OWNER_ACL_CONFLICT';
    END IF;
    RETURN v_reply;
END
$dispatch$;
ALTER FUNCTION dayu_q32_source_candidate.import_projection_v1(uuid,uuid,uuid,bigint,text,text,jsonb)
    OWNER TO dayu_q32_column_grantor;
REVOKE ALL ON FUNCTION dayu_q32_source_candidate.import_projection_v1(uuid,uuid,uuid,bigint,text,text,jsonb) FROM PUBLIC;
