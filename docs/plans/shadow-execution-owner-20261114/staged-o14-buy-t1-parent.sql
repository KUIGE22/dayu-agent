-- 单笔零费 BUY 的私有 O14 候选。调用方持有受保护 claim 和完整资源锁。
-- 先由 O14 建立 Q19，再由 O15 建立 Q21，最后仍由原 O14 核验及写入全部账本。
CREATE FUNCTION dayu_shadow_execution._stage_o14_buy_t1_parent_v1(
    p_request uuid,
    p_tx dayu_platform.shadow_ledger_transactions,
    p_posts dayu_platform.shadow_ledger_postings[]
) RETURNS dayu_platform.shadow_ledger_transactions
LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT
SET search_path = pg_catalog, dayu_shadow_execution, dayu_platform, pg_temp
SET row_security = on
SET TimeZone = 'UTC'
AS $body$
DECLARE
    q dayu_shadow_execution.shadow_execution_requests%ROWTYPE;
    e dayu_platform.execution_effect_bundles%ROWTYPE;
    f dayu_platform.shadow_fills%ROWTYPE;
    lot dayu_platform.shadow_position_lots%ROWTYPE;
    witness dayu_platform.shadow_projection_receipts%ROWTYPE;
    proof dayu_platform.shadow_projection_receipts%ROWTYPE;
    debit_row dayu_platform.shadow_ledger_postings%ROWTYPE;
    credit_row dayu_platform.shadow_ledger_postings%ROWTYPE;
    hashed record;
    inserted dayu_platform.shadow_ledger_transactions%ROWTYPE;
    failure constant text := 'SHADOW_STAGED_T1_PARENT_INVALID';
