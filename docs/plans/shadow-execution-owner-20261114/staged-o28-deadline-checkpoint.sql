-- 仅用于隔离 DEADLINE_CONFIRMED 的原生 Q48 状态边。O02 仍独立封存两种见证。

CREATE FUNCTION dayu_platform._encode_staged_o28_deadline_q048_v1(x dayu_platform.unit_arm_continuation_checkpoints)
RETURNS bytea LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT dayu_platform.c9_q048_full_native_fields_v1(
        x.tenant_id, x.experiment_id, x.experiment_version, x.experiment_config_sha256, x.decision_batch_id,
        x.decision_batch_version, x.decision_batch_sha256, x.unit_id, x.unit_version, x.unit_sha256,
        x.candidate_id, x.security_id, x.arm_id, x.arm_code, x.portfolio_id, x.portfolio_version,
        x.portfolio_sha256, x.checkpoint_id, x.checkpoint_version, x.assessment_execution_evidence_id,
        x.evidence_version, x.evidence_sha256, x.proposal_id, x.proposal_version, x.proposal_sha256,
        x.proposal_line_ordinal, x.proposal_line_sha256, x.eligibility_result, x.ineligible_reason,
        x.eligibility_policy_version, x.eligibility_policy_sha256, x.eligibility_input_sha256,
        x.eligibility_receipt_id, x.eligibility_receipt_version, x.eligibility_receipt_sha256,
        x.ineligible_finalization_receipt_id, x.ineligible_finalization_receipt_version,
        x.ineligible_finalization_receipt_sha256, x.ineligible_treatment_root_sha256,
        x.ineligible_proposal_line_root_sha256, x.execution_window_id, x.state, x.consumption_disposition,
        x.failure_code, x.created_decision_batch_id, x.created_decision_batch_version,
        x.created_decision_batch_sha256, x.created_unit_id, x.created_unit_version, x.created_unit_sha256,
        x.created_candidate_id, x.created_security_id, x.created_execution_window_id, x.created_effect_kind,
        x.created_effect_ordinal, x.created_effect_bundle_id, x.created_effect_bundle_version,
        x.created_effect_bundle_sha256, x.last_decision_batch_id, x.last_decision_batch_version,
        x.last_decision_batch_sha256, x.last_unit_id, x.last_unit_version, x.last_unit_sha256,
        x.last_candidate_id, x.last_security_id, x.last_execution_window_id, x.last_effect_kind,
        x.last_effect_ordinal, x.last_effect_bundle_id, x.last_effect_bundle_version, x.last_effect_bundle_sha256,
        x.supersession_version, x.checkpoint_sha256, x.row_version, x.created_at, x.closed_at
    )
$body$;

CREATE FUNCTION dayu_platform._encode_staged_o28_deadline_q075_v1(x dayu_platform.shadow_settlement_obligation_events)
RETURNS bytea LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT dayu_platform.c9_q075_full_native_fields_v1(
        x.tenant_id, x.experiment_id, x.experiment_version, x.experiment_config_sha256, x.decision_batch_id,
        x.decision_batch_version, x.decision_batch_sha256, x.arm_id, x.arm_code, x.portfolio_id,
        x.portfolio_version, x.portfolio_sha256, x.unit_id, x.unit_version, x.unit_sha256, x.candidate_id,
        x.security_id, x.execution_window_id, x.order_id, x.order_version, x.order_sha256, x.fill_id,
        x.fill_ordinal, x.fill_sha256, x.obligation_id, x.lot_id, x.lot_creation_sha256,
        x.lot_projection_receipt_id, x.lot_projection_receipt_version, x.lot_observed_row_version,
        x.lot_observed_projection_sha256, x.lot_projection_receipt_sha256, x.event_ordinal, x.event_kind,
        x.business_effective_at, x.knowledge_commit_ordinal, x.knowledge_manifest_root_sha256,
        x.knowledge_commit_sha256, x.prior_event_ordinal, x.prior_event_sha256, x.prior_row_version,
        x.prior_continuation_sha256, x.prior_enqueue_state, x.prior_economic_state, x.new_row_version,
        x.new_continuation_sha256, x.new_enqueue_state, x.new_economic_state, x.calendar_snapshot_sha256,
        x.continuation_generation, x.continuation_request_identity_sha256, x.generation_chain_root_sha256,
        x.job_run_id, x.job_request_receipt_id, x.job_request_receipt_version, x.job_request_receipt_sha256,
        x.original_available_at, x.deadline_at, x.event_sha256, x.created_at
    )
