DO $install$
BEGIN
    IF CURRENT_USER<>SESSION_USER OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'none'
       OR NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname=SESSION_USER AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_O16_D2_INSTALL_DENIED';
    END IF;
    IF (SELECT pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(prosrc,'UTF8')),'hex')
        FROM pg_catalog.pg_proc
        WHERE oid='dayu_shadow_execution._assert_shadow_fill_publisher_v1(uuid,name,oid)'::regprocedure)
        IS DISTINCT FROM 'd6252f466805497f2b2e2ea63b2c17984d2a4be7f0c702df1774886890f7ba3b' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_O16_D2_PUBLISHER_PREIMAGE_INVALID';
    END IF;
    IF NOT EXISTS (
        SELECT FROM pg_catalog.pg_namespace namespace
        WHERE namespace.nspname='dayu_shadow_o16' AND namespace.nspowner=CURRENT_USER::regrole
          AND pg_catalog.has_schema_privilege('dayu_platform_function_owner',namespace.oid,'USAGE')
          AND NOT pg_catalog.has_schema_privilege('dayu_platform_function_owner',namespace.oid,'CREATE')
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_O16_D2_NAMESPACE_PREIMAGE_INVALID';
    END IF;
END;
$install$;

CREATE TABLE dayu_shadow_o16.d2_installations_v1 (
    tenant_id uuid PRIMARY KEY REFERENCES dayu_platform.organizations(id) ON DELETE RESTRICT,
    database_oid oid NOT NULL UNIQUE,
    publisher_login_name name NOT NULL,
    publisher_login_oid oid NOT NULL,
    app_login_name name NOT NULL,
    app_login_oid oid NOT NULL,
    admin_login_name name NOT NULL,
    admin_login_oid oid NOT NULL,
    phase_bytes bytea NOT NULL CHECK (octet_length(phase_bytes) BETWEEN 1 AND 16384),
    phase_sha256 text NOT NULL CHECK (phase_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'),
    historical_preimage_bytes bytea NOT NULL CHECK (octet_length(historical_preimage_bytes) BETWEEN 1 AND 16777216),
    historical_preimage_sha256 text NOT NULL CHECK (historical_preimage_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'),
    UNIQUE (tenant_id,phase_sha256),
    CHECK (publisher_login_oid<>app_login_oid AND publisher_login_oid<>admin_login_oid AND app_login_oid<>admin_login_oid)
);

ALTER TABLE dayu_shadow_o16.d2_installations_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_shadow_o16.d2_installations_v1 FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE dayu_shadow_o16.d2_installations_v1
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher,
     dayu_platform_function_owner;
-- The private organization trigger needs the binding for OLD.id even with an absent or forged APP GUC.
CREATE POLICY d2_installations_owner_read_v1 ON dayu_shadow_o16.d2_installations_v1
FOR SELECT TO dayu_platform_function_owner USING (true);
GRANT SELECT (tenant_id,database_oid,publisher_login_name,publisher_login_oid,app_login_name,app_login_oid,
              admin_login_name,admin_login_oid,phase_sha256) ON TABLE dayu_shadow_o16.d2_installations_v1
TO dayu_platform_function_owner;

CREATE FUNCTION dayu_shadow_o16._guard_d2_installation_insert_v1() RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    document jsonb;
    digest_key text;
    invalid constant text:='SHADOW_O16_D2_INSTALLATION_INVALID';
BEGIN
    IF CURRENT_USER<>SESSION_USER OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'none'
       OR SESSION_USER IS DISTINCT FROM NEW.admin_login_name
       OR NOT EXISTS (SELECT FROM pg_catalog.pg_roles r
                      WHERE (r.rolname,r.oid)=(NEW.admin_login_name,NEW.admin_login_oid) AND r.rolcanlogin AND r.rolsuper)
       OR NEW.database_oid IS DISTINCT FROM (SELECT oid FROM pg_catalog.pg_database WHERE datname=pg_catalog.current_database())
       OR NOT EXISTS (SELECT FROM pg_catalog.pg_roles r
                      WHERE (r.rolname,r.oid)=(NEW.publisher_login_name,NEW.publisher_login_oid) AND r.rolcanlogin)
       OR NOT EXISTS (SELECT FROM pg_catalog.pg_roles r
                      WHERE (r.rolname,r.oid)=(NEW.app_login_name,NEW.app_login_oid) AND r.rolcanlogin)
       OR NOT EXISTS (SELECT FROM dayu_platform.organizations WHERE id=NEW.tenant_id AND status='active') THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_O16_D2_INSTALL_DENIED';
    END IF;
    IF NEW.phase_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal('DAYU_O16_D2_PHASE_V1',NEW.phase_bytes)::text
       OR NEW.historical_preimage_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
           'DAYU_O16_D2_HISTORICAL_PREIMAGE_V1',NEW.historical_preimage_bytes)::text THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    document:=dayu_platform.parse_pg_retained_canonical_document_v1(NEW.phase_bytes)::jsonb;
    IF jsonb_typeof(document) IS DISTINCT FROM 'object'
       OR (SELECT count(*) FROM jsonb_object_keys(document))<>22
       OR document->>'format' IS DISTINCT FROM 'DAYU_O16_D2_PHASE_V1'
       OR document->'tenant_id' IS DISTINCT FROM to_jsonb(NEW.tenant_id)
       OR document->'database_oid' IS DISTINCT FROM to_jsonb(NEW.database_oid::bigint)
       OR document->'publisher_login_name' IS DISTINCT FROM to_jsonb(NEW.publisher_login_name::text)
       OR document->'publisher_login_oid' IS DISTINCT FROM to_jsonb(NEW.publisher_login_oid::bigint)
       OR document->'app_login_name' IS DISTINCT FROM to_jsonb(NEW.app_login_name::text)
       OR document->'app_login_oid' IS DISTINCT FROM to_jsonb(NEW.app_login_oid::bigint)
       OR document->'admin_login_name' IS DISTINCT FROM to_jsonb(NEW.admin_login_name::text)
       OR document->'admin_login_oid' IS DISTINCT FROM to_jsonb(NEW.admin_login_oid::bigint)
       OR document->>'historical_preimage_sha256' IS DISTINCT FROM NEW.historical_preimage_sha256
       OR document->>'source_manifest_sha256' IS DISTINCT FROM '9e21abd42e5b152ebe113ff527652f515f8482d8b3a979db81df54b2ea6a8f46'
       OR document->>'executable_manifest_sha256' IS DISTINCT FROM 'd9383af7a00c2ddf64be8527e0d4a0150bd852394ced5f1f21d3d1c99ad357ab'
       OR document->>'descriptor_sha256' IS DISTINCT FROM '8a52e243626bc9609f36178366cfca8d8f97eee5bd2026b811b248699d67707e'
       OR document->>'buy_combined_body_sha256' IS DISTINCT FROM '7d8aaf6f7a747e8fc7c9487c4a7dfe03bf0ee7db0b2f90bafa37b9bc399ce517'
       OR document->>'sell_t0_body_sha256' IS DISTINCT FROM 'c996057e437183bc98a3b1c5098d93a4e4025ce231a1882496d1ccabf8ee29d2'
       OR document->>'mixed_buy_body_sha256' IS DISTINCT FROM '38b2ca0f6c650cc95cd425258f4e4b026cd8ec467966a660c43ba371d133728d'
       OR document->>'mixed_issuer_profile_sha256' IS DISTINCT FROM 'db7bccb0d30cc56b4777ba087a0d717e8328d305a16264752480a87357668d70' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOREACH digest_key IN ARRAY ARRAY[
        'p1_marker_sha256','d1_marker_sha256','q0_marker_sha256','q0_authority_sha256','economic_authority_sha256'
    ] LOOP
        IF jsonb_typeof(document->digest_key) IS DISTINCT FROM 'string'
           OR (document->>digest_key COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$') IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END LOOP;
    RETURN NEW;
END;
$body$;

REVOKE ALL ON FUNCTION dayu_shadow_o16._guard_d2_installation_insert_v1() FROM PUBLIC;
CREATE TRIGGER d2_installations_guard_insert BEFORE INSERT ON dayu_shadow_o16.d2_installations_v1
FOR EACH ROW EXECUTE FUNCTION dayu_shadow_o16._guard_d2_installation_insert_v1();
CREATE TRIGGER d2_installations_deny_change BEFORE UPDATE OR DELETE ON dayu_shadow_o16.d2_installations_v1
FOR EACH ROW EXECUTE FUNCTION dayu_fill_source._deny_release_approval_mutation_v1();
CREATE TRIGGER d2_installations_deny_truncate BEFORE TRUNCATE ON dayu_shadow_o16.d2_installations_v1
FOR EACH STATEMENT EXECUTE FUNCTION dayu_fill_source._deny_release_approval_mutation_v1();
ALTER TABLE dayu_shadow_o16.d2_installations_v1 ENABLE ALWAYS TRIGGER d2_installations_guard_insert;
ALTER TABLE dayu_shadow_o16.d2_installations_v1 ENABLE ALWAYS TRIGGER d2_installations_deny_change;
ALTER TABLE dayu_shadow_o16.d2_installations_v1 ENABLE ALWAYS TRIGGER d2_installations_deny_truncate;

CREATE TABLE dayu_fill_source.mixed_closure_receipts_v1 (
    tenant_id uuid NOT NULL,
    producer_rule_version bigint NOT NULL,
    config_version bigint NOT NULL,
    config_hash char(64) NOT NULL,
    phase_sha256 text NOT NULL,
    closure_bytes bytea NOT NULL CHECK (octet_length(closure_bytes) BETWEEN 1 AND 402653184),
    closure_sha256 text NOT NULL CHECK (closure_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'),
    PRIMARY KEY (tenant_id,producer_rule_version,config_version,config_hash),
    FOREIGN KEY (tenant_id,producer_rule_version,config_version,config_hash)
        REFERENCES dayu_fill_control.producer_config_v1 (tenant_id,producer_rule_version,config_version,config_hash)
        ON UPDATE RESTRICT ON DELETE RESTRICT,
    FOREIGN KEY (tenant_id,phase_sha256) REFERENCES dayu_shadow_o16.d2_installations_v1 (tenant_id,phase_sha256)
        ON UPDATE RESTRICT ON DELETE RESTRICT
);
ALTER TABLE dayu_fill_source.mixed_closure_receipts_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_fill_source.mixed_closure_receipts_v1 FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE dayu_fill_source.mixed_closure_receipts_v1
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher,
     dayu_platform_function_owner;
CREATE POLICY mixed_closure_owner_read_v1 ON dayu_fill_source.mixed_closure_receipts_v1
FOR SELECT TO dayu_platform_function_owner
USING (tenant_id::text=pg_catalog.current_setting('app.tenant_id',true));
GRANT SELECT ON TABLE dayu_fill_source.mixed_closure_receipts_v1 TO dayu_platform_function_owner;

-- Preserve the exact original publisher gate, then narrow it for the installed tenant.
CREATE OR REPLACE FUNCTION dayu_shadow_execution._assert_shadow_fill_publisher_v1(p_tenant uuid,p_login name,p_login_oid oid)
RETURNS void LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
BEGIN
    IF p_tenant IS NULL OR p_tenant::text IS DISTINCT FROM pg_catalog.current_setting('app.tenant_id',true)
       OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'dayu_shadow_fill_publisher'
       OR pg_catalog.current_setting('transaction_isolation')<>'read committed'
       OR pg_catalog.pg_my_temp_schema()<>0
       OR NOT EXISTS (
           SELECT 1 FROM pg_catalog.pg_roles s
           JOIN pg_catalog.pg_auth_members m ON m.member=s.oid
           WHERE s.rolname=SESSION_USER AND s.rolname=p_login AND s.oid=p_login_oid AND s.rolcanlogin
             AND NOT (s.rolsuper OR s.rolcreaterole OR s.rolcreatedb OR s.rolreplication OR s.rolbypassrls)
             AND m.roleid='dayu_shadow_fill_publisher'::regrole
             AND m.set_option AND NOT (m.inherit_option OR m.admin_option)
             AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_auth_members other
                             WHERE other.member=s.oid AND other.roleid<>m.roleid)
             AND NOT EXISTS (SELECT 1 FROM pg_catalog.pg_auth_members upstream WHERE upstream.member=m.roleid)
       ) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_FILL_PUBLISHER_AUTHORIZATION_DENIED';
    END IF;
    IF EXISTS (
        SELECT FROM dayu_shadow_o16.d2_installations_v1 AS installed
        WHERE installed.tenant_id=p_tenant
          AND (ROW(installed.publisher_login_name,installed.publisher_login_oid) IS DISTINCT FROM ROW(p_login,p_login_oid)
               OR NOT EXISTS (SELECT FROM dayu_platform.organizations WHERE id=p_tenant AND status='active'))
    ) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_FILL_PUBLISHER_AUTHORIZATION_DENIED';
    END IF;
END;
$body$;

CREATE FUNCTION dayu_shadow_o16._d2_mixed_release_for_config_v1(p_config dayu_fill_control.producer_config_v1)
RETURNS dayu_fill_source.release_approvals_v1 LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    approved dayu_fill_source.release_approvals_v1%ROWTYPE;
    invalid constant text:='SHADOW_FILL_D2_MIXED_CONFIG_INVALID';
    mixed_body constant text:='38b2ca0f6c650cc95cd425258f4e4b026cd8ec467966a660c43ba371d133728d';
    sell_body constant text:='c996057e437183bc98a3b1c5098d93a4e4025ce231a1882496d1ccabf8ee29d2';
BEGIN
    SELECT r.* INTO approved
    FROM dayu_fill_source.release_approvals_v1 AS r
    JOIN dayu_shadow_o16.d2_installations_v1 AS installed ON installed.tenant_id=r.tenant_id
    WHERE (r.tenant_id,r.producer_rule_version,r.config_version,r.config_hash,r.artifact_id,r.artifact_version)
        = (p_config.tenant_id,p_config.producer_rule_version,p_config.config_version,p_config.config_hash,
           p_config.config_artifact_id,p_config.config_artifact_version)
      AND (r.publisher_login,r.publisher_login_oid)=(installed.publisher_login_name,installed.publisher_login_oid)
      AND r.config_body_sha256=p_config.producer_body_sha256
      AND (r.config_body_sha256::text,r.issuer_profile_sha256::text) IN (
          (mixed_body,'db7bccb0d30cc56b4777ba087a0d717e8328d305a16264752480a87357668d70'),
          (sell_body,'a657f3b4e2eb8ea042a194385c0ead551fb485cf23f505f70ee3686e046b5785'));
    IF NOT FOUND OR (CASE approved.config_body_sha256::text
        WHEN mixed_body THEN dayu_shadow_execution._verify_mixed_buy_deployment_v1()
        WHEN sell_body THEN dayu_shadow_execution._verify_sell_t0_deployment_v1()
       END) IS DISTINCT FROM approved.config_body_sha256::text
       OR dayu_fill_control._verified_fill_config_hash_v1(p_config) IS DISTINCT FROM approved.config_hash THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN approved;
END;
$body$;

ALTER FUNCTION dayu_shadow_o16._d2_mixed_release_for_config_v1(dayu_fill_control.producer_config_v1)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16._d2_mixed_release_for_config_v1(dayu_fill_control.producer_config_v1) FROM PUBLIC;

-- The original approval command computes reachability. At the DB boundary, reconstruct its sealed witness
-- from the whole approval relation and original retained facts, never from the submitted receipt.
CREATE FUNCTION dayu_shadow_o16._d2_mixed_closure_bytes_v1(
    p_phase_sha256 text,p_config dayu_fill_control.producer_config_v1,p_release dayu_fill_source.release_approvals_v1
) RETURNS bytea LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    sources json;
    direct_sources json;
    source_identity json;
    invalid constant text:='SHADOW_FILL_SOURCE_CLOSURE_INVALID';
BEGIN
    SELECT json_agg(json_build_object('identity',s.identity,'inline_bytes_sha256',s.inline_sha)
                   ORDER BY dayu_platform.encode_pg_retained_json_value_v1(s.identity,1))
      INTO sources
    FROM (
        SELECT json_build_object(
            'tenant_id',a.tenant_id,'artifact_id',a.artifact_id,'artifact_version',a.artifact_version,
            'artifact_content_sha256',a.artifact_content_sha256::text,'schema_name',a.schema_name,
            'schema_version',a.schema_version,'state',a.artifact_state,
            'producer_receipt_schema_name',a.producer_receipt_schema_name,
            'producer_receipt_schema_version',a.producer_receipt_schema_version,
            'producer_receipt_sha256',a.producer_receipt_sha256::text
        ) AS identity,a.inline_bytes_sha256::text AS inline_sha
        FROM dayu_fill_source.source_approvals_v1 AS a
        WHERE (a.tenant_id,a.config_hash)=(p_config.tenant_id,p_config.config_hash)
    ) AS s;
    IF sources IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT sealed.source_roster INTO STRICT direct_sources
    FROM dayu_shadow_execution._read_sealed_shadow_fill_config_v1(
        p_config.tenant_id,p_config.config_artifact_id,p_config.config_artifact_version,p_config.config_artifact_content_sha256
    ) AS sealed;
    IF json_array_length(direct_sources) IS DISTINCT FROM 3 OR EXISTS (
        SELECT FROM json_array_elements(direct_sources) AS direct(ref)
        WHERE NOT EXISTS (
            SELECT FROM json_array_elements(sources) AS approved(item)
            WHERE (approved.item->'identity')::jsonb=dayu_platform.intrinsic_pg_retained_source_v1(direct.ref)::jsonb
        )
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOR source_identity IN SELECT value->'identity' FROM json_array_elements(sources) LOOP
        PERFORM dayu_shadow_execution._assert_shadow_fill_source_approval_v1(
            p_config.tenant_id,source_identity,p_config.config_hash);
    END LOOP;
    RETURN dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'phase_sha256',p_phase_sha256,'tenant_id',p_config.tenant_id,
        'producer_rule_version',p_config.producer_rule_version,'config_version',p_config.config_version,
        'config_hash',p_config.config_hash::text,'config_artifact_id',p_config.config_artifact_id,
        'config_artifact_version',p_config.config_artifact_version,
        'config_artifact_content_sha256',p_config.config_artifact_content_sha256::text,
        'config_schema_name',p_config.config_schema_name,'config_schema_version',p_config.config_schema_version,
        'config_artifact_state',p_config.config_artifact_state,
        'producer_receipt_schema_name',p_config.producer_receipt_schema_name,
        'producer_receipt_schema_version',p_config.producer_receipt_schema_version,
        'producer_receipt_sha256',p_config.producer_receipt_sha256::text,
        'producer_body_sha256',p_config.producer_body_sha256::text,
        'issuer_profile_sha256',p_release.issuer_profile_sha256::text,'publisher_login',p_release.publisher_login::text,
        'publisher_login_oid',p_release.publisher_login_oid::bigint,'sources',sources
    ),1);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_o16._d2_mixed_closure_bytes_v1(
    text,dayu_fill_control.producer_config_v1,dayu_fill_source.release_approvals_v1
) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16._d2_mixed_closure_bytes_v1(
    text,dayu_fill_control.producer_config_v1,dayu_fill_source.release_approvals_v1
) FROM PUBLIC;

-- Revalidate a typed identity without treating the business-content digest as the INLINE digest.
CREATE FUNCTION dayu_shadow_o16._read_d2_closure_artifact_v1(p_tenant uuid,p_identity json)
RETURNS TABLE(inline_bytes bytea,producer_receipt_bytes bytea,media_type text)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
BEGIN
    PERFORM dayu_platform._rr_t_sealedartifactidentityv1_f2d51428(p_identity);
    IF p_identity->>'tenant_id' IS DISTINCT FROM p_tenant::text THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_FILL_SOURCE_CLOSURE_INVALID';
    END IF;
    SELECT a.inline_bytes,a.producer_receipt_bytes,a.media_type::text INTO STRICT inline_bytes,producer_receipt_bytes,media_type
    FROM dayu_platform.quant_artifacts AS a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256,a.schema_name,a.schema_version,a.state,
           a.producer_receipt_schema_name,a.producer_receipt_schema_version,a.producer_receipt_sha256)
        =(p_tenant,(p_identity->>'artifact_id')::uuid,(p_identity->>'artifact_version')::bigint,
          (p_identity->>'artifact_content_sha256')::character(64),p_identity->>'schema_name',
          (p_identity->>'schema_version')::integer,'SEALED',p_identity->>'producer_receipt_schema_name',
          (p_identity->>'producer_receipt_schema_version')::integer,
          (p_identity->>'producer_receipt_sha256')::character(64))
      AND a.content_mode='INLINE' AND octet_length(a.inline_bytes) BETWEEN 1 AND 268435456
      AND octet_length(a.producer_receipt_bytes) BETWEEN 1 AND 402653184
      AND encode(sha256(a.producer_receipt_bytes),'hex')=p_identity->>'producer_receipt_sha256';
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_FILL_SOURCE_CLOSURE_INVALID';
END;
$body$;
ALTER FUNCTION dayu_shadow_o16._read_d2_closure_artifact_v1(uuid,json) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16._read_d2_closure_artifact_v1(uuid,json) FROM PUBLIC;

CREATE FUNCTION dayu_shadow_o16._read_d2_cohort_policy_sources_v1(
    p_config dayu_fill_control.producer_config_v1,p_cohort json
) RETURNS TABLE(cohort_policy json,identity json,inline_bytes_sha256 text)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    cohort record;
    parent record;
    policy dayu_platform.quant_policy_snapshots%ROWTYPE;
    sealed dayu_o08_policy_source.seal_receipts_v1%ROWTYPE;
    approval dayu_o08_policy_source.approvals_v1%ROWTYPE;
    verified record;
    manifest record;
    manifest_identity json;
    manifest_receipt json;
    manifest_roster json[];
    config_record record;
    config_window jsonb;
    config_document jsonb;
    config_window_id uuid;
    eligible_slot_count bigint;
    aligned_slot_count bigint;
    knowledge jsonb;
    source json;
    policy_scope character(64);
    invalid constant text:='SHADOW_FILL_D2_POLICY_SCOPE_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner'
       OR p_config.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF json_typeof(p_cohort) IS DISTINCT FROM 'object'
       OR (SELECT count(*) FROM json_each(p_cohort))<>7
       OR NOT (p_cohort::jsonb ?& ARRAY['tenant_id','experiment_id','experiment_version','experiment_config_sha256',
               'decision_batch_id','decision_batch_version','decision_batch_sha256']) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._rr_t_uuid_2a898bc9(p_cohort->'tenant_id'),
            dayu_platform._rr_t_uuid_2a898bc9(p_cohort->'experiment_id'),
            dayu_platform._rr_t_i64positive_e9bd5965(p_cohort->'experiment_version'),
            dayu_platform._rr_t_h_44bd7ae6(p_cohort->'experiment_config_sha256'),
            dayu_platform._rr_t_uuid_2a898bc9(p_cohort->'decision_batch_id'),
            dayu_platform._rr_t_i64positive_e9bd5965(p_cohort->'decision_batch_version'),
            dayu_platform._rr_t_h_44bd7ae6(p_cohort->'decision_batch_sha256');
    SELECT * INTO STRICT cohort FROM json_to_record(p_cohort) AS c(
        tenant_id uuid,experiment_id uuid,experiment_version bigint,experiment_config_sha256 character(64),
        decision_batch_id uuid,decision_batch_version bigint,decision_batch_sha256 character(64));
    IF cohort.tenant_id IS DISTINCT FROM p_config.tenant_id THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT b.expected_slot_count,q AS policy_row INTO STRICT parent
    FROM dayu_platform.quant_decision_batches AS b
    JOIN dayu_platform.quant_experiments AS e
         USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
    JOIN dayu_platform.quant_policy_snapshots AS q
         USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
           b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256)
        =(cohort.tenant_id,cohort.experiment_id,cohort.experiment_version,cohort.experiment_config_sha256,
          cohort.decision_batch_id,cohort.decision_batch_version,cohort.decision_batch_sha256)
      AND q.state='SEALED' AND q.row_version=1 AND isfinite(q.sealed_at);
    policy:=parent.policy_row;
    SELECT r.* INTO STRICT sealed FROM dayu_o08_policy_source.seal_receipts_v1 AS r
    WHERE (r.tenant_id,r.policy_snapshot_id,r.policy_snapshot_version,r.policy_snapshot_sha256)
        =(policy.tenant_id,policy.policy_snapshot_id,policy.policy_snapshot_version,policy.policy_snapshot_sha256)
      AND r.sealed_policy IS NOT DISTINCT FROM policy;
    policy_scope:=dayu_platform._staged_o08_policy_scope_v1(
        policy.tenant_id,policy.policy_snapshot_id,policy.policy_snapshot_version);
    SELECT * INTO STRICT verified FROM dayu_platform._read_staged_o08_policy_source_v1(
        policy.tenant_id,sealed.aggregate_artifact_id,sealed.aggregate_artifact_version,sealed.aggregate_content_sha256,policy_scope);
    SELECT a.* INTO STRICT approval FROM dayu_o08_policy_source.approvals_v1 AS a
    WHERE (a.tenant_id,a.policy_scope_sha256)=(policy.tenant_id,policy_scope);
    manifest_identity:=dayu_platform.fee_policy_projection_json_v1(policy)::json->'unit_policy_manifest';
    IF verified.policy_bytes IS DISTINCT FROM policy.policy_bytes
       OR verified.producer_receipt_sha256 IS DISTINCT FROM sealed.aggregate_receipt_sha256
       OR dayu_platform.intrinsic_pg_retained_source_v1(verified.direct_sources->1)::jsonb
          IS DISTINCT FROM manifest_identity::jsonb
       OR (approval.direct_sources->1->'source') IS DISTINCT FROM manifest_identity::jsonb THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT * INTO STRICT manifest FROM dayu_o08_policy_source._read_inline_v1(
        policy.tenant_id,manifest_identity,approval.direct_sources->1->>'inline_bytes_sha256',
        'investment.execution-unit-policy-manifest',approval.approved_at);
    manifest_receipt:=dayu_platform.check_pg_retained_original_receipt_v1(json_build_object(
        'source',manifest_identity,'media_type','application/json','content_mode','INLINE',
        'producer_receipt_bytes_hex',encode(manifest.receipt_bytes,'hex')));
    manifest_roster:=dayu_platform.sources_pg_retained_execution_unit_policy_manifest_v1(
        manifest.document,manifest_identity,manifest_receipt);
    IF dayu_platform.encode_pg_retained_json_value_v1(to_json(manifest_roster),1) IS DISTINCT FROM
       dayu_platform.encode_pg_retained_json_value_v1(manifest_receipt->'source_refs',1)
       OR dayu_platform.hash_pg_retained_candidate_business_content_v1(
           manifest_identity,manifest.document,'INLINE',NULL,manifest_roster)
          IS DISTINCT FROM manifest_identity->>'artifact_content_sha256' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT * INTO STRICT config_record FROM dayu_shadow_execution._read_sealed_shadow_fill_config_v1(
        p_config.tenant_id,p_config.config_artifact_id,p_config.config_artifact_version,p_config.config_artifact_content_sha256);
    config_document:=dayu_platform.parse_pg_retained_canonical_document_v1(config_record.config_bytes)::jsonb;
    config_window:=config_document->'window';
    config_window_id:=(config_window->>'execution_window_id')::uuid;
    knowledge:=manifest.document->'knowledge';
    IF config_record.config_sha256 IS DISTINCT FROM p_config.config_hash
       OR knowledge->'window' IS DISTINCT FROM config_window-'knowledge_cutoff'
       OR knowledge->'calendar' IS DISTINCT FROM config_document->'calendar'
       OR (knowledge->>'cutoff_at')::timestamptz IS DISTINCT FROM (config_window->>'knowledge_cutoff')::timestamptz
       OR isfinite((knowledge->>'cutoff_at')::timestamptz) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT count(*),count(*) FILTER (WHERE u.eligibility_result='ELIGIBLE' AND s.execution_window_id=config_window_id)
      INTO eligible_slot_count,aligned_slot_count
    FROM dayu_platform.quant_decision_slots AS s
    JOIN dayu_platform.quant_experiment_units AS u USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id)
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.decision_batch_id,s.decision_batch_version,s.decision_batch_sha256)
        =(cohort.tenant_id,cohort.experiment_id,cohort.experiment_version,cohort.experiment_config_sha256,
          cohort.decision_batch_id,cohort.decision_batch_version,cohort.decision_batch_sha256);
    IF eligible_slot_count IS DISTINCT FROM parent.expected_slot_count
       OR aligned_slot_count IS DISTINCT FROM eligible_slot_count THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    cohort_policy:=((p_cohort::jsonb)||jsonb_build_object(
        'policy_snapshot_id',policy.policy_snapshot_id,'policy_snapshot_version',policy.policy_snapshot_version,
        'policy_snapshot_sha256',policy.policy_snapshot_sha256::text))::json;
    FOR source IN SELECT manifest_identity UNION ALL
        SELECT dayu_platform.intrinsic_pg_retained_source_v1(ref) FROM unnest(manifest_roster) AS refs(ref)
    LOOP
        identity:=source;
        SELECT encode(sha256(a.inline_bytes),'hex') INTO STRICT inline_bytes_sha256
        FROM dayu_shadow_o16._read_d2_closure_artifact_v1(policy.tenant_id,source) AS a;
        RETURN NEXT;
    END LOOP;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_o16._read_d2_cohort_policy_sources_v1(dayu_fill_control.producer_config_v1,json)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16._read_d2_cohort_policy_sources_v1(dayu_fill_control.producer_config_v1,json) FROM PUBLIC;

