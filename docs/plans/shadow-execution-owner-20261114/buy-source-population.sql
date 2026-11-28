-- 由既有执行入口在完成认证、Job/attempt/lease 校验及同租户设置后调用的私有读候选。
-- 一个快照内读 Q40/Q41/Q42 的完整单行 BUY 人口。来源授权、摘要重算及写者锁仍由上层绑定。
GRANT SELECT (
    tenant_id, experiment_id, experiment_version, experiment_config_sha256,
    decision_batch_id, decision_batch_version, decision_batch_sha256,
    arm_id, arm_code, portfolio_id, portfolio_version, portfolio_sha256,
    proposal_id, proposal_version, proposal_sha256, unit_id, unit_version, unit_sha256,
    candidate_id, security_id, baseline_allocation_batch_id, baseline_version, baseline_sha256,
    baseline_line_ordinal, baseline_line_sha256, treatment_line_id, treatment_line_version,
    treatment_line_sha256, proposal_line_ordinal, proposal_line_sha256, risk_verdict_id,
    verdict, current_quantity, accepted_target_quantity, accepted_delta_quantity, lot_size,
    reason_code, portfolio_snapshot_sha256, market_snapshot_sha256, risk_policy_sha256, verdict_sha256,
    created_at
) ON dayu_platform.risk_verdicts TO dayu_platform_function_owner;

-- 独立的 Q23 人口及 Q22→Q09 策略三元组供 C0 重算读取。
GRANT SELECT (
    tenant_id, experiment_id, experiment_version, experiment_config_sha256,
    decision_batch_id, decision_batch_version, decision_batch_sha256,
    arm_id, arm_code, portfolio_id, portfolio_version, portfolio_sha256,
    baseline_allocation_batch_id, baseline_version, baseline_sha256,
    policy_snapshot_id, policy_snapshot_version, policy_snapshot_sha256, expected_line_count, state
) ON dayu_platform.baseline_allocation_batches TO dayu_platform_function_owner;
GRANT SELECT (
    tenant_id, experiment_id, experiment_version, experiment_config_sha256,
    decision_batch_id, decision_batch_version, decision_batch_sha256,
    arm_id, arm_code, portfolio_id, portfolio_version, portfolio_sha256,
    baseline_allocation_batch_id, baseline_version, baseline_sha256,
    unit_id, unit_version, unit_sha256, candidate_id, security_id,
    line_ordinal, line_sha256, current_quantity, baseline_target_quantity
) ON dayu_platform.baseline_allocation_lines TO dayu_platform_function_owner;
GRANT SELECT (tenant_id, policy_snapshot_id, policy_snapshot_version, policy_snapshot_sha256, state)
ON dayu_platform.quant_policy_snapshots TO dayu_platform_function_owner;

CREATE FUNCTION dayu_shadow_execution._read_single_buy_population_v1(p_tenant uuid, p_request uuid)
RETURNS TABLE (
    proposal dayu_platform.trade_proposals,
    line dayu_platform.trade_proposal_lines,
    risk dayu_platform.risk_verdicts
)
LANGUAGE plpgsql STABLE SECURITY DEFINER
SET search_path = pg_catalog, dayu_shadow_execution, dayu_platform
SET row_security = on
SET TimeZone = 'UTC'
AS $population$
BEGIN
    IF p_tenant IS NULL OR p_request IS NULL
       OR NULLIF(pg_catalog.current_setting('app.tenant_id', true), '')::uuid IS DISTINCT FROM p_tenant THEN
        RAISE EXCEPTION USING ERRCODE = '42501', MESSAGE = 'SHADOW_AUTHORIZATION_DENIED';
    END IF;
    RETURN QUERY
    SELECT p, l, v
    FROM dayu_shadow_execution.shadow_execution_requests AS q
    JOIN dayu_platform.trade_proposals AS p
        USING (tenant_id, proposal_id, proposal_version, proposal_sha256)
    JOIN dayu_platform.trade_proposal_lines AS l
        USING (
            tenant_id, proposal_id, proposal_version, proposal_sha256,
            experiment_id, experiment_version, experiment_config_sha256,
            decision_batch_id, decision_batch_version, decision_batch_sha256,
            arm_id, arm_code, portfolio_id, portfolio_version, portfolio_sha256,
            baseline_allocation_batch_id, baseline_version, baseline_sha256
        )
    JOIN dayu_platform.risk_verdicts AS v
        USING (
            tenant_id, proposal_id, proposal_version, proposal_sha256,
            experiment_id, experiment_version, experiment_config_sha256,
            decision_batch_id, decision_batch_version, decision_batch_sha256,
            arm_id, arm_code, portfolio_id, portfolio_version, portfolio_sha256,
            baseline_allocation_batch_id, baseline_version, baseline_sha256,
            unit_id, unit_version, unit_sha256, candidate_id, security_id,
            baseline_line_ordinal, baseline_line_sha256,
            treatment_line_id, treatment_line_version, treatment_line_sha256
        )
    WHERE q.tenant_id = p_tenant AND q.request_id = p_request
      AND q.request_record_sha256 = dayu_shadow_execution._request_hash_v1(q)
      AND q.source_refs_sha256 = dayu_shadow_execution._source_refs_sha256_v1(
          q.proposal_id, q.proposal_version, q.proposal_sha256
      )
      AND p.state = 'SEALED' AND p.sealed_at IS NOT NULL AND p.row_version = 1
      AND p.expected_line_count = 1 AND p.fallback_count = 0
      AND p.cancelled_count = 0 AND p.failed_closed_count = 0 AND p.ineligible_count = 0
      AND l.line_ordinal = 0 AND l.line_disposition = 'ACTIONABLE'
      AND v.proposal_line_ordinal = l.line_ordinal AND v.proposal_line_sha256 = l.line_sha256
      AND v.verdict = 'ACCEPT' AND v.current_quantity = l.current_quantity
      AND v.accepted_target_quantity = l.proposed_target_quantity AND v.accepted_delta_quantity > 0
      AND NOT EXISTS (
          SELECT 1 FROM dayu_platform.trade_proposal_lines AS extra
          WHERE (extra.tenant_id, extra.proposal_id, extra.proposal_version) =
                (p.tenant_id, p.proposal_id, p.proposal_version)
            AND extra.line_ordinal <> l.line_ordinal
      );
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE = '23514', MESSAGE = 'SHADOW_BUY_POPULATION_INVALID';
    END IF;
END;
$population$;

ALTER FUNCTION dayu_shadow_execution._read_single_buy_population_v1(uuid, uuid)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._read_single_buy_population_v1(uuid, uuid)
FROM PUBLIC, dayu_platform_app, dayu_platform_audit, dayu_platform_system_executor;
