-- 仅供独立审核后的隔离初代到期失败。原 Q19/Q20/Q66/Q74/Q15 及 Job 不在写入路径。
CREATE FUNCTION dayu_platform._encode_staged_deadline_event_v1(x dayu_platform.shadow_settlement_obligation_events)
RETURNS bytea LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    SELECT dayu_platform.c9_q075_planned_ordinary_native_fields_v1(
        x.tenant_id, x.experiment_id, x.experiment_version, x.experiment_config_sha256, x.decision_batch_id,
        x.decision_batch_version, x.decision_batch_sha256, x.arm_id, x.arm_code, x.portfolio_id,
        x.portfolio_version, x.portfolio_sha256, x.unit_id, x.unit_version, x.unit_sha256, x.candidate_id,
        x.security_id, x.execution_window_id, x.order_id, x.order_version, x.order_sha256, x.fill_id,
        x.fill_ordinal, x.fill_sha256, x.obligation_id, x.lot_id, x.lot_creation_sha256,
        x.lot_projection_receipt_id, x.lot_projection_receipt_version, x.lot_observed_row_version,
        x.lot_observed_projection_sha256, x.lot_projection_receipt_sha256, x.event_ordinal, x.event_kind,
        x.business_effective_at, x.prior_event_ordinal, x.prior_event_sha256, x.prior_row_version,
        x.prior_continuation_sha256, x.prior_enqueue_state, x.prior_economic_state, x.new_row_version,
        x.new_continuation_sha256, x.new_enqueue_state, x.new_economic_state, x.calendar_snapshot_sha256,
        x.continuation_generation, x.continuation_request_identity_sha256, x.generation_chain_root_sha256,
        x.job_run_id, x.job_request_receipt_id, x.job_request_receipt_version, x.job_request_receipt_sha256,
        x.original_available_at, x.deadline_at, x.created_at
    )
$body$;

CREATE FUNCTION dayu_platform._read_staged_o15_deadline_before_checkpoint_v1(
    p_event dayu_platform.shadow_settlement_obligation_events,
    p_current dayu_platform.unit_arm_continuation_checkpoints
) RETURNS dayu_platform.unit_arm_continuation_checkpoints
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    before_cp dayu_platform.unit_arm_continuation_checkpoints;
    expected dayu_platform.unit_arm_continuation_checkpoints;
BEGIN
    IF to_regclass('dayu_shadow_execution.settlement_delegation_receipts_v1') IS NOT NULL THEN
        SELECT (d.checkpoint_after).* INTO before_cp
        FROM dayu_shadow_execution.settlement_delegation_receipts_v1 d
        WHERE (d.tenant_id,d.obligation_id)=(p_event.tenant_id,p_event.obligation_id);
    END IF;
    IF before_cp.checkpoint_id IS NULL THEN
        before_cp:=p_current;
        before_cp.state:='FILLED_SETTLEMENT_PENDING';
        before_cp.failure_code:=NULL;
        before_cp.closed_at:=NULL;
        before_cp.row_version:=p_current.row_version-1;
        before_cp.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(before_cp);
    END IF;
    PERFORM dayu_platform._assert_staged_o28_deadline_predecessor_v1(before_cp,p_event);
    expected:=before_cp;
    expected.state:='FAILED_CLOSED';
    expected.failure_code:='SETTLEMENT_DEADLINE_EXCEEDED';
    expected.closed_at:=coalesce(before_cp.closed_at,p_event.created_at);
    expected.row_version:=before_cp.row_version+1;
    expected.checkpoint_sha256:=dayu_platform._normal_settlement_q048_hash_v1_internal(expected);
    IF expected IS DISTINCT FROM p_current THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SETTLEMENT_DEADLINE_CLOSURE_INVALID';
    END IF;
    RETURN before_cp;
END;
$body$;

CREATE FUNCTION dayu_platform._guard_staged_deadline_closure_v1() RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    fields json;
    target uuid;
    ordinal bigint;
    kept record;
