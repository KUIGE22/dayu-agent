-- Private evidence projection for a sealed Q68 with an eligible settled cohort.
-- Takes the original continuation source locks. Performs no DML or verdict generation.
-- This projection admits the retained parser root and exact exhaustive ordinal claim references.
CREATE FUNCTION dayu_platform._eligible_brief_claim_document_v1(
    a dayu_platform.agent_assessments,p_horizon text
) RETURNS jsonb
LANGUAGE sql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT jsonb_build_object(
        'schema_name','AgentAssessmentV1','schema_version',1,
        'experiment_id',a.experiment_id,'unit_id',a.unit_id,'candidate_id',a.candidate_id,
        'security_id',a.security_id,'evidence_bundle_id',a.evidence_bundle_id,
        'evidence_bundle_version',a.evidence_bundle_version,'evidence_bundle_sha256',a.evidence_bundle_sha256,
        'horizon_id',p_horizon,'decision',a.decision,'confidence_ppm',a.confidence_ppm,
        'risk_flags',coalesce((SELECT jsonb_agg(f.risk_flag ORDER BY f.flag_ordinal)
            FROM dayu_platform.agent_assessment_risk_flags f
            WHERE (f.tenant_id,f.assessment_id,f.assessment_version)=(a.tenant_id,a.assessment_id,a.assessment_version)),'[]'),
        'claims',coalesce((SELECT jsonb_agg(jsonb_build_object(
            'claim_ordinal',c.claim_ordinal,'claim_id',c.claim_id,'kind',c.claim_kind,'display_text',c.display_text,
            'citation_ordinals',(SELECT jsonb_agg(t.citation_ordinal ORDER BY t.citation_ordinal)
                FROM dayu_platform.agent_assessment_citations t
                WHERE (t.tenant_id,t.assessment_id,t.assessment_version,t.target_kind,t.target_claim_id)
                    =(a.tenant_id,a.assessment_id,a.assessment_version,'CLAIM',c.claim_id))) ORDER BY c.claim_ordinal)
            FROM dayu_platform.agent_assessment_claims c
            WHERE (c.tenant_id,c.assessment_id,c.assessment_version)=(a.tenant_id,a.assessment_id,a.assessment_version)),'[]'),
        'citations',coalesce((SELECT jsonb_agg(jsonb_build_object(
            'citation_ordinal',t.citation_ordinal,'bundle_item_ordinal',t.bundle_item_ordinal,
            'evidence_id',t.artifact_id,'evidence_version',t.artifact_version,'evidence_sha256',t.artifact_content_sha256,
            'claim_target',CASE t.target_kind WHEN 'DECISION' THEN 'DECISION' WHEN 'CLAIM' THEN 'CLAIM:'||t.target_claim_id
                 WHEN 'RISK' THEN 'RISK_FLAG:'||t.target_risk_flag END) ORDER BY t.citation_ordinal)
            FROM dayu_platform.agent_assessment_citations t
            WHERE (t.tenant_id,t.assessment_id,t.assessment_version)=(a.tenant_id,a.assessment_id,a.assessment_version)),'[]'));
$body$;

CREATE FUNCTION dayu_platform._build_eligible_brief_evidence_v1(
    p_tenant uuid,p_brief uuid,p_version bigint,p_hash character(64)
) RETURNS TABLE(evidence_bytes bytea,evidence_sha256 character(64))
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    brief dayu_platform.human_decision_brief_inputs%ROWTYPE;
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    settlement dayu_platform.settlement_knowledge_commits%ROWTYPE;
    incident dayu_platform.human_decision_safety_incident_commits%ROWTYPE;
    cost dayu_platform.model_cost_sets%ROWTYPE;
    trace dayu_platform.human_decision_brief_precedence_traces%ROWTYPE;
    a dayu_platform.agent_assessments%ROWTYPE;
    leaf dayu_platform.human_decision_brief_input_items%ROWTYPE;
    policy record;
    bill record;
    item jsonb;
    parsed jsonb;
    frame jsonb;
    cuts jsonb;
    manifest jsonb;
    expected_items dayu_platform.human_decision_brief_input_items[];
    items dayu_platform.human_decision_brief_input_items[];
    counts integer[];
    roots character(64)[];
    outcome_view jsonb;
    settlement_view jsonb;
    claims jsonb:='[]';
    bills jsonb:='[]';
    thresholds jsonb;
    trace_view jsonb;
    pair_census jsonb;
    arms constant text[]:=ARRAY['Q0','A1','A2'];
    kinds constant text[]:=ARRAY['PORTFOLIO_OUTCOME','UNIT_OUTCOME','PAIR_COMPARISON','CALIBRATION',
        'COST_SET','CONTINUATION_INCIDENT','OPEN_CONTINUATION','POLICY_SNAPSHOT','ASSESSMENT_CLAIM',
        'SAFETY_INCIDENT','BILLING_STATUS'];
    invalid constant text:='ELIGIBLE_BRIEF_EVIDENCE_INVALID';
