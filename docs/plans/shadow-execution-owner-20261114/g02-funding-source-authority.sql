-- 隔离模拟资金的独立批准。原 G02 字节和原 ledger writer 留在各自的入口。
CREATE ROLE dayu_g02_funding_reviewer NOLOGIN NOINHERIT NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE SCHEMA dayu_g02_funding;
REVOKE ALL ON SCHEMA dayu_g02_funding FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT USAGE ON SCHEMA dayu_g02_funding TO dayu_platform_function_owner,dayu_g02_funding_reviewer;

CREATE TABLE dayu_g02_funding.approvals_v1 (
    tenant_id uuid NOT NULL,
    experiment_id uuid NOT NULL,
    experiment_version bigint NOT NULL,
    experiment_config_sha256 char(64) NOT NULL,
    policy_snapshot_id uuid NOT NULL,
    policy_snapshot_version bigint NOT NULL,
    policy_snapshot_sha256 char(64) NOT NULL,
    artifact_id uuid NOT NULL,
    artifact_version bigint NOT NULL,
    artifact_content_sha256 char(64) NOT NULL,
    source_identity jsonb NOT NULL,
    raw_sha256 char(64) NOT NULL,
    producer_identity jsonb NOT NULL,
    producer_authentication jsonb NOT NULL,
    review_id uuid NOT NULL UNIQUE,
    reviewer name NOT NULL,
    approved_at timestamptz NOT NULL,
    approval_sha256 char(64) NOT NULL,
    PRIMARY KEY (tenant_id,experiment_id,experiment_version),
    UNIQUE (tenant_id,artifact_id,artifact_version),
    FOREIGN KEY (tenant_id,experiment_id,experiment_version,experiment_config_sha256)
        REFERENCES dayu_platform.quant_experiments (tenant_id,experiment_id,experiment_version,experiment_config_sha256),
    FOREIGN KEY (tenant_id,artifact_id,artifact_version)
        REFERENCES dayu_platform.quant_artifacts (tenant_id,artifact_id,artifact_version)
);
ALTER TABLE dayu_g02_funding.approvals_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_g02_funding.approvals_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY funding_approval_owner_v1 ON dayu_g02_funding.approvals_v1 TO dayu_platform_function_owner
    USING (tenant_id::text=current_setting('app.tenant_id',true));
REVOKE ALL ON dayu_g02_funding.approvals_v1 FROM PUBLIC,dayu_platform_app,dayu_platform_audit,
    dayu_platform_system_executor,dayu_g02_funding_reviewer,dayu_platform_function_owner;
GRANT SELECT,INSERT ON dayu_g02_funding.approvals_v1 TO dayu_platform_function_owner;
CREATE TRIGGER funding_approval_immutable_v1 BEFORE UPDATE OR DELETE ON dayu_g02_funding.approvals_v1
FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER funding_approval_no_truncate_v1 BEFORE TRUNCATE ON dayu_g02_funding.approvals_v1
FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_g02_funding.approvals_v1 ENABLE ALWAYS TRIGGER funding_approval_immutable_v1;
ALTER TABLE dayu_g02_funding.approvals_v1 ENABLE ALWAYS TRIGGER funding_approval_no_truncate_v1;

CREATE FUNCTION dayu_g02_funding._approval_sha256_v1(p_approval dayu_g02_funding.approvals_v1) RETURNS char(64)
LANGUAGE sql STABLE STRICT SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET TimeZone='UTC'
AS $body$
    SELECT dayu_platform._economic_hash_v1_internal('DAYU_STAGED_G02_FUNDING_APPROVAL_V1',
        dayu_platform.encode_pg_retained_json_value_v1((to_jsonb(p_approval)-'approval_sha256')::json,1));
$body$;

CREATE FUNCTION dayu_g02_funding._read_candidate_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character,
    p_funding uuid,p_funding_version bigint,p_funding_sha character,p_before timestamptz
) RETURNS TABLE (experiment dayu_platform.quant_experiments,identity json,raw_bytes bytea,document json,receipt json)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    source record;
    scope_sha character(64);
    invalid constant text:='G02_FUNDING_SOURCE_INVALID';