BEGIN
    IF TG_TABLE_NAME='quant_artifacts' THEN
        IF NEW.schema_name IN ('investment.c9-settlement-failure-witness','investment.c9-checkpoint-transition-witness')
           AND NEW.state<>'SEALED' THEN
            IF NOT EXISTS (SELECT 1 FROM dayu_platform.quant_artifacts a
                 WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.artifact_content_sha256,a.state,a.row_version)
                     =(NEW.tenant_id,NEW.artifact_id,NEW.artifact_version,NEW.artifact_content_sha256,'SEALED',2)) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SETTLEMENT_DEADLINE_CLOSURE_INVALID';
            END IF;
            RETURN NULL;
        END IF;
        IF NEW.schema_name='investment.c9-settlement-failure-witness' THEN
            fields:=convert_from(NEW.inline_bytes,'UTF8')::json->'fields';
            target:=(fields->1->>'value')::uuid;
            ordinal:=(fields->2->>'value')::bigint;
            SELECT * INTO STRICT kept FROM dayu_platform._read_staged_settlement_deadline_v1(NEW.tenant_id,target,ordinal);
            IF (kept.failure).artifact_id IS DISTINCT FROM NEW.artifact_id THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SETTLEMENT_DEADLINE_CLOSURE_INVALID';
            END IF;
        ELSIF NEW.schema_name='investment.c9-checkpoint-transition-witness' THEN
            fields:=convert_from(NEW.inline_bytes,'UTF8')::json->'fields'->6->'value';
            SELECT (x->>'value')::uuid INTO STRICT target FROM json_array_elements(fields) x
            WHERE x->>'name'='obligation_id';
            SELECT (x->>'value')::bigint INTO STRICT ordinal FROM json_array_elements(fields) x
            WHERE x->>'name'='event_ordinal';
            SELECT * INTO STRICT kept FROM dayu_platform._read_staged_settlement_deadline_v1(NEW.tenant_id,target,ordinal);
            IF (kept.trace).artifact_id IS DISTINCT FROM NEW.artifact_id THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SETTLEMENT_DEADLINE_CLOSURE_INVALID';
            END IF;
        END IF;
    ELSIF TG_TABLE_NAME='shadow_settlement_obligation_events' THEN
        IF NEW.event_kind='FAILED_CLOSED' AND NEW.event_ordinal=2
           AND NEW.continuation_generation=0 AND NEW.prior_economic_state='PENDING_T1'
           AND NEW.prior_enqueue_state='CONFIRMED' AND NEW.arm_code='Q0' THEN
            PERFORM dayu_platform._read_staged_settlement_deadline_v1(NEW.tenant_id,NEW.obligation_id,NEW.event_ordinal);
        END IF;
    ELSIF TG_TABLE_NAME='unit_arm_continuation_checkpoints' THEN
        IF OLD.state IN ('FILLED_SETTLEMENT_PENDING','SETTLEMENT_DELEGATED') AND NEW.state='FAILED_CLOSED'
           AND NEW.failure_code='SETTLEMENT_DEADLINE_EXCEEDED' AND NEW.arm_code='Q0' THEN
            SELECT o.obligation_id INTO STRICT target FROM dayu_platform.shadow_settlement_obligations o
            WHERE (o.tenant_id,o.experiment_id,o.experiment_version,o.experiment_config_sha256,o.decision_batch_id,
                   o.decision_batch_version,o.decision_batch_sha256,o.arm_id,o.arm_code,o.portfolio_id,o.portfolio_version,
                   o.portfolio_sha256,o.unit_id,o.unit_version,o.unit_sha256,o.candidate_id,o.security_id,o.execution_window_id)
                =(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256,NEW.decision_batch_id,
                  NEW.decision_batch_version,NEW.decision_batch_sha256,NEW.arm_id,NEW.arm_code,NEW.portfolio_id,NEW.portfolio_version,
                  NEW.portfolio_sha256,NEW.unit_id,NEW.unit_version,NEW.unit_sha256,NEW.candidate_id,NEW.security_id,NEW.execution_window_id);
            SELECT * INTO STRICT kept FROM dayu_platform._read_staged_settlement_deadline_v1(NEW.tenant_id,target,2);
            IF (kept.trace).inline_bytes IS DISTINCT FROM
                dayu_platform._build_staged_o28_deadline_trace_v1(OLD,NEW,kept.closed_event,kept.failure) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SETTLEMENT_DEADLINE_CLOSURE_INVALID';
            END IF;
        END IF;
    END IF;
    RETURN NULL;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SETTLEMENT_DEADLINE_CLOSURE_INVALID';
