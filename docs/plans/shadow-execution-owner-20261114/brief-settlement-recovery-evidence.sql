-- Read through the exact sealed O42 input, never a caller-selected Q78 cut.
-- The production SLO and the newer P09 clock ABI remain separate.
CREATE FUNCTION dayu_platform._read_brief_settlement_recovery_evidence_v1(
    p_tenant uuid,p_brief uuid,p_version bigint,p_hash character
) RETURNS TABLE(evidence_bytes bytea,evidence_sha256 character(64))
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    brief dayu_platform.human_decision_brief_inputs%ROWTYPE;
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    settlement dayu_platform.settlement_knowledge_commits%ROWTYPE;
    incident dayu_platform.human_decision_safety_incident_commits%ROWTYPE;
    policy record;
    policy_document json;
    brief_envelope json;
    brief_policy_bytes bytea;
    recovery_slo_us bigint;
    threshold_bytes bytea;
    policy_bytes_sha256 character(64);
    brief_policy_sha256 character(64);
    events record;
    member record;
    keys jsonb;
    cuts jsonb;
    kept_manifest jsonb;
    members jsonb;
    item_count bigint;
    counts bigint[];
    safety_count bigint;
    safety_mismatch_count bigint;
    member_count bigint;
    invalid constant text:='BRIEF_SETTLEMENT_RECOVERY_EVIDENCE_INVALID';
    kinds constant text[]:=ARRAY['PORTFOLIO_OUTCOME','UNIT_OUTCOME','PAIR_COMPARISON','CALIBRATION',
        'COST_SET','CONTINUATION_INCIDENT','OPEN_CONTINUATION','POLICY_SNAPSHOT','ASSESSMENT_CLAIM',
        'SAFETY_INCIDENT','BILLING_STATUS'];
