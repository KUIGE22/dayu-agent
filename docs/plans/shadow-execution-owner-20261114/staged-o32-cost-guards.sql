-- 核验隔离 O32 实际依赖的原生费用守卫和 O31 来源读取器。
CREATE FUNCTION dayu_platform._assert_staged_o32_cost_guards_v1() RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
DECLARE
    owner_oid constant oid:='dayu_platform_function_owner'::regrole::oid;
    immutable_sha constant text:='647a245e90955d219099693194e564f85e19c0f8574ceda93ea2a0da986af152';
    invalid constant text:='STAGED_O32_COST_GUARDS_UNAVAILABLE';
BEGIN
    IF current_user<>'dayu_platform_function_owner'
       OR pg_my_temp_schema()<>0 OR current_setting('session_replication_role')<>'origin'
       OR EXISTS (
        SELECT 1 FROM (VALUES
            ('model_budget_accounts','tr_q026_storage_v1','guard_q026_storage_v1',
             'dae79f2605d7527633b7737d66f28116fe71fec167cedda12de1a20d352c7b6f',27,false),
            ('model_budget_accounts','ct_q026_transition_evidence_exact','guard_q026_transition_evidence_v1',
             '2afc0db51fd3027c0c429f5e7188caca7b579a15acf391d959ae41b4bbca431b',17,false),
            ('model_budget_reservations','tr_q027_storage_v1','guard_q027_storage_v1',
             '001f8db533d9b8796e544ba70e1e66e8a233f892b1cff4aab68614414c87194e',27,false),
            ('model_budget_effects','tr_q028_storage_v1','guard_q028_storage_v1',immutable_sha,27,false),
            ('provider_bill_matches','tr_q051_storage_v1','guard_q051_storage_v1',immutable_sha,27,false),
            ('provider_bill_matches','tr_provider_bill_digest_chain_v1','guard_provider_bill_chain_relations_v1',
             '04fbfa1e6fd89941af2e5a6218613a8b163aedb9ace1ee520931d77610a46250',7,false),
            ('model_invocation_cost_resolutions','tr_q052_storage_v1','guard_q052_storage_v1',immutable_sha,27,false),
            ('cost_resolution_knowledge_commits','tr_q086_storage_v1','guard_q086_storage_v1',immutable_sha,27,false),
            ('model_invocation_cost_resolutions','ct_cost_resolution_knowledge_exact_one',
             'guard_cost_resolution_knowledge_exact_one_v1',
             '4f50c3e86dd30c0bd456aa20088dd116be24f20e2c0e856db05d6f181d69bda1',29,true),
            ('cost_resolution_knowledge_commits','ct_cost_resolution_knowledge_exact_one',
             'guard_cost_resolution_knowledge_exact_one_v1',
             '4f50c3e86dd30c0bd456aa20088dd116be24f20e2c0e856db05d6f181d69bda1',29,true),
            ('cost_resolution_knowledge_heads','tr_q087_storage_v1','guard_q087_storage_v1',
             '35930b51a2d0c4098ad9b3b29be6bcc2d83a97138b002f9db4cfbca2293090ce',27,false)
        ) AS source(relation_name,trigger_name,routine_name,body_sha,trigger_type,deferred)
        LEFT JOIN pg_class r ON r.oid=to_regclass('dayu_platform.'||source.relation_name)
        LEFT JOIN pg_proc p ON p.oid=to_regprocedure('dayu_platform.'||source.routine_name||'()')
        LEFT JOIN pg_trigger t ON t.tgrelid=r.oid AND t.tgname=source.trigger_name
        WHERE (r.relkind='r' AND r.relrowsecurity AND r.relforcerowsecurity AND row_security_active(r.oid::regclass)
               AND p.proowner=owner_oid AND p.prokind='f' AND p.provolatile='v' AND p.proparallel='u'
               AND p.prosecdef AND NOT (p.proisstrict OR p.proleakproof OR p.proretset)
               AND p.prolang=(SELECT oid FROM pg_language WHERE lanname='plpgsql') AND p.prorettype='trigger'::regtype
               AND p.proconfig=ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']
               AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')=source.body_sha
               AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                               WHERE a.grantee<>owner_oid)
               AND t.tgfoid=p.oid AND NOT t.tgisinternal AND t.tgenabled='A' AND t.tgtype=source.trigger_type
               AND t.tgdeferrable=source.deferred AND t.tginitdeferred=source.deferred
               AND (t.tgconstraint<>0)=source.deferred AND t.tgnargs=0 AND t.tgattr::text=''
               AND t.tgqual IS NULL AND t.tgoldtable IS NULL AND t.tgnewtable IS NULL) IS NOT TRUE
    ) OR EXISTS (
        SELECT 1 FROM (VALUES
            ('_read_staged_o31_billing_source_v1(dayu_platform.agent_research_invocations)',
             'b7119530afdeec121c5eb0def2c44d35a27d215f88727d179f7bb3fcc16f2555','s',true,'record',
             ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']),
            ('_plan_staged_o31_bill_v1(dayu_platform.agent_research_invocations,'
                ||'dayu_platform.model_provider_request_receipts,dayu_platform.provider_bill_matches,'
                ||'text,bytea,timestamptz,timestamptz,timestamptz,timestamptz)',
             '74602a6d97677c352dcdfd04f7133cb72b830673784a63568b8881702ab520c3','i',false,
             'dayu_platform.provider_bill_matches',
             ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']),
            ('_seal_staged_o31_bill_v1(dayu_platform.provider_bill_matches)',
             '240129d9ce821fc104684d0915421b2a0c1d9e8c43b40469aa07aaa01737a127','i',false,
             'dayu_platform.provider_bill_matches',
             ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']),
            ('_c1_provider_operation_identity_preimage_v1(varchar,varchar)',
             '72502941ee8f538cf337c9229a9c2fb952f7a8426e3f61cf790601eea52d96c2','i',false,'bytea',
             ARRAY['search_path=pg_catalog, dayu_platform'])
        ) AS source(signature,body_sha,volatility,returns_set,result_type,settings)
        LEFT JOIN pg_proc p ON p.oid=to_regprocedure('dayu_platform.'||source.signature)
        WHERE (p.proowner=owner_oid AND p.prokind='f' AND p.provolatile::text=source.volatility
               AND p.proparallel='u' AND NOT (p.prosecdef OR p.proisstrict OR p.proleakproof)
               AND p.prolang=(SELECT oid FROM pg_language WHERE lanname='plpgsql')
               AND p.proretset=source.returns_set AND p.prorettype=to_regtype(source.result_type)
               AND p.proconfig=source.settings
               AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')=source.body_sha
               AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                               WHERE a.grantee<>owner_oid)) IS NOT TRUE
    ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
END;
$body$;

ALTER FUNCTION dayu_platform._assert_staged_o32_cost_guards_v1() OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._assert_staged_o32_cost_guards_v1()
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
