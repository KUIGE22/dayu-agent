-- Original R21 readers run under the existing function owner in the review transaction.
CREATE ROLE dayu_r21_approval_executor NOLOGIN NOINHERIT NOSUPERUSER NOCREATEROLE NOCREATEDB NOREPLICATION NOBYPASSRLS;
CREATE ROLE dayu_o16_cohort_executor NOLOGIN NOINHERIT NOSUPERUSER NOCREATEROLE NOCREATEDB NOREPLICATION NOBYPASSRLS;
CREATE ROLE dayu_r21_approval_writer NOLOGIN NOINHERIT NOSUPERUSER NOCREATEROLE NOCREATEDB NOREPLICATION NOBYPASSRLS;

CREATE SCHEMA dayu_shadow_o16 AUTHORIZATION postgres;
REVOKE ALL ON SCHEMA dayu_shadow_o16 FROM PUBLIC;
GRANT USAGE ON SCHEMA dayu_shadow_o16 TO dayu_platform_function_owner,dayu_r21_approval_executor,
    dayu_o16_cohort_executor,dayu_r21_approval_writer;
GRANT USAGE ON SCHEMA dayu_platform TO dayu_r21_approval_writer;
-- These are the exact parent columns the two original R21 readers join or compare.
GRANT SELECT (tenant_id,data_snapshot_id,data_snapshot_version,data_snapshot_sha256,artifact_id,artifact_version,
              artifact_content_sha256,as_of_at,cutoff_at,calendar_snapshot_sha256,timezone_name,state)
ON dayu_platform.quant_data_snapshots TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,input_snapshot_id,input_snapshot_version,input_snapshot_sha256,data_snapshot_id,
              data_snapshot_version,data_snapshot_sha256,market_event_snapshot_id,market_event_snapshot_version,
              market_event_snapshot_sha256,state)
ON dayu_platform.quant_input_snapshots TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,market_event_snapshot_id,market_event_snapshot_version,market_event_snapshot_sha256,
              as_of_at,cutoff_at,calendar_snapshot_sha256,state)
ON dayu_platform.quant_market_event_snapshots TO dayu_platform_function_owner;

CREATE TABLE dayu_shadow_o16.principal_bindings_v1 (
    access_kind text NOT NULL CHECK (access_kind IN ('R21_REVIEW','O16_RUN')),
    login_oid oid NOT NULL,
    login_name name NOT NULL,
    tenant_id uuid NOT NULL REFERENCES dayu_platform.organizations(id) ON UPDATE RESTRICT ON DELETE RESTRICT,
    PRIMARY KEY (access_kind,login_oid),
    UNIQUE (login_oid)
);
ALTER TABLE dayu_shadow_o16.principal_bindings_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_shadow_o16.principal_bindings_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY o16_binding_session_read_v1 ON dayu_shadow_o16.principal_bindings_v1
FOR SELECT TO dayu_platform_function_owner
USING (login_name=session_user AND login_oid=(SELECT oid FROM pg_catalog.pg_roles WHERE rolname=session_user));
REVOKE ALL ON TABLE dayu_shadow_o16.principal_bindings_v1 FROM PUBLIC;
GRANT SELECT (access_kind,login_oid,login_name,tenant_id) ON dayu_shadow_o16.principal_bindings_v1
TO dayu_platform_function_owner;

CREATE POLICY r21_mark_owner_insert_v1 ON dayu_platform.staged_r21_mark_approvals_v1
FOR INSERT TO dayu_r21_approval_writer
WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));
CREATE POLICY r21_reference_owner_insert_v1 ON dayu_platform.staged_r21_reference_approvals_v1
FOR INSERT TO dayu_r21_approval_writer
WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));
GRANT INSERT (tenant_id,valuation_snapshot_id,valuation_snapshot_version,valuation_snapshot_sha256,
              values_sha256,market_bytes_sha256,source_roster_sha256,approved_at)
ON dayu_platform.staged_r21_mark_approvals_v1 TO dayu_r21_approval_writer;
GRANT INSERT (tenant_id,data_snapshot_id,data_snapshot_version,data_snapshot_sha256,
              manifest_sha256,market_bytes_sha256,source_roster_sha256,approved_at)
ON dayu_platform.staged_r21_reference_approvals_v1 TO dayu_r21_approval_writer;