BEGIN
    IF p_tenant IS NULL OR p_tenant::text IS DISTINCT FROM current_setting('app.tenant_id',true) OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='G02_FUNDING_AUTHORIZATION_DENIED';
    END IF;
    SELECT e.* INTO STRICT experiment FROM dayu_platform.quant_experiments e
    JOIN dayu_platform.quant_policy_snapshots p USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha)
      AND e.state IN ('ADMITTED','RUNNING','FROZEN','EVALUATED')
      AND p.state='SEALED' AND p.sealed_at<=p_before;
    scope_sha:=dayu_platform._economic_hash_v1_internal('DAYU_STAGED_O16_FUNDING_SCOPE_V1',
        dayu_platform.encode_pg_retained_json_value_v1(json_build_array(p_tenant),1));
    SELECT * INTO STRICT source FROM dayu_platform._read_o16_opening_artifact_v1(
        p_tenant,p_funding,p_funding_version,p_funding_sha,'investment.shadow-funding-snapshot',scope_sha,p_before);
    identity:=source.identity;
    raw_bytes:=source.raw_bytes;
    document:=source.document;
    receipt:=source.receipt;
    PERFORM dayu_platform._rr_g02_check_funding_items_v1(document);
    IF document->'header'->>'tenant_id' IS DISTINCT FROM p_tenant::text
       OR (document->'sources'->'sources')::jsonb IS DISTINCT FROM '[]'::jsonb
       OR (receipt->'source_refs')::jsonb IS DISTINCT FROM '[]'::jsonb
       OR dayu_platform.hash_pg_retained_candidate_business_content_v1(identity,document,'INLINE',NULL,ARRAY[]::json[])
            IS DISTINCT FROM p_funding_sha::text THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform.check_pg_retained_whole_source_set_v1(document->'sources',p_tenant,
        document->'header'->'schema',ARRAY[json_build_object('kind','FIELD','name','sources')]);
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_g02_funding.approve_funding_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character,
    p_policy_sha character,p_funding uuid,p_funding_version bigint,p_funding_sha character,
    p_raw_sha character,p_receipt_sha character,p_review uuid
) RETURNS char(64)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    existing dayu_g02_funding.approvals_v1;
    expected dayu_g02_funding.approvals_v1;
    source record;
    stamp timestamptz;
    invalid constant text:='G02_FUNDING_APPROVAL_INVALID';
BEGIN
    IF p_tenant IS NULL OR p_tenant::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR current_setting('role',true) IS DISTINCT FROM 'none' OR pg_my_temp_schema()<>0
       OR NOT EXISTS (
           SELECT 1 FROM pg_roles r JOIN pg_auth_members m ON m.member=r.oid
           WHERE r.rolname=session_user AND r.rolcanlogin AND r.rolinherit
             AND NOT (r.rolsuper OR r.rolbypassrls OR r.rolreplication OR r.rolcreaterole OR r.rolcreatedb)
             AND m.roleid='dayu_g02_funding_reviewer'::regrole
             AND m.inherit_option AND NOT (m.set_option OR m.admin_option)
             AND NOT EXISTS (SELECT 1 FROM pg_auth_members x WHERE x.member=r.oid AND x.roleid<>m.roleid)
       ) THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='G02_FUNDING_AUTHORIZATION_DENIED'; END IF;
    IF (p_review<>'00000000-0000-0000-0000-000000000000'::uuid AND p_raw_sha::text COLLATE "C"~'^[0-9a-f]{64}$') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('DAYU_G02_FUNDING_APPROVAL_V1:'||p_tenant::text||':'||p_experiment::text,0));
    stamp:=clock_timestamp();
    SELECT * INTO STRICT source FROM dayu_g02_funding._read_candidate_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_funding,p_funding_version,p_funding_sha,stamp);
    IF ((source.experiment).policy_snapshot_sha256,encode(sha256(source.raw_bytes),'hex'),
        source.identity->>'producer_receipt_sha256') IS DISTINCT FROM (p_policy_sha,p_raw_sha::text,p_receipt_sha::text) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT a.* INTO existing FROM dayu_g02_funding.approvals_v1 a
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version)=(p_tenant,p_experiment,p_experiment_version);
    expected:=ROW(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,(source.experiment).policy_snapshot_id,
        (source.experiment).policy_snapshot_version,p_policy_sha,p_funding,p_funding_version,p_funding_sha,
        source.identity::jsonb,p_raw_sha,(source.receipt->'producer')::jsonb,(source.receipt->'authentication')::jsonb,
        p_review,session_user,coalesce(existing.approved_at,stamp),NULL)::dayu_g02_funding.approvals_v1;
    expected.approval_sha256:=dayu_g02_funding._approval_sha256_v1(expected);
    IF existing.approval_sha256 IS NOT NULL THEN
        IF existing IS DISTINCT FROM expected THEN
            RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='G02_FUNDING_APPROVAL_CONFLICT';
        END IF;
    ELSE
        INSERT INTO dayu_g02_funding.approvals_v1 SELECT (expected).* ON CONFLICT DO NOTHING RETURNING * INTO existing;
        IF NOT FOUND OR existing IS DISTINCT FROM expected THEN
            RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='G02_FUNDING_APPROVAL_CONFLICT';
        END IF;
    END IF;
    RETURN existing.approval_sha256;
