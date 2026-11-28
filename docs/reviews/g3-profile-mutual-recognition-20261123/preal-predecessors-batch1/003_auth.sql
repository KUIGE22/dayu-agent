-- 记录摘要只覆盖真实受保护字段，不是调用者可带回的授权能力。
CREATE FUNCTION dayu_shadow_execution._request_hash_v1(p dayu_shadow_execution.shadow_execution_requests)
 RETURNS character(64) LANGUAGE plpgsql SECURITY DEFINER VOLATILE CALLED ON NULL INPUT
 SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform SET TimeZone='UTC' SET row_security=on AS $fn$
DECLARE b bytea;
BEGIN
 IF p.tenant_id IS NULL OR p.request_id IS NULL THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_REQUEST_PERSISTED_INVALID';END IF;
 b:=dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_object(
'tenant_id',p.tenant_id,
'request_id',p.request_id,
'job_run_id',p.job_run_id,
'definition_id',p.definition_id,
'actor_id',p.actor_id,
'token_id',p.token_id,
'permission_key',p.permission_key,
'proposal_id',p.proposal_id,
'proposal_version',p.proposal_version,
'proposal_sha256',p.proposal_sha256,
'source_refs_sha256',p.source_refs_sha256,
'job_payload_sha256',p.job_payload_sha256,
'job_request_fingerprint',p.job_request_fingerprint,
'idempotency_key',p.idempotency_key,
'available_at',dayu_platform.knowledge_timestamp_json_v1(p.available_at)::json,
'deadline_at',dayu_platform.knowledge_timestamp_json_v1(p.deadline_at)::json,
'auth_checked_at',dayu_platform.knowledge_timestamp_json_v1(p.auth_checked_at)::json,
'enqueue_user_role_id',p.enqueue_user_role_id,
'enqueue_role_id',p.enqueue_role_id,
'enqueue_role_permission_id',p.enqueue_role_permission_id,
'enqueue_permission_id',p.enqueue_permission_id,
'created_at',dayu_platform.knowledge_timestamp_json_v1(p.created_at)::json),1);
 RETURN pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to('DAYU_SHADOW_EXECUTION_REQUEST_V1','UTF8')||pg_catalog.decode('00','hex')||b),'hex')::character(64);
END;
$fn$;
-- 与现平台相同的受信DB app/IAM维护者边界；不对抗持IAM DML的独立敌手。
CREATE FUNCTION dayu_shadow_execution._authorize_enqueue_bearer_v1(p_tenant uuid,p_raw_bearer bytea)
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
 AND perm.permission_key='investment.shadow.simulation.execute'
 ORDER BY ur.id,rp.id,perm.id LIMIT 1;
 IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';END IF;
 RETURN NEXT;
END;
$fn$;

CREATE FUNCTION dayu_shadow_execution._authorize_request_actor_v1(p_tenant uuid,p_request uuid)
 RETURNS TABLE(tenant_id uuid,actor_id uuid,token_id uuid,checked_at timestamptz,user_role_id uuid,role_id uuid,role_permission_id uuid,permission_id uuid,token_expires_at timestamptz) LANGUAGE plpgsql VOLATILE CALLED ON NULL INPUT SECURITY DEFINER
 SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform SET row_security=on SET TimeZone='UTC' AS $fn$
BEGIN
 PERFORM dayu_shadow_execution._assert_application_v1(p_tenant);
 WITH stamp AS MATERIALIZED (SELECT pg_catalog.clock_timestamp() now_at)
 SELECT t.tenant_id,t.user_id,t.id,stamp.now_at,ur.id,r.id,rp.id,perm.id,t.expires_at
 INTO tenant_id,actor_id,token_id,checked_at,user_role_id,role_id,role_permission_id,permission_id,token_expires_at
 FROM dayu_shadow_execution.shadow_execution_requests q
 JOIN dayu_platform.api_tokens t ON t.tenant_id=q.tenant_id AND t.id=q.token_id AND t.user_id=q.actor_id

 CROSS JOIN stamp
 JOIN dayu_platform.users u ON u.tenant_id=t.tenant_id AND u.id=t.user_id
 JOIN dayu_platform.organizations o ON o.id=t.tenant_id
 JOIN dayu_platform.user_roles ur ON ur.tenant_id=t.tenant_id AND ur.user_id=u.id
 JOIN dayu_platform.roles r ON r.tenant_id=t.tenant_id AND r.id=ur.role_id
 JOIN dayu_platform.role_permissions rp ON rp.tenant_id=t.tenant_id AND rp.role_id=r.id
 JOIN dayu_platform.permissions perm ON perm.tenant_id=t.tenant_id AND perm.id=rp.permission_id
 WHERE q.tenant_id=p_tenant AND q.request_id=p_request
 AND q.permission_key='investment.shadow.simulation.execute'
 AND q.request_record_sha256=dayu_shadow_execution._request_hash_v1(q)

 AND t.status='active' AND u.status='active' AND o.status='active'
 AND t.expires_at IS NOT NULL AND t.expires_at>stamp.now_at
 AND perm.permission_key='investment.shadow.simulation.execute'
 ORDER BY ur.id,rp.id,perm.id LIMIT 1;
 IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';END IF;
 RETURN NEXT;
END;
$fn$;