CREATE FUNCTION dayu_shadow_o16._authorize_v1(p_tenant uuid,p_access text) RETURNS void
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    permitted oid;
BEGIN
    permitted:=CASE p_access WHEN 'R21_REVIEW' THEN 'dayu_r21_approval_executor'::regrole
                             WHEN 'O16_RUN' THEN 'dayu_o16_cohort_executor'::regrole END;
    IF current_user<>'dayu_platform_function_owner' OR p_tenant IS NULL OR permitted IS NULL
       OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR pg_my_temp_schema()<>0
       OR NOT EXISTS (
           SELECT FROM pg_catalog.pg_roles r
           JOIN pg_catalog.pg_auth_members m ON m.member=r.oid AND m.roleid=permitted
           JOIN dayu_shadow_o16.principal_bindings_v1 b ON b.login_oid=r.oid AND b.login_name=r.rolname
           WHERE r.rolname=session_user AND r.rolcanlogin AND r.rolinherit
             AND NOT (r.rolsuper OR r.rolbypassrls OR r.rolreplication OR r.rolcreaterole OR r.rolcreatedb)
             AND (b.access_kind,b.tenant_id)=(p_access,p_tenant)
             AND m.inherit_option AND NOT (m.set_option OR m.admin_option)
             AND NOT EXISTS (SELECT FROM pg_catalog.pg_auth_members x WHERE x.member=r.oid AND x.roleid<>permitted)
       ) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    PERFORM set_config('app.tenant_id',p_tenant::text,true);
END;
$body$;
ALTER FUNCTION dayu_shadow_o16._authorize_v1(uuid,text) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16._authorize_v1(uuid,text) FROM PUBLIC;

CREATE FUNCTION dayu_shadow_o16._require_active_tenant_v1(p_tenant uuid) RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
BEGIN
    IF NOT EXISTS (SELECT FROM dayu_platform.organizations AS o WHERE (o.id,o.status)=(p_tenant,'active')) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
END;
$body$;
ALTER FUNCTION dayu_shadow_o16._require_active_tenant_v1(uuid) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16._require_active_tenant_v1(uuid) FROM PUBLIC;

CREATE FUNCTION dayu_shadow_o16._insert_r21_approval_v1(
    p_mark boolean,p_tenant uuid,p_parent uuid,p_version bigint,p_parent_sha character,
    p_content_sha character,p_market_sha character,p_roster_sha character
) RETURNS timestamptz
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    changed bigint;
    approved timestamptz:=clock_timestamp();
BEGIN
    IF p_mark THEN
        INSERT INTO dayu_platform.staged_r21_mark_approvals_v1
        (tenant_id,valuation_snapshot_id,valuation_snapshot_version,valuation_snapshot_sha256,
         values_sha256,market_bytes_sha256,source_roster_sha256,approved_at)
        VALUES (p_tenant,p_parent,p_version,p_parent_sha,p_content_sha,p_market_sha,p_roster_sha,approved);
    ELSE
        INSERT INTO dayu_platform.staged_r21_reference_approvals_v1
        (tenant_id,data_snapshot_id,data_snapshot_version,data_snapshot_sha256,
         manifest_sha256,market_bytes_sha256,source_roster_sha256,approved_at)
        VALUES (p_tenant,p_parent,p_version,p_parent_sha,p_content_sha,p_market_sha,p_roster_sha,approved);
    END IF;
    GET DIAGNOSTICS changed=ROW_COUNT;
    IF changed<>1 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='R21_APPROVAL_WRITE_INVALID';
    END IF;
    RETURN approved;
END;
$body$;
ALTER FUNCTION dayu_shadow_o16._insert_r21_approval_v1(boolean,uuid,uuid,bigint,character,character,character,character)
OWNER TO dayu_r21_approval_writer;
REVOKE ALL ON FUNCTION dayu_shadow_o16._insert_r21_approval_v1(boolean,uuid,uuid,bigint,character,character,character,character)
FROM PUBLIC;
GRANT EXECUTE ON FUNCTION dayu_shadow_o16._insert_r21_approval_v1(boolean,uuid,uuid,bigint,character,character,character,character)
TO dayu_platform_function_owner;

CREATE FUNCTION dayu_shadow_o16._approve_r21_v1(
    p_mark boolean,p_tenant uuid,p_unit uuid,p_unit_version bigint,p_unit_sha character,p_slot uuid,
    p_content_sha character,p_market_sha character,p_roster_sha character
) RETURNS TABLE (
    tenant_id uuid,parent_id uuid,parent_version bigint,parent_sha256 character,content_sha256 character,
    market_bytes_sha256 character,source_roster_sha256 character,approved_at timestamptz
)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    source record;
    stored record;
    identity json;
    verified_security uuid;
    invalid constant text:=CASE WHEN p_mark THEN 'O16_R21_VALUATION_SOURCE_INVALID'
                               ELSE 'O16_R21_REFERENCE_SOURCE_INVALID' END;
