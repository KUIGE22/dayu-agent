-- Derive from exact V1/V2 routines to retain the original Q56, Q85 and source census.
-- V1 entrypoints retain their original bodies and permissions.
DO $install$
DECLARE
    dependency record;
    source pg_proc%ROWTYPE;
    pending_body text;
    continuation_body text;
    source_body text;
    v2_body text;
    terminal_body text;
    suffix constant text:=' LANGUAGE plpgsql VOLATILE SECURITY INVOKER
        SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone=''UTC'' AS %L';
    names constant text[]:=ARRAY[
        'dayu_platform._read_brief_pending_items_v1(dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits)',
        'dayu_platform._read_brief_continuation_items_v1(dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,timestamptz)',
        'dayu_platform._read_brief_source_items_v1(dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,dayu_platform.human_decision_safety_incident_commits)',
        'dayu_platform._read_brief_source_items_v2(dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,dayu_platform.human_decision_safety_incident_commits,timestamptz)',
        'dayu_platform._assert_p09_terminal_history_v1(dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits)'
    ];
    failure_branch constant text:=
$branch$
        IF (terminal_source.event).event_kind='FAILED_CLOSED' THEN
            IF NOT EXISTS (SELECT 1 FROM pg_proc p WHERE p.oid=to_regprocedure(
        'dayu_platform._read_o15_p09_deadline_terminal_clock_v1(dayu_platform.shadow_settlement_obligation_events,dayu_platform.settlement_knowledge_commits)')
        AND p.proowner='dayu_platform_function_owner'::regrole AND p.prokind='f' AND p.provolatile='s'
        AND NOT (p.prosecdef OR p.proretset) AND p.prorettype='boolean'::regtype
        AND p.proconfig=ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']
        AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')='c91d7f80f6b6253ee7a5836dfeafc233a83b330be201677d1417bb76d64d3606'
        AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                        WHERE a.grantee<>p.proowner))
                OR NOT (dayu_platform._read_o15_p09_deadline_terminal_clock_v1(
                    terminal_source.event,terminal_source.knowledge)) IS TRUE THEN
                RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
            END IF;
            CONTINUE;
        END IF;
$branch$;
    invalid constant text:='BRIEF_P09_DEADLINE_DISPATCH_SOURCE_INVALID';
