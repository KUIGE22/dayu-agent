-- A staged read-only witness for a proven ordinal-zero pause. The external
-- gate registry and full Q69/Q60 generation remain separate requirements.
CREATE FUNCTION dayu_platform._derive_proven_brief_pause_trace_v1(
    p_brief dayu_platform.human_decision_brief_inputs
) RETURNS dayu_platform.human_decision_brief_precedence_traces
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    brief dayu_platform.human_decision_brief_inputs%ROWTYPE;
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    incident dayu_platform.human_decision_safety_incident_commits%ROWTYPE;
    settlement dayu_platform.settlement_knowledge_commits%ROWTYPE;
    item dayu_platform.human_decision_brief_input_items%ROWTYPE;
    witness dayu_platform.human_decision_brief_input_items%ROWTYPE;
    trace dayu_platform.human_decision_brief_precedence_traces%ROWTYPE;
    policy record;
    threshold record;
    items dayu_platform.human_decision_brief_input_items[];
    frame jsonb;
    cuts jsonb;
    manifest jsonb;
    counts integer[];
    first_incident boolean;
    kinds constant text[]:=ARRAY['PORTFOLIO_OUTCOME','UNIT_OUTCOME','PAIR_COMPARISON','CALIBRATION',
        'COST_SET','CONTINUATION_INCIDENT','OPEN_CONTINUATION','POLICY_SNAPSHOT','ASSESSMENT_CLAIM',
        'SAFETY_INCIDENT','BILLING_STATUS'];
    lifecycle_fields constant text[]:=ARRAY['brief_input_id','brief_input_version','brief_input_sha256',
        'input_item_ordinal','input_item_sha256','created_at'];
    invalid constant text:='BRIEF_PAUSE_TRACE_AUTHORITY_INVALID';
    unavailable constant text:='BRIEF_PAUSE_TRACE_UNPROVEN';
