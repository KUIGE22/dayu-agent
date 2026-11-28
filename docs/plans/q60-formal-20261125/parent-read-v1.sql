-- Q60 parent read v1. New objects only; no existing table/function grants or role memberships.
CREATE SCHEMA dayu_q60_parent_read_v1 AUTHORIZATION dayu_platform_function_owner;
REVOKE ALL ON SCHEMA dayu_q60_parent_read_v1 FROM PUBLIC;
GRANT USAGE ON SCHEMA dayu_q60_parent_read_v1 TO dayu_platform_app;

CREATE FUNCTION dayu_q60_parent_read_v1.read_execution_lease_v1(
    p_tenant uuid,p_job uuid,p_attempt uuid,p_fence bigint,p_raw_lease_token text
) RETURNS TABLE(job_run_id uuid,attempt_id uuid,fence bigint,lease_expires_at timestamptz,deadline_at timestamptz)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog SET row_security=on SET TimeZone='UTC'
AS $lease_reader$
DECLARE j record; a record; l record; observed_at timestamptz; token_hash text;
BEGIN
    PERFORM dayu_q60_parent_read_v1._assert_reader_contract_v1();
    IF p_tenant IS NULL OR p_tenant='00000000-0000-0000-0000-000000000000'::uuid
       OR NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid IS DISTINCT FROM p_tenant
       OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'dayu_platform_app'
       OR NOT pg_catalog.pg_has_role(SESSION_USER,'dayu_platform_app','MEMBER')
       OR NOT EXISTS(SELECT FROM pg_catalog.pg_roles r WHERE r.rolname=SESSION_USER
                     AND r.rolcanlogin AND NOT(r.rolsuper OR r.rolbypassrls))
       OR pg_catalog.current_setting('transaction_isolation') IS DISTINCT FROM 'read committed' THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='Q60_PARENT_READ_SESSION_DENIED';
    END IF;
    IF p_job IS NULL OR p_attempt IS NULL OR p_fence IS NULL OR p_fence<1
       OR p_raw_lease_token IS NULL OR p_raw_lease_token COLLATE pg_catalog."C" !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_CLAIM_LOST';
    END IF;
    token_hash:=pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p_raw_lease_token,'UTF8')),'hex');
    SELECT x.id,x.definition_id,x.state,x.current_attempt_number,x.cancel_requested_at,x.deadline_at
    INTO j FROM dayu_platform.job_runs x WHERE x.tenant_id=p_tenant AND x.id=p_job FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_CLAIM_LOST'; END IF;
    SELECT x.id,x.attempt_number,x.state,x.lease_expires_at INTO a
    FROM dayu_platform.job_attempts x WHERE x.tenant_id=p_tenant AND x.job_run_id=p_job AND x.id=p_attempt
      AND x.fence=p_fence AND x.lease_token_sha256=token_hash FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_CLAIM_LOST'; END IF;
    SELECT x.released_at INTO l FROM dayu_platform.job_leases x
    WHERE x.tenant_id=p_tenant AND x.job_run_id=p_job AND x.attempt_id=p_attempt
      AND x.fence=p_fence AND x.token_sha256=token_hash FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_CLAIM_LOST'; END IF;
    PERFORM d.id FROM dayu_platform.job_definitions d
    WHERE d.tenant_id=p_tenant AND d.id=j.definition_id AND d.status='active'
      AND (d.job_type,d.payload_schema_name,d.payload_schema_version,d.max_attempts,d.retry_base_seconds,
           d.retry_max_seconds,d.lease_duration_seconds)=
          ('investment.shadow.simulation.execute.v1','shadow_execution_request.v1',1,3,1,5,30);
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_CLAIM_LOST'; END IF;
    observed_at:=pg_catalog.clock_timestamp();
    IF (j.state='leased' AND j.cancel_requested_at IS NULL AND a.attempt_number=j.current_attempt_number
        AND a.state='leased' AND l.released_at IS NULL AND pg_catalog.isfinite(a.lease_expires_at)
        AND pg_catalog.isfinite(j.deadline_at) AND observed_at<a.lease_expires_at
        AND observed_at<j.deadline_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_CLAIM_LOST';
    END IF;
    job_run_id:=p_job; attempt_id:=p_attempt; fence:=p_fence;
    lease_expires_at:=a.lease_expires_at; deadline_at:=j.deadline_at;
    RETURN NEXT;
EXCEPTION WHEN invalid_text_representation THEN
    RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='Q60_PARENT_READ_SESSION_DENIED';
END;
$lease_reader$;
ALTER FUNCTION dayu_q60_parent_read_v1.read_execution_lease_v1(uuid,uuid,uuid,bigint,text) OWNER TO dayu_platform_app;
REVOKE ALL ON FUNCTION dayu_q60_parent_read_v1.read_execution_lease_v1(uuid,uuid,uuid,bigint,text)
FROM PUBLIC,dayu_platform_audit,dayu_platform_system_executor,dayu_platform_function_owner;
GRANT EXECUTE ON FUNCTION dayu_q60_parent_read_v1.read_execution_lease_v1(uuid,uuid,uuid,bigint,text)
TO dayu_platform_function_owner;

CREATE FUNCTION dayu_q60_parent_read_v1.read_t1_definition_v1(p_tenant uuid,p_definition uuid)
RETURNS TABLE(definition_id uuid)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog SET row_security=on SET TimeZone='UTC'
AS $definition_reader$
BEGIN
    PERFORM dayu_q60_parent_read_v1._assert_reader_contract_v1();
    IF p_tenant IS NULL OR p_tenant='00000000-0000-0000-0000-000000000000'::uuid
       OR NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid IS DISTINCT FROM p_tenant
       OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'dayu_platform_app'
       OR NOT pg_catalog.pg_has_role(SESSION_USER,'dayu_platform_app','MEMBER')
       OR NOT EXISTS(SELECT FROM pg_catalog.pg_roles r WHERE r.rolname=SESSION_USER
                     AND r.rolcanlogin AND NOT(r.rolsuper OR r.rolbypassrls))
       OR pg_catalog.current_setting('transaction_isolation') IS DISTINCT FROM 'read committed' THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='Q60_PARENT_READ_SESSION_DENIED';
    END IF;
    SELECT d.id INTO definition_id FROM dayu_platform.job_definitions d
    WHERE (d.tenant_id,d.id,d.job_type,d.payload_schema_name,d.payload_schema_version,d.max_attempts,
           d.retry_base_seconds,d.retry_max_seconds,d.lease_duration_seconds,d.status)=
          (p_tenant,p_definition,'SHADOW_T1_SETTLEMENT','investment.shadow-settlement-continuation',1,1,30,30,900,'active');
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_T1_OBLIGATION_SOURCE_INVALID';
    END IF;
    RETURN NEXT;
EXCEPTION WHEN invalid_text_representation THEN
    RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='Q60_PARENT_READ_SESSION_DENIED';
END;
$definition_reader$;
ALTER FUNCTION dayu_q60_parent_read_v1.read_t1_definition_v1(uuid,uuid) OWNER TO dayu_platform_app;
REVOKE ALL ON FUNCTION dayu_q60_parent_read_v1.read_t1_definition_v1(uuid,uuid)
FROM PUBLIC,dayu_platform_audit,dayu_platform_system_executor,dayu_platform_function_owner;
GRANT EXECUTE ON FUNCTION dayu_q60_parent_read_v1.read_t1_definition_v1(uuid,uuid) TO dayu_platform_function_owner;

CREATE FUNCTION dayu_q60_parent_read_v1._assert_reader_contract_v1() RETURNS void
LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog SET row_security=on SET TimeZone='UTC'
AS $contract$
DECLARE expected record; ns oid; owner_oid oid; app_oid oid;
BEGIN
    SELECT oid INTO STRICT owner_oid FROM pg_catalog.pg_roles r
      WHERE r.rolname='dayu_platform_function_owner'
        AND NOT(r.rolcanlogin OR r.rolsuper OR r.rolinherit OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls);
    SELECT oid INTO STRICT app_oid FROM pg_catalog.pg_roles r
      WHERE r.rolname='dayu_platform_app' AND NOT(r.rolcanlogin OR r.rolsuper OR r.rolbypassrls OR r.rolcreatedb OR r.rolcreaterole);
    SELECT n.oid INTO STRICT ns FROM pg_catalog.pg_namespace n
      WHERE n.nspname='dayu_q60_parent_read_v1' AND n.nspowner=owner_oid
        AND NOT pg_catalog.has_schema_privilege(app_oid,n.oid,'CREATE')
        AND (SELECT count(*) FROM pg_catalog.aclexplode(n.nspacl))=3
        AND NOT EXISTS(SELECT FROM pg_catalog.aclexplode(n.nspacl) a
          WHERE a.grantor<>owner_oid OR a.is_grantable
            OR NOT((a.grantee=owner_oid AND a.privilege_type IN('CREATE','USAGE'))
                   OR (a.grantee=app_oid AND a.privilege_type='USAGE')));
    FOR expected IN SELECT * FROM (VALUES
      ('read_execution_lease_v1(uuid,uuid,uuid,bigint,text)',
       'efa4e9f91125a4ab9edefdfbdec8b06b832f693bad6a823356f2d7b906ae4f95',
       'TABLE(job_run_id uuid, attempt_id uuid, fence bigint, lease_expires_at timestamp with time zone, deadline_at timestamp with time zone)'),
      ('read_t1_definition_v1(uuid,uuid)',
       'b6211eb686b0dab68311e18cafe4dd238b93fb13af7ac3299e5b31536542fa3c','TABLE(definition_id uuid)')
    ) v(signature,body_sha,result) LOOP
      IF NOT EXISTS(
        SELECT FROM pg_catalog.pg_proc f JOIN pg_catalog.pg_language l ON l.oid=f.prolang
        WHERE f.oid=pg_catalog.to_regprocedure('dayu_q60_parent_read_v1.'||expected.signature)
          AND f.pronamespace=ns AND f.proowner=app_oid AND l.lanname='plpgsql' AND f.prokind='f'
          AND f.prosecdef AND f.proretset AND NOT(f.proisstrict OR f.proleakproof)
          AND f.provolatile='v' AND f.proparallel='u' AND f.procost=100 AND f.prorows=1000
          AND f.pronargdefaults=0 AND f.proargdefaults IS NULL AND f.provariadic=0 AND f.prosupport=0
          AND f.probin IS NULL AND f.prosqlbody IS NULL AND f.protrftypes IS NULL
          AND f.proconfig=ARRAY['search_path=pg_catalog','row_security=on','TimeZone=UTC']
          AND pg_catalog.pg_get_function_result(f.oid)=expected.result
          AND pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(f.prosrc,'UTF8')),'hex')=expected.body_sha
          AND (SELECT count(*) FROM pg_catalog.aclexplode(f.proacl))=2
          AND NOT EXISTS(SELECT FROM pg_catalog.aclexplode(f.proacl) a WHERE a.grantor<>app_oid
            OR a.grantee NOT IN(app_oid,owner_oid) OR a.privilege_type<>'EXECUTE' OR a.is_grantable)
      ) THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='Q60_PARENT_READ_CONTRACT_DRIFT'; END IF;
    END LOOP;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='Q60_PARENT_READ_CONTRACT_DRIFT';
END;
$contract$;
ALTER FUNCTION dayu_q60_parent_read_v1._assert_reader_contract_v1() OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_q60_parent_read_v1._assert_reader_contract_v1()
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_q60_parent_read_v1._assert_reader_contract_v1() TO dayu_platform_app;
SELECT dayu_q60_parent_read_v1._assert_reader_contract_v1();