END;
$body$;

CREATE FUNCTION dayu_platform._assert_o02_deadline_witness_v1(
    p_tenant uuid,p_obligation uuid,p_event_ordinal bigint,p_observed_at timestamptz,
    p_witness_id uuid,p_witness_sha character
) RETURNS void LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    a dayu_platform.quant_artifacts%ROWTYPE;
    ob dayu_platform.shadow_settlement_obligations%ROWTYPE;
    prev dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    ev dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    want record;
    fields json;
    invalid constant text:='SETTLEMENT_DEADLINE_WITNESS_INVALID';
BEGIN
    SELECT x.* INTO STRICT a FROM dayu_platform.quant_artifacts x
    WHERE (x.tenant_id,x.artifact_id,x.artifact_content_sha256,x.artifact_version,x.schema_name,x.state,x.row_version)
        =(p_tenant,p_witness_id,p_witness_sha,1,'investment.c9-settlement-failure-witness','SEALED',2);
    fields:=convert_from(a.inline_bytes,'UTF8')::json->'fields';
    IF ((fields->0->>'value')::uuid=p_tenant AND (fields->1->>'value')::uuid=p_obligation
        AND (fields->2->>'value')::bigint=p_event_ordinal AND a.created_at=p_observed_at AND a.sealed_at=p_observed_at
        AND (fields->5->>'value')::numeric=pg_current_xact_id_if_assigned()::text::numeric
        AND a.artifact_id=dayu_platform.c9_failure_artifact_id_v1(a.inline_bytes)
        AND a.artifact_content_sha256=dayu_platform.c9_failure_content_sha256_v1(a.inline_bytes)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT o.* INTO STRICT ob FROM dayu_platform.shadow_settlement_obligations o
    WHERE (o.tenant_id,o.obligation_id)=(p_tenant,p_obligation);
    IF ob.economic_state='PENDING_T1' THEN
        SELECT e.* INTO STRICT prev FROM dayu_platform.shadow_settlement_obligation_events e
        WHERE (e.tenant_id,e.obligation_id,e.event_ordinal)=(p_tenant,p_obligation,p_event_ordinal-1);
        SELECT * INTO STRICT want FROM dayu_platform._plan_o15_deadline_values_v1(ob,prev,p_observed_at);
        IF dayu_platform._encode_o15_deadline_q021_v1(ob) IS DISTINCT FROM convert_to((fields->6->'value')::text,'UTF8') THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        ob:=want.planned_obligation;
        ev:=want.planned_event;
    ELSE
        SELECT e.* INTO STRICT ev FROM dayu_platform.shadow_settlement_obligation_events e
        WHERE (e.tenant_id,e.obligation_id,e.event_ordinal,e.event_kind)=(p_tenant,p_obligation,p_event_ordinal,'FAILED_CLOSED');
    END IF;
    IF dayu_platform._encode_o15_deadline_q021_v1(ob) IS DISTINCT FROM convert_to((fields->7->'value')::text,'UTF8')
       OR dayu_platform._encode_staged_deadline_event_v1(ev) IS DISTINCT FROM convert_to((fields->8->'value')::text,'UTF8') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._read_staged_settlement_deadline_v1(p_tenant uuid,p_obligation uuid,p_event bigint)
RETURNS TABLE (failure dayu_platform.quant_artifacts,trace dayu_platform.quant_artifacts,
    closed_event dayu_platform.shadow_settlement_obligation_events)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    ob dayu_platform.shadow_settlement_obligations%ROWTYPE;
    cp dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    before_cp dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    fields json;
    expected_trace bytea;
    locator_bytes bytea;
    id_raw bytea;
    failure_id uuid;
    invalid constant text:='SETTLEMENT_DEADLINE_CLOSURE_INVALID';
BEGIN
    SELECT o.* INTO STRICT ob FROM dayu_platform.shadow_settlement_obligations o
    WHERE (o.tenant_id,o.obligation_id,o.economic_state)=(p_tenant,p_obligation,'FAILED_CLOSED');
    SELECT e.* INTO STRICT closed_event FROM dayu_platform.shadow_settlement_obligation_events e
    JOIN dayu_platform.settlement_knowledge_commits k
      ON (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,k.knowledge_commit_ordinal,
          k.knowledge_manifest_root_sha256,k.knowledge_commit_sha256,k.obligation_id,k.obligation_event_ordinal,k.obligation_event_sha256)
       =(e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,e.knowledge_commit_ordinal,
          e.knowledge_manifest_root_sha256,e.knowledge_commit_sha256,e.obligation_id,e.event_ordinal,e.event_sha256)
    WHERE (e.tenant_id,e.obligation_id,e.event_ordinal,e.event_kind,e.new_continuation_sha256)
        =(p_tenant,p_obligation,p_event,'FAILED_CLOSED',ob.continuation_sha256)
      AND e.created_at=k.created_at AND e.created_at=ob.closed_at;
    locator_bytes:=convert_to('DAYU_C9_SETTLEMENT_FAILURE_WITNESS_V1_ID','UTF8')||decode('00','hex')||
        convert_to('[{"name":"tenant_id","sql_type":"uuid","value":'||to_json(p_tenant)::text||
            '},{"name":"obligation_id","sql_type":"uuid","value":'||to_json(p_obligation)::text||
            '},{"name":"event_ordinal","sql_type":"bigint","value":'||p_event::text||'}]','UTF8');
    id_raw:=substring(dayu_platform.c9_uuidv5_sha1_bytes_v1(
         uuid_send('90162e23-b919-5b97-8ac5-0d71149c4e5f'::uuid)||locator_bytes),1,16);
    id_raw:=set_byte(id_raw,6,(get_byte(id_raw,6)&15)|80);
    id_raw:=set_byte(id_raw,8,(get_byte(id_raw,8)&63)|128);
    failure_id:=encode(id_raw,'hex')::uuid;
    SELECT a.* INTO STRICT failure FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.schema_name,a.state,a.row_version,a.created_at,a.sealed_at)
        =(p_tenant,failure_id,1,'investment.c9-settlement-failure-witness','SEALED',2,closed_event.created_at,closed_event.created_at);
    fields:=convert_from(failure.inline_bytes,'UTF8')::json->'fields';
    IF (failure.artifact_id=dayu_platform.c9_failure_artifact_id_v1(failure.inline_bytes)
        AND failure.artifact_content_sha256=dayu_platform.c9_failure_content_sha256_v1(failure.inline_bytes)
        AND failure.producer_receipt_bytes=dayu_platform._staged_deadline_receipt_v1(p_tenant,failure.inline_bytes,false)
        AND failure.producer_receipt_sha256=encode(sha256(failure.producer_receipt_bytes),'hex')
        AND dayu_platform._encode_o15_deadline_q021_v1(ob)=convert_to((fields->7->'value')::text,'UTF8')
        AND dayu_platform._encode_staged_deadline_event_v1(closed_event)=convert_to((fields->8->'value')::text,'UTF8'))
        IS NOT TRUE THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    SELECT c.* INTO STRICT cp FROM dayu_platform.unit_arm_continuation_checkpoints c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,c.decision_batch_id,
           c.decision_batch_version,c.decision_batch_sha256,c.arm_id,c.arm_code,c.portfolio_id,c.portfolio_version,
           c.portfolio_sha256,c.unit_id,c.unit_version,c.unit_sha256,c.candidate_id,c.security_id,c.execution_window_id)
        =(ob.tenant_id,ob.experiment_id,ob.experiment_version,ob.experiment_config_sha256,ob.decision_batch_id,
          ob.decision_batch_version,ob.decision_batch_sha256,ob.arm_id,ob.arm_code,ob.portfolio_id,ob.portfolio_version,
          ob.portfolio_sha256,ob.unit_id,ob.unit_version,ob.unit_sha256,ob.candidate_id,ob.security_id,ob.execution_window_id);
    before_cp:=dayu_platform._read_staged_o15_deadline_before_checkpoint_v1(closed_event,cp);
    expected_trace:=dayu_platform._build_staged_o28_deadline_trace_v1(before_cp,cp,closed_event,failure);
    SELECT a.* INTO STRICT trace FROM dayu_platform.quant_artifacts a
    WHERE (a.tenant_id,a.artifact_id,a.artifact_version,a.schema_name,a.state,a.row_version,a.created_at,a.sealed_at)
        =(p_tenant,dayu_platform.c9_trace_artifact_id_v1(expected_trace),1,'investment.c9-checkpoint-transition-witness',
          'SEALED',2,closed_event.created_at,closed_event.created_at);
    IF (trace.inline_bytes=expected_trace AND trace.artifact_content_sha256=dayu_platform.c9_trace_content_sha256_v1(expected_trace)
        AND trace.producer_receipt_bytes=dayu_platform._staged_deadline_receipt_v1(p_tenant,expected_trace,true)
        AND trace.producer_receipt_sha256=encode(sha256(trace.producer_receipt_bytes),'hex'))
        IS NOT TRUE THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform.commit_staged_settlement_deadline_v1(
    p_tenant uuid,p_obligation uuid,p_job uuid,p_request_identity text
) RETURNS TABLE (
    obligation_id uuid,artifact_id uuid,artifact_content_sha256 character(64),event_ordinal bigint,event_sha256 character(64),
    knowledge_commit_ordinal bigint,knowledge_commit_sha256 character(64),operation_observed_at timestamptz
) LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    ob dayu_platform.shadow_settlement_obligations%ROWTYPE;
    prev dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    a dayu_platform.quant_artifacts%ROWTYPE;
    e dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    preview record;
    appended record;
    kept record;