$body$;

CREATE FUNCTION dayu_platform._encode_staged_o28_deadline_q077_v1(x dayu_platform.settlement_job_request_receipts)
RETURNS bytea LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT dayu_platform.c9_q077_full_native_fields_v1(
        x.tenant_id, x.job_run_id, x.job_definition_id, x.job_type, x.payload_schema_name,
        x.payload_schema_version, x.max_attempts, x.retry_base_seconds, x.retry_max_seconds,
        x.lease_duration_seconds, x.idempotency_key, x.canonical_job_document_schema_name,
        x.canonical_job_document_schema_version, x.payload_bytes, x.payload_sha256, x.original_available_at,
        x.deadline_at, x.request_fingerprint, x.request_identity_sha256, x.request_receipt_id,
        x.request_receipt_version, x.request_receipt_sha256, x.created_at
    )
$body$;

CREATE FUNCTION dayu_platform._encode_staged_o28_deadline_q002_v1(x dayu_platform.quant_artifacts)
RETURNS bytea LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT dayu_platform.c9_q002_full_native_fields_v1(
        x.tenant_id, x.artifact_id, x.artifact_version, x.artifact_content_sha256, x.schema_name,
        x.schema_version, x.media_type, x.content_mode, x.inline_bytes, x.resource_reference_bytes,
        x.producer_receipt_schema_name, x.producer_receipt_schema_version, x.producer_receipt_bytes,
        x.producer_receipt_sha256, x.state, x.row_version, x.created_at, x.sealed_at
    )
$body$;

ALTER FUNCTION dayu_platform._encode_staged_o28_deadline_q048_v1(dayu_platform.unit_arm_continuation_checkpoints) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._encode_staged_o28_deadline_q075_v1(dayu_platform.shadow_settlement_obligation_events) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._encode_staged_o28_deadline_q077_v1(dayu_platform.settlement_job_request_receipts) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._encode_staged_o28_deadline_q002_v1(dayu_platform.quant_artifacts) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION
    dayu_platform._encode_staged_o28_deadline_q048_v1(dayu_platform.unit_arm_continuation_checkpoints),
    dayu_platform._encode_staged_o28_deadline_q075_v1(dayu_platform.shadow_settlement_obligation_events),
    dayu_platform._encode_staged_o28_deadline_q077_v1(dayu_platform.settlement_job_request_receipts),
    dayu_platform._encode_staged_o28_deadline_q002_v1(dayu_platform.quant_artifacts)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE FUNCTION dayu_platform._assert_staged_o28_deadline_predecessor_v1(
    p_before dayu_platform.unit_arm_continuation_checkpoints,
    p_event dayu_platform.shadow_settlement_obligation_events
) RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    retained record;
    pending dayu_platform.unit_arm_continuation_checkpoints;
    expected dayu_platform.unit_arm_continuation_checkpoints;
    confirmation dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    invalid constant text:='O28_DEADLINE_CHECKPOINT_SOURCE_INVALID';
