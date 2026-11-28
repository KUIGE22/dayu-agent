-- O36 分阶段候选：仅批准同截点单一零费 BUY 和原生 REJECT 零交易。
DO $install$
BEGIN
    IF pg_catalog.current_setting('session_replication_role')<>'origin'
       OR 3<>(SELECT pg_catalog.count(*) FROM pg_catalog.pg_trigger t
          WHERE t.tgrelid='dayu_platform.unit_outcomes'::pg_catalog.regclass
            AND t.tgenabled='A' AND NOT t.tgisinternal
            AND (t.tgname,t.tgfoid,t.tgtype) IN (
                ('outcome_final_stage_guard_v1',
                 'dayu_platform._outcome_final_stage_guard_v1()'::pg_catalog.regprocedure,7),
                ('outcome_final_no_change_v1',
                 'dayu_shadow_execution._immutable_request_v1()'::pg_catalog.regprocedure,27),
                ('outcome_final_no_truncate_v1',
                 'dayu_shadow_execution._immutable_request_v1()'::pg_catalog.regprocedure,34))) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='UNIT_REALIZED_OUTCOME_INSTALL_CONFLICT';
    END IF;
END;
$install$;

CREATE TABLE dayu_platform.staged_unit_realized_metric_approvals_v1 (
    tenant_id uuid NOT NULL,
    experiment_id uuid NOT NULL,
    experiment_version bigint NOT NULL,
    experiment_config_sha256 char(64) NOT NULL,
    outcome_snapshot_id uuid NOT NULL,
    outcome_snapshot_version bigint NOT NULL,
    outcome_snapshot_sha256 char(64) NOT NULL,
    policy_snapshot_id uuid NOT NULL,
    policy_snapshot_version bigint NOT NULL,
    policy_snapshot_sha256 char(64) NOT NULL,
    policy_bytes_sha256 char(64) NOT NULL CHECK (policy_bytes_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    evaluation_policy_sha256 char(64) NOT NULL,
    method_bytes bytea NOT NULL,
    review_id uuid NOT NULL CHECK (review_id<>'00000000-0000-0000-0000-000000000000'::uuid),
    review_sha256 char(64) NOT NULL CHECK (review_sha256 COLLATE "C" ~ '^[0-9a-f]{64}$'),
    approved_at timestamptz NOT NULL,
    PRIMARY KEY (tenant_id,outcome_snapshot_id,outcome_snapshot_version),
    FOREIGN KEY (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256)
      REFERENCES dayu_platform.common_outcome_snapshots (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        outcome_snapshot_id,outcome_snapshot_version,outcome_snapshot_sha256),
    FOREIGN KEY (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
      REFERENCES dayu_platform.quant_policy_snapshots (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
);
ALTER TABLE dayu_platform.staged_unit_realized_metric_approvals_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_platform.staged_unit_realized_metric_approvals_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY staged_unit_realized_metric_tenant_read_v1
ON dayu_platform.staged_unit_realized_metric_approvals_v1 FOR SELECT TO dayu_platform_function_owner
USING (tenant_id::text=current_setting('app.tenant_id',true));
REVOKE ALL ON dayu_platform.staged_unit_realized_metric_approvals_v1
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_platform_function_owner;
GRANT SELECT ON dayu_platform.staged_unit_realized_metric_approvals_v1 TO dayu_platform_function_owner;

CREATE FUNCTION dayu_platform._unit_realized_metric_method_v1()
RETURNS bytea LANGUAGE sql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
    SELECT dayu_platform.encode_pg_retained_json_value_v1(json_build_object(
        'schema','investment.unit-realized-metric/v1','method','UNIT_BUY_MARK_TO_COST_PPM_V1',
        'trade_formula','trunc((terminal_mark_minor * fill_quantity - fill_notional_minor) * 1000000 / fill_notional_minor)',
        'no_trade_value_ppm',0,'trade_source','SINGLE_FULL_ZERO_FEE_BUY_SETTLED','no_trade_source','NATIVE_REJECT_ZERO_EFFECT',
        'terminal_mark_source','APPROVED_SAME_CUT_OFFICIAL_CLOSE_BASE_CURRENCY'),1)
$body$;

CREATE FUNCTION dayu_platform._validate_unit_realized_metric_approval_v1()
RETURNS trigger LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    s dayu_platform.common_outcome_snapshots%ROWTYPE;
BEGIN
    IF current_user<>session_user OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=session_user AND rolsuper)
       OR NEW.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='UNIT_REALIZED_METRIC_APPROVAL_DENIED';
    END IF;
    PERFORM 1 FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256)
      AND e.state='FROZEN' FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='UNIT_REALIZED_METRIC_APPROVAL_INVALID'; END IF;
    SELECT x.* INTO STRICT s FROM dayu_platform.common_outcome_snapshots x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
           x.outcome_snapshot_id,x.outcome_snapshot_version,x.outcome_snapshot_sha256)
        =(NEW.tenant_id,NEW.experiment_id,NEW.experiment_version,NEW.experiment_config_sha256,
          NEW.outcome_snapshot_id,NEW.outcome_snapshot_version,NEW.outcome_snapshot_sha256)
      AND x.snapshot_state='DRAFT' AND x.row_version=0 FOR UPDATE;
    NEW.approved_at:=clock_timestamp();
    IF ROW(NEW.policy_snapshot_id,NEW.policy_snapshot_version,NEW.policy_snapshot_sha256,NEW.evaluation_policy_sha256)
       IS DISTINCT FROM ROW(s.policy_snapshot_id,s.policy_snapshot_version,s.policy_snapshot_sha256,s.evaluation_policy_sha256)
       OR NEW.method_bytes IS DISTINCT FROM dayu_platform._unit_realized_metric_method_v1()
       OR NOT EXISTS (
           SELECT 1 FROM dayu_platform.quant_policy_snapshots p
           WHERE (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
               =(s.tenant_id,s.policy_snapshot_id,s.policy_snapshot_version,s.policy_snapshot_sha256)
             AND p.state='SEALED' AND isfinite(p.sealed_at) AND p.sealed_at<=NEW.approved_at
             AND encode(sha256(p.policy_bytes),'hex')=NEW.policy_bytes_sha256::text
       ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='UNIT_REALIZED_METRIC_APPROVAL_INVALID';
    END IF;
    RETURN NEW;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='UNIT_REALIZED_METRIC_APPROVAL_REQUIRES_DRAFT';
END;
$body$;

CREATE TRIGGER staged_unit_realized_metric_validate_v1 BEFORE INSERT
ON dayu_platform.staged_unit_realized_metric_approvals_v1 FOR EACH ROW
EXECUTE FUNCTION dayu_platform._validate_unit_realized_metric_approval_v1();
CREATE TRIGGER staged_unit_realized_metric_no_change_v1 BEFORE UPDATE OR DELETE
ON dayu_platform.staged_unit_realized_metric_approvals_v1 FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER staged_unit_realized_metric_no_truncate_v1 BEFORE TRUNCATE
ON dayu_platform.staged_unit_realized_metric_approvals_v1 FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.staged_unit_realized_metric_approvals_v1 ENABLE ALWAYS TRIGGER staged_unit_realized_metric_validate_v1;
ALTER TABLE dayu_platform.staged_unit_realized_metric_approvals_v1 ENABLE ALWAYS TRIGGER staged_unit_realized_metric_no_change_v1;
ALTER TABLE dayu_platform.staged_unit_realized_metric_approvals_v1 ENABLE ALWAYS TRIGGER staged_unit_realized_metric_no_truncate_v1;

CREATE FUNCTION dayu_platform._unit_realized_buy_source_v1(
    p_cut dayu_platform.common_outcome_ledger_cuts,
    p_observation dayu_platform.unit_arm_checkpoint_observation_receipts,
    p_policy dayu_platform.quant_policy_snapshots,p_mark_minor numeric,p_end timestamptz
) RETURNS TABLE(metric_ppm integer,source_frame jsonb)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    settlement_anchor dayu_platform.shadow_projection_receipts%ROWTYPE;
    fill_anchor dayu_platform.shadow_projection_receipts%ROWTYPE;
    f dayu_platform.shadow_fills%ROWTYPE;
    trade_order dayu_platform.shadow_orders%ROWTYPE;
    event dayu_platform.shadow_order_events%ROWTYPE;
    fx dayu_platform.execution_effect_bundles%ROWTYPE;
    sx dayu_platform.execution_effect_bundles%ROWTYPE;
    o dayu_platform.shadow_settlement_obligations%ROWTYPE;
    fee dayu_platform.shadow_fee_accruals%ROWTYPE;
    checked dayu_platform.unit_arm_checkpoint_observation_receipts%ROWTYPE;
    ledger dayu_platform.shadow_ledger_transactions[];
    metric numeric;
    invalid constant text:='UNIT_REALIZED_BUY_SOURCE_INVALID';
BEGIN
    checked:=dayu_shadow_execution._observe_settled_checkpoint_at_cut_v1(
        p_cut.tenant_id,p_cut.outcome_snapshot_id,p_cut.outcome_snapshot_version,p_cut.outcome_snapshot_sha256,
        p_cut.ledger_cut_sha256,p_observation.checkpoint_id,p_observation.checkpoint_version);
    IF checked IS DISTINCT FROM p_observation THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    SELECT x.* INTO STRICT sx FROM dayu_platform.execution_effect_bundles x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
           x.arm_id,x.arm_code,x.portfolio_id,x.portfolio_version,x.portfolio_sha256,
           x.decision_batch_id,x.decision_batch_version,x.decision_batch_sha256,x.unit_id,x.unit_version,
           x.unit_sha256,x.candidate_id,x.security_id,x.execution_window_id)
        =(p_observation.tenant_id,p_observation.experiment_id,p_observation.experiment_version,p_observation.experiment_config_sha256,
          p_observation.arm_id,p_observation.arm_code,p_observation.portfolio_id,p_observation.portfolio_version,p_observation.portfolio_sha256,
          p_observation.decision_batch_id,p_observation.decision_batch_version,p_observation.decision_batch_sha256,
          p_observation.unit_id,p_observation.unit_version,p_observation.unit_sha256,
          p_observation.candidate_id,p_observation.security_id,p_observation.execution_window_id)
      AND x.effect_kind='SETTLEMENT'
      AND (x.economic_commit_ordinal,x.economic_manifest_root_sha256,x.economic_commit_sha256)
        =(p_cut.economic_commit_ordinal,p_cut.economic_manifest_root_sha256,p_cut.economic_commit_sha256)
      AND x.created_at<=p_end;
    SELECT a.* INTO STRICT settlement_anchor FROM dayu_platform.shadow_projection_receipts a
    WHERE (a.tenant_id,a.portfolio_id,a.portfolio_version,a.authority_commit_ordinal,a.authority_manifest_root_sha256,a.authority_commit_sha256)
        =(sx.tenant_id,sx.portfolio_id,sx.portfolio_version,sx.economic_commit_ordinal,sx.economic_manifest_root_sha256,sx.economic_commit_sha256)
      AND a.subject_kind='ECONOMIC_COMMIT' AND a.economic_operation_kind='SETTLEMENT';
    SELECT x.* INTO STRICT fx FROM dayu_platform.execution_effect_bundles x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
           x.arm_id,x.arm_code,x.portfolio_id,x.portfolio_version,x.portfolio_sha256,
           x.decision_batch_id,x.decision_batch_version,x.decision_batch_sha256,x.unit_id,x.unit_version,
           x.unit_sha256,x.candidate_id,x.security_id,x.execution_window_id)
        =(sx.tenant_id,sx.experiment_id,sx.experiment_version,sx.experiment_config_sha256,
          sx.arm_id,sx.arm_code,sx.portfolio_id,sx.portfolio_version,sx.portfolio_sha256,
          sx.decision_batch_id,sx.decision_batch_version,sx.decision_batch_sha256,sx.unit_id,sx.unit_version,
          sx.unit_sha256,sx.candidate_id,sx.security_id,sx.execution_window_id)
      AND x.effect_kind='FILL' AND x.economic_commit_ordinal<sx.economic_commit_ordinal;
    IF ROW(fx.economic_commit_ordinal,fx.economic_manifest_root_sha256,fx.economic_commit_sha256)
       IS DISTINCT FROM ROW(settlement_anchor.prior_commit_ordinal,settlement_anchor.prior_manifest_root_sha256,
                            settlement_anchor.prior_commit_sha256)
       OR (fx.effect_ordinal,fx.effect_bundle_version) IS DISTINCT FROM (0,1::bigint)
       OR fx.created_at>sx.created_at
       OR ROW(fx.expected_fill_count,fx.expected_fee_accrual_count,fx.expected_lot_created_count,
              fx.expected_settlement_obligation_count,fx.expected_reversal_manifest_count) IS DISTINCT FROM ROW(1,1,1,1,0)
       OR fx.child_manifest_root_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
             'DAYU_EFFECT_CHILD_MANIFEST_V2',fx.child_manifest_bytes)
       OR fx.effect_bundle_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
             'DAYU_EFFECT_BUNDLE_SOURCE_V1',convert_to(dayu_platform._economic_q066_hash_json_v1_internal(fx),'UTF8')) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT a.* INTO STRICT fill_anchor FROM dayu_platform.shadow_projection_receipts a
    WHERE (a.tenant_id,a.portfolio_id,a.portfolio_version,a.authority_commit_ordinal,a.authority_manifest_root_sha256,a.authority_commit_sha256)
        =(fx.tenant_id,fx.portfolio_id,fx.portfolio_version,fx.economic_commit_ordinal,fx.economic_manifest_root_sha256,fx.economic_commit_sha256)
      AND a.subject_kind='ECONOMIC_COMMIT' AND a.economic_operation_kind='FILL'
      AND a.economic_operation_key_sha256=fx.effect_key_sha256 AND a.created_at=fx.created_at
      AND a.projection_receipt_sha256=dayu_platform._economic_hash_v1_internal(
            'DAYU_SHADOW_PROJECTION_RECEIPT_V1',convert_to(dayu_platform._economic_q074_hash_json_v1_internal(a),'UTF8'));
    SELECT x.* INTO STRICT f FROM dayu_platform.shadow_fills x
    WHERE (x.tenant_id,x.execution_effect_bundle_id,x.effect_bundle_version,x.effect_bundle_sha256)
        =(fx.tenant_id,fx.execution_effect_bundle_id,fx.effect_bundle_version,fx.effect_bundle_sha256)
      AND x.fill_side='BUY' AND x.fill_ordinal=0 AND x.occurred_at=fx.created_at;
    PERFORM dayu_platform._ledger_assert_fill_source_v2(f);
    SELECT t.* INTO STRICT trade_order FROM dayu_platform.shadow_orders t
    WHERE (t.tenant_id,t.order_id,t.order_version,t.order_sha256)=(f.tenant_id,f.order_id,f.order_version,f.order_sha256)
      AND t.side='BUY' AND t.ordered_quantity=f.quantity AND t.accepted_delta_quantity=f.quantity
      AND t.order_sha256=dayu_platform._economic_hash_v1_internal('DAYU_ADMISSION_ORDER_CREATION_V6',
          (SELECT pre.creation_preimage FROM dayu_shadow_execution._buy_admission_order_preimages_v6(t) pre));
    SELECT e.* INTO STRICT event FROM dayu_platform.shadow_order_events e
    WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256)
        =(fx.tenant_id,fx.execution_effect_bundle_id,fx.effect_bundle_version,fx.effect_bundle_sha256)
      AND (e.order_id,e.order_version,e.order_sha256)=(trade_order.order_id,trade_order.order_version,trade_order.order_sha256)
      AND e.event_ordinal=2 AND e.event_kind='FILLED' AND e.occurred_at=f.occurred_at
      AND e.event_sha256=dayu_platform._economic_hash_v1_internal('DAYU_FILL_ORDER_EVENT_V1',e.event_bytes);
    SELECT x.* INTO STRICT o FROM dayu_platform.shadow_settlement_obligations x
    WHERE (x.tenant_id,x.created_effect_bundle_id,x.created_effect_bundle_version,x.created_effect_bundle_sha256)
        =(fx.tenant_id,fx.execution_effect_bundle_id,fx.effect_bundle_version,fx.effect_bundle_sha256)
      AND (x.last_effect_bundle_id,x.last_effect_bundle_version,x.last_effect_bundle_sha256)
        =(sx.execution_effect_bundle_id,sx.effect_bundle_version,sx.effect_bundle_sha256)
      AND (x.order_id,x.order_version,x.order_sha256,x.fill_id,x.fill_ordinal,x.fill_sha256)
        =(f.order_id,f.order_version,f.order_sha256,f.fill_id,f.fill_ordinal,f.fill_sha256)
      AND x.quantity=f.quantity AND x.economic_state='SETTLED' AND x.closed_at=sx.created_at
      AND x.enqueue_state='CONFIRMED';
    SELECT x.* INTO STRICT fee FROM dayu_platform.shadow_fee_accruals x
    WHERE (x.tenant_id,x.execution_effect_bundle_id,x.effect_bundle_version,x.effect_bundle_sha256)
        =(fx.tenant_id,fx.execution_effect_bundle_id,fx.effect_bundle_version,fx.effect_bundle_sha256);
    IF ROW(fee.fill_id,fee.fill_ordinal,fee.fill_sha256,fee.occurred_at,fee.cumulative_notional_minor,
           fee.cumulative_fee_minor,fee.incremental_fee_minor,fee.fee_ordinal)
       IS DISTINCT FROM ROW(f.fill_id,f.fill_ordinal,f.fill_sha256,f.occurred_at,f.notional_minor,0::numeric,0::numeric,0)
       OR fee.fee_sha256 IS DISTINCT FROM dayu_platform.fee_leaf_sha256_v1(fee,f,p_policy)
       OR num_nonnulls(fee.fee_accrual_transaction_id,fee.fee_settlement_transaction_id)<>0
       OR p_mark_minor<=0 OR f.quantity<=0 OR f.notional_minor<=0 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    ledger:=dayu_shadow_execution._verify_buy_fill_ledger_v1(fx);
    IF ROW((ledger[1]).transaction_amount_minor,(ledger[2]).transaction_amount_minor,
           (ledger[3]).ledger_transaction_id,(ledger[3]).transaction_version,(ledger[3]).transaction_fingerprint)
       IS DISTINCT FROM ROW(f.notional_minor,f.quantity,o.ledger_transaction_id,o.transaction_version,o.transaction_fingerprint) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    metric:=div((p_mark_minor*f.quantity-f.notional_minor)*1000000,f.notional_minor);
    IF metric NOT BETWEEN -1000000 AND 2147483647 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='UNIT_REALIZED_BUY_METRIC_OUT_OF_RANGE';
    END IF;
    metric_ppm:=metric::integer;
    source_frame:=jsonb_build_array(f.fill_id,f.fill_ordinal,f.fill_sha256,
        f.quantity::text,f.price_minor::text,f.notional_minor::text,trade_order.order_sha256,event.event_sha256,
        fx.execution_effect_bundle_id,fx.effect_bundle_version,fx.effect_bundle_sha256,
        fill_anchor.projection_receipt_sha256,fee.fee_sha256,o.obligation_id,o.lot_id,o.lot_creation_sha256,
        sx.execution_effect_bundle_id,sx.effect_bundle_version,sx.effect_bundle_sha256,settlement_anchor.projection_receipt_sha256,
        (ledger[1]).transaction_fingerprint,(ledger[2]).transaction_fingerprint,(ledger[3]).transaction_fingerprint);
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._unit_realized_outcome_expected_v1(
    p_common dayu_platform.common_outcome_snapshots,p_unit uuid,p_version bigint,p_hash character(64),p_arm text
) RETURNS dayu_platform.unit_outcomes
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    u dayu_platform.quant_experiment_units%ROWTYPE;
    c dayu_platform.common_outcome_ledger_cuts%ROWTYPE;
    approval dayu_platform.staged_unit_realized_metric_approvals_v1%ROWTYPE;
    policy dayu_platform.quant_policy_snapshots%ROWTYPE;
    binding dayu_platform.unit_primary_treatment_bindings%ROWTYPE;
    mark record;
    proof jsonb;
    o dayu_platform.unit_arm_checkpoint_observation_receipts%ROWTYPE;
    result dayu_platform.unit_outcomes%ROWTYPE;
    observation_domain text;
    invalid constant text:='UNIT_REALIZED_OUTCOME_SOURCE_INVALID';
