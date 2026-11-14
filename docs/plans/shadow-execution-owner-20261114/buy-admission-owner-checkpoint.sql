-- 私有 producer 已由原 execute 认证 raw token。从固定六键 Q48 实现仅替换 claim 调用。
DO $install$
DECLARE
    original pg_catalog.pg_proc%ROWTYPE;
    owner_oid oid:='dayu_platform_function_owner'::pg_catalog.regrole;
    body text;
BEGIN
    SELECT p.* INTO STRICT original FROM pg_catalog.pg_proc p WHERE p.oid=
        'dayu_shadow_execution._materialize_buy_treatment_checkpoint_v1(uuid,uuid,uuid,uuid,bigint,text)'::pg_catalog.regprocedure;
    IF CURRENT_USER<>SESSION_USER OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'none'
       OR NOT EXISTS (SELECT 1 FROM pg_catalog.pg_roles r WHERE r.rolname=SESSION_USER AND r.rolsuper)
       OR original.proowner<>owner_oid OR NOT original.prosecdef OR original.provolatile<>'v'
       OR original.prorettype<>'dayu_platform.unit_arm_continuation_checkpoints'::pg_catalog.regtype
       OR original.proconfig IS DISTINCT FROM ARRAY[
           'search_path=pg_catalog, dayu_shadow_execution, dayu_platform, pg_temp','row_security=on','TimeZone=UTC']
       OR pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(original.prosrc,'UTF8')),'hex')
            <>'982b7fe17bb0c1bd3f0caf4cd0e6d72efb52baa0be7648b2823e0792a9bd31c8' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_BUY_OWNER_CHECKPOINT_INSTALL_CONFLICT';
    END IF;
    body:=pg_catalog.replace(pg_catalog.replace(original.prosrc,'_admit_execution_claim_v1',
        '_recheck_locked_execution_claim_v1'),',p_raw_lease_token','');
    IF pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(body,'UTF8')),'hex')
       <>'d753fad968a69d53e110b43f7022a4f2398d1f73b0035ce40e2289596725770c' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SHADOW_BUY_OWNER_CHECKPOINT_INSTALL_CONFLICT';
    END IF;
    EXECUTE pg_catalog.format(
        'CREATE FUNCTION dayu_shadow_execution._materialize_buy_owner_checkpoint_v1('
        'p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint) '
        'RETURNS dayu_platform.unit_arm_continuation_checkpoints '
        'LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT PARALLEL UNSAFE '
        'SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone=''UTC'' AS %L',body);
END;
$install$;
ALTER FUNCTION dayu_shadow_execution._materialize_buy_owner_checkpoint_v1(uuid,uuid,uuid,uuid,bigint)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._materialize_buy_owner_checkpoint_v1(uuid,uuid,uuid,uuid,bigint)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