CREATE FUNCTION dayu_shadow_o16._d2_mixed_cohort_closure_bytes_v1(
    p_phase_sha256 text,p_config dayu_fill_control.producer_config_v1,p_release dayu_fill_source.release_approvals_v1,
    p_cohort_policy json
) RETURNS bytea LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    cohort json;
    actual_scope json;
    config_record record;
    config_document json;
    market_identity json;
    market record;
    market_document json;
    market_receipt json;
    market_roster json[];
    tradability_identity json;
    tradability_document json;
    tradability_roster json[];
    approved_closure jsonb;
    expected_sources jsonb;
    invalid constant text:='SHADOW_FILL_SOURCE_CLOSURE_INVALID';
BEGIN
    IF json_typeof(p_cohort_policy) IS DISTINCT FROM 'object'
       OR (SELECT count(*) FROM json_each(p_cohort_policy))<>10
       OR NOT (p_cohort_policy::jsonb ?& ARRAY['policy_snapshot_id','policy_snapshot_version','policy_snapshot_sha256']) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    cohort:=(p_cohort_policy::jsonb-ARRAY['policy_snapshot_id','policy_snapshot_version','policy_snapshot_sha256'])::json;
    SELECT * INTO STRICT config_record FROM dayu_shadow_execution._read_sealed_shadow_fill_config_v1(
        p_config.tenant_id,p_config.config_artifact_id,p_config.config_artifact_version,p_config.config_artifact_content_sha256);
    config_document:=dayu_platform.parse_pg_retained_canonical_document_v1(config_record.config_bytes);
    market_identity:=dayu_platform.intrinsic_pg_retained_source_v1(config_record.source_roster->0);
    tradability_identity:=dayu_platform.intrinsic_pg_retained_source_v1(config_record.source_roster->1);
    SELECT * INTO STRICT market FROM dayu_shadow_o16._read_d2_closure_artifact_v1(p_config.tenant_id,market_identity);
    market_document:=dayu_platform.parse_pg_retained_canonical_document_v1(market.inline_bytes);
    market_receipt:=dayu_platform.check_pg_retained_original_receipt_v1(json_build_object(
        'source',market_identity,'media_type',market.media_type,'content_mode','INLINE',
        'producer_receipt_bytes_hex',encode(market.producer_receipt_bytes,'hex')));
    market_roster:=dayu_platform.sources_pg_retained_market_price_input_v1(market_document,market_identity,market_receipt);
    IF dayu_platform.encode_pg_retained_json_value_v1(to_json(market_roster),1) IS DISTINCT FROM
          dayu_platform.encode_pg_retained_json_value_v1(market_receipt->'source_refs',1)
       OR dayu_platform.hash_pg_retained_candidate_business_content_v1(
           market_identity,market_document,'INLINE',NULL,market_roster)
          IS DISTINCT FROM market_identity->>'artifact_content_sha256'
       OR (market_document->'knowledge'->'window')::jsonb IS DISTINCT FROM
          (config_document->'window')::jsonb-'knowledge_cutoff'
       OR (market_document->'knowledge'->'calendar')::jsonb IS DISTINCT FROM (config_document->'calendar')::jsonb THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    tradability_document:=dayu_platform.parse_pg_retained_canonical_document_v1(
        dayu_shadow_execution._read_shadow_fill_inline_artifact_v1(p_config.tenant_id,tradability_identity));
    PERFORM dayu_platform._rr_t_knowledgewindowv1_a9ed219d(tradability_document->'knowledge');
    PERFORM dayu_platform.check_pg_retained_whole_source_set_v1(
        tradability_document->'sources',p_config.tenant_id,tradability_document->'schema',
        ARRAY[json_build_object('kind','FIELD','name','sources')]);
    tradability_roster:=dayu_platform.firstunique_pg_retained_roster_v1(ARRAY(
        SELECT ref FROM (
            SELECT ord,dayu_platform.binding_pg_retained_source_v1(
                value->'source_record'->'raw_record'->'source','RAW_SOURCE',ord-1) AS ref
            FROM json_array_elements(tradability_document->'records') WITH ORDINALITY AS r(value,ord)
            UNION ALL SELECT json_array_length(tradability_document->'records')+1,
                dayu_platform.binding_pg_retained_source_v1(tradability_document->'knowledge'->'calendar','CALENDAR',
                    json_array_length(tradability_document->'records'))
            UNION ALL SELECT json_array_length(tradability_document->'records')+2,
                dayu_platform.binding_pg_retained_source_v1(tradability_document->'knowledge'->'timezone_material','TIMEZONE_MATERIAL',
                    json_array_length(tradability_document->'records')+1)
        ) AS derived ORDER BY ord));
    IF (tradability_document->'schema')::jsonb IS DISTINCT FROM
          '{"schema_name":"investment.shadow-tradability-input","schema_version":1}'::jsonb
       OR tradability_document->>'tenant_id' IS DISTINCT FROM p_config.tenant_id::text
       OR (tradability_document->'knowledge'->'window')::jsonb IS DISTINCT FROM
          (config_document->'window')::jsonb-'knowledge_cutoff'
       OR (tradability_document->'knowledge'->'calendar')::jsonb IS DISTINCT FROM (config_document->'calendar')::jsonb
       OR (tradability_document->'knowledge'->>'cutoff_at')::timestamptz IS DISTINCT FROM
          (config_document->'window'->>'knowledge_cutoff')::timestamptz
       OR dayu_platform.encode_pg_retained_json_value_v1(to_json(tradability_roster),1) IS DISTINCT FROM
          dayu_platform.encode_pg_retained_json_value_v1(tradability_document->'sources'->'sources',1) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    WITH policy AS MATERIALIZED (
        SELECT s.* FROM dayu_shadow_o16._read_d2_cohort_policy_sources_v1(p_config,cohort) AS s
    ), market_refs AS (
        SELECT dayu_platform.intrinsic_pg_retained_source_v1(ref) AS identity
        FROM unnest(ARRAY(SELECT value FROM json_array_elements(config_record.source_roster))
                    ||market_roster||tradability_roster) AS refs(ref)
    ), expected AS (
        SELECT r.identity::jsonb AS identity,encode(sha256(a.inline_bytes),'hex') AS raw_sha
        FROM market_refs AS r
        CROSS JOIN LATERAL dayu_shadow_o16._read_d2_closure_artifact_v1(p_config.tenant_id,r.identity) AS a
        UNION
        SELECT s.identity::jsonb,s.inline_bytes_sha256 FROM policy AS s
    )
    SELECT (SELECT s.cohort_policy FROM policy AS s LIMIT 1),
           jsonb_agg(jsonb_build_object('identity',e.identity,'inline_bytes_sha256',e.raw_sha)
               ORDER BY dayu_platform.encode_pg_retained_json_value_v1(e.identity::json,1))
      INTO actual_scope,expected_sources
    FROM expected AS e;
    approved_closure:=dayu_platform.parse_pg_retained_canonical_document_v1(
        dayu_shadow_o16._d2_mixed_closure_bytes_v1(p_phase_sha256,p_config,p_release))::jsonb;
    IF dayu_platform.encode_pg_retained_json_value_v1(actual_scope,1) IS DISTINCT FROM
          dayu_platform.encode_pg_retained_json_value_v1(p_cohort_policy,1)
       OR approved_closure->'sources' IS DISTINCT FROM expected_sources THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN dayu_platform.encode_pg_retained_json_value_v1(
        (approved_closure||jsonb_build_object('cohort_policy',actual_scope))::json,1);
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_shadow_o16._d2_mixed_cohort_closure_bytes_v1(
    text,dayu_fill_control.producer_config_v1,dayu_fill_source.release_approvals_v1,json
) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16._d2_mixed_cohort_closure_bytes_v1(
    text,dayu_fill_control.producer_config_v1,dayu_fill_source.release_approvals_v1,json
) FROM PUBLIC;

