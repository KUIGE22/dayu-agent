-- Private evidence for a staged ordinal-zero threshold pause. This consumes the
-- reviewed ledger prefix, but grants neither registry release nor publication.
CREATE FUNCTION dayu_platform._read_brief_threshold_pause_witness_v1(
    p_brief dayu_platform.human_decision_brief_inputs
) RETURNS TABLE(trace dayu_platform.human_decision_brief_precedence_traces,
    observations_bytes bytea,observations_sha256 character(64),ledger_gate_evidence_sha256 character(64))
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    brief dayu_platform.human_decision_brief_inputs%ROWTYPE;
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    settlement dayu_platform.settlement_knowledge_commits%ROWTYPE;
    incident dayu_platform.human_decision_safety_incident_commits%ROWTYPE;
    witness dayu_platform.human_decision_brief_input_items%ROWTYPE;
    source_item dayu_platform.human_decision_brief_input_items%ROWTYPE;
    policy record;
    gate record;
    events record;
    reading record;
    frame jsonb;
    cuts jsonb;
    manifest jsonb;
    observations jsonb:='[]';
    observed json;
    required json;
    selected_observation json;
    selected_threshold bytea;
    items dayu_platform.human_decision_brief_input_items[];
    expected_items dayu_platform.human_decision_brief_input_items[];
    rule_count integer:=0;
    counts integer[];
    kinds constant text[]:=ARRAY['PORTFOLIO_OUTCOME','UNIT_OUTCOME','PAIR_COMPARISON','CALIBRATION',
        'COST_SET','CONTINUATION_INCIDENT','OPEN_CONTINUATION','POLICY_SNAPSHOT','ASSESSMENT_CLAIM',
        'SAFETY_INCIDENT','BILLING_STATUS'];
    invalid constant text:='BRIEF_THRESHOLD_PAUSE_WITNESS_INVALID';
    unavailable constant text:='BRIEF_THRESHOLD_PAUSE_WITNESS_UNPROVEN';