BEGIN
    PERFORM dayu_shadow_o16._authorize_v1(p_tenant,'R21_REVIEW');
    IF current_setting('transaction_isolation')<>'repeatable read'
       OR current_setting('transaction_read_only')<>'off' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='R21_APPROVAL_REQUIRES_REPEATABLE_READ_WRITE';
    END IF;
    PERFORM dayu_shadow_o16._require_active_tenant_v1(p_tenant);
    IF p_unit IS NULL OR (p_unit_version>0) IS NOT TRUE OR
       (p_unit_sha COLLATE "C" ~ '^[0-9a-f]{64}$' AND p_content_sha COLLATE "C" ~ '^[0-9a-f]{64}$'
        AND p_market_sha COLLATE "C" ~ '^[0-9a-f]{64}$' AND p_roster_sha COLLATE "C" ~ '^[0-9a-f]{64}$') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    IF p_mark THEN
        SELECT v.valuation_snapshot_id AS id,v.valuation_snapshot_version AS version,
               v.valuation_snapshot_sha256 AS digest,v.values_bytes AS raw,v.sealed_at,u.security_id
        INTO STRICT source
        FROM dayu_platform.quant_experiment_units u
        JOIN dayu_platform.quant_valuation_snapshots v USING
            (tenant_id,valuation_snapshot_id,valuation_snapshot_version,valuation_snapshot_sha256,
             input_snapshot_id,input_snapshot_version,input_snapshot_sha256,
             market_event_snapshot_id,market_event_snapshot_version,market_event_snapshot_sha256)
        WHERE (u.tenant_id,u.unit_id,u.unit_version,u.unit_sha256)=(p_tenant,p_unit,p_unit_version,p_unit_sha)
          AND (v.state,v.row_version,v.valuation_method)=('SEALED',1,'REVIEWED_R21_MARK_V1');
        SELECT a.valuation_snapshot_sha256 AS parent_sha,a.values_sha256 AS content_sha,
               a.market_bytes_sha256 AS market_sha,a.source_roster_sha256 AS roster_sha,a.approved_at AS stamp
        INTO stored FROM dayu_platform.staged_r21_mark_approvals_v1 a
        WHERE (a.tenant_id,a.valuation_snapshot_id,a.valuation_snapshot_version)=(p_tenant,source.id,source.version);
    ELSE
        SELECT d.data_snapshot_id AS id,d.data_snapshot_version AS version,d.data_snapshot_sha256 AS digest,
               d.manifest_bytes AS raw,d.sealed_at,u.security_id
        INTO STRICT source
        FROM dayu_platform.quant_experiment_units u
        JOIN dayu_platform.quant_input_snapshots i USING
            (tenant_id,input_snapshot_id,input_snapshot_version,input_snapshot_sha256,
             market_event_snapshot_id,market_event_snapshot_version,market_event_snapshot_sha256)
        JOIN dayu_platform.quant_data_snapshots d USING
            (tenant_id,data_snapshot_id,data_snapshot_version,data_snapshot_sha256)
        WHERE (u.tenant_id,u.unit_id,u.unit_version,u.unit_sha256)=(p_tenant,p_unit,p_unit_version,p_unit_sha)
          AND i.state='SEALED' AND d.state='SEALED' AND d.sealed_at<=i.sealed_at;
        SELECT a.data_snapshot_sha256 AS parent_sha,a.manifest_sha256 AS content_sha,
               a.market_bytes_sha256 AS market_sha,a.source_roster_sha256 AS roster_sha,a.approved_at AS stamp
        INTO stored FROM dayu_platform.staged_r21_reference_approvals_v1 a
        WHERE (a.tenant_id,a.data_snapshot_id,a.data_snapshot_version)=(p_tenant,source.id,source.version);
    END IF;
    IF (octet_length(source.raw) BETWEEN 1 AND 65536) IS NOT TRUE
       OR encode(sha256(source.raw),'hex') IS DISTINCT FROM p_content_sha::text THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    identity:=dayu_platform.parse_pg_retained_canonical_document_v1(source.raw)->'market_artifact';
    PERFORM reviewed.document FROM dayu_platform._read_o16_reviewed_market_document_v1(
        p_tenant,identity,p_market_sha,p_roster_sha,source.sealed_at) AS reviewed;

    IF stored.stamp IS NULL THEN
        approved_at:=dayu_shadow_o16._insert_r21_approval_v1(
            p_mark,p_tenant,source.id,source.version,source.digest,p_content_sha,p_market_sha,p_roster_sha);
    ELSE
        IF (stored.parent_sha,stored.content_sha,stored.market_sha,stored.roster_sha)
           IS DISTINCT FROM (source.digest,p_content_sha,p_market_sha,p_roster_sha) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        approved_at:=stored.stamp;
    END IF;

    IF p_mark THEN
        SELECT r.security_id INTO STRICT verified_security
        FROM dayu_platform._read_o16_r21_valuation_marks_v1(p_tenant,p_unit,p_unit_version,p_unit_sha) r;
    ELSE
        SELECT r.security_id INTO STRICT verified_security
        FROM dayu_platform._read_o16_r21_prior_close_v1(p_tenant,p_unit,p_unit_version,p_unit_sha,p_slot) r;
    END IF;
    IF verified_security IS DISTINCT FROM source.security_id THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    tenant_id:=p_tenant;
    parent_id:=source.id;
    parent_version:=source.version;
    parent_sha256:=source.digest;
    content_sha256:=p_content_sha;
    market_bytes_sha256:=p_market_sha;
    source_roster_sha256:=p_roster_sha;
    RETURN NEXT;
