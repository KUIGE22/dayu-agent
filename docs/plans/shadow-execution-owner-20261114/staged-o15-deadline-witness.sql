-- 在同一事务保留截止观察的行锁，使用冻结 B03 和 C-profile 计算失败见证前像。
-- 此隔离入口只预览规范字节。Q02、Q21、Q48、Q75、Q78、Q79 与独立账本均无写入。
CREATE FUNCTION dayu_platform._encode_o15_deadline_q021_v1(x dayu_platform.shadow_settlement_obligations)
RETURNS bytea
LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT dayu_platform.c9_q021_full_native_fields_v1(
        x.tenant_id, x.experiment_id, x.experiment_version, x.experiment_config_sha256, x.decision_batch_id,
        x.decision_batch_version, x.decision_batch_sha256, x.arm_id, x.arm_code, x.portfolio_id,
        x.portfolio_version, x.portfolio_sha256, x.unit_id, x.unit_version, x.unit_sha256, x.candidate_id,
        x.security_id, x.execution_window_id, x.order_id, x.order_version, x.order_sha256, x.fill_id,
        x.fill_ordinal, x.fill_sha256, x.lot_id, x.lot_creation_sha256, x.lot_projection_receipt_id,
        x.lot_projection_receipt_version, x.lot_observed_row_version, x.lot_observed_projection_sha256,
        x.lot_projection_receipt_sha256, x.obligation_id, x.quantity, x.due_market_date, x.calendar_snapshot_sha256,
        x.ledger_transaction_id, x.transaction_version, x.transaction_fingerprint, x.continuation_job_definition_id,
        x.continuation_job_type, x.continuation_payload_schema_name, x.continuation_payload_schema_version,
        x.continuation_max_attempts, x.continuation_retry_base_seconds, x.continuation_retry_max_seconds,
        x.continuation_lease_duration_seconds, x.continuation_template_bytes, x.continuation_template_sha256,
        x.continuation_generation, x.continuation_job_idempotency_key, x.continuation_payload_bytes,
        x.continuation_payload_sha256, x.original_available_at, x.deadline_at, x.continuation_request_fingerprint,
        x.continuation_request_identity_sha256, x.generation_chain_root_sha256, x.enqueue_state,
        x.continuation_job_run_id, x.job_request_receipt_id, x.job_request_receipt_version,
        x.job_request_receipt_sha256, x.economic_state, x.created_decision_batch_id,
        x.created_decision_batch_version, x.created_decision_batch_sha256, x.created_unit_id,
        x.created_unit_version, x.created_unit_sha256, x.created_candidate_id, x.created_security_id,
        x.created_execution_window_id, x.created_effect_kind, x.created_effect_ordinal, x.created_effect_bundle_id,
        x.created_effect_bundle_version, x.created_effect_bundle_sha256, x.last_decision_batch_id,
        x.last_decision_batch_version, x.last_decision_batch_sha256, x.last_unit_id, x.last_unit_version,
        x.last_unit_sha256, x.last_candidate_id, x.last_security_id, x.last_execution_window_id, x.last_effect_kind,
        x.last_effect_ordinal, x.last_effect_bundle_id, x.last_effect_bundle_version, x.last_effect_bundle_sha256,
        x.continuation_sha256, x.row_version, x.created_at, x.closed_at
    )
$body$;