BEGIN
    IF p_tenant IS NULL OR p_tenant::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='OUTCOME_BRIEF_REQUIRES_STABLE_SNAPSHOT';
    END IF;
    SELECT b.* INTO STRICT brief FROM dayu_platform.human_decision_brief_inputs b
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version,b.brief_input_sha256)=(p_tenant,p_brief,p_version,p_hash)
      AND (b.state,b.row_version,b.brief_input_version)=('SEALED',1,1)
      AND isfinite(b.created_at) AND isfinite(b.sealed_at) AND b.sealed_at>=b.created_at;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    JOIN dayu_platform.quant_experiments e USING
        (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
         policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(brief.tenant_id,brief.experiment_id,brief.experiment_version,brief.experiment_config_sha256,
          brief.outcome_snapshot_id,brief.outcome_snapshot_version,brief.outcome_snapshot_sha256)
      AND (s.snapshot_state,s.row_version,s.cost_set_state)=('SEALED',2,'SEALED')
      AND (s.materialized_unit_count,s.materialized_unit_manifest_root_sha256,s.horizon_id)
            =(e.frozen_materialized_unit_count,e.frozen_materialized_unit_manifest_root_sha256,e.horizon_id)
      AND isfinite(s.as_of_at) AND isfinite(s.return_observation_start_at) AND isfinite(s.return_observation_end_at)
      AND s.return_observation_start_at<s.return_observation_end_at AND s.as_of_at<=s.cut_sealed_at;
    -- Compare all shared native columns independently of the abbreviated keys.
    IF EXISTS (
        SELECT 1 FROM jsonb_each(to_jsonb(brief)-ARRAY['state','row_version','created_at','sealed_at']) a
        JOIN jsonb_each(to_jsonb(common)) b USING (key)
        WHERE a.value IS DISTINCT FROM b.value
    ) OR brief.settlement_observation_cutoff_at IS DISTINCT FROM common.as_of_at THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- The original Q09 validator takes a row lock for write-side callers.
    -- Use its canonical primitives on the retained policy in this stable read.
    SELECT q.policy_bytes INTO STRICT policy FROM dayu_platform.quant_policy_snapshots q
    WHERE (q.tenant_id,q.policy_snapshot_id,q.policy_snapshot_version,q.policy_snapshot_sha256,
           q.threshold_policy_version,q.threshold_policy_sha256,q.return_method_version,q.return_window_seconds,
           q.return_anchor_kind,q.return_anchor_timezone,q.brief_policy_version,q.brief_policy_sha256,q.billing_limitation_mode)
        =(p_tenant,common.policy_snapshot_id,common.policy_snapshot_version,common.policy_snapshot_sha256,
          common.threshold_policy_version,common.threshold_policy_sha256,common.return_method_version,common.return_window_seconds,
          common.return_anchor_kind,common.return_anchor_timezone,common.brief_policy_version,common.brief_policy_sha256,
          common.billing_limitation_mode)
      AND q.state='SEALED' AND isfinite(q.sealed_at) AND q.sealed_at<=common.cut_sealed_at;
    policy_document:=dayu_platform.parse_pg_retained_canonical_document_v1(policy.policy_bytes);
    PERFORM dayu_platform._rr_t_executionpolicypayloadv1_416b918a(policy_document);
    brief_envelope:=policy_document->'brief_policy';
    brief_policy_bytes:=dayu_platform.decode_pg_retained_canonical_base64_v1(brief_envelope->>'canonical_bytes_base64');
    threshold_bytes:=dayu_platform.decode_pg_retained_canonical_base64_v1(
          policy_document->'threshold_policy'->>'canonical_bytes_base64');
    policy_bytes_sha256:=encode(sha256(policy.policy_bytes),'hex');
    brief_policy_sha256:=encode(sha256(brief_policy_bytes),'hex');
    IF (policy_document->'header'->>'tenant_id') COLLATE "C" IS DISTINCT FROM p_tenant::text COLLATE "C"
       OR (policy_document->'header'->'schema')::jsonb IS DISTINCT FROM
         '{"schema_name":"investment.execution-policy-input","schema_version":1}'::jsonb
       OR (brief_envelope->'schema')::jsonb IS DISTINCT FROM
         '{"schema_name":"investment.human-brief-policy","schema_version":1}'::jsonb
       OR (policy_document->'threshold_policy'->'schema')::jsonb IS DISTINCT FROM
         '{"schema_name":"investment.shadow-threshold-policy","schema_version":1}'::jsonb
       OR (SELECT jsonb_object_agg(field.key,field.value) FROM jsonb_each(policy_document::jsonb) field
           WHERE field.key=ANY(ARRAY['threshold_policy_version','threshold_policy_sha256','return_method_version',
               'return_window_seconds','return_anchor_kind','return_anchor_timezone','brief_policy_version',
               'brief_policy_sha256','billing_limitation_mode'])) IS DISTINCT FROM
         jsonb_build_object('threshold_policy_version',common.threshold_policy_version,
           'threshold_policy_sha256',common.threshold_policy_sha256,'return_method_version',common.return_method_version,
           'return_window_seconds',common.return_window_seconds,'return_anchor_kind',common.return_anchor_kind,
           'return_anchor_timezone',common.return_anchor_timezone,'brief_policy_version',common.brief_policy_version,
           'brief_policy_sha256',common.brief_policy_sha256,'billing_limitation_mode',common.billing_limitation_mode)
       OR brief_policy_sha256 IS DISTINCT FROM common.brief_policy_sha256
       OR brief_policy_sha256::text IS DISTINCT FROM brief_envelope->>'raw_sha256'
       OR common.brief_policy_version<>1
       OR (dayu_platform.parse_pg_retained_canonical_document_v1(threshold_bytes)->>'threshold_policy_version')::bigint
            IS DISTINCT FROM common.threshold_policy_version
       OR dayu_platform._m1_new_threshold_semantic_digest_candidate_v1(threshold_bytes) COLLATE "C"
            IS DISTINCT FROM common.threshold_policy_sha256::text COLLATE "C" THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    recovery_slo_us:=(dayu_platform.parse_pg_retained_canonical_document_v1(brief_policy_bytes)
        ->'recovery'->>'recovery_slo_us')::bigint;
    SELECT k.* INTO STRICT settlement FROM dayu_platform.settlement_knowledge_commits k
    WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,k.knowledge_commit_ordinal,
           k.knowledge_manifest_root_sha256,k.knowledge_commit_sha256)
        =(p_tenant,brief.experiment_id,brief.experiment_version,brief.experiment_config_sha256,
          brief.knowledge_commit_ordinal,brief.knowledge_manifest_root_sha256,brief.knowledge_commit_sha256);
    SELECT k.* INTO STRICT incident FROM dayu_platform.human_decision_safety_incident_commits k
    WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,k.incident_commit_ordinal,
           k.incident_manifest_root_sha256,k.incident_commit_sha256)
        =(p_tenant,brief.experiment_id,brief.experiment_version,brief.experiment_config_sha256,
          brief.incident_commit_ordinal,brief.incident_manifest_root_sha256,brief.incident_commit_sha256);
    IF brief.created_at<greatest(common.sealed_at,settlement.created_at,incident.created_at) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    keys:=jsonb_build_array(p_tenant,brief.experiment_id,brief.experiment_version,brief.experiment_config_sha256,
        brief.outcome_snapshot_id,brief.outcome_snapshot_version,brief.outcome_snapshot_sha256,brief.horizon_id,
        dayu_platform.knowledge_timestamp_json_v1(brief.cost_cutoff_at)::jsonb,
        brief.cost_set_id,brief.cost_set_version,brief.cost_set_sha256,brief.evaluation_version);
    cuts:=jsonb_build_array(dayu_platform.knowledge_timestamp_json_v1(brief.settlement_observation_cutoff_at)::jsonb,
        settlement.knowledge_commit_ordinal,settlement.knowledge_manifest_root_sha256,settlement.knowledge_commit_sha256,
        incident.incident_commit_ordinal,incident.incident_manifest_root_sha256,incident.incident_commit_sha256);
    IF p_brief IS DISTINCT FROM dayu_platform._economic_uuid_v1_internal(convert_to(
           dayu_platform._outcome_cut_hash_v1('DAYU_BRIEF_INPUT_ID_V1',keys)::text,'UTF8'))
       OR p_hash IS DISTINCT FROM dayu_platform._outcome_cut_hash_v1('DAYU_BRIEF_INPUT_V1',
           keys||jsonb_build_array(policy_bytes_sha256,dayu_platform._outcome_projection_json_v1(
               to_jsonb(brief)-ARRAY['brief_input_sha256','state','row_version','sealed_at']))) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- Validate the complete committed Q72 manifest without the old continuation
    -- source union, whose general rederivation locks the experiment and Q53.
    WITH items AS MATERIALIZED (
        SELECT i AS item,row_number() OVER (ORDER BY array_position(kinds,i.source_kind::text),
                i.source_sha256 COLLATE "C")-1 AS ordinal
        FROM dayu_platform.human_decision_brief_input_items i
        WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version)=(p_tenant,p_brief,p_version)
    )
    SELECT count(*),jsonb_agg(jsonb_build_array((i.item).input_item_ordinal,(i.item).source_kind,(i.item).input_item_sha256)
               ORDER BY i.ordinal),
           ARRAY(SELECT count((x.item).source_kind) FROM unnest(kinds) WITH ORDINALITY k(kind,rank)
               LEFT JOIN items x ON (x.item).source_kind=k.kind
               GROUP BY k.rank ORDER BY k.rank)
        INTO item_count,kept_manifest,counts
    FROM items i
    HAVING bool_and((i.item).brief_input_sha256 IS NOT DISTINCT FROM p_hash
        AND (i.item).created_at IS NOT DISTINCT FROM brief.created_at
        AND (i.item).input_item_ordinal IS NOT DISTINCT FROM i.ordinal
        AND (i.item).input_item_sha256 IS NOT DISTINCT FROM dayu_platform._outcome_cut_hash_v1('DAYU_BRIEF_INPUT_ITEM_V1',
            keys||jsonb_build_array(cuts,dayu_platform._outcome_projection_json_v1(
                to_jsonb(i.item)-ARRAY['brief_input_sha256','input_item_sha256']))));
    IF item_count IS DISTINCT FROM brief.expected_item_count::bigint
       OR counts IS DISTINCT FROM ARRAY[brief.portfolio_outcome_item_count::bigint,brief.unit_outcome_item_count,
           brief.pair_delta_item_count,brief.calibration_item_count,brief.cost_set_item_count,
           brief.continuation_incident_item_count,brief.open_continuation_item_count,brief.policy_snapshot_item_count,
           brief.assessment_claim_item_count,brief.safety_incident_item_count,brief.billing_status_item_count]
       OR brief.item_manifest_root_sha256 IS DISTINCT FROM dayu_platform._outcome_cut_hash_v1(
           'DAYU_BRIEF_INPUT_MANIFEST_V1',keys||jsonb_build_array(cuts,policy_bytes_sha256,kept_manifest)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT count(*),count(*) FILTER (WHERE NOT EXISTS (
        SELECT 1 FROM dayu_platform.human_decision_brief_input_items actual
        WHERE (actual.tenant_id,actual.brief_input_id,actual.brief_input_version,actual.source_kind,
               actual.si_incident_id,actual.si_incident_version,actual.si_incident_sha256)
            =(p_tenant,p_brief,p_version,'SAFETY_INCIDENT',
              expected.si_incident_id,expected.si_incident_version,expected.si_incident_sha256)
          AND to_jsonb(actual)-ARRAY['brief_input_id','brief_input_version','brief_input_sha256',
                  'input_item_ordinal','input_item_sha256','created_at']
              =to_jsonb(expected)-ARRAY['brief_input_id','brief_input_version','brief_input_sha256',
                  'input_item_ordinal','input_item_sha256','created_at']
    )) INTO safety_count,safety_mismatch_count
    FROM dayu_platform._read_brief_safety_incident_items_v1(common,incident) expected;
    IF safety_count IS DISTINCT FROM incident.incident_commit_ordinal
       OR safety_count IS DISTINCT FROM brief.safety_incident_item_count::bigint OR safety_mismatch_count<>0 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT * INTO STRICT events FROM dayu_platform._brief_settlement_event_manifest_v1(settlement);
    IF (brief.last_observed_event_ordinal,brief.last_observed_event_manifest_root_sha256) IS DISTINCT FROM
       (events.last_ordinal,dayu_platform._outcome_cut_hash_v1(
           'DAYU_BRIEF_SETTLEMENT_EVENTS_V1',keys||jsonb_build_array(cuts,events.event_manifest))) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    WITH history AS MATERIALIZED (
        SELECT h.* FROM dayu_platform._read_brief_settlement_recovery_prefix_v1(common,settlement) h
    ), open_items AS MATERIALIZED (
        SELECT i.* FROM dayu_platform.human_decision_brief_input_items i
        JOIN dayu_platform.unit_arm_checkpoint_observation_receipts r
          ON (r.tenant_id,r.observation_receipt_id,r.observation_receipt_version,r.observation_receipt_sha256)
            =(i.tenant_id,i.oc_checkpoint_observation_receipt_id,i.oc_checkpoint_observation_receipt_version,
              i.oc_checkpoint_observation_receipt_sha256)
        WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version,i.source_kind)
            =(p_tenant,p_brief,p_version,'OPEN_CONTINUATION')
          AND r.observation_receipt_sha256=dayu_shadow_execution._settled_observation_hash_v1(r)
          AND (r.observed_at,r.created_at)=(common.as_of_at,common.cut_sealed_at)
          AND r.observed_checkpoint_state='SETTLEMENT_DELEGATED'
          -- A SEALED Q53 forces the original observer down its immutable
          -- receipt branch. It can never reach the Q48/Q79 locking writer.
          AND r IS NOT DISTINCT FROM dayu_platform._observe_brief_pending_checkpoint_v1(common,settlement,i.oc_obligation_id)
          AND i.oc_recovery_slo_us=recovery_slo_us
          AND i.oc_age_us::numeric=greatest(0,extract(epoch FROM
              (brief.settlement_observation_cutoff_at-i.oc_original_available_at))*1000000)
          AND i.oc_overdue=(i.oc_age_us>recovery_slo_us OR brief.settlement_observation_cutoff_at>=i.oc_deadline_at)
    )
    SELECT count(*),coalesce(jsonb_agg(jsonb_build_object(
        'created_event',dayu_platform._brief_recovery_event_json_v1(h.created_event),
        'first_terminal_event',dayu_platform._brief_recovery_event_json_v1(h.first_terminal_event),
        'latest_event',dayu_platform._brief_recovery_event_json_v1(h.latest_event),'event_count',h.event_count)
        ORDER BY (h.created_event).obligation_id),'[]'::jsonb) AS roster,
        count(*) FILTER (WHERE (h.latest_event).new_economic_state NOT IN ('SETTLED','REVERSED')) AS open_count,
        count(*) FILTER (WHERE (h.latest_event).new_economic_state NOT IN ('SETTLED','REVERSED') AND EXISTS (
            SELECT 1 FROM open_items i
            WHERE (i.oc_obligation_id,i.oc_obligation_event_ordinal,i.oc_obligation_event_sha256,
                   i.oc_knowledge_commit_ordinal,i.oc_knowledge_manifest_root_sha256,i.oc_knowledge_commit_sha256,
                   i.oc_original_available_at,i.oc_deadline_at,i.oc_business_effective_at,i.oc_observed_as_of_at)
                =((h.latest_event).obligation_id,(h.latest_event).event_ordinal,(h.latest_event).event_sha256,
                  (h.latest_event).knowledge_commit_ordinal,(h.latest_event).knowledge_manifest_root_sha256,
                  (h.latest_event).knowledge_commit_sha256,(h.latest_event).original_available_at,
                  (h.latest_event).deadline_at,(h.latest_event).business_effective_at,brief.settlement_observation_cutoff_at)
        )) AS matched_open_count,
        coalesce(sum(h.event_count),0) AS event_count
    INTO STRICT member FROM history h;
    member_count:=member.count;
    members:=member.roster;
    IF member.open_count IS DISTINCT FROM brief.open_continuation_item_count::bigint
       OR member.open_count IS DISTINCT FROM member.matched_open_count
       OR member.event_count IS DISTINCT FROM settlement.knowledge_commit_ordinal::numeric THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    evidence_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema_name','investment.brief-settlement-recovery-evidence','schema_version',1,
        'brief_input',json_build_object('tenant_id',p_tenant,'brief_input_id',p_brief,'brief_input_version',p_version,
            'brief_input_sha256',p_hash,'item_manifest_root_sha256',brief.item_manifest_root_sha256,
            'last_observed_event_ordinal',brief.last_observed_event_ordinal,
            'last_observed_event_manifest_root_sha256',brief.last_observed_event_manifest_root_sha256,
            'created_at',dayu_platform.knowledge_timestamp_json_v1(brief.created_at)::json,
            'sealed_at',dayu_platform.knowledge_timestamp_json_v1(brief.sealed_at)::json,
            'settlement_observation_cutoff_at',dayu_platform.knowledge_timestamp_json_v1(brief.settlement_observation_cutoff_at)::json),
        'common_outcome',json_build_object('experiment_id',common.experiment_id,'experiment_version',common.experiment_version,
            'experiment_config_sha256',common.experiment_config_sha256,'outcome_snapshot_id',common.outcome_snapshot_id,
            'outcome_snapshot_version',common.outcome_snapshot_version,'outcome_snapshot_sha256',common.outcome_snapshot_sha256,
            'evaluation_version',common.evaluation_version,'evaluation_policy_sha256',common.evaluation_policy_sha256,
            'horizon_id',common.horizon_id,'as_of_at',dayu_platform.knowledge_timestamp_json_v1(common.as_of_at)::json,
            'return_observation_start_at',dayu_platform.knowledge_timestamp_json_v1(common.return_observation_start_at)::json,
            'return_observation_end_at',dayu_platform.knowledge_timestamp_json_v1(common.return_observation_end_at)::json,
            'cut_sealed_at',dayu_platform.knowledge_timestamp_json_v1(common.cut_sealed_at)::json,
            'sealed_at',dayu_platform.knowledge_timestamp_json_v1(common.sealed_at)::json),
        'policy',json_build_object('policy_snapshot_id',common.policy_snapshot_id,'policy_snapshot_version',common.policy_snapshot_version,
            'policy_snapshot_sha256',common.policy_snapshot_sha256,'policy_bytes_sha256',policy_bytes_sha256,
            'threshold_policy_version',common.threshold_policy_version,'threshold_policy_sha256',common.threshold_policy_sha256,
            'brief_policy_version',common.brief_policy_version,'brief_policy_sha256',brief_policy_sha256),
        'settlement_cut',to_jsonb(settlement)||jsonb_build_object(
            'created_at',dayu_platform.knowledge_timestamp_json_v1(settlement.created_at)::json),
        'incident_cut',to_jsonb(incident)||jsonb_build_object(
            'created_at',dayu_platform.knowledge_timestamp_json_v1(incident.created_at)::json),
        'member_count',member_count,'members',members),1);
    evidence_sha256:=dayu_platform._economic_hash_v1_internal(
        'DAYU_STAGED_BRIEF_SETTLEMENT_RECOVERY_EVIDENCE_V1',evidence_bytes);
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._brief_recovery_event_json_v1(e dayu_platform.shadow_settlement_obligation_events)
RETURNS jsonb LANGUAGE sql IMMUTABLE STRICT SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
    SELECT to_jsonb(e)||jsonb_build_object(
        'original_available_at',dayu_platform.knowledge_timestamp_json_v1(e.original_available_at)::json,
        'deadline_at',dayu_platform.knowledge_timestamp_json_v1(e.deadline_at)::json,
        'business_effective_at',dayu_platform.knowledge_timestamp_json_v1(e.business_effective_at)::json,
        'created_at',dayu_platform.knowledge_timestamp_json_v1(e.created_at)::json);
$body$;

ALTER FUNCTION dayu_platform._brief_recovery_event_json_v1(dayu_platform.shadow_settlement_obligation_events)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_brief_settlement_recovery_evidence_v1(uuid,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._brief_recovery_event_json_v1(dayu_platform.shadow_settlement_obligation_events),
    dayu_platform._read_brief_settlement_recovery_evidence_v1(uuid,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
