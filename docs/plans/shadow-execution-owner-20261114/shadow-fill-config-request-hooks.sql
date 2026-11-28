-- 冻结 v6 请求函数核验已有请求的配置绑定，执行入口在调用已核实的 producer 前也复核。
-- 首次 INSERT 仍由已安装触发器负责。
DO $install$
DECLARE
    entry record;
    original pg_catalog.pg_proc%ROWTYPE;
    installed pg_catalog.pg_proc%ROWTYPE;
    resolver oid;
    binder oid;
    owner_oid oid:='dayu_platform_function_owner'::pg_catalog.regrole;
    app_oid oid:='dayu_platform_app'::pg_catalog.regrole;
    request_type oid:='dayu_shadow_execution.shadow_execution_requests'::pg_catalog.regtype;
    result_type oid:='dayu_shadow_execution.shadow_commit_result_v1'::pg_catalog.regtype;
    source_sha256 text;
    installed_sha256 text;
    definition text;
    invalid constant text:='SHADOW_FILL_REQUEST_HOOK_INSTALL_CONFLICT';
BEGIN
    IF CURRENT_USER<>SESSION_USER OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'none'
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles r WHERE r.rolname=SESSION_USER AND r.rolsuper)
       OR pg_catalog.current_setting('server_encoding')<>'UTF8'
       OR pg_catalog.current_setting('session_replication_role')<>'origin' THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE=invalid;
    END IF;

    resolver:=pg_catalog.to_regprocedure('dayu_fill_control._resolve_fill_request_config_v1(uuid,uuid)');
    binder:=pg_catalog.to_regprocedure('dayu_fill_control._bind_fill_request_config_v1()');
    IF NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_proc p
        WHERE p.oid=resolver AND p.proowner=owner_oid AND p.prosecdef AND p.provolatile='s' AND NOT p.proretset
          AND p.prorettype=pg_catalog.to_regtype('dayu_fill_control.producer_config_v1')
          AND p.proconfig @> ARRAY['row_security=on','TimeZone=UTC']
          AND NOT EXISTS (
              SELECT 1 FROM pg_catalog.aclexplode(COALESCE(p.proacl,pg_catalog.acldefault('f',p.proowner))) a
              WHERE a.privilege_type='EXECUTE' AND a.grantee<>owner_oid
          )
    ) OR NOT EXISTS (
        SELECT 1 FROM pg_catalog.pg_trigger t
        JOIN pg_catalog.pg_proc p ON p.oid=t.tgfoid
        WHERE t.tgrelid='dayu_shadow_execution.shadow_execution_requests'::pg_catalog.regclass
          AND t.tgname='bind_fill_request_config_v1' AND t.tgfoid=binder
          AND t.tgtype=5 AND t.tgenabled IN ('O','A') AND NOT t.tgisinternal AND t.tgnargs=0
          AND t.tgqual IS NULL AND t.tgconstraint=0 AND p.proowner=owner_oid AND p.prosecdef
    ) THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE=invalid;
    END IF;

    FOR entry IN SELECT * FROM (VALUES
        ('dayu_shadow_execution.lookup_request_v1(uuid,uuid,uuid,bigint,character,bytea)',request_type,true,
         '8f6db31cf0107d3961240a40f98881c728e0f29c08e3c6b111ce122715970e3b',
         'adbb945140dff5ca5fd9fd67d0b2e0aeba8752782b4232f3cad7b17b9707f745',
         E'\n RETURN NEXT q;\n',E'\n PERFORM dayu_fill_control._resolve_fill_request_config_v1(p_tenant,p_request);\n RETURN NEXT q;\n'),
        ('dayu_shadow_execution.issue_request_v1(uuid,uuid,uuid,uuid,bigint,character,bytea)',request_type,false,
         '4e5c227141f29d560226b2674d4fedc43c777329e08deb67a1750d79138031d4',
         '4baa4c79258eba347734b77fb68df83f81141232069ba493022afb203927f8d1',
         E'\n  RETURN q;\n END IF;\n',E'\n  PERFORM dayu_fill_control._resolve_fill_request_config_v1(p_tenant,p_request);\n  RETURN q;\n END IF;\n'),
        ('dayu_shadow_execution.execute_request_v1(uuid,uuid,uuid,uuid,bigint,text)',result_type,false,
         'c2048607910cb84dd8704ed2ffd2ea876ef260b738ce2c10ebddbcd37967cee6',
         '93046b9c182a99213ccce7c2fcc69c629eb919c50033fe2a99309b488438c903',
         E'\n c:=dayu_shadow_execution._produce_proposal_effects_v1(p_tenant,p_request,p_job,p_attempt,p_fence);\n',
         E'\n PERFORM dayu_fill_control._resolve_fill_request_config_v1(p_tenant,p_request);\n c:=dayu_shadow_execution._produce_proposal_effects_v1(p_tenant,p_request,p_job,p_attempt,p_fence);\n')
    ) v(signature,return_type,retset,source_sha256,installed_sha256,anchor,augmentation)
    LOOP
        SELECT p.* INTO STRICT original FROM pg_catalog.pg_proc p
        WHERE p.oid=pg_catalog.to_regprocedure(entry.signature);
        source_sha256:=pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(original.prosrc,'UTF8')),'hex');
        installed_sha256:=entry.installed_sha256;
        IF entry.return_type=result_type
           AND source_sha256='220f4fe65d63a4181e7c0a1006296f4a210c40241e5e255f55bbd41f7c737604' THEN
            -- 唯一允许的另一版本是已冻结的锁后 BUY 预检入口。
            installed_sha256:='7d5ec4c2abe7164d39ca15f159995f6903ee4a3110ee67bc796cd5afb675b921';
        ELSIF source_sha256<>entry.source_sha256 THEN
            RAISE EXCEPTION USING ERRCODE='55000', MESSAGE=invalid;
        END IF;
        IF original.proowner<>owner_oid OR original.prorettype<>entry.return_type OR original.proretset<>entry.retset
           OR NOT original.prosecdef OR original.provolatile<>'v' OR original.proparallel<>'u'
           OR original.proisstrict OR original.prokind<>'f' OR original.pronargdefaults<>0
           OR original.prolang<>(SELECT oid FROM pg_catalog.pg_language WHERE lanname='plpgsql')
           OR original.proconfig IS DISTINCT FROM ARRAY[
                'search_path=pg_catalog, dayu_shadow_execution, dayu_platform','row_security=on','TimeZone=UTC']
           OR NOT EXISTS (
               SELECT 1 FROM pg_catalog.aclexplode(original.proacl) a
               WHERE a.grantee=app_oid AND a.privilege_type='EXECUTE' AND NOT a.is_grantable
           ) OR EXISTS (
               SELECT 1 FROM pg_catalog.aclexplode(original.proacl) a
               WHERE a.grantee NOT IN (owner_oid,app_oid) OR a.grantor<>owner_oid
                  OR a.privilege_type<>'EXECUTE' OR (a.grantee=app_oid AND a.is_grantable)
           ) THEN
            RAISE EXCEPTION USING ERRCODE='55000', MESSAGE=invalid;
        END IF;

        definition:=pg_catalog.pg_get_functiondef(original.oid);
        EXECUTE pg_catalog.replace(definition,entry.anchor,entry.augmentation);
        SELECT p.* INTO STRICT installed FROM pg_catalog.pg_proc p WHERE p.oid=original.oid;
        IF pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(installed.prosrc,'UTF8')),'hex')<>installed_sha256
           OR (pg_catalog.to_jsonb(installed)-'prosrc') IS DISTINCT FROM (pg_catalog.to_jsonb(original)-'prosrc') THEN
            RAISE EXCEPTION USING ERRCODE='55000', MESSAGE=invalid;
        END IF;
    END LOOP;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000', MESSAGE=invalid;
END;
$install$;
