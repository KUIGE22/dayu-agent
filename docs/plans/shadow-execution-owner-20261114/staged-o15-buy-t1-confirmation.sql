-- 隔离候选，限定初代确认。SYSTEM 调用方只提交定位键；所有 Job 与回执材料来自锁定后的真实父行。
-- 此 SQL 不执行 Job enqueue、checkpoint delegation 或经济结算。
CREATE FUNCTION dayu_platform._stage_o15_assert_system_v1(p_tenant uuid) RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER CALLED ON NULL INPUT
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on
AS $body$
BEGIN
    IF p_tenant IS NULL OR pg_catalog.current_setting('app.tenant_id',true) IS DISTINCT FROM p_tenant::text
       OR pg_catalog.current_setting('role',true) IS DISTINCT FROM 'none' OR pg_catalog.pg_my_temp_schema()<>0
       OR NOT EXISTS (
           SELECT 1 FROM pg_catalog.pg_roles s
           JOIN pg_catalog.pg_auth_members m ON m.member=s.oid
           WHERE s.rolname=SESSION_USER AND s.rolcanlogin AND s.rolinherit
             AND NOT (s.rolsuper OR s.rolcreaterole OR s.rolcreatedb OR s.rolreplication OR s.rolbypassrls)
             AND m.roleid='dayu_platform_system_executor'::pg_catalog.regrole
             AND m.inherit_option AND NOT (m.set_option OR m.admin_option)
             AND NOT EXISTS (
                 SELECT 1 FROM pg_catalog.pg_auth_members other
                 WHERE other.member=s.oid AND other.roleid<>m.roleid
             )
             AND NOT pg_catalog.pg_has_role(s.oid,'dayu_platform_app'::pg_catalog.regrole,'MEMBER')
             AND NOT pg_catalog.pg_has_role(s.oid,'dayu_platform_function_owner'::pg_catalog.regrole,'MEMBER')
       ) THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='SETTLEMENT_SYSTEM_AUTHORIZATION_DENIED';
    END IF;
END;
$body$;

CREATE FUNCTION dayu_platform._stage_o15_confirmation_request_v1(
    p_ob dayu_platform.shadow_settlement_obligations,p_created timestamptz
) RETURNS dayu_platform.settlement_job_request_receipts
LANGUAGE plpgsql VOLATILE SECURITY INVOKER CALLED ON NULL INPUT
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE d record; j record; r dayu_platform.settlement_job_request_receipts%ROWTYPE;
BEGIN
    SELECT x.id,x.job_type,x.payload_schema_name,x.payload_schema_version,x.max_attempts,x.retry_base_seconds,
           x.retry_max_seconds,x.lease_duration_seconds
    INTO STRICT d FROM dayu_platform.job_definitions x
    WHERE (x.tenant_id,x.id)=(p_ob.tenant_id,p_ob.continuation_job_definition_id)
    FOR SHARE;
    SELECT x.id,x.definition_id,x.idempotency_key,x.request_payload_schema_name,x.request_payload_schema_version,
           x.payload_bytes,x.payload_sha256,x.original_available_at,x.deadline_at,x.request_fingerprint,x.created_at
    INTO STRICT j FROM dayu_platform.job_runs x
    WHERE (x.tenant_id,x.definition_id,x.idempotency_key)=(p_ob.tenant_id,d.id,p_ob.continuation_job_idempotency_key)
    FOR SHARE;
    IF ROW(d.job_type,d.payload_schema_name,d.payload_schema_version,d.max_attempts,d.retry_base_seconds,
           d.retry_max_seconds,d.lease_duration_seconds,j.definition_id,j.idempotency_key,j.request_payload_schema_name,
           j.request_payload_schema_version,j.payload_bytes,j.payload_sha256,j.original_available_at,j.deadline_at,
           j.request_fingerprint)
        IS DISTINCT FROM ROW(p_ob.continuation_job_type,p_ob.continuation_payload_schema_name,
           p_ob.continuation_payload_schema_version,p_ob.continuation_max_attempts,p_ob.continuation_retry_base_seconds,
           p_ob.continuation_retry_max_seconds,p_ob.continuation_lease_duration_seconds,p_ob.continuation_job_definition_id,
           p_ob.continuation_job_idempotency_key,p_ob.continuation_payload_schema_name,p_ob.continuation_payload_schema_version,
           p_ob.continuation_payload_bytes,p_ob.continuation_payload_sha256,p_ob.original_available_at,p_ob.deadline_at,
           p_ob.continuation_request_fingerprint)
       OR j.created_at<p_ob.created_at THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_JOB_REQUEST_READBACK_MISMATCH';
    END IF;
    -- 初次调用在取得 Job 锁后取 PG 时间，重放使用已留存回执时间。
    r := ROW(p_ob.tenant_id,j.id,d.id,d.job_type,d.payload_schema_name,d.payload_schema_version,d.max_attempts,
             d.retry_base_seconds,d.retry_max_seconds,d.lease_duration_seconds,j.idempotency_key,
             j.request_payload_schema_name,j.request_payload_schema_version,j.payload_bytes,j.payload_sha256,
             j.original_available_at,j.deadline_at,j.request_fingerprint,p_ob.continuation_request_identity_sha256,
             NULL,1,NULL,COALESCE(p_created,pg_catalog.clock_timestamp()))::dayu_platform.settlement_job_request_receipts;
    IF r.created_at<j.created_at THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_JOB_REQUEST_READBACK_MISMATCH';
    END IF;
    RETURN dayu_platform._stage_o15_q77_seal_v1(r);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_JOB_REQUEST_READBACK_MISMATCH';
