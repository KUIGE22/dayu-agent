-- 混合 A1/A2 BUY 沿用原 Q21 创建效果和原 O15 事务。仅对保留已消费 Q65 证据的模型臂恢复父键。
DO $install$
DECLARE
    original pg_catalog.pg_proc%ROWTYPE;
    installed pg_catalog.pg_proc%ROWTYPE;
    planner constant pg_catalog.regprocedure :=
        'dayu_platform._normal_settlement_effect_plan_v2_internal(dayu_platform.shadow_settlement_obligations,dayu_platform.shadow_settlement_obligation_events,dayu_platform.shadow_position_lots,dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_portfolios,timestamptz,integer)'::pg_catalog.regprocedure;
    invalid constant text:='SHADOW_MIXED_SETTLEMENT_FILL_PROPOSAL_INSTALL_CONFLICT';
    old_source constant text:=$old$     AND (b.arm_code,b.effect_kind,b.effect_ordinal,b.effect_bundle_version)=('Q0','FILL',0,1)$old$;
    new_source constant text:=$new$     AND (b.effect_kind,b.effect_ordinal,b.effect_bundle_version)=('FILL',0,1)
     AND (b.arm_code='Q0' OR (b.arm_code IN ('A1','A2') AND p_cp.consumption_disposition='USABLE'
         AND pg_catalog.num_nonnulls(p_cp.assessment_execution_evidence_id,p_cp.evidence_version,p_cp.evidence_sha256)=3))$new$;
    body text;
    definition text;
BEGIN
    IF CURRENT_USER<>SESSION_USER OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'none'
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles r WHERE r.rolname=SESSION_USER AND r.rolsuper)
       OR pg_catalog.current_setting('server_encoding')<>'UTF8'
       OR pg_catalog.current_setting('session_replication_role',true) IS DISTINCT FROM 'origin' THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
    END IF;
    SELECT p.* INTO STRICT original FROM pg_catalog.pg_proc p WHERE p.oid=planner;
    IF original.proowner<>'dayu_platform_function_owner'::pg_catalog.regrole
       OR NOT original.prosecdef OR NOT original.proretset OR original.provolatile<>'v'
       OR original.proparallel<>'u' OR original.proisstrict
       OR original.proconfig IS DISTINCT FROM ARRAY['search_path=pg_catalog, dayu_platform','row_security=on','TimeZone=UTC']
       OR EXISTS (SELECT 1 FROM pg_catalog.aclexplode(
               COALESCE(original.proacl,pg_catalog.acldefault('f',original.proowner))) a
           WHERE a.grantee<>original.proowner)
       OR pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(original.prosrc,'UTF8')),'hex')
          <>'6556b7b91b10a4a1c4404df48e92acf139a893d4c36c844661a9f84fa37dd6a5' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;

    body:=pg_catalog.replace(original.prosrc,old_source,new_source);
    IF pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(body,'UTF8')),'hex')
       <>'ce999be5477bfb552faaf95c6a7f2096fb7893177e92840364fbde22fd6bb633' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    definition:=pg_catalog.pg_get_functiondef(original.oid);
    EXECUTE pg_catalog.replace(definition,original.prosrc,body);
    SELECT p.* INTO STRICT installed FROM pg_catalog.pg_proc p WHERE p.oid=original.oid;
    IF installed.oid<>original.oid OR (pg_catalog.to_jsonb(installed)-'prosrc')
        IS DISTINCT FROM (pg_catalog.to_jsonb(original)-'prosrc') OR installed.prosrc<>body THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=(
            SELECT pg_catalog.string_agg(a.key,',' ORDER BY a.key)
            FROM pg_catalog.jsonb_each(pg_catalog.to_jsonb(original)) a
            JOIN pg_catalog.jsonb_each(pg_catalog.to_jsonb(installed)) b USING (key)
            WHERE a.value IS DISTINCT FROM b.value);
    END IF;
END;
$install$;
