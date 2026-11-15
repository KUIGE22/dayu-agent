-- 隔离候选。只有完成原六参 raw token 鉴权并核验新组合发行配置的分发器可进入。
-- 准入与 T0 成交共享一个根事务，旧仅准入请求继续由旧发行处理。
CREATE FUNCTION dayu_shadow_execution._execute_locked_sell_admission_fill_t0_v1(
    p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint
) RETURNS dayu_shadow_execution.shadow_commit_result_v1
LANGUAGE plpgsql VOLATILE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $combined$
DECLARE
    request_row dayu_shadow_execution.shadow_execution_requests;
    retained_fill dayu_shadow_execution.sell_fill_t0_replay_v1;
    admission_result dayu_shadow_execution.shadow_commit_result_v1;
    fill_result dayu_shadow_execution.shadow_commit_result_v1;
    combined_result dayu_shadow_execution.shadow_commit_result_v1;
    admission_ref dayu_shadow_execution.economic_effect_ref_v1;
    fill_ref dayu_shadow_execution.economic_effect_ref_v1;
    admission_effect dayu_platform.execution_effect_bundles;
    fill_effect dayu_platform.execution_effect_bundles;
    fill_anchor dayu_platform.shadow_projection_receipts;
    fill_source json;
    has_admission boolean;
    has_fill boolean;
    invalid constant text:='SHADOW_SELL_ADMISSION_FILL_T0_COMBINED_INVALID';