END;
$body$;

CREATE FUNCTION dayu_platform._stage_o15_confirmed_projection_v1(
    p_ob dayu_platform.shadow_settlement_obligations,p_receipt dayu_platform.settlement_job_request_receipts
) RETURNS dayu_platform.shadow_settlement_obligations
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER CALLED ON NULL INPUT
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
BEGIN
    p_ob.enqueue_state:='CONFIRMED';
    p_ob.continuation_job_run_id:=p_receipt.job_run_id;
    p_ob.job_request_receipt_id:=p_receipt.request_receipt_id;
    p_ob.job_request_receipt_version:=p_receipt.request_receipt_version;
    p_ob.job_request_receipt_sha256:=p_receipt.request_receipt_sha256;
    p_ob.row_version:=1;
    p_ob.continuation_sha256:=dayu_platform._normal_settlement_q021_hash_v1_internal(p_ob);
    RETURN p_ob;
END;
$body$;

CREATE FUNCTION dayu_platform._stage_o15_created_projection_v1(p_ob dayu_platform.shadow_settlement_obligations)
RETURNS dayu_platform.shadow_settlement_obligations
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER CALLED ON NULL INPUT
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
BEGIN
    p_ob.enqueue_state:='PENDING';
    p_ob.economic_state:='PENDING_T1';
    p_ob.continuation_job_run_id:=NULL;
    p_ob.job_request_receipt_id:=NULL;
    p_ob.job_request_receipt_version:=NULL;
    p_ob.job_request_receipt_sha256:=NULL;
    p_ob.closed_at:=NULL;
    p_ob.last_decision_batch_id:=p_ob.created_decision_batch_id;
    p_ob.last_decision_batch_version:=p_ob.created_decision_batch_version;
    p_ob.last_decision_batch_sha256:=p_ob.created_decision_batch_sha256;
    p_ob.last_unit_id:=p_ob.created_unit_id;
    p_ob.last_unit_version:=p_ob.created_unit_version;
    p_ob.last_unit_sha256:=p_ob.created_unit_sha256;
    p_ob.last_candidate_id:=p_ob.created_candidate_id;
    p_ob.last_security_id:=p_ob.created_security_id;
    p_ob.last_execution_window_id:=p_ob.created_execution_window_id;
    p_ob.last_effect_kind:=p_ob.created_effect_kind;
    p_ob.last_effect_ordinal:=p_ob.created_effect_ordinal;
    p_ob.last_effect_bundle_id:=p_ob.created_effect_bundle_id;
    p_ob.last_effect_bundle_version:=p_ob.created_effect_bundle_version;
    p_ob.last_effect_bundle_sha256:=p_ob.created_effect_bundle_sha256;
    p_ob.row_version:=0;
    p_ob.continuation_sha256:=dayu_platform._normal_settlement_q021_hash_v1_internal(p_ob);
    RETURN p_ob;
END;
$body$;

