-- 受保护的混合发行保留两个历史 BUY 配置；新的发行绑定实际 SELL 实现及原组合 BUY 实现。
CREATE FUNCTION dayu_shadow_execution._verify_sell_admission_deployment_v1()
RETURNS text LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $verify$
DECLARE
    buy_profile text;
    routine_catalog jsonb;
    relation_catalog jsonb;
    guard_catalog jsonb;
    invalid constant text:='SHADOW_SELL_ADMISSION_DEPLOYMENT_INVALID';
BEGIN
    buy_profile:=dayu_shadow_execution._verify_buy_combined_deployment_v1();
    SELECT jsonb_agg(jsonb_build_array(n.nspname,p.proname,
               pg_get_function_identity_arguments(p.oid),pg_get_functiondef(p.oid),
               pg_get_userbyid(p.proowner),p.proacl::text)
               ORDER BY n.nspname COLLATE "C",p.proname COLLATE "C",pg_get_function_identity_arguments(p.oid) COLLATE "C")
    INTO routine_catalog
    FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
    WHERE p.prokind='f' AND (
        (n.nspname='dayu_shadow_execution' AND p.proname IN (
            '_read_single_sell_population_v1','_resolve_shadow_sell_admission_market_v1',
            '_read_single_sell_admission_source_v1','_read_sell_checkpoint_treatment_v1',
            '_materialize_sell_proposal_checkpoint_v1','_sell_admission_job_result_v1','_execute_locked_sell_admission_v1',
            '_sell_admission_operation_key_v1','_read_sell_admission_commit_v1','_commit_locked_sell_admission_v1',
            '_plan_locked_sell_admission_resources_v1','_plan_sell_admission_members_v1','_plan_sell_order_v1',
            '_build_sell_admission_child_manifest_v1','_seal_sell_admission_reservation_v1',
            '_sell_admission_reservation_delta_v1','_assert_stored_sell_admission_effect_v1',
            '_plan_sell_admission_reservation_rows_v1','_seal_sell_admission_member_row_v1',
            '_plan_sell_admission_ledger_v1','_immutable_request_v1'))
        OR (n.nspname='dayu_platform' AND p.proname IN (
            'guard_q016_storage_v1','guard_q017_storage_v1','guard_q048_storage_v1'))
    );
    IF jsonb_array_length(routine_catalog) IS DISTINCT FROM 24 THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    SELECT jsonb_agg(jsonb_build_array(c.relname,pg_get_userbyid(c.relowner),c.relacl::text,
               c.relrowsecurity,c.relforcerowsecurity,
               (SELECT jsonb_agg(jsonb_build_array(a.attname,format_type(a.atttypid,a.atttypmod),a.attnotnull,a.attacl::text)
                    ORDER BY a.attnum) FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attnum>0),
               (SELECT jsonb_agg(jsonb_build_array(k.convalidated,pg_get_constraintdef(k.oid))
                    ORDER BY k.conname COLLATE "C") FROM pg_constraint k WHERE k.conrelid=c.oid),
               (SELECT jsonb_agg(jsonb_build_array(p.polname,p.polcmd,p.polpermissive,
                    ARRAY(SELECT pg_get_userbyid(role_id) FROM unnest(p.polroles) role_id ORDER BY role_id),
                    pg_get_expr(p.polqual,p.polrelid),pg_get_expr(p.polwithcheck,p.polrelid))
                    ORDER BY p.polname COLLATE "C") FROM pg_policy p WHERE p.polrelid=c.oid),
               (SELECT jsonb_agg(jsonb_build_array(t.tgenabled,pg_get_triggerdef(t.oid))
                    ORDER BY t.tgname COLLATE "C") FROM pg_trigger t WHERE t.tgrelid=c.oid AND NOT t.tgisinternal))
               ORDER BY c.relname COLLATE "C")
    INTO relation_catalog
    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='dayu_shadow_execution' AND c.relkind='r' AND c.relrowsecurity AND c.relforcerowsecurity
      AND c.relname IN ('sell_admission_replay_v1','sell_admission_job_receipts_v1');
    SELECT jsonb_agg(jsonb_build_array(e.relation,t.tgenabled,t.definition) ORDER BY e.relation COLLATE "C")
    INTO guard_catalog
    FROM (VALUES
        ('dayu_platform.shadow_cash_accounts','dayu_platform.guard_q016_storage_v1()'),
        ('dayu_platform.shadow_position_lots','dayu_platform.guard_q017_storage_v1()'),
        ('dayu_platform.unit_arm_continuation_checkpoints','dayu_platform.guard_q048_storage_v1()')
    ) e(relation,routine)
    CROSS JOIN LATERAL (
        SELECT min(x.tgenabled::text) AS tgenabled,min(pg_get_triggerdef(x.oid)) AS definition
        FROM pg_trigger x JOIN pg_proc p ON p.oid=x.tgfoid
        WHERE (x.tgrelid,x.tgfoid)=(to_regclass(e.relation),to_regprocedure(e.routine))
          AND NOT x.tgisinternal AND x.tgenabled='A' AND x.tgqual IS NULL
          AND x.tgattr=''::int2vector AND x.tgnargs=0 AND x.tgtype=27
          AND p.proowner='dayu_platform_function_owner'::regrole AND p.prosecdef
        HAVING count(*)=1
    ) t;
    IF jsonb_array_length(relation_catalog) IS DISTINCT FROM 2
       OR jsonb_array_length(guard_catalog) IS DISTINCT FROM 3 THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    RETURN encode(sha256(convert_to(jsonb_build_array('DAYU_SHADOW_SELL_ADMISSION_DEPLOYMENT_V1',buy_profile,
        routine_catalog,relation_catalog,guard_catalog)::text,'UTF8')),'hex');