BEGIN
    IF CURRENT_USER<>'dayu_platform_function_owner' OR pg_catalog.pg_my_temp_schema()<>0
       OR pg_catalog.current_setting('session_replication_role') IS DISTINCT FROM 'origin' THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    request_row:=dayu_shadow_execution._recheck_locked_execution_claim_v1(
        p_tenant,p_request,p_job,p_attempt,p_fence);

    -- 原领取已锁定 Job、attempt 和 lease。同一请求的两项回执以这组锁串行化。
    SELECT EXISTS (
        SELECT 1 FROM dayu_shadow_execution.sell_admission_job_receipts_v1 a
        WHERE (a.tenant_id,a.request_id)=(p_tenant,p_request)
    ), EXISTS (
        SELECT 1 FROM dayu_shadow_execution.sell_fill_t0_replay_v1 f
        WHERE (f.tenant_id,f.request_id)=(p_tenant,p_request)
    ) INTO has_admission,has_fill;
    IF has_admission IS DISTINCT FROM has_fill THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid,
            DETAIL='ADMISSION and FILL receipts must both exist or both be absent';
    END IF;

    admission_result:=dayu_shadow_execution._execute_locked_sell_admission_v1(
        p_tenant,p_request,p_job,p_attempt,p_fence);
    fill_result:=dayu_shadow_execution._execute_locked_sell_fill_t0_v1(
        p_tenant,p_request,p_job,p_attempt,p_fence);
    IF admission_result.replayed IS DISTINCT FROM has_admission OR fill_result.replayed IS DISTINCT FROM has_fill
       OR pg_catalog.cardinality(admission_result.effects) IS DISTINCT FROM 1
       OR pg_catalog.cardinality(fill_result.effects) IS DISTINCT FROM 1 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    admission_ref:=admission_result.effects[1];
    fill_ref:=fill_result.effects[1];

    SELECT a.* INTO STRICT admission_effect FROM dayu_platform.execution_effect_bundles a
    WHERE (a.tenant_id,a.execution_effect_bundle_id,a.effect_bundle_version,a.effect_bundle_sha256,
           a.effect_key_sha256,a.economic_commit_ordinal,a.economic_manifest_root_sha256,a.economic_commit_sha256,
           a.proposal_id,a.proposal_version,a.proposal_sha256,a.effect_kind)
        =(p_tenant,admission_ref.effect_id,admission_ref.effect_version,admission_ref.effect_sha256,
          admission_ref.economic_operation_key_sha256,admission_ref.economic_commit_ordinal,
          admission_ref.economic_manifest_root_sha256,admission_ref.economic_commit_sha256,
          request_row.proposal_id,request_row.proposal_version,request_row.proposal_sha256,'ADMISSION');
    SELECT f.* INTO STRICT fill_effect FROM dayu_platform.execution_effect_bundles f
    WHERE (f.tenant_id,f.execution_effect_bundle_id,f.effect_bundle_version,f.effect_bundle_sha256,
           f.effect_key_sha256,f.economic_commit_ordinal,f.economic_manifest_root_sha256,f.economic_commit_sha256,
           f.proposal_id,f.proposal_version,f.proposal_sha256,f.effect_kind)
        =(p_tenant,fill_ref.effect_id,fill_ref.effect_version,fill_ref.effect_sha256,
          fill_ref.economic_operation_key_sha256,fill_ref.economic_commit_ordinal,fill_ref.economic_manifest_root_sha256,
          fill_ref.economic_commit_sha256,request_row.proposal_id,request_row.proposal_version,request_row.proposal_sha256,'FILL')
      AND (f.tenant_id,f.experiment_id,f.experiment_version,f.experiment_config_sha256,
           f.decision_batch_id,f.decision_batch_version,f.decision_batch_sha256,f.unit_id,f.unit_version,f.unit_sha256,
           f.candidate_id,f.security_id,f.arm_id,f.arm_code,f.portfolio_id,f.portfolio_version,f.portfolio_sha256,
           f.execution_window_id,f.risk_verdict_id,f.verdict_sha256)
        =(admission_effect.tenant_id,admission_effect.experiment_id,admission_effect.experiment_version,
          admission_effect.experiment_config_sha256,admission_effect.decision_batch_id,admission_effect.decision_batch_version,
          admission_effect.decision_batch_sha256,admission_effect.unit_id,admission_effect.unit_version,admission_effect.unit_sha256,
          admission_effect.candidate_id,admission_effect.security_id,admission_effect.arm_id,admission_effect.arm_code,
          admission_effect.portfolio_id,admission_effect.portfolio_version,admission_effect.portfolio_sha256,
          admission_effect.execution_window_id,admission_effect.risk_verdict_id,admission_effect.verdict_sha256);
    IF pg_catalog.cardinality(admission_result.transactions) IS DISTINCT FROM admission_effect.expected_ledger_transaction_count
       OR pg_catalog.cardinality(fill_result.transactions) IS DISTINCT FROM fill_effect.expected_ledger_transaction_count
       OR fill_effect.expected_settlement_obligation_count IS DISTINCT FROM 0 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- 两段原入口各自核验请求绑定的配置。此处核对同一持久键，无需第三次读取完整配置工件。
    SELECT f.* INTO STRICT retained_fill FROM dayu_shadow_execution.sell_fill_t0_replay_v1 f
    JOIN dayu_shadow_execution.sell_admission_job_receipts_v1 a
        USING (tenant_id,request_id,request_record_sha256,config_hash)
    WHERE (a.tenant_id,a.request_id,a.request_record_sha256,a.operation_key_sha256,a.result_sha256)
        =(p_tenant,p_request,request_row.request_record_sha256,admission_effect.effect_key_sha256,
          admission_result.result_sha256);
    fill_anchor:=dayu_shadow_execution._read_sell_fill_t0_anchor_v1(fill_effect);
    IF fill_anchor IS DISTINCT FROM retained_fill.economic_anchor
       OR (fill_anchor.prior_commit_ordinal,fill_anchor.prior_manifest_root_sha256,fill_anchor.prior_commit_sha256)
            IS DISTINCT FROM (admission_effect.economic_commit_ordinal,admission_effect.economic_manifest_root_sha256,
                admission_effect.economic_commit_sha256) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid,
            DETAIL='FILL authority must directly succeed the retained ADMISSION';
    END IF;

    -- 检查首写时封存的来源前像。重放验证该原始字节，继续使用原成交时钟和来源摘要。
    fill_source:=dayu_platform.parse_pg_retained_canonical_document_v1(retained_fill.operation_bytes);
    IF pg_catalog.json_typeof(fill_source) IS DISTINCT FROM 'array' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid,
            DETAIL='Expected a retained source-driven FILL operation';
    END IF;
    IF (pg_catalog.json_array_length(fill_source)=21 AND fill_source->>0='DAYU_STAGED_SELL_FILL_SOURCE_V1'
        AND (fill_source->>1,fill_source->>2,fill_source->>3,fill_source->>4)
            =(request_row.request_record_sha256::text,admission_result.result_sha256::text,
              fill_effect.effect_key_sha256::text,admission_effect.effect_bundle_sha256::text)
        AND (fill_source->>7,fill_source->>8,fill_source->>9)
            =(admission_effect.economic_commit_ordinal::text,admission_effect.economic_manifest_root_sha256::text,
              admission_effect.economic_commit_sha256::text)
        AND (fill_source->>14) COLLATE pg_catalog."C"~'^[0-9a-f]{64}$') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid,
            DETAIL='Retained FILL source does not bind this request and ADMISSION';
    END IF;

    -- 原 v6 结果按经济提交序、交易序合并。重放标志仍是结果字节之外的协议字段。
    combined_result:=admission_result;
    combined_result.effects:=admission_result.effects||fill_result.effects;
    combined_result.transactions:=admission_result.transactions||fill_result.transactions;
    combined_result.result_bytes:=dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_object(
        'schema_name','shadow_execution_result.v1','schema_version',1,'tenant_id',combined_result.tenant_id,
        'request_id',combined_result.request_id,'job_run_id',combined_result.job_run_id,'proposal_id',combined_result.proposal_id,
        'proposal_version',combined_result.proposal_version,'proposal_sha256',combined_result.proposal_sha256,
        'effects',pg_catalog.array_to_json(combined_result.effects),
        'transactions',pg_catalog.array_to_json(combined_result.transactions)),1);
    combined_result.result_sha256:=pg_catalog.encode(pg_catalog.sha256(combined_result.result_bytes),'hex');
    combined_result.replayed:=has_fill;
    PERFORM dayu_shadow_execution._validate_commit_v1(request_row,combined_result);
    PERFORM dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    RETURN combined_result;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$combined$;

ALTER FUNCTION dayu_shadow_execution._execute_locked_sell_admission_fill_t0_v1(uuid,uuid,uuid,uuid,bigint)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._execute_locked_sell_admission_fill_t0_v1(uuid,uuid,uuid,uuid,bigint)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