CREATE FUNCTION dayu_platform.preview_settlement_deadline_witness_v1(
    p_tenant uuid,p_obligation uuid,p_job uuid,p_request_identity text
) RETURNS TABLE (
    obligation_id uuid,job_run_id uuid,request_receipt_sha256 character(64),
    confirmation_event_sha256 character(64),observed_at timestamptz,writer_xid numeric,
    queue_deadline_recorded boolean,planned_obligation_sha256 character(64),
    planned_event_ordinal bigint,planned_event_sha256 character(64),
    obligation_preimage bytea,event_preimage bytea,payload_bytes bytea,content_preimage bytea,
    content_sha256 character(64),artifact_id uuid,id_preimage bytea
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    observed record;
    ob dayu_platform.shadow_settlement_obligations%ROWTYPE;
    prior dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    receipt dayu_platform.settlement_job_request_receipts%ROWTYPE;
    future_obligation dayu_platform.shadow_settlement_obligations%ROWTYPE;
    future_event dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    planned record;
    before_bytes bytea;
    after_bytes bytea;
    event_bytes bytea;
    request_bytes bytea;
    job_bytes bytea;
    definition_bytes bytea;
    source_bytes bytea;
BEGIN
    SELECT o.* INTO STRICT observed FROM dayu_platform.observe_settlement_deadline_v1(
        p_tenant,p_obligation,p_job,p_request_identity) o;
    IF observed.deadline_reached IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SETTLEMENT_DEADLINE_NOT_REACHED';
    END IF;
    -- 再读使用同一调用仍持有的 Q48/Q79/Q21/Job/定义锁，定位绑定至已核验 Q75 和 Q77。
    SELECT o.* INTO STRICT ob FROM dayu_platform.shadow_settlement_obligations o
    WHERE (o.tenant_id,o.obligation_id,o.continuation_job_run_id,o.job_request_receipt_sha256)
        =(p_tenant,observed.obligation_id,observed.job_run_id,observed.request_receipt_sha256);
    SELECT e.* INTO STRICT prior FROM dayu_platform.shadow_settlement_obligation_events e
    WHERE (e.tenant_id,e.obligation_id,e.event_ordinal,e.event_sha256)
        =(p_tenant,ob.obligation_id,1,observed.confirmation_event_sha256);
    SELECT r.* INTO STRICT receipt FROM dayu_platform.settlement_job_request_receipts r
    WHERE (r.tenant_id,r.job_run_id,r.request_identity_sha256,r.request_receipt_id,
           r.request_receipt_version,r.request_receipt_sha256)
        =(p_tenant,ob.continuation_job_run_id,ob.continuation_request_identity_sha256,
          ob.job_request_receipt_id,ob.job_request_receipt_version,ob.job_request_receipt_sha256);
    SELECT dayu_platform.c9_job_run_full_capture_native_fields_v1(
        j.id, j.tenant_id, j.definition_id, j.idempotency_key, j.request_fingerprint, j.payload_bytes,
        j.payload_sha256, j.state, j.available_at, j.deadline_at, j.current_attempt_number, j.next_event_sequence,
        j.cancel_requested_at, j.cancel_reason, j.completed_at, j.safe_failure_code, j.created_at, j.updated_at,
        j.version
    ) INTO STRICT job_bytes FROM dayu_platform.job_runs j
    WHERE (j.tenant_id,j.id,j.definition_id)
        =(p_tenant,receipt.job_run_id,receipt.job_definition_id);
    SELECT dayu_platform.c9_job_definition_full_capture_native_fields_v1(
        d.id, d.tenant_id, d.job_type, d.payload_schema_name, d.payload_schema_version, d.max_attempts,
        d.retry_base_seconds, d.retry_max_seconds, d.lease_duration_seconds, d.status, d.created_at, d.updated_at,
        d.version
    ) INTO STRICT definition_bytes FROM dayu_platform.job_definitions d
    WHERE (d.tenant_id,d.id)=(p_tenant,receipt.job_definition_id);

    observed_at:=observed.observed_at;
    writer_xid:=pg_current_xact_id()::text::numeric;
    SELECT v.* INTO STRICT planned FROM dayu_platform._plan_o15_deadline_values_v1(ob,prior,observed_at) v;
    future_obligation:=planned.planned_obligation;
    future_event:=planned.planned_event;
    obligation_preimage:=planned.obligation_preimage;
    event_preimage:=planned.event_preimage;
    planned_obligation_sha256:=future_obligation.continuation_sha256;
    planned_event_ordinal:=future_event.event_ordinal;
    planned_event_sha256:=future_event.event_sha256;
    before_bytes:=dayu_platform._encode_o15_deadline_q021_v1(ob);
    after_bytes:=dayu_platform._encode_o15_deadline_q021_v1(future_obligation);
    event_bytes:=dayu_platform.c9_q075_planned_ordinary_native_fields_v1(
        future_event.tenant_id, future_event.experiment_id, future_event.experiment_version,
        future_event.experiment_config_sha256, future_event.decision_batch_id, future_event.decision_batch_version,
        future_event.decision_batch_sha256, future_event.arm_id, future_event.arm_code, future_event.portfolio_id,
        future_event.portfolio_version, future_event.portfolio_sha256, future_event.unit_id,
        future_event.unit_version, future_event.unit_sha256, future_event.candidate_id, future_event.security_id,
        future_event.execution_window_id, future_event.order_id, future_event.order_version,
        future_event.order_sha256, future_event.fill_id, future_event.fill_ordinal, future_event.fill_sha256,
        future_event.obligation_id, future_event.lot_id, future_event.lot_creation_sha256,
        future_event.lot_projection_receipt_id, future_event.lot_projection_receipt_version,
        future_event.lot_observed_row_version, future_event.lot_observed_projection_sha256,
        future_event.lot_projection_receipt_sha256, future_event.event_ordinal, future_event.event_kind,
        future_event.business_effective_at, future_event.prior_event_ordinal, future_event.prior_event_sha256,
        future_event.prior_row_version, future_event.prior_continuation_sha256, future_event.prior_enqueue_state,
        future_event.prior_economic_state, future_event.new_row_version, future_event.new_continuation_sha256,
        future_event.new_enqueue_state, future_event.new_economic_state, future_event.calendar_snapshot_sha256,
        future_event.continuation_generation, future_event.continuation_request_identity_sha256,
        future_event.generation_chain_root_sha256, future_event.job_run_id, future_event.job_request_receipt_id,
        future_event.job_request_receipt_version, future_event.job_request_receipt_sha256,
        future_event.original_available_at, future_event.deadline_at, future_event.created_at
    );
    request_bytes:=dayu_platform.c9_q077_full_native_fields_v1(
        receipt.tenant_id, receipt.job_run_id, receipt.job_definition_id, receipt.job_type,
        receipt.payload_schema_name, receipt.payload_schema_version, receipt.max_attempts,
        receipt.retry_base_seconds, receipt.retry_max_seconds, receipt.lease_duration_seconds,
        receipt.idempotency_key, receipt.canonical_job_document_schema_name,
        receipt.canonical_job_document_schema_version, receipt.payload_bytes, receipt.payload_sha256,
        receipt.original_available_at, receipt.deadline_at, receipt.request_fingerprint,
        receipt.request_identity_sha256, receipt.request_receipt_id, receipt.request_receipt_version,
        receipt.request_receipt_sha256, receipt.created_at
    );
    source_bytes:=dayu_platform.c9_failure_deadline_confirmed_native_source_v1(
        before_bytes,request_bytes,job_bytes,definition_bytes);
    payload_bytes:=dayu_platform.c9_failure_native_payload_v1(
        p_tenant,ob.obligation_id,planned_event_ordinal,'DEADLINE',observed_at,writer_xid,
        before_bytes,after_bytes,event_bytes,source_bytes);
    content_preimage:=dayu_platform.c9_failure_content_preimage_v1(payload_bytes);
    content_sha256:=dayu_platform.c9_failure_content_sha256_v1(payload_bytes);
    artifact_id:=dayu_platform.c9_failure_artifact_id_v1(payload_bytes);
    id_preimage:=dayu_platform.c9_failure_uuid_name_preimage_v1(payload_bytes);
    obligation_id:=ob.obligation_id;
    job_run_id:=receipt.job_run_id;
    request_receipt_sha256:=receipt.request_receipt_sha256;
    confirmation_event_sha256:=prior.event_sha256;
    queue_deadline_recorded:=observed.queue_deadline_recorded;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SETTLEMENT_DEADLINE_SOURCE_INVALID';
END;
$body$;

ALTER FUNCTION dayu_platform._encode_o15_deadline_q021_v1(dayu_platform.shadow_settlement_obligations)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.preview_settlement_deadline_witness_v1(uuid,uuid,uuid,text)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._encode_o15_deadline_q021_v1(dayu_platform.shadow_settlement_obligations),
    dayu_platform.preview_settlement_deadline_witness_v1(uuid,uuid,uuid,text)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.preview_settlement_deadline_witness_v1(uuid,uuid,uuid,text)
TO dayu_platform_system_executor;