BEGIN
    IF p_brief.tenant_id IS NULL OR p_brief.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation') NOT IN ('repeatable read','serializable') THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='OUTCOME_BRIEF_REQUIRES_STABLE_SNAPSHOT';
    END IF;
    SELECT b.* INTO STRICT brief FROM dayu_platform.human_decision_brief_inputs b
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version)
        =(p_brief.tenant_id,p_brief.brief_input_id,p_brief.brief_input_version)
      AND (b.state,b.row_version)=('SEALED',1) AND isfinite(b.sealed_at) AND b.sealed_at>=b.created_at;
    IF brief IS DISTINCT FROM p_brief THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(brief.tenant_id,brief.experiment_id,brief.experiment_version,brief.experiment_config_sha256,
          brief.outcome_snapshot_id,brief.outcome_snapshot_version,brief.outcome_snapshot_sha256);
    SELECT * INTO STRICT policy FROM dayu_platform._read_brief_policy_authority_v1(common);
    SELECT c.* INTO STRICT incident FROM dayu_platform.human_decision_safety_incident_commits c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,c.incident_commit_ordinal,
           c.incident_manifest_root_sha256,c.incident_commit_sha256)
        =(brief.tenant_id,brief.experiment_id,brief.experiment_version,brief.experiment_config_sha256,
          brief.incident_commit_ordinal,brief.incident_manifest_root_sha256,brief.incident_commit_sha256);
    frame:=jsonb_build_array(common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256,
        common.outcome_snapshot_id,common.outcome_snapshot_version,common.outcome_snapshot_sha256,common.horizon_id,
        dayu_platform.knowledge_timestamp_json_v1(common.cost_cutoff_at)::jsonb,
        common.cost_set_id,common.cost_set_version,common.cost_set_sha256,common.evaluation_version);
    cuts:=jsonb_build_array(dayu_platform.knowledge_timestamp_json_v1(common.as_of_at)::jsonb,
        brief.knowledge_commit_ordinal,brief.knowledge_manifest_root_sha256,brief.knowledge_commit_sha256,
        brief.incident_commit_ordinal,brief.incident_manifest_root_sha256,brief.incident_commit_sha256);
    SELECT array_agg(i ORDER BY i.input_item_ordinal),
           jsonb_agg(jsonb_build_array(i.input_item_ordinal,i.source_kind,i.input_item_sha256)
               ORDER BY i.input_item_ordinal)
      INTO items,manifest FROM dayu_platform.human_decision_brief_input_items i
    WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version)
        =(brief.tenant_id,brief.brief_input_id,brief.brief_input_version);
    SELECT array_agg((SELECT count(*)::integer FROM unnest(items) i WHERE i.source_kind=k.kind) ORDER BY k.ordinal)
    INTO counts FROM unnest(kinds) WITH ORDINALITY k(kind,ordinal);
    IF cardinality(items) IS DISTINCT FROM brief.expected_item_count
       OR counts IS DISTINCT FROM ARRAY[brief.portfolio_outcome_item_count,brief.unit_outcome_item_count,
            brief.pair_delta_item_count,brief.calibration_item_count,brief.cost_set_item_count,
            brief.continuation_incident_item_count,brief.open_continuation_item_count,brief.policy_snapshot_item_count,
            brief.assessment_claim_item_count,brief.safety_incident_item_count,brief.billing_status_item_count]
       OR brief.safety_incident_item_count IS DISTINCT FROM incident.incident_commit_ordinal
       OR (brief.brief_input_id,brief.brief_input_version,brief.settlement_observation_cutoff_at)
            IS DISTINCT FROM (dayu_platform._economic_uuid_v1_internal(convert_to(
                dayu_platform._outcome_cut_hash_v1('DAYU_BRIEF_INPUT_ID_V1',frame)::text,'UTF8')),1::bigint,common.as_of_at)
       OR brief.created_at<greatest(common.sealed_at,incident.created_at)
       OR brief.brief_input_sha256 IS DISTINCT FROM dayu_platform._outcome_cut_hash_v1('DAYU_BRIEF_INPUT_V1',
            frame||jsonb_build_array(policy.policy_bytes_sha256,dayu_platform._outcome_projection_json_v1(
                to_jsonb(brief)-ARRAY['brief_input_sha256','state','row_version','sealed_at'])))
       OR brief.item_manifest_root_sha256 IS DISTINCT FROM dayu_platform._outcome_cut_hash_v1('DAYU_BRIEF_INPUT_MANIFEST_V1',
            frame||jsonb_build_array(cuts,policy.policy_bytes_sha256,manifest))
       OR EXISTS (
            SELECT 1 FROM unnest(items) i
            WHERE i.input_item_sha256 IS DISTINCT FROM dayu_platform._outcome_cut_hash_v1('DAYU_BRIEF_INPUT_ITEM_V1',
                frame||jsonb_build_array(cuts,dayu_platform._outcome_projection_json_v1(
                    to_jsonb(i)-ARRAY['brief_input_sha256','input_item_sha256'])))
       ) OR EXISTS (
            SELECT 1 FROM (SELECT i.input_item_ordinal,
                row_number() OVER (ORDER BY array_position(kinds,i.source_kind::text),i.source_sha256 COLLATE "C")-1 AS ordinal
                FROM unnest(items) i) ordered WHERE ordered.input_item_ordinal<>ordered.ordinal
       ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- Rebuild the retained safety population by its immutable Q81 cut, even
    -- when an incident predicate has already matched. A newer Q82 is irrelevant.
    IF EXISTS (
        WITH expected AS MATERIALIZED (
            SELECT to_jsonb(x)-lifecycle_fields AS doc
            FROM dayu_platform._read_brief_safety_incident_items_v1(common,incident) x
        ), kept AS MATERIALIZED (
            SELECT to_jsonb(i)-lifecycle_fields AS doc FROM unnest(items) i WHERE i.source_kind='SAFETY_INCIDENT'
        )
        (SELECT * FROM expected EXCEPT ALL SELECT * FROM kept)
        UNION ALL (SELECT * FROM kept EXCEPT ALL SELECT * FROM expected)
    ) THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;

    SELECT i.* INTO witness FROM unnest(items) i WHERE i.source_kind='SAFETY_INCIDENT'
        ORDER BY i.input_item_ordinal LIMIT 1;
    first_incident:=FOUND;
    trace:=jsonb_populate_record(trace,to_jsonb(brief));
    trace.precedence_ordinal:=0;
    trace.condition_code:='PAUSE_SAFETY_OR_INTEGRITY';
    trace.matched:=true;
    trace.created_at:=brief.sealed_at;
    IF first_incident THEN
        trace.incident_id:=witness.si_incident_id;
        trace.incident_version:=witness.si_incident_version;
        trace.incident_kind:=witness.si_incident_kind;
        trace.incident_state:=witness.si_incident_state;
        trace.incident_commit_ordinal:=witness.si_incident_commit_ordinal;
        trace.incident_manifest_root_sha256:=witness.si_incident_manifest_root_sha256;
        trace.incident_commit_sha256:=witness.si_incident_commit_sha256;
        trace.incident_sha256:=witness.si_incident_sha256;
        trace.observed_value_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
            'cause','SAFETY_INCIDENT','incident_id',trace.incident_id,'incident_version',trace.incident_version,
            'incident_kind',trace.incident_kind,'incident_sha256',trace.incident_sha256),1);
        trace.threshold_value_bytes:=dayu_platform.encode_pg_retained_json_value_v1(
            json_build_object('incident_state','OPEN'),1);
    ELSE
        -- Without proven absence of all earlier causes, there is no single
        -- threshold witness. This is a narrow empty-billing/continuation lane.
        IF (policy.brief_policy_body->'security_audit_receipt_required'='false'::jsonb
            AND policy.brief_policy_body->'required_external_gate_codes'='[]'::jsonb
            AND brief.knowledge_commit_ordinal=0 AND brief.open_continuation_item_count=0
            AND brief.continuation_incident_item_count=0 AND brief.billing_status_item_count=0) IS NOT TRUE
            OR EXISTS (
                SELECT 1 FROM dayu_platform._read_brief_billing_items_v1(
                    common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256,
                    common.outcome_snapshot_id,common.outcome_snapshot_version,common.outcome_snapshot_sha256)
            ) THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=unavailable; END IF;
        SELECT k.* INTO STRICT settlement FROM dayu_platform.settlement_knowledge_commits k
        WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,k.knowledge_commit_ordinal,
               k.knowledge_manifest_root_sha256,k.knowledge_commit_sha256)
            =(brief.tenant_id,brief.experiment_id,brief.experiment_version,brief.experiment_config_sha256,
              brief.knowledge_commit_ordinal,brief.knowledge_manifest_root_sha256,brief.knowledge_commit_sha256);
        IF brief.created_at<settlement.created_at OR EXISTS (
            SELECT 1 FROM dayu_platform._read_brief_settlement_cut_v1(common,settlement)
        ) THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=unavailable; END IF;
        SELECT t.* INTO threshold FROM dayu_platform._read_brief_threshold_observations_v1(common) t
        WHERE t.pause_required ORDER BY t.rule_ordinal LIMIT 1;
        IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=unavailable; END IF;
        SELECT i.* INTO STRICT item FROM unnest(items) i
        WHERE (i.source_kind,i.source_sha256)=(threshold.source_kind,threshold.source_sha256);
        SELECT i.* INTO STRICT witness FROM unnest(items) i WHERE i.source_kind='POLICY_SNAPSHOT';
        trace.observed_value_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
            'cause','STOP_THRESHOLD','source_item_ordinal',item.input_item_ordinal,'source_item_sha256',item.input_item_sha256,
            'observation',dayu_platform.parse_pg_retained_canonical_document_v1(threshold.observed_value_bytes)),1);
        trace.threshold_value_bytes:=threshold.threshold_value_bytes;
    END IF;
    trace.input_item_ordinal:=witness.input_item_ordinal;
    trace.input_item_sha256:=witness.input_item_sha256;
    IF (octet_length(trace.observed_value_bytes) BETWEEN 1 AND 4096
        AND octet_length(trace.threshold_value_bytes) BETWEEN 1 AND 4096) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    trace.trace_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_STAGED_BRIEF_PAUSE_TRACE_V1',
        frame||jsonb_build_array(dayu_platform._outcome_projection_json_v1(to_jsonb(trace)-'trace_sha256')));
    RETURN trace;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._derive_proven_brief_pause_trace_v1(dayu_platform.human_decision_brief_inputs)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._derive_proven_brief_pause_trace_v1(dayu_platform.human_decision_brief_inputs)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