END;
$verify$;

CREATE FUNCTION dayu_shadow_execution._dispatch_deployed_shadow_producer_v1(
    p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint
) RETURNS dayu_shadow_execution.shadow_commit_result_v1
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $route$
DECLARE
    config dayu_fill_control.producer_config_v1;
    delta numeric;
    invalid constant text:='SHADOW_SELL_ADMISSION_DEPLOYMENT_INVALID';
BEGIN
    config:=dayu_fill_control._resolve_fill_request_config_v1(p_tenant,p_request);
    IF config.producer_rule_version=1 AND config.producer_body_sha256::text IN (
        '11929544f27bf6f21cabe06c7926109f28b272c507ca3a091d130a4388474290',
        '7d8aaf6f7a747e8fc7c9487c4a7dfe03bf0ee7db0b2f90bafa37b9bc399ce517') THEN
        RETURN dayu_shadow_execution._dispatch_deployed_buy_producer_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    END IF;
    IF config.producer_rule_version IS DISTINCT FROM 1 OR config.producer_body_sha256::text
       IS DISTINCT FROM dayu_shadow_execution._verify_sell_admission_deployment_v1() THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    SELECT l.proposed_target_quantity-l.current_quantity INTO STRICT delta
    FROM dayu_shadow_execution.shadow_execution_requests q
    JOIN dayu_platform.trade_proposals p USING (tenant_id,proposal_id,proposal_version,proposal_sha256)
    JOIN dayu_platform.trade_proposal_lines l USING (tenant_id,proposal_id,proposal_version,proposal_sha256)
    WHERE (q.tenant_id,q.request_id)=(p_tenant,p_request) AND p.state='SEALED' AND p.expected_line_count=1
      AND l.line_ordinal=0 AND l.line_disposition='ACTIONABLE';
    IF delta<0 THEN
        RETURN dayu_shadow_execution._execute_locked_sell_admission_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    END IF;
    RETURN dayu_shadow_execution._execute_locked_buy_admission_fill_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$route$;

ALTER FUNCTION dayu_shadow_execution._verify_sell_admission_deployment_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._dispatch_deployed_shadow_producer_v1(uuid,uuid,uuid,uuid,bigint)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._verify_sell_admission_deployment_v1(),
    dayu_shadow_execution._dispatch_deployed_shadow_producer_v1(uuid,uuid,uuid,uuid,bigint)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;

