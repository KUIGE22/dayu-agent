-- 该发行只接受已核准的新目录指纹。旧配置仍由原分发函数解释。
CREATE FUNCTION dayu_shadow_execution._verify_sell_t0_deployment_v1()
RETURNS text LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    legacy_profile text;
    routines jsonb;
    relations jsonb;
    composites jsonb;
    fee_foreign_keys jsonb;
    invalid constant text:='SHADOW_SELL_T0_DEPLOYMENT_INVALID';
BEGIN
    PERFORM dayu_shadow_execution._assert_sell_fill_t0_native_v1();
    PERFORM dayu_shadow_execution._assert_sell_fill_positive_native_v1();
    PERFORM dayu_shadow_execution._assert_sell_fill_t0_surplus_native_v1();
    legacy_profile:=dayu_shadow_execution._verify_sell_admission_deployment_v1();
    SELECT jsonb_agg(jsonb_build_array(p.proname,pg_get_function_identity_arguments(p.oid),
               pg_get_functiondef(p.oid),pg_get_userbyid(p.proowner),p.proacl::text)
               ORDER BY p.proname COLLATE "C",pg_get_function_identity_arguments(p.oid) COLLATE "C")
    INTO routines
    FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
    WHERE p.prokind='f' AND ((n.nspname='dayu_shadow_execution' AND p.proname IN (
        '_sell_t0_legacy_routines_v1','_sell_t0_legacy_routine_v1',
        '_verify_buy_producer_deployment_v1','_verify_buy_combined_deployment_v1','_verify_sell_admission_deployment_v1',
        '_dispatch_deployed_shadow_producer_v1','_dispatch_deployed_sell_t0_v1','_verify_sell_t0_deployment_v1',
        '_execute_locked_sell_admission_fill_t0_v1','execute_request_v1',
        '_select_shadow_sell_fill_sources_snapshot_v1','_capture_locked_sell_fill_source_v1',
        '_sell_fill_order_event_v1','_plan_sell_fill_native_leaves_v1','_bind_sell_fill_native_leaves_v1',
        '_plan_first_full_sell_fill_ledger_v1','_plan_locked_initial_sell_fill_v1',
        '_project_sell_fill_candidate_v1','_plan_sell_fill_candidate_v1','_seal_sell_fill_effect_v1',
        '_sell_fill_fee_population_sha_v1','_sell_fill_fee_ledger_children_v1','_sell_fill_fee_manifest_header_v1',
        '_prepare_sell_fill_fee_population_v1','_assert_sell_fill_fee_population_persisted_v1',
        '_project_sell_fee_fill_reservation_close_v1','_assert_sell_fee_fill_reservation_close_v1',
        '_plan_sell_fill_t0_checkpoint_v1','_read_sell_fill_t0_native_evidence_v1','_sell_fill_t0_witness_hash_v1',
        '_read_sell_fill_t0_anchor_v1','_assert_sell_fill_t0_no_q21_v1','_assert_sell_fill_t0_checkpoint_child_v1',
        '_record_sell_fill_t0_checkpoint_witness_v1','_assert_sell_fill_t0_checkpoint_cas_v1','_require_sell_fill_t0_witness_commit_v1',
        '_assert_sell_fill_positive_fee_plan_v1','_register_sell_fill_positive_fee_v1','_read_sell_fill_positive_fee_population_v1',
        '_require_sell_fill_positive_fee_persisted_v1','_assert_sell_fill_positive_native_v1',
        '_sell_fill_t0_native_routines_v1','_assert_sell_fill_t0_native_v1',
        '_assert_sell_fill_t0_surplus_cas_v1','_assert_sell_fill_t0_surplus_native_v1',
        '_verify_sell_fill_t0_ledger_v1','_write_sell_fill_t0_v1','_read_sell_fill_t0_commit_v1','_execute_locked_sell_fill_t0_v1'))
        OR (n.nspname='dayu_platform' AND p.oid='dayu_platform.parse_pg_retained_canonical_document_v1(bytea)'::regprocedure));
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
    INTO relations
    FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
    WHERE n.nspname='dayu_shadow_execution' AND c.relkind='r' AND c.relrowsecurity AND c.relforcerowsecurity
      AND c.relname IN ('sell_t0_legacy_source_v1','sell_fill_t0_replay_v1',
                        'sell_fill_t0_checkpoint_witnesses_v1','sell_fill_positive_fee_witnesses_v1');
    SELECT jsonb_agg(jsonb_build_array(t.typname,pg_get_userbyid(t.typowner),t.typacl::text,
               (SELECT jsonb_agg(jsonb_build_array(a.attname,format_type(a.atttypid,a.atttypmod),a.attisdropped)
                    ORDER BY a.attnum) FROM pg_attribute a WHERE a.attrelid=t.typrelid AND a.attnum>0))
               ORDER BY t.typname COLLATE "C")
    INTO composites
    FROM pg_type t JOIN pg_namespace n ON n.oid=t.typnamespace
    WHERE n.nspname='dayu_shadow_execution' AND t.typtype='c'
      AND t.typname IN ('sell_fill_candidate_plan_v1','sell_fill_fee_population_v1');
    SELECT jsonb_agg(jsonb_build_array(k.conname,k.convalidated,k.condeferrable,k.condeferred,pg_get_constraintdef(k.oid))
               ORDER BY k.conname COLLATE "C") INTO fee_foreign_keys
    FROM pg_constraint k WHERE k.conrelid='dayu_platform.shadow_fee_accruals'::regclass
      AND k.conname IN ('fk_fee_accrual_lt','fk_fee_settlement_lt');
    IF (jsonb_array_length(routines),jsonb_array_length(relations),jsonb_array_length(composites),jsonb_array_length(fee_foreign_keys))
       IS DISTINCT FROM (50,4,2,2) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    RETURN encode(sha256(convert_to(jsonb_build_array('DAYU_SHADOW_SELL_ADMISSION_FILL_T0_DEPLOYMENT_V1',
        legacy_profile,routines,relations,composites,fee_foreign_keys)::text,'UTF8')),'hex');
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._dispatch_deployed_sell_t0_v1(
    p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint
) RETURNS dayu_shadow_execution.shadow_commit_result_v1
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    config dayu_fill_control.producer_config_v1;
    legacy_profile text;
    invalid constant text:='SHADOW_SELL_T0_DEPLOYMENT_INVALID';
