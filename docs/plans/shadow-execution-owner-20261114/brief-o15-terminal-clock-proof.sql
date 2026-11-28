-- 原 O15 终结时间的只读证据。整段 P09 人口与观察时钟仍由 O42 核验。
CREATE FUNCTION dayu_platform._read_o15_settled_producer_clock_v1(
    p_event dayu_platform.shadow_settlement_obligation_events,
    p_commit dayu_platform.settlement_knowledge_commits
) RETURNS TABLE(recorded_at pg_catalog.timestamptz,business_effective_at pg_catalog.timestamptz,
    p09_terminal_clock_equal pg_catalog.bool)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    e dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    previous dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    c dayu_platform.settlement_knowledge_commits%ROWTYPE;
    ancestor dayu_platform.settlement_knowledge_commits%ROWTYPE;
    scope dayu_platform.settlement_knowledge_heads;
    ob dayu_platform.shadow_settlement_obligations%ROWTYPE;
    settled_projection dayu_platform.shadow_settlement_obligations;
    fx dayu_platform.execution_effect_bundles%ROWTYPE;
    anchor dayu_platform.shadow_projection_receipts%ROWTYPE;
    tx dayu_platform.shadow_ledger_transactions%ROWTYPE;
    postings dayu_platform.shadow_ledger_postings[];
    key_one char(64);
    key_two char(64);
    invalid constant text:='O15_SETTLED_PRODUCER_CLOCK_INVALID';