END;
$body$;

-- 调用方从原生 Q15 传递组合键。读回精确 Q10/Q09 和原资金源，供原开仓读取器消费。
CREATE FUNCTION dayu_platform._read_authorized_g02_funding_v1(
    p_tenant uuid,p_portfolio uuid,p_portfolio_version bigint,p_portfolio_sha character
) RETURNS TABLE (identity json,raw_bytes bytea,document json,receipt json,approval_sha256 character)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' AS $body$
DECLARE
    portfolio dayu_platform.shadow_portfolios;
    approval dayu_g02_funding.approvals_v1;
    source record;
    invalid constant text:='G02_FUNDING_APPROVAL_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR p_tenant IS NULL
       OR p_tenant::text IS DISTINCT FROM current_setting('app.tenant_id',true) OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='G02_FUNDING_AUTHORIZATION_DENIED';
    END IF;
    SELECT p.* INTO STRICT portfolio FROM dayu_platform.shadow_portfolios p
    WHERE (p.tenant_id,p.portfolio_id,p.portfolio_version,p.portfolio_sha256)
        =(p_tenant,p_portfolio,p_portfolio_version,p_portfolio_sha);
    SELECT a.* INTO STRICT approval FROM dayu_g02_funding.approvals_v1 a
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,
           a.artifact_id,a.artifact_version,a.artifact_content_sha256)
        =(p_tenant,portfolio.experiment_id,portfolio.experiment_version,portfolio.experiment_config_sha256,
          portfolio.funding_artifact_id,portfolio.funding_artifact_version,portfolio.funding_artifact_content_sha256);
    SELECT * INTO STRICT source FROM dayu_g02_funding._read_candidate_v1(
        p_tenant,portfolio.experiment_id,portfolio.experiment_version,portfolio.experiment_config_sha256,
        portfolio.funding_artifact_id,portfolio.funding_artifact_version,portfolio.funding_artifact_content_sha256,
        approval.approved_at);
    IF (approval.policy_snapshot_id,approval.policy_snapshot_version,approval.policy_snapshot_sha256)
       IS DISTINCT FROM ((source.experiment).policy_snapshot_id,(source.experiment).policy_snapshot_version,(source.experiment).policy_snapshot_sha256)
       OR (approval.source_identity,approval.raw_sha256,approval.producer_identity,approval.producer_authentication)
          IS DISTINCT FROM (source.identity::jsonb,encode(sha256(source.raw_bytes),'hex')::char(64),
              (source.receipt->'producer')::jsonb,(source.receipt->'authentication')::jsonb)
       OR approval.approved_at>statement_timestamp()
       OR approval.approval_sha256 IS DISTINCT FROM dayu_g02_funding._approval_sha256_v1(approval) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    identity:=source.identity;
    raw_bytes:=source.raw_bytes;
    document:=source.document;
    receipt:=source.receipt;
    approval_sha256:=approval.approval_sha256;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_g02_funding._approval_sha256_v1(dayu_g02_funding.approvals_v1) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_g02_funding._read_candidate_v1(uuid,uuid,bigint,character,uuid,bigint,character,timestamptz)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_g02_funding.approve_funding_v1(uuid,uuid,bigint,character,character,uuid,bigint,character,character,character,uuid)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_authorized_g02_funding_v1(uuid,uuid,bigint,character)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_g02_funding._approval_sha256_v1(dayu_g02_funding.approvals_v1),
    dayu_g02_funding._read_candidate_v1(uuid,uuid,bigint,character,uuid,bigint,character,timestamptz),
    dayu_g02_funding.approve_funding_v1(uuid,uuid,bigint,character,character,uuid,bigint,character,character,character,uuid),
    dayu_platform._read_authorized_g02_funding_v1(uuid,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_g02_funding_reviewer;
GRANT EXECUTE ON FUNCTION
    dayu_g02_funding.approve_funding_v1(uuid,uuid,bigint,character,character,uuid,bigint,character,character,character,uuid)
TO dayu_g02_funding_reviewer;