BEGIN
    config:=dayu_fill_control._resolve_fill_request_config_v1(p_tenant,p_request);
    IF config.producer_rule_version IS DISTINCT FROM 1 THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    legacy_profile:=dayu_shadow_execution._verify_sell_admission_deployment_v1();
    IF config.producer_body_sha256::text IN (legacy_profile,
        '11929544f27bf6f21cabe06c7926109f28b272c507ca3a091d130a4388474290',
        '7d8aaf6f7a747e8fc7c9487c4a7dfe03bf0ee7db0b2f90bafa37b9bc399ce517') THEN
        PERFORM dayu_shadow_execution._assert_sell_fill_t0_native_v1();
        PERFORM dayu_shadow_execution._assert_sell_fill_positive_native_v1();
        PERFORM dayu_shadow_execution._assert_sell_fill_t0_surplus_native_v1();
        RETURN dayu_shadow_execution._dispatch_deployed_shadow_producer_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    END IF;
    IF config.producer_body_sha256::text IS DISTINCT FROM dayu_shadow_execution._verify_sell_t0_deployment_v1() THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    RETURN dayu_shadow_execution._execute_locked_sell_admission_fill_t0_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._verify_sell_t0_deployment_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._dispatch_deployed_sell_t0_v1(uuid,uuid,uuid,uuid,bigint)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._verify_sell_t0_deployment_v1(),
    dayu_shadow_execution._dispatch_deployed_sell_t0_v1(uuid,uuid,uuid,uuid,bigint)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;


