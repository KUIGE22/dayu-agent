-- 初代已确认且尚未领取的原生 BUY 结算。观察使用行锁，业务行和 Job 行均无写入。
-- 队列终结字段只核对已留存 Job 与事件的一致性。到期因果由锁后的数据库时钟和 Q21 确定。
GRANT SELECT (tenant_id,job_run_id,attempt_id,sequence_number,event_type,occurred_at,created_at)
ON dayu_platform.job_events TO dayu_platform_function_owner;
CREATE POLICY staged_o15_deadline_event_read_v1 ON dayu_platform.job_events
FOR SELECT TO dayu_platform_function_owner
USING (
    tenant_id::text=current_setting('app.tenant_id',true)
    AND event_type='job_deadline_exceeded' AND attempt_id IS NULL
    AND EXISTS (
        SELECT 1 FROM dayu_platform.job_runs j JOIN dayu_platform.job_definitions d
          ON (d.tenant_id,d.id)=(j.tenant_id,j.definition_id)
        WHERE (j.tenant_id,j.id)=(job_events.tenant_id,job_events.job_run_id)
          AND d.job_type='SHADOW_T1_SETTLEMENT'
          AND d.payload_schema_name='investment.shadow-settlement-continuation'
          AND d.payload_schema_version=1
    )
);