EXCEPTION
    WHEN no_data_found OR too_many_rows OR data_exception THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    WHEN check_violation THEN
        IF SQLERRM<>'O16_R21_MARKET_ARTIFACT_INVALID' THEN RAISE; END IF;
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_shadow_o16._approve_r21_v1(boolean,uuid,uuid,bigint,character,uuid,character,character,character)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16._approve_r21_v1(boolean,uuid,uuid,bigint,character,uuid,character,character,character)
FROM PUBLIC;

CREATE FUNCTION dayu_shadow_o16.approve_r21_mark_v1(
    p_tenant uuid,p_unit uuid,p_unit_version bigint,p_unit_sha character,
    p_content_sha character,p_market_sha character,p_roster_sha character
) RETURNS TABLE (
    tenant_id uuid,parent_id uuid,parent_version bigint,parent_sha256 character,content_sha256 character,
    market_bytes_sha256 character,source_roster_sha256 character,approved_at timestamptz
)
LANGUAGE sql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
    SELECT * FROM dayu_shadow_o16._approve_r21_v1(
        true,p_tenant,p_unit,p_unit_version,p_unit_sha,NULL,p_content_sha,p_market_sha,p_roster_sha);
$body$;
ALTER FUNCTION dayu_shadow_o16.approve_r21_mark_v1(uuid,uuid,bigint,character,character,character,character)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16.approve_r21_mark_v1(uuid,uuid,bigint,character,character,character,character)
FROM PUBLIC;
GRANT EXECUTE ON FUNCTION dayu_shadow_o16.approve_r21_mark_v1(uuid,uuid,bigint,character,character,character,character)
TO dayu_r21_approval_executor;

CREATE FUNCTION dayu_shadow_o16.approve_r21_prior_close_v1(
    p_tenant uuid,p_unit uuid,p_unit_version bigint,p_unit_sha character,p_slot uuid,
    p_content_sha character,p_market_sha character,p_roster_sha character
) RETURNS TABLE (
    tenant_id uuid,parent_id uuid,parent_version bigint,parent_sha256 character,content_sha256 character,
    market_bytes_sha256 character,source_roster_sha256 character,approved_at timestamptz
)
LANGUAGE sql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
    SELECT * FROM dayu_shadow_o16._approve_r21_v1(
        false,p_tenant,p_unit,p_unit_version,p_unit_sha,p_slot,p_content_sha,p_market_sha,p_roster_sha);
$body$;
ALTER FUNCTION dayu_shadow_o16.approve_r21_prior_close_v1(uuid,uuid,bigint,character,uuid,character,character,character)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_o16.approve_r21_prior_close_v1(uuid,uuid,bigint,character,uuid,character,character,character)
FROM PUBLIC;
GRANT EXECUTE ON FUNCTION dayu_shadow_o16.approve_r21_prior_close_v1(uuid,uuid,bigint,character,uuid,character,character,character)
TO dayu_r21_approval_executor;