CREATE FUNCTION dayu_shadow_o16._guard_d2_mixed_closure_insert_v1() RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    config dayu_fill_control.producer_config_v1%ROWTYPE;
    approved dayu_fill_source.release_approvals_v1%ROWTYPE;
    cohort_policy json;
    native_cohort record;
    expected_bytes bytea;
    invalid constant text:='SHADOW_FILL_SOURCE_CLOSURE_INVALID';
    sell_body constant text:='c996057e437183bc98a3b1c5098d93a4e4025ce231a1882496d1ccabf8ee29d2';
BEGIN
    IF NEW.tenant_id::text IS DISTINCT FROM pg_catalog.current_setting('app.tenant_id',true)
       OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'none'
       OR pg_catalog.current_setting('transaction_isolation') IS DISTINCT FROM 'repeatable read'
       OR NOT EXISTS (
           SELECT FROM dayu_shadow_o16.d2_installations_v1 AS installed
           JOIN pg_catalog.pg_roles r ON (r.rolname,r.oid)=(installed.admin_login_name,installed.admin_login_oid)
           WHERE (installed.tenant_id,installed.phase_sha256)=(NEW.tenant_id,NEW.phase_sha256)
             AND r.rolname=SESSION_USER AND r.rolcanlogin AND r.rolsuper
       ) OR NOT EXISTS (SELECT FROM dayu_platform.organizations WHERE id=NEW.tenant_id AND status='active') THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_FILL_SOURCE_CLOSURE_DENIED';
    END IF;
    SELECT c.* INTO STRICT config FROM dayu_fill_control.producer_config_v1 AS c
    WHERE (c.tenant_id,c.producer_rule_version,c.config_version,c.config_hash)
        = (NEW.tenant_id,NEW.producer_rule_version,NEW.config_version,NEW.config_hash);
    approved:=dayu_shadow_o16._d2_mixed_release_for_config_v1(config);
    cohort_policy:=dayu_platform.parse_pg_retained_canonical_document_v1(NEW.closure_bytes)->'cohort_policy';
    IF config.producer_body_sha256::text=sell_body AND cohort_policy IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    expected_bytes:=CASE WHEN cohort_policy IS NULL
        THEN dayu_shadow_o16._d2_mixed_closure_bytes_v1(NEW.phase_sha256,config,approved)
        ELSE dayu_shadow_o16._d2_mixed_cohort_closure_bytes_v1(NEW.phase_sha256,config,approved,cohort_policy) END;
    IF cohort_policy IS NOT NULL THEN
        SELECT * INTO STRICT native_cohort FROM dayu_platform._read_o16_baseline_cohort_v1(
            NEW.tenant_id,(cohort_policy->>'experiment_id')::uuid,(cohort_policy->>'experiment_version')::bigint,
            (cohort_policy->>'experiment_config_sha256')::character(64),(cohort_policy->>'decision_batch_id')::uuid,
            (cohort_policy->>'decision_batch_version')::bigint,(cohort_policy->>'decision_batch_sha256')::character(64),false);
        IF ((native_cohort.policy).policy_snapshot_id,(native_cohort.policy).policy_snapshot_version,
            (native_cohort.policy).policy_snapshot_sha256::text)
           IS DISTINCT FROM ((cohort_policy->>'policy_snapshot_id')::uuid,(cohort_policy->>'policy_snapshot_version')::bigint,
            cohort_policy->>'policy_snapshot_sha256') THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END IF;
    IF NEW.closure_bytes IS DISTINCT FROM expected_bytes
       OR NEW.closure_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
           'DAYU_SHADOW_FILL_MIXED_CLOSURE_V1',NEW.closure_bytes)::text THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN NEW;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_o16._guard_d2_mixed_closure_insert_v1() OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16._guard_d2_mixed_closure_insert_v1() FROM PUBLIC;