BEGIN
    PERFORM dayu_shadow_execution._require_settlement_deadline_release_v1(p_tenant);
    ob:=dayu_platform._stage_o15_lock_confirmation_v1(p_tenant,p_obligation);
    IF (ob.continuation_job_run_id=p_job AND ob.continuation_generation=0 AND (p_request_identity COLLATE pg_catalog."C") ~ '^[0-9a-f]{64}$'
        AND ob.continuation_request_identity_sha256::text=p_request_identity) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SETTLEMENT_DEADLINE_SOURCE_INVALID';
    END IF;
    -- 相同语义操作在产生新时间样本前先读留存源。
    IF ob.economic_state='FAILED_CLOSED' THEN
        SELECT * INTO STRICT kept FROM dayu_platform._read_staged_settlement_deadline_v1(p_tenant,p_obligation,2);
    ELSE
        SELECT * INTO STRICT preview FROM dayu_platform.preview_settlement_deadline_witness_v1(p_tenant,p_obligation,p_job,p_request_identity);
        SELECT x.* INTO STRICT prev FROM dayu_platform.shadow_settlement_obligation_events x
          WHERE (x.tenant_id,x.obligation_id,x.event_ordinal,x.event_sha256)=(p_tenant,p_obligation,1,preview.confirmation_event_sha256);
        a:=dayu_platform._write_staged_deadline_artifact_v1(p_tenant,preview.payload_bytes,preview.observed_at,false);
        SELECT * INTO STRICT appended FROM dayu_platform._append_o15_deadline_knowledge_v1(
            ob,prev,preview.observed_at,a.artifact_id,a.artifact_content_sha256);
        e:=appended.event_after;
        PERFORM dayu_platform._close_staged_o15_deadline_checkpoint_v1(p_tenant,p_obligation,e.event_ordinal,a.artifact_id,a.artifact_content_sha256);
        SELECT * INTO STRICT kept FROM dayu_platform._read_staged_settlement_deadline_v1(p_tenant,p_obligation,e.event_ordinal);
    END IF;
    a:=kept.failure;
    e:=kept.closed_event;
    RETURN QUERY SELECT e.obligation_id,a.artifact_id,a.artifact_content_sha256,e.event_ordinal,e.event_sha256,
        e.knowledge_commit_ordinal,e.knowledge_commit_sha256,e.created_at;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SETTLEMENT_DEADLINE_CLOSURE_INVALID';