BEGIN
    IF p_event.tenant_id IS NULL OR p_event.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
        OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation') NOT IN ('repeatable read','serializable') THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='O15_CLOCK_PROOF_REQUIRES_STABLE_SNAPSHOT';
    END IF;
    IF p_event.event_kind IS DISTINCT FROM 'SETTLED' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- 独立固定原写入器身份。目录核对证明当前安装版本，历史事件还需闭合原经济父链。
    IF EXISTS (
        SELECT 1 FROM (VALUES
            ('dayu_platform._normal_settlement_economic_v1_internal(uuid,uuid)',
             '75588cb499ba59e468e39df690d1fb583e0b27e219a7aa36bbdb8531cf550d71'),
            ('dayu_platform._normal_settlement_append_event_v2_internal(dayu_platform.shadow_settlement_obligations,dayu_platform.shadow_settlement_obligations,dayu_platform.shadow_settlement_obligation_events,dayu_platform.settlement_knowledge_heads,dayu_platform.execution_effect_bundles,text,timestamptz)',
             'af7a62c5b9ce00963055ad426e48be3ab696acd762c412fee5ce400f22bda0ac'),
            ('dayu_platform._normal_settlement_effect_v1_internal(dayu_platform.shadow_settlement_obligations,dayu_platform.shadow_settlement_obligation_events,dayu_platform.shadow_position_lots,dayu_platform.unit_arm_continuation_checkpoints,dayu_platform.shadow_portfolios,timestamptz,integer,dayu_platform.execution_effect_bundles,dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_postings[],dayu_platform.shadow_projection_receipts,dayu_platform.shadow_position_lots,dayu_platform.unit_arm_continuation_checkpoints,bytea)',
             'db81d87578cc1ec089c072cb11525badd6f134c8a942ec9f31eff94a233db1a3')
        ) AS pinned(signature,source_digest)
        LEFT JOIN pg_catalog.pg_proc p ON p.oid=pg_catalog.to_regprocedure(pinned.signature)
        WHERE p.oid IS NULL OR p.proowner<>'dayu_platform_function_owner'::pg_catalog.regrole
            OR NOT p.prosecdef OR NOT p.proretset OR p.provolatile<>'v' OR p.proparallel<>'u'
            OR p.proconfig IS DISTINCT FROM ARRAY['search_path=pg_catalog, dayu_platform','row_security=on','TimeZone=UTC']
            OR EXISTS (SELECT 1 FROM pg_catalog.aclexplode(
                    COALESCE(p.proacl,pg_catalog.acldefault('f',p.proowner))) a WHERE a.grantee<>p.proowner)
            OR pg_catalog.encode(pg_catalog.sha256(pg_catalog.convert_to(p.prosrc,'UTF8')),'hex')<>pinned.source_digest
    ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='O15_SETTLED_PRODUCER_SOURCE_UNAVAILABLE';
    END IF;

    SELECT x.* INTO STRICT e FROM dayu_platform.shadow_settlement_obligation_events x
    WHERE (x.tenant_id,x.obligation_id,x.event_ordinal)=(p_event.tenant_id,p_event.obligation_id,p_event.event_ordinal);
    SELECT x.* INTO STRICT c FROM dayu_platform.settlement_knowledge_commits x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.knowledge_commit_ordinal)
        =(e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,e.knowledge_commit_ordinal);
    SELECT x.* INTO STRICT ancestor FROM dayu_platform.settlement_knowledge_commits x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.knowledge_commit_ordinal)
        =(e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,c.prior_knowledge_commit_ordinal);
    SELECT x.* INTO STRICT previous FROM dayu_platform.shadow_settlement_obligation_events x
    WHERE (x.tenant_id,x.obligation_id,x.event_ordinal)=(e.tenant_id,e.obligation_id,e.event_ordinal-1);
    SELECT x.* INTO STRICT ob FROM dayu_platform.shadow_settlement_obligations x
    WHERE (x.tenant_id,x.obligation_id)=(e.tenant_id,e.obligation_id);

    scope.tenant_id:=e.tenant_id;
    scope.experiment_id:=e.experiment_id;
    scope.experiment_version:=e.experiment_version;
    scope.experiment_config_sha256:=e.experiment_config_sha256;
    IF e IS DISTINCT FROM p_event OR c IS DISTINCT FROM p_commit
       OR ROW(e.event_kind,e.new_economic_state,e.prior_economic_state,e.prior_enqueue_state,e.new_enqueue_state)
          IS DISTINCT FROM ROW('SETTLED','SETTLED','DUE','CONFIRMED','CONFIRMED')
       OR ROW(c.obligation_id,c.obligation_event_ordinal,c.obligation_event_sha256,c.created_at,
              c.knowledge_manifest_root_sha256,c.knowledge_commit_sha256)
          IS DISTINCT FROM ROW(e.obligation_id,e.event_ordinal,e.event_sha256,e.created_at,
                              e.knowledge_manifest_root_sha256,e.knowledge_commit_sha256)
       OR ROW(c.prior_knowledge_commit_ordinal,c.prior_knowledge_manifest_root_sha256,c.prior_knowledge_commit_sha256)
          IS DISTINCT FROM ROW(c.knowledge_commit_ordinal-1,ancestor.knowledge_manifest_root_sha256,ancestor.knowledge_commit_sha256)
       OR ROW(e.prior_event_sha256,e.prior_event_ordinal,e.prior_row_version,e.prior_continuation_sha256,
              e.prior_economic_state,e.prior_enqueue_state,e.new_row_version::numeric)
          IS DISTINCT FROM ROW(previous.event_sha256,previous.event_ordinal,previous.new_row_version,previous.new_continuation_sha256,
              previous.new_economic_state,previous.new_enqueue_state,previous.new_row_version::numeric+1)
       OR (e.calendar_snapshot_sha256,e.original_available_at,e.deadline_at)
          IS DISTINCT FROM (ob.calendar_snapshot_sha256,ob.original_available_at,ob.deadline_at)
       OR (isfinite(previous.created_at) AND isfinite(ancestor.created_at) AND isfinite(e.created_at)
           AND e.created_at>=previous.created_at AND e.created_at>=ancestor.created_at
           AND e.created_at>=ob.original_available_at AND e.created_at<ob.deadline_at
           AND e.business_effective_at=ob.original_available_at) IS NOT TRUE
       OR e.event_sha256::text IS DISTINCT FROM encode(sha256(dayu_platform.knowledge_settlement_content_preimage_v1(e)),'hex')
       OR previous.event_sha256::text IS DISTINCT FROM encode(sha256(dayu_platform.knowledge_settlement_content_preimage_v1(previous)),'hex')
       OR c.knowledge_manifest_root_sha256::text IS DISTINCT FROM encode(sha256(
            dayu_platform.knowledge_settlement_manifest_preimage_v1(scope,ancestor,e)),'hex')
       OR c.knowledge_commit_sha256::text IS DISTINCT FROM encode(sha256(
            dayu_platform.knowledge_settlement_commit_preimage_v1(scope,ancestor,e)),'hex') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- 原操作键只读取 Q21 不可变身份。后续 Q21 状态和 Q79 的当前头均不参与此读回。
    key_one:=dayu_platform._normal_settlement_operation_key_v1_internal(ob,e.event_ordinal,e.prior_event_sha256,1,c.knowledge_commit_ordinal);
    key_two:=dayu_platform._normal_settlement_operation_key_v1_internal(ob,e.event_ordinal,e.prior_event_sha256,2,c.knowledge_commit_ordinal);
    SELECT x.* INTO STRICT fx FROM dayu_platform.execution_effect_bundles x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.arm_id,x.arm_code,
           x.portfolio_id,x.portfolio_version,x.portfolio_sha256,x.decision_batch_id,x.decision_batch_version,
           x.decision_batch_sha256,x.unit_id,x.unit_version,x.unit_sha256,x.candidate_id,x.security_id,x.execution_window_id)
        =(e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,e.arm_id,e.arm_code,
          e.portfolio_id,e.portfolio_version,e.portfolio_sha256,e.decision_batch_id,e.decision_batch_version,
          e.decision_batch_sha256,e.unit_id,e.unit_version,e.unit_sha256,e.candidate_id,e.security_id,e.execution_window_id)
      AND x.effect_kind='SETTLEMENT' AND x.effect_key_sha256 IN (key_one,key_two);
    IF fx.effect_key_sha256=key_two AND (
        (previous.event_kind,previous.created_at,previous.knowledge_commit_ordinal)
         IS DISTINCT FROM ('DUE',e.created_at,ancestor.knowledge_commit_ordinal)
        OR (ancestor.obligation_id,ancestor.obligation_event_ordinal,ancestor.obligation_event_sha256)
          IS DISTINCT FROM (previous.obligation_id,previous.event_ordinal,previous.event_sha256)
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- 重建已留存的 Q21 结算投影，使用原 Q21 编解码器而非现在的 mutable Q21 状态。
    settled_projection:=ob;
    settled_projection.economic_state:='DUE';
    settled_projection.enqueue_state:=e.new_enqueue_state;
    settled_projection.row_version:=e.prior_row_version;
    settled_projection.continuation_generation:=e.continuation_generation;
    settled_projection.continuation_request_identity_sha256:=e.continuation_request_identity_sha256;
    settled_projection.generation_chain_root_sha256:=e.generation_chain_root_sha256;
    settled_projection.continuation_job_run_id:=e.job_run_id;
    settled_projection.job_request_receipt_id:=e.job_request_receipt_id;
    settled_projection.job_request_receipt_version:=e.job_request_receipt_version;
    settled_projection.job_request_receipt_sha256:=e.job_request_receipt_sha256;
    settled_projection:=dayu_platform._normal_settlement_plan_q021_v1_internal(settled_projection,fx,e.created_at);
    IF (settled_projection.row_version,settled_projection.continuation_sha256)
        IS DISTINCT FROM (e.new_row_version,e.new_continuation_sha256) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT x.* INTO STRICT anchor FROM dayu_platform.shadow_projection_receipts x
    WHERE (x.tenant_id,x.portfolio_id,x.portfolio_version,x.authority_commit_ordinal,
           x.authority_manifest_root_sha256,x.authority_commit_sha256)
        =(fx.tenant_id,fx.portfolio_id,fx.portfolio_version,fx.economic_commit_ordinal,
          fx.economic_manifest_root_sha256,fx.economic_commit_sha256) AND x.subject_kind='ECONOMIC_COMMIT';
    SELECT x.* INTO STRICT tx FROM dayu_platform.shadow_ledger_transactions x
    WHERE (x.tenant_id,x.effect_effect_bundle_id,x.effect_effect_bundle_version,x.effect_effect_bundle_sha256)
        =(fx.tenant_id,fx.execution_effect_bundle_id,fx.effect_bundle_version,fx.effect_bundle_sha256);
    SELECT array_agg(x ORDER BY x.posting_ordinal) INTO postings FROM dayu_platform.shadow_ledger_postings x
    WHERE (x.tenant_id,x.ledger_transaction_id,x.transaction_version,x.transaction_fingerprint)
        =(tx.tenant_id,tx.ledger_transaction_id,tx.transaction_version,tx.transaction_fingerprint);
    IF (fx.created_at,anchor.created_at,tx.created_at) IS DISTINCT FROM (e.created_at,e.created_at,e.created_at)
       OR (anchor.economic_operation_kind,anchor.economic_operation_key_sha256) IS DISTINCT FROM ('SETTLEMENT',fx.effect_key_sha256)
       OR NOT dayu_platform._outcome_cut_q74_valid_v1(anchor)
       OR anchor.projection_receipt_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_SHADOW_PROJECTION_RECEIPT_V1',convert_to(dayu_platform._economic_q074_hash_json_v1_internal(anchor),'UTF8'))
       OR fx.effect_bundle_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_BUNDLE_SOURCE_V1',convert_to(dayu_platform._economic_q066_hash_json_v1_internal(fx),'UTF8'))
       OR fx.child_manifest_root_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_CHILD_MANIFEST_V2',fx.child_manifest_bytes)
       OR (tx.transaction_kind,tx.transaction_version,tx.economic_transaction_ordinal)
          IS DISTINCT FROM ('T1_RELEASE',1::bigint,0)
       OR tx.ledger_transaction_id IS DISTINCT FROM dayu_platform._economic_uuid_v1_internal(
            convert_to(fx.effect_key_sha256::text||':T1_RELEASE:0','UTF8'))
       OR cardinality(postings) IS DISTINCT FROM 2
       OR (SELECT array_agg(x.account_kind::text ORDER BY x.posting_ordinal) FROM unnest(postings) x)
          IS DISTINCT FROM ARRAY['POSITION_AVAILABLE','SETTLEMENT_OBLIGATION']
       OR EXISTS (SELECT 1 FROM unnest(postings) x WHERE x.created_at IS DISTINCT FROM e.created_at)
    THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    PERFORM dayu_platform._ledger_native_assert_hashes_v1_internal(tx,'SETTLEMENT','T1_RELEASE',postings);
    PERFORM dayu_platform._ledger_original_relations_v2(tx.tenant_id,tx.ledger_transaction_id,tx.transaction_version);
    PERFORM dayu_platform._ledger_native_effect_operation_v1_internal(
        fx.tenant_id,fx.execution_effect_bundle_id,fx.effect_bundle_version,ARRAY[tx],postings);
    PERFORM dayu_platform._ledger_effect_plan_v2(fx.tenant_id,fx.execution_effect_bundle_id,fx.effect_bundle_version);

    RETURN QUERY SELECT e.created_at,e.business_effective_at,e.created_at=e.business_effective_at;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._read_o15_settled_producer_clock_v1(
    dayu_platform.shadow_settlement_obligation_events,dayu_platform.settlement_knowledge_commits)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_o15_settled_producer_clock_v1(
    dayu_platform.shadow_settlement_obligation_events,dayu_platform.settlement_knowledge_commits)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
