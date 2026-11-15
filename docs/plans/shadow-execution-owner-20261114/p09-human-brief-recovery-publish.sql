-- 独立审核的 P09 恢复结论沿用原 Q69/Q60、锁序、原子提交及读取入口。
CREATE FUNCTION dayu_platform.persist_p09_recovery_brief_v5(
    p_tenant uuid,p_input uuid,p_version bigint,p_hash character(64)
) RETURNS dayu_platform.human_decision_briefs
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    input dayu_platform.human_decision_brief_inputs%ROWTYPE;
    wanted record;
    kept dayu_platform.human_decision_briefs%ROWTYPE;
    traces dayu_platform.human_decision_brief_precedence_traces[];
    invalid constant text:='BOUNDED_BRIEF_PAIR_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='BOUNDED_BRIEF_REQUIRES_REPEATABLE_READ';
    END IF;
    input:=dayu_platform._lock_eligible_brief_pause_input_v2(p_tenant,p_input,p_version,p_hash);
    SELECT b.* INTO kept FROM dayu_platform.human_decision_briefs b
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version)=(p_tenant,p_input,p_version);
    SELECT array_agg(t ORDER BY t.precedence_ordinal) INTO traces FROM dayu_platform.human_decision_brief_precedence_traces t
    WHERE (t.tenant_id,t.brief_input_id,t.brief_input_version)=(p_tenant,p_input,p_version);
    SELECT * INTO STRICT wanted FROM dayu_platform._build_p09_recovery_brief_v5(
        input,coalesce(kept.created_at,clock_timestamp()));
    IF kept.brief_id IS NULL AND traces IS NULL THEN
        INSERT INTO dayu_platform.human_decision_brief_precedence_traces
            SELECT t.* FROM unnest(wanted.traces) t ORDER BY t.precedence_ordinal;
        INSERT INTO dayu_platform.human_decision_briefs SELECT ((wanted.brief)).* RETURNING * INTO STRICT kept;
        SELECT array_agg(t ORDER BY t.precedence_ordinal) INTO traces FROM dayu_platform.human_decision_brief_precedence_traces t
        WHERE (t.tenant_id,t.brief_input_id,t.brief_input_version)=(p_tenant,p_input,p_version);
    END IF;
    IF kept IS DISTINCT FROM wanted.brief OR traces IS DISTINCT FROM wanted.traces THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN kept;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN serialization_failure OR deadlock_detected OR unique_violation THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='BOUNDED_BRIEF_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform.persist_p09_recovery_brief_v5(uuid,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform.persist_p09_recovery_brief_v5(uuid,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_p09_brief_registry_reviewer;
GRANT EXECUTE ON FUNCTION dayu_platform.persist_p09_recovery_brief_v5(uuid,uuid,bigint,character)
    TO dayu_platform_system_executor;

-- 原 V4 触发器仍绑定相同函数 OID。只接续已经核对的目录和函数体。
DO $install$
DECLARE
    before_row pg_proc%ROWTYPE;
    at_commit pg_proc%ROWTYPE;
    rewritten text;
    invalid constant text:='P09_RECOVERY_PUBLICATION_PREDECESSOR_REQUIRED';
    before_old constant text:='    IF input.brief_input_version=2 THEN';
    before_new constant text:=
$before$
    IF input.brief_input_version=2 AND input.safety_incident_item_count=0
       AND input.open_continuation_item_count>0 THEN
        input:=dayu_platform._lock_eligible_brief_pause_input_v2(
            NEW.tenant_id,NEW.brief_input_id,NEW.brief_input_version,NEW.brief_input_sha256);
        SELECT * INTO STRICT pair FROM dayu_platform._build_p09_recovery_brief_v5(input,NEW.created_at);
        IF (TG_TABLE_NAME='human_decision_brief_precedence_traces' AND EXISTS (
            SELECT 1 FROM unnest(pair.traces) t WHERE to_jsonb(NEW)=to_jsonb(t)
        )) OR (TG_TABLE_NAME='human_decision_briefs' AND to_jsonb(NEW)=to_jsonb(pair.brief)) THEN
            RETURN NEW;
        END IF;
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
$before$;
    after_old constant text:='BEGIN'||chr(10)||'    IF NOT EXISTS';
    after_new constant text:=
$after$
DECLARE
    brief dayu_platform.human_decision_briefs%ROWTYPE;
    prefix dayu_platform.human_decision_brief_precedence_traces[];