-- 原执行入口的令牌校验、锁序和结果验证继续使用原函数体。
DO $install$
DECLARE
    original pg_proc%ROWTYPE;
    installed pg_proc%ROWTYPE;
    owner_oid constant oid:='dayu_platform_function_owner'::regrole;
    app_oid constant oid:='dayu_platform_app'::regrole;
    old_route constant text:=$old_route$ IF EXISTS (
  SELECT 1 FROM (VALUES
   ('dayu_shadow_execution._dispatch_deployed_buy_producer_v1(uuid,uuid,uuid,uuid,bigint)',
    'db1ea69b393986dd504c10617bf8a7546261d3c1afb5595b00f703334cc549ee'),
   ('dayu_shadow_execution._verify_buy_combined_deployment_v1()',
    '6a9463062c1c38f0e3fe6f841ca0178597c3cf66cfd7eb999bacb2fc9666268b')
  ) AS expected(signature,descriptor)
  LEFT JOIN pg_catalog.pg_proc p ON p.oid=pg_catalog.to_regprocedure(expected.signature)
  LEFT JOIN pg_catalog.pg_roles r ON r.oid=p.proowner
  WHERE p.oid IS NULL OR p.prokind<>'f' OR pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(
   pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc,'UTF8')),'hex')||E'\n'||
   pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(pg_catalog.pg_get_functiondef(p.oid),'UTF8')),'hex')||
   E'\n'||r.rolname::text||E'\n'||COALESCE(p.proacl::text,'<implicit>'),'UTF8')),'hex')
   IS DISTINCT FROM expected.descriptor
 ) THEN
  RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_BUY_PRODUCER_DEPLOYMENT_INVALID';
 END IF;
 IF EXISTS (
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
$old_route$;
    new_route constant text:=$new_route$ IF EXISTS (
  SELECT 1 FROM (VALUES
    ('dayu_shadow_execution._sell_t0_legacy_routines_v1()',
     'dc904b128bb649e3040fd533cb91249bb6d3bc3f66bcd02cd5b95d899e734dc0','sql',true,0,ARRAY['search_path=pg_catalog, pg_temp']),
    ('dayu_shadow_execution._assert_sell_fill_t0_native_v1(boolean)',
     '79279f5e16a90ffd32b16f9513112204ac8d059c6ec984d9a737b3cbf5ca18cf','plpgsql',false,1,ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']),
    ('dayu_shadow_execution._assert_sell_fill_positive_native_v1()',
     '6b64e4fa467a3f3f657ab7319a4f5319ad495d7ca7cf43c7e657ede20eb2221d','plpgsql',false,0,ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']),
    ('dayu_shadow_execution._assert_sell_fill_t0_surplus_native_v1(boolean)',
     '5854a17bd5124cbb9f55afcb5fd84f0ebc31e66a9032387b1dab7dc0bdc43fd1','plpgsql',false,1,ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC'])
  ) s(signature,digest,routine_language,retset,defaults,settings)
  LEFT JOIN pg_catalog.pg_proc f ON f.oid=pg_catalog.to_regprocedure(s.signature)
  WHERE f.oid IS NULL OR f.prokind<>'f' OR f.proretset IS DISTINCT FROM s.retset
    OR f.proisstrict OR f.prosecdef OR f.proparallel<>'u'
    OR f.pronargdefaults IS DISTINCT FROM s.defaults OR f.proconfig IS DISTINCT FROM s.settings
    OR f.provolatile::text IS DISTINCT FROM CASE WHEN s.retset THEN 'i' ELSE 's' END
    OR f.prorettype IS DISTINCT FROM CASE WHEN s.retset THEN 'pg_catalog.record'::regtype ELSE 'pg_catalog.void'::regtype END
    OR f.prolang IS DISTINCT FROM (SELECT oid FROM pg_catalog.pg_language WHERE lanname=s.routine_language)
    OR f.proowner<>'dayu_platform_function_owner'::pg_catalog.regrole
    OR EXISTS (SELECT 1 FROM pg_catalog.aclexplode(COALESCE(f.proacl,pg_catalog.acldefault('f',f.proowner))) a
               WHERE a.grantee<>f.proowner)
    OR pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(f.prosrc,'UTF8')),'hex') IS DISTINCT FROM s.digest
 ) THEN
  RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_SELL_T0_DEPLOYMENT_INVALID';
 END IF;
 IF EXISTS (
  SELECT 1 FROM (VALUES
    ('dayu_shadow_execution._dispatch_deployed_sell_t0_v1(uuid,uuid,uuid,uuid,bigint)',
     'c3db2685bdaaa2301d874acb67516b93ca0a6455edcde513bbdb9606c6b41d45',false,false),
    ('dayu_shadow_execution._verify_sell_t0_deployment_v1()',
     '08cf06d3e2a8c57d932842e468733bb9d03956d1dfeb98d60418c323698db35f',true,false),
    ('dayu_shadow_execution._verify_sell_admission_deployment_v1()',
     'e5724866b410d8bb5782eaac10da41cc0057d57a623c3220701ce933dc09b535',true,false),
    ('dayu_shadow_execution._verify_buy_producer_deployment_v1()',
     'd430b874c8557f29c2f2481fdda9c285bb1e2dd1e32062be7890905510856fcd',true,false),
    ('dayu_shadow_execution._verify_buy_combined_deployment_v1()',
     '7b04a4307cbdf8abd916e6e1d30b2b047d739e6d752a0cba52d2772a120fdf75',true,false),
    ('dayu_shadow_execution._sell_t0_legacy_routine_v1(oid)',
     'fba1e2fe8ae40b53a8669a0319046d962079354adc344ee9ff41170531bcd484',true,true),
    ('dayu_shadow_execution._dispatch_deployed_shadow_producer_v1(uuid,uuid,uuid,uuid,bigint)',
     '7b6769d4a2b81facedea3bfcbec44ddd18f27a1bdd626616e9685ccffec1751a',false,false)
  ) s(signature,digest,stable,descriptor_helper) LEFT JOIN pg_catalog.pg_proc f ON f.oid=pg_catalog.to_regprocedure(s.signature)
  WHERE f.oid IS NULL OR f.prokind<>'f' OR f.proretset IS DISTINCT FROM s.descriptor_helper
    OR f.proisstrict IS DISTINCT FROM s.descriptor_helper OR f.prosecdef OR f.proparallel<>'u'
    OR f.provolatile::text IS DISTINCT FROM CASE WHEN s.stable THEN 's' ELSE 'v' END
    OR f.proowner<>'dayu_platform_function_owner'::pg_catalog.regrole
    OR f.proconfig IS DISTINCT FROM ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']
    OR EXISTS (SELECT 1 FROM pg_catalog.aclexplode(COALESCE(f.proacl,pg_catalog.acldefault('f',f.proowner))) a
               WHERE a.grantee<>f.proowner)
    OR pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(f.prosrc,'UTF8')),'hex') IS DISTINCT FROM s.digest
 ) THEN
  RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_SELL_T0_DEPLOYMENT_INVALID';
 END IF;
 IF EXISTS (
  SELECT 1 FROM (VALUES
   ('dayu_shadow_execution._dispatch_deployed_buy_producer_v1(uuid,uuid,uuid,uuid,bigint)',
    'db1ea69b393986dd504c10617bf8a7546261d3c1afb5595b00f703334cc549ee'),
   ('dayu_shadow_execution._verify_buy_combined_deployment_v1()',
    '6a9463062c1c38f0e3fe6f841ca0178597c3cf66cfd7eb999bacb2fc9666268b')
  ) AS expected(signature,descriptor)
  LEFT JOIN pg_catalog.pg_proc p ON p.oid=pg_catalog.to_regprocedure(expected.signature)
  LEFT JOIN pg_catalog.pg_roles r ON r.oid=p.proowner
  WHERE p.oid IS NULL OR p.prokind<>'f' OR pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(
   pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to((SELECT d.source FROM dayu_shadow_execution._sell_t0_legacy_routine_v1(p.oid) d),'UTF8')),'hex')||E'\n'||
   pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(pg_catalog.replace(pg_catalog.pg_get_functiondef(p.oid),p.prosrc,
    (SELECT d.source FROM dayu_shadow_execution._sell_t0_legacy_routine_v1(p.oid) d)),'UTF8')),'hex')||
   E'\n'||r.rolname::text||E'\n'||COALESCE(p.proacl::text,'<implicit>'),'UTF8')),'hex')
   IS DISTINCT FROM expected.descriptor
 ) THEN
  RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_BUY_PRODUCER_DEPLOYMENT_INVALID';
 END IF;
 c:=dayu_shadow_execution._dispatch_deployed_sell_t0_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
