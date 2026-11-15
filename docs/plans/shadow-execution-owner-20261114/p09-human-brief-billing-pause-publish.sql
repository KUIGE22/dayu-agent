-- 沿用 V5 发布者的事务、锁序、精确重放和原 Q69/Q60 写入。
DO $install$
DECLARE
    prior_publisher pg_proc%ROWTYPE;
    prior_guard pg_proc%ROWTYPE;
    rewritten text;
    invalid constant text:='P09_BILLING_PAUSE_PUBLICATION_PREDECESSOR_REQUIRED';
    prior_dispatch constant text:=
        '        SELECT * INTO STRICT pair FROM dayu_platform._build_p09_recovery_brief_v5(input,NEW.created_at);';
    revised_dispatch constant text:=
$dispatch$
        IF EXISTS (SELECT 1 FROM dayu_platform._p09_first_billing_pause_v6(input)) THEN
            SELECT * INTO STRICT pair FROM dayu_platform._build_p09_billing_pause_brief_v6(input,NEW.created_at);
        ELSE
            SELECT * INTO STRICT pair FROM dayu_platform._build_p09_recovery_brief_v5(input,NEW.created_at);
        END IF;
$dispatch$;
BEGIN
    IF current_user<>session_user OR current_setting('role',true)<>'none'
       OR current_setting('session_replication_role')<>'origin' OR pg_my_temp_schema()<>0
       OR NOT EXISTS (SELECT 1 FROM pg_roles r WHERE r.rolname=session_user AND r.rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
    END IF;
    PERFORM set_config('role','dayu_platform_function_owner',true);
    PERFORM dayu_platform._assert_p09_recovery_profile_v5();
    PERFORM set_config('role','none',true);
    SELECT * INTO STRICT prior_publisher FROM pg_proc
    WHERE oid=to_regprocedure('dayu_platform.persist_p09_recovery_brief_v5(uuid,uuid,bigint,character)');
    SELECT * INTO STRICT prior_guard FROM pg_proc
    WHERE oid=to_regprocedure('dayu_platform._guard_bounded_brief_rows_v1()');
    IF encode(sha256(convert_to(prior_publisher.prosrc,'UTF8')),'hex')
           <>'6c0e21290d6644f7b49a592d978edf9b142a47d12bf31c3e9ed9587e40c614be'
       OR encode(sha256(convert_to(prior_guard.prosrc,'UTF8')),'hex')
           <>'a99511183206c466f618c10f8cde8452d075986afcd643c1b896b45d413966d9'
       OR prior_publisher.prorettype<>'dayu_platform.human_decision_briefs'::regtype
       OR prior_guard.prorettype<>'trigger'::regtype THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    rewritten:=replace(prior_publisher.prosrc,'_build_p09_recovery_brief_v5','_build_p09_billing_pause_brief_v6');
    IF encode(sha256(convert_to(rewritten,'UTF8')),'hex')<>'cfea5853f1cb168fcb737fc890e48596af7b493a0bf17707faab57a8e049a1d2' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    EXECUTE replace(replace(pg_get_functiondef(prior_publisher.oid),prior_publisher.prosrc,rewritten),
        'dayu_platform.persist_p09_recovery_brief_v5(', 'dayu_platform.persist_p09_billing_pause_brief_v6(');

    rewritten:=replace(prior_guard.prosrc,prior_dispatch,trim(both chr(10) from revised_dispatch));
    IF encode(sha256(convert_to(rewritten,'UTF8')),'hex')<>'f4c72d23b673500cc393b9eaf745d98d729797592f3cd6954aebd5709d1490d0' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    EXECUTE replace(pg_get_functiondef(prior_guard.oid),prior_guard.prosrc,rewritten);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
END;
$install$;

ALTER FUNCTION dayu_platform.persist_p09_billing_pause_brief_v6(uuid,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform.persist_p09_billing_pause_brief_v6(uuid,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_p09_brief_registry_reviewer;
GRANT EXECUTE ON FUNCTION dayu_platform.persist_p09_billing_pause_brief_v6(uuid,uuid,bigint,character)
    TO dayu_platform_system_executor;

-- V6 的唯一匹配行由原延迟约束绑定到已写入的 Q60，V5 前缀校验继续生效。
DO $verify$
BEGIN
    PERFORM set_config('role','dayu_platform_function_owner',true);
    PERFORM dayu_platform._assert_p09_billing_pause_profile_v6();
    PERFORM set_config('role','none',true);
END;
$verify$;