BEGIN
    FOR dependency IN SELECT * FROM (VALUES
        (1,'ca0f17a81487504716c0ece849d246bdfb198430eff878703d9d14990d2e3618'),
        (2,'c31b1ee1bda5d62242618c1656fc7cd7a8207e03f4ea67cddf39c10f7060279b'),
        (3,'3f089099a47d0e73ecbec08d2775ca0cd56255bc69bab5fa10a351818da8e660'),
        (4,'195bdc8ea3ce578ce656a6339f65b68a1b52e7286a76553f4515b29f68a58d09'),
        (5,'043adb5f64e63de9d039d518e52d2efd6f8399f6263a718d4979b6e628ed9d8f')
    ) p(position,body_sha)
    LOOP
        SELECT * INTO STRICT source FROM pg_proc p WHERE p.oid=to_regprocedure(names[dependency.position]);
        IF source.proowner<>'dayu_platform_function_owner'::regrole OR source.prosecdef OR source.prokind<>'f'
           OR source.provolatile IS DISTINCT FROM (CASE WHEN dependency.position=5 THEN 's' ELSE 'v' END)::"char"
           OR source.proconfig IS DISTINCT FROM ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']
           OR encode(sha256(convert_to(source.prosrc,'UTF8')),'hex') IS DISTINCT FROM dependency.body_sha
           OR EXISTS (SELECT 1 FROM aclexplode(coalesce(source.proacl,acldefault('f',source.proowner))) a
                         WHERE a.grantee<>source.proowner) THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL=names[dependency.position];
        END IF;
        CASE dependency.position
            WHEN 1 THEN pending_body:=source.prosrc;
            WHEN 2 THEN continuation_body:=source.prosrc;
            WHEN 3 THEN source_body:=source.prosrc;
            WHEN 4 THEN v2_body:=source.prosrc;
            WHEN 5 THEN terminal_body:=source.prosrc;
        END CASE;
    END LOOP;
    IF NOT EXISTS (SELECT 1 FROM pg_proc p WHERE p.oid=to_regprocedure(
        'dayu_platform._read_o15_p09_deadline_terminal_clock_v1(dayu_platform.shadow_settlement_obligation_events,dayu_platform.settlement_knowledge_commits)')
        AND p.proowner='dayu_platform_function_owner'::regrole AND p.prokind='f' AND p.provolatile='s'
        AND NOT (p.prosecdef OR p.proretset) AND p.prorettype='boolean'::regtype
        AND p.proconfig=ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']
        AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')='c91d7f80f6b6253ee7a5836dfeafc233a83b330be201677d1417bb76d64d3606'
        AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                        WHERE a.grantee<>p.proowner)) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;

    pending_body:=replace(pending_body,
        'x WHERE x.is_open LOOP','x WHERE x.is_open AND (x.obligation_event).event_kind<>''FAILED_CLOSED'' LOOP');
    continuation_body:=replace(continuation_body,
        'SELECT coalesce(array_agg(projection),pending_items) INTO pending_items'||chr(10)
        ||'        FROM dayu_platform._read_brief_pending_items_v1(common,p_cut) projection;',
        'SELECT coalesce(array_agg(projection.item),pending_items) INTO pending_items
        FROM (
            SELECT p AS item FROM dayu_platform._read_brief_nonfailed_pending_items_v2(common,p_cut) p
            UNION ALL
            SELECT p AS item FROM dayu_platform._read_brief_failed_deadline_items_v2(common,p_cut,p_observation_clock) p
        ) projection;');
    continuation_body:=replace(continuation_body,
        $before$              AND u.eligible_observed_checkpoint_state='SETTLEMENT_DELEGATED'$before$,
        $after$              AND (u.eligible_observed_checkpoint_state='SETTLEMENT_DELEGATED'
                   OR (u.itt_state,u.missing_reason,u.eligible_observed_checkpoint_state)
                       =('EXECUTION_FAILED','SETTLEMENT_DEADLINE_EXCEEDED','FAILED_CLOSED'))$after$);
    continuation_body:=replace(continuation_body,$before$        IF member.eligible_observed_checkpoint_state='FAILED_CLOSED' THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='BRIEF_CONTINUATION_INCIDENT_SOURCE_UNAVAILABLE';
        END IF;$before$,$after$        IF member.eligible_observed_checkpoint_state='FAILED_CLOSED' THEN
            SELECT i.* INTO STRICT pending_item FROM unnest(pending_items) i
            WHERE (i.continuation_subtype,i.oc_arm_id,i.oc_arm_code,i.oc_unit_id,i.oc_unit_version,i.oc_unit_sha256,
                   i.oc_checkpoint_observation_receipt_id,i.oc_checkpoint_observation_receipt_version,
                   i.oc_checkpoint_observation_receipt_sha256)
                =('FAILED_CLOSED_OBLIGATION',member.arm_id,member.arm_code,member.unit_id,member.unit_version,
                  member.unit_sha256,member.eligible_observation_receipt_id,member.eligible_observation_receipt_version,
                  member.eligible_observation_receipt_sha256);
            matched_pending:=matched_pending+1;
            RETURN NEXT pending_item;
            CONTINUE;
        END IF;$after$);
    IF encode(sha256(convert_to(continuation_body,'UTF8')),'hex')<>'401a414d4b66339db513e3667e57a4df6d0c83dd9383c49b08b7fb906acfb378' THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    source_body:=replace(source_body,'_read_brief_continuation_items_v1(common,settlement,common.as_of_at)',
        '_read_brief_deadline_continuation_items_v2(common,settlement,common.as_of_at,observation_clock)');
    v2_body:=replace(v2_body,'_read_brief_source_items_v1(p_common,p_cut,p_incident)',
        '_read_p09_brief_deadline_source_v2(p_common,p_cut,p_incident,p_observed_at)');
    v2_body:=replace(v2_body,'IF item.source_kind=''OPEN_CONTINUATION'' THEN',
        'IF item.source_kind=''OPEN_CONTINUATION'' AND item.continuation_subtype<>''FAILED_CLOSED_OBLIGATION'' THEN');
    terminal_body:=replace(terminal_body,'        IF verifier IS NULL THEN'||chr(10)||'            SELECT p.oid INTO verifier',
        failure_branch||'        IF verifier IS NULL THEN'||chr(10)||'            SELECT p.oid INTO verifier');

    EXECUTE format('CREATE FUNCTION dayu_platform._read_brief_nonfailed_pending_items_v2(
        p_common dayu_platform.common_outcome_snapshots,p_cut dayu_platform.settlement_knowledge_commits
    ) RETURNS SETOF dayu_platform.human_decision_brief_input_items'||suffix,pending_body);
    EXECUTE format('CREATE FUNCTION dayu_platform._read_brief_deadline_continuation_items_v2(
        p_common dayu_platform.common_outcome_snapshots,p_cut dayu_platform.settlement_knowledge_commits,
        p_observed_at timestamptz,p_observation_clock timestamptz
    ) RETURNS SETOF dayu_platform.human_decision_brief_input_items'||suffix,continuation_body);
    EXECUTE format('CREATE FUNCTION dayu_platform._read_brief_deadline_source_derivative_v2(
        common dayu_platform.common_outcome_snapshots,settlement dayu_platform.settlement_knowledge_commits,
        incident dayu_platform.human_decision_safety_incident_commits,observation_clock timestamptz
    ) RETURNS SETOF dayu_platform.human_decision_brief_input_items LANGUAGE sql VOLATILE SECURITY INVOKER
    SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone=''UTC'' AS %L',source_body);
    EXECUTE format('CREATE OR REPLACE FUNCTION dayu_platform._read_brief_source_items_v2(
        p_common dayu_platform.common_outcome_snapshots,p_cut dayu_platform.settlement_knowledge_commits,
        p_incident dayu_platform.human_decision_safety_incident_commits,p_observed_at timestamptz
    ) RETURNS SETOF dayu_platform.human_decision_brief_input_items'||suffix,v2_body);
    EXECUTE format('CREATE OR REPLACE FUNCTION dayu_platform._assert_p09_terminal_history_v1(
        p_common dayu_platform.common_outcome_snapshots,p_cut dayu_platform.settlement_knowledge_commits
    ) RETURNS void LANGUAGE plpgsql STABLE SECURITY INVOKER
       SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone=''UTC'' AS %L',terminal_body);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
END;
$install$;

CREATE FUNCTION dayu_platform._read_p09_brief_deadline_source_v2(
    p_common dayu_platform.common_outcome_snapshots,p_cut dayu_platform.settlement_knowledge_commits,
    p_incident dayu_platform.human_decision_safety_incident_commits,p_observed_at timestamptz
) RETURNS SETOF dayu_platform.human_decision_brief_input_items
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
BEGIN
    IF EXISTS (SELECT 1 FROM dayu_platform.shadow_settlement_obligation_events e
        WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
            =(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256)
          AND e.knowledge_commit_ordinal<=p_cut.knowledge_commit_ordinal AND e.event_kind='FAILED_CLOSED') THEN
        RETURN QUERY SELECT i.* FROM dayu_platform._read_brief_deadline_source_derivative_v2(
            p_common,p_cut,p_incident,p_observed_at) i;
    ELSE
        RETURN QUERY SELECT i.* FROM dayu_platform._read_brief_source_items_v1(p_common,p_cut,p_incident) i;
    END IF;
END;
$body$;

ALTER FUNCTION dayu_platform._read_brief_nonfailed_pending_items_v2(
    dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_brief_deadline_continuation_items_v2(
    dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,timestamptz,timestamptz)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_brief_deadline_source_derivative_v2(
    dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,
    dayu_platform.human_decision_safety_incident_commits,timestamptz) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_p09_brief_deadline_source_v2(
    dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,
    dayu_platform.human_decision_safety_incident_commits,timestamptz) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_brief_nonfailed_pending_items_v2(
    dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits),
    dayu_platform._read_brief_deadline_continuation_items_v2(
        dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,timestamptz,timestamptz),
    dayu_platform._read_brief_deadline_source_derivative_v2(
        dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,
        dayu_platform.human_decision_safety_incident_commits,timestamptz),
    dayu_platform._read_p09_brief_deadline_source_v2(
        dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,
        dayu_platform.human_decision_safety_incident_commits,timestamptz)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