BEGIN
    IF p_brief.tenant_id IS NULL OR p_brief.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation') NOT IN ('repeatable read','serializable') THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='OUTCOME_BRIEF_REQUIRES_STABLE_SNAPSHOT';
    END IF;
    SELECT b.* INTO STRICT brief FROM dayu_platform.human_decision_brief_inputs b
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version,b.brief_input_sha256)
        =(p_brief.tenant_id,p_brief.brief_input_id,p_brief.brief_input_version,p_brief.brief_input_sha256)
      AND (b.state,b.row_version)=('SEALED',1) AND isfinite(b.created_at)
      AND isfinite(b.sealed_at) AND b.sealed_at>=b.created_at;
    IF brief IS DISTINCT FROM p_brief THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(brief.tenant_id,brief.experiment_id,brief.experiment_version,brief.experiment_config_sha256,
          brief.outcome_snapshot_id,brief.outcome_snapshot_version,brief.outcome_snapshot_sha256)
      AND (s.snapshot_state,s.row_version,s.cost_set_state)=('SEALED',2,'SEALED');
    SELECT * INTO STRICT policy FROM dayu_platform._read_brief_policy_authority_v1(common);
    SELECT * INTO STRICT gate FROM dayu_platform._read_brief_ledger_external_gate_v1(common);
    IF (gate.gate_code,gate.profile_code,gate.profile_version,gate.full_registry_ready)
        IS DISTINCT FROM ('LEDGER_CUT_REPLAY_EXACT','NATIVE_LEDGER_PREFIX_V1',1,false)
       OR gate.evidence_sha256 IS NULL
       OR policy.brief_policy_body->'security_audit_receipt_required' IS DISTINCT FROM 'false'::jsonb
       OR (brief.knowledge_commit_ordinal,brief.incident_commit_ordinal,brief.safety_incident_item_count,
           brief.open_continuation_item_count,brief.continuation_incident_item_count,brief.billing_status_item_count)
        IS DISTINCT FROM (0::bigint,0::bigint,0,0,0,0) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=unavailable;
    END IF;
    ledger_gate_evidence_sha256:=gate.evidence_sha256;

    SELECT k.* INTO STRICT settlement FROM dayu_platform.settlement_knowledge_commits k
    WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,k.knowledge_commit_ordinal,
           k.knowledge_manifest_root_sha256,k.knowledge_commit_sha256)
        =(brief.tenant_id,brief.experiment_id,brief.experiment_version,brief.experiment_config_sha256,
          brief.knowledge_commit_ordinal,brief.knowledge_manifest_root_sha256,brief.knowledge_commit_sha256);
    SELECT k.* INTO STRICT incident FROM dayu_platform.human_decision_safety_incident_commits k
    WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,k.incident_commit_ordinal,
           k.incident_manifest_root_sha256,k.incident_commit_sha256)
        =(brief.tenant_id,brief.experiment_id,brief.experiment_version,brief.experiment_config_sha256,
          brief.incident_commit_ordinal,brief.incident_manifest_root_sha256,brief.incident_commit_sha256);
    IF EXISTS (SELECT 1 FROM dayu_platform._read_brief_settlement_cut_v1(common,settlement)) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=unavailable;
    END IF;

    frame:=jsonb_build_array(common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256,
        common.outcome_snapshot_id,common.outcome_snapshot_version,common.outcome_snapshot_sha256,common.horizon_id,
        dayu_platform.knowledge_timestamp_json_v1(common.cost_cutoff_at)::jsonb,
        common.cost_set_id,common.cost_set_version,common.cost_set_sha256,common.evaluation_version);
    cuts:=jsonb_build_array(dayu_platform.knowledge_timestamp_json_v1(common.as_of_at)::jsonb,
        settlement.knowledge_commit_ordinal,settlement.knowledge_manifest_root_sha256,settlement.knowledge_commit_sha256,
        incident.incident_commit_ordinal,incident.incident_manifest_root_sha256,incident.incident_commit_sha256);
    SELECT * INTO STRICT events FROM dayu_platform._brief_settlement_event_manifest_v1(settlement);
    SELECT array_agg(i ORDER BY i.input_item_ordinal),
           jsonb_agg(jsonb_build_array(i.input_item_ordinal,i.source_kind,i.input_item_sha256) ORDER BY i.input_item_ordinal)
      INTO items,manifest FROM dayu_platform.human_decision_brief_input_items i
    WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version)=(brief.tenant_id,brief.brief_input_id,brief.brief_input_version);
    -- Re-derive the full native Q72 census, including the immutable incident cut and billing.
    SELECT array_agg(jsonb_populate_record(e.src,fields.value||jsonb_build_object(
            'brief_input_sha256',brief.brief_input_sha256,
            'input_item_sha256',dayu_platform._outcome_cut_hash_v1('DAYU_BRIEF_INPUT_ITEM_V1',frame||jsonb_build_array(cuts,
                dayu_platform._outcome_projection_json_v1((to_jsonb(e.src)||fields.value)
                    -ARRAY['brief_input_sha256','input_item_sha256']))))) ORDER BY e.ordinal)
      INTO expected_items
    FROM (SELECT s AS src,row_number() OVER (ORDER BY array_position(kinds,s.source_kind::text),
               s.source_sha256 COLLATE "C")-1 AS ordinal
          FROM dayu_platform._read_brief_source_items_v1(common,settlement,incident) s) e
    CROSS JOIN LATERAL (SELECT jsonb_build_object('brief_input_id',brief.brief_input_id,
        'brief_input_version',brief.brief_input_version,'input_item_ordinal',e.ordinal,'created_at',brief.created_at) AS value) fields;
    SELECT array_agg((SELECT count(*)::integer FROM unnest(expected_items) i WHERE i.source_kind=k.kind) ORDER BY k.ordinal)
      INTO counts FROM unnest(kinds) WITH ORDINALITY k(kind,ordinal);
    IF counts[6]<>0 OR counts[7]<>0 OR counts[10]<>0 OR counts[11]<>0 THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=unavailable;
    END IF;
    IF items IS DISTINCT FROM expected_items OR cardinality(items) IS DISTINCT FROM brief.expected_item_count
       OR counts IS DISTINCT FROM ARRAY[brief.portfolio_outcome_item_count,brief.unit_outcome_item_count,
            brief.pair_delta_item_count,brief.calibration_item_count,1,0,0,1,brief.assessment_claim_item_count,0,0]
       OR (brief.cost_set_item_count,brief.policy_snapshot_item_count) IS DISTINCT FROM (1,1)
       OR (brief.horizon_id,brief.cost_cutoff_at,brief.cost_set_id,brief.cost_set_version,brief.cost_set_sha256,
           brief.evaluation_version,brief.evaluation_policy_sha256,brief.brief_policy_version,brief.brief_policy_sha256,
           brief.billing_limitation_mode,brief.brief_input_version,brief.settlement_observation_cutoff_at)
          IS DISTINCT FROM (common.horizon_id,common.cost_cutoff_at,common.cost_set_id,common.cost_set_version,
           common.cost_set_sha256,common.evaluation_version,common.evaluation_policy_sha256,
           common.brief_policy_version,common.brief_policy_sha256,common.billing_limitation_mode,1::bigint,common.as_of_at)
       OR brief.created_at<greatest(common.sealed_at,settlement.created_at,incident.created_at)
       OR (events.last_ordinal,events.event_manifest) IS DISTINCT FROM (-1::bigint,'[]'::jsonb)
       OR (brief.last_observed_event_ordinal,brief.last_observed_event_manifest_root_sha256)
          IS DISTINCT FROM (events.last_ordinal,dayu_platform._outcome_cut_hash_v1(
                'DAYU_BRIEF_SETTLEMENT_EVENTS_V1',frame||jsonb_build_array(cuts,events.event_manifest)))
       OR brief.brief_input_id IS DISTINCT FROM dayu_platform._economic_uuid_v1_internal(convert_to(
                dayu_platform._outcome_cut_hash_v1('DAYU_BRIEF_INPUT_ID_V1',frame)::text,'UTF8'))
       OR brief.brief_input_sha256 IS DISTINCT FROM dayu_platform._outcome_cut_hash_v1('DAYU_BRIEF_INPUT_V1',
            frame||jsonb_build_array(policy.policy_bytes_sha256,dayu_platform._outcome_projection_json_v1(
                to_jsonb(brief)-ARRAY['brief_input_sha256','state','row_version','sealed_at'])))
       OR brief.item_manifest_root_sha256 IS DISTINCT FROM dayu_platform._outcome_cut_hash_v1('DAYU_BRIEF_INPUT_MANIFEST_V1',
            frame||jsonb_build_array(cuts,policy.policy_bytes_sha256,manifest)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT i.* INTO STRICT witness FROM unnest(items) i WHERE i.source_kind='POLICY_SNAPSHOT';
    FOR reading IN SELECT t.* FROM dayu_platform._read_brief_threshold_observations_v1(common) t ORDER BY t.rule_ordinal LOOP
        IF reading.rule_ordinal IS DISTINCT FROM rule_count THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        rule_count:=rule_count+1;
        SELECT i.* INTO STRICT source_item FROM unnest(items) i
        WHERE (i.source_kind,i.source_sha256)=(reading.source_kind,reading.source_sha256);
        observed:=dayu_platform.parse_pg_retained_canonical_document_v1(reading.observed_value_bytes);
        required:=dayu_platform.parse_pg_retained_canonical_document_v1(reading.threshold_value_bytes);
        observations:=observations||jsonb_build_array(json_build_object(
            'rule_ordinal',reading.rule_ordinal,'threshold_code',reading.threshold_code,'purpose',reading.purpose,
            'requirement_met',reading.requirement_met,'pause_required',reading.pause_required,
            'source_kind',source_item.source_kind,'source_sha256',source_item.source_sha256,
            'source_item_ordinal',source_item.input_item_ordinal,'source_item_sha256',source_item.input_item_sha256,
            'observed_value',observed,'threshold_value',required));
        IF reading.pause_required AND selected_threshold IS NULL THEN
            selected_observation:=json_build_object('cause','STOP_THRESHOLD','rule_ordinal',reading.rule_ordinal,
                'source_item_ordinal',source_item.input_item_ordinal,'source_item_sha256',source_item.input_item_sha256,
                'observation',observed);
            selected_threshold:=reading.threshold_value_bytes;
        END IF;
    END LOOP;
    IF rule_count IS DISTINCT FROM jsonb_array_length(policy.brief_policy_body->'threshold_rules') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF selected_threshold IS NULL THEN RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=unavailable; END IF;
    observations_bytes:=dayu_platform.encode_pg_retained_json_value_v1(observations::json,1);
    observations_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_STAGED_BRIEF_THRESHOLD_OBSERVATIONS_V1',
        frame||jsonb_build_array(cuts,brief.brief_input_sha256,policy.policy_bytes_sha256,observations));
    trace:=jsonb_populate_record(trace,to_jsonb(brief));
    trace.precedence_ordinal:=0;
    trace.condition_code:='PAUSE_SAFETY_OR_INTEGRITY';
    trace.input_item_ordinal:=witness.input_item_ordinal;
    trace.input_item_sha256:=witness.input_item_sha256;
    trace.observed_value_bytes:=dayu_platform.encode_pg_retained_json_value_v1(
        (selected_observation::jsonb||jsonb_build_object('all_observations_sha256',observations_sha256,
            'ledger_gate_evidence_sha256',ledger_gate_evidence_sha256))::json,1);
    trace.threshold_value_bytes:=selected_threshold;
    trace.matched:=true;
    trace.created_at:=brief.sealed_at;
    IF (octet_length(trace.observed_value_bytes) BETWEEN 1 AND 4096 AND
        octet_length(trace.threshold_value_bytes) BETWEEN 1 AND 4096) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    trace.trace_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_STAGED_BRIEF_THRESHOLD_PAUSE_TRACE_V1',
        frame||jsonb_build_array(dayu_platform._outcome_projection_json_v1(to_jsonb(trace)-'trace_sha256')));
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._read_brief_threshold_pause_witness_v1(dayu_platform.human_decision_brief_inputs)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_brief_threshold_pause_witness_v1(dayu_platform.human_decision_brief_inputs)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
