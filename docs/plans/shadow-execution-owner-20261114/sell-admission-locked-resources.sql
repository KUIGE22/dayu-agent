-- 卖出准入锁后资源计划。原执行 owner 提供已经认证的请求、市场前像和基准所选账户/批次收据。
-- 这一阶段只读和加锁，供同一事务的原 O28 消费。计划不是订单、预留或账本提交。
CREATE FUNCTION dayu_shadow_execution._plan_locked_sell_admission_resources_v1(
    p_tenant uuid,p_risk_id uuid,p_risk_sha character,p_parent_key character,
    p_head_ordinal bigint,p_head_root character,p_head_sha character,
    p_cash_account uuid,p_lot_receipt uuid,p_lot_receipt_version bigint,p_lot_receipt_sha character
) RETURNS TABLE (
    risk dayu_platform.risk_verdicts,
    portfolio_before dayu_platform.shadow_portfolios,
    cash_before dayu_platform.shadow_cash_accounts,
    lot_before dayu_platform.shadow_position_lots,
    lot_receipt dayu_platform.shadow_projection_receipts,
    execution_window_id uuid,
    order_quantity numeric,
    highest_notional_minor numeric,
    fee_cash_required_minor numeric,
    members jsonb,
    plan_bytes bytea,
    plan_sha256 character
)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    source record;
    policy dayu_platform.quant_policy_snapshots%ROWTYPE;
    authority dayu_platform.shadow_projection_receipts%ROWTYPE;
    projection json;
    settled_total numeric;
    price_minor numeric;
    scaled_upper_price numeric;
    upper_price_minor numeric;
    maximum constant numeric:=1e38::numeric;
    invalid constant text:='SHADOW_SELL_ADMISSION_SOURCE_INVALID';