-- 只替换已验收的原入口分发调用。六参鉴权、返回验证、OID、ACL 和配置按旧身份保留。
DO $install$
DECLARE
    original pg_proc%ROWTYPE;
    installed pg_proc%ROWTYPE;
    old_call constant text:=
        E' c:=dayu_shadow_execution._dispatch_deployed_buy_producer_v1(p_tenant,p_request,p_job,p_attempt,p_fence);\n';
    new_call constant text:=$entry$ IF EXISTS (
  SELECT 1 FROM (VALUES
    ('dayu_shadow_execution._dispatch_deployed_shadow_producer_v1(uuid,uuid,uuid,uuid,bigint)','7b6769d4a2b81facedea3bfcbec44ddd18f27a1bdd626616e9685ccffec1751a',false),
    ('dayu_shadow_execution._verify_sell_admission_deployment_v1()','93e2902178961a93e3b363d8b9c43de8027b28c2492718624c04342eab4309bd',true)
  ) s(signature,digest,stable) LEFT JOIN pg_catalog.pg_proc f ON f.oid=pg_catalog.to_regprocedure(s.signature)
  WHERE f.oid IS NULL OR f.prokind<>'f' OR f.proretset OR f.proisstrict OR f.prosecdef OR f.proparallel<>'u'
    OR f.provolatile::text IS DISTINCT FROM CASE WHEN s.stable THEN 's' ELSE 'v' END
    OR f.proowner<>'dayu_platform_function_owner'::pg_catalog.regrole
    OR f.proconfig IS DISTINCT FROM ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']
    OR EXISTS (SELECT 1 FROM pg_catalog.aclexplode(COALESCE(f.proacl,pg_catalog.acldefault('f',f.proowner))) a
               WHERE a.grantee<>f.proowner)
    OR pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(f.prosrc,'UTF8')),'hex') IS DISTINCT FROM s.digest
 ) THEN
  RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_SELL_ADMISSION_DEPLOYMENT_INVALID';
 END IF;
 c:=dayu_shadow_execution._dispatch_deployed_shadow_producer_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
$entry$;
    invalid constant text:='SHADOW_SELL_ADMISSION_DEPLOYMENT_INSTALL_CONFLICT';
BEGIN
    IF current_user<>session_user OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=session_user AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
    END IF;
    PERFORM dayu_shadow_execution._verify_sell_admission_deployment_v1();
    SELECT p.* INTO STRICT original FROM pg_proc p
    WHERE p.oid='dayu_shadow_execution.execute_request_v1(uuid,uuid,uuid,uuid,bigint,text)'::regprocedure;
    IF encode(sha256(convert_to(original.prosrc,'UTF8')),'hex')
       IS DISTINCT FROM 'b785878e88110904506ef3129233739ca19aa405a9a28e736999e0bb9860d62b'
       OR original.proowner<>'dayu_platform_function_owner'::regrole OR NOT original.prosecdef
       OR original.proconfig IS DISTINCT FROM ARRAY[
          'search_path=pg_catalog, dayu_shadow_execution, dayu_platform','row_security=on','TimeZone=UTC']
       OR NOT has_function_privilege('dayu_platform_app',original.oid,'EXECUTE')
       OR EXISTS (SELECT 1 FROM aclexplode(COALESCE(original.proacl,acldefault('f',original.proowner))) a
                  WHERE a.grantee NOT IN (original.proowner,'dayu_platform_app'::regrole)
                     OR (a.grantee<>original.proowner AND a.is_grantable))
       OR strpos(original.prosrc,old_call)=0 THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    EXECUTE replace(pg_get_functiondef(original.oid),old_call,new_call);
    EXECUTE 'SELECT p.* FROM pg_catalog.pg_proc p WHERE p.oid=$1' INTO STRICT installed USING original.oid;
    IF installed.prosrc IS DISTINCT FROM replace(original.prosrc,old_call,new_call)
       OR (to_jsonb(installed)-'prosrc') IS DISTINCT FROM (to_jsonb(original)-'prosrc') THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
END;
$install$;