BEGIN
    IF p_tenant IS NULL OR p_tenant::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation') NOT IN ('repeatable read','serializable') THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='OUTCOME_BRIEF_REQUIRES_STABLE_SNAPSHOT';
    END IF;
    SELECT b.* INTO STRICT brief FROM dayu_platform.human_decision_brief_inputs b
    WHERE (b.tenant_id,b.brief_input_id,b.brief_input_version,b.brief_input_sha256)=(p_tenant,p_brief,p_version,p_hash)
      AND (b.state,b.row_version)=('SEALED',1) AND isfinite(b.sealed_at) AND b.sealed_at>=b.created_at;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(brief.tenant_id,brief.experiment_id,brief.experiment_version,brief.experiment_config_sha256,
          brief.outcome_snapshot_id,brief.outcome_snapshot_version,brief.outcome_snapshot_sha256)
      AND (s.snapshot_state,s.row_version)=('SEALED',2) AND s.expected_forward_snapshot_count>0;
    SELECT s.* INTO STRICT settlement FROM dayu_platform.settlement_knowledge_commits s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.knowledge_commit_ordinal,s.knowledge_manifest_root_sha256,s.knowledge_commit_sha256)
        =(brief.tenant_id,brief.experiment_id,brief.experiment_version,brief.experiment_config_sha256,
          brief.knowledge_commit_ordinal,brief.knowledge_manifest_root_sha256,brief.knowledge_commit_sha256);
    SELECT s.* INTO STRICT incident FROM dayu_platform.human_decision_safety_incident_commits s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.incident_commit_ordinal,s.incident_manifest_root_sha256,s.incident_commit_sha256)
        =(brief.tenant_id,brief.experiment_id,brief.experiment_version,brief.experiment_config_sha256,
          brief.incident_commit_ordinal,brief.incident_manifest_root_sha256,brief.incident_commit_sha256);
    SELECT * INTO STRICT policy FROM dayu_platform._read_brief_policy_authority_v1(common);
    SELECT c.* INTO STRICT cost FROM dayu_platform.model_cost_sets c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
           c.horizon_id,c.cost_cutoff_at,c.cost_set_id,c.cost_set_version,c.cost_set_sha256,c.evaluation_version)
        =(common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256,
          common.horizon_id,common.cost_cutoff_at,common.cost_set_id,common.cost_set_version,
          common.cost_set_sha256,common.evaluation_version) AND (c.state,c.row_version)=('SEALED',1);
    frame:=jsonb_build_array(p_tenant,common.experiment_id,common.experiment_version,common.experiment_config_sha256,
        common.outcome_snapshot_id,common.outcome_snapshot_version,common.outcome_snapshot_sha256,common.horizon_id,
        dayu_platform.knowledge_timestamp_json_v1(common.cost_cutoff_at)::jsonb,common.cost_set_id,
        common.cost_set_version,common.cost_set_sha256,common.evaluation_version);
    cuts:=jsonb_build_array(dayu_platform.knowledge_timestamp_json_v1(common.as_of_at)::jsonb,
        settlement.knowledge_commit_ordinal,settlement.knowledge_manifest_root_sha256,settlement.knowledge_commit_sha256,
        incident.incident_commit_ordinal,incident.incident_manifest_root_sha256,incident.incident_commit_sha256);
    IF (brief.horizon_id,brief.cost_cutoff_at,brief.cost_set_id,brief.cost_set_version,brief.cost_set_sha256,
        brief.evaluation_version,brief.evaluation_policy_sha256,brief.brief_policy_version,brief.brief_policy_sha256,
        brief.billing_limitation_mode,brief.settlement_observation_cutoff_at,brief.brief_input_version)
       IS DISTINCT FROM (common.horizon_id,common.cost_cutoff_at,common.cost_set_id,common.cost_set_version,
        common.cost_set_sha256,common.evaluation_version,common.evaluation_policy_sha256,common.brief_policy_version,
        common.brief_policy_sha256,common.billing_limitation_mode,common.as_of_at,1::bigint)
       OR brief.brief_input_id IS DISTINCT FROM dayu_platform._economic_uuid_v1_internal(convert_to(
           dayu_platform._outcome_cut_hash_v1('DAYU_BRIEF_INPUT_ID_V1',frame)::text,'UTF8'))
       OR NOT isfinite(brief.created_at) OR brief.created_at<greatest(common.sealed_at,settlement.created_at,incident.created_at)
       OR p_hash IS DISTINCT FROM dayu_platform._outcome_cut_hash_v1('DAYU_BRIEF_INPUT_V1',frame||jsonb_build_array(
           policy.policy_bytes_sha256,dayu_platform._outcome_projection_json_v1(
                to_jsonb(brief)-ARRAY['brief_input_sha256','state','row_version','sealed_at']))) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT array_agg(i ORDER BY i.input_item_ordinal),
           jsonb_agg(jsonb_build_array(i.input_item_ordinal,i.source_kind,i.input_item_sha256) ORDER BY i.input_item_ordinal)
      INTO items,manifest FROM dayu_platform.human_decision_brief_input_items i
    WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version)=(p_tenant,p_brief,p_version);
    SELECT array_agg((SELECT count(*)::integer FROM unnest(items) i WHERE i.source_kind=k.kind) ORDER BY k.ordinal)
      INTO counts FROM unnest(kinds) WITH ORDINALITY k(kind,ordinal);
    SELECT array_agg(jsonb_populate_record(e.src, fields.value||jsonb_build_object(
            'brief_input_sha256',p_hash,'input_item_sha256',
            dayu_platform._outcome_cut_hash_v1('DAYU_BRIEF_INPUT_ITEM_V1',frame||jsonb_build_array(cuts,
                dayu_platform._outcome_projection_json_v1((to_jsonb(e.src)||fields.value)
                    -ARRAY['brief_input_sha256','input_item_sha256']))))) ORDER BY e.ordinal)
      INTO expected_items
    FROM (SELECT s AS src,row_number() OVER (ORDER BY array_position(kinds,s.source_kind::text),
                 s.source_sha256 COLLATE "C")-1 AS ordinal
          FROM dayu_platform._read_brief_source_items_v1(common,settlement,incident) s) e
    CROSS JOIN LATERAL (SELECT jsonb_build_object('brief_input_id',p_brief,'brief_input_version',p_version,
        'input_item_ordinal',e.ordinal,'created_at',brief.created_at) AS value) fields;
    IF items IS DISTINCT FROM expected_items OR cardinality(items) IS DISTINCT FROM brief.expected_item_count
       OR counts IS DISTINCT FROM ARRAY[brief.portfolio_outcome_item_count,brief.unit_outcome_item_count,
            brief.pair_delta_item_count,brief.calibration_item_count,1,brief.continuation_incident_item_count,
            brief.open_continuation_item_count,1,brief.assessment_claim_item_count,brief.safety_incident_item_count,
            brief.billing_status_item_count]
       OR brief.item_manifest_root_sha256 IS DISTINCT FROM dayu_platform._outcome_cut_hash_v1(
            'DAYU_BRIEF_INPUT_MANIFEST_V1',frame||jsonb_build_array(cuts,policy.policy_bytes_sha256,manifest))
       OR NOT EXISTS (SELECT 1 FROM dayu_platform._brief_settlement_event_manifest_v1(settlement) m
            WHERE (m.last_ordinal,dayu_platform._outcome_cut_hash_v1('DAYU_BRIEF_SETTLEMENT_EVENTS_V1',
                    frame||jsonb_build_array(cuts,m.event_manifest)))
                =(brief.last_observed_event_ordinal,brief.last_observed_event_manifest_root_sha256)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT coalesce(jsonb_agg(jsonb_build_object(
        'obligation_id',(s.obligation_event).obligation_id,'event_ordinal',(s.obligation_event).event_ordinal,
        'event_sha256',(s.obligation_event).event_sha256,'knowledge_commit_ordinal',(s.obligation_event).knowledge_commit_ordinal,
        'economic_state',(s.obligation_event).new_economic_state,'enqueue_state',(s.obligation_event).new_enqueue_state,
        'open',s.is_open) ORDER BY (s.obligation_event).obligation_id),'[]')
    INTO settlement_view FROM dayu_platform._read_brief_settlement_cut_v1(common,settlement) s
    HAVING count(*) FILTER (WHERE (s.obligation_event).new_economic_state='SETTLED')>0
       AND count(*) FILTER (WHERE s.is_open)=0;
    IF settlement_view IS NULL OR brief.open_continuation_item_count<>0
       OR brief.continuation_incident_item_count<>0 THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='ELIGIBLE_BRIEF_EVIDENCE_SETTLED_SCOPE_REQUIRED';
    END IF;

    FOR a IN SELECT s.* FROM dayu_platform.agent_assessments s
        JOIN (SELECT DISTINCT i.ac_assessment_id,i.ac_assessment_version,i.ac_assessment_sha256
              FROM unnest(items) i WHERE i.source_kind='ASSESSMENT_CLAIM') l
          ON (s.assessment_id,s.assessment_version,s.assessment_sha256)
            =(l.ac_assessment_id,l.ac_assessment_version,l.ac_assessment_sha256)
        WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,s.state,s.row_version)
            =(p_tenant,common.experiment_id,common.experiment_version,common.experiment_config_sha256,'SEALED',1)
        ORDER BY s.decision_batch_id,s.unit_id,s.unit_version,s.assessment_id,s.assessment_version
    LOOP
        parsed:=dayu_platform._eligible_brief_claim_document_v1(a,common.horizon_id);
        IF NOT EXISTS (
            SELECT 1 FROM dayu_platform.agent_assessment_execution_evidence e
            WHERE (e.tenant_id,e.assessment_execution_evidence_id,e.evidence_version,e.evidence_sha256)
                =(a.tenant_id,a.assessment_execution_evidence_id,a.evidence_version,a.evidence_sha256)
              AND e.evidence_state IN ('VALIDATED','ABSTAINED') AND e.consumption_disposition='USABLE'
        ) OR a.content_root_sha256 IS DISTINCT FROM dayu_platform._outcome_cut_hash_v1(
            'DAYU_LOCAL_AGENT_ASSESSMENT_V1_PARSE',parsed) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        FOR leaf IN SELECT i.* FROM unnest(items) i
            JOIN dayu_platform.agent_assessment_claims c
              ON (c.tenant_id,c.assessment_id,c.assessment_version,c.claim_id,c.claim_sha256)
               =(i.tenant_id,i.ac_assessment_id,i.ac_assessment_version,i.ac_claim_id,i.ac_claim_sha256)
            WHERE i.source_kind='ASSESSMENT_CLAIM' AND (i.ac_assessment_id,i.ac_assessment_version)
                =(a.assessment_id,a.assessment_version) ORDER BY c.claim_ordinal
        LOOP
            SELECT jsonb_build_object('input_item_ordinal',leaf.input_item_ordinal,'input_item_sha256',leaf.input_item_sha256,
                'unit_id',leaf.ac_unit_id,'unit_version',leaf.ac_unit_version,'unit_sha256',leaf.ac_unit_sha256,
                'evidence_id',leaf.ac_assessment_execution_evidence_id,'evidence_version',leaf.ac_evidence_version,
                'evidence_sha256',leaf.ac_evidence_sha256,'assessment_id',a.assessment_id,'assessment_version',a.assessment_version,
                'assessment_sha256',a.assessment_sha256,'assessment_content_root_sha256',a.content_root_sha256,
                'claim_ordinal',c.claim_ordinal,'claim_id',c.claim_id,'claim_sha256',c.claim_sha256,
                'kind',c.claim_kind,'display_text',c.display_text,'citations',citations.documents)
            INTO STRICT item
            FROM dayu_platform.agent_assessment_claims c
            CROSS JOIN LATERAL (
                SELECT jsonb_agg(jsonb_build_object('citation_ordinal',t.citation_ordinal,'citation_sha256',t.citation_sha256,
                    'bundle_id',i.evidence_bundle_id,'bundle_version',i.evidence_bundle_version,
                    'bundle_sha256',i.evidence_bundle_sha256,'bundle_item_ordinal',i.item_ordinal,'item_sha256',i.item_sha256,
                    'artifact_id',i.artifact_id,'artifact_version',i.artifact_version,
                    'artifact_content_sha256',i.artifact_content_sha256) ORDER BY t.citation_ordinal) AS documents
                FROM dayu_platform.agent_assessment_citations t
                JOIN dayu_platform.quant_evidence_bundle_items i
                  ON (i.tenant_id,i.evidence_bundle_id,i.evidence_bundle_version,i.evidence_bundle_sha256,
                      i.item_ordinal,i.artifact_id,i.artifact_version,i.artifact_content_sha256,i.item_sha256)
                   =(t.tenant_id,t.evidence_bundle_id,t.evidence_bundle_version,t.evidence_bundle_sha256,
                     t.bundle_item_ordinal,t.artifact_id,t.artifact_version,t.artifact_content_sha256,t.item_sha256)
                WHERE (t.tenant_id,t.assessment_id,t.assessment_version,t.target_kind,t.target_claim_id)
                    =(c.tenant_id,c.assessment_id,c.assessment_version,'CLAIM',c.claim_id)
                HAVING count(*)>0
            ) citations
            WHERE (c.tenant_id,c.assessment_id,c.assessment_version,c.claim_id,c.claim_sha256)
                =(p_tenant,a.assessment_id,a.assessment_version,leaf.ac_claim_id,leaf.ac_claim_sha256);
            claims:=claims||jsonb_build_array(item);
        END LOOP;
    END LOOP;
    IF jsonb_array_length(claims)<>brief.assessment_claim_item_count THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    FOR leaf IN SELECT i.* FROM unnest(items) i WHERE i.source_kind='BILLING_STATUS' ORDER BY i.input_item_ordinal LOOP
        SELECT b.source_kind,b.request_receipt_sha256,r.cost_knowledge_commit_ordinal,r.cost_knowledge_commit_sha256,
               r.effective_charge_minor,r.currency,r.adjustment_minor,r.terminal_reservation_charged_minor,
               r.estimate_id,r.estimate_version,r.estimate_sha256 INTO STRICT bill
        FROM dayu_platform.provider_bill_matches b
        JOIN dayu_platform.model_invocation_cost_resolutions r
          ON (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,
              r.invocation_id,r.invocation_version,r.intent_sha256,r.billing_source_generation,
              r.billing_source_id,r.billing_source_version,r.billing_source_sha256,r.billing_status)
           =(b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
             b.invocation_id,b.invocation_version,b.intent_sha256,b.bill_match_generation,
             b.match_id,b.match_version,b.match_sha256,b.billing_status)
        WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
               b.invocation_id,b.invocation_version,b.intent_sha256,b.bill_match_generation,
               b.match_id,b.match_version,b.match_sha256,b.billing_status,
               r.cost_resolution_id,r.cost_resolution_version,r.cost_resolution_sha256,r.effective_cost_basis)
            =(p_tenant,common.experiment_id,common.experiment_version,common.experiment_config_sha256,
              leaf.bs_invocation_id,leaf.bs_invocation_version,leaf.bs_invocation_intent_sha256,leaf.bs_bill_match_generation,
              leaf.bs_match_id,leaf.bs_match_version,leaf.bs_match_sha256,leaf.bs_billing_status,
              leaf.bs_cost_resolution_id,leaf.bs_cost_resolution_version,leaf.bs_cost_resolution_sha256,leaf.bs_effective_cost_basis);
        SELECT jsonb_agg(jsonb_build_object('ordinal',e.entry_ordinal,'entry_sha256',e.entry_sha256,
            'recipient_kind',e.recipient_kind,'arm_code',e.arm_recipient_arm_code,
            'weight_ppm',coalesce(e.arm_weight_ppm,e.shared_weight_ppm),
            'allocated_minor',coalesce(e.arm_allocated_minor,e.shared_allocated_minor)) ORDER BY e.entry_ordinal)
        INTO item FROM dayu_platform.model_cost_set_entries e
        WHERE (e.tenant_id,e.cost_set_id,e.cost_set_version,e.cost_set_sha256,e.invocation_id,e.invocation_version,e.intent_sha256,
               e.cost_resolution_id,e.cost_resolution_version,e.cost_resolution_sha256)
            =(p_tenant,cost.cost_set_id,cost.cost_set_version,cost.cost_set_sha256,leaf.bs_invocation_id,leaf.bs_invocation_version,
              leaf.bs_invocation_intent_sha256,leaf.bs_cost_resolution_id,leaf.bs_cost_resolution_version,leaf.bs_cost_resolution_sha256);
        IF item IS NULL THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        bills:=bills||jsonb_build_array(jsonb_build_object(
            'input_item_ordinal',leaf.input_item_ordinal,'input_item_sha256',leaf.input_item_sha256,
            'invocation_id',leaf.bs_invocation_id,'invocation_version',leaf.bs_invocation_version,
            'invocation_intent_sha256',leaf.bs_invocation_intent_sha256,
            'cost_resolution_id',leaf.bs_cost_resolution_id,'cost_resolution_version',leaf.bs_cost_resolution_version,
            'cost_resolution_sha256',leaf.bs_cost_resolution_sha256,'cost_knowledge_commit_ordinal',bill.cost_knowledge_commit_ordinal,
            'cost_knowledge_commit_sha256',bill.cost_knowledge_commit_sha256,
            'bill_match_generation',leaf.bs_bill_match_generation,'bill_match_id',leaf.bs_match_id,
            'bill_match_version',leaf.bs_match_version,'bill_match_sha256',leaf.bs_match_sha256,
            'billing_source_kind',bill.source_kind,'request_receipt_sha256',bill.request_receipt_sha256,
            'effective_basis',leaf.bs_effective_cost_basis,'billing_status',leaf.bs_billing_status,
            'currency',bill.currency,'effective_minor',bill.effective_charge_minor,'resolution_delta_minor',bill.adjustment_minor,
            'terminal_reservation_charged_minor',bill.terminal_reservation_charged_minor,
            'configured_estimate_id',bill.estimate_id,'configured_estimate_version',bill.estimate_version,
            'configured_estimate_sha256',bill.estimate_sha256,
            'billing_limitation',CASE
                WHEN leaf.bs_effective_cost_basis='ACTUAL' AND leaf.bs_billing_status='MATCHED' THEN NULL
                ELSE 'ACTUAL_MATCHED_BILL_NOT_AVAILABLE_AT_CUT' END,'allocations',item));
    END LOOP;

    WITH family(ordinal,domain,source_rows,disclosure) AS (
        SELECT 1,'PORTFOLIO_OUTCOMES',
            jsonb_agg(dayu_platform._outcome_projection_json_v1(to_jsonb(o)) ORDER BY array_position(arms,o.arm_code::text)),
            jsonb_agg(jsonb_build_object('arm_id',o.arm_id,'arm_code',o.arm_code,'portfolio_id',o.portfolio_id,
                'portfolio_version',o.portfolio_version,'portfolio_sha256',o.portfolio_sha256,
                'portfolio_snapshot_sha256',o.portfolio_snapshot_sha256,'outcome_sha256',o.outcome_sha256,
                'return_ppm',o.return_ppm,'drawdown_ppm',o.drawdown_ppm,'turnover_ppm',o.turnover_ppm,
                'exposure_ppm',o.exposure_ppm,'fee_minor',o.fee_minor,'model_cost_minor',o.model_cost_minor)
                ORDER BY array_position(arms,o.arm_code::text))
        FROM dayu_platform.portfolio_outcomes o
        WHERE (o.tenant_id,o.outcome_snapshot_id,o.outcome_snapshot_version)
            =(p_tenant,common.outcome_snapshot_id,common.outcome_snapshot_version)
        UNION ALL
        SELECT 2,'UNIT_OUTCOMES',jsonb_agg(dayu_platform._outcome_projection_json_v1(to_jsonb(o))
                ORDER BY o.decision_batch_id,o.unit_id,o.unit_version,array_position(arms,o.arm_code::text)),
            jsonb_agg(jsonb_build_object('unit_id',o.unit_id,'unit_version',o.unit_version,'unit_sha256',o.unit_sha256,
                'arm_code',o.arm_code,'itt_state',o.itt_state,'eligibility',o.eligibility_result,
                'ineligible_reason',o.ineligible_reason,'missing_reason',o.missing_reason,
                'realized_metric_ppm',o.realized_metric_ppm,'outcome_sha256',o.outcome_sha256)
                ORDER BY o.decision_batch_id,o.unit_id,o.unit_version,array_position(arms,o.arm_code::text))
        FROM dayu_platform.unit_outcomes o
        WHERE (o.tenant_id,o.outcome_snapshot_id,o.outcome_snapshot_version)
            =(p_tenant,common.outcome_snapshot_id,common.outcome_snapshot_version)
        UNION ALL
        SELECT 3,'PAIR_COMPARISONS',jsonb_agg(dayu_platform._outcome_projection_json_v1(to_jsonb(o))
                ORDER BY o.decision_batch_id,o.unit_id,o.unit_version,
                  array_position(arms,o.left_arm_code::text),array_position(arms,o.right_arm_code::text)),
            jsonb_agg(jsonb_build_object('unit_id',o.unit_id,'unit_version',o.unit_version,'unit_sha256',o.unit_sha256,
                'left_arm_code',o.left_arm_code,'right_arm_code',o.right_arm_code,'comparison_state',o.comparison_state,
                'missing_reason',o.missing_reason,'metric_code',o.metric_code,'delta_value',o.delta_value::text,
                'comparison_sha256',o.comparison_sha256) ORDER BY o.decision_batch_id,o.unit_id,o.unit_version,
                  array_position(arms,o.left_arm_code::text),array_position(arms,o.right_arm_code::text))
        FROM dayu_platform.pair_deltas o
        WHERE (o.tenant_id,o.outcome_snapshot_id,o.outcome_snapshot_version)
            =(p_tenant,common.outcome_snapshot_id,common.outcome_snapshot_version)
        UNION ALL
        SELECT 4,'CALIBRATION_METRICS',jsonb_agg(dayu_platform._outcome_projection_json_v1(to_jsonb(o))
                ORDER BY o.metric_code COLLATE "C",o.decision_bucket COLLATE "C",o.confidence_lower_ppm,
                    o.confidence_upper_ppm,o.bucket_key_sha256 COLLATE "C"),
            jsonb_agg(jsonb_build_object('metric_code',o.metric_code,'decision_bucket',o.decision_bucket,
                'confidence_lower_ppm',o.confidence_lower_ppm,'confidence_upper_ppm',o.confidence_upper_ppm,
                'bucket_key_sha256',o.bucket_key_sha256,'denominator_count',o.denominator_count,
                'numerator_count',o.numerator_count,'weighted_error_sum_ppm',o.weighted_error_sum_ppm,
                'metric_value_ppm',o.metric_value_ppm,'metric_sha256',o.metric_sha256)
                ORDER BY o.metric_code COLLATE "C",o.decision_bucket COLLATE "C",o.confidence_lower_ppm,
                    o.confidence_upper_ppm,o.bucket_key_sha256 COLLATE "C")
        FROM dayu_platform.assessment_calibration_metrics o
        WHERE (o.tenant_id,o.outcome_snapshot_id,o.outcome_snapshot_version)
            =(p_tenant,common.outcome_snapshot_id,common.outcome_snapshot_version)
    )
    SELECT array_agg(dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_'||f.domain||'_V1',coalesce(f.source_rows,'[]'))
                     ORDER BY f.ordinal),
           jsonb_object_agg(lower(f.domain),coalesce(f.disclosure,'[]'))
    INTO roots,outcome_view FROM family f;
    IF roots IS DISTINCT FROM ARRAY[common.portfolio_outcome_manifest_root_sha256,common.unit_outcome_manifest_root_sha256,
                      common.pair_comparison_manifest_root_sha256,common.calibration_metric_manifest_root_sha256] THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT coalesce(jsonb_agg(jsonb_build_object('left_arm_code',g.left_arm,'right_arm_code',g.right_arm,
            'unit_count',g.total,'comparable_count',g.comparable,'missing_count',g.total-g.comparable)
            ORDER BY array_position(arms,g.left_arm),array_position(arms,g.right_arm)),'[]')
    INTO pair_census FROM (
        SELECT o.left_arm_code::text AS left_arm,o.right_arm_code::text AS right_arm,count(*) AS total,
            count(*) FILTER (WHERE o.comparison_state='COMPARABLE') AS comparable
        FROM dayu_platform.pair_deltas o
        WHERE (o.tenant_id,o.outcome_snapshot_id,o.outcome_snapshot_version)
            =(p_tenant,common.outcome_snapshot_id,common.outcome_snapshot_version)
        GROUP BY o.left_arm_code,o.right_arm_code
    ) g;
    SELECT coalesce(jsonb_agg(jsonb_build_object('rule_ordinal',t.rule_ordinal,'threshold_code',t.threshold_code,
        'purpose',t.purpose,'requirement_met',t.requirement_met,'pause_required',t.pause_required,
        'source_kind',t.source_kind,'source_sha256',t.source_sha256,
        'observed_value',dayu_platform.parse_pg_retained_canonical_document_v1(t.observed_value_bytes),
        'threshold_value',dayu_platform.parse_pg_retained_canonical_document_v1(t.threshold_value_bytes))
        ORDER BY t.rule_ordinal),'[]') INTO thresholds
    FROM dayu_platform._read_brief_threshold_observations_v1(common) t;
    IF brief.safety_incident_item_count>0 THEN
        trace:=dayu_platform._derive_proven_brief_pause_trace_v1(brief);
        trace_view:=jsonb_build_object('kind','DERIVED_INCIDENT_PAUSE_WITNESS','ordinal',trace.precedence_ordinal,
            'condition_code',trace.condition_code,'matched',trace.matched,'trace_sha256',trace.trace_sha256,
            'input_item_ordinal',trace.input_item_ordinal,'input_item_sha256',trace.input_item_sha256);
    END IF;
    item:=jsonb_build_object('schema','investment.eligible-brief-evidence','version',1,'common_boundary',frame,
        'policy_bytes_sha256',policy.policy_bytes_sha256,'brief_policy_sha256',brief.brief_policy_sha256,
        'evaluation_policy_sha256',brief.evaluation_policy_sha256,'input_id',p_brief,'input_version',p_version,
        'input_sha256',p_hash,'item_manifest_root_sha256',brief.item_manifest_root_sha256,'item_manifest',manifest,
        'cut_authority',cuts,'latest_settlement_events',settlement_view,
        'safety_incidents',(SELECT coalesce(jsonb_agg(jsonb_build_object(
            'id',i.si_incident_id,'version',i.si_incident_version,'kind',i.si_incident_kind,
            'state',i.si_incident_state,'commit_ordinal',i.si_incident_commit_ordinal,
            'incident_sha256',i.si_incident_sha256,'input_item_sha256',i.input_item_sha256)
            ORDER BY i.input_item_ordinal),'[]') FROM unnest(items) i WHERE i.source_kind='SAFETY_INCIDENT'),
        'assessment_claims',claims,'billing_limitation_mode',brief.billing_limitation_mode,
        'billing',bills,'cost_set',jsonb_build_object('currency',cost.cost_base_currency,
            'total_effective_minor',cost.total_effective_cost_minor,'entry_count',cost.expected_entry_count,
            'entry_manifest_root_sha256',cost.entry_manifest_root_sha256,
            'invocation_population_root_sha256',cost.invocation_population_manifest_root_sha256),
        'materialized_unit_count',common.materialized_unit_count,'paired_cohort_counts',pair_census,
        'outcomes',outcome_view,'policy_thresholds',thresholds,'required_gate_codes',
        policy.brief_policy_body->'required_external_gate_codes','matched_precedence_witness',trace_view);
    evidence_bytes:=dayu_platform.encode_pg_retained_json_value_v1(item::json,1);
    IF octet_length(evidence_bytes) NOT BETWEEN 1 AND 131072 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    evidence_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_ELIGIBLE_BRIEF_EVIDENCE_V1',
        frame||jsonb_build_array(policy.policy_bytes_sha256,p_hash,brief.item_manifest_root_sha256,item));
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._eligible_brief_claim_document_v1(dayu_platform.agent_assessments,text)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._build_eligible_brief_evidence_v1(uuid,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._eligible_brief_claim_document_v1(dayu_platform.agent_assessments,text),
    dayu_platform._build_eligible_brief_evidence_v1(uuid,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
