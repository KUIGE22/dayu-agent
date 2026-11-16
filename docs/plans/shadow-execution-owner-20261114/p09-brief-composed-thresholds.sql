-- 从固定标量读取器派生私有组合入口，保留原读取器各调用方的拒绝行为。
DO $compose$
DECLARE
    predecessor pg_proc%ROWTYPE;
    original text;
    successor text;
    definition text;
    invalid constant text:='P09_SCALAR_THRESHOLD_PREDECESSOR_REQUIRED';
BEGIN
    IF current_user<>session_user OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR pg_my_temp_schema()<>0 OR NOT EXISTS
           (SELECT 1 FROM pg_roles WHERE rolname=session_user AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
    END IF;
    SELECT p.* INTO STRICT predecessor FROM pg_proc p
    WHERE p.oid='dayu_platform._read_brief_threshold_observations_v1(dayu_platform.common_outcome_snapshots)'::regprocedure;
    original:=predecessor.prosrc;
    IF predecessor.proowner<>'dayu_platform_function_owner'::regrole OR predecessor.prosecdef
       OR predecessor.provolatile<>'v'
       OR predecessor.proconfig IS DISTINCT FROM ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']
       OR encode(sha256(convert_to(original,'UTF8')),'hex')<>'bf20e194532d19f9e598689c189c55d6d7688050a2c7a3358aaf492015ac0338'
       OR to_regprocedure('dayu_platform._read_brief_scalar_threshold_observations_v2(dayu_platform.common_outcome_snapshots,boolean)') IS NOT NULL THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    successor:=replace(replace(original,$old$        selector:=rule->'selector';$old$,$new$        selector:=rule->'selector';
        IF p_aggregate_rules_have_separate_reader AND selector->>'kind' IN
            ('COHORT_RATE','PAIR_MEAN_DELTA_PPM','CALIBRATION_METRIC') THEN
            CONTINUE;
        END IF;$new$),
        $old$    SELECT * INTO STRICT policy FROM$old$,$new$    IF p_aggregate_rules_have_separate_reader IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT * INTO STRICT policy FROM$new$);
    definition:=pg_get_functiondef(predecessor.oid);
    IF encode(sha256(convert_to(successor,'UTF8')),'hex')<>'db2cddba6158f0ef5f3e528bbaa9313a5c751fdf08220a5f9e0477afdd6174e8'
       OR length(definition)-length(replace(definition,original,''))<>length(original)
       OR length(definition)-length(replace(definition,'dayu_platform._read_brief_threshold_observations_v1(p_common dayu_platform.common_outcome_snapshots)',''))<>length('dayu_platform._read_brief_threshold_observations_v1(p_common dayu_platform.common_outcome_snapshots)') THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    EXECUTE replace(replace(definition,original,successor),'dayu_platform._read_brief_threshold_observations_v1(p_common dayu_platform.common_outcome_snapshots)',
        'dayu_platform._read_brief_scalar_threshold_observations_v2(p_common dayu_platform.common_outcome_snapshots, p_aggregate_rules_have_separate_reader boolean)');
END;
$compose$;

ALTER FUNCTION dayu_platform._read_brief_scalar_threshold_observations_v2(dayu_platform.common_outcome_snapshots,boolean)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_brief_scalar_threshold_observations_v2(dayu_platform.common_outcome_snapshots,boolean)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