CREATE FUNCTION dayu_platform._stage_o15_confirm_event_v1(
    p_created dayu_platform.shadow_settlement_obligation_events,
    p_after dayu_platform.shadow_settlement_obligations,p_time timestamptz
) RETURNS dayu_platform.shadow_settlement_obligation_events
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER CALLED ON NULL INPUT
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE e dayu_platform.shadow_settlement_obligation_events%ROWTYPE:=p_created;
BEGIN
    e.event_ordinal:=1;
    e.event_kind:='ENQUEUE_CONFIRMED';
    e.business_effective_at:=p_time;
    e.created_at:=p_time;
    e.knowledge_commit_ordinal:=NULL;
    e.knowledge_manifest_root_sha256:=NULL;
    e.knowledge_commit_sha256:=NULL;
    e.prior_event_ordinal:=p_created.event_ordinal;
    e.prior_event_sha256:=p_created.event_sha256;
    e.prior_row_version:=p_created.new_row_version;
    e.prior_continuation_sha256:=p_created.new_continuation_sha256;
    e.prior_enqueue_state:=p_created.new_enqueue_state;
    e.prior_economic_state:=p_created.new_economic_state;
    e.new_row_version:=p_after.row_version;
    e.new_continuation_sha256:=p_after.continuation_sha256;
    e.new_enqueue_state:=p_after.enqueue_state;
    e.new_economic_state:=p_after.economic_state;
    e.job_run_id:=p_after.continuation_job_run_id;
    e.job_request_receipt_id:=p_after.job_request_receipt_id;
    e.job_request_receipt_version:=p_after.job_request_receipt_version;
    e.job_request_receipt_sha256:=p_after.job_request_receipt_sha256;
    e.event_sha256:=pg_catalog.encode(pg_catalog.sha256(dayu_platform.knowledge_settlement_content_preimage_v1(e)),'hex');
    RETURN e;
END;
$body$;

CREATE FUNCTION dayu_platform._stage_o15_gen0_created_event_v1(p_ob dayu_platform.shadow_settlement_obligations)
RETURNS dayu_platform.shadow_settlement_obligation_events
LANGUAGE plpgsql STABLE SECURITY INVOKER CALLED ON NULL INPUT
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE e dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
BEGIN
    SELECT x.* INTO STRICT e FROM dayu_platform.shadow_settlement_obligation_events x
    WHERE (x.tenant_id,x.obligation_id,x.event_ordinal)=(p_ob.tenant_id,p_ob.obligation_id,0);
    -- 完整 lineage 由冻结 Q75→Q21 FK 强制；下列为不在该 FK 内的历史状态与请求字段。
    IF ROW(e.event_kind,e.new_row_version,e.new_continuation_sha256,e.new_enqueue_state,e.new_economic_state,
           e.continuation_generation,e.calendar_snapshot_sha256,e.continuation_request_identity_sha256,
           e.generation_chain_root_sha256,e.original_available_at,e.deadline_at,e.business_effective_at,e.created_at)
        IS DISTINCT FROM ROW('CREATED',0,p_ob.continuation_sha256,'PENDING','PENDING_T1',p_ob.continuation_generation,
           p_ob.calendar_snapshot_sha256,p_ob.continuation_request_identity_sha256,p_ob.generation_chain_root_sha256,
           p_ob.original_available_at,p_ob.deadline_at,p_ob.created_at,p_ob.created_at)
       OR num_nonnulls(e.prior_event_ordinal,e.prior_event_sha256,e.prior_row_version,e.prior_continuation_sha256,
           e.prior_enqueue_state,e.prior_economic_state,e.job_run_id,e.job_request_receipt_id,
           e.job_request_receipt_version,e.job_request_receipt_sha256)<>0 THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_CONFIRMATION_CONVERGENCE_INVALID';
    END IF;
    RETURN e;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_CONFIRMATION_CONVERGENCE_INVALID';
END;
$body$;

CREATE FUNCTION dayu_platform._stage_o15_gen0_readback_v1(
    p_ob dayu_platform.shadow_settlement_obligations,p_receipt dayu_platform.settlement_job_request_receipts
) RETURNS dayu_platform.settlement_job_request_receipts
LANGUAGE plpgsql VOLATILE SECURITY INVOKER CALLED ON NULL INPUT
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE pending dayu_platform.shadow_settlement_obligations%ROWTYPE;
    created dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    expected dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    event dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    previous dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
