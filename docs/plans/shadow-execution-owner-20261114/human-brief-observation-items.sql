-- P09 observational continuation candidate. Historical Q53/Q85 valuation and Q76
-- evidence retain their time and byte identities. The O42 caller owns the new sample.
CREATE FUNCTION dayu_platform._project_brief_open_observation_v2(
    p_item dayu_platform.human_decision_brief_input_items,
    p_policy_sha character(64),
    p_cut dayu_platform.settlement_knowledge_commits,
    p_observed_at timestamptz
) RETURNS dayu_platform.human_decision_brief_input_items
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET TimeZone='UTC'
AS $body$
DECLARE
    item dayu_platform.human_decision_brief_input_items:=p_item;
    frame jsonb;
    age_us numeric;
    invalid constant text:='BRIEF_OPEN_OBSERVATION_SOURCE_INVALID';
BEGIN
    IF (item.source_kind='OPEN_CONTINUATION'
        AND item.continuation_subtype='PENDING_T1_OBLIGATION'
        AND isfinite(item.oc_observed_as_of_at) AND isfinite(p_observed_at)
        AND p_observed_at>=item.oc_observed_as_of_at
        AND isfinite(p_cut.created_at) AND p_observed_at>=p_cut.created_at
        AND isfinite(item.oc_original_available_at) AND isfinite(item.oc_deadline_at)
        AND item.oc_original_available_at<item.oc_deadline_at
        AND item.oc_recovery_slo_us>=0 AND p_policy_sha IS NOT NULL
        AND item.oc_knowledge_commit_ordinal<=p_cut.knowledge_commit_ordinal) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    age_us:=greatest(0,extract(epoch FROM (p_observed_at-item.oc_original_available_at))*1000000);
    IF age_us>9223372036854775807 OR age_us<>trunc(age_us) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    item.oc_observed_as_of_at:=p_observed_at;
    item.oc_age_us:=age_us::bigint;
    item.oc_overdue:=age_us>item.oc_recovery_slo_us OR p_observed_at>=item.oc_deadline_at;
    frame:=jsonb_build_array(item.tenant_id,item.experiment_id,item.experiment_version,item.experiment_config_sha256,
        item.outcome_snapshot_id,item.outcome_snapshot_version,item.outcome_snapshot_sha256,item.horizon_id,
        dayu_platform.knowledge_timestamp_json_v1(item.cost_cutoff_at)::jsonb,item.cost_set_id,
        item.cost_set_version,item.cost_set_sha256,item.evaluation_version);
    -- The source projection precedes the new Q68 key and final Q72 ordinal.
    item.source_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_STAGED_BRIEF_OPEN_CONTINUATION_SOURCE_V2',
        frame||jsonb_build_array(dayu_platform._outcome_projection_json_v1(to_jsonb(item)
            -ARRAY['source_sha256','input_item_sha256','created_at','input_item_ordinal',
                   'brief_input_id','brief_input_version','brief_input_sha256']),
            p_policy_sha,p_cut.knowledge_commit_ordinal,p_cut.knowledge_manifest_root_sha256,p_cut.knowledge_commit_sha256));
    RETURN item;
EXCEPTION WHEN data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

-- Common time and the retained knowledge prefixes are verified before changing
-- any source row, including when the result has no OPEN members.
CREATE FUNCTION dayu_platform._assert_brief_source_observation_v2(
    p_common dayu_platform.common_outcome_snapshots,p_cut dayu_platform.settlement_knowledge_commits,
    p_observed_at timestamptz
) RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE invalid constant text:='BRIEF_OPEN_OBSERVATION_SOURCE_INVALID';
BEGIN
    IF p_common.tenant_id IS NULL OR p_common.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='BRIEF_SETTLEMENT_CUT_REQUIRES_STABLE_SNAPSHOT';
    END IF;
    IF (isfinite(p_observed_at) AND isfinite(p_common.as_of_at) AND p_observed_at>=p_common.as_of_at
        AND isfinite(p_cut.created_at) AND p_observed_at>=p_cut.created_at
        AND ROW(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256)
           IS NOT DISTINCT FROM ROW(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,
               p_common.experiment_config_sha256)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF EXISTS (
        SELECT 1 FROM (
            SELECT k.created_at,lag(k.created_at) OVER (ORDER BY k.knowledge_commit_ordinal) AS prior_at
            FROM dayu_platform.settlement_knowledge_commits k
            WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256)
                =(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256)
              AND k.knowledge_commit_ordinal<=p_cut.knowledge_commit_ordinal
        ) times
        WHERE NOT isfinite(times.created_at) OR times.created_at>p_observed_at OR times.created_at<times.prior_at
    ) OR EXISTS (
        SELECT 1 FROM dayu_platform.shadow_settlement_obligation_events e
        WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
            =(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256)
          AND e.knowledge_commit_ordinal<=p_cut.knowledge_commit_ordinal
          AND (isfinite(e.created_at) AND isfinite(e.business_effective_at)
               AND e.business_effective_at<=e.created_at AND e.created_at<=p_observed_at) IS NOT TRUE
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
END;
$body$;

CREATE FUNCTION dayu_platform._read_brief_source_items_v2(
    p_common dayu_platform.common_outcome_snapshots,p_cut dayu_platform.settlement_knowledge_commits,
    p_incident dayu_platform.human_decision_safety_incident_commits,p_observed_at timestamptz
) RETURNS SETOF dayu_platform.human_decision_brief_input_items
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    policy_sha character(64);
    item dayu_platform.human_decision_brief_input_items%ROWTYPE;
BEGIN
    PERFORM dayu_platform._assert_brief_source_observation_v2(p_common,p_cut,p_observed_at);
    IF (isfinite(p_incident.created_at) AND p_observed_at>=p_incident.created_at
        AND ROW(p_incident.tenant_id,p_incident.experiment_id,p_incident.experiment_version,p_incident.experiment_config_sha256)
           IS NOT DISTINCT FROM ROW(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,
               p_common.experiment_config_sha256)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BRIEF_OPEN_OBSERVATION_SOURCE_INVALID';
    END IF;
    SELECT p.policy_bytes_sha256 INTO STRICT policy_sha FROM dayu_platform._read_brief_policy_authority_v1(p_common) p;
    -- The V1 union verifies the complete native continuation census. In particular,
    -- old Q56/Q76 relationships and terminal readback are checked before projection.
    FOR item IN SELECT i.* FROM dayu_platform._read_brief_source_items_v1(p_common,p_cut,p_incident) i LOOP
        IF item.source_kind='OPEN_CONTINUATION' THEN
            item:=dayu_platform._project_brief_open_observation_v2(item,policy_sha,p_cut,p_observed_at);
        END IF;
        RETURN NEXT item;
    END LOOP;
END;
$body$;

ALTER FUNCTION dayu_platform._project_brief_open_observation_v2(
    dayu_platform.human_decision_brief_input_items,character,dayu_platform.settlement_knowledge_commits,timestamptz)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._assert_brief_source_observation_v2(
    dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,timestamptz)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_brief_source_items_v2(
    dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,
    dayu_platform.human_decision_safety_incident_commits,timestamptz)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._project_brief_open_observation_v2(
    dayu_platform.human_decision_brief_input_items,character,dayu_platform.settlement_knowledge_commits,timestamptz),
    dayu_platform._assert_brief_source_observation_v2(
        dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,timestamptz),
    dayu_platform._read_brief_source_items_v2(
        dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,
        dayu_platform.human_decision_safety_incident_commits,timestamptz)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