BEGIN
    IF p_request IS NULL OR p_tx.tenant_id IS NULL
       OR NULLIF(pg_catalog.current_setting('app.tenant_id',true),'')::uuid IS DISTINCT FROM p_tx.tenant_id
       OR pg_catalog.pg_my_temp_schema() <> 0 THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF p_tx.transaction_kind IS DISTINCT FROM 'T1_CREATE' OR p_tx.effect_effect_kind IS DISTINCT FROM 'FILL'
       OR p_tx.transaction_version IS DISTINCT FROM 1 OR p_tx.economic_transaction_ordinal IS DISTINCT FROM 2
       OR p_tx.ledger_transaction_id IS NULL OR p_tx.ledger_transaction_id='00000000-0000-0000-0000-000000000000'::uuid
       OR p_tx.reverse_of_transaction_id IS NOT NULL OR p_tx.reverse_of_version IS NOT NULL
       OR p_tx.reverse_of_fingerprint IS NOT NULL OR p_tx.transaction_amount_minor IS NULL
       OR p_tx.transaction_amount_minor<=0 OR p_tx.transaction_amount_minor>=1e26::numeric
       OR p_tx.transaction_amount_minor<>pg_catalog.trunc(p_tx.transaction_amount_minor)
       OR pg_catalog.cardinality(p_posts) IS DISTINCT FROM 2 OR pg_catalog.array_ndims(p_posts) IS DISTINCT FROM 1
       OR pg_catalog.array_lower(p_posts,1) IS DISTINCT FROM 1 THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=failure;
    END IF;
    debit_row := p_posts[1];
    credit_row := p_posts[2];
    SELECT x.* INTO STRICT q FROM dayu_shadow_execution.shadow_execution_requests AS x
    WHERE x.tenant_id=p_tx.tenant_id AND x.request_id=p_request
      AND x.request_record_sha256=dayu_shadow_execution._request_hash_v1(x)
      AND x.source_refs_sha256=dayu_shadow_execution._source_refs_sha256_v1(x.proposal_id,x.proposal_version,x.proposal_sha256);
    SELECT x.* INTO STRICT e FROM dayu_platform.execution_effect_bundles AS x
    WHERE (x.tenant_id,x.execution_effect_bundle_id,x.effect_bundle_version,x.effect_bundle_sha256)
        = (p_tx.tenant_id,p_tx.effect_effect_bundle_id,p_tx.effect_effect_bundle_version,p_tx.effect_effect_bundle_sha256)
      AND (x.tenant_id,x.proposal_id,x.proposal_version,x.proposal_sha256)
        = (q.tenant_id,q.proposal_id,q.proposal_version,q.proposal_sha256)
      AND ROW(x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.arm_id,x.arm_code,
              x.portfolio_id,x.portfolio_version,x.portfolio_sha256,x.decision_batch_id,x.decision_batch_version,
              x.decision_batch_sha256,x.unit_id,x.unit_version,x.unit_sha256,x.candidate_id,x.security_id,
              x.execution_window_id,x.effect_kind,x.effect_ordinal,x.economic_commit_ordinal,
              x.economic_manifest_root_sha256,x.economic_commit_sha256,x.created_at)
        IS NOT DISTINCT FROM
          ROW(p_tx.experiment_id,p_tx.experiment_version,p_tx.experiment_config_sha256,p_tx.arm_id,p_tx.arm_code,
              p_tx.portfolio_id,p_tx.portfolio_version,p_tx.portfolio_sha256,p_tx.effect_decision_batch_id,
              p_tx.effect_decision_batch_version,p_tx.effect_decision_batch_sha256,p_tx.effect_unit_id,
              p_tx.effect_unit_version,p_tx.effect_unit_sha256,p_tx.effect_candidate_id,p_tx.effect_security_id,
              p_tx.effect_execution_window_id,p_tx.effect_effect_kind,p_tx.effect_effect_ordinal,
              p_tx.economic_commit_ordinal,p_tx.economic_manifest_root_sha256,p_tx.economic_commit_sha256,p_tx.created_at);
    SELECT x.* INTO STRICT witness FROM dayu_platform.shadow_projection_receipts AS x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.arm_id,x.arm_code,
           x.portfolio_id,x.portfolio_version,x.portfolio_sha256,x.authority_commit_ordinal,
           x.authority_manifest_root_sha256,x.authority_commit_sha256)
        = (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,e.arm_id,e.arm_code,
           e.portfolio_id,e.portfolio_version,e.portfolio_sha256,e.economic_commit_ordinal,
           e.economic_manifest_root_sha256,e.economic_commit_sha256)
      AND x.subject_kind='ECONOMIC_COMMIT' AND x.economic_operation_kind='FILL';
    PERFORM 1 FROM dayu_platform.shadow_portfolios AS x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.arm_id,x.arm_code,
           x.portfolio_id,x.portfolio_version,x.portfolio_sha256,x.head_economic_commit_ordinal,
           x.head_economic_manifest_root_sha256,x.head_economic_commit_sha256)
        = (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,e.arm_id,e.arm_code,
           e.portfolio_id,e.portfolio_version,e.portfolio_sha256,witness.prior_commit_ordinal,
           witness.prior_manifest_root_sha256,witness.prior_commit_sha256)
      AND x.state='OPEN' AND x.base_currency=p_tx.currency
    FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=failure; END IF;
    SELECT x.* INTO STRICT f FROM dayu_platform.shadow_fills AS x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.arm_id,x.arm_code,
           x.portfolio_id,x.portfolio_version,x.portfolio_sha256,x.decision_batch_id,x.decision_batch_version,
           x.decision_batch_sha256,x.unit_id,x.unit_version,x.unit_sha256,x.candidate_id,x.security_id,
           x.execution_window_id,x.bundle_effect_kind,x.bundle_effect_ordinal,x.execution_effect_bundle_id,
           x.effect_bundle_version,x.effect_bundle_sha256)
        = (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,e.arm_id,e.arm_code,
           e.portfolio_id,e.portfolio_version,e.portfolio_sha256,e.decision_batch_id,e.decision_batch_version,
           e.decision_batch_sha256,e.unit_id,e.unit_version,e.unit_sha256,e.candidate_id,e.security_id,
           e.execution_window_id,e.effect_kind,e.effect_ordinal,e.execution_effect_bundle_id,
           e.effect_bundle_version,e.effect_bundle_sha256);
    PERFORM dayu_platform._ledger_assert_fill_source_v2(f);
    IF f.fill_side<>'BUY' OR f.fill_ordinal<>0 OR f.quantity IS DISTINCT FROM p_tx.transaction_amount_minor
       OR f.security_id IS DISTINCT FROM p_tx.security_id OR f.occurred_at IS DISTINCT FROM p_tx.created_at THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=failure;
    END IF;
    SELECT x.* INTO STRICT lot FROM dayu_platform.shadow_position_lots AS x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.arm_id,x.arm_code,
           x.portfolio_id,x.portfolio_version,x.portfolio_sha256,x.security_id,x.creating_order_id,
           x.creating_order_version,x.creating_order_sha256,x.creating_fill_id,x.creating_fill_ordinal,x.creating_fill_sha256)
        = (f.tenant_id,f.experiment_id,f.experiment_version,f.experiment_config_sha256,f.arm_id,f.arm_code,
           f.portfolio_id,f.portfolio_version,f.portfolio_sha256,f.security_id,f.order_id,
           f.order_version,f.order_sha256,f.fill_id,f.fill_ordinal,f.fill_sha256)
      AND x.creation_origin='EXECUTION' AND x.quantity=f.quantity AND x.settled_quantity=0
      AND x.unit_cost_minor=f.price_minor AND x.currency=p_tx.currency;
    SELECT x.* INTO STRICT proof FROM dayu_platform.shadow_projection_receipts AS x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.arm_id,x.arm_code,
           x.portfolio_id,x.portfolio_version,x.portfolio_sha256,x.economic_commit_ordinal,
           x.economic_manifest_root_sha256,x.economic_commit_sha256,x.lot_id,x.lot_security_id,x.lot_creation_sha256,
           x.observed_row_version,x.observed_projection_sha256)
        = (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,e.arm_id,e.arm_code,
           e.portfolio_id,e.portfolio_version,e.portfolio_sha256,e.economic_commit_ordinal,
           e.economic_manifest_root_sha256,e.economic_commit_sha256,lot.lot_id,lot.security_id,lot.lot_creation_sha256,
           lot.row_version,lot.projection_sha256)
      AND x.subject_kind='LOT';
    IF debit_row.posting_ordinal IS DISTINCT FROM 0 OR credit_row.posting_ordinal IS DISTINCT FROM 1
       OR debit_row.account_kind IS DISTINCT FROM 'SETTLEMENT_OBLIGATION'
       OR credit_row.account_kind IS DISTINCT FROM 'POSITION_AVAILABLE'
       OR debit_row.debit IS DISTINCT FROM f.quantity OR debit_row.credit IS DISTINCT FROM 0::numeric
       OR credit_row.debit IS DISTINCT FROM 0::numeric OR credit_row.credit IS DISTINCT FROM f.quantity
       OR ROW(debit_row.tenant_id,debit_row.experiment_id,debit_row.experiment_version,debit_row.experiment_config_sha256,
              debit_row.arm_id,debit_row.arm_code,debit_row.portfolio_id,debit_row.portfolio_version,debit_row.portfolio_sha256,
              debit_row.ledger_transaction_id,debit_row.transaction_version,debit_row.transaction_fingerprint,
              debit_row.currency,debit_row.security_id,debit_row.created_at)
          IS DISTINCT FROM ROW(p_tx.tenant_id,p_tx.experiment_id,p_tx.experiment_version,p_tx.experiment_config_sha256,
              p_tx.arm_id,p_tx.arm_code,p_tx.portfolio_id,p_tx.portfolio_version,p_tx.portfolio_sha256,
              p_tx.ledger_transaction_id,p_tx.transaction_version,p_tx.transaction_fingerprint,p_tx.currency,
              p_tx.security_id,p_tx.created_at)
       OR num_nonnulls(debit_row.cash_account_id,debit_row.cash_currency,debit_row.position_lot_id,
              debit_row.position_security_id,debit_row.position_lot_creation_sha256,
              debit_row.reservation_decision_batch_id,debit_row.reservation_decision_batch_version,
              debit_row.reservation_decision_batch_sha256,debit_row.reservation_unit_id,debit_row.reservation_unit_version,
              debit_row.reservation_unit_sha256,debit_row.reservation_candidate_id,debit_row.reservation_security_id,
              debit_row.reservation_execution_window_id,debit_row.reservation_id,debit_row.reservation_effect_key_sha256,
              debit_row.reservation_purpose,debit_row.reservation_resource_kind,debit_row.reservation_cash_account_id,
              debit_row.reservation_cash_currency,debit_row.reservation_position_lot_id,
              debit_row.reservation_position_security_id,debit_row.reservation_position_lot_creation_sha256,
              debit_row.reservation_resource_identity_sha256,debit_row.reservation_creation_sha256,debit_row.system_account_code)<>0
       OR debit_row.settlement_obligation_id IS NULL
       OR debit_row.settlement_obligation_id='00000000-0000-0000-0000-000000000000'::uuid
       OR ROW(debit_row.obligation_decision_batch_id,debit_row.obligation_decision_batch_version,
              debit_row.obligation_decision_batch_sha256,debit_row.obligation_unit_id,debit_row.obligation_unit_version,
              debit_row.obligation_unit_sha256,debit_row.obligation_candidate_id,debit_row.obligation_security_id,
              debit_row.obligation_execution_window_id,debit_row.obligation_order_id,debit_row.obligation_order_version,
              debit_row.obligation_order_sha256,debit_row.obligation_fill_id,debit_row.obligation_fill_ordinal,
              debit_row.obligation_fill_sha256,debit_row.obligation_lot_id,debit_row.obligation_lot_creation_sha256,
              debit_row.obligation_lot_projection_receipt_id,debit_row.obligation_lot_projection_receipt_version,
              debit_row.obligation_lot_observed_row_version,debit_row.obligation_lot_observed_projection_sha256,
              debit_row.obligation_lot_projection_receipt_sha256)
          IS DISTINCT FROM ROW(f.decision_batch_id,f.decision_batch_version,f.decision_batch_sha256,f.unit_id,
              f.unit_version,f.unit_sha256,f.candidate_id,f.security_id,f.execution_window_id,f.order_id,
              f.order_version,f.order_sha256,f.fill_id,f.fill_ordinal,f.fill_sha256,lot.lot_id,lot.lot_creation_sha256,
              proof.projection_receipt_id,proof.projection_receipt_version,proof.observed_row_version,
              proof.observed_projection_sha256,proof.projection_receipt_sha256)
       OR ROW(credit_row.position_lot_id,credit_row.position_security_id,credit_row.position_lot_creation_sha256)
          IS DISTINCT FROM ROW(lot.lot_id,lot.security_id,lot.lot_creation_sha256) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=failure;
    END IF;
    -- 原 debit helper 强制实际 Q21 存在。此处仅验证预声明 debit，Q21 落库后原 O14 执行完整检查。
    PERFORM dayu_platform._ledger_native_shape_v1_internal(p_tx,credit_row);
    SELECT * INTO STRICT hashed FROM dayu_platform._ledger_build_native_hashes_v1_internal(p_tx,p_posts,'FILL','T1_CREATE');
    IF hashed.transaction_row IS DISTINCT FROM p_tx OR hashed.posting_rows IS DISTINCT FROM p_posts
       OR EXISTS(SELECT 1 FROM dayu_platform.shadow_settlement_obligations AS x
                 WHERE x.tenant_id=p_tx.tenant_id AND x.obligation_id=debit_row.settlement_obligation_id) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=failure;
    END IF;
    INSERT INTO dayu_platform.shadow_ledger_transactions SELECT (p_tx).* RETURNING * INTO STRICT inserted;
    IF inserted IS DISTINCT FROM p_tx THEN RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=failure; END IF;
    RETURN inserted;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=failure;