BEGIN
    IF (p_common.snapshot_state IN ('CUT_SEALED','SEALED') AND isfinite(p_common.cut_sealed_at)
        AND p_common.cost_set_state='SEALED' AND isfinite(p_common.as_of_at)
        AND p_arm IN ('Q0','A1','A2')) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT x.* INTO STRICT u FROM dayu_platform.quant_experiment_units x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.unit_id,x.unit_version,x.unit_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,p_unit,p_version,p_hash)
      AND x.eligibility_result='ELIGIBLE' AND x.ineligible_reason IS NULL
      AND (x.horizon_id,x.policy_snapshot_id,x.policy_snapshot_version,x.policy_snapshot_sha256)
        =(p_common.horizon_id,p_common.policy_snapshot_id,p_common.policy_snapshot_version,p_common.policy_snapshot_sha256);
    SELECT x.* INTO STRICT c FROM dayu_platform.common_outcome_ledger_cuts x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
           x.outcome_snapshot_id,x.outcome_snapshot_version,x.outcome_snapshot_sha256,
           x.horizon_id,x.cost_cutoff_at,x.cost_set_id,x.cost_set_version,x.cost_set_sha256,x.evaluation_version)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
          p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256,
          p_common.horizon_id,p_common.cost_cutoff_at,p_common.cost_set_id,p_common.cost_set_version,p_common.cost_set_sha256,p_common.evaluation_version)
      AND x.arm_code=p_arm AND x.cut_observed_at=p_common.cut_sealed_at
      AND x.ledger_cut_sha256=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_ARM_LEDGER_CUT_V1',to_jsonb(x)-'ledger_cut_sha256');
    SELECT a.* INTO approval FROM dayu_platform.staged_unit_realized_metric_approvals_v1 a
    WHERE (a.tenant_id,a.experiment_id,a.experiment_version,a.experiment_config_sha256,
           a.outcome_snapshot_id,a.outcome_snapshot_version,a.outcome_snapshot_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
          p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256);
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='UNIT_REALIZED_METRIC_APPROVAL_UNAVAILABLE';
    END IF;
    SELECT p.* INTO STRICT policy FROM dayu_platform.quant_policy_snapshots p
    WHERE (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
        =(p_common.tenant_id,p_common.policy_snapshot_id,p_common.policy_snapshot_version,p_common.policy_snapshot_sha256)
      AND p.state='SEALED' AND isfinite(p.sealed_at) AND p.sealed_at<=approval.approved_at;
    IF ROW(approval.policy_snapshot_id,approval.policy_snapshot_version,approval.policy_snapshot_sha256,approval.evaluation_policy_sha256)
       IS DISTINCT FROM ROW(policy.policy_snapshot_id,policy.policy_snapshot_version,policy.policy_snapshot_sha256,p_common.evaluation_policy_sha256)
       OR encode(sha256(policy.policy_bytes),'hex') IS DISTINCT FROM approval.policy_bytes_sha256::text
       OR approval.method_bytes IS DISTINCT FROM dayu_platform._unit_realized_metric_method_v1()
       OR NOT isfinite(approval.approved_at) OR approval.approved_at>c.cut_observed_at THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    observation_domain:=CASE WHEN p_arm='Q0' THEN 'DAYU_SETTLED_CHECKPOINT_CUT_ID_V1'
        ELSE 'DAYU_NO_EFFECT_CHECKPOINT_CUT_ID_V1' END;
    SELECT x.* INTO STRICT o FROM dayu_platform.unit_arm_checkpoint_observation_receipts x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
           x.decision_batch_id,x.decision_batch_version,x.decision_batch_sha256,x.unit_id,x.unit_version,x.unit_sha256,
           x.candidate_id,x.security_id,x.arm_id,x.arm_code,x.portfolio_id,x.portfolio_version,x.portfolio_sha256)
        =(u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
          u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256,u.unit_id,u.unit_version,u.unit_sha256,
          u.candidate_id,u.security_id,c.arm_id,c.arm_code,c.portfolio_id,c.portfolio_version,c.portfolio_sha256)
      AND (x.observed_at,x.created_at,x.observation_receipt_version)=(c.cut_observed_at,c.cut_observed_at,1)
      AND x.observed_failure_code IS NULL
      AND x.observed_checkpoint_state=CASE WHEN p_arm='Q0' THEN 'SETTLED' ELSE 'NO_EFFECT_CLOSED' END
      AND x.observation_receipt_sha256=dayu_shadow_execution._settled_observation_hash_v1(x)
      AND x.observation_receipt_id=dayu_platform._economic_uuid_v1_internal(
        dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
            observation_domain,c.tenant_id,c.outcome_snapshot_id,c.outcome_snapshot_version,c.outcome_snapshot_sha256,
            c.ledger_cut_sha256,x.checkpoint_id,x.checkpoint_version),1));

    result:=jsonb_populate_record(NULL::dayu_platform.unit_outcomes,
        to_jsonb(u)||to_jsonb(p_common)||jsonb_build_object(
            'arm_id',c.arm_id,'arm_code',c.arm_code,
            'eligible_source_portfolio_id',o.portfolio_id,'eligible_source_portfolio_version',o.portfolio_version,
            'eligible_source_portfolio_sha256',o.portfolio_sha256,'eligible_execution_window_id',o.execution_window_id,
            'eligible_checkpoint_id',o.checkpoint_id,'eligible_checkpoint_version',o.checkpoint_version,
            'eligible_observed_checkpoint_sha256',o.observed_checkpoint_sha256,'eligible_observed_checkpoint_state',o.observed_checkpoint_state,
            'eligible_observed_failure_code',o.observed_failure_code,'eligible_observation_receipt_id',o.observation_receipt_id,
            'eligible_observation_receipt_version',o.observation_receipt_version,'eligible_observation_receipt_sha256',o.observation_receipt_sha256,
            'algorithm_version',1,'itt_state',CASE WHEN p_arm='Q0' THEN 'ELIGIBLE_TRADE' ELSE 'ELIGIBLE_NO_TRADE' END,
            'created_at',c.cut_observed_at));
    IF p_arm='Q0' THEN
        SELECT m.* INTO STRICT mark FROM dayu_platform._read_approved_outcome_mark_grid_v1(
            c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
            c.outcome_snapshot_id,c.outcome_snapshot_version,c.outcome_snapshot_sha256) m
        WHERE (m.security_id,m.mark_at,m.currency)=(u.security_id,p_common.as_of_at,policy.currency);
        SELECT v.metric_ppm,v.source_frame INTO STRICT result.realized_metric_ppm,proof
        FROM dayu_platform._unit_realized_buy_source_v1(c,o,policy,mark.price_minor,mark.mark_at) v;
        proof:=jsonb_build_array(mark.mark_grid_sha256,mark.mark_ordinal,mark.quote_ordinal,mark.raw_sha256,
            mark.security_id,mark.mark_at,mark.price_minor::text,mark.currency,proof);
    ELSE
        SELECT b.* INTO STRICT binding FROM dayu_platform.unit_primary_treatment_bindings b
        WHERE (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,b.decision_batch_id,
               b.decision_batch_version,b.decision_batch_sha256,b.unit_id,b.unit_version,b.unit_sha256,
               b.candidate_id,b.security_id,b.evidence_bundle_id,b.evidence_bundle_version,b.evidence_bundle_sha256)
            =(u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
              u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256,u.unit_id,u.unit_version,u.unit_sha256,
              u.candidate_id,u.security_id,u.evidence_bundle_id,u.evidence_bundle_version,u.evidence_bundle_sha256)
          AND b.created_at<=c.cut_observed_at AND b.assessment_present AND b.consumption_disposition='USABLE'
          AND b.evidence_state='VALIDATED';
        PERFORM 1 FROM dayu_platform.agent_assessments a
        WHERE (a.tenant_id,a.assessment_id,a.assessment_version,a.assessment_sha256,a.state)
            =(binding.tenant_id,binding.assessment_id,binding.assessment_version,binding.assessment_sha256,binding.assessment_state)
          AND a.state='SEALED' AND a.decision='REJECT' AND a.sealed_at<=binding.created_at;
        IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        IF EXISTS (
            SELECT 1 FROM dayu_platform.execution_effect_bundles e
            WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,
                   e.decision_batch_id,e.decision_batch_version,e.decision_batch_sha256,
                   e.unit_id,e.unit_version,e.unit_sha256,e.arm_id,e.arm_code,e.portfolio_id,e.portfolio_version,e.portfolio_sha256)
                =(c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
                  u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256,
                  u.unit_id,u.unit_version,u.unit_sha256,c.arm_id,c.arm_code,c.portfolio_id,c.portfolio_version,c.portfolio_sha256)
              AND e.economic_commit_ordinal<=c.economic_commit_ordinal AND e.effect_kind='FILL'
        ) OR NOT EXISTS (
            SELECT 1 FROM dayu_platform.shadow_projection_receipts a
            WHERE (a.tenant_id,a.portfolio_id,a.portfolio_version,a.authority_commit_ordinal,a.authority_manifest_root_sha256,a.authority_commit_sha256)
                =(c.tenant_id,c.portfolio_id,c.portfolio_version,c.economic_commit_ordinal,c.economic_manifest_root_sha256,c.economic_commit_sha256)
              AND a.subject_kind='ECONOMIC_COMMIT' AND a.economic_operation_kind='ADMISSION' AND a.created_at<=p_common.as_of_at
        ) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        proof:=dayu_platform._outcome_reject_veto_source_v1(p_common,result,binding);
        result.realized_metric_ppm:=0;
    END IF;
    result.input_manifest_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_UNIT_REALIZED_OUTCOME_INPUT_V1',jsonb_build_array(
        c.ledger_cut_sha256,o.observation_receipt_id,o.observation_receipt_version,o.observation_receipt_sha256,
        u.eligibility_receipt_id,u.eligibility_receipt_version,u.eligibility_receipt_sha256,
        approval.policy_snapshot_sha256,approval.policy_bytes_sha256,approval.evaluation_policy_sha256,
        encode(sha256(approval.method_bytes),'hex'),approval.review_id,approval.review_sha256,approval.approved_at,
        result.algorithm_version,result.itt_state,result.realized_metric_ppm,proof));
    RETURN result;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_platform._unit_realized_outcome_hash_v1(p_row dayu_platform.unit_outcomes)
