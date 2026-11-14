-- Fresh P09 observation only. Its caller retains the locks through the Q68 CAS.
-- No terminal source is admitted until a reviewed P09 producer is installed.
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

    -- The original capture helpers take Q79 then Q82 and independently
    -- revalidate the exact historical prefixes and current source population.
    settlement_cut:=dayu_platform._capture_brief_settlement_cut_v1(common_outcome);
    incident_cut:=dayu_platform._capture_brief_incident_cut_v1(common_outcome);
    IF EXISTS (
        SELECT 1 FROM dayu_platform._read_brief_settlement_recovery_prefix_v1(common_outcome,settlement_cut) h
        WHERE (h.first_terminal_event).event_ordinal IS NOT NULL
    ) THEN
        -- Clock equality by itself does not attest a P09 terminal author.
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='BRIEF_P09_TERMINAL_CLOCK_AUTHORITY_UNAVAILABLE';
    END IF;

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
