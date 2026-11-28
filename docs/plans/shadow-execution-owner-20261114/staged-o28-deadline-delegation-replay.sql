-- 初次委托原样返回，后续真实截止失败只增加一个已认证的回读分支。
CREATE FUNCTION dayu_platform._is_staged_o28_delegation_deadline_successor_v1(
    p_obligation dayu_platform.shadow_settlement_obligations,
    p_delegated dayu_platform.unit_arm_continuation_checkpoints,
    p_current dayu_platform.unit_arm_continuation_checkpoints,
    p_confirmed dayu_platform.shadow_settlement_obligation_events
) RETURNS boolean
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    failed dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    committed dayu_platform.settlement_knowledge_commits%ROWTYPE;
    proved dayu_platform.unit_arm_continuation_checkpoints;
BEGIN
    IF ((p_current.state,p_current.failure_code,p_current.arm_code,p_obligation.economic_state,
         p_obligation.continuation_generation,p_obligation.enqueue_state)
        =('FAILED_CLOSED','SETTLEMENT_DEADLINE_EXCEEDED','Q0','FAILED_CLOSED',0,'CONFIRMED')
        AND (p_delegated.state,p_delegated.failure_code) IS NOT DISTINCT FROM
            ('SETTLEMENT_DELEGATED'::varchar,NULL::varchar)
        AND p_current.row_version::numeric=p_delegated.row_version::numeric+1
        AND (p_current.tenant_id,p_current.checkpoint_id,p_current.checkpoint_version,p_current.closed_at)
            =(p_delegated.tenant_id,p_delegated.checkpoint_id,p_delegated.checkpoint_version,p_delegated.closed_at)
        AND (p_confirmed.tenant_id,p_confirmed.obligation_id,p_confirmed.event_ordinal,p_confirmed.event_kind)
            =(p_obligation.tenant_id,p_obligation.obligation_id,1,'ENQUEUE_CONFIRMED')) IS NOT TRUE THEN
        RETURN false;
    END IF;
    SELECT e.* INTO STRICT failed FROM dayu_platform.shadow_settlement_obligation_events e
    WHERE (e.tenant_id,e.obligation_id,e.event_ordinal,e.event_kind,e.prior_event_sha256,
           e.new_row_version,e.new_continuation_sha256,e.created_at)
        =(p_obligation.tenant_id,p_obligation.obligation_id,2,'FAILED_CLOSED',p_confirmed.event_sha256,
          p_obligation.row_version,p_obligation.continuation_sha256,p_obligation.closed_at);
    SELECT k.* INTO STRICT committed FROM dayu_platform.settlement_knowledge_commits k
    WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,
           k.knowledge_commit_ordinal,k.knowledge_manifest_root_sha256,k.knowledge_commit_sha256,
           k.obligation_id,k.obligation_event_ordinal,k.obligation_event_sha256)
        =(failed.tenant_id,failed.experiment_id,failed.experiment_version,failed.experiment_config_sha256,
          failed.knowledge_commit_ordinal,failed.knowledge_manifest_root_sha256,failed.knowledge_commit_sha256,
          failed.obligation_id,failed.event_ordinal,failed.event_sha256);
    SELECT (x.checkpoint).* INTO STRICT proved
    FROM dayu_platform._read_p09_deadline_terminal_witness_v1(failed,committed) x;
    RETURN proved IS NOT DISTINCT FROM p_current
       AND dayu_platform._read_staged_o15_deadline_before_checkpoint_v1(failed,proved) IS NOT DISTINCT FROM p_delegated;
END;
$body$;

ALTER FUNCTION dayu_platform._is_staged_o28_delegation_deadline_successor_v1(
    dayu_platform.shadow_settlement_obligations,dayu_platform.unit_arm_continuation_checkpoints,
    dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_settlement_obligation_events)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._is_staged_o28_delegation_deadline_successor_v1(
    dayu_platform.shadow_settlement_obligations,dayu_platform.unit_arm_continuation_checkpoints,
    dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_settlement_obligation_events)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

DO $install$
DECLARE
    original pg_catalog.pg_proc%ROWTYPE;
    installed pg_catalog.pg_proc%ROWTYPE;
    body text;
    definition text;
    invalid constant text:='O28_DEADLINE_DELEGATION_INSTALL_SOURCE_INVALID';
    old_condition constant text:=$old$                AND cp.last_effect_kind='SETTLEMENT'
           ) IS NOT TRUE) THEN$old$;
    new_condition constant text:=$new$                AND cp.last_effect_kind='SETTLEMENT'
           ) IS NOT TRUE AND NOT dayu_platform._is_staged_o28_delegation_deadline_successor_v1(
               ob,expected,cp,confirmed)) THEN$new$;
BEGIN
    IF current_user<>session_user OR current_setting('role',true)<>'none'
       OR current_setting('session_replication_role')<>'origin' OR pg_my_temp_schema()<>0
       OR NOT EXISTS (SELECT 1 FROM pg_roles r WHERE r.rolname=session_user AND r.rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
    END IF;
    SELECT p.* INTO STRICT original FROM pg_proc p WHERE p.oid=to_regprocedure(
        'dayu_platform.delegate_settlement_continuation_v1(uuid,uuid,character)');
    IF original.proowner<>'dayu_platform_function_owner'::regrole OR original.prokind<>'f'
       OR original.provolatile<>'v' OR NOT original.prosecdef OR original.proretset
       OR original.prorettype<>'dayu_platform.unit_arm_continuation_checkpoints'::regtype
       OR original.proconfig IS DISTINCT FROM ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']
       OR encode(sha256(convert_to(original.prosrc,'UTF8')),'hex')
           <>'c0343fb622fe839bea0680e680cbfa427bd79ba4393a9af2e8bbc92297a90d11'
       OR EXISTS (SELECT 1 FROM aclexplode(coalesce(original.proacl,acldefault('f',original.proowner))) a
                  WHERE a.grantee<>original.proowner AND NOT
                    (a.grantee='dayu_platform_system_executor'::regrole AND a.privilege_type='EXECUTE' AND NOT a.is_grantable))
       OR NOT has_function_privilege('dayu_platform_system_executor',original.oid,'EXECUTE')
       OR NOT EXISTS (SELECT 1 FROM pg_proc p WHERE p.oid=to_regprocedure(
        'dayu_platform._read_p09_deadline_terminal_witness_v1(dayu_platform.shadow_settlement_obligation_events,dayu_platform.settlement_knowledge_commits)')
          AND p.proowner='dayu_platform_function_owner'::regrole AND p.prokind='f' AND p.provolatile='s'
          AND NOT p.prosecdef AND p.proretset
          AND p.proconfig=ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']
          AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')
              ='14d1ac9a7c520592a8066ac34d6756d37230c3a8ca332a3bba98067086039a99'
          AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                          WHERE a.grantee<>p.proowner)) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    body:=replace(original.prosrc,old_condition,new_condition);
    IF encode(sha256(convert_to(body,'UTF8')),'hex')<>'b8f58fee28fb89541721e50536191f1e72594bf68f2c1b9ed09d76dcb7db8ce5' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    definition:=pg_get_functiondef(original.oid);
    EXECUTE replace(definition,original.prosrc,body);
    SELECT p.* INTO STRICT installed FROM pg_proc p WHERE p.oid=original.oid;
    IF (to_jsonb(installed)-'prosrc') IS DISTINCT FROM (to_jsonb(original)-'prosrc')
       OR installed.prosrc IS DISTINCT FROM body THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
END;
$install$;
