-- Q72 记录真实截止失败后尚未逆转的义务。Q53/Q56/Q76 的原经济观察保持原截点。
CREATE FUNCTION dayu_platform._read_brief_failed_deadline_items_v2(
    p_common dayu_platform.common_outcome_snapshots,
    p_cut dayu_platform.settlement_knowledge_commits,
    p_observed_at timestamptz
) RETURNS SETOF dayu_platform.human_decision_brief_input_items
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    selected record;
    event_commit dayu_platform.settlement_knowledge_commits%ROWTYPE;
    earlier_cut dayu_platform.settlement_knowledge_commits%ROWTYPE;
    e dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    confirmed dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    cp dayu_platform.unit_arm_checkpoint_observation_receipts%ROWTYPE;
    failure_checkpoint dayu_platform.unit_arm_continuation_checkpoints;
    u dayu_platform.unit_outcomes%ROWTYPE;
    rebuilt dayu_platform.unit_outcomes%ROWTYPE;
    q77 dayu_platform.settlement_job_request_receipts%ROWTYPE;
    unsealed dayu_platform.settlement_job_request_receipts;
    item dayu_platform.human_decision_brief_input_items;
    policy record;
    slo bigint;
    age_us numeric;
    common_frame jsonb;
    invalid constant text:='BRIEF_FAILED_DEADLINE_CONTINUATION_INVALID';