BEGIN
    IF p_ob.continuation_generation IS DISTINCT FROM 0 OR p_ob.enqueue_state IS DISTINCT FROM 'CONFIRMED'
       OR ROW(p_ob.tenant_id,p_ob.continuation_job_run_id,p_ob.continuation_request_identity_sha256,
              p_ob.job_request_receipt_id,p_ob.job_request_receipt_version,p_ob.job_request_receipt_sha256)
           IS DISTINCT FROM ROW(p_receipt.tenant_id,p_receipt.job_run_id,p_receipt.request_identity_sha256,
              p_receipt.request_receipt_id,p_receipt.request_receipt_version,p_receipt.request_receipt_sha256)
       OR p_ob.continuation_sha256 IS DISTINCT FROM dayu_platform._normal_settlement_q021_hash_v1_internal(p_ob)
       OR p_receipt IS DISTINCT FROM dayu_platform._stage_o15_confirmation_request_v1(p_ob,p_receipt.created_at) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_CONFIRMATION_CONVERGENCE_INVALID';
    END IF;
    IF EXISTS (
        SELECT 1 FROM dayu_platform.settlement_job_request_receipts x
        WHERE (x.tenant_id,x.job_run_id)=(p_receipt.tenant_id,p_receipt.job_run_id)
          AND x.request_identity_sha256 IS DISTINCT FROM p_receipt.request_identity_sha256
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_JOB_REQUEST_READBACK_MISMATCH';
    END IF;
    pending:=dayu_platform._stage_o15_created_projection_v1(p_ob);
    created:=dayu_platform._stage_o15_gen0_created_event_v1(pending);
    expected:=dayu_platform._stage_o15_confirm_event_v1(created,
        dayu_platform._stage_o15_confirmed_projection_v1(pending,p_receipt),p_receipt.created_at);
    previous:=created;
    FOR event IN SELECT x.* FROM dayu_platform.shadow_settlement_obligation_events x
        WHERE (x.tenant_id,x.obligation_id)=(p_ob.tenant_id,p_ob.obligation_id) AND x.event_ordinal>0
        ORDER BY x.event_ordinal
    LOOP
        IF event.event_ordinal=1 THEN
            expected.knowledge_commit_ordinal:=event.knowledge_commit_ordinal;
            expected.knowledge_manifest_root_sha256:=event.knowledge_manifest_root_sha256;
            expected.knowledge_commit_sha256:=event.knowledge_commit_sha256;
            IF event IS DISTINCT FROM expected THEN
                RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_CONFIRMATION_CONVERGENCE_INVALID';
            END IF;
        END IF;
        IF ROW(event.event_ordinal,event.prior_event_ordinal,event.prior_event_sha256,event.prior_row_version,
               event.prior_continuation_sha256,event.prior_enqueue_state,event.prior_economic_state,event.new_row_version,
               event.continuation_generation,event.continuation_request_identity_sha256,event.generation_chain_root_sha256,
               event.job_run_id,event.job_request_receipt_id,event.job_request_receipt_version,event.job_request_receipt_sha256,
               event.calendar_snapshot_sha256,event.original_available_at,event.deadline_at,event.new_enqueue_state)
            IS DISTINCT FROM ROW(previous.event_ordinal+1,previous.event_ordinal,previous.event_sha256,
               previous.new_row_version,previous.new_continuation_sha256,previous.new_enqueue_state,
               previous.new_economic_state,previous.new_row_version+1,p_ob.continuation_generation,
               p_ob.continuation_request_identity_sha256,p_ob.generation_chain_root_sha256,p_receipt.job_run_id,
               p_receipt.request_receipt_id,p_receipt.request_receipt_version,p_receipt.request_receipt_sha256,
               p_ob.calendar_snapshot_sha256,p_ob.original_available_at,p_ob.deadline_at,'CONFIRMED')
           OR event.knowledge_commit_ordinal<=previous.knowledge_commit_ordinal THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_CONFIRMATION_CONVERGENCE_INVALID';
        END IF;
        previous:=event;
    END LOOP;
    IF previous.event_ordinal<1 OR ROW(previous.new_row_version,previous.new_continuation_sha256,
           previous.new_enqueue_state,previous.new_economic_state)
       IS DISTINCT FROM ROW(p_ob.row_version,p_ob.continuation_sha256,p_ob.enqueue_state,p_ob.economic_state) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_CONFIRMATION_CONVERGENCE_INVALID';
    END IF;
    RETURN p_receipt;
END;
$body$;

CREATE FUNCTION dayu_platform._stage_o15_lock_confirmation_v1(p_tenant uuid,p_obligation uuid)
RETURNS dayu_platform.shadow_settlement_obligations
LANGUAGE plpgsql VOLATILE SECURITY INVOKER CALLED ON NULL INPUT
SET search_path=pg_catalog,dayu_platform,dayu_shadow_execution,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE loc dayu_platform.shadow_settlement_obligations%ROWTYPE;
    ob dayu_platform.shadow_settlement_obligations%ROWTYPE;
    checkpoint dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
BEGIN
    SELECT x.* INTO STRICT loc FROM dayu_platform.shadow_settlement_obligations x
    WHERE (x.tenant_id,x.obligation_id)=(p_tenant,p_obligation);

    -- 与原结算根使用同一顺序：checkpoint → Q79 → Q21 → Job 定义及实例。
    SELECT x.* INTO STRICT checkpoint FROM dayu_platform.unit_arm_continuation_checkpoints x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.decision_batch_id,
           x.decision_batch_version,x.decision_batch_sha256,x.arm_id,x.arm_code,x.portfolio_id,x.portfolio_version,
           x.portfolio_sha256,x.unit_id,x.unit_version,x.unit_sha256,x.candidate_id,x.security_id,x.execution_window_id)
        = (loc.tenant_id,loc.experiment_id,loc.experiment_version,loc.experiment_config_sha256,loc.decision_batch_id,
           loc.decision_batch_version,loc.decision_batch_sha256,loc.arm_id,loc.arm_code,loc.portfolio_id,loc.portfolio_version,
           loc.portfolio_sha256,loc.unit_id,loc.unit_version,loc.unit_sha256,loc.candidate_id,loc.security_id,loc.execution_window_id)
    FOR UPDATE;
    PERFORM dayu_shadow_execution._lock_o15_buy_t1_knowledge_v1(
        loc.tenant_id,loc.experiment_id,loc.experiment_version,loc.experiment_config_sha256);
    SELECT x.* INTO STRICT ob FROM dayu_platform.shadow_settlement_obligations x
    WHERE (x.tenant_id,x.obligation_id)=(p_tenant,p_obligation)
    FOR UPDATE;
    IF ob IS DISTINCT FROM loc THEN
        RAISE EXCEPTION USING ERRCODE='40001', MESSAGE='SETTLEMENT_CONFIRMATION_LOCATOR_CHANGED';
    END IF;
    RETURN ob;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_CONFIRMATION_CONVERGENCE_INVALID';
