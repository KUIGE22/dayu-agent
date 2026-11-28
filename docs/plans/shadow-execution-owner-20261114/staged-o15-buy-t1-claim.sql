-- 只为合格的结算队列提供初代领取准入。同一快照读取原请求及确认见证。
CREATE FUNCTION dayu_platform.is_settlement_claim_confirmed_v1(
    p_tenant uuid,p_job uuid,p_claimed_at timestamptz
) RETURNS boolean
LANGUAGE plpgsql STABLE SECURITY DEFINER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_platform,dayu_shadow_execution,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE j record; d record;
    ob dayu_platform.shadow_settlement_obligations%ROWTYPE;
    pending dayu_platform.shadow_settlement_obligations%ROWTYPE;
    r dayu_platform.settlement_job_request_receipts%ROWTYPE;
    expected dayu_platform.settlement_job_request_receipts%ROWTYPE;
    created dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    confirmed dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    event_image dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    kh dayu_platform.settlement_knowledge_heads%ROWTYPE;
    k dayu_platform.settlement_knowledge_commits%ROWTYPE;
    prior dayu_platform.settlement_knowledge_commits%ROWTYPE;
    member_event dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    manifest_preimage bytea; commit_preimage bytea;
    expected_ordinal bigint:=0;
BEGIN
    PERFORM dayu_shadow_execution._assert_application_v1(p_tenant);
    IF pg_catalog.pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF p_job IS NULL OR p_claimed_at IS NULL THEN RETURN false; END IF;

    SELECT x.definition_id,x.idempotency_key,x.request_payload_schema_name,x.request_payload_schema_version,
           x.payload_bytes,x.payload_sha256,x.original_available_at,x.deadline_at,x.request_fingerprint,x.created_at
    INTO STRICT j FROM dayu_platform.job_runs x
    WHERE (x.tenant_id,x.id)=(p_tenant,p_job) AND x.state='ready' AND x.current_attempt_number=0
      AND x.cancel_requested_at IS NULL
      AND p_claimed_at>=x.available_at AND p_claimed_at>=x.original_available_at AND p_claimed_at<x.deadline_at;
    SELECT x.job_type,x.payload_schema_name,x.payload_schema_version,x.max_attempts,
           x.retry_base_seconds,x.retry_max_seconds,x.lease_duration_seconds
    INTO STRICT d FROM dayu_platform.job_definitions x
    WHERE (x.tenant_id,x.id)=(p_tenant,j.definition_id) AND x.status='active'
      AND ROW(x.job_type,x.payload_schema_name,x.payload_schema_version,x.max_attempts,
              x.retry_base_seconds,x.retry_max_seconds,x.lease_duration_seconds)
        = ROW('SHADOW_T1_SETTLEMENT','investment.shadow-settlement-continuation',1,1,30,30,900);

    -- 先检查整个 Job 人口的唯一性，再判断其代次与状态。
    SELECT x.* INTO STRICT ob FROM dayu_platform.shadow_settlement_obligations x
    WHERE (x.tenant_id,x.continuation_job_run_id)=(p_tenant,p_job);
    SELECT x.* INTO STRICT r FROM dayu_platform.settlement_job_request_receipts x
    WHERE (x.tenant_id,x.job_run_id)=(p_tenant,p_job);
    IF ROW(ob.continuation_generation,ob.enqueue_state,ob.economic_state,ob.row_version)
          IS DISTINCT FROM ROW(0::bigint,'CONFIRMED','PENDING_T1',1::bigint)
       OR ROW(ob.continuation_job_definition_id,ob.continuation_job_type,ob.continuation_payload_schema_name,
              ob.continuation_payload_schema_version,ob.continuation_max_attempts,ob.continuation_retry_base_seconds,
              ob.continuation_retry_max_seconds,ob.continuation_lease_duration_seconds,ob.continuation_job_idempotency_key,
              ob.continuation_payload_bytes,ob.continuation_payload_sha256,ob.original_available_at,ob.deadline_at,
              ob.continuation_request_fingerprint)
          IS DISTINCT FROM ROW(j.definition_id,d.job_type,d.payload_schema_name,d.payload_schema_version,
              d.max_attempts,d.retry_base_seconds,d.retry_max_seconds,d.lease_duration_seconds,j.idempotency_key,
              j.payload_bytes,j.payload_sha256,j.original_available_at,j.deadline_at,j.request_fingerprint)
       OR ROW(j.request_payload_schema_name,j.request_payload_schema_version)
          IS DISTINCT FROM ROW(d.payload_schema_name,d.payload_schema_version)
       OR NOT (ob.created_at<=j.created_at AND j.created_at<=r.created_at AND r.created_at<=p_claimed_at) THEN
        RETURN false;
    END IF;
    expected:=ROW(p_tenant,p_job,j.definition_id,d.job_type,d.payload_schema_name,d.payload_schema_version,
        d.max_attempts,d.retry_base_seconds,d.retry_max_seconds,d.lease_duration_seconds,j.idempotency_key,
        j.request_payload_schema_name,j.request_payload_schema_version,j.payload_bytes,j.payload_sha256,
        j.original_available_at,j.deadline_at,j.request_fingerprint,ob.continuation_request_identity_sha256,
        NULL,1,NULL,r.created_at)::dayu_platform.settlement_job_request_receipts;
    IF r IS DISTINCT FROM dayu_platform._stage_o15_q77_seal_v1(expected) THEN RETURN false; END IF;
    pending:=dayu_platform._stage_o15_created_projection_v1(ob);
    IF ob IS DISTINCT FROM dayu_platform._stage_o15_confirmed_projection_v1(pending,r) THEN RETURN false; END IF;

    created:=dayu_platform._stage_o15_gen0_created_event_v1(pending);
    SELECT x.* INTO STRICT confirmed FROM dayu_platform.shadow_settlement_obligation_events x
    WHERE (x.tenant_id,x.obligation_id,x.event_ordinal)=(p_tenant,ob.obligation_id,1);
    event_image:=dayu_platform._stage_o15_confirm_event_v1(created,ob,r.created_at);
    event_image.knowledge_commit_ordinal:=confirmed.knowledge_commit_ordinal;
    event_image.knowledge_manifest_root_sha256:=confirmed.knowledge_manifest_root_sha256;
    event_image.knowledge_commit_sha256:=confirmed.knowledge_commit_sha256;
    IF confirmed IS DISTINCT FROM event_image
       OR created.event_sha256::text IS DISTINCT FROM pg_catalog.encode(pg_catalog.sha256(
           dayu_platform.knowledge_settlement_content_preimage_v1(created)),'hex') THEN RETURN false; END IF;

    SELECT x.* INTO STRICT kh FROM dayu_platform.settlement_knowledge_heads x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256)
        = (ob.tenant_id,ob.experiment_id,ob.experiment_version,ob.experiment_config_sha256);
    IF (0<created.knowledge_commit_ordinal AND created.knowledge_commit_ordinal<confirmed.knowledge_commit_ordinal
        AND confirmed.knowledge_commit_ordinal<=kh.head_knowledge_commit_ordinal) IS NOT TRUE THEN RETURN false; END IF;
    -- 采用原 O15 的摘要原像，在单个 STABLE 快照中验证至当前知识头。
    FOR k IN SELECT x.* FROM dayu_platform.settlement_knowledge_commits x
        WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256)
            = (kh.tenant_id,kh.experiment_id,kh.experiment_version,kh.experiment_config_sha256)
        ORDER BY x.knowledge_commit_ordinal
    LOOP
        IF k.knowledge_commit_ordinal IS DISTINCT FROM expected_ordinal THEN RETURN false; END IF;
        IF expected_ordinal=0 THEN
            IF num_nonnulls(k.prior_knowledge_commit_ordinal,k.prior_knowledge_manifest_root_sha256,
                k.prior_knowledge_commit_sha256,k.obligation_id,k.obligation_event_ordinal,k.obligation_event_sha256)<>0
            THEN RETURN false; END IF;
            manifest_preimage:=dayu_platform.knowledge_settlement_genesis_root_preimage_v1(kh);
            commit_preimage:=dayu_platform.knowledge_settlement_genesis_commit_preimage_v1(kh);
        ELSE
            SELECT x.* INTO STRICT member_event FROM dayu_platform.shadow_settlement_obligation_events x
            WHERE (x.tenant_id,x.obligation_id,x.event_ordinal,x.event_sha256,x.knowledge_commit_ordinal,
                   x.knowledge_manifest_root_sha256,x.knowledge_commit_sha256)
                = (k.tenant_id,k.obligation_id,k.obligation_event_ordinal,k.obligation_event_sha256,
                   k.knowledge_commit_ordinal,k.knowledge_manifest_root_sha256,k.knowledge_commit_sha256);
            IF ROW(k.prior_knowledge_commit_ordinal,k.prior_knowledge_manifest_root_sha256,k.prior_knowledge_commit_sha256)
                   IS DISTINCT FROM ROW(prior.knowledge_commit_ordinal,prior.knowledge_manifest_root_sha256,prior.knowledge_commit_sha256)
               OR member_event.created_at IS DISTINCT FROM k.created_at
               OR member_event.event_sha256::text IS DISTINCT FROM pg_catalog.encode(pg_catalog.sha256(
                   dayu_platform.knowledge_settlement_content_preimage_v1(member_event)),'hex')
               OR (expected_ordinal=created.knowledge_commit_ordinal AND member_event IS DISTINCT FROM created)
               OR (expected_ordinal=confirmed.knowledge_commit_ordinal AND member_event IS DISTINCT FROM confirmed)
            THEN RETURN false; END IF;
            manifest_preimage:=dayu_platform.knowledge_settlement_manifest_preimage_v1(kh,prior,member_event);
            commit_preimage:=dayu_platform.knowledge_settlement_commit_preimage_v1(kh,prior,member_event);
        END IF;
        IF ROW(k.knowledge_manifest_root_sha256::text,k.knowledge_commit_sha256::text)
            IS DISTINCT FROM ROW(pg_catalog.encode(pg_catalog.sha256(manifest_preimage),'hex'),
                                 pg_catalog.encode(pg_catalog.sha256(commit_preimage),'hex'))
        THEN RETURN false; END IF;
        prior:=k;
        expected_ordinal:=expected_ordinal+1;
    END LOOP;
    RETURN (expected_ordinal>0 AND ROW(kh.head_knowledge_commit_ordinal,kh.head_knowledge_manifest_root_sha256,
            kh.head_knowledge_commit_sha256) IS NOT DISTINCT FROM ROW(prior.knowledge_commit_ordinal,
            prior.knowledge_manifest_root_sha256,prior.knowledge_commit_sha256));
EXCEPTION WHEN no_data_found OR too_many_rows OR check_violation OR numeric_value_out_of_range THEN
    RETURN false;
END;
$body$;

ALTER FUNCTION dayu_platform.is_settlement_claim_confirmed_v1(uuid,uuid,timestamptz)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform.is_settlement_claim_confirmed_v1(uuid,uuid,timestamptz)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.is_settlement_claim_confirmed_v1(uuid,uuid,timestamptz)
TO dayu_platform_app;