CREATE FUNCTION dayu_platform.observe_settlement_deadline_v1(
    p_tenant uuid,p_obligation uuid,p_job uuid,p_request_identity text
) RETURNS TABLE (
    obligation_id uuid,job_run_id uuid,request_receipt_sha256 character(64),
    confirmation_event_sha256 character(64),original_available_at timestamptz,deadline_at timestamptz,
    observed_at timestamptz,deadline_reached boolean,queue_deadline_recorded boolean
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    ob dayu_platform.shadow_settlement_obligations%ROWTYPE;
    cp dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    r dayu_platform.settlement_job_request_receipts%ROWTYPE;
    confirmed dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    job record;
    expiry_event record;
    invalid constant text:='SETTLEMENT_DEADLINE_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF p_obligation IS NULL OR p_job IS NULL
       OR (p_request_identity COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF current_setting('transaction_isolation') <> 'read committed' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='SETTLEMENT_DEADLINE_REQUIRES_READ_COMMITTED';
    END IF;
    -- 封住实际参与 SELECT 的共装策略。仅确认、未装分派时，旧策略会隐藏结算 attempt。
    -- 空查询先持有 AccessShareLock，使下方目录检查和 attempt 查询处于同一策略版本。
    PERFORM a.id FROM dayu_platform.job_attempts a WHERE false;
    IF NOT row_security_active('dayu_platform.job_attempts'::regclass) OR (
        SELECT array_agg(
            p.polname::text||'/'||p.polcmd::text||'/'||p.polpermissive::text||'/'||
            encode(sha256(convert_to(pg_get_expr(p.polqual,p.polrelid),'UTF8')),'hex')
            ORDER BY p.polname::text COLLATE pg_catalog."C")
        FROM pg_policy p
        WHERE p.polrelid='dayu_platform.job_attempts'::regclass AND p.polcmd IN ('*','r')
          AND EXISTS (
              SELECT 1 FROM unnest(p.polroles) AS member(role_id)
              WHERE CASE WHEN member.role_id=0 THEN true ELSE pg_has_role(current_user,member.role_id,'USAGE') END
          )
    ) IS DISTINCT FROM ARRAY[
        'shadow_execution_owner_read/r/true/f6b35950e8547a1c6952454403b5abd7f40ddae9749aff4ae4256d8a4e62021a',
        'staged_o15_attempt_scope_v1/*/false/64ab4bfbaddc27c90cbdfc6c5462b0905babc874293f862833af67b2c15b4c23',
        'tenant_isolation/*/true/ad3f75fe194b9a4f17730b982c783711849e6b1b22dfcc53ca557af4159d3036'
    ]::text[] THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SETTLEMENT_DEADLINE_VISIBILITY_UNAVAILABLE';
    END IF;
    ob:=dayu_platform._stage_o15_lock_confirmation_v1(p_tenant,p_obligation);
    IF (ob.enqueue_state='CONFIRMED' AND ob.continuation_generation=0 AND ob.row_version=1
        AND ob.economic_state='PENDING_T1' AND ob.continuation_job_run_id=p_job
        AND ob.continuation_request_identity_sha256=p_request_identity::character(64)
        AND isfinite(ob.original_available_at) AND isfinite(ob.deadline_at)
        AND ob.original_available_at<ob.deadline_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT c.* INTO STRICT cp FROM dayu_platform.unit_arm_continuation_checkpoints c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
           c.decision_batch_id,c.decision_batch_version,c.decision_batch_sha256,
           c.arm_id,c.arm_code,c.portfolio_id,c.portfolio_version,c.portfolio_sha256,
           c.unit_id,c.unit_version,c.unit_sha256,c.candidate_id,c.security_id,c.execution_window_id)
        =(ob.tenant_id,ob.experiment_id,ob.experiment_version,ob.experiment_config_sha256,
          ob.decision_batch_id,ob.decision_batch_version,ob.decision_batch_sha256,
          ob.arm_id,ob.arm_code,ob.portfolio_id,ob.portfolio_version,ob.portfolio_sha256,
          ob.unit_id,ob.unit_version,ob.unit_sha256,ob.candidate_id,ob.security_id,ob.execution_window_id);
    IF ((cp.state='FILLED_SETTLEMENT_PENDING' AND cp.closed_at IS NULL
         OR cp.state='SETTLEMENT_DELEGATED' AND isfinite(cp.closed_at) AND cp.closed_at<ob.deadline_at)
        AND cp.failure_code IS NULL
        AND cp.checkpoint_sha256=dayu_platform._normal_settlement_q048_hash_v1_internal(cp)
        AND cp.last_effect_kind='FILL'
        AND (cp.last_effect_kind,cp.last_effect_ordinal,cp.last_effect_bundle_id,
             cp.last_effect_bundle_version,cp.last_effect_bundle_sha256)
            =(ob.created_effect_kind,ob.created_effect_ordinal,ob.created_effect_bundle_id,
              ob.created_effect_bundle_version,ob.created_effect_bundle_sha256)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- 原应用结算会先持有 Job。复制委托入口的 NOWAIT 规则，避免反向等待。
    SELECT j.state,j.current_attempt_number,j.cancel_requested_at,j.cancel_reason,j.completed_at,
           j.safe_failure_code,j.available_at,j.next_event_sequence,j.updated_at INTO STRICT job
    FROM dayu_platform.job_runs j WHERE (j.tenant_id,j.id)=(p_tenant,p_job) FOR SHARE NOWAIT;
    PERFORM 1 FROM dayu_platform.job_definitions d
    WHERE (d.tenant_id,d.id)=(p_tenant,ob.continuation_job_definition_id) FOR SHARE NOWAIT;
    IF NOT FOUND OR (job.current_attempt_number=0 AND job.cancel_requested_at IS NULL
       AND job.cancel_reason IS NULL AND job.available_at=ob.original_available_at) IS NOT TRUE
       OR EXISTS (SELECT 1 FROM dayu_platform.job_attempts a
                  WHERE (a.tenant_id,a.job_run_id)=(p_tenant,p_job)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT q.* INTO STRICT r FROM dayu_platform.settlement_job_request_receipts q
    WHERE (q.tenant_id,q.job_run_id,q.request_identity_sha256)
        =(p_tenant,p_job,ob.continuation_request_identity_sha256);
    PERFORM dayu_platform._stage_o15_gen0_readback_v1(ob,r);
    IF (isfinite(r.created_at) AND r.created_at<ob.deadline_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- 防止仅有 Q75 行而不在当前已验证的 Q78 知识前缀内。
    SELECT e.* INTO STRICT confirmed
    FROM dayu_platform.shadow_settlement_obligation_events e
    WHERE (e.tenant_id,e.obligation_id,e.event_ordinal,e.event_kind)
        =(p_tenant,p_obligation,1,'ENQUEUE_CONFIRMED');
    IF cp.state='SETTLEMENT_DELEGATED' THEN
        IF to_regprocedure('dayu_platform._assert_staged_o28_deadline_predecessor_v1(dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_settlement_obligation_events)') IS NULL THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='SETTLEMENT_DEADLINE_DELEGATION_UNAVAILABLE';
        END IF;
        PERFORM dayu_platform._assert_staged_o28_deadline_predecessor_v1(cp,confirmed);
    END IF;
    IF (SELECT count(*)
        FROM dayu_platform.shadow_settlement_obligation_events e
        JOIN dayu_platform.settlement_knowledge_commits k
          ON (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,
              k.knowledge_commit_ordinal,k.knowledge_manifest_root_sha256,k.knowledge_commit_sha256,
              k.obligation_id,k.obligation_event_ordinal,k.obligation_event_sha256)
            =(e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,
              e.knowledge_commit_ordinal,e.knowledge_manifest_root_sha256,e.knowledge_commit_sha256,
              e.obligation_id,e.event_ordinal,e.event_sha256)
        JOIN dayu_platform.settlement_knowledge_heads h
          ON (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256)
            =(k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256)
        WHERE (e.tenant_id,e.obligation_id)=(p_tenant,p_obligation)
          AND k.knowledge_commit_ordinal<=h.head_knowledge_commit_ordinal)<>2
       OR EXISTS (
           SELECT 1 FROM dayu_platform.execution_effect_bundles x
           WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
                  x.decision_batch_id,x.decision_batch_version,x.decision_batch_sha256,x.arm_id,x.arm_code,
                  x.portfolio_id,x.portfolio_version,x.portfolio_sha256,x.unit_id,x.unit_version,x.unit_sha256,
                  x.candidate_id,x.security_id,x.execution_window_id)
               =(ob.tenant_id,ob.experiment_id,ob.experiment_version,ob.experiment_config_sha256,
                 ob.decision_batch_id,ob.decision_batch_version,ob.decision_batch_sha256,ob.arm_id,ob.arm_code,
                 ob.portfolio_id,ob.portfolio_version,ob.portfolio_sha256,ob.unit_id,ob.unit_version,ob.unit_sha256,
                 ob.candidate_id,ob.security_id,ob.execution_window_id)
             AND x.effect_kind IN ('SETTLEMENT','REVERSAL')
       ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    queue_deadline_recorded:=job.state='failed';
    IF queue_deadline_recorded THEN
        SELECT e.sequence_number,e.occurred_at,e.created_at INTO STRICT expiry_event
        FROM dayu_platform.job_events e
        WHERE (e.tenant_id,e.job_run_id,e.event_type)=(p_tenant,p_job,'job_deadline_exceeded')
          AND e.attempt_id IS NULL;
        IF (job.safe_failure_code='deadline_exceeded' AND isfinite(job.completed_at)
            AND job.completed_at>=ob.deadline_at AND expiry_event.sequence_number=job.next_event_sequence-1
            AND isfinite(expiry_event.occurred_at) AND expiry_event.occurred_at=expiry_event.created_at
            AND expiry_event.occurred_at=job.updated_at AND expiry_event.occurred_at<=job.completed_at) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    ELSIF (job.state='ready' AND job.completed_at IS NULL AND job.safe_failure_code IS NULL) IS NOT TRUE
       OR EXISTS (SELECT 1 FROM dayu_platform.job_events e
                  WHERE (e.tenant_id,e.job_run_id,e.event_type)=(p_tenant,p_job,'job_deadline_exceeded')
                    AND e.attempt_id IS NULL) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    observed_at:=clock_timestamp();
    deadline_reached:=observed_at>=ob.deadline_at;
    IF (isfinite(observed_at) AND observed_at>=r.created_at
        AND (NOT queue_deadline_recorded OR observed_at>=job.completed_at)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    obligation_id:=ob.obligation_id;
    job_run_id:=r.job_run_id;
    request_receipt_sha256:=r.request_receipt_sha256;
    confirmation_event_sha256:=confirmed.event_sha256;
    original_available_at:=ob.original_available_at;
    deadline_at:=ob.deadline_at;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR check_violation THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN serialization_failure OR lock_not_available OR deadlock_detected THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='SETTLEMENT_DEADLINE_RETRY';
END;
$body$;

ALTER FUNCTION dayu_platform.observe_settlement_deadline_v1(uuid,uuid,uuid,text) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform.observe_settlement_deadline_v1(uuid,uuid,uuid,text)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION dayu_platform.observe_settlement_deadline_v1(uuid,uuid,uuid,text) TO dayu_platform_system_executor;