END;
$body$;

CREATE FUNCTION dayu_platform.confirm_settlement_job_request_v1(
    p_tenant uuid,p_obligation uuid,p_generation bigint,p_identity char(64)
) RETURNS dayu_platform.settlement_job_request_receipts
LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE ob dayu_platform.shadow_settlement_obligations%ROWTYPE;
    after_ob dayu_platform.shadow_settlement_obligations%ROWTYPE;
    updated dayu_platform.shadow_settlement_obligations%ROWTYPE;
    r dayu_platform.settlement_job_request_receipts%ROWTYPE;
    kh dayu_platform.settlement_knowledge_heads%ROWTYPE;
    prior dayu_platform.settlement_knowledge_commits%ROWTYPE;
    k dayu_platform.settlement_knowledge_commits%ROWTYPE;
    created dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    e dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    ob:=dayu_platform._stage_o15_lock_confirmation_v1(p_tenant,p_obligation);
    IF p_generation IS DISTINCT FROM 0 OR p_generation IS DISTINCT FROM ob.continuation_generation
       OR p_identity IS DISTINCT FROM ob.continuation_request_identity_sha256 THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_CONFIRMATION_CONVERGENCE_INVALID';
    END IF;
    IF ob.enqueue_state='CONFIRMED' THEN
        SELECT x.* INTO STRICT r FROM dayu_platform.settlement_job_request_receipts x
        WHERE (x.tenant_id,x.job_run_id,x.request_identity_sha256)=(p_tenant,ob.continuation_job_run_id,p_identity);
        RETURN dayu_platform._stage_o15_gen0_readback_v1(ob,r);
    END IF;

    IF ob IS DISTINCT FROM dayu_platform._stage_o15_created_projection_v1(ob)
       OR NOT EXISTS (
          SELECT 1 FROM dayu_platform.unit_arm_continuation_checkpoints x
          WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.decision_batch_id,
                 x.decision_batch_version,x.decision_batch_sha256,x.arm_id,x.arm_code,x.portfolio_id,x.portfolio_version,
                 x.portfolio_sha256,x.unit_id,x.unit_version,x.unit_sha256,x.candidate_id,x.security_id,x.execution_window_id)
              = (ob.tenant_id,ob.experiment_id,ob.experiment_version,ob.experiment_config_sha256,ob.decision_batch_id,
                 ob.decision_batch_version,ob.decision_batch_sha256,ob.arm_id,ob.arm_code,ob.portfolio_id,ob.portfolio_version,
                 ob.portfolio_sha256,ob.unit_id,ob.unit_version,ob.unit_sha256,ob.candidate_id,ob.security_id,ob.execution_window_id)
            AND x.state='FILLED_SETTLEMENT_PENDING'
       ) OR EXISTS (
          SELECT 1 FROM dayu_platform.shadow_settlement_obligation_events x
          WHERE (x.tenant_id,x.obligation_id)=(p_tenant,p_obligation) AND x.event_ordinal>0
       ) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_CONFIRMATION_CONVERGENCE_INVALID';
    END IF;
    created:=dayu_platform._stage_o15_gen0_created_event_v1(ob);
    r:=dayu_platform._stage_o15_confirmation_request_v1(ob,NULL);
    IF EXISTS (SELECT 1 FROM dayu_platform.settlement_job_request_receipts x
               WHERE (x.tenant_id,x.job_run_id)=(r.tenant_id,r.job_run_id)) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_JOB_REQUEST_READBACK_MISMATCH';
    END IF;
    SELECT x.* INTO STRICT kh FROM dayu_platform.settlement_knowledge_heads x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256)
        = (ob.tenant_id,ob.experiment_id,ob.experiment_version,ob.experiment_config_sha256);
    SELECT x.* INTO STRICT prior FROM dayu_platform.settlement_knowledge_commits x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.knowledge_commit_ordinal,
           x.knowledge_manifest_root_sha256,x.knowledge_commit_sha256)
        = (kh.tenant_id,kh.experiment_id,kh.experiment_version,kh.experiment_config_sha256,kh.head_knowledge_commit_ordinal,
           kh.head_knowledge_manifest_root_sha256,kh.head_knowledge_commit_sha256);
    IF r.created_at<kh.updated_at OR created.knowledge_commit_ordinal>prior.knowledge_commit_ordinal THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_CONFIRMATION_CONVERGENCE_INVALID';
    END IF;
    IF kh.row_version=9223372036854775807 OR kh.head_knowledge_commit_ordinal=9223372036854775807 THEN
        RAISE EXCEPTION USING ERRCODE='22003', MESSAGE='SETTLEMENT_EVENT_ORDINAL_OVERFLOW';
    END IF;
    after_ob:=dayu_platform._stage_o15_confirmed_projection_v1(ob,r);
    e:=dayu_platform._stage_o15_confirm_event_v1(created,after_ob,r.created_at);
    k:=ROW(kh.tenant_id,kh.experiment_id,kh.experiment_version,kh.experiment_config_sha256,
        prior.knowledge_commit_ordinal+1,prior.knowledge_commit_ordinal,prior.knowledge_manifest_root_sha256,
        prior.knowledge_commit_sha256,e.obligation_id,e.event_ordinal,e.event_sha256,
        pg_catalog.encode(pg_catalog.sha256(dayu_platform.knowledge_settlement_manifest_preimage_v1(kh,prior,e)),'hex'),
        pg_catalog.encode(pg_catalog.sha256(dayu_platform.knowledge_settlement_commit_preimage_v1(kh,prior,e)),'hex'),
        e.created_at)::dayu_platform.settlement_knowledge_commits;
    e.knowledge_commit_ordinal:=k.knowledge_commit_ordinal;
    e.knowledge_manifest_root_sha256:=k.knowledge_manifest_root_sha256;
    e.knowledge_commit_sha256:=k.knowledge_commit_sha256;
    INSERT INTO dayu_platform.settlement_job_request_receipts SELECT (r).*;
    INSERT INTO dayu_platform.settlement_knowledge_commits SELECT (k).*;
    INSERT INTO dayu_platform.shadow_settlement_obligation_events SELECT (e).*;

    UPDATE dayu_platform.shadow_settlement_obligations x
    SET enqueue_state=after_ob.enqueue_state,continuation_job_run_id=after_ob.continuation_job_run_id,
        job_request_receipt_id=after_ob.job_request_receipt_id,job_request_receipt_version=after_ob.job_request_receipt_version,
        job_request_receipt_sha256=after_ob.job_request_receipt_sha256,continuation_sha256=after_ob.continuation_sha256,
        row_version=after_ob.row_version
    WHERE (x.tenant_id,x.obligation_id)=(ob.tenant_id,ob.obligation_id) AND x IS NOT DISTINCT FROM ob
    RETURNING x.* INTO updated;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='40001', MESSAGE='SETTLEMENT_CONFIRMATION_OBLIGATION_CAS_CONFLICT';
    END IF;
    IF updated IS DISTINCT FROM after_ob THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_CONFIRMATION_CONVERGENCE_INVALID';
    END IF;
    UPDATE dayu_platform.settlement_knowledge_heads x
    SET head_knowledge_commit_ordinal=k.knowledge_commit_ordinal,head_knowledge_manifest_root_sha256=k.knowledge_manifest_root_sha256,
        head_knowledge_commit_sha256=k.knowledge_commit_sha256,row_version=kh.row_version+1,updated_at=k.created_at
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256)
        = (kh.tenant_id,kh.experiment_id,kh.experiment_version,kh.experiment_config_sha256)
      AND x IS NOT DISTINCT FROM kh;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='40001', MESSAGE='SETTLEMENT_KNOWLEDGE_CAS_CONFLICT';
    END IF;
    PERFORM dayu_platform._normal_settlement_knowledge_prefix_v1_internal(
        ob.tenant_id,ob.experiment_id,ob.experiment_version,ob.experiment_config_sha256);
    SELECT x.* INTO STRICT r FROM dayu_platform.settlement_job_request_receipts x
    WHERE (x.tenant_id,x.job_run_id,x.request_identity_sha256)=(p_tenant,after_ob.continuation_job_run_id,p_identity);
    RETURN dayu_platform._stage_o15_gen0_readback_v1(after_ob,r);
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_CONFIRMATION_CONVERGENCE_INVALID';
END;
$body$;