WHEN serialization_failure OR deadlock_detected OR lock_not_available THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='SETTLEMENT_DEADLINE_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform._encode_staged_deadline_event_v1(dayu_platform.shadow_settlement_obligation_events)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_staged_o15_deadline_before_checkpoint_v1(
    dayu_platform.shadow_settlement_obligation_events,dayu_platform.unit_arm_continuation_checkpoints)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._assert_o02_deadline_witness_v1(uuid,uuid,bigint,timestamptz,uuid,character) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._read_staged_settlement_deadline_v1(uuid,uuid,bigint) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.commit_staged_settlement_deadline_v1(uuid,uuid,uuid,text) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._guard_staged_deadline_closure_v1() OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._encode_staged_deadline_event_v1(dayu_platform.shadow_settlement_obligation_events),
    dayu_platform._read_staged_o15_deadline_before_checkpoint_v1(
        dayu_platform.shadow_settlement_obligation_events,dayu_platform.unit_arm_continuation_checkpoints),
    dayu_platform._assert_o02_deadline_witness_v1(uuid,uuid,bigint,timestamptz,uuid,character),
    dayu_platform._read_staged_settlement_deadline_v1(uuid,uuid,bigint),
    dayu_platform.commit_staged_settlement_deadline_v1(uuid,uuid,uuid,text),
    dayu_platform._guard_staged_deadline_closure_v1()
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.commit_staged_settlement_deadline_v1(uuid,uuid,uuid,text)
TO dayu_platform_system_executor;
CREATE CONSTRAINT TRIGGER staged_deadline_artifact_closure_v1
AFTER INSERT OR UPDATE ON dayu_platform.quant_artifacts DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
EXECUTE FUNCTION dayu_platform._guard_staged_deadline_closure_v1();
CREATE CONSTRAINT TRIGGER staged_deadline_event_closure_v1
AFTER INSERT ON dayu_platform.shadow_settlement_obligation_events DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
EXECUTE FUNCTION dayu_platform._guard_staged_deadline_closure_v1();
CREATE CONSTRAINT TRIGGER staged_deadline_checkpoint_closure_v1
AFTER UPDATE ON dayu_platform.unit_arm_continuation_checkpoints DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
EXECUTE FUNCTION dayu_platform._guard_staged_deadline_closure_v1();
ALTER TABLE dayu_platform.quant_artifacts ENABLE ALWAYS TRIGGER staged_deadline_artifact_closure_v1;
ALTER TABLE dayu_platform.shadow_settlement_obligation_events ENABLE ALWAYS TRIGGER staged_deadline_event_closure_v1;
ALTER TABLE dayu_platform.unit_arm_continuation_checkpoints ENABLE ALWAYS TRIGGER staged_deadline_checkpoint_closure_v1;