CREATE TRIGGER mixed_closure_guard_insert BEFORE INSERT ON dayu_fill_source.mixed_closure_receipts_v1
FOR EACH ROW EXECUTE FUNCTION dayu_shadow_o16._guard_d2_mixed_closure_insert_v1();
CREATE TRIGGER mixed_closure_deny_change BEFORE UPDATE OR DELETE ON dayu_fill_source.mixed_closure_receipts_v1
FOR EACH ROW EXECUTE FUNCTION dayu_fill_source._deny_release_approval_mutation_v1();
CREATE TRIGGER mixed_closure_deny_truncate BEFORE TRUNCATE ON dayu_fill_source.mixed_closure_receipts_v1
FOR EACH STATEMENT EXECUTE FUNCTION dayu_fill_source._deny_release_approval_mutation_v1();
ALTER TABLE dayu_fill_source.mixed_closure_receipts_v1 ENABLE ALWAYS TRIGGER mixed_closure_guard_insert;
ALTER TABLE dayu_fill_source.mixed_closure_receipts_v1 ENABLE ALWAYS TRIGGER mixed_closure_deny_change;
ALTER TABLE dayu_fill_source.mixed_closure_receipts_v1 ENABLE ALWAYS TRIGGER mixed_closure_deny_truncate;

CREATE FUNCTION dayu_shadow_o16._guard_d2_fill_config_v1() RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    phase_sha text;
    approved dayu_fill_source.release_approvals_v1%ROWTYPE;
    receipt dayu_fill_source.mixed_closure_receipts_v1%ROWTYPE;
    cohort_policy json;
    expected_bytes bytea;
    mutable_fields constant text[]:=ARRAY['created_at','is_current','row_version','retired_at'];
    mixed_body constant text:='38b2ca0f6c650cc95cd425258f4e4b026cd8ec467966a660c43ba371d133728d';
    sell_body constant text:='c996057e437183bc98a3b1c5098d93a4e4025ce231a1882496d1ccabf8ee29d2';