BEGIN
    IF (p_before.tenant_id::text=current_setting('app.tenant_id',true) AND p_before.arm_code='Q0'
        AND p_before.tenant_id=p_event.tenant_id AND p_before.state IN ('FILLED_SETTLEMENT_PENDING','SETTLEMENT_DELEGATED')
        AND p_before.failure_code IS NULL AND p_before.row_version<9223372036854775807
        AND p_before.checkpoint_sha256=dayu_platform._normal_settlement_q048_hash_v1_internal(p_before)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF p_before.state='FILLED_SETTLEMENT_PENDING' THEN
        IF p_before.closed_at IS NOT NULL THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        RETURN;
    END IF;

    IF to_regclass('dayu_shadow_execution.settlement_delegation_receipts_v1') IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT e.* INTO STRICT confirmation FROM dayu_platform.shadow_settlement_obligation_events e
    WHERE (e.tenant_id,e.obligation_id,e.event_ordinal,e.event_kind)
        =(p_event.tenant_id,p_event.obligation_id,1,'ENQUEUE_CONFIRMED');
    SELECT d.* INTO STRICT retained FROM dayu_shadow_execution.settlement_delegation_receipts_v1 d
    WHERE (d.tenant_id,d.obligation_id)=(p_event.tenant_id,p_event.obligation_id);
    pending:=retained.checkpoint_before;
    IF (retained.checkpoint_after IS NOT DISTINCT FROM p_before
        AND p_event.event_kind IN ('ENQUEUE_CONFIRMED','FAILED_CLOSED')
        AND confirmation.event_sha256=CASE p_event.event_kind WHEN 'ENQUEUE_CONFIRMED'
                THEN p_event.event_sha256 ELSE p_event.prior_event_sha256 END
        AND confirmation.event_sha256::text=encode(sha256(
            dayu_platform.knowledge_settlement_content_preimage_v1(confirmation)),'hex')
        AND (retained.job_run_id,retained.request_identity_sha256,retained.request_receipt_id,
             retained.request_receipt_version,retained.request_receipt_sha256,retained.confirmation_event_sha256)
            =(p_event.job_run_id,p_event.continuation_request_identity_sha256,p_event.job_request_receipt_id,
              p_event.job_request_receipt_version,p_event.job_request_receipt_sha256,confirmation.event_sha256)
        AND (confirmation.job_run_id,confirmation.continuation_request_identity_sha256,confirmation.job_request_receipt_id,
             confirmation.job_request_receipt_version,confirmation.job_request_receipt_sha256)
            =(p_event.job_run_id,p_event.continuation_request_identity_sha256,p_event.job_request_receipt_id,
              p_event.job_request_receipt_version,p_event.job_request_receipt_sha256)
        AND pending.state='FILLED_SETTLEMENT_PENDING' AND pending.failure_code IS NULL AND pending.closed_at IS NULL
        AND pending.row_version<9223372036854775807
        AND pending.checkpoint_sha256=dayu_platform._normal_settlement_q048_hash_v1_internal(pending)
        AND isfinite(p_before.closed_at) AND pending.created_at<=confirmation.created_at
        AND confirmation.created_at<=p_before.closed_at AND p_before.closed_at<p_event.deadline_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    expected:=pending;
    expected.state:='SETTLEMENT_DELEGATED';
    expected.row_version:=pending.row_version+1;
    expected.closed_at:=p_before.closed_at;
    expected.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(expected);
    IF expected IS DISTINCT FROM p_before THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._assert_staged_o28_deadline_predecessor_v1(
    dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_settlement_obligation_events)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._assert_staged_o28_deadline_predecessor_v1(
    dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_settlement_obligation_events)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE FUNCTION dayu_platform._build_staged_o28_deadline_trace_v1(
    p_before dayu_platform.unit_arm_continuation_checkpoints,
    p_after dayu_platform.unit_arm_continuation_checkpoints,
    p_event dayu_platform.shadow_settlement_obligation_events,
    p_witness dayu_platform.quant_artifacts
) RETURNS bytea
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    expected dayu_platform.unit_arm_continuation_checkpoints;
    ob dayu_platform.shadow_settlement_obligations%ROWTYPE;
    prior_ob dayu_platform.shadow_settlement_obligations;
    current_cp dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    confirmed dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    actual_event dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    future_event dayu_platform.shadow_settlement_obligation_events;
    receipt dayu_platform.settlement_job_request_receipts%ROWTYPE;
    witness dayu_platform.quant_artifacts%ROWTYPE;
    planned record;
    fields json;
    xid numeric;
    current_bytes bytea;
    event_bytes bytea;
    receipt_bytes bytea;
    ordinary_text text;
    invalid constant text:='O28_DEADLINE_CHECKPOINT_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._assert_staged_o28_deadline_predecessor_v1(p_before,p_event);
    IF (p_event.continuation_generation=0 AND p_event.event_ordinal=2
        AND (p_event.event_kind,p_event.prior_economic_state,p_event.new_economic_state,
             p_event.prior_enqueue_state,p_event.new_enqueue_state)
            =('FAILED_CLOSED','PENDING_T1','FAILED_CLOSED','CONFIRMED','CONFIRMED')
        AND isfinite(p_event.created_at) AND p_event.business_effective_at=p_event.created_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    expected:=p_before;
    expected.state:='FAILED_CLOSED';
    expected.row_version:=p_before.row_version+1;
    expected.closed_at:=coalesce(p_before.closed_at,p_event.created_at);
    expected.failure_code:='SETTLEMENT_DEADLINE_EXCEEDED';
    expected.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(expected);
    SELECT x.* INTO STRICT current_cp FROM dayu_platform.unit_arm_continuation_checkpoints x
    WHERE (x.tenant_id,x.checkpoint_id,x.checkpoint_version)
        =(expected.tenant_id,expected.checkpoint_id,expected.checkpoint_version);
    IF p_after IS DISTINCT FROM expected OR current_cp IS DISTINCT FROM expected THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- 此初代 BUY 路径要求完整同范围人口恰为一项。STRICT 拒绝同范围其它任何义务。
    SELECT x.* INTO STRICT ob FROM dayu_platform.shadow_settlement_obligations x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.decision_batch_id,
           x.decision_batch_version,x.decision_batch_sha256,x.unit_id,x.unit_version,x.unit_sha256,
           x.candidate_id,x.security_id,x.arm_id,x.arm_code,x.portfolio_id,x.portfolio_version,x.portfolio_sha256,
           x.execution_window_id)
        =(p_before.tenant_id,p_before.experiment_id,p_before.experiment_version,p_before.experiment_config_sha256,
          p_before.decision_batch_id,p_before.decision_batch_version,p_before.decision_batch_sha256,
          p_before.unit_id,p_before.unit_version,p_before.unit_sha256,p_before.candidate_id,p_before.security_id,
          p_before.arm_id,p_before.arm_code,p_before.portfolio_id,p_before.portfolio_version,p_before.portfolio_sha256,
          p_before.execution_window_id);
    IF ((ob.tenant_id,ob.obligation_id,ob.enqueue_state,ob.economic_state,ob.continuation_generation,
         ob.row_version,ob.continuation_sha256,ob.closed_at)
        =(p_event.tenant_id,p_event.obligation_id,'CONFIRMED','FAILED_CLOSED',0,
          p_event.new_row_version,p_event.new_continuation_sha256,p_event.created_at)
        AND p_event.created_at>=ob.deadline_at
        AND (p_before.last_decision_batch_id,p_before.last_decision_batch_version,p_before.last_decision_batch_sha256,
             p_before.last_unit_id,p_before.last_unit_version,p_before.last_unit_sha256,p_before.last_candidate_id,
             p_before.last_security_id,p_before.last_execution_window_id,p_before.last_effect_kind,
             p_before.last_effect_ordinal,p_before.last_effect_bundle_id,p_before.last_effect_bundle_version,
             p_before.last_effect_bundle_sha256)
          =(ob.created_decision_batch_id,ob.created_decision_batch_version,ob.created_decision_batch_sha256,
            ob.created_unit_id,ob.created_unit_version,ob.created_unit_sha256,ob.created_candidate_id,
            ob.created_security_id,ob.created_execution_window_id,ob.created_effect_kind,ob.created_effect_ordinal,
            ob.created_effect_bundle_id,ob.created_effect_bundle_version,ob.created_effect_bundle_sha256)
        AND ob.created_effect_kind='FILL') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT x.* INTO STRICT confirmed FROM dayu_platform.shadow_settlement_obligation_events x
    WHERE (x.tenant_id,x.obligation_id,x.event_ordinal,x.event_sha256,x.event_kind)
        =(ob.tenant_id,ob.obligation_id,1,p_event.prior_event_sha256,'ENQUEUE_CONFIRMED');
    SELECT x.* INTO STRICT actual_event FROM dayu_platform.shadow_settlement_obligation_events x
    WHERE (x.tenant_id,x.obligation_id,x.event_ordinal)=(ob.tenant_id,ob.obligation_id,2);
    IF actual_event IS DISTINCT FROM p_event OR EXISTS (
        SELECT 1 FROM dayu_platform.shadow_settlement_obligation_events x
        WHERE (x.tenant_id,x.obligation_id)=(ob.tenant_id,ob.obligation_id) AND x.event_ordinal>2
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT x.* INTO STRICT receipt FROM dayu_platform.settlement_job_request_receipts x
    WHERE (x.tenant_id,x.job_run_id,x.request_identity_sha256,x.request_receipt_id,x.request_receipt_version,
           x.request_receipt_sha256)
        =(ob.tenant_id,ob.continuation_job_run_id,ob.continuation_request_identity_sha256,ob.job_request_receipt_id,
          ob.job_request_receipt_version,ob.job_request_receipt_sha256);

    SELECT x.* INTO STRICT witness FROM dayu_platform.quant_artifacts x
    WHERE (x.tenant_id,x.artifact_id,x.artifact_version)=(ob.tenant_id,p_witness.artifact_id,1);
    IF (witness IS NOT DISTINCT FROM p_witness
        AND (witness.schema_name,witness.schema_version,witness.media_type,witness.content_mode,
             witness.state,witness.row_version,witness.created_at,witness.sealed_at)
        =('investment.c9-settlement-failure-witness',1,'application/json','INLINE','SEALED',2,
          actual_event.created_at,actual_event.created_at)
        AND witness.resource_reference_bytes IS NULL AND witness.inline_bytes IS NOT NULL
        AND witness.artifact_id=dayu_platform.c9_failure_artifact_id_v1(witness.inline_bytes)
        AND witness.artifact_content_sha256=dayu_platform.c9_failure_content_sha256_v1(witness.inline_bytes)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- FAILURE 的完整后像与普通事件来自冻结 B03；知识键只从实际追加的 Q75 保留。
    prior_ob:=ob;
    prior_ob.economic_state:='PENDING_T1';
    prior_ob.row_version:=actual_event.prior_row_version;
    prior_ob.closed_at:=NULL;
    prior_ob.continuation_sha256:=actual_event.prior_continuation_sha256;
    SELECT x.* INTO STRICT planned FROM dayu_platform._plan_o15_deadline_values_v1(
        prior_ob,confirmed,actual_event.created_at) x;
    future_event:=planned.planned_event;
    future_event.knowledge_commit_ordinal:=actual_event.knowledge_commit_ordinal;
    future_event.knowledge_manifest_root_sha256:=actual_event.knowledge_manifest_root_sha256;
    future_event.knowledge_commit_sha256:=actual_event.knowledge_commit_sha256;
    IF ob IS DISTINCT FROM planned.planned_obligation OR actual_event IS DISTINCT FROM future_event THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    fields:=convert_from(witness.inline_bytes,'UTF8')::json->'fields';
    xid:=(fields->5->>'value')::numeric;
    current_bytes:=dayu_platform._encode_o15_deadline_q021_v1(ob);
    event_bytes:=dayu_platform._encode_staged_o28_deadline_q075_v1(actual_event);
    receipt_bytes:=dayu_platform._encode_staged_o28_deadline_q077_v1(receipt);
    SELECT '['||string_agg(x.value::text,',' ORDER BY x.ordinal)||']' INTO ordinary_text
    FROM json_array_elements(convert_from(event_bytes,'UTF8')::json) WITH ORDINALITY AS x(value,ordinal)
    WHERE x.value->>'name' NOT IN ('knowledge_commit_ordinal','knowledge_manifest_root_sha256',
                                  'knowledge_commit_sha256','event_sha256');
    IF ((fields->0->>'value')::uuid=ob.tenant_id AND (fields->1->>'value')::uuid=ob.obligation_id
        AND (fields->2->>'value')::bigint=actual_event.event_ordinal
        AND (fields->4->'value')::text=dayu_platform.knowledge_timestamp_json_v1(actual_event.created_at)
        AND xid>0
        AND (fields->6->'value')::text=convert_from(dayu_platform._encode_o15_deadline_q021_v1(prior_ob),'UTF8')
        AND (fields->7->'value')::text=convert_from(current_bytes,'UTF8')
        AND (fields->8->'value')::text=ordinary_text
        AND fields->9->'value'->>'tag'='DEADLINE_CONFIRMED'
        AND (fields->9->'value'->'records'->0->'fields')::text=(fields->6->'value')::text
        AND (fields->9->'value'->'records'->1->'fields')::text=convert_from(receipt_bytes,'UTF8')) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    RETURN dayu_platform.c9_trace_native_payload_v1(
        ob.tenant_id,expected.checkpoint_id,expected.checkpoint_version,expected.row_version,
        actual_event.created_at,xid,event_bytes,dayu_platform._encode_staged_o28_deadline_q048_v1(p_before),
        dayu_platform._encode_staged_o28_deadline_q048_v1(expected),
        convert_to('['||convert_from(current_bytes,'UTF8')||']','UTF8'),
        convert_to('['||convert_from(event_bytes,'UTF8')||']','UTF8'),
        convert_to('['||convert_from(receipt_bytes,'UTF8')||']','UTF8'),
        dayu_platform._encode_staged_o28_deadline_q002_v1(witness));
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._close_staged_o15_deadline_checkpoint_v1(
    p_tenant uuid,p_obligation uuid,p_event_ordinal bigint,p_witness_id uuid,p_witness_sha character
) RETURNS dayu_platform.unit_arm_continuation_checkpoints
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    event dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    prior_cp dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    next_cp dayu_platform.unit_arm_continuation_checkpoints;
    actual_cp dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    witness dayu_platform.quant_artifacts%ROWTYPE;
    trace dayu_platform.quant_artifacts;
    payload bytea;
    invalid constant text:='O28_DEADLINE_CHECKPOINT_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    SELECT x.* INTO STRICT event FROM dayu_platform.shadow_settlement_obligation_events x
    WHERE (x.tenant_id,x.obligation_id,x.event_ordinal,x.event_kind)=(p_tenant,p_obligation,p_event_ordinal,'FAILED_CLOSED');
    SELECT x.* INTO STRICT prior_cp FROM dayu_platform.unit_arm_continuation_checkpoints x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.decision_batch_id,
           x.decision_batch_version,x.decision_batch_sha256,x.unit_id,x.unit_version,x.unit_sha256,
           x.candidate_id,x.security_id,x.arm_id,x.arm_code,x.portfolio_id,x.portfolio_version,x.portfolio_sha256,
           x.execution_window_id)
        =(event.tenant_id,event.experiment_id,event.experiment_version,event.experiment_config_sha256,
          event.decision_batch_id,event.decision_batch_version,event.decision_batch_sha256,
          event.unit_id,event.unit_version,event.unit_sha256,event.candidate_id,event.security_id,event.arm_id,
          event.arm_code,event.portfolio_id,event.portfolio_version,event.portfolio_sha256,event.execution_window_id)
    FOR UPDATE;
    PERFORM dayu_platform._assert_staged_o28_deadline_predecessor_v1(prior_cp,event);
    IF (prior_cp.created_at<=event.created_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    PERFORM dayu_platform._assert_o02_deadline_witness_v1(p_tenant,p_obligation,p_event_ordinal,
        event.created_at,p_witness_id,p_witness_sha);
    SELECT x.* INTO STRICT witness FROM dayu_platform.quant_artifacts x
    WHERE (x.tenant_id,x.artifact_id,x.artifact_version,x.artifact_content_sha256)=(p_tenant,p_witness_id,1,p_witness_sha);
    next_cp:=prior_cp;
    next_cp.state:='FAILED_CLOSED';
    next_cp.row_version:=prior_cp.row_version+1;
    next_cp.closed_at:=coalesce(prior_cp.closed_at,event.created_at);
    next_cp.failure_code:='SETTLEMENT_DEADLINE_EXCEEDED';
    next_cp.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(next_cp);
    UPDATE dayu_platform.unit_arm_continuation_checkpoints x
    SET state=next_cp.state,row_version=next_cp.row_version,closed_at=next_cp.closed_at,
        failure_code=next_cp.failure_code,checkpoint_sha256=next_cp.checkpoint_sha256
    WHERE (x.tenant_id,x.checkpoint_id,x.checkpoint_version)
        =(prior_cp.tenant_id,prior_cp.checkpoint_id,prior_cp.checkpoint_version)
      AND x IS NOT DISTINCT FROM prior_cp
    RETURNING x.* INTO STRICT actual_cp;
    IF actual_cp IS DISTINCT FROM next_cp THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    payload:=dayu_platform._build_staged_o28_deadline_trace_v1(prior_cp,actual_cp,event,witness);
    trace:=dayu_platform._seal_o02_deadline_trace_v1(p_tenant,payload,event.created_at,p_witness_id,p_witness_sha);
    IF ((trace.tenant_id,trace.artifact_id,trace.artifact_version,trace.artifact_content_sha256,
         trace.schema_name,trace.schema_version,trace.state,trace.row_version,trace.created_at,trace.sealed_at)
        =(p_tenant,dayu_platform.c9_trace_artifact_id_v1(payload),1,dayu_platform.c9_trace_content_sha256_v1(payload),
          'investment.c9-checkpoint-transition-witness',1,'SEALED',2,event.created_at,event.created_at)
        AND trace.inline_bytes=payload) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN actual_cp;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

GRANT UPDATE (failure_code) ON dayu_platform.unit_arm_continuation_checkpoints TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._build_staged_o28_deadline_trace_v1(
    dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.unit_arm_continuation_checkpoints,
    dayu_platform.shadow_settlement_obligation_events,dayu_platform.quant_artifacts) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._close_staged_o15_deadline_checkpoint_v1(uuid,uuid,bigint,uuid,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._build_staged_o28_deadline_trace_v1(
    dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.unit_arm_continuation_checkpoints,
    dayu_platform.shadow_settlement_obligation_events,dayu_platform.quant_artifacts),
    dayu_platform._close_staged_o15_deadline_checkpoint_v1(uuid,uuid,bigint,uuid,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
