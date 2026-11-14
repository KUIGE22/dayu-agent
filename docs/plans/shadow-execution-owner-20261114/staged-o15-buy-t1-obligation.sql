-- 仅用于隔离的单笔零费 BUY 候选。延续模板、payload、identity 和 deadline 由受信调用者提供。
-- 原材料规范采用前，此私有入口不接入应用。调用方先持有 checkpoint/effect 锁，随后锁 Q79，再进入 Q15/O14。
CREATE FUNCTION dayu_shadow_execution._lock_o15_buy_t1_knowledge_v1(
    p_tenant uuid, p_experiment uuid, p_version bigint, p_config char(64)
) RETURNS dayu_platform.settlement_knowledge_heads
LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT
SET search_path = pg_catalog, dayu_platform, pg_temp
SET row_security = on
SET TimeZone = 'UTC'
AS $body$
DECLARE locked dayu_platform.settlement_knowledge_heads%ROWTYPE;
BEGIN
    IF p_tenant IS NULL
       OR NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid IS DISTINCT FROM p_tenant
       OR pg_catalog.pg_my_temp_schema() <> 0 THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    SELECT x.* INTO STRICT locked FROM dayu_platform.settlement_knowledge_heads AS x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256)
        = (p_tenant,p_experiment,p_version,p_config)
    FOR UPDATE;
    PERFORM dayu_platform._normal_settlement_knowledge_prefix_v1_internal(p_tenant,p_experiment,p_version,p_config);
    RETURN locked;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SHADOW_T1_OBLIGATION_SOURCE_INVALID';
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._create_o15_buy_t1_obligation_v1(
    p_ob dayu_platform.shadow_settlement_obligations,
    p_posts dayu_platform.shadow_ledger_postings[]
) RETURNS dayu_platform.shadow_settlement_obligations
LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT
SET search_path = pg_catalog, dayu_shadow_execution, dayu_platform, pg_temp
SET row_security = on
SET TimeZone = 'UTC'
AS $body$
DECLARE
    kh dayu_platform.settlement_knowledge_heads%ROWTYPE;
    prior dayu_platform.settlement_knowledge_commits%ROWTYPE;
    kc dayu_platform.settlement_knowledge_commits%ROWTYPE;
    ev dayu_platform.shadow_settlement_obligation_events%ROWTYPE;
    tx dayu_platform.shadow_ledger_transactions%ROWTYPE;
    f dayu_platform.shadow_fills%ROWTYPE;
    lot dayu_platform.shadow_position_lots%ROWTYPE;
    ob dayu_platform.shadow_settlement_obligations%ROWTYPE := p_ob;
    stored dayu_platform.shadow_settlement_obligations%ROWTYPE;
    hashed record;
    failure constant text := 'SHADOW_T1_OBLIGATION_SOURCE_INVALID';
