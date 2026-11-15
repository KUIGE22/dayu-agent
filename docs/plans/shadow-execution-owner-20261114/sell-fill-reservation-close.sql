-- 只验证首笔全量 SELL 的正费用预留关闭投影。原 Q18 触发器和写权限不变。
-- 调用方先锁定 Q15/Q16/Q18/Q44，持久化当前 Q66/Q45/Q46/Q47/Q19/Q20，再在同一事务调用断言。
CREATE FUNCTION dayu_shadow_execution._project_sell_fee_fill_reservation_close_v1(
    p_effect dayu_platform.execution_effect_bundles,
    p_before dayu_platform.shadow_reservations,
    p_fee dayu_platform.shadow_fee_accruals
) RETURNS dayu_platform.shadow_reservations
LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    subject_scope jsonb:=dayu_shadow_execution._buy_fill_effect_identity_v1(p_effect)
        -ARRAY['effect_kind','effect_ordinal','execution_effect_bundle_id','effect_bundle_version'];
    after_row dayu_platform.shadow_reservations;
    invalid constant text:='SHADOW_SELL_FILL_RESERVATION_CLOSE_INVALID';
BEGIN
    IF (NOT EXISTS (SELECT 1 FROM jsonb_each(subject_scope) s WHERE s.value='null'::jsonb)
        AND to_jsonb(p_before)@>subject_scope AND to_jsonb(p_fee)@>subject_scope
        AND (p_effect.effect_kind,p_effect.effect_ordinal,p_effect.effect_bundle_version)=('FILL',0,1)
        AND p_effect.effect_bundle_sha256 COLLATE "C"~'^[0-9a-f]{64}$'
        AND (p_fee.bundle_effect_kind,p_fee.bundle_effect_ordinal,p_fee.execution_effect_bundle_id,
             p_fee.effect_bundle_version,p_fee.effect_bundle_sha256,p_fee.fill_ordinal,p_fee.fee_ordinal,p_fee.occurred_at)
            =('FILL',0,p_effect.execution_effect_bundle_id,1,p_effect.effect_bundle_sha256,0,0,p_effect.created_at)
        AND p_fee.fee_sha256 COLLATE "C"~'^[0-9a-f]{64}$'
        AND p_fee.cumulative_fee_minor=p_fee.incremental_fee_minor
        AND (p_before.reservation_purpose,p_before.resource_kind,p_before.state,p_before.row_version)
            =('SELL_FEE_CASH_CEILING','CASH','HELD',1)
        AND p_before.reservation_id IS NOT NULL AND p_before.cash_account_id IS NOT NULL
        AND p_before.cash_currency COLLATE "C"~'^[A-Z]{3}$'
        AND num_nonnulls(p_before.position_lot_id,p_before.position_security_id,p_before.position_lot_creation_sha256)=0
        AND (p_before.created_effect_kind,p_before.created_effect_ordinal,p_before.created_effect_bundle_version)
            =('ADMISSION',0,1)
        AND (p_before.last_effect_kind,p_before.last_effect_ordinal,p_before.last_effect_bundle_id,
             p_before.last_effect_bundle_version,p_before.last_effect_bundle_sha256)
            =(p_before.created_effect_kind,p_before.created_effect_ordinal,p_before.created_effect_bundle_id,
              p_before.created_effect_bundle_version,p_before.created_effect_bundle_sha256)
        AND p_before.filled_amount=0 AND p_before.released_amount=0 AND p_before.closed_at IS NULL
        AND p_before.remaining_amount=p_before.initial_amount AND p_before.initial_amount>0
        AND p_before.initial_amount<1e26::numeric
        -- 原费用按非负项向上取整。首笔全量在实际和上限名义金额均为正时，零费用也使准入上限为零。
        AND p_fee.incremental_fee_minor>0 AND p_fee.incremental_fee_minor<p_before.remaining_amount
        AND isfinite(p_effect.created_at) AND p_effect.created_at>=p_before.created_at
        AND p_before IS NOT DISTINCT FROM dayu_shadow_execution._seal_sell_admission_reservation_v1(p_before))
       IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    after_row:=jsonb_populate_record(p_before,dayu_shadow_execution._buy_fill_transition_last_fx_v1(p_effect)
        ||jsonb_build_object('filled_amount',p_fee.incremental_fee_minor,
            'released_amount',p_before.remaining_amount-p_fee.incremental_fee_minor,
            'remaining_amount',0,'state','RELEASED','closed_at',p_effect.created_at,
            'row_version',p_before.row_version+1));
    after_row.projection_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_FILL_RESERVATION_FULL_PROJECTION_V1',
        convert_to(dayu_platform._economic_q018_hash_json_v1_internal(after_row),'UTF8'));
    RETURN after_row;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._assert_sell_fee_fill_reservation_close_v1(
    p_effect dayu_platform.execution_effect_bundles,
    p_before dayu_platform.shadow_reservations,
    p_after dayu_platform.shadow_reservations
) RETURNS void
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    identity jsonb:=dayu_shadow_execution._buy_fill_effect_identity_v1(p_effect);
    scope jsonb:=dayu_shadow_execution._buy_fill_effect_scope_v1(identity);
    effect dayu_platform.execution_effect_bundles%ROWTYPE;
    fill_row dayu_platform.shadow_fills%ROWTYPE;
    fee_row dayu_platform.shadow_fee_accruals%ROWTYPE;
    order_row dayu_platform.shadow_orders%ROWTYPE;
    reservation dayu_platform.shadow_reservations%ROWTYPE;
    cash dayu_platform.shadow_cash_accounts%ROWTYPE;
    policy dayu_platform.quant_policy_snapshots%ROWTYPE;
    member dayu_platform.shadow_admission_reservation_memberships%ROWTYPE;
    anchor dayu_platform.shadow_projection_receipts%ROWTYPE;
    manifest jsonb;
    plan json;
    release_plan jsonb;
    delta jsonb;
    cash_change jsonb;
    invalid constant text:='SHADOW_SELL_FILL_RESERVATION_CLOSE_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR pg_my_temp_schema()<>0
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR current_setting('app.tenant_id',true) IS DISTINCT FROM p_before.tenant_id::text THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;

    SELECT e.* INTO STRICT effect FROM dayu_platform.execution_effect_bundles e
    WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256)
        =(p_effect.tenant_id,p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version,p_effect.effect_bundle_sha256);
    SELECT r.* INTO STRICT reservation FROM dayu_platform.shadow_reservations r
    WHERE (r.tenant_id,r.reservation_id)=(p_before.tenant_id,p_before.reservation_id);
    IF effect IS DISTINCT FROM p_effect OR reservation IS DISTINCT FROM p_before
       OR effect.effect_bundle_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
           'DAYU_EFFECT_BUNDLE_SOURCE_V1',convert_to(dayu_platform._economic_q066_hash_json_v1_internal(effect),'UTF8'))
       OR (effect.effect_kind,effect.expected_fill_count,effect.expected_fee_accrual_count,effect.expected_reservation_delta_count)
            IS DISTINCT FROM ('FILL',1,1,2) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- 状态只能匹配仍待发布的下一笔经济操作。历史匹配不能再次关闭预留。
    SELECT a.* INTO STRICT anchor FROM dayu_platform.shadow_projection_receipts a
    JOIN dayu_platform.shadow_portfolios p USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,arm_id,arm_code,
        portfolio_id,portfolio_version,portfolio_sha256)
    WHERE a.tenant_id=effect.tenant_id AND a.portfolio_id=effect.portfolio_id AND to_jsonb(a)@>scope
      AND (a.subject_kind,a.economic_operation_kind,a.economic_operation_key_sha256,
           a.authority_commit_ordinal,a.authority_manifest_root_sha256,a.authority_commit_sha256)
          =('ECONOMIC_COMMIT','FILL',effect.effect_key_sha256,effect.economic_commit_ordinal,
            effect.economic_manifest_root_sha256,effect.economic_commit_sha256)
      AND (p.head_economic_commit_ordinal,p.head_economic_manifest_root_sha256,p.head_economic_commit_sha256)
          =(a.prior_commit_ordinal,a.prior_manifest_root_sha256,a.prior_commit_sha256)
      AND a.authority_commit_ordinal=a.prior_commit_ordinal+1 AND p.state='OPEN'
      AND a.created_at=effect.created_at;
    IF anchor.projection_receipt_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
        'DAYU_SHADOW_PROJECTION_RECEIPT_V1',convert_to(dayu_platform._economic_q074_hash_json_v1_internal(anchor),'UTF8'))
    THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;

    SELECT f.* INTO STRICT fill_row FROM dayu_platform.shadow_fills f
    WHERE (f.tenant_id,f.execution_effect_bundle_id,f.effect_bundle_version,f.effect_bundle_sha256)
        =(effect.tenant_id,effect.execution_effect_bundle_id,effect.effect_bundle_version,effect.effect_bundle_sha256)
      AND f.fill_ordinal=0 AND f.fill_side='SELL' AND f.occurred_at=effect.created_at;
    SELECT f.* INTO STRICT fee_row FROM dayu_platform.shadow_fee_accruals f
    WHERE (f.tenant_id,f.execution_effect_bundle_id,f.effect_bundle_version,f.effect_bundle_sha256,
           f.order_id,f.order_version,f.order_sha256,f.fill_id,f.fill_ordinal,f.fill_sha256,f.fee_ordinal)
        =(effect.tenant_id,effect.execution_effect_bundle_id,effect.effect_bundle_version,effect.effect_bundle_sha256,
          fill_row.order_id,fill_row.order_version,fill_row.order_sha256,fill_row.fill_id,0,fill_row.fill_sha256,0);
    SELECT o.* INTO STRICT order_row FROM dayu_platform.shadow_orders o
    WHERE (o.tenant_id,o.order_id,o.order_version,o.order_sha256)
        =(fill_row.tenant_id,fill_row.order_id,fill_row.order_version,fill_row.order_sha256)
      AND (o.side,o.state,o.row_version,o.ordered_quantity,o.filled_quantity,o.closed_at)
          =('SELL','FILLED',3,fill_row.quantity,fill_row.quantity,effect.created_at)
      AND to_jsonb(o)@>dayu_shadow_execution._buy_fill_transition_last_fx_v1(effect);
    SELECT m.* INTO STRICT member FROM dayu_platform.shadow_admission_reservation_memberships m
    WHERE (m.tenant_id,m.admission_id,m.admission_effect_key_sha256,m.reservation_manifest_root_sha256,m.membership_ordinal)
        =(order_row.tenant_id,order_row.admission_id,order_row.admission_effect_key_sha256,
          order_row.admission_reservation_manifest_root_sha256,1)
      AND (m.reservation_id,m.reservation_effect_key_sha256,m.reservation_purpose,m.reservation_resource_kind,
           m.reservation_resource_identity_sha256,m.reservation_creation_sha256,m.reservation_observed_row_version,
           m.reservation_observed_projection_sha256,m.reservation_cash_account_id,m.reservation_cash_currency,m.required_amount)
          =(p_before.reservation_id,p_before.effect_key_sha256,p_before.reservation_purpose,p_before.resource_kind,
            p_before.resource_identity_sha256,p_before.reservation_creation_sha256,p_before.row_version,
            p_before.projection_sha256,p_before.cash_account_id,p_before.cash_currency,p_before.initial_amount);
    SELECT q.* INTO STRICT policy FROM dayu_platform.quant_experiment_units u
    JOIN dayu_platform.quant_policy_snapshots q USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,u.decision_batch_id,
           u.decision_batch_version,u.decision_batch_sha256,u.unit_id,u.unit_version,u.unit_sha256,u.candidate_id,u.security_id)
        =(effect.tenant_id,effect.experiment_id,effect.experiment_version,effect.experiment_config_sha256,effect.decision_batch_id,
          effect.decision_batch_version,effect.decision_batch_sha256,effect.unit_id,effect.unit_version,effect.unit_sha256,
          effect.candidate_id,effect.security_id)
      AND q.state='SEALED' AND q.currency=p_before.cash_currency;
    SELECT c.* INTO STRICT cash FROM dayu_platform.shadow_cash_accounts c
    WHERE (c.tenant_id,c.cash_account_id,c.currency)=(p_before.tenant_id,p_before.cash_account_id,p_before.cash_currency)
      AND to_jsonb(c)@>scope;
    IF (member.member_sha256=dayu_shadow_execution._buy_admission_member_hash_v1(member)
        AND (SELECT count(*) FROM dayu_platform.shadow_fills f
            WHERE (f.tenant_id,f.order_id,f.order_version,f.order_sha256)
                =(order_row.tenant_id,order_row.order_id,order_row.order_version,order_row.order_sha256))=1
        AND fee_row.fee_policy_sha256=policy.fee_tax_slippage_sha256
        AND fee_row.fee_sha256=dayu_platform.fee_leaf_sha256_v1(fee_row,fill_row,policy)
        AND fee_row.cumulative_notional_minor=fill_row.notional_minor
        AND fee_row.incremental_fee_minor=dayu_platform.fee_cumulative_v1(policy,'SELL',fill_row.quantity,fill_row.notional_minor)
            -dayu_platform.fee_cumulative_v1(policy,'SELL',0,0)
        AND p_after IS NOT DISTINCT FROM dayu_shadow_execution._project_sell_fee_fill_reservation_close_v1(effect,reservation,fee_row)
        AND cash.balance_minor>=cash.reserved_minor AND cash.reserved_minor>=reservation.remaining_amount) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- G04 独立查分录和成员前缀，重算实际金额和清单。这里再绑定其 OLD/NEW 版本和关闭时间。
    plan:=dayu_platform._ledger_effect_operation_v2(effect.tenant_id,effect.execution_effect_bundle_id,effect.effect_bundle_version);
    manifest:=dayu_platform.parse_pg_retained_canonical_document_v1(effect.child_manifest_bytes)::jsonb;
    SELECT d->'detail'->'delta' INTO STRICT delta
    FROM jsonb_array_elements(manifest->'families'->'reservation_deltas') s(d)
    WHERE d->'identity'->>'reservation_id'=reservation.reservation_id::text;
    SELECT c->'detail' INTO STRICT cash_change
    FROM jsonb_array_elements(manifest->'families'->'cash_updated') s(c)
    WHERE c->'identity'->>'cash_account_id'=cash.cash_account_id::text;
    SELECT t::jsonb INTO STRICT release_plan FROM json_array_elements(plan) s(t)
    WHERE t->>'role'='RELEASE_CASH' AND t->'resource_identity'->'credit'->>'reservation_id'=reservation.reservation_id::text;
    IF (delta->>'source_kind'='FILL_SURPLUS' AND delta->'source'->'member_ordinal'=to_jsonb(member.membership_ordinal)
        AND delta->'source'->'source_child_ordinal'=to_jsonb(fill_row.fill_ordinal)
        AND delta->'before'=jsonb_build_object('state',reservation.state,'row_version',reservation.row_version,
            'filled',reservation.filled_amount::text,'released',reservation.released_amount::text,
            'remaining',reservation.remaining_amount::text,'closed_at',NULL)
        AND delta->'after'=jsonb_build_object('state',p_after.state,'row_version',p_after.row_version,
            'filled',p_after.filled_amount::text,'released',p_after.released_amount::text,
            'remaining',p_after.remaining_amount::text,'closed_at',dayu_platform.fee_timestamp_json_v1(p_after.closed_at)::jsonb)
        AND delta->>'consumed_delta'=p_after.filled_amount::text
        AND delta->>'released_delta'=p_after.released_amount::text
        AND release_plan->>'amount'=p_after.released_amount::text
        AND release_plan->'resource_identity'->'debit'->>'cash_account_id'=cash.cash_account_id::text
        AND release_plan->'resource_identity'->'credit'->>'cash_account_id'=cash.cash_account_id::text
        AND cash_change->'before_version'=to_jsonb(cash.row_version)
        AND cash_change->'after_version'=to_jsonb(cash.row_version+1)
        AND cash_change->>'before_balance_minor'=cash.balance_minor::text
        AND cash_change->>'after_balance_minor'=(cash.balance_minor+fill_row.notional_minor-p_after.filled_amount)::text
        AND cash_change->>'before_reserved_minor'=cash.reserved_minor::text
        AND cash_change->>'after_reserved_minor'=(cash.reserved_minor-reservation.remaining_amount)::text) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._project_sell_fee_fill_reservation_close_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.shadow_reservations,dayu_platform.shadow_fee_accruals
) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._assert_sell_fee_fill_reservation_close_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.shadow_reservations,dayu_platform.shadow_reservations
) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._project_sell_fee_fill_reservation_close_v1(
    dayu_platform.execution_effect_bundles,dayu_platform.shadow_reservations,dayu_platform.shadow_fee_accruals),
    dayu_shadow_execution._assert_sell_fee_fill_reservation_close_v1(
        dayu_platform.execution_effect_bundles,dayu_platform.shadow_reservations,dayu_platform.shadow_reservations)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
