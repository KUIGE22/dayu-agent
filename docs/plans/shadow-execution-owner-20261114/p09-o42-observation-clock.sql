-- Fresh P09 observation only. Its caller retains the locks through the Q68 CAS.
-- Terminal rows require the exact separately installed native producer verifier.
CREATE FUNCTION dayu_platform._assert_p09_terminal_history_v1(
    p_common dayu_platform.common_outcome_snapshots,p_cut dayu_platform.settlement_knowledge_commits
) RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $terminal$
DECLARE
    invalid constant text:='BRIEF_P09_TERMINAL_CLOCK_AUTHORITY_UNAVAILABLE';
    terminal_source record;
    verifier oid;
BEGIN
    IF p_common.tenant_id IS NULL OR p_common.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF (p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256)
        IS DISTINCT FROM (p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BRIEF_P09_OBSERVATION_SOURCE_INVALID';
    END IF;
    FOR terminal_source IN
        SELECT e AS event,k AS knowledge FROM dayu_platform.shadow_settlement_obligation_events e
        LEFT JOIN dayu_platform.settlement_knowledge_commits k
          ON (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,
              k.knowledge_commit_ordinal,k.knowledge_manifest_root_sha256,k.knowledge_commit_sha256,
              k.obligation_id,k.obligation_event_ordinal,k.obligation_event_sha256)
            =(e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,
              e.knowledge_commit_ordinal,e.knowledge_manifest_root_sha256,e.knowledge_commit_sha256,
              e.obligation_id,e.event_ordinal,e.event_sha256)
        WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
            =(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256)
          AND e.knowledge_commit_ordinal<=p_cut.knowledge_commit_ordinal
          AND e.event_kind IN ('SETTLED','FAILED_CLOSED','REVERSED')
        ORDER BY e.knowledge_commit_ordinal
    LOOP
        IF verifier IS NULL THEN
            SELECT p.oid INTO verifier FROM pg_proc p
            WHERE p.oid=to_regprocedure('dayu_platform._read_o15_p09_terminal_clock_v2(dayu_platform.shadow_settlement_obligation_events,dayu_platform.settlement_knowledge_commits)')
              AND p.proowner='dayu_platform_function_owner'::regrole AND p.prokind='f' AND p.provolatile='s'
              AND NOT (p.prosecdef OR p.proretset) AND p.prorettype='boolean'::regtype
              AND p.proconfig=ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']
              AND NOT EXISTS (SELECT 1 FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                              WHERE a.grantee<>p.proowner)
              AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')
                ='665fbdc34b1b3e5a23f254c846802f0c65e8fa387a2440b72bc7369004b6dfb4';
            IF verifier IS NULL THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid; END IF;
        END IF;
        IF NOT (dayu_platform._read_o15_p09_terminal_clock_v2(terminal_source.event,terminal_source.knowledge)) IS TRUE THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
        END IF;
    END LOOP;
END;
$terminal$;

ALTER FUNCTION dayu_platform._assert_p09_terminal_history_v1(
    dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._assert_p09_terminal_history_v1(
    dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE FUNCTION dayu_platform._capture_brief_p09_observation_v2(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character,
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_sha character
) RETURNS TABLE(common_outcome dayu_platform.common_outcome_snapshots,
    settlement_cut dayu_platform.settlement_knowledge_commits,
    incident_cut dayu_platform.human_decision_safety_incident_commits,observation_at timestamptz)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    experiment dayu_platform.quant_experiments%ROWTYPE;
    bounded record;
    latest_incident_at timestamptz;
    latest_incident_commit_at timestamptz;
    invalid constant text:='BRIEF_P09_OBSERVATION_SOURCE_INVALID';
BEGIN
    IF p_tenant IS NULL OR p_tenant::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='BRIEF_P09_OBSERVATION_REQUIRES_REPEATABLE_READ';
    END IF;

    -- Same lock order as O33 and the original O42: Q09, Q10, Q53, then Q70.
    PERFORM 1 FROM dayu_platform.quant_policy_snapshots p
    JOIN dayu_platform.quant_experiments e USING
        (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha)
      AND p.state='SEALED' FOR SHARE OF p;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    SELECT e.* INTO STRICT experiment FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha)
      AND e.state IN ('FROZEN','EVALUATED') FOR UPDATE;
    SELECT s.* INTO STRICT common_outcome FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_snapshot,p_snapshot_version,p_snapshot_sha)
      AND (s.snapshot_state,s.row_version,s.cost_set_state)=('SEALED',2,'SEALED')
      AND (s.policy_snapshot_id,s.policy_snapshot_version,s.policy_snapshot_sha256,s.horizon_id,
           s.materialized_unit_count,s.materialized_unit_manifest_root_sha256)
        =(experiment.policy_snapshot_id,experiment.policy_snapshot_version,experiment.policy_snapshot_sha256,experiment.horizon_id,
          experiment.frozen_materialized_unit_count,experiment.frozen_materialized_unit_manifest_root_sha256)
      AND isfinite(s.as_of_at) AND isfinite(s.cut_sealed_at) AND isfinite(s.sealed_at)
      AND s.as_of_at<=s.cut_sealed_at AND s.cut_sealed_at<=s.sealed_at
    FOR UPDATE;
    PERFORM 1 FROM dayu_platform.model_cost_sets c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
           c.horizon_id,c.cost_cutoff_at,c.cost_set_id,c.cost_set_version,c.cost_set_sha256,c.evaluation_version)
        =(common_outcome.tenant_id,common_outcome.experiment_id,common_outcome.experiment_version,
          common_outcome.experiment_config_sha256,common_outcome.horizon_id,common_outcome.cost_cutoff_at,
          common_outcome.cost_set_id,common_outcome.cost_set_version,common_outcome.cost_set_sha256,
          common_outcome.evaluation_version)
      AND (c.state,c.row_version)=('SEALED',1) AND isfinite(c.sealed_at)
      AND c.sealed_at<=common_outcome.cut_sealed_at FOR SHARE;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    PERFORM 1 FROM dayu_platform._read_brief_policy_authority_v1(common_outcome);

    -- Lock the two indexed heads and check the reviewed limits before either
    -- original validator can enumerate the retained knowledge prefixes.
    SELECT * INTO STRICT bounded FROM dayu_platform._lock_brief_p09_capacity_heads_v1(common_outcome);
    settlement_cut:=dayu_platform._capture_brief_settlement_cut_v1(common_outcome);
    incident_cut:=dayu_platform._capture_brief_incident_cut_v1(common_outcome);
    IF (settlement_cut,incident_cut) IS DISTINCT FROM (bounded.settlement_cut,bounded.incident_cut) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM 1 FROM dayu_platform._read_brief_settlement_recovery_prefix_v1(common_outcome,settlement_cut);
    PERFORM dayu_platform._assert_p09_terminal_history_v1(common_outcome,settlement_cut);

    SELECT max(k.created_at) INTO STRICT latest_incident_commit_at
    FROM dayu_platform.human_decision_safety_incident_commits k
    WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256)
        =(incident_cut.tenant_id,incident_cut.experiment_id,incident_cut.experiment_version,incident_cut.experiment_config_sha256)
      AND k.incident_commit_ordinal<=incident_cut.incident_commit_ordinal;
    SELECT max(greatest(r.created_at,r.observed_at)) INTO STRICT latest_incident_at
    FROM dayu_platform.human_decision_safety_incident_receipts r
    WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256)
        =(incident_cut.tenant_id,incident_cut.experiment_id,incident_cut.experiment_version,incident_cut.experiment_config_sha256)
      AND r.incident_commit_ordinal<=incident_cut.incident_commit_ordinal;

    -- The recovery prefix proves Q75.created_at equals Q78.created_at and that
    -- those instants are nondecreasing. The last Q78 bounds every such row.
    observation_at:=pg_catalog.clock_timestamp();
    IF (isfinite(observation_at) AND observation_at>=greatest(
        common_outcome.as_of_at,common_outcome.sealed_at,settlement_cut.created_at,
        latest_incident_commit_at,latest_incident_at)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BRIEF_P09_OBSERVATION_CLOCK_INVALID';
    END IF;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._capture_brief_p09_observation_v2(uuid,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._capture_brief_p09_observation_v2(uuid,uuid,bigint,character,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