BEGIN
    kh := dayu_shadow_execution._lock_o15_buy_t1_knowledge_v1(
        ob.tenant_id,ob.experiment_id,ob.experiment_version,ob.experiment_config_sha256);
    IF ob.obligation_id IS NULL OR ob.obligation_id='00000000-0000-0000-0000-000000000000'::uuid
       OR ob.row_version IS DISTINCT FROM 0 OR ob.continuation_generation IS DISTINCT FROM 0
       OR ob.enqueue_state IS DISTINCT FROM 'PENDING' OR ob.economic_state IS DISTINCT FROM 'PENDING_T1'
       OR num_nonnulls(ob.continuation_job_run_id,ob.job_request_receipt_id,ob.job_request_receipt_version,
                       ob.job_request_receipt_sha256,ob.closed_at,ob.continuation_sha256)<>0
       OR (ob.created_at<ob.original_available_at AND ob.original_available_at<ob.deadline_at) IS NOT TRUE
       OR ROW(ob.continuation_job_type,ob.continuation_payload_schema_name,ob.continuation_payload_schema_version,
              ob.continuation_max_attempts,ob.continuation_retry_base_seconds,ob.continuation_retry_max_seconds,
              ob.continuation_lease_duration_seconds)
           IS DISTINCT FROM ROW('SHADOW_T1_SETTLEMENT','investment.shadow-settlement-continuation',1,1,30,30,900)
       OR (pg_catalog.octet_length(ob.continuation_template_bytes)>0
           AND pg_catalog.encode(pg_catalog.sha256(ob.continuation_template_bytes),'hex')=ob.continuation_template_sha256
           AND pg_catalog.octet_length(ob.continuation_payload_bytes)>0
           AND pg_catalog.encode(pg_catalog.sha256(ob.continuation_payload_bytes),'hex')=ob.continuation_payload_sha256
           AND ob.continuation_request_fingerprint~'^[0-9a-f]{64}$'
           AND ob.continuation_request_identity_sha256~'^[0-9a-f]{64}$'
           AND ob.generation_chain_root_sha256~'^[0-9a-f]{64}$'
           AND ob.continuation_job_idempotency_key<>'' AND
               pg_catalog.btrim(ob.continuation_job_idempotency_key)=ob.continuation_job_idempotency_key) IS NOT TRUE
       OR pg_catalog.cardinality(p_posts) IS DISTINCT FROM 2 OR pg_catalog.array_ndims(p_posts) IS DISTINCT FROM 1
       OR pg_catalog.array_lower(p_posts,1) IS DISTINCT FROM 1 THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=failure;
    END IF;
    PERFORM dayu_platform.parse_pg_retained_canonical_document_v1(ob.continuation_payload_bytes);
    PERFORM 1 FROM dayu_platform.job_definitions AS x
    WHERE (x.tenant_id,x.id,x.job_type,x.payload_schema_name,x.payload_schema_version,x.max_attempts,
           x.retry_base_seconds,x.retry_max_seconds,x.lease_duration_seconds)
        = (ob.tenant_id,ob.continuation_job_definition_id,ob.continuation_job_type,ob.continuation_payload_schema_name,
           ob.continuation_payload_schema_version,ob.continuation_max_attempts,ob.continuation_retry_base_seconds,
           ob.continuation_retry_max_seconds,ob.continuation_lease_duration_seconds)
      AND x.status='active';
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=failure; END IF;

    SELECT x.* INTO STRICT tx FROM dayu_platform.shadow_ledger_transactions AS x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.arm_id,x.arm_code,
           x.portfolio_id,x.portfolio_version,x.portfolio_sha256,x.ledger_transaction_id,
           x.transaction_version,x.transaction_fingerprint)
        = (ob.tenant_id,ob.experiment_id,ob.experiment_version,ob.experiment_config_sha256,ob.arm_id,ob.arm_code,
           ob.portfolio_id,ob.portfolio_version,ob.portfolio_sha256,ob.ledger_transaction_id,
           ob.transaction_version,ob.transaction_fingerprint)
      AND x.transaction_kind='T1_CREATE' AND x.effect_effect_kind='FILL'
      AND x.transaction_version=1 AND x.economic_transaction_ordinal=2;
    IF ROW(ob.decision_batch_id,ob.decision_batch_version,ob.decision_batch_sha256,
           ob.unit_id,ob.unit_version,ob.unit_sha256,ob.candidate_id,ob.security_id,ob.execution_window_id)
          IS DISTINCT FROM
       ROW(tx.effect_decision_batch_id,tx.effect_decision_batch_version,tx.effect_decision_batch_sha256,
           tx.effect_unit_id,tx.effect_unit_version,tx.effect_unit_sha256,tx.effect_candidate_id,
           tx.effect_security_id,tx.effect_execution_window_id)
       OR ROW(ob.created_decision_batch_id,ob.created_decision_batch_version,ob.created_decision_batch_sha256,
              ob.created_unit_id,ob.created_unit_version,ob.created_unit_sha256,ob.created_candidate_id,
              ob.created_security_id,ob.created_execution_window_id,ob.created_effect_kind,ob.created_effect_ordinal,
              ob.created_effect_bundle_id,ob.created_effect_bundle_version,ob.created_effect_bundle_sha256)
          IS DISTINCT FROM
          ROW(tx.effect_decision_batch_id,tx.effect_decision_batch_version,tx.effect_decision_batch_sha256,
              tx.effect_unit_id,tx.effect_unit_version,tx.effect_unit_sha256,tx.effect_candidate_id,tx.effect_security_id,
              tx.effect_execution_window_id,tx.effect_effect_kind,tx.effect_effect_ordinal,tx.effect_effect_bundle_id,
              tx.effect_effect_bundle_version,tx.effect_effect_bundle_sha256)
       OR ROW(ob.last_decision_batch_id,ob.last_decision_batch_version,ob.last_decision_batch_sha256,
              ob.last_unit_id,ob.last_unit_version,ob.last_unit_sha256,ob.last_candidate_id,ob.last_security_id,
              ob.last_execution_window_id,ob.last_effect_kind,ob.last_effect_ordinal,ob.last_effect_bundle_id,
              ob.last_effect_bundle_version,ob.last_effect_bundle_sha256)
          IS DISTINCT FROM
          ROW(ob.created_decision_batch_id,ob.created_decision_batch_version,ob.created_decision_batch_sha256,
              ob.created_unit_id,ob.created_unit_version,ob.created_unit_sha256,ob.created_candidate_id,
              ob.created_security_id,ob.created_execution_window_id,ob.created_effect_kind,ob.created_effect_ordinal,
              ob.created_effect_bundle_id,ob.created_effect_bundle_version,ob.created_effect_bundle_sha256)
       OR ROW(ob.quantity,ob.security_id,ob.created_at)
          IS DISTINCT FROM ROW(tx.transaction_amount_minor,tx.security_id,tx.created_at)
       OR (p_posts[1]).settlement_obligation_id IS DISTINCT FROM ob.obligation_id THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=failure;
    END IF;
    SELECT * INTO STRICT hashed FROM dayu_platform._ledger_build_native_hashes_v1_internal(tx,p_posts,'FILL','T1_CREATE');
    IF hashed.transaction_row IS DISTINCT FROM tx OR hashed.posting_rows IS DISTINCT FROM p_posts THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=failure;
    END IF;
    SELECT x.* INTO STRICT f FROM dayu_platform.shadow_fills AS x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.arm_id,x.arm_code,
           x.portfolio_id,x.portfolio_version,x.portfolio_sha256,x.decision_batch_id,x.decision_batch_version,
           x.decision_batch_sha256,x.unit_id,x.unit_version,x.unit_sha256,x.candidate_id,x.security_id,x.execution_window_id,
           x.order_id,x.order_version,x.order_sha256,x.fill_id,x.fill_ordinal,x.fill_sha256,
           x.execution_effect_bundle_id,x.effect_bundle_version,x.effect_bundle_sha256)
        = (ob.tenant_id,ob.experiment_id,ob.experiment_version,ob.experiment_config_sha256,ob.arm_id,ob.arm_code,
           ob.portfolio_id,ob.portfolio_version,ob.portfolio_sha256,ob.decision_batch_id,ob.decision_batch_version,
           ob.decision_batch_sha256,ob.unit_id,ob.unit_version,ob.unit_sha256,ob.candidate_id,ob.security_id,
           ob.execution_window_id,ob.order_id,ob.order_version,ob.order_sha256,ob.fill_id,ob.fill_ordinal,ob.fill_sha256,
           ob.created_effect_bundle_id,ob.created_effect_bundle_version,ob.created_effect_bundle_sha256)
      AND x.fill_side='BUY' AND x.fill_ordinal=0 AND x.quantity=ob.quantity AND x.occurred_at=ob.created_at;
    PERFORM dayu_platform._ledger_assert_fill_source_v2(f);
    SELECT x.* INTO STRICT lot FROM dayu_platform.shadow_position_lots AS x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.arm_id,x.arm_code,
           x.portfolio_id,x.portfolio_version,x.portfolio_sha256,x.lot_id,x.security_id,x.lot_creation_sha256,
           x.creating_order_id,x.creating_order_version,x.creating_order_sha256,
           x.creating_fill_id,x.creating_fill_ordinal,x.creating_fill_sha256)
        = (ob.tenant_id,ob.experiment_id,ob.experiment_version,ob.experiment_config_sha256,ob.arm_id,ob.arm_code,
           ob.portfolio_id,ob.portfolio_version,ob.portfolio_sha256,ob.lot_id,ob.security_id,ob.lot_creation_sha256,
           ob.order_id,ob.order_version,ob.order_sha256,ob.fill_id,ob.fill_ordinal,ob.fill_sha256)
      AND x.creation_origin='EXECUTION' AND x.quantity=ob.quantity AND x.currency=tx.currency
      AND x.unit_cost_minor=f.price_minor;
    PERFORM dayu_platform._normal_settlement_assert_calendar_v1_internal(ob,lot.acquired_market_date);
    ob.continuation_sha256 := dayu_platform._normal_settlement_q021_hash_v1_internal(ob);

    -- Q79 锁串行化同一实验内的首次创建及同 fill 重试。
    SELECT x.* INTO stored FROM dayu_platform.shadow_settlement_obligations AS x
    WHERE x.tenant_id=ob.tenant_id AND x.experiment_id=ob.experiment_id AND x.experiment_version=ob.experiment_version
      AND x.experiment_config_sha256=ob.experiment_config_sha256 AND x.fill_id=ob.fill_id
    FOR UPDATE;
    IF FOUND THEN
        IF stored IS DISTINCT FROM ob THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=failure; END IF;
        PERFORM 1 FROM dayu_platform.shadow_settlement_obligation_events AS x
        JOIN dayu_platform.settlement_knowledge_commits AS k
          ON (k.tenant_id,k.experiment_id,k.experiment_version,k.experiment_config_sha256,k.knowledge_commit_ordinal,
              k.knowledge_manifest_root_sha256,k.knowledge_commit_sha256,k.obligation_id,k.obligation_event_ordinal,
              k.obligation_event_sha256)
           = (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.knowledge_commit_ordinal,
              x.knowledge_manifest_root_sha256,x.knowledge_commit_sha256,x.obligation_id,x.event_ordinal,x.event_sha256)
        WHERE x.tenant_id=ob.tenant_id AND x.obligation_id=ob.obligation_id AND x.event_ordinal=0
          AND x.event_kind='CREATED' AND x.new_row_version=0 AND x.new_continuation_sha256=ob.continuation_sha256
          AND x.new_enqueue_state=ob.enqueue_state AND x.new_economic_state=ob.economic_state;
        IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=failure; END IF;
        PERFORM dayu_platform._ledger_native_shape_v1_internal(tx,p_posts[1]);
        RETURN stored;
    END IF;
    IF lot.row_version IS DISTINCT FROM ob.lot_observed_row_version
       OR lot.projection_sha256 IS DISTINCT FROM ob.lot_observed_projection_sha256 OR lot.settled_quantity<>0
       OR ob.created_at<kh.updated_at THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=failure;
    END IF;

    INSERT INTO dayu_platform.shadow_settlement_obligations SELECT (ob).* RETURNING * INTO STRICT stored;
    IF stored IS DISTINCT FROM ob THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=failure; END IF;
    -- 原 O14 debit helper 在 Q21 落库后核对实际义务及完整 Q74，失败则原子回滚。
    PERFORM dayu_platform._ledger_native_shape_v1_internal(tx,p_posts[1]);

    SELECT x.* INTO STRICT prior FROM dayu_platform.settlement_knowledge_commits AS x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.knowledge_commit_ordinal,
           x.knowledge_manifest_root_sha256,x.knowledge_commit_sha256)
        = (kh.tenant_id,kh.experiment_id,kh.experiment_version,kh.experiment_config_sha256,kh.head_knowledge_commit_ordinal,
           kh.head_knowledge_manifest_root_sha256,kh.head_knowledge_commit_sha256);
    ev := ROW(ob.tenant_id,ob.experiment_id,ob.experiment_version,ob.experiment_config_sha256,
        ob.decision_batch_id,ob.decision_batch_version,ob.decision_batch_sha256,ob.arm_id,ob.arm_code,
        ob.portfolio_id,ob.portfolio_version,ob.portfolio_sha256,ob.unit_id,ob.unit_version,ob.unit_sha256,
        ob.candidate_id,ob.security_id,ob.execution_window_id,ob.order_id,ob.order_version,ob.order_sha256,
        ob.fill_id,ob.fill_ordinal,ob.fill_sha256,ob.obligation_id,ob.lot_id,ob.lot_creation_sha256,
        ob.lot_projection_receipt_id,ob.lot_projection_receipt_version,ob.lot_observed_row_version,
        ob.lot_observed_projection_sha256,ob.lot_projection_receipt_sha256,0,'CREATED',ob.created_at,
        prior.knowledge_commit_ordinal+1,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,
        ob.row_version,ob.continuation_sha256,ob.enqueue_state,ob.economic_state,ob.calendar_snapshot_sha256,
        ob.continuation_generation,ob.continuation_request_identity_sha256,ob.generation_chain_root_sha256,
        NULL,NULL,NULL,NULL,ob.original_available_at,ob.deadline_at,NULL,ob.created_at
    )::dayu_platform.shadow_settlement_obligation_events;
    ev.event_sha256 := pg_catalog.encode(pg_catalog.sha256(dayu_platform.knowledge_settlement_content_preimage_v1(ev)),'hex');
    kc := ROW(kh.tenant_id,kh.experiment_id,kh.experiment_version,kh.experiment_config_sha256,
        ev.knowledge_commit_ordinal,prior.knowledge_commit_ordinal,prior.knowledge_manifest_root_sha256,
        prior.knowledge_commit_sha256,ev.obligation_id,ev.event_ordinal,ev.event_sha256,
        pg_catalog.encode(pg_catalog.sha256(dayu_platform.knowledge_settlement_manifest_preimage_v1(kh,prior,ev)),'hex'),
        pg_catalog.encode(pg_catalog.sha256(dayu_platform.knowledge_settlement_commit_preimage_v1(kh,prior,ev)),'hex'),
        ev.created_at
    )::dayu_platform.settlement_knowledge_commits;
    ev.knowledge_manifest_root_sha256 := kc.knowledge_manifest_root_sha256;
    ev.knowledge_commit_sha256 := kc.knowledge_commit_sha256;
    INSERT INTO dayu_platform.settlement_knowledge_commits SELECT (kc).*;
    INSERT INTO dayu_platform.shadow_settlement_obligation_events SELECT (ev).*;

    UPDATE dayu_platform.settlement_knowledge_heads AS x
    SET head_knowledge_commit_ordinal=kc.knowledge_commit_ordinal,
        head_knowledge_manifest_root_sha256=kc.knowledge_manifest_root_sha256,
        head_knowledge_commit_sha256=kc.knowledge_commit_sha256,row_version=kh.row_version+1,updated_at=kc.created_at
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256)
        = (kh.tenant_id,kh.experiment_id,kh.experiment_version,kh.experiment_config_sha256)
      AND x IS NOT DISTINCT FROM kh;
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='40001', MESSAGE='SETTLEMENT_KNOWLEDGE_CAS_CONFLICT';
    END IF;
    PERFORM dayu_platform._normal_settlement_knowledge_prefix_v1_internal(
        ob.tenant_id,ob.experiment_id,ob.experiment_version,ob.experiment_config_sha256);
    RETURN stored;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=failure;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._lock_o15_buy_t1_knowledge_v1(uuid,uuid,bigint,char(64))
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._create_o15_buy_t1_obligation_v1(
    dayu_platform.shadow_settlement_obligations,dayu_platform.shadow_ledger_postings[])
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._lock_o15_buy_t1_knowledge_v1(uuid,uuid,bigint,char(64)),
    dayu_shadow_execution._create_o15_buy_t1_obligation_v1(
        dayu_platform.shadow_settlement_obligations,dayu_platform.shadow_ledger_postings[])
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

GRANT INSERT ON dayu_platform.shadow_settlement_obligations TO dayu_platform_function_owner;
CREATE POLICY staged_o15_buy_t1_definition_read_v1 ON dayu_platform.job_definitions
FOR SELECT TO dayu_platform_function_owner
USING (
    tenant_id=NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid
    AND job_type='SHADOW_T1_SETTLEMENT'
    AND payload_schema_name='investment.shadow-settlement-continuation' AND payload_schema_version=1 AND status='active'
);