BEGIN
    SELECT phase_sha256 INTO phase_sha FROM dayu_shadow_o16.d2_installations_v1 WHERE tenant_id=NEW.tenant_id;
    IF NOT FOUND THEN
        IF NEW.producer_body_sha256::text IN (mixed_body,sell_body) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_FILL_D2_MIXED_CONFIG_INVALID';
        END IF;
        RETURN NEW;
    END IF;
    PERFORM dayu_shadow_execution._assert_shadow_fill_publisher_v1(NEW.tenant_id,SESSION_USER,(SESSION_USER::regrole)::oid);
    IF TG_OP='INSERT' AND NEW.producer_body_sha256::text='7d8aaf6f7a747e8fc7c9487c4a7dfe03bf0ee7db0b2f90bafa37b9bc399ce517'
       AND EXISTS (
           SELECT FROM dayu_fill_control.producer_config_v1 AS c
           JOIN dayu_fill_source.release_approvals_v1 AS r USING (tenant_id,producer_rule_version,config_version,config_hash)
           WHERE (c.tenant_id,c.producer_rule_version,c.config_version)=(NEW.tenant_id,NEW.producer_rule_version,NEW.config_version)
             AND (to_jsonb(c)-mutable_fields)=(to_jsonb(NEW)-mutable_fields)
             AND r.issuer_profile_sha256::text='474582eca928ed78ba882bf0fdc947686d62616e0740aad7a8d6a5e9e1e55b2f'
             AND (r.publisher_login,r.publisher_login_oid)=(SESSION_USER,(SESSION_USER::regrole)::oid)
       ) THEN
        -- The original ON CONFLICT and subsequent full row equality still run.
        RETURN NEW;
    END IF;
    approved:=dayu_shadow_o16._d2_mixed_release_for_config_v1(NEW);
    IF TG_OP='UPDATE' THEN
        SELECT r.* INTO receipt FROM dayu_fill_source.mixed_closure_receipts_v1 AS r
        WHERE (r.tenant_id,r.producer_rule_version,r.config_version,r.config_hash,r.phase_sha256)
            = (NEW.tenant_id,NEW.producer_rule_version,NEW.config_version,NEW.config_hash,phase_sha);
        IF NOT FOUND THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_FILL_SOURCE_CLOSURE_INVALID';
        END IF;
        cohort_policy:=dayu_platform.parse_pg_retained_canonical_document_v1(receipt.closure_bytes)->'cohort_policy';
        IF NEW.producer_body_sha256::text=sell_body AND cohort_policy IS NULL THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_FILL_SOURCE_CLOSURE_INVALID';
        END IF;
        expected_bytes:=CASE WHEN cohort_policy IS NULL
            THEN dayu_shadow_o16._d2_mixed_closure_bytes_v1(phase_sha,NEW,approved)
            ELSE dayu_shadow_o16._d2_mixed_cohort_closure_bytes_v1(phase_sha,NEW,approved,cohort_policy) END;
        IF receipt.closure_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
               'DAYU_SHADOW_FILL_MIXED_CLOSURE_V1',receipt.closure_bytes)::text
           OR receipt.closure_bytes IS DISTINCT FROM expected_bytes THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_FILL_SOURCE_CLOSURE_INVALID';
        END IF;
    END IF;
    RETURN NEW;