BEGIN
    SELECT b.* INTO brief FROM dayu_platform.human_decision_briefs b
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version,b.brief_input_sha256)
        =(NEW.tenant_id,NEW.brief_input_id,NEW.brief_input_version,NEW.brief_input_sha256)
      AND b.algorithm_version=5;
    IF FOUND THEN
        SELECT array_agg(t ORDER BY t.precedence_ordinal) INTO prefix
        FROM dayu_platform.human_decision_brief_precedence_traces t
        WHERE (t.tenant_id,t.brief_input_id,t.brief_input_version,t.brief_input_sha256)
            =(NEW.tenant_id,NEW.brief_input_id,NEW.brief_input_version,NEW.brief_input_sha256);
        IF (cardinality(prefix)=2
            AND ((prefix[1]).precedence_ordinal,(prefix[1]).condition_code,(prefix[1]).matched)
                =(0,'PAUSE_SAFETY_OR_INTEGRITY',false)
            AND ((prefix[2]).precedence_ordinal,(prefix[2]).condition_code,(prefix[2]).matched,(prefix[2]).trace_sha256)
                =(brief.matched_precedence_ordinal,'CONTINUE_OPEN_OR_SAMPLE',true,brief.matched_trace_sha256)
            AND brief.matched_precedence_ordinal=1
            AND (NEW IS NOT DISTINCT FROM prefix[1] OR NEW IS NOT DISTINCT FROM prefix[2])) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BOUNDED_BRIEF_PAIR_INVALID';
        END IF;
        RETURN NULL;
    END IF;
$after$;
BEGIN
    IF current_user<>session_user OR current_setting('role',true)<>'none'
       OR current_setting('session_replication_role')<>'origin' OR pg_my_temp_schema()<>0
       OR NOT EXISTS (SELECT 1 FROM pg_roles r WHERE r.rolname=session_user AND r.rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE=invalid;
    END IF;
    SELECT * INTO STRICT before_row FROM pg_proc WHERE oid=to_regprocedure('dayu_platform._guard_bounded_brief_rows_v1()');
    SELECT * INTO STRICT at_commit FROM pg_proc WHERE oid=to_regprocedure('dayu_platform._require_bounded_brief_pair_v1()');
    IF EXISTS (
        SELECT 1 FROM (VALUES
            (before_row,false,ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC'],
             'f4fbcccab1d2c94a3c0a0682d74fd1af27758f03dd48b0b649d2ae16c95bc46e'),
            (at_commit,true,ARRAY['search_path=pg_catalog, pg_temp','row_security=on'],
             'f97f4709bf53aca29d8357e4b4aabd7c91d8f52dc791ee124aec1918563f6dd6')
        ) source(routine,definer,config,hash)
        WHERE (source.routine).proowner<>'dayu_platform_function_owner'::regrole
           OR (source.routine).prosecdef IS DISTINCT FROM source.definer
           OR (source.routine).provolatile<>'v' OR (source.routine).prorettype<>'trigger'::regtype
           OR (source.routine).proconfig IS DISTINCT FROM source.config
           OR encode(sha256(convert_to((source.routine).prosrc,'UTF8')),'hex') IS DISTINCT FROM source.hash
           OR EXISTS (SELECT 1 FROM aclexplode(coalesce((source.routine).proacl,acldefault('f',(source.routine).proowner))) a
                      WHERE a.grantee<>(source.routine).proowner)
    ) OR (SELECT count(*) FROM pg_trigger t WHERE t.tgfoid=before_row.oid AND t.tgtype=31 AND NOT t.tgisinternal
           AND t.tgname='guard_bounded_brief_row_v1' AND t.tgenabled='A' AND t.tgnargs=0 AND t.tgqual IS NULL
           AND t.tgrelid IN ('dayu_platform.human_decision_briefs'::regclass,
                             'dayu_platform.human_decision_brief_precedence_traces'::regclass))<>2
       OR NOT EXISTS (SELECT 1 FROM pg_trigger t
           WHERE t.tgfoid=at_commit.oid AND t.tgname='require_bounded_brief_pair_v1'
             AND t.tgrelid='dayu_platform.human_decision_brief_precedence_traces'::regclass
             AND t.tgenabled='A' AND t.tgtype=5 AND t.tgconstraint<>0 AND t.tgdeferrable AND t.tginitdeferred
             AND NOT t.tgisinternal AND t.tgnargs=0 AND t.tgqual IS NULL) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    rewritten:=replace(before_row.prosrc,before_old,before_new||before_old);
    IF encode(sha256(convert_to(rewritten,'UTF8')),'hex')<>'a99511183206c466f618c10f8cde8452d075986afcd643c1b896b45d413966d9' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    EXECUTE replace(pg_get_functiondef(before_row.oid),before_row.prosrc,rewritten);

    rewritten:=replace(at_commit.prosrc,after_old,after_new||'    IF NOT EXISTS');
    IF encode(sha256(convert_to(rewritten,'UTF8')),'hex')<>'104da41ae3fd88dc56f0ad806023d829cb97626222a7c223fd8af19b172c8aa3' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    EXECUTE replace(pg_get_functiondef(at_commit.oid),at_commit.prosrc,rewritten);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
END;
$install$;
