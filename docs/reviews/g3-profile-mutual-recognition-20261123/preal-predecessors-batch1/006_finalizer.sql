-- fee INSERT RETURNING 完整物化后仅调用一次。空 aggregate 必须进函数拒绝，不能 STRICT。
CREATE FUNCTION dayu_shadow_execution._finalize_effect_v1(
 p_request uuid,p_effect dayu_platform.execution_effect_bundles,
 p_observed_fees dayu_platform.shadow_fee_accruals[],p_expected_fees dayu_platform.shadow_fee_accruals[],
 p_transactions dayu_platform.shadow_ledger_transactions[],p_postings dayu_platform.shadow_ledger_postings[]
) RETURNS dayu_platform.shadow_ledger_transactions[] LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE q dayu_shadow_execution.shadow_execution_requests%ROWTYPE; actual dayu_platform.execution_effect_bundles%ROWTYPE;
 actual_fees dayu_platform.shadow_fee_accruals[]; n integer;
BEGIN
 IF p_request IS NULL OR p_effect.tenant_id IS NULL OR p_effect.execution_effect_bundle_id IS NULL
 OR p_effect.expected_fee_accrual_count IS NULL OR p_effect.expected_fee_accrual_count<1
 OR p_observed_fees IS NULL OR p_expected_fees IS NULL OR p_transactions IS NULL OR p_postings IS NULL
 OR pg_catalog.array_ndims(p_observed_fees) IS DISTINCT FROM 1 OR pg_catalog.array_lower(p_observed_fees,1) IS DISTINCT FROM 1
 OR pg_catalog.array_ndims(p_expected_fees) IS DISTINCT FROM 1 OR pg_catalog.array_lower(p_expected_fees,1) IS DISTINCT FROM 1
 OR pg_catalog.array_ndims(p_transactions) IS DISTINCT FROM 1 OR pg_catalog.array_lower(p_transactions,1) IS DISTINCT FROM 1
 OR pg_catalog.array_ndims(p_postings) IS DISTINCT FROM 1 OR pg_catalog.array_lower(p_postings,1) IS DISTINCT FROM 1 THEN
  RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_FEE_RETURNING_INVALID'; END IF;
 n:=p_effect.expected_fee_accrual_count;
 IF pg_catalog.cardinality(p_observed_fees)<>n OR pg_catalog.cardinality(p_expected_fees)<>n
 OR pg_catalog.cardinality(p_transactions) IS DISTINCT FROM p_effect.expected_ledger_transaction_count
 OR pg_catalog.cardinality(p_postings) IS DISTINCT FROM p_effect.expected_ledger_posting_count
 OR pg_catalog.cardinality(p_transactions)<1 OR pg_catalog.cardinality(p_postings)<1 THEN
  RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_FEE_RETURNING_INVALID'; END IF;
 SELECT x.* INTO q FROM dayu_shadow_execution.shadow_execution_requests x WHERE x.tenant_id=p_effect.tenant_id AND x.request_id=p_request;
 IF NOT FOUND OR q.request_record_sha256 IS DISTINCT FROM dayu_shadow_execution._request_hash_v1(q)
 OR ROW(q.proposal_id,q.proposal_version,q.proposal_sha256) IS DISTINCT FROM ROW(p_effect.proposal_id,p_effect.proposal_version,p_effect.proposal_sha256) THEN
  RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_REQUEST_PERSISTED_INVALID'; END IF;
 SELECT x.* INTO STRICT actual FROM dayu_platform.execution_effect_bundles x
 WHERE x.tenant_id=p_effect.tenant_id AND x.execution_effect_bundle_id=p_effect.execution_effect_bundle_id
 AND x.effect_bundle_version=p_effect.effect_bundle_version AND x.experiment_id=p_effect.experiment_id
 AND x.experiment_version=p_effect.experiment_version AND x.decision_batch_id=p_effect.decision_batch_id
 AND x.decision_batch_version=p_effect.decision_batch_version AND x.arm_id=p_effect.arm_id
 AND x.portfolio_id=p_effect.portfolio_id AND x.portfolio_version=p_effect.portfolio_version
 AND x.unit_id=p_effect.unit_id AND x.unit_version=p_effect.unit_version AND x.effect_kind=p_effect.effect_kind AND x.effect_ordinal=p_effect.effect_ordinal;
 IF actual IS DISTINCT FROM p_effect THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_FEE_RETURNING_INVALID'; END IF;
 SELECT pg_catalog.array_agg(f ORDER BY f.tenant_id,f.order_id,f.order_version,f.fee_ordinal)
 INTO actual_fees FROM dayu_platform.shadow_fee_accruals f WHERE f.tenant_id=p_effect.tenant_id AND f.experiment_id=p_effect.experiment_id AND f.experiment_version=p_effect.experiment_version AND f.experiment_config_sha256=p_effect.experiment_config_sha256 AND f.decision_batch_id=p_effect.decision_batch_id AND f.decision_batch_version=p_effect.decision_batch_version AND f.decision_batch_sha256=p_effect.decision_batch_sha256 AND f.arm_id=p_effect.arm_id AND f.arm_code=p_effect.arm_code AND f.portfolio_id=p_effect.portfolio_id AND f.portfolio_version=p_effect.portfolio_version AND f.portfolio_sha256=p_effect.portfolio_sha256 AND f.unit_id=p_effect.unit_id AND f.unit_version=p_effect.unit_version AND f.unit_sha256=p_effect.unit_sha256 AND f.candidate_id=p_effect.candidate_id AND f.security_id=p_effect.security_id AND f.execution_window_id=p_effect.execution_window_id AND f.bundle_effect_kind=p_effect.effect_kind AND f.bundle_effect_ordinal=p_effect.effect_ordinal AND f.execution_effect_bundle_id=p_effect.execution_effect_bundle_id AND f.effect_bundle_version=p_effect.effect_bundle_version AND f.effect_bundle_sha256=p_effect.effect_bundle_sha256;
 IF actual_fees IS NULL OR pg_catalog.cardinality(actual_fees)<>n OR actual_fees IS DISTINCT FROM p_observed_fees
 OR actual_fees IS DISTINCT FROM p_expected_fees
 OR (SELECT count(*) FROM (SELECT f.tenant_id,f.order_id,f.order_version,f.fee_ordinal FROM pg_catalog.unnest(p_observed_fees) f GROUP BY 1,2,3,4) z)<>n THEN
  RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_FEE_RETURNING_INVALID'; END IF;
 IF EXISTS(SELECT 1 FROM pg_catalog.unnest(p_transactions) t WHERE ROW(t.tenant_id,t.experiment_id,t.experiment_version,t.experiment_config_sha256,t.effect_decision_batch_id,t.effect_decision_batch_version,t.effect_decision_batch_sha256,t.arm_id,t.arm_code,t.portfolio_id,t.portfolio_version,t.portfolio_sha256,t.effect_unit_id,t.effect_unit_version,t.effect_unit_sha256,t.effect_candidate_id,t.effect_security_id,t.effect_execution_window_id,t.effect_effect_kind,t.effect_effect_ordinal,t.effect_effect_bundle_id,t.effect_effect_bundle_version,t.effect_effect_bundle_sha256,t.economic_commit_ordinal,t.economic_manifest_root_sha256,t.economic_commit_sha256) IS DISTINCT FROM ROW(p_effect.tenant_id,p_effect.experiment_id,p_effect.experiment_version,p_effect.experiment_config_sha256,p_effect.decision_batch_id,p_effect.decision_batch_version,p_effect.decision_batch_sha256,p_effect.arm_id,p_effect.arm_code,p_effect.portfolio_id,p_effect.portfolio_version,p_effect.portfolio_sha256,p_effect.unit_id,p_effect.unit_version,p_effect.unit_sha256,p_effect.candidate_id,p_effect.security_id,p_effect.execution_window_id,p_effect.effect_kind,p_effect.effect_ordinal,p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version,p_effect.effect_bundle_sha256,p_effect.economic_commit_ordinal,p_effect.economic_manifest_root_sha256,p_effect.economic_commit_sha256)) THEN
  RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='SHADOW_FEE_RETURNING_INVALID'; END IF;
 -- 不改 fee，不逐 fee 调 writer。原 writer 自核全部38/69字段、精确重放、原始双分录及权限。
 RETURN dayu_platform._post_ledger_transaction_v1_internal(p_transactions,p_postings);
END;
$body$;