$new_route$;
    successor text;
    invalid constant text:='SHADOW_SELL_T0_DEPLOYMENT_INSTALL_CONFLICT';
BEGIN
    IF current_user<>session_user OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=session_user AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
    END IF;
    SELECT p.* INTO STRICT original FROM pg_proc p
    WHERE p.oid='dayu_shadow_execution.execute_request_v1(uuid,uuid,uuid,uuid,bigint,text)'::regprocedure;
    successor:=replace(original.prosrc,old_route,new_route);
    IF encode(sha256(convert_to(original.prosrc,'UTF8')),'hex') IS DISTINCT FROM '4bc1860e857c1538bb8346403a024da3f9e66696ef9e7e9b2ae9454675a3d2f4'
       OR encode(sha256(convert_to(successor,'UTF8')),'hex') IS DISTINCT FROM '6304f2a1f1f2865b13a3b3c0f23cf75a5b70938a672936b1cbd7f8f241a02edd'
       OR length(original.prosrc)-length(replace(original.prosrc,old_route,''))<>length(old_route)
       OR original.prokind<>'f' OR original.proretset OR original.proisstrict OR NOT original.prosecdef
       OR original.provolatile<>'v' OR original.proparallel<>'u' OR original.pronargdefaults<>0
       OR original.proowner<>owner_oid OR original.prorettype<>'dayu_shadow_execution.shadow_commit_result_v1'::regtype
       OR original.prolang<>(SELECT oid FROM pg_language WHERE lanname='plpgsql')
       OR original.proconfig IS DISTINCT FROM ARRAY[
          'search_path=pg_catalog, dayu_shadow_execution, dayu_platform','row_security=on','TimeZone=UTC']
       OR NOT has_function_privilege(app_oid,original.oid,'EXECUTE')
       OR EXISTS (SELECT 1 FROM aclexplode(COALESCE(original.proacl,acldefault('f',owner_oid))) a
                  WHERE a.grantee NOT IN (owner_oid,app_oid) OR a.grantor<>owner_oid
                     OR a.privilege_type<>'EXECUTE' OR (a.grantee=app_oid AND a.is_grantable)) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    EXECUTE replace(pg_get_functiondef(original.oid),original.prosrc,successor);
    SELECT p.* INTO STRICT installed FROM pg_proc p WHERE p.oid=original.oid;
    IF installed.prosrc IS DISTINCT FROM successor
       OR (to_jsonb(installed)-'prosrc') IS DISTINCT FROM (to_jsonb(original)-'prosrc') THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    PERFORM dayu_shadow_execution._verify_sell_t0_deployment_v1();
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
END;
$install$;
