-- O42 reads exact immutable OPEN_CONTINUATION evidence at either admitted common cut state.
CREATE FUNCTION dayu_platform._read_brief_pending_items_v1(
    p_common dayu_platform.common_outcome_snapshots,p_cut dayu_platform.settlement_knowledge_commits
) RETURNS SETOF dayu_platform.human_decision_brief_input_items
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    p dayu_platform.quant_policy_snapshots%ROWTYPE;
    envelope json;
    body_bytes bytea;
    policy json;
    p_digest char(64);
    r record;
    e dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    cp dayu_platform.unit_arm_checkpoint_observation_receipts%ROWTYPE;
    item dayu_platform.human_decision_brief_input_items%ROWTYPE;
    slo bigint;
    age_us numeric;
    common_frame jsonb;
    q77 dayu_platform.settlement_job_request_receipts%ROWTYPE;
    unsealed_q77 dayu_platform.settlement_job_request_receipts%ROWTYPE;
    invalid constant text:='BRIEF_PENDING_ITEM_SOURCE_INVALID';
BEGIN
    IF p_common.tenant_id IS NULL OR p_common.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='BRIEF_SETTLEMENT_CUT_REQUIRES_STABLE_SNAPSHOT';
    END IF;
    -- 只读入口绝不触发观察器的首写分支。
    IF ((p_common.snapshot_state,p_common.row_version) IN (('CUT_SEALED',1),('SEALED',2))
        AND p_common.cost_set_state='SEALED'
        AND isfinite(p_common.as_of_at) AND p_common.as_of_at<=p_common.cut_sealed_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF EXISTS (
        SELECT 1 FROM dayu_platform.common_outcome_ledger_cuts a
        WHERE (a.tenant_id,a.outcome_snapshot_id,a.outcome_snapshot_version)
            =(p_common.tenant_id,p_common.outcome_snapshot_id,p_common.outcome_snapshot_version)
          AND a.cut_transaction_snapshot_xid=pg_current_xact_id_if_assigned()::text::bigint
    ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='BRIEF_PENDING_ITEM_REQUIRES_COMMITTED_OBSERVATION';
    END IF;
    p_digest:=dayu_platform._stage_confidence_partition_parent_v1(
        p_common.tenant_id,p_common.policy_snapshot_id,p_common.policy_snapshot_version,p_common.policy_snapshot_sha256,
        p_common.threshold_policy_version,p_common.threshold_policy_sha256);
    SELECT x.* INTO STRICT p FROM dayu_platform.quant_policy_snapshots x
    WHERE (x.tenant_id,x.policy_snapshot_id,x.policy_snapshot_version,x.policy_snapshot_sha256,
           x.threshold_policy_version,x.threshold_policy_sha256,x.return_method_version,x.return_window_seconds,
           x.return_anchor_kind,x.return_anchor_timezone,x.brief_policy_version,x.brief_policy_sha256,x.billing_limitation_mode)
        =(p_common.tenant_id,p_common.policy_snapshot_id,p_common.policy_snapshot_version,p_common.policy_snapshot_sha256,
          p_common.threshold_policy_version,p_common.threshold_policy_sha256,p_common.return_method_version,p_common.return_window_seconds,
          p_common.return_anchor_kind,p_common.return_anchor_timezone,p_common.brief_policy_version,p_common.brief_policy_sha256,
          p_common.billing_limitation_mode)
      AND x.state='SEALED' AND x.sealed_at<=p_common.cut_sealed_at;
    envelope:=dayu_platform.parse_pg_retained_canonical_document_v1(p.policy_bytes)->'brief_policy';
    body_bytes:=dayu_platform.decode_pg_retained_canonical_base64_v1(envelope->>'canonical_bytes_base64');
    policy:=dayu_platform.parse_pg_retained_canonical_document_v1(body_bytes);
    IF (envelope->'schema')::jsonb IS DISTINCT FROM '{"schema_name":"investment.human-brief-policy","schema_version":1}'::jsonb
       OR p_common.brief_policy_version IS DISTINCT FROM 1::bigint
       OR p_digest::text IS DISTINCT FROM encode(sha256(p.policy_bytes),'hex')
       OR encode(sha256(body_bytes),'hex') IS DISTINCT FROM p_common.brief_policy_sha256::text
       OR (envelope->>'raw_sha256') IS DISTINCT FROM p_common.brief_policy_sha256::text THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._rr_t_briefpolicybodyv1_204aa1c9(policy);
    slo:=(policy->'recovery'->>'recovery_slo_us')::bigint;
    common_frame:=jsonb_build_array(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,
        p_common.experiment_config_sha256,p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,
        p_common.outcome_snapshot_sha256,p_common.horizon_id,
        dayu_platform.knowledge_timestamp_json_v1(p_common.cost_cutoff_at)::jsonb,
        p_common.cost_set_id,p_common.cost_set_version,p_common.cost_set_sha256,p_common.evaluation_version);
    FOR r IN SELECT x.* FROM dayu_platform._read_brief_settlement_cut_v1(p_common,p_cut) x WHERE x.is_open LOOP
        e:=r.obligation_event;
        cp:=dayu_platform._observe_brief_pending_checkpoint_v1(p_common,p_cut,e.obligation_id);
        IF p_common.snapshot_state='SEALED' AND cp.observed_checkpoint_state<>'SETTLEMENT_DELEGATED' THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='BRIEF_OPEN_CONTINUATION_SOURCE_UNAVAILABLE';
        END IF;
        IF e.new_enqueue_state='CONFIRMED' THEN
            SELECT x.* INTO STRICT q77 FROM dayu_platform.settlement_job_request_receipts x
            WHERE (x.tenant_id,x.job_run_id,x.request_identity_sha256,x.request_receipt_id,x.request_receipt_version,
                   x.request_receipt_sha256,x.original_available_at,x.deadline_at)
                =(e.tenant_id,e.job_run_id,e.continuation_request_identity_sha256,e.job_request_receipt_id,
                  e.job_request_receipt_version,e.job_request_receipt_sha256,e.original_available_at,e.deadline_at);
            unsealed_q77:=q77;
            unsealed_q77.request_receipt_id:=NULL;
            unsealed_q77.request_receipt_sha256:=NULL;
            IF q77.created_at IS DISTINCT FROM e.created_at
               OR q77 IS DISTINCT FROM dayu_platform._stage_o15_q77_seal_v1(unsealed_q77) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
        END IF;
        age_us:=greatest(0,extract(epoch FROM (p_common.as_of_at-e.original_available_at))*1000000);
        IF (isfinite(e.original_available_at) AND isfinite(e.deadline_at) AND e.deadline_at>e.original_available_at
            AND slo>=0 AND age_us<=9223372036854775807 AND age_us=trunc(age_us)) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        item:=jsonb_populate_record(NULL::dayu_platform.human_decision_brief_input_items,(to_jsonb(p_common)-'created_at')
            ||jsonb_build_object('source_kind','OPEN_CONTINUATION','continuation_subtype','PENDING_T1_OBLIGATION',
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
                'oc_observed_as_of_at',p_common.as_of_at,'oc_age_us',age_us::bigint,'oc_recovery_slo_us',slo,
                'oc_overdue',age_us>slo OR p_common.as_of_at>=e.deadline_at));
        item.source_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_STAGED_BRIEF_OPEN_CONTINUATION_SOURCE_V1',
            common_frame||jsonb_build_array(to_jsonb(item)-ARRAY['source_sha256','input_item_sha256','created_at',
                'input_item_ordinal','brief_input_id','brief_input_version','brief_input_sha256'],
                p_digest,p_cut.knowledge_commit_ordinal,p_cut.knowledge_manifest_root_sha256,p_cut.knowledge_commit_sha256));
        RETURN NEXT item;
    END LOOP;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._read_brief_pending_items_v1(dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_brief_pending_items_v1(
    dayu_platform.common_outcome_snapshots,dayu_platform.settlement_knowledge_commits)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
