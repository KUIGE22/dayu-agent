-- 已审阅的 P09 V5 恢复判定。输入是已封存的 V2 Q68 和原生留存证据。
CREATE FUNCTION dayu_platform._build_p09_recovery_brief_v5(
    p_input dayu_platform.human_decision_brief_inputs,p_created_at timestamptz
) RETURNS TABLE(traces dayu_platform.human_decision_brief_precedence_traces[],brief dayu_platform.human_decision_briefs)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    review dayu_platform.staged_p09_recovery_registry_reviews_v5%ROWTYPE;
    policy_item dayu_platform.human_decision_brief_input_items%ROWTYPE;
    failed_item dayu_platform.human_decision_brief_input_items%ROWTYPE;
    pause_trace dayu_platform.human_decision_brief_precedence_traces%ROWTYPE;
    recovery_trace dayu_platform.human_decision_brief_precedence_traces%ROWTYPE;
    gate record;
    policy record;
    recovery record;
    recovery_body jsonb;
    same_cut_evidence jsonb;
    source_input jsonb;
    policy_ref jsonb;
    failure_ref jsonb;
    failure_evidence jsonb;
    diagnostics jsonb;
    diagnostic_root character(64);
    trace_manifest jsonb;
    frame jsonb;
    profile constant text:='P09_RECOVERY_CONTINUE_OPEN_OR_SAMPLE_V5';
    invalid constant text:='P09_BRIEF_RECOVERY_PROFILE_UNAVAILABLE';