BEGIN
    PERFORM dayu_platform._assert_brief_source_observation_v2(p_common,p_cut,p_observed_at);
    IF (p_common.snapshot_state,p_common.row_version,p_common.cost_set_state)
        IS DISTINCT FROM ('SEALED',2,'SEALED') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT x.* INTO STRICT policy FROM dayu_platform._read_brief_policy_authority_v1(p_common) x;
    PERFORM dayu_platform._rr_t_briefpolicybodyv1_204aa1c9(policy.brief_policy_body::json);
    slo:=(policy.brief_policy_body->'recovery'->>'recovery_slo_us')::bigint;
    common_frame:=jsonb_build_array(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,
        p_common.experiment_config_sha256,p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,
        p_common.outcome_snapshot_sha256,p_common.horizon_id,
        dayu_platform.knowledge_timestamp_json_v1(p_common.cost_cutoff_at)::jsonb,
        p_common.cost_set_id,p_common.cost_set_version,p_common.cost_set_sha256,p_common.evaluation_version);
    FOR selected IN SELECT x.* FROM dayu_platform._read_brief_settlement_cut_v1(p_common,p_cut) x
        WHERE x.is_open AND (x.obligation_event).new_economic_state='FAILED_CLOSED'
    LOOP
        e:=selected.obligation_event;
        IF (e.arm_code='Q0' AND e.event_kind='FAILED_CLOSED' AND e.event_ordinal=2
            AND e.continuation_generation=0 AND e.new_enqueue_state='CONFIRMED'
            AND e.original_available_at<e.deadline_at AND e.deadline_at<=e.business_effective_at
            AND e.business_effective_at=e.created_at AND e.created_at<=p_observed_at) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        SELECT k.* INTO STRICT event_commit FROM dayu_platform.settlement_knowledge_commits k
        WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,
               k.knowledge_commit_ordinal,k.knowledge_manifest_root_sha256,k.knowledge_commit_sha256,
               k.obligation_id,k.obligation_event_ordinal,k.obligation_event_sha256)
            =(e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,
              e.knowledge_commit_ordinal,e.knowledge_manifest_root_sha256,e.knowledge_commit_sha256,
              e.obligation_id,e.event_ordinal,e.event_sha256);
        SELECT (x.checkpoint).* INTO STRICT failure_checkpoint
        FROM dayu_platform._read_p09_deadline_terminal_witness_v1(e,event_commit) x;
        SELECT k.* INTO STRICT earlier_cut FROM dayu_platform.settlement_knowledge_commits k
        WHERE (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,
               k.knowledge_commit_ordinal,k.knowledge_manifest_root_sha256,k.knowledge_commit_sha256)
            =(event_commit.tenant_id,event_commit.experiment_id,event_commit.experiment_version,
              event_commit.experiment_config_sha256,event_commit.prior_knowledge_commit_ordinal,
              event_commit.prior_knowledge_manifest_root_sha256,event_commit.prior_knowledge_commit_sha256)
          AND k.knowledge_commit_ordinal=e.knowledge_commit_ordinal-1;
        SELECT x.* INTO STRICT confirmed FROM dayu_platform.shadow_settlement_obligation_events x
        WHERE (x.tenant_id,x.obligation_id,x.event_ordinal,x.event_sha256,x.event_kind)
            =(e.tenant_id,e.obligation_id,1,e.prior_event_sha256,'ENQUEUE_CONFIRMED')
          AND x.knowledge_commit_ordinal<=earlier_cut.knowledge_commit_ordinal;
        IF ((confirmed.new_enqueue_state,confirmed.new_economic_state,confirmed.new_row_version,
             confirmed.new_continuation_sha256,confirmed.continuation_generation,confirmed.generation_chain_root_sha256,
             confirmed.job_run_id,confirmed.continuation_request_identity_sha256,confirmed.job_request_receipt_id,
             confirmed.job_request_receipt_version,confirmed.job_request_receipt_sha256,
             confirmed.calendar_snapshot_sha256,confirmed.original_available_at,confirmed.deadline_at)
            =(e.prior_enqueue_state,e.prior_economic_state,e.prior_row_version,e.prior_continuation_sha256,
              e.continuation_generation,e.generation_chain_root_sha256,e.job_run_id,e.continuation_request_identity_sha256,
              e.job_request_receipt_id,e.job_request_receipt_version,e.job_request_receipt_sha256,
              e.calendar_snapshot_sha256,e.original_available_at,e.deadline_at)
            AND confirmed.created_at<=p_common.as_of_at) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;

        IF p_common.as_of_at<e.created_at THEN
            -- SEALED 只进入已提交 Q76 的读回路径；以前驱 K 查原 Q56 的委托观察。
            cp:=dayu_platform._observe_brief_pending_checkpoint_v1(p_common,earlier_cut,e.obligation_id);
            SELECT x.* INTO STRICT u FROM dayu_platform.unit_outcomes x
            WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
                   x.outcome_snapshot_id,x.outcome_snapshot_version,x.outcome_snapshot_sha256,
                   x.decision_batch_id,x.decision_batch_version,x.decision_batch_sha256,x.unit_id,x.unit_version,
                   x.unit_sha256,x.candidate_id,x.security_id,x.arm_id,x.arm_code)
                =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
                  p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256,
                  e.decision_batch_id,e.decision_batch_version,e.decision_batch_sha256,e.unit_id,e.unit_version,
                  e.unit_sha256,e.candidate_id,e.security_id,e.arm_id,e.arm_code)
              AND (x.eligible_source_portfolio_id,x.eligible_source_portfolio_version,x.eligible_source_portfolio_sha256,
                   x.eligible_execution_window_id)
                =(e.portfolio_id,e.portfolio_version,e.portfolio_sha256,e.execution_window_id)
              AND (x.eligible_checkpoint_id,x.eligible_checkpoint_version,x.eligible_observed_checkpoint_sha256,
                   x.eligible_observation_receipt_id,x.eligible_observation_receipt_version,x.eligible_observation_receipt_sha256)
                =(cp.checkpoint_id,cp.checkpoint_version,cp.observed_checkpoint_sha256,
                  cp.observation_receipt_id,cp.observation_receipt_version,cp.observation_receipt_sha256)
              AND (x.eligibility_result,x.itt_state,x.missing_reason,x.eligible_observed_checkpoint_state)
                =('ELIGIBLE','OUTCOME_MISSING','SETTLEMENT_PENDING_AT_CUT','SETTLEMENT_DELEGATED')
              AND x.eligible_observed_failure_code IS NULL;
            IF ((cp.observed_checkpoint_state,cp.observed_at,cp.created_at)
                =('SETTLEMENT_DELEGATED',p_common.as_of_at,p_common.cut_sealed_at)
                AND cp.created_at<=e.created_at AND cp.observed_failure_code IS NULL
                AND (failure_checkpoint.tenant_id,failure_checkpoint.checkpoint_id,failure_checkpoint.checkpoint_version,
                     failure_checkpoint.state,failure_checkpoint.failure_code)
                    =(cp.tenant_id,cp.checkpoint_id,cp.checkpoint_version,'FAILED_CLOSED','SETTLEMENT_DEADLINE_EXCEEDED')
                AND failure_checkpoint.row_version::numeric=cp.observed_row_version::numeric+1
                AND failure_checkpoint.closed_at<=cp.observed_at) IS NOT TRUE THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
        ELSE
            -- 截点前的失败复验 Q53 已封存 Q56/Q76。该路线不读取委托时的旧观察。
            IF to_regprocedure('dayu_platform._unit_deadline_failure_expected_v1(dayu_platform.common_outcome_snapshots,uuid,bigint,character)') IS NULL THEN
                RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='BRIEF_CONTINUATION_INCIDENT_SOURCE_UNAVAILABLE';
            END IF;
            SELECT x.* INTO STRICT u FROM dayu_platform.unit_outcomes x
            WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
                   x.outcome_snapshot_id,x.outcome_snapshot_version,x.outcome_snapshot_sha256,
                   x.decision_batch_id,x.decision_batch_version,x.decision_batch_sha256,x.unit_id,x.unit_version,
                   x.unit_sha256,x.candidate_id,x.security_id,x.arm_id,x.arm_code)
                =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
                  p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256,
                  e.decision_batch_id,e.decision_batch_version,e.decision_batch_sha256,e.unit_id,e.unit_version,
                  e.unit_sha256,e.candidate_id,e.security_id,e.arm_id,e.arm_code)
              AND (x.itt_state,x.missing_reason,x.eligible_observed_checkpoint_state)
                =('EXECUTION_FAILED','SETTLEMENT_DEADLINE_EXCEEDED','FAILED_CLOSED');
            rebuilt:=dayu_platform._unit_deadline_failure_expected_v1(p_common,e.unit_id,e.unit_version,e.unit_sha256);
            IF NOT isfinite(u.created_at) OR u.created_at<rebuilt.created_at OR u.created_at>p_common.sealed_at THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            rebuilt.created_at:=u.created_at;
            rebuilt.outcome_sha256:=dayu_platform._unit_deadline_failure_hash_v1(rebuilt);
            IF rebuilt IS DISTINCT FROM u THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            SELECT x.* INTO STRICT cp FROM dayu_platform.unit_arm_checkpoint_observation_receipts x
            WHERE (x.tenant_id,x.observation_receipt_id,x.observation_receipt_version,x.observation_receipt_sha256)
                =(u.tenant_id,u.eligible_observation_receipt_id,u.eligible_observation_receipt_version,
                  u.eligible_observation_receipt_sha256)
              AND (x.checkpoint_id,x.checkpoint_version,x.observed_checkpoint_sha256,x.observed_row_version)
                =(failure_checkpoint.checkpoint_id,failure_checkpoint.checkpoint_version,
                  failure_checkpoint.checkpoint_sha256,failure_checkpoint.row_version);
        END IF;

        SELECT x.* INTO STRICT q77 FROM dayu_platform.settlement_job_request_receipts x
        WHERE (x.tenant_id,x.job_run_id,x.request_identity_sha256,x.request_receipt_id,x.request_receipt_version,
               x.request_receipt_sha256,x.original_available_at,x.deadline_at)
            =(e.tenant_id,e.job_run_id,e.continuation_request_identity_sha256,e.job_request_receipt_id,
              e.job_request_receipt_version,e.job_request_receipt_sha256,e.original_available_at,e.deadline_at);
        unsealed:=q77;
        unsealed.request_receipt_id:=NULL;
        unsealed.request_receipt_sha256:=NULL;
        IF q77.created_at IS DISTINCT FROM confirmed.created_at
           OR q77 IS DISTINCT FROM dayu_platform._stage_o15_q77_seal_v1(unsealed) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        age_us:=greatest(0,extract(epoch FROM (p_observed_at-e.original_available_at))*1000000);
        IF (isfinite(e.original_available_at) AND isfinite(e.deadline_at)
            AND slo>=0 AND age_us<=9223372036854775807 AND age_us=trunc(age_us)) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        item:=jsonb_populate_record(NULL::dayu_platform.human_decision_brief_input_items,(to_jsonb(p_common)-'created_at')
            ||jsonb_build_object('source_kind','OPEN_CONTINUATION','continuation_subtype','FAILED_CLOSED_OBLIGATION',
                'oc_decision_batch_id',e.decision_batch_id,'oc_decision_batch_version',e.decision_batch_version,
                'oc_decision_batch_sha256',e.decision_batch_sha256,'oc_arm_id',e.arm_id,'oc_arm_code',e.arm_code,
                'oc_portfolio_id',e.portfolio_id,'oc_portfolio_version',e.portfolio_version,'oc_portfolio_sha256',e.portfolio_sha256,
                'oc_unit_id',e.unit_id,'oc_unit_version',e.unit_version,'oc_unit_sha256',e.unit_sha256,
                'oc_candidate_id',e.candidate_id,'oc_security_id',e.security_id,'oc_execution_window_id',e.execution_window_id,
                'oc_order_id',e.order_id,'oc_order_version',e.order_version,'oc_order_sha256',e.order_sha256,
                'oc_fill_id',e.fill_id,'oc_fill_ordinal',e.fill_ordinal,'oc_fill_sha256',e.fill_sha256,
                'oc_obligation_id',e.obligation_id,'oc_lot_id',e.lot_id,'oc_lot_creation_sha256',e.lot_creation_sha256,
                'oc_lot_projection_receipt_id',e.lot_projection_receipt_id,'oc_lot_projection_receipt_version',e.lot_projection_receipt_version,
                'oc_lot_observed_row_version',e.lot_observed_row_version,'oc_lot_observed_projection_sha256',e.lot_observed_projection_sha256,
                'oc_lot_projection_receipt_sha256',e.lot_projection_receipt_sha256,
                'oc_obligation_event_ordinal',e.event_ordinal,'oc_obligation_event_sha256',e.event_sha256,
                'oc_event_kind',e.event_kind,'oc_business_effective_at',e.business_effective_at,
                'oc_knowledge_commit_ordinal',e.knowledge_commit_ordinal,
                'oc_knowledge_manifest_root_sha256',e.knowledge_manifest_root_sha256,'oc_knowledge_commit_sha256',e.knowledge_commit_sha256,
                'oc_obligation_row_version',e.new_row_version,'oc_obligation_continuation_sha256',e.new_continuation_sha256,
                'oc_calendar_snapshot_sha256',e.calendar_snapshot_sha256,'oc_continuation_generation',e.continuation_generation,
                'oc_continuation_request_identity_sha256',e.continuation_request_identity_sha256,
                'oc_generation_chain_root_sha256',e.generation_chain_root_sha256,'oc_enqueue_state',e.new_enqueue_state,
                'oc_job_run_id',e.job_run_id,'oc_job_request_receipt_id',e.job_request_receipt_id,
                'oc_job_request_receipt_version',e.job_request_receipt_version,'oc_job_request_receipt_sha256',e.job_request_receipt_sha256)
            ||jsonb_build_object('oc_economic_state',e.new_economic_state,'oc_original_available_at',e.original_available_at,
                'oc_deadline_at',e.deadline_at,'oc_checkpoint_decision_batch_id',cp.decision_batch_id,
                'oc_checkpoint_decision_batch_version',cp.decision_batch_version,'oc_checkpoint_decision_batch_sha256',cp.decision_batch_sha256,
                'oc_checkpoint_unit_id',cp.unit_id,'oc_checkpoint_unit_version',cp.unit_version,'oc_checkpoint_unit_sha256',cp.unit_sha256,
                'oc_checkpoint_arm_id',cp.arm_id,'oc_checkpoint_arm_code',cp.arm_code,
                'oc_checkpoint_portfolio_id',cp.portfolio_id,'oc_checkpoint_portfolio_version',cp.portfolio_version,
                'oc_checkpoint_portfolio_sha256',cp.portfolio_sha256,'oc_checkpoint_execution_window_id',cp.execution_window_id,
                'oc_checkpoint_id',cp.checkpoint_id,'oc_checkpoint_version',cp.checkpoint_version,
                'oc_checkpoint_observation_receipt_id',cp.observation_receipt_id,
                'oc_checkpoint_observation_receipt_version',cp.observation_receipt_version,
                'oc_checkpoint_observation_receipt_sha256',cp.observation_receipt_sha256,
                'oc_observed_as_of_at',p_observed_at,'oc_age_us',age_us::bigint,'oc_recovery_slo_us',slo,
                'oc_overdue',age_us>slo OR p_observed_at>=e.deadline_at));
        item.source_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_STAGED_BRIEF_OPEN_CONTINUATION_SOURCE_V2',
            common_frame||jsonb_build_array(dayu_platform._outcome_projection_json_v1(to_jsonb(item)
                -ARRAY['source_sha256','input_item_sha256','created_at','input_item_ordinal',
                       'brief_input_id','brief_input_version','brief_input_sha256']),
                policy.policy_bytes_sha256,p_cut.knowledge_commit_ordinal,
                p_cut.knowledge_manifest_root_sha256,p_cut.knowledge_commit_sha256));
        RETURN NEXT item;
    END LOOP;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._read_brief_failed_deadline_items_v2(
    dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,timestamptz)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_brief_failed_deadline_items_v2(
    dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits,timestamptz)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
