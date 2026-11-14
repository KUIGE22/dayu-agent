-- M3 internal authority boundary. There is no admitted human session issuer
-- in this checkout. The existing bearer acknowledgement stays a distinct path.
CREATE FUNCTION dayu_shadow_execution._require_human_brief_session_v1(
    p_tenant uuid,p_operation uuid,p_brief uuid,p_brief_version bigint,p_brief_sha text
) RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
BEGIN
    IF p_tenant IS NULL OR p_tenant::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF p_operation IS NULL OR p_brief IS NULL OR p_brief_version IS NULL OR p_brief_version<1
       OR p_brief_sha IS NULL OR p_brief_sha COLLATE "C" !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION USING ERRCODE='22023',MESSAGE='HUMAN_SESSION_ACTION_LOCATOR_INVALID';
    END IF;
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='HUMAN_SESSION_AUTHORITY_UNAVAILABLE';
END;
$body$;
ALTER FUNCTION dayu_shadow_execution._require_human_brief_session_v1(uuid,uuid,uuid,bigint,text)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._require_human_brief_session_v1(uuid,uuid,uuid,bigint,text)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