BEGIN
    PERFORM dayu_platform._assert_p09_recovery_profile_v5();
    IF (p_input.state='SEALED' AND p_input.row_version=1 AND p_input.brief_input_version=2
        AND p_input.knowledge_commit_ordinal>0 AND p_input.open_continuation_item_count=1
        AND p_input.incident_commit_ordinal=0 AND p_input.safety_incident_item_count=0
        AND p_input.continuation_incident_item_count=0 AND isfinite(p_created_at)
        AND p_created_at>=p_input.sealed_at AND p_created_at<=clock_timestamp()) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256,s.snapshot_state,s.row_version)
        =(p_input.tenant_id,p_input.experiment_id,p_input.experiment_version,p_input.experiment_config_sha256,
          p_input.outcome_snapshot_id,p_input.outcome_snapshot_version,p_input.outcome_snapshot_sha256,'SEALED',2)
      AND s.cost_set_state='SEALED' AND s.expected_forward_snapshot_count>0;
    SELECT a.* INTO STRICT review FROM dayu_platform.staged_p09_recovery_registry_reviews_v5 a
    JOIN dayu_platform.staged_brief_external_gate_approvals_v1 g
      ON (g.tenant_id,g.experiment_id,g.experiment_version,g.experiment_config_sha256,g.profile_version,
          g.policy_bytes_sha256,g.review_id)=(a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,
          a.gate_profile_version,a.policy_bytes_sha256,a.gate_review_id)
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,a.profile_version)
        =(common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256,5)
      AND a.approved_at>=g.approved_at;
    SELECT * INTO STRICT policy FROM dayu_platform._read_brief_policy_authority_v1(common);
    SELECT * INTO STRICT gate FROM dayu_platform._read_brief_ledger_external_gate_v1(common);
    IF (review.policy_bytes_sha256=policy.policy_bytes_sha256 AND review.registry_sha256=dayu_platform._outcome_cut_hash_v1(
            'DAYU_P09_RECOVERY_REGISTRY_V5',dayu_platform._p09_recovery_registry_manifest_v5())
        AND review.approved_at<least(common.created_at,common.return_observation_end_at)
        AND gate.gate_code='LEDGER_CUT_REPLAY_EXACT' AND gate.profile_code='NATIVE_LEDGER_PREFIX_V1'
        AND gate.profile_version=1 AND NOT gate.full_registry_ready
        AND policy.brief_policy_body->'threshold_rules'='[]'::jsonb
        AND policy.brief_policy_body->'security_audit_receipt_required'='false'::jsonb) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;

    -- 由原 V2 封存计划逐行验证 Q72，恢复读取器再计算全前缀的统计量。
    SELECT * INTO STRICT recovery FROM dayu_platform._read_brief_p09_recovery_metrics_v1(
        p_input.tenant_id,p_input.brief_input_id,p_input.brief_input_version,p_input.brief_input_sha256);
    recovery_body:=dayu_platform.parse_pg_retained_canonical_document_v1(recovery.evidence_bytes)::jsonb;
    SELECT i.* INTO STRICT policy_item FROM dayu_platform.human_decision_brief_input_items i
    WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version,i.brief_input_sha256,i.source_kind)
        =(p_input.tenant_id,p_input.brief_input_id,p_input.brief_input_version,p_input.brief_input_sha256,'POLICY_SNAPSHOT');
    SELECT i.* INTO STRICT failed_item FROM dayu_platform.human_decision_brief_input_items i
    WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version,i.brief_input_sha256,i.source_kind)
        =(p_input.tenant_id,p_input.brief_input_id,p_input.brief_input_version,p_input.brief_input_sha256,'OPEN_CONTINUATION');
    IF (failed_item.continuation_subtype='FAILED_CLOSED_OBLIGATION' AND failed_item.oc_economic_state='FAILED_CLOSED'
        AND failed_item.oc_event_kind='FAILED_CLOSED' AND failed_item.oc_overdue AND recovery.open_continuation_overdue
        AND failed_item.oc_observed_as_of_at=p_input.settlement_observation_cutoff_at
        AND common.return_observation_start_at<=failed_item.oc_original_available_at
        AND failed_item.oc_original_available_at<common.return_observation_end_at
        AND EXISTS (
            SELECT 1 FROM dayu_platform.unit_outcomes u
            WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
                   u.outcome_snapshot_id,u.outcome_snapshot_version,u.outcome_snapshot_sha256,
                   u.arm_id,u.arm_code,u.unit_id,u.unit_version,u.unit_sha256,
                   u.eligible_observation_receipt_id,u.eligible_observation_receipt_version,u.eligible_observation_receipt_sha256)
                =(common.tenant_id,common.experiment_id,common.experiment_version,common.experiment_config_sha256,
                  common.outcome_snapshot_id,common.outcome_snapshot_version,common.outcome_snapshot_sha256,
                  failed_item.oc_arm_id,failed_item.oc_arm_code,failed_item.oc_unit_id,failed_item.oc_unit_version,
                  failed_item.oc_unit_sha256,failed_item.oc_checkpoint_observation_receipt_id,
                  failed_item.oc_checkpoint_observation_receipt_version,failed_item.oc_checkpoint_observation_receipt_sha256)
              AND CASE WHEN common.as_of_at<failed_item.oc_business_effective_at THEN
                  (u.itt_state,u.missing_reason,u.eligible_observed_checkpoint_state)
                    =('OUTCOME_MISSING','SETTLEMENT_PENDING_AT_CUT','SETTLEMENT_DELEGATED')
              ELSE
                  (u.itt_state,u.missing_reason,u.eligible_observed_checkpoint_state)
                    =('EXECUTION_FAILED','SETTLEMENT_DEADLINE_EXCEEDED','FAILED_CLOSED')
              END
        )
        AND failed_item.oc_deadline_at<=failed_item.oc_business_effective_at
        AND failed_item.oc_business_effective_at<=p_input.settlement_observation_cutoff_at
        AND recovery.matured_count>recovery.successful_count
        AND EXISTS (SELECT 1 FROM jsonb_array_elements(recovery_body->'members') m
            WHERE (m->>'obligation_id',m->>'first_terminal_event_sha256',m->>'latest_event_sha256',
                   m->>'first_terminal_state',m->>'latest_state',m->>'open_input_item_sha256')
                =(failed_item.oc_obligation_id::text,failed_item.oc_obligation_event_sha256::text,
                  failed_item.oc_obligation_event_sha256::text,'FAILED_CLOSED','FAILED_CLOSED',failed_item.input_item_sha256::text)
              AND m->'metrics' @> '{"in_epoch":true,"is_open":true,"overdue":true,"matured":true,"successful":false}'::jsonb)
    ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;

    -- 各已发送账单由 Q72 封存计划全量验证。存在强制暂停原因时本发行范围不适用。
    IF EXISTS (SELECT 1 FROM dayu_platform.human_decision_brief_input_items i
        WHERE (i.tenant_id,i.brief_input_id,i.brief_input_version,i.brief_input_sha256,i.source_kind)
            =(p_input.tenant_id,p_input.brief_input_id,p_input.brief_input_version,p_input.brief_input_sha256,'BILLING_STATUS')
          AND (i.bs_billing_status='CONFLICT' OR (p_input.billing_limitation_mode='REQUIRE_ACTUAL_ALWAYS'
                 AND (i.bs_effective_cost_basis,i.bs_billing_status) IS DISTINCT FROM ('ACTUAL','MATCHED')))) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;

    -- 保留较早 Q53 的三臂结果与缺失状态，V4 的内容读取器不依赖当前结算投影。
    same_cut_evidence:=jsonb_set(dayu_platform._render_p09_settled_eligible_v4(p_input,common),'{schema}',
        to_jsonb('investment.p09-same-cut-eligible-evidence'::text));
    source_input:=jsonb_build_object('brief_input_id',p_input.brief_input_id,
        'brief_input_version',p_input.brief_input_version,'brief_input_sha256',p_input.brief_input_sha256);
    policy_ref:=jsonb_build_object('input_item_ordinal',policy_item.input_item_ordinal,
        'source_kind',policy_item.source_kind,'input_item_sha256',policy_item.input_item_sha256);
    failure_ref:=jsonb_build_object('input_item_ordinal',failed_item.input_item_ordinal,
        'source_kind',failed_item.source_kind,'input_item_sha256',failed_item.input_item_sha256);
    failure_evidence:=jsonb_build_object('source',failure_ref,'source_sha256',failed_item.source_sha256,
        'continuation_subtype',failed_item.continuation_subtype,'economic_state',failed_item.oc_economic_state,
        'obligation_id',failed_item.oc_obligation_id,'event_ordinal',failed_item.oc_obligation_event_ordinal,
        'event_kind',failed_item.oc_event_kind,'event_sha256',failed_item.oc_obligation_event_sha256,
        'knowledge_commit_ordinal',failed_item.oc_knowledge_commit_ordinal,
        'knowledge_manifest_root_sha256',failed_item.oc_knowledge_manifest_root_sha256,
        'knowledge_commit_sha256',failed_item.oc_knowledge_commit_sha256,
        'job_run_id',failed_item.oc_job_run_id,'request_receipt_id',failed_item.oc_job_request_receipt_id,
        'request_receipt_version',failed_item.oc_job_request_receipt_version,
        'request_receipt_sha256',failed_item.oc_job_request_receipt_sha256,
        'checkpoint_id',failed_item.oc_checkpoint_id,'checkpoint_version',failed_item.oc_checkpoint_version,
        'checkpoint_observation_receipt_id',failed_item.oc_checkpoint_observation_receipt_id,
        'checkpoint_observation_receipt_version',failed_item.oc_checkpoint_observation_receipt_version,
        'checkpoint_observation_receipt_sha256',failed_item.oc_checkpoint_observation_receipt_sha256,
        'economic_cut_at',dayu_platform.knowledge_timestamp_json_v1(common.as_of_at)::jsonb,
        'business_effective_at',dayu_platform.knowledge_timestamp_json_v1(failed_item.oc_business_effective_at)::jsonb,
        'observed_at',dayu_platform.knowledge_timestamp_json_v1(failed_item.oc_observed_as_of_at)::jsonb,
        'original_available_at',dayu_platform.knowledge_timestamp_json_v1(failed_item.oc_original_available_at)::jsonb,
        'deadline_at',dayu_platform.knowledge_timestamp_json_v1(failed_item.oc_deadline_at)::jsonb,
        'age_us',failed_item.oc_age_us,'recovery_slo_us',failed_item.oc_recovery_slo_us,'overdue',failed_item.oc_overdue);
    diagnostics:=jsonb_build_object('scope',profile,'policy_bytes_sha256',policy.policy_bytes_sha256,
        'ledger_gate_evidence_sha256',gate.evidence_sha256,'recovery_evidence_sha256',recovery.evidence_sha256,
        'pause',jsonb_build_object('condition_value',false,'policy_source',policy_ref,
            'incident_commit_ordinal',p_input.incident_commit_ordinal,'safety_incident_item_count',p_input.safety_incident_item_count,
            'billing_status_item_count',p_input.billing_status_item_count,'billing_conflict',false,'billing_actual_always_breach',false,
            'security_audit_receipt_required',false,'threshold_rule_count',0),
        'readiness',jsonb_build_object('condition_value',true,'primary_source',failure_ref,
            'open_continuation_item_count',p_input.open_continuation_item_count,
            'open_continuation_overdue',recovery.open_continuation_overdue,'recovery_slo_met',recovery.recovery_slo_met,
            'minimum_matured_met',recovery.minimum_matured_met,'minimum_success_rate_met',recovery.minimum_success_rate_met,
            'minimum_epoch_duration_met',recovery.minimum_epoch_duration_met,
            'materialized_unit_count',common.materialized_unit_count,
            'minimum_materialized_unit_count',policy.brief_policy_body->'minimum_materialized_unit_count',
            'minimum_materialized_sample_met',common.materialized_unit_count>=
                (policy.brief_policy_body->>'minimum_materialized_unit_count')::bigint));
    frame:=jsonb_build_array(p_input.tenant_id,p_input.experiment_id,p_input.experiment_version,p_input.experiment_config_sha256,
        p_input.outcome_snapshot_id,p_input.outcome_snapshot_version,p_input.outcome_snapshot_sha256,p_input.horizon_id,
        dayu_platform.knowledge_timestamp_json_v1(p_input.cost_cutoff_at)::jsonb,p_input.cost_set_id,p_input.cost_set_version,
        p_input.cost_set_sha256,p_input.evaluation_version);
    diagnostic_root:=dayu_platform._outcome_cut_hash_v1('DAYU_P09_RECOVERY_DIAGNOSTICS_V5',
        frame||jsonb_build_array(source_input,diagnostics,failure_evidence));

    -- Q68 的事故知识截点由 diagnostics 绑定，Q69 的可空后缀仅供匹配事故使用。
    pause_trace:=jsonb_populate_record(pause_trace,to_jsonb(p_input)-ARRAY[
        'incident_commit_ordinal','incident_manifest_root_sha256','incident_commit_sha256']);
    pause_trace.precedence_ordinal:=0;
    pause_trace.condition_code:='PAUSE_SAFETY_OR_INTEGRITY';
    pause_trace.matched:=false;
    pause_trace.created_at:=p_created_at;
    pause_trace.input_item_ordinal:=policy_item.input_item_ordinal;
    pause_trace.input_item_sha256:=policy_item.input_item_sha256;
    pause_trace.observed_value_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema_name','investment.staged-p09-recovery-trace','schema_version',1,
        'source_input',source_input,'precedence_ordinal',0,'condition_code',pause_trace.condition_code,
        'condition_value',false,'primary_source',policy_ref,'primary_predicate',NULL,
        'primary_observed',json_build_object('kind','BOOLEAN','value',false),
        'bounded_diagnostic_root_sha256',diagnostic_root),1);
    pause_trace.threshold_value_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema_name','investment.staged-p09-recovery-threshold','schema_version',1,
        'precedence_ordinal',0,'required_condition_value',true,'primary_comparison','EQUAL',
        'primary_threshold',json_build_object('kind','BOOLEAN','value',true)),1);
    pause_trace.trace_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_P09_RECOVERY_TRACE_V5',frame||jsonb_build_array(
        dayu_platform._outcome_projection_json_v1(to_jsonb(pause_trace)-'trace_sha256')));

    recovery_trace:=pause_trace;
    recovery_trace.precedence_ordinal:=1;
    recovery_trace.condition_code:='CONTINUE_OPEN_OR_SAMPLE';
    recovery_trace.matched:=true;
    recovery_trace.created_at:=p_created_at;
    recovery_trace.input_item_ordinal:=failed_item.input_item_ordinal;
    recovery_trace.input_item_sha256:=failed_item.input_item_sha256;
    recovery_trace.observed_value_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema_name','investment.staged-p09-recovery-trace','schema_version',1,
        'source_input',source_input,'precedence_ordinal',1,'condition_code',recovery_trace.condition_code,
        'condition_value',true,'primary_source',failure_ref,'bounded_diagnostic_root_sha256',diagnostic_root,
        'primary_predicate',json_build_object('kind','SYSTEM_RULE','code','OPEN_CONTINUATION_OVERDUE'),
        'primary_observed',json_build_object('kind','BOOLEAN','value',true)),1);
    recovery_trace.threshold_value_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema_name','investment.staged-p09-recovery-threshold','schema_version',1,
        'precedence_ordinal',1,'required_condition_value',true,'primary_comparison','EQUAL',
        'primary_threshold',json_build_object('kind','BOOLEAN','value',false)),1);
    recovery_trace.trace_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_P09_RECOVERY_TRACE_V5',frame||jsonb_build_array(
        dayu_platform._outcome_projection_json_v1(to_jsonb(recovery_trace)-'trace_sha256')));
    traces:=ARRAY[pause_trace,recovery_trace];
    IF EXISTS (SELECT 1 FROM unnest(traces) t WHERE octet_length(t.observed_value_bytes) NOT BETWEEN 1 AND 4096
                   OR octet_length(t.threshold_value_bytes) NOT BETWEEN 1 AND 4096) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BOUNDED_BRIEF_PAIR_INVALID';
    END IF;
    SELECT jsonb_agg(jsonb_build_object('precedence_ordinal',t.precedence_ordinal,'trace_sha256',t.trace_sha256)
        ORDER BY t.precedence_ordinal) INTO trace_manifest FROM unnest(traces) t;

    brief:=jsonb_populate_record(brief,to_jsonb(p_input));
    brief.matched_precedence_ordinal:=recovery_trace.precedence_ordinal;
    brief.matched_trace_sha256:=recovery_trace.trace_sha256;
    brief.brief_version:=1;
    brief.verdict:='CONTINUE_SHADOW';
    brief.review_status:='REVIEW_REQUIRED';
    brief.executable:=false;
    brief.live_activation_allowed:=false;
    brief.writes_broker:=false;
    brief.algorithm_version:=5;
    brief.input_manifest_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_P09_RECOVERY_INPUT_V5',
        frame||jsonb_build_array(source_input,p_input.item_manifest_root_sha256,trace_manifest,
            policy.policy_bytes_sha256,review.registry_sha256,review.review_id,review.review_sha256,review.gate_review_id,
            gate.evidence_sha256,recovery.evidence_sha256,diagnostic_root,same_cut_evidence));
    brief.brief_id:=dayu_platform._economic_uuid_v1_internal(convert_to(
        dayu_platform._outcome_cut_hash_v1('DAYU_P09_RECOVERY_ID_V5',
            frame||jsonb_build_array(brief.input_manifest_sha256))::text,'UTF8'));
    brief.brief_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema','investment.bounded-human-brief','version',5,'scope',profile,
        'global_registry_ready',false,'registry_sha256',review.registry_sha256,'registry_review_id',review.review_id,
        'ledger_gate_evidence_sha256',gate.evidence_sha256,'p09_recovery_evidence_sha256',recovery.evidence_sha256,
        'p09_recovery_evidence',recovery_body,'failed_open_continuation',failure_evidence,'eligible_evidence',same_cut_evidence,
        'bounded_diagnostic_root_sha256',diagnostic_root,'diagnostics',diagnostics,'traces',trace_manifest,
        'matched_trace_sha256',brief.matched_trace_sha256,'verdict',brief.verdict,'review_status',brief.review_status,
        'executable',false,'live_activation_allowed',false,'writes_broker',false),1);
    IF octet_length(brief.brief_bytes) NOT BETWEEN 1 AND 131072 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='BOUNDED_BRIEF_PAIR_INVALID';
    END IF;
    brief.created_at:=p_created_at;
    brief.brief_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_P09_RECOVERY_ROW_V5',frame||jsonb_build_array(
        dayu_platform._outcome_projection_json_v1(to_jsonb(brief)-'brief_sha256')));
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._build_p09_recovery_brief_v5(dayu_platform.human_decision_brief_inputs,timestamptz)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._build_p09_recovery_brief_v5(dayu_platform.human_decision_brief_inputs,timestamptz)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