END;
$body$;

ALTER FUNCTION dayu_shadow_o16._guard_d2_fill_config_v1() OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16._guard_d2_fill_config_v1() FROM PUBLIC;
-- Run after the original guard_producer_config_v1 in PostgreSQL name order.
CREATE TRIGGER guard_producer_config_v1_d2_insert BEFORE INSERT ON dayu_fill_control.producer_config_v1
FOR EACH ROW EXECUTE FUNCTION dayu_shadow_o16._guard_d2_fill_config_v1();
CREATE TRIGGER guard_producer_config_v1_d2_activate BEFORE UPDATE OF is_current ON dayu_fill_control.producer_config_v1
FOR EACH ROW WHEN (NOT OLD.is_current AND NEW.is_current) EXECUTE FUNCTION dayu_shadow_o16._guard_d2_fill_config_v1();
ALTER TABLE dayu_fill_control.producer_config_v1 ENABLE ALWAYS TRIGGER guard_producer_config_v1_d2_insert;
ALTER TABLE dayu_fill_control.producer_config_v1 ENABLE ALWAYS TRIGGER guard_producer_config_v1_d2_activate;

-- This AFTER guard reads the immutable row written by bind_fill_request_config_v1.
CREATE FUNCTION dayu_shadow_o16._guard_d2_request_cohort_policy_v1() RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    phase_sha text;
    config dayu_fill_control.producer_config_v1%ROWTYPE;
    receipt dayu_fill_source.mixed_closure_receipts_v1%ROWTYPE;
    actual_scope jsonb;
    retained_scope jsonb;
    invalid constant text:='SHADOW_FILL_D2_POLICY_SCOPE_INVALID';
    mixed_body constant text:='38b2ca0f6c650cc95cd425258f4e4b026cd8ec467966a660c43ba371d133728d';
    sell_body constant text:='c996057e437183bc98a3b1c5098d93a4e4025ce231a1882496d1ccabf8ee29d2';