BEGIN
    IF p_tenant IS NULL OR current_setting('app.tenant_id',true) IS DISTINCT FROM p_tenant::text
        OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'read committed' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='SHADOW_SELL_ADMISSION_REQUIRES_READ_COMMITTED';
    END IF;
    IF (p_risk_id IS NOT NULL AND p_cash_account IS NOT NULL AND p_lot_receipt IS NOT NULL
        AND p_lot_receipt_version>0 AND p_head_ordinal>=0
        AND p_risk_sha::text COLLATE "C"~'^[0-9a-f]{64}$'
        AND p_lot_receipt_sha::text COLLATE "C"~'^[0-9a-f]{64}$'
        AND p_parent_key::text COLLATE "C"~'^[0-9a-f]{64}$'
        AND p_head_root::text COLLATE "C"~'^[0-9a-f]{64}$'
        AND p_head_sha::text COLLATE "C"~'^[0-9a-f]{64}$') IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT v AS verdict,q AS policy,b.reference_price_minor,b.line_sha256 AS baseline_line_sha256,s.execution_window_id
    INTO STRICT source
    FROM dayu_platform.risk_verdicts v
    JOIN dayu_platform.trade_proposal_lines l USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,
        arm_id,arm_code,portfolio_id,portfolio_version,portfolio_sha256,
        proposal_id,proposal_version,proposal_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id,
        baseline_allocation_batch_id,baseline_version,baseline_sha256,baseline_line_ordinal,baseline_line_sha256,
        treatment_line_id,treatment_line_version,treatment_line_sha256
    )
    JOIN dayu_platform.trade_proposals p USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,
        arm_id,arm_code,portfolio_id,portfolio_version,portfolio_sha256,
        proposal_id,proposal_version,proposal_sha256,baseline_allocation_batch_id,baseline_version,baseline_sha256
    )
    JOIN dayu_platform.quant_decision_slots s USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,decision_batch_id,
        decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id,arm_id,arm_code
    )
    JOIN dayu_platform.baseline_allocation_batches a USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,decision_batch_id,
        decision_batch_version,decision_batch_sha256,arm_id,arm_code,portfolio_id,portfolio_version,portfolio_sha256,
        baseline_allocation_batch_id,baseline_version,baseline_sha256
    )
    JOIN dayu_platform.baseline_allocation_lines b ON
        (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,b.decision_batch_id,
         b.decision_batch_version,b.decision_batch_sha256,b.arm_id,b.arm_code,b.portfolio_id,b.portfolio_version,b.portfolio_sha256,
         b.baseline_allocation_batch_id,b.baseline_version,b.baseline_sha256,b.unit_id,b.unit_version,b.unit_sha256,
         b.candidate_id,b.security_id,b.line_ordinal,b.line_sha256)
        =(l.tenant_id,l.experiment_id,l.experiment_version,l.experiment_config_sha256,l.decision_batch_id,
          l.decision_batch_version,l.decision_batch_sha256,l.arm_id,l.arm_code,l.portfolio_id,l.portfolio_version,l.portfolio_sha256,
          l.baseline_allocation_batch_id,l.baseline_version,l.baseline_sha256,l.unit_id,l.unit_version,l.unit_sha256,
          l.candidate_id,l.security_id,l.baseline_line_ordinal,l.baseline_line_sha256)
    JOIN dayu_platform.quant_experiments e ON
        (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,
         e.policy_snapshot_id,e.policy_snapshot_version,e.policy_snapshot_sha256)
        =(a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,
          a.policy_snapshot_id,a.policy_snapshot_version,a.policy_snapshot_sha256)
    JOIN dayu_platform.quant_policy_snapshots q ON (q.tenant_id,q.policy_snapshot_id,q.policy_snapshot_version,q.policy_snapshot_sha256)
        =(a.tenant_id,a.policy_snapshot_id,a.policy_snapshot_version,a.policy_snapshot_sha256)
    WHERE (v.tenant_id,v.risk_verdict_id,v.verdict_sha256)=(p_tenant,p_risk_id,p_risk_sha)
      AND (v.proposal_line_ordinal,v.proposal_line_sha256)=(l.line_ordinal,l.line_sha256)
      AND p.state='SEALED' AND p.row_version=1 AND p.sealed_at IS NOT NULL
      AND p.expected_line_count=1 AND l.line_ordinal=0 AND l.line_disposition='ACTIONABLE'
      AND NOT EXISTS (SELECT 1 FROM dayu_platform.trade_proposal_lines other
          WHERE (other.tenant_id,other.proposal_id,other.proposal_version)=(p.tenant_id,p.proposal_id,p.proposal_version)
            AND other.line_ordinal<>l.line_ordinal)
      AND a.state='SEALED' AND a.row_version=1 AND a.sealed_at IS NOT NULL
      AND q.state='SEALED' AND v.verdict='ACCEPT'
      AND v.current_quantity=l.current_quantity AND v.current_quantity=b.current_quantity
      AND v.accepted_target_quantity=l.proposed_target_quantity AND v.accepted_target_quantity>=0
      AND v.accepted_delta_quantity=v.accepted_target_quantity-v.current_quantity AND v.accepted_delta_quantity<0
      AND v.lot_size=b.lot_size AND v.lot_size>0 AND mod(-v.accepted_delta_quantity,v.lot_size)=0;
    risk:=source.verdict;
    policy:=source.policy;
    execution_window_id:=source.execution_window_id;
    order_quantity:=-risk.accepted_delta_quantity;

    -- 与原 O28 一致先锁组合，再锁费用账户，最后按主键锁同证券全部持仓。
    SELECT p.* INTO STRICT portfolio_before FROM dayu_platform.shadow_portfolios p
    WHERE (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,p.arm_id,p.arm_code,
           p.portfolio_id,p.portfolio_version,p.portfolio_sha256)
        =(risk.tenant_id,risk.experiment_id,risk.experiment_version,risk.experiment_config_sha256,risk.arm_id,risk.arm_code,
          risk.portfolio_id,risk.portfolio_version,risk.portfolio_sha256) FOR UPDATE OF p;
    IF (portfolio_before.head_economic_commit_ordinal,portfolio_before.head_economic_manifest_root_sha256,
        portfolio_before.head_economic_commit_sha256,portfolio_before.state,portfolio_before.base_currency)
        IS DISTINCT FROM (p_head_ordinal,p_head_root,p_head_sha,'OPEN',policy.currency) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_SELL_ADMISSION_HEAD_STALE';
    END IF;
    SELECT a.* INTO STRICT authority FROM dayu_platform.shadow_projection_receipts a
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,a.arm_id,a.arm_code,
           a.portfolio_id,a.portfolio_version,a.portfolio_sha256,a.subject_kind,
           a.authority_commit_ordinal,a.authority_manifest_root_sha256,a.authority_commit_sha256)
        =(p_tenant,risk.experiment_id,risk.experiment_version,risk.experiment_config_sha256,risk.arm_id,risk.arm_code,
          risk.portfolio_id,risk.portfolio_version,risk.portfolio_sha256,'ECONOMIC_COMMIT',p_head_ordinal,p_head_root,p_head_sha);
    IF (authority.economic_commit_ordinal,authority.economic_manifest_root_sha256,authority.economic_commit_sha256,
        authority.projection_receipt_sha256)
        IS DISTINCT FROM (p_head_ordinal,p_head_root,p_head_sha,dayu_platform._economic_hash_v1_internal(
            'DAYU_SHADOW_PROJECTION_RECEIPT_V1',
            convert_to(dayu_platform._economic_q074_hash_json_v1_internal(authority),'UTF8'))) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_SELL_ADMISSION_HEAD_STALE';
    END IF;
    SELECT c.* INTO STRICT cash_before FROM dayu_platform.shadow_cash_accounts c
    WHERE (c.tenant_id,c.portfolio_id,c.portfolio_version,c.portfolio_sha256,c.cash_account_id,c.currency)
        =(p_tenant,risk.portfolio_id,risk.portfolio_version,risk.portfolio_sha256,p_cash_account,policy.currency)
    FOR UPDATE OF c;
    PERFORM l.lot_id FROM dayu_platform.shadow_position_lots l
    WHERE (l.tenant_id,l.portfolio_id,l.portfolio_version,l.portfolio_sha256,l.security_id)
        =(p_tenant,risk.portfolio_id,risk.portfolio_version,risk.portfolio_sha256,risk.security_id)
    ORDER BY l.lot_id FOR UPDATE OF l;

    SELECT r.* INTO lot_receipt FROM dayu_platform.shadow_projection_receipts r
    WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,r.arm_id,r.arm_code,
           r.portfolio_id,r.portfolio_version,r.portfolio_sha256,
           r.projection_receipt_id,r.projection_receipt_version,r.projection_receipt_sha256,r.subject_kind,r.lot_security_id)
        =(p_tenant,risk.experiment_id,risk.experiment_version,risk.experiment_config_sha256,risk.arm_id,risk.arm_code,
          risk.portfolio_id,risk.portfolio_version,risk.portfolio_sha256,
          p_lot_receipt,p_lot_receipt_version,p_lot_receipt_sha,'LOT',risk.security_id)
      AND r.economic_commit_ordinal<=authority.economic_commit_ordinal
      AND r.projection_receipt_sha256=dayu_platform._economic_hash_v1_internal('DAYU_SHADOW_PROJECTION_RECEIPT_V1',
          convert_to(dayu_platform._economic_q074_hash_json_v1_internal(r),'UTF8'))
      AND EXISTS (SELECT 1 FROM dayu_platform.shadow_projection_receipts a
          WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,a.arm_id,a.arm_code,
                 a.portfolio_id,a.portfolio_version,a.portfolio_sha256,a.subject_kind,
                 a.authority_commit_ordinal,a.authority_manifest_root_sha256,a.authority_commit_sha256,
                 a.economic_operation_key_sha256,a.created_at)
              =(r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,r.arm_id,r.arm_code,
                r.portfolio_id,r.portfolio_version,r.portfolio_sha256,'ECONOMIC_COMMIT',
                r.economic_commit_ordinal,r.economic_manifest_root_sha256,r.economic_commit_sha256,
                r.economic_operation_key_sha256,r.created_at)
            AND (a.economic_commit_ordinal,a.economic_manifest_root_sha256,a.economic_commit_sha256)
                =(r.economic_commit_ordinal,r.economic_manifest_root_sha256,r.economic_commit_sha256)
            AND a.projection_receipt_sha256=dayu_platform._economic_hash_v1_internal('DAYU_SHADOW_PROJECTION_RECEIPT_V1',
                convert_to(dayu_platform._economic_q074_hash_json_v1_internal(a),'UTF8')));
    SELECT l.* INTO lot_before FROM dayu_platform.shadow_position_lots l
    WHERE (l.tenant_id,l.portfolio_id,l.portfolio_version,l.portfolio_sha256,l.security_id,l.lot_id,l.lot_creation_sha256,
           l.row_version,l.projection_sha256,l.currency)
        =(p_tenant,risk.portfolio_id,risk.portfolio_version,risk.portfolio_sha256,risk.security_id,
          lot_receipt.lot_id,lot_receipt.lot_creation_sha256,lot_receipt.observed_row_version,lot_receipt.observed_projection_sha256,
          policy.currency);
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_SELL_ADMISSION_LOT_STALE';
    END IF;
    -- 卖出容量取基准已结算数量，所选批次还要扣掉现有数量预留。
    SELECT sum(l.settled_quantity) INTO settled_total FROM dayu_platform.shadow_position_lots l
    WHERE (l.tenant_id,l.portfolio_id,l.portfolio_version,l.portfolio_sha256,l.security_id,l.currency)
        =(p_tenant,risk.portfolio_id,risk.portfolio_version,risk.portfolio_sha256,risk.security_id,policy.currency);
    IF (lot_before.settled_quantity-lot_before.reserved_quantity>=order_quantity
        AND settled_total=risk.current_quantity AND order_quantity<maximum) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_SELL_ADMISSION_QUANTITY_UNAVAILABLE';
    END IF;

    -- 使用 Q23 的冻结参考价和原费用前像，费用从既有现金账户独立计算及校验。
    projection:=dayu_platform.fee_policy_projection_json_v1(policy)::json;
    price_minor:=source.reference_price_minor;
    scaled_upper_price:=price_minor*(1000000+(projection->>'slippage_ppm')::numeric);
    upper_price_minor:=div(scaled_upper_price,1000000)+(mod(scaled_upper_price,1000000)<>0)::integer;
    highest_notional_minor:=order_quantity*upper_price_minor;
    IF (price_minor>0 AND price_minor=trunc(price_minor) AND highest_notional_minor>0
        AND highest_notional_minor<maximum) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    fee_cash_required_minor:=dayu_platform.fee_cumulative_v1(policy,'SELL',order_quantity,highest_notional_minor);
    IF (cash_before.balance_minor-cash_before.reserved_minor>=fee_cash_required_minor) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_SELL_ADMISSION_FEE_CASH_UNAVAILABLE';
    END IF;
    SELECT jsonb_agg(to_jsonb(m) ORDER BY m.membership_ordinal) INTO members
    FROM dayu_shadow_execution._plan_sell_admission_members_v1(
        risk,execution_window_id,p_parent_key,cash_before,lot_before,order_quantity,fee_cash_required_minor) m;
    plan_bytes:=dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
        'DAYU_STAGED_SELL_ADMISSION_RESOURCES_V1',p_parent_key,risk.risk_verdict_id,risk.verdict_sha256,
        source.baseline_line_sha256,policy.policy_snapshot_id,policy.policy_snapshot_version,policy.policy_snapshot_sha256,
        policy.fee_tax_slippage_sha256,execution_window_id,p_head_ordinal,p_head_root,p_head_sha,
        cash_before.cash_account_id,cash_before.row_version,cash_before.projection_sha256,
        lot_receipt.projection_receipt_id,lot_receipt.projection_receipt_version,lot_receipt.projection_receipt_sha256,
        order_quantity::text,price_minor::text,highest_notional_minor::text,fee_cash_required_minor::text,members),1);
    plan_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_STAGED_SELL_ADMISSION_RESOURCES_V1',plan_bytes);
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
WHEN deadlock_detected OR serialization_failure THEN
    RAISE EXCEPTION USING ERRCODE='40001',MESSAGE='SHADOW_SELL_ADMISSION_RETRY';
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._plan_locked_sell_admission_resources_v1(
    uuid,uuid,character,character,bigint,character,character,uuid,uuid,bigint,character
) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._plan_locked_sell_admission_resources_v1(
    uuid,uuid,character,character,bigint,character,character,uuid,uuid,bigint,character
) FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
GRANT SELECT ON dayu_platform.risk_verdicts,dayu_platform.quant_policy_snapshots,dayu_platform.shadow_projection_receipts,
    dayu_platform.shadow_portfolios,dayu_platform.shadow_cash_accounts,dayu_platform.shadow_position_lots
    TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
    decision_batch_id,decision_batch_version,decision_batch_sha256,arm_id,arm_code,portfolio_id,portfolio_version,
    portfolio_sha256,proposal_id,proposal_version,proposal_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id,
    baseline_allocation_batch_id,baseline_version,baseline_sha256,baseline_line_ordinal,baseline_line_sha256,
    treatment_line_id,treatment_line_version,treatment_line_sha256,line_ordinal,line_sha256,line_disposition,current_quantity,
    proposed_target_quantity) ON dayu_platform.trade_proposal_lines TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
    decision_batch_id,decision_batch_version,decision_batch_sha256,arm_id,arm_code,portfolio_id,portfolio_version,
    portfolio_sha256,proposal_id,proposal_version,proposal_sha256,baseline_allocation_batch_id,baseline_version,baseline_sha256,
    state,row_version,sealed_at,expected_line_count) ON dayu_platform.trade_proposals TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,experiment_id,experiment_version,experiment_config_sha256,decision_batch_id,
    decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id,arm_id,arm_code,
    execution_window_id) ON dayu_platform.quant_decision_slots TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,experiment_id,experiment_version,experiment_config_sha256,decision_batch_id,
    decision_batch_version,decision_batch_sha256,arm_id,arm_code,portfolio_id,portfolio_version,portfolio_sha256,
    baseline_allocation_batch_id,baseline_version,baseline_sha256,policy_snapshot_id,policy_snapshot_version,
    policy_snapshot_sha256,state,row_version,sealed_at)
    ON dayu_platform.baseline_allocation_batches TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,experiment_id,experiment_version,experiment_config_sha256,decision_batch_id,
    decision_batch_version,decision_batch_sha256,arm_id,arm_code,portfolio_id,portfolio_version,portfolio_sha256,
    baseline_allocation_batch_id,baseline_version,baseline_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id,
    line_ordinal,line_sha256,current_quantity,lot_size,reference_price_minor)
    ON dayu_platform.baseline_allocation_lines TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,experiment_id,experiment_version,experiment_config_sha256,policy_snapshot_id,policy_snapshot_version,
    policy_snapshot_sha256) ON dayu_platform.quant_experiments TO dayu_platform_function_owner;
GRANT UPDATE (row_version) ON dayu_platform.shadow_portfolios,dayu_platform.shadow_cash_accounts,
    dayu_platform.shadow_position_lots TO dayu_platform_function_owner;
