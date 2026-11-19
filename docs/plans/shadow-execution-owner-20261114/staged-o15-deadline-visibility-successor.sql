-- 仅用于已经装配 F0 研究与 O15 的合成库。替换原观察器的一处目录校验。
DO $install$
DECLARE
    target constant regprocedure:=pg_catalog.to_regprocedure(
        'dayu_platform.observe_settlement_deadline_v1(uuid,uuid,uuid,text)');
    invalid constant text:='O15_DEADLINE_VISIBILITY_INSTALL_CONFLICT';
    original_path constant text:=pg_catalog.current_setting('search_path');
    owner_role constant oid:='dayu_platform_function_owner'::pg_catalog.regrole;
    system_role constant oid:='dayu_platform_system_executor'::pg_catalog.regrole;
    predecessor pg_catalog.pg_proc;
    installed pg_catalog.pg_proc;
    successor text;
    definition text;
    old_guard constant text:=$before$    IF NOT row_security_active('dayu_platform.job_attempts'::regclass) OR (
        SELECT array_agg(
            p.polname::text||'/'||p.polcmd::text||'/'||p.polpermissive::text||'/'||
            encode(sha256(convert_to(pg_get_expr(p.polqual,p.polrelid),'UTF8')),'hex')
            ORDER BY p.polname::text COLLATE pg_catalog."C")
        FROM pg_policy p
        WHERE p.polrelid='dayu_platform.job_attempts'::regclass AND p.polcmd IN ('*','r')
          AND EXISTS (
              SELECT 1 FROM unnest(p.polroles) AS member(role_id)
              WHERE CASE WHEN member.role_id=0 THEN true ELSE pg_has_role(current_user,member.role_id,'USAGE') END
          )
    ) IS DISTINCT FROM ARRAY[
        'shadow_execution_owner_read/r/true/f6b35950e8547a1c6952454403b5abd7f40ddae9749aff4ae4256d8a4e62021a',
        'staged_o15_attempt_scope_v1/*/false/64ab4bfbaddc27c90cbdfc6c5462b0905babc874293f862833af67b2c15b4c23',
        'tenant_isolation/*/true/ad3f75fe194b9a4f17730b982c783711849e6b1b22dfcc53ca557af4159d3036'
    ]::text[] THEN$before$;
    new_guard constant text:=$after$    IF NOT row_security_active('dayu_platform.job_attempts'::regclass)
       OR NOT EXISTS (
           SELECT 1 FROM pg_class c WHERE c.oid='dayu_platform.job_attempts'::regclass
             AND c.relrowsecurity AND c.relforcerowsecurity AND c.relowner<>current_user::regrole
       ) OR (
        SELECT jsonb_agg(jsonb_build_array(
            p.polname::text,p.polcmd::text,p.polpermissive,
            encode(sha256(convert_to(pg_get_expr(p.polqual,p.polrelid),'UTF8')),'hex'),
            ARRAY(SELECT role_id FROM unnest(p.polroles) AS direct(role_id) ORDER BY role_id),
            encode(sha256(convert_to(pg_get_expr(p.polwithcheck,p.polrelid),'UTF8')),'hex')
        ) ORDER BY p.polname::text COLLATE pg_catalog."C")
        FROM pg_policy p
        WHERE p.polrelid='dayu_platform.job_attempts'::regclass AND p.polcmd IN ('*','r')
          AND EXISTS (
              SELECT 1 FROM unnest(p.polroles) AS member(role_id)
              WHERE CASE WHEN member.role_id=0 THEN true ELSE pg_has_role(current_user,member.role_id,'USAGE') END
          )
    ) IS DISTINCT FROM jsonb_build_array(
        jsonb_build_array('shadow_execution_owner_read','r',true,
            'f6b35950e8547a1c6952454403b5abd7f40ddae9749aff4ae4256d8a4e62021a',
            ARRAY['dayu_platform_function_owner'::regrole::oid],NULL::text),
        jsonb_build_array('staged_o15_attempt_scope_v1','*',false,
            '4bf7a4bd2d2927884983f953021870450539bdda7a91d5ad107a0ebb5e531682',
            ARRAY['dayu_platform_function_owner'::regrole::oid],
            encode(sha256(convert_to('false','UTF8')),'hex')),
        jsonb_build_array('tenant_isolation','*',true,
            'ad3f75fe194b9a4f17730b982c783711849e6b1b22dfcc53ca557af4159d3036',
            ARRAY(SELECT role_id FROM unnest(ARRAY[
                'dayu_platform_app'::regrole::oid,'dayu_platform_function_owner'::regrole::oid
            ]) AS expected(role_id) ORDER BY role_id),
            'ad3f75fe194b9a4f17730b982c783711849e6b1b22dfcc53ca557af4159d3036')
    ) THEN$after$;
BEGIN
    IF current_user<>session_user OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'none'
       OR pg_catalog.current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname=session_user AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    PERFORM pg_catalog.set_config('search_path','pg_catalog,pg_temp',true);
    SELECT * INTO STRICT predecessor FROM pg_proc WHERE oid=target;
    IF predecessor.proowner<>owner_role OR predecessor.prolang<>(SELECT oid FROM pg_language WHERE lanname='plpgsql')
       OR NOT predecessor.prosecdef OR predecessor.provolatile<>'v'
       OR predecessor.proconfig IS DISTINCT FROM ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']
       OR (SELECT jsonb_agg(jsonb_build_array(a.grantor,a.grantee,a.privilege_type,a.is_grantable)
                            ORDER BY a.grantee)
           FROM aclexplode(predecessor.proacl) AS a)
          IS DISTINCT FROM (
              SELECT jsonb_agg(jsonb_build_array(owner_role,role_id,'EXECUTE',false) ORDER BY role_id)
              FROM unnest(ARRAY[owner_role,system_role]) AS expected(role_id)
          )
       OR encode(sha256(convert_to(predecessor.prosrc,'UTF8')),'hex')
           <> '9669434d870f3dc1b250d19922f388c254bce2c196622cd08d571a1dbbb6989e'
       OR length(predecessor.prosrc)-length(replace(predecessor.prosrc,old_guard,''))<>length(old_guard) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    successor:=replace(predecessor.prosrc,old_guard,new_guard);
    definition:=pg_get_functiondef(target);
    IF encode(sha256(convert_to(successor,'UTF8')),'hex')<>'867a208f0caea49d95ca90e367dd8130c6d7819216e23d09137c94e3278c4b34'
       OR length(definition)-length(replace(definition,predecessor.prosrc,''))<>length(predecessor.prosrc) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    EXECUTE replace(definition,predecessor.prosrc,successor);
    SELECT * INTO STRICT installed FROM pg_proc WHERE oid=target;
    IF installed.prosrc IS DISTINCT FROM successor
       OR (to_jsonb(installed)-'prosrc') IS DISTINCT FROM (to_jsonb(predecessor)-'prosrc') THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    PERFORM set_config('search_path',original_path,true);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
END;
$install$;
