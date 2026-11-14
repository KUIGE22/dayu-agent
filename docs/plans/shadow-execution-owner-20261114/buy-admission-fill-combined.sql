-- Isolated candidate. The owner caller authenticates the original raw-token
-- claim before entering. Configuration routing and the FILL deployment pin
-- are separate from this two-stage transaction.
CREATE FUNCTION dayu_shadow_execution._execute_locked_buy_admission_fill_v1(
    p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint
) RETURNS dayu_shadow_execution.shadow_commit_result_v1
LANGUAGE plpgsql VOLATILE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp
SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    request_row dayu_shadow_execution.shadow_execution_requests%ROWTYPE;
    checkpoint dayu_platform.unit_arm_continuation_checkpoints%ROWTYPE;
    population record;
    slot record;
    admission_result dayu_shadow_execution.shadow_commit_result_v1;
    fill_result dayu_shadow_execution.shadow_commit_result_v1;
    combined dayu_shadow_execution.shadow_commit_result_v1;
    has_admission boolean;
    has_fill boolean;
    invalid constant text:='SHADOW_BUY_ADMISSION_FILL_COMBINED_INVALID';
BEGIN
    request_row:=dayu_shadow_execution._recheck_locked_execution_claim_v1(
        p_tenant,p_request,p_job,p_attempt,p_fence);
    SELECT EXISTS (SELECT 1 FROM dayu_shadow_execution.buy_admission_replay_v1 a
                       WHERE (a.tenant_id,a.request_id)=(p_tenant,p_request)),
           EXISTS (SELECT 1 FROM dayu_shadow_execution.buy_fill_replay_v1 f
                       WHERE (f.tenant_id,f.request_id)=(p_tenant,p_request))
    INTO has_admission,has_fill;

    -- A combined request has one committed boundary. A preexisting ADMISSION
    -- alone has already selected the other execution path and is not promoted.
    IF has_admission IS DISTINCT FROM has_fill THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF NOT has_fill THEN
        SELECT * INTO STRICT population FROM dayu_shadow_execution._read_single_buy_population_v1(p_tenant,p_request);
        SELECT s.decision_slot_id,s.execution_window_id INTO STRICT slot
        FROM dayu_platform.quant_decision_slots s
        WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
               s.decision_batch_id,s.decision_batch_version,s.decision_batch_sha256,
               s.unit_id,s.unit_version,s.unit_sha256,s.candidate_id,s.security_id,s.arm_id,s.arm_code)
            = ((population.line).tenant_id,(population.line).experiment_id,(population.line).experiment_version,
               (population.line).experiment_config_sha256,(population.line).decision_batch_id,
               (population.line).decision_batch_version,(population.line).decision_batch_sha256,
               (population.line).unit_id,(population.line).unit_version,(population.line).unit_sha256,
               (population.line).candidate_id,(population.line).security_id,(population.line).arm_id,(population.line).arm_code);
        PERFORM pg_catalog.pg_advisory_xact_lock(pg_catalog.hashtextextended(
            'DAYU_BUY_ADMISSION_SLOT_V1:'||p_tenant::text||':'||slot.decision_slot_id::text||':'||slot.execution_window_id::text,0));
        checkpoint:=dayu_shadow_execution._materialize_buy_owner_checkpoint_v1(
            p_tenant,p_request,p_job,p_attempt,p_fence);
        IF checkpoint.state='TREATMENT_TERMINAL' THEN
            checkpoint:=dayu_shadow_execution._advance_buy_checkpoint_proposal_ready_v1(
                checkpoint,population.line,population.risk);
        END IF;
        IF checkpoint.state IS DISTINCT FROM 'PROPOSAL_INCLUDED'
           OR checkpoint.execution_window_id IS DISTINCT FROM slot.execution_window_id THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        -- Q79 precedes Q15 and all economic resources for both stages.
        PERFORM dayu_shadow_execution._lock_o15_buy_t1_knowledge_v1(
            p_tenant,checkpoint.experiment_id,checkpoint.experiment_version,checkpoint.experiment_config_sha256);
    END IF;

    admission_result:=dayu_shadow_execution._produce_proposal_effects_v1(
        p_tenant,p_request,p_job,p_attempt,p_fence);
    fill_result:=dayu_shadow_execution._execute_locked_buy_fill_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    IF admission_result.replayed IS DISTINCT FROM has_fill OR fill_result.replayed IS DISTINCT FROM has_fill
       OR pg_catalog.cardinality(admission_result.effects) IS DISTINCT FROM 1
       OR pg_catalog.cardinality(fill_result.effects) IS DISTINCT FROM 1
       OR pg_catalog.cardinality(admission_result.transactions) IS DISTINCT FROM 1
       OR pg_catalog.cardinality(fill_result.transactions) IS DISTINCT FROM 3
       OR ((admission_result.effects)[1]).economic_commit_ordinal IS DISTINCT FROM 2
       OR ((fill_result.effects)[1]).economic_commit_ordinal IS DISTINCT FROM 3
       OR ((admission_result.transactions)[1]).economic_transaction_ordinal IS DISTINCT FROM 0
       OR ARRAY(SELECT t.economic_transaction_ordinal FROM pg_catalog.unnest(fill_result.transactions) WITH ORDINALITY t
                ORDER BY t.ordinality) IS DISTINCT FROM ARRAY[0,1,2] THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    combined:=admission_result;
    combined.effects:=admission_result.effects||fill_result.effects;
    combined.transactions:=admission_result.transactions||fill_result.transactions;
    combined.result_bytes:=dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_object(
        'schema_name','shadow_execution_result.v1','schema_version',1,'tenant_id',combined.tenant_id,
        'request_id',combined.request_id,'job_run_id',combined.job_run_id,'proposal_id',combined.proposal_id,
        'proposal_version',combined.proposal_version,'proposal_sha256',combined.proposal_sha256,
        'effects',pg_catalog.array_to_json(combined.effects),'transactions',pg_catalog.array_to_json(combined.transactions)),1);
    combined.result_sha256:=pg_catalog.encode(pg_catalog.sha256(combined.result_bytes),'hex');
    combined.replayed:=has_fill;
    PERFORM dayu_shadow_execution._validate_commit_v1(request_row,combined);
    PERFORM dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    RETURN combined;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._execute_locked_buy_admission_fill_v1(uuid,uuid,uuid,uuid,bigint)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._execute_locked_buy_admission_fill_v1(uuid,uuid,uuid,uuid,bigint)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
