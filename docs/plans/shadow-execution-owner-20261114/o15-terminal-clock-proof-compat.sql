-- 从固定原生只读证明派生新版本。复用 P09 时钟见证，保留完整账本核验。
DO $install$
DECLARE
    owner_role pg_catalog.regrole := 'dayu_platform_function_owner'::pg_catalog.regrole;
    invalid constant text := 'O15_COMPAT_SETTLED_PRODUCER_INSTALL_INVALID';
    upper_name constant text := 'dayu_platform._read_o15_compatible_settled_producer_clock_v2(dayu_platform.shadow_settlement_obligation_events,dayu_platform.settlement_knowledge_commits)';
    before_guard constant text := 'e.business_effective_at=ob.original_available_at';
    after_guard constant text := $runtime$CASE WHEN (
               SELECT count(*)=2 FROM (VALUES
                   ('dayu_platform._o15_terminal_clock_compatible_v2(dayu_platform.shadow_settlement_obligation_events,timestamptz)',
                    '7f3f4dc8c0027ac32cfcbb6a2d3c2f4ad6eb926aa10ff437fe167f6babb764f2'),
                   ('dayu_platform._read_o15_p09_terminal_clock_v2(dayu_platform.shadow_settlement_obligation_events,dayu_platform.settlement_knowledge_commits)',
                    '665fbdc34b1b3e5a23f254c846802f0c65e8fa387a2440b72bc7369004b6dfb4')
               ) expected(signature,hash)
               JOIN pg_catalog.pg_proc p ON p.oid=pg_catalog.to_regprocedure(expected.signature)
               JOIN pg_catalog.pg_language l ON l.oid=p.prolang AND l.lanname='plpgsql'
               WHERE p.proowner='dayu_platform_function_owner'::pg_catalog.regrole AND p.prokind='f' AND p.provolatile='s'
                 AND p.prorettype='pg_catalog.bool'::pg_catalog.regtype AND NOT p.proretset
                 AND p.proparallel='u' AND p.pronargs=2 AND p.pronargdefaults=0 AND p.provariadic=0
                 AND NOT (p.prosecdef OR p.proisstrict OR p.proleakproof)
                 AND p.proconfig=ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']
                 AND pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc,'UTF8')),'hex')=expected.hash
                 AND NOT EXISTS (
                     SELECT 1 FROM pg_catalog.aclexplode(coalesce(p.proacl,pg_catalog.acldefault('f',p.proowner))) a
                     WHERE a.grantee<>p.proowner)
           ) THEN dayu_platform._o15_terminal_clock_compatible_v2(e,ob.original_available_at)
             ELSE false END$runtime$;
    exact_body_hash constant text := 'f12baa0ab80489e1dcf539e9813971dc80eb12405230ec6bf8249c453a405cfa';
    pin record;
    source pg_catalog.pg_proc%ROWTYPE;
    body text;
BEGIN
    IF current_user<>session_user OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'none'
       OR pg_catalog.current_setting('session_replication_role',true) IS DISTINCT FROM 'origin'
       OR pg_catalog.pg_my_temp_schema()<>0
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles WHERE rolname=session_user AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
    END IF;
    IF pg_catalog.to_regprocedure(upper_name) IS NOT NULL THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;

    FOR pin IN SELECT * FROM (VALUES
        ('dayu_platform._read_o15_settled_producer_clock_v1(dayu_platform.shadow_settlement_obligation_events,dayu_platform.settlement_knowledge_commits)',
         '188645ec69fdebbf8997b0ac2b8c15364ca4148a20acb34e504e81d8f7904b7f','v',true,'pg_catalog.record'),
        ('dayu_platform._o15_terminal_clock_compatible_v2(dayu_platform.shadow_settlement_obligation_events,timestamptz)',
         '7f3f4dc8c0027ac32cfcbb6a2d3c2f4ad6eb926aa10ff437fe167f6babb764f2','s',false,'pg_catalog.bool'),
        ('dayu_platform._read_o15_p09_terminal_clock_v2(dayu_platform.shadow_settlement_obligation_events,dayu_platform.settlement_knowledge_commits)',
         '665fbdc34b1b3e5a23f254c846802f0c65e8fa387a2440b72bc7369004b6dfb4','s',false,'pg_catalog.bool')
    ) expected(signature,hash,volatility,returns_set,return_type)
    LOOP
        SELECT p.* INTO source FROM pg_catalog.pg_proc p
        JOIN pg_catalog.pg_language l ON l.oid=p.prolang AND l.lanname='plpgsql'
        WHERE p.oid=pg_catalog.to_regprocedure(pin.signature);
        IF NOT FOUND OR (
            source.proowner=owner_role AND source.prokind='f' AND source.provolatile::text=pin.volatility
            AND source.proretset=pin.returns_set AND source.prorettype=pg_catalog.to_regtype(pin.return_type)
            AND source.proparallel='u' AND source.pronargs=2 AND source.pronargdefaults=0 AND source.provariadic=0
            AND NOT (source.prosecdef OR source.proisstrict OR source.proleakproof)
            AND source.proconfig=ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']
            AND pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(source.prosrc,'UTF8')),'hex')=pin.hash
            AND NOT EXISTS (
                SELECT 1 FROM pg_catalog.aclexplode(coalesce(source.proacl,pg_catalog.acldefault('f',source.proowner))) a
                WHERE a.grantee<>owner_role::pg_catalog.oid)
        ) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=pin.signature;
        END IF;
        IF pin.returns_set THEN
            IF source.proargnames IS DISTINCT FROM ARRAY[
                   'p_event','p_commit','recorded_at','business_effective_at','p09_terminal_clock_equal']
               OR source.proargmodes IS DISTINCT FROM ARRAY['i','i','t','t','t']::pg_catalog."char"[]
               OR source.proallargtypes[3:5] IS DISTINCT FROM ARRAY[
                   'pg_catalog.timestamptz'::pg_catalog.regtype::pg_catalog.oid,
                   'pg_catalog.timestamptz'::pg_catalog.regtype::pg_catalog.oid,
                   'pg_catalog.bool'::pg_catalog.regtype::pg_catalog.oid] THEN
                RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=pin.signature;
            END IF;
            body:=pg_catalog.replace(source.prosrc,before_guard,after_guard);
        END IF;
    END LOOP;

    IF pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(body,'UTF8')),'hex')
       IS DISTINCT FROM exact_body_hash THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    EXECUTE pg_catalog.format($definition$
        CREATE FUNCTION dayu_platform._read_o15_compatible_settled_producer_clock_v2(
            p_event dayu_platform.shadow_settlement_obligation_events,
            p_commit dayu_platform.settlement_knowledge_commits
        ) RETURNS TABLE(recorded_at pg_catalog.timestamptz,business_effective_at pg_catalog.timestamptz,
            p09_terminal_clock_equal pg_catalog.bool)
        LANGUAGE plpgsql VOLATILE SECURITY INVOKER
        SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
        AS %L
    $definition$,body);
END;
$install$;

ALTER FUNCTION dayu_platform._read_o15_compatible_settled_producer_clock_v2(
    dayu_platform.shadow_settlement_obligation_events,dayu_platform.settlement_knowledge_commits)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_o15_compatible_settled_producer_clock_v2(
    dayu_platform.shadow_settlement_obligation_events,dayu_platform.settlement_knowledge_commits)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