RETURNS character(64) LANGUAGE sql IMMUTABLE STRICT SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET TimeZone='UTC'
AS $body$
    SELECT dayu_platform._outcome_cut_hash_v1('DAYU_UNIT_REALIZED_OUTCOME_ROW_V1',to_jsonb(p_row)-'outcome_sha256')
$body$;

CREATE FUNCTION dayu_platform.generate_realized_unit_outcome_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash character(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_hash character(64),
    p_unit uuid,p_version bigint,p_hash character(64),p_arm text
) RETURNS dayu_platform.unit_outcomes
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    expected dayu_platform.unit_outcomes%ROWTYPE;
    first_possible_at timestamptz;
    stored dayu_platform.unit_outcomes%ROWTYPE;
    invalid constant text:='UNIT_REALIZED_OUTCOME_SOURCE_INVALID';
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    IF pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='UNIT_REALIZED_OUTCOME_REQUIRES_REPEATABLE_READ';
    END IF;
    -- Q10 first: serialize with O33's exact authority mutation guard before Q53.
    PERFORM 1 FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash) AND e.state='FROZEN' FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash) FOR UPDATE;
    expected:=dayu_platform._unit_realized_outcome_expected_v1(common,p_unit,p_version,p_hash,p_arm);
    first_possible_at:=expected.created_at;
    SELECT x.* INTO stored FROM dayu_platform.unit_outcomes x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
           x.decision_batch_id,x.decision_batch_version,x.decision_batch_sha256,x.unit_id,x.unit_version,x.unit_sha256,
           x.candidate_id,x.security_id,x.arm_id,x.arm_code,x.outcome_snapshot_id,x.outcome_snapshot_version,x.outcome_snapshot_sha256,
           x.horizon_id,x.cost_cutoff_at,x.cost_set_id,x.cost_set_version,x.cost_set_sha256,x.evaluation_version)
        =(expected.tenant_id,expected.experiment_id,expected.experiment_version,expected.experiment_config_sha256,
          expected.decision_batch_id,expected.decision_batch_version,expected.decision_batch_sha256,expected.unit_id,expected.unit_version,
          expected.unit_sha256,expected.candidate_id,expected.security_id,expected.arm_id,expected.arm_code,expected.outcome_snapshot_id,
          expected.outcome_snapshot_version,expected.outcome_snapshot_sha256,expected.horizon_id,expected.cost_cutoff_at,expected.cost_set_id,
          expected.cost_set_version,expected.cost_set_sha256,expected.evaluation_version);
    IF FOUND THEN
        expected.created_at:=stored.created_at;
        expected.outcome_sha256:=dayu_platform._unit_realized_outcome_hash_v1(expected);
        IF stored IS DISTINCT FROM expected OR NOT isfinite(stored.created_at) OR stored.created_at<first_possible_at
           OR (common.sealed_at IS NOT NULL AND stored.created_at>common.sealed_at) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        RETURN stored;
    END IF;
    IF common.snapshot_state<>'CUT_SEALED' THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    expected.created_at:=clock_timestamp();
    IF NOT isfinite(expected.created_at) OR expected.created_at<first_possible_at THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    expected.outcome_sha256:=dayu_platform._unit_realized_outcome_hash_v1(expected);
    INSERT INTO dayu_platform.unit_outcomes AS x SELECT (expected).* RETURNING x.* INTO STRICT stored;
    IF stored IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    RETURN stored;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._unit_realized_outcome_expected_v1(dayu_platform.common_outcome_snapshots,uuid,bigint,character,text)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._unit_realized_outcome_hash_v1(dayu_platform.unit_outcomes) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform.generate_realized_unit_outcome_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,text)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION
    dayu_platform._unit_realized_outcome_expected_v1(dayu_platform.common_outcome_snapshots,uuid,bigint,character,text),
    dayu_platform._unit_realized_outcome_hash_v1(dayu_platform.unit_outcomes),
    dayu_platform.generate_realized_unit_outcome_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,text)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION
    dayu_platform.generate_realized_unit_outcome_v1(uuid,uuid,bigint,character,uuid,bigint,character,uuid,bigint,character,text)
    TO dayu_platform_system_executor;
GRANT INSERT ON dayu_platform.unit_outcomes TO dayu_platform_function_owner;

ALTER FUNCTION dayu_platform._unit_realized_metric_method_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._validate_unit_realized_metric_approval_v1() OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._unit_realized_buy_source_v1(dayu_platform.common_outcome_ledger_cuts,
    dayu_platform.unit_arm_checkpoint_observation_receipts,dayu_platform.quant_policy_snapshots,numeric,timestamptz)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._unit_realized_metric_method_v1(),
    dayu_platform._validate_unit_realized_metric_approval_v1(),
    dayu_platform._unit_realized_buy_source_v1(dayu_platform.common_outcome_ledger_cuts,
        dayu_platform.unit_arm_checkpoint_observation_receipts,dayu_platform.quant_policy_snapshots,numeric,timestamptz)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