-- 已存在回执需要锁链作一致性验证，在普通 SYSTEM 事务调用。
CREATE FUNCTION dayu_platform.read_settlement_job_confirmation_v1(
    p_tenant uuid,p_job uuid,p_identity char(64)
) RETURNS SETOF dayu_platform.settlement_job_request_receipts
LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT
SET search_path=pg_catalog,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE r dayu_platform.settlement_job_request_receipts%ROWTYPE;
    ob dayu_platform.shadow_settlement_obligations%ROWTYPE;
    obligation_id uuid;
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF p_job IS NULL OR (p_identity COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_CONFIRMATION_CONVERGENCE_INVALID';
    END IF;
    SELECT x.* INTO r FROM dayu_platform.settlement_job_request_receipts x
    WHERE (x.tenant_id,x.job_run_id,x.request_identity_sha256)=(p_tenant,p_job,p_identity);
    IF NOT FOUND THEN
        IF EXISTS (SELECT 1 FROM dayu_platform.settlement_job_request_receipts x
                   WHERE (x.tenant_id,x.job_run_id)=(p_tenant,p_job)) THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_JOB_REQUEST_READBACK_MISMATCH';
        END IF;
        RETURN;
    END IF;
    SELECT x.obligation_id INTO STRICT obligation_id FROM dayu_platform.shadow_settlement_obligations x
    WHERE (x.tenant_id,x.continuation_job_run_id,x.continuation_request_identity_sha256)=(p_tenant,p_job,p_identity);
    ob:=dayu_platform._stage_o15_lock_confirmation_v1(p_tenant,obligation_id);
    RETURN NEXT dayu_platform._stage_o15_gen0_readback_v1(ob,r);
    RETURN;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SETTLEMENT_CONFIRMATION_CONVERGENCE_INVALID';
END;
$body$;

ALTER FUNCTION dayu_platform._stage_o15_assert_system_v1(uuid) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._stage_o15_confirmation_request_v1(dayu_platform.shadow_settlement_obligations,timestamptz)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._stage_o15_confirmed_projection_v1(
    dayu_platform.shadow_settlement_obligations,dayu_platform.settlement_job_request_receipts) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._stage_o15_created_projection_v1(dayu_platform.shadow_settlement_obligations)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._stage_o15_confirm_event_v1(
    dayu_platform.shadow_settlement_obligation_events,dayu_platform.shadow_settlement_obligations,timestamptz)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._stage_o15_gen0_created_event_v1(dayu_platform.shadow_settlement_obligations)
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._stage_o15_gen0_readback_v1(
    dayu_platform.shadow_settlement_obligations,dayu_platform.settlement_job_request_receipts) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._stage_o15_lock_confirmation_v1(uuid,uuid) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.confirm_settlement_job_request_v1(uuid,uuid,bigint,char(64)) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.read_settlement_job_confirmation_v1(uuid,uuid,char(64)) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._stage_o15_assert_system_v1(uuid),
    dayu_platform._stage_o15_confirmation_request_v1(dayu_platform.shadow_settlement_obligations,timestamptz),
    dayu_platform._stage_o15_confirmed_projection_v1(
        dayu_platform.shadow_settlement_obligations,dayu_platform.settlement_job_request_receipts),
    dayu_platform._stage_o15_created_projection_v1(dayu_platform.shadow_settlement_obligations),
    dayu_platform._stage_o15_confirm_event_v1(
        dayu_platform.shadow_settlement_obligation_events,dayu_platform.shadow_settlement_obligations,timestamptz),
    dayu_platform._stage_o15_gen0_created_event_v1(dayu_platform.shadow_settlement_obligations),
    dayu_platform._stage_o15_gen0_readback_v1(
        dayu_platform.shadow_settlement_obligations,dayu_platform.settlement_job_request_receipts),
    dayu_platform._stage_o15_lock_confirmation_v1(uuid,uuid),
    dayu_platform.confirm_settlement_job_request_v1(uuid,uuid,bigint,char(64)),
    dayu_platform.read_settlement_job_confirmation_v1(uuid,uuid,char(64))
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.confirm_settlement_job_request_v1(uuid,uuid,bigint,char(64)),
    dayu_platform.read_settlement_job_confirmation_v1(uuid,uuid,char(64)) TO dayu_platform_system_executor;

GRANT SELECT, INSERT ON dayu_platform.settlement_job_request_receipts TO dayu_platform_function_owner;
GRANT SELECT (created_at) ON dayu_platform.job_runs TO dayu_platform_function_owner;
GRANT UPDATE (version) ON dayu_platform.job_definitions TO dayu_platform_function_owner;
-- UPDATE ACL 仅供行锁，RLS CHECK 禁止此角色修改 Job 定义；仅增加目标结算类型的可见性。
CREATE POLICY staged_o15_confirmation_definition_read_v1 ON dayu_platform.job_definitions
FOR SELECT TO dayu_platform_function_owner
USING (
    tenant_id=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid
    AND job_type='SHADOW_T1_SETTLEMENT'
    AND payload_schema_name='investment.shadow-settlement-continuation' AND payload_schema_version=1
);
CREATE POLICY staged_o15_confirmation_definition_lock_v1 ON dayu_platform.job_definitions
FOR UPDATE TO dayu_platform_function_owner
USING (
    tenant_id=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid
    AND job_type='SHADOW_T1_SETTLEMENT'
    AND payload_schema_name='investment.shadow-settlement-continuation' AND payload_schema_version=1
) WITH CHECK (false);

-- 既有 Job SELECT 策略沿 definition→run→attempt/lease；保留后两者仅原模拟类型的可见性。
CREATE POLICY staged_o15_attempt_scope_v1 ON dayu_platform.job_attempts
AS RESTRICTIVE FOR ALL TO dayu_platform_function_owner
USING (EXISTS (
    SELECT 1 FROM dayu_platform.job_runs j JOIN dayu_platform.job_definitions d
      ON (d.tenant_id,d.id)=(j.tenant_id,j.definition_id)
    WHERE (j.tenant_id,j.id)=(job_attempts.tenant_id,job_attempts.job_run_id)
      AND d.job_type='investment.shadow.simulation.execute.v1'
      AND d.payload_schema_name='shadow_execution_request.v1' AND d.payload_schema_version=1
));
CREATE POLICY staged_o15_lease_scope_v1 ON dayu_platform.job_leases
AS RESTRICTIVE FOR ALL TO dayu_platform_function_owner
USING (EXISTS (
    SELECT 1 FROM dayu_platform.job_runs j JOIN dayu_platform.job_definitions d
      ON (d.tenant_id,d.id)=(j.tenant_id,j.definition_id)
    WHERE (j.tenant_id,j.id)=(job_leases.tenant_id,job_leases.job_run_id)
      AND d.job_type='investment.shadow.simulation.execute.v1'
      AND d.payload_schema_name='shadow_execution_request.v1' AND d.payload_schema_version=1
));