BEGIN
    SELECT installed.phase_sha256 INTO phase_sha FROM dayu_shadow_o16.d2_installations_v1 AS installed
    WHERE installed.tenant_id=NEW.tenant_id;
    IF NOT FOUND THEN
        RETURN NEW;
    END IF;
    SELECT c.* INTO STRICT config
    FROM dayu_fill_control.request_config_binding_v1 AS b
    JOIN dayu_fill_control.producer_config_v1 AS c USING (tenant_id,producer_rule_version,config_version,config_hash)
    WHERE (b.tenant_id,b.request_id,b.request_record_sha256,b.binding_kind)
        =(NEW.tenant_id,NEW.request_id,NEW.request_record_sha256,'CONFIG');
    IF config.producer_body_sha256::text NOT IN (mixed_body,sell_body) THEN
        RETURN NEW;
    END IF;
    IF config.producer_body_sha256::text=sell_body THEN
        PERFORM dayu_shadow_o16._d2_mixed_release_for_config_v1(config);
    END IF;
    SELECT r.* INTO STRICT receipt FROM dayu_fill_source.mixed_closure_receipts_v1 AS r
    WHERE (r.tenant_id,r.producer_rule_version,r.config_version,r.config_hash,r.phase_sha256)
        =(config.tenant_id,config.producer_rule_version,config.config_version,config.config_hash,phase_sha);
    IF receipt.closure_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
        'DAYU_SHADOW_FILL_MIXED_CLOSURE_V1',receipt.closure_bytes)::text THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    retained_scope:=dayu_platform.parse_pg_retained_canonical_document_v1(receipt.closure_bytes)::jsonb->'cohort_policy';
    SELECT jsonb_build_object('tenant_id',p.tenant_id,'experiment_id',p.experiment_id,
               'experiment_version',p.experiment_version,'experiment_config_sha256',p.experiment_config_sha256::text,
               'decision_batch_id',p.decision_batch_id,'decision_batch_version',p.decision_batch_version,
               'decision_batch_sha256',p.decision_batch_sha256::text,'policy_snapshot_id',e.policy_snapshot_id,
               'policy_snapshot_version',e.policy_snapshot_version,'policy_snapshot_sha256',e.policy_snapshot_sha256::text)
      INTO STRICT actual_scope
    FROM dayu_platform.trade_proposals AS p
    JOIN dayu_platform.baseline_allocation_batches AS b USING (tenant_id,experiment_id,experiment_version,
        experiment_config_sha256,decision_batch_id,decision_batch_version,decision_batch_sha256,arm_id,arm_code,
        portfolio_id,portfolio_version,portfolio_sha256,baseline_allocation_batch_id,baseline_version,baseline_sha256)
    JOIN dayu_platform.quant_experiments AS e
        USING (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
    JOIN dayu_platform.quant_policy_snapshots AS s
      ON (s.tenant_id,s.policy_snapshot_id,s.policy_snapshot_version,s.policy_snapshot_sha256)
        =(e.tenant_id,e.policy_snapshot_id,e.policy_snapshot_version,e.policy_snapshot_sha256)
    WHERE (p.tenant_id,p.proposal_id,p.proposal_version,p.proposal_sha256)
        =(NEW.tenant_id,NEW.proposal_id,NEW.proposal_version,NEW.proposal_sha256)
      AND p.arm_code IN ('Q0','A1','A2')
      AND (p.state,p.row_version,b.state,b.row_version,s.state,s.row_version)=('SEALED',1,'SEALED',1,'SEALED',1)
      AND (b.policy_snapshot_id,b.policy_snapshot_version,b.policy_snapshot_sha256)
          =(e.policy_snapshot_id,e.policy_snapshot_version,e.policy_snapshot_sha256);
    IF retained_scope IS DISTINCT FROM actual_scope THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN NEW;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_shadow_o16._guard_d2_request_cohort_policy_v1() OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16._guard_d2_request_cohort_policy_v1() FROM PUBLIC;
CREATE TRIGGER d2_guard_request_cohort_policy_v1 AFTER INSERT ON dayu_shadow_execution.shadow_execution_requests
FOR EACH ROW EXECUTE FUNCTION dayu_shadow_o16._guard_d2_request_cohort_policy_v1();
ALTER TABLE dayu_shadow_execution.shadow_execution_requests ENABLE ALWAYS TRIGGER d2_guard_request_cohort_policy_v1;
