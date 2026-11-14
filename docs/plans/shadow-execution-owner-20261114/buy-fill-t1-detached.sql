-- 首笔零费 BUY 的 T1 先验账本计划和实际父行绑定。安装在原 T1 计划及 G04 投影之后。
-- 只为原纯哈希函数构造投影；尚无真实父行的值保持 NULL，不将载体用作写入参数。
CREATE FUNCTION dayu_shadow_execution._plan_buy_fill_t1_detached_v1(
    p_effect dayu_platform.execution_effect_bundles,p_fill dayu_platform.shadow_fills,
    p_lot dayu_platform.shadow_position_lots
) RETURNS TABLE (
    obligation_id uuid,lot_receipt_id uuid,lot_receipt_version bigint,
    t1_transaction dayu_platform.shadow_ledger_transactions,
    t1_postings dayu_platform.shadow_ledger_postings[],t1_plan json
)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    e dayu_platform.execution_effect_bundles%ROWTYPE := p_effect;
    f dayu_platform.shadow_fills%ROWTYPE := p_fill;
    l dayu_platform.shadow_position_lots%ROWTYPE := p_lot;
    debit_row dayu_platform.shadow_ledger_postings%ROWTYPE;
    credit_row dayu_platform.shadow_ledger_postings%ROWTYPE;
    hashes record;
    tx_id uuid;
    invalid constant text:='SHADOW_BUY_FILL_T1_DETACHED_INVALID';
