CREATE FUNCTION dayu_shadow_execution._authorize_prepare_bearer_v1(p_tenant uuid,p_raw_bearer bytea)
 RETURNS TABLE(tenant_id uuid,actor_id uuid,token_id uuid,checked_at timestamptz,user_role_id uuid,role_id uuid,role_permission_id uuid,permission_id uuid,token_expires_at timestamptz) LANGUAGE plpgsql VOLATILE CALLED ON NULL INPUT SECURITY DEFINER
 SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform SET row_security=on SET TimeZone='UTC' AS $fn$
DECLARE h character(64);
BEGIN
 PERFORM dayu_shadow_execution._assert_application_v1(p_tenant);
 h:=dayu_shadow_execution._bearer_hash_v1(p_raw_bearer);
 WITH stamp AS MATERIALIZED (SELECT pg_catalog.clock_timestamp() now_at)
 SELECT t.tenant_id,t.user_id,t.id,stamp.now_at,ur.id,r.id,rp.id,perm.id,t.expires_at
 INTO tenant_id,actor_id,token_id,checked_at,user_role_id,role_id,role_permission_id,permission_id,token_expires_at
 FROM dayu_platform.api_tokens t

 CROSS JOIN stamp
 JOIN dayu_platform.users u ON u.tenant_id=t.tenant_id AND u.id=t.user_id
 JOIN dayu_platform.organizations o ON o.id=t.tenant_id
 JOIN dayu_platform.user_roles ur ON ur.tenant_id=t.tenant_id AND ur.user_id=u.id
 JOIN dayu_platform.roles r ON r.tenant_id=t.tenant_id AND r.id=ur.role_id
 JOIN dayu_platform.role_permissions rp ON rp.tenant_id=t.tenant_id AND rp.role_id=r.id
 JOIN dayu_platform.permissions perm ON perm.tenant_id=t.tenant_id AND perm.id=rp.permission_id
 WHERE t.tenant_id=p_tenant AND t.token_hash=h

 AND t.status='active' AND u.status='active' AND o.status='active'
 AND t.expires_at IS NOT NULL AND t.expires_at>stamp.now_at
 AND perm.permission_key='investment.shadow.proposal.prepare'
 ORDER BY ur.id,rp.id,perm.id LIMIT 1;
 IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';END IF;
 RETURN NEXT;
END;
$fn$;

ALTER FUNCTION dayu_shadow_execution._authorize_prepare_bearer_v1(uuid,bytea) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._authorize_prepare_bearer_v1(uuid,bytea) FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