END;
$body$;

-- 本触发器按现存 Q19 重选完整计划，保证 staged 父行无法单独提交。
CREATE FUNCTION dayu_shadow_execution._guard_o14_buy_t1_complete_v1() RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path = pg_catalog, dayu_shadow_execution, dayu_platform, pg_temp
SET row_security = on
SET TimeZone = 'UTC'
AS $body$
DECLARE plan json;
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM dayu_platform.shadow_ledger_transactions AS tx
        WHERE (tx.tenant_id,tx.ledger_transaction_id,tx.transaction_version)
            = (NEW.tenant_id,NEW.ledger_transaction_id,NEW.transaction_version)
          AND tx IS NOT DISTINCT FROM NEW
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SHADOW_STAGED_T1_INCOMPLETE';
    END IF;
    PERFORM dayu_platform._ledger_original_relations_v2(NEW.tenant_id,NEW.ledger_transaction_id,NEW.transaction_version);
    plan := dayu_platform._ledger_effect_plan_v2(NEW.tenant_id,NEW.effect_effect_bundle_id,NEW.effect_effect_bundle_version);
    IF plan IS NULL OR NOT EXISTS (
        SELECT 1 FROM pg_catalog.json_array_elements(plan) AS item
        WHERE item->>'role'='T1_CREATE' AND item->>'ledger_transaction_id'=NEW.ledger_transaction_id::text
          AND item->>'transaction_version'=NEW.transaction_version::text
          AND item->>'economic_transaction_ordinal'=NEW.economic_transaction_ordinal::text
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SHADOW_STAGED_T1_INCOMPLETE';
    END IF;
    RETURN NULL;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._stage_o14_buy_t1_parent_v1(uuid,dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_postings[])
OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._guard_o14_buy_t1_complete_v1() OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._stage_o14_buy_t1_parent_v1(uuid,dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_postings[]),
    dayu_shadow_execution._guard_o14_buy_t1_complete_v1()
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE CONSTRAINT TRIGGER ct_staged_o14_buy_t1_complete_v1
AFTER INSERT ON dayu_platform.shadow_ledger_transactions DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW WHEN (NEW.transaction_kind='T1_CREATE' AND NEW.effect_effect_kind='FILL')
EXECUTE FUNCTION dayu_shadow_execution._guard_o14_buy_t1_complete_v1();