BEGIN
    IF (
        pg_catalog.num_nonnulls(e.effect_bundle_sha256,f.effect_bundle_sha256,
            l.created_effect_bundle_sha256,l.last_effect_bundle_sha256,l.projection_sha256)=0
        AND (e.effect_kind,e.effect_ordinal,e.effect_bundle_version)=('FILL',0,1)
        AND e.expected_fill_count=1 AND e.expected_settlement_obligation_count=1
        AND e.economic_commit_ordinal=3 AND pg_catalog.isfinite(e.created_at)
        AND e.effect_key_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND e.execution_effect_bundle_id=dayu_platform._economic_uuid_v1_internal(
            pg_catalog.convert_to(e.effect_key_sha256||':EFFECT','UTF8'))
        AND ROW(f.tenant_id,f.experiment_id,f.experiment_version,f.experiment_config_sha256,
                f.decision_batch_id,f.decision_batch_version,f.decision_batch_sha256,f.arm_id,f.arm_code,
                f.portfolio_id,f.portfolio_version,f.portfolio_sha256,f.unit_id,f.unit_version,f.unit_sha256,
                f.candidate_id,f.security_id,f.execution_window_id,f.bundle_effect_kind,f.bundle_effect_ordinal,
                f.execution_effect_bundle_id,f.effect_bundle_version,f.occurred_at)
            =ROW(e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,
                 e.decision_batch_id,e.decision_batch_version,e.decision_batch_sha256,e.arm_id,e.arm_code,
                 e.portfolio_id,e.portfolio_version,e.portfolio_sha256,e.unit_id,e.unit_version,e.unit_sha256,
                 e.candidate_id,e.security_id,e.execution_window_id,e.effect_kind,e.effect_ordinal,
                 e.execution_effect_bundle_id,e.effect_bundle_version,e.created_at)
        AND f.fill_side='BUY' AND f.fill_ordinal=0 AND f.order_version=1 AND f.order_id IS NOT NULL
        AND f.order_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND f.fill_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND f.quantity>0 AND f.quantity<1e26::numeric AND f.quantity=pg_catalog.trunc(f.quantity)
        AND ROW(l.tenant_id,l.experiment_id,l.experiment_version,l.experiment_config_sha256,l.arm_id,l.arm_code,
                l.portfolio_id,l.portfolio_version,l.portfolio_sha256,l.security_id,
                l.creating_order_id,l.creating_order_version,l.creating_order_sha256,l.creating_fill_id,
                l.creating_fill_ordinal,l.creating_fill_sha256,l.quantity,l.unit_cost_minor,l.created_at)
            =ROW(e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,e.arm_id,e.arm_code,
                 e.portfolio_id,e.portfolio_version,e.portfolio_sha256,f.security_id,
                 f.order_id,f.order_version,f.order_sha256,f.fill_id,f.fill_ordinal,f.fill_sha256,
                 f.quantity,f.price_minor,e.created_at)
        AND ROW(l.created_decision_batch_id,l.created_decision_batch_version,l.created_decision_batch_sha256,
                l.created_unit_id,l.created_unit_version,l.created_unit_sha256,l.created_candidate_id,
                l.created_security_id,l.created_execution_window_id,l.created_effect_kind,l.created_effect_ordinal,
                l.created_effect_bundle_id,l.created_effect_bundle_version)
            =ROW(e.decision_batch_id,e.decision_batch_version,e.decision_batch_sha256,e.unit_id,e.unit_version,
                 e.unit_sha256,e.candidate_id,e.security_id,e.execution_window_id,e.effect_kind,e.effect_ordinal,
                 e.execution_effect_bundle_id,e.effect_bundle_version)
        AND ROW(l.last_decision_batch_id,l.last_decision_batch_version,l.last_decision_batch_sha256,
                l.last_unit_id,l.last_unit_version,l.last_unit_sha256,l.last_candidate_id,l.last_security_id,
                l.last_execution_window_id,l.last_effect_kind,l.last_effect_ordinal,
                l.last_effect_bundle_id,l.last_effect_bundle_version)
            =ROW(e.decision_batch_id,e.decision_batch_version,e.decision_batch_sha256,e.unit_id,e.unit_version,
                 e.unit_sha256,e.candidate_id,e.security_id,e.execution_window_id,e.effect_kind,e.effect_ordinal,
                 e.execution_effect_bundle_id,e.effect_bundle_version)
        AND l.creation_origin='EXECUTION' AND l.lot_id IS NOT NULL
        AND l.lot_creation_sha256 COLLATE pg_catalog."C" ~ '^[0-9a-f]{64}$'
        AND l.currency COLLATE pg_catalog."C" ~ '^[A-Z]{3}$'
        AND l.row_version=1 AND l.settled_quantity=0 AND l.reserved_quantity=0
    ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- 冻结原 Q46 叶编码不读取 current effect SHA，允许在计划阶段核对。
    PERFORM dayu_platform._ledger_assert_fill_source_v2(f);
    SELECT x.obligation_id,x.ledger_transaction_id INTO STRICT obligation_id,tx_id
    FROM dayu_shadow_execution._plan_buy_fill_t1_ids_v1(e.execution_effect_bundle_id,e.effect_key_sha256,f.fill_id) x;
    lot_receipt_id:=dayu_platform._economic_uuid_v1_internal(pg_catalog.convert_to(
        e.effect_key_sha256||':LOT:'||l.lot_id||':'||l.row_version,'UTF8'));
    lot_receipt_version:=1;

    t1_transaction:=ROW(
        e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,e.arm_id,e.arm_code,
        e.portfolio_id,e.portfolio_version,e.portfolio_sha256,tx_id,1,NULL,
        e.economic_commit_ordinal,NULL,NULL,2,'T1_CREATE',f.quantity,
        NULL,NULL,NULL,e.decision_batch_id,e.decision_batch_version,e.decision_batch_sha256,
        e.unit_id,e.unit_version,e.unit_sha256,e.candidate_id,e.security_id,e.execution_window_id,
        e.effect_kind,e.effect_ordinal,e.execution_effect_bundle_id,e.effect_bundle_version,NULL,
        l.currency,f.security_id,e.created_at
    );

    debit_row.tenant_id:=e.tenant_id;
    debit_row.experiment_id:=e.experiment_id;
    debit_row.experiment_version:=e.experiment_version;
    debit_row.experiment_config_sha256:=e.experiment_config_sha256;
    debit_row.arm_id:=e.arm_id;
    debit_row.arm_code:=e.arm_code;
    debit_row.portfolio_id:=e.portfolio_id;
    debit_row.portfolio_version:=e.portfolio_version;
    debit_row.portfolio_sha256:=e.portfolio_sha256;
    debit_row.ledger_transaction_id:=tx_id;
    debit_row.transaction_version:=1;
    debit_row.currency:=l.currency;
    debit_row.security_id:=f.security_id;
    debit_row.created_at:=e.created_at;
    credit_row:=debit_row;

    debit_row.posting_ordinal:=0;
    debit_row.account_kind:='SETTLEMENT_OBLIGATION';
    debit_row.debit:=f.quantity;
    debit_row.credit:=0;
    debit_row.obligation_decision_batch_id:=f.decision_batch_id;
    debit_row.obligation_decision_batch_version:=f.decision_batch_version;
    debit_row.obligation_decision_batch_sha256:=f.decision_batch_sha256;
    debit_row.obligation_unit_id:=f.unit_id;
    debit_row.obligation_unit_version:=f.unit_version;
    debit_row.obligation_unit_sha256:=f.unit_sha256;
    debit_row.obligation_candidate_id:=f.candidate_id;
    debit_row.obligation_security_id:=f.security_id;
    debit_row.obligation_execution_window_id:=f.execution_window_id;
    debit_row.obligation_order_id:=f.order_id;
    debit_row.obligation_order_version:=f.order_version;
    debit_row.obligation_order_sha256:=f.order_sha256;
    debit_row.obligation_fill_id:=f.fill_id;
    debit_row.obligation_fill_ordinal:=f.fill_ordinal;
    debit_row.obligation_fill_sha256:=f.fill_sha256;
    debit_row.settlement_obligation_id:=obligation_id;
    debit_row.obligation_lot_id:=l.lot_id;
    debit_row.obligation_lot_creation_sha256:=l.lot_creation_sha256;
    debit_row.obligation_lot_projection_receipt_id:=lot_receipt_id;
    debit_row.obligation_lot_projection_receipt_version:=lot_receipt_version;
    debit_row.obligation_lot_observed_row_version:=l.row_version;
    credit_row.posting_ordinal:=1;
    credit_row.account_kind:='POSITION_AVAILABLE';
    credit_row.debit:=0;
    credit_row.credit:=f.quantity;
    credit_row.position_lot_id:=l.lot_id;
    credit_row.position_security_id:=l.security_id;
    credit_row.position_lot_creation_sha256:=l.lot_creation_sha256;

    -- T1 借方哈希跳过两个未生成的观察摘要。贷方对应分支必须保留全 NULL。
    SELECT * INTO STRICT hashes FROM dayu_platform._ledger_build_native_hashes_v1_internal(
        t1_transaction,ARRAY[debit_row,credit_row],'FILL','T1_CREATE');
    t1_transaction:=hashes.transaction_row;
    t1_postings:=hashes.posting_rows;
    t1_plan:=dayu_shadow_execution._buy_fill_g04_transaction_plan_v1(f,t1_transaction,t1_postings);
    RETURN NEXT;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._bind_buy_fill_t1_detached_v1(
    p_request uuid,p_shell dayu_platform.execution_effect_bundles,p_fill_leaf dayu_platform.shadow_fills,
    p_lot_leaf dayu_platform.shadow_position_lots,p_effect dayu_platform.execution_effect_bundles,
    p_fill dayu_platform.shadow_fills,p_lot dayu_platform.shadow_position_lots,p_proof dayu_platform.shadow_projection_receipts
) RETURNS TABLE (
    obligation dayu_platform.shadow_settlement_obligations,
    t1_transaction dayu_platform.shadow_ledger_transactions,t1_postings dayu_platform.shadow_ledger_postings[]
)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    planned record;
    actual record;
    bound_tx dayu_platform.shadow_ledger_transactions%ROWTYPE;
    bound_debit dayu_platform.shadow_ledger_postings%ROWTYPE;
    invalid constant text:='SHADOW_BUY_FILL_T1_DETACHED_INVALID';
BEGIN
    SELECT * INTO STRICT planned FROM dayu_shadow_execution._plan_buy_fill_t1_detached_v1(p_shell,p_fill_leaf,p_lot_leaf);
    SELECT * INTO STRICT actual FROM dayu_shadow_execution._plan_buy_fill_t1_v1(p_request,p_fill,p_lot,p_proof,p_effect);
    obligation:=actual.obligation;
    t1_transaction:=actual.t1_transaction;
    t1_postings:=actual.t1_postings;

    -- 父行只有已列出的实际来源字段可从计划 NULL 补成物理值；不得归一化历史身份或摘要。
    IF pg_catalog.to_jsonb(p_effect)-ARRAY['effect_bundle_sha256','child_manifest_bytes','child_manifest_root_sha256']
          IS DISTINCT FROM pg_catalog.to_jsonb(p_shell)
              -ARRAY['effect_bundle_sha256','child_manifest_bytes','child_manifest_root_sha256']
       OR p_effect.effect_bundle_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
           'DAYU_EFFECT_BUNDLE_SOURCE_V1',pg_catalog.convert_to(dayu_platform._economic_q066_hash_json_v1_internal(p_effect),'UTF8'))
       OR pg_catalog.to_jsonb(p_fill)-'effect_bundle_sha256'
          IS DISTINCT FROM pg_catalog.to_jsonb(p_fill_leaf)-'effect_bundle_sha256'
       OR pg_catalog.to_jsonb(p_lot)-ARRAY['created_effect_bundle_sha256','last_effect_bundle_sha256','projection_sha256']
          IS DISTINCT FROM pg_catalog.to_jsonb(p_lot_leaf)
              -ARRAY['created_effect_bundle_sha256','last_effect_bundle_sha256','projection_sha256']
       OR ROW(p_lot.created_effect_bundle_sha256,p_lot.last_effect_bundle_sha256)
          IS DISTINCT FROM ROW(p_effect.effect_bundle_sha256,p_effect.effect_bundle_sha256)
       OR ROW(obligation.obligation_id,p_proof.projection_receipt_id,p_proof.projection_receipt_version)
          IS DISTINCT FROM ROW(planned.obligation_id,planned.lot_receipt_id,planned.lot_receipt_version)
       OR pg_catalog.cardinality(t1_postings) IS DISTINCT FROM 2 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    bound_tx:=planned.t1_transaction;
    bound_tx.economic_manifest_root_sha256:=p_effect.economic_manifest_root_sha256;
    bound_tx.economic_commit_sha256:=p_effect.economic_commit_sha256;
    bound_tx.effect_effect_bundle_sha256:=p_effect.effect_bundle_sha256;
    bound_debit:=(planned.t1_postings)[1];
    bound_debit.obligation_lot_observed_projection_sha256:=p_proof.observed_projection_sha256;
    bound_debit.obligation_lot_projection_receipt_sha256:=p_proof.projection_receipt_sha256;
    IF bound_tx IS DISTINCT FROM t1_transaction
       OR ARRAY[bound_debit,(planned.t1_postings)[2]] IS DISTINCT FROM t1_postings
       OR dayu_platform.encode_pg_retained_json_value_v1(planned.t1_plan,1) IS DISTINCT FROM
           dayu_platform.encode_pg_retained_json_value_v1(
               dayu_shadow_execution._buy_fill_g04_transaction_plan_v1(p_fill,t1_transaction,t1_postings),1) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN NEXT;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._plan_buy_fill_t1_detached_v1(dayu_platform.execution_effect_bundles,
    dayu_platform.shadow_fills,dayu_platform.shadow_position_lots) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._bind_buy_fill_t1_detached_v1(uuid,dayu_platform.execution_effect_bundles,
    dayu_platform.shadow_fills,dayu_platform.shadow_position_lots,dayu_platform.execution_effect_bundles,
    dayu_platform.shadow_fills,dayu_platform.shadow_position_lots,dayu_platform.shadow_projection_receipts)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._plan_buy_fill_t1_detached_v1(dayu_platform.execution_effect_bundles,
    dayu_platform.shadow_fills,dayu_platform.shadow_position_lots),
    dayu_shadow_execution._bind_buy_fill_t1_detached_v1(uuid,dayu_platform.execution_effect_bundles,
        dayu_platform.shadow_fills,dayu_platform.shadow_position_lots,dayu_platform.execution_effect_bundles,
        dayu_platform.shadow_fills,dayu_platform.shadow_position_lots,dayu_platform.shadow_projection_receipts)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
