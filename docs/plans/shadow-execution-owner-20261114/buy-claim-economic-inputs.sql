-- 仅在真实执行 claim 下读取单笔 BUY 的价格和费用。此候选不选资金、不生成订单或成交。
-- 在原 395、v6、BUY 人口、市场参考和 claim 准入候选之后安装。
GRANT SELECT (policy_bytes, currency, fee_tax_slippage_sha256, sealed_at)
ON dayu_platform.quant_policy_snapshots TO dayu_platform_function_owner;

CREATE FUNCTION dayu_shadow_execution._read_buy_claim_economic_inputs_v1(
    p_tenant uuid, p_request uuid, p_job uuid, p_attempt uuid, p_fence bigint, p_raw_lease_token text
)
RETURNS TABLE (
    proposal dayu_platform.trade_proposals,
    line dayu_platform.trade_proposal_lines,
    risk dayu_platform.risk_verdicts,
    policy_snapshot_id uuid,
    policy_snapshot_version bigint,
    policy_snapshot_sha256 char(64),
    fee_tax_slippage_sha256 char(64),
    currency char(3),
    market_artifact_sha256 char(64),
    quote_price_minor numeric,
    quote_event_at timestamptz,
    slippage_ppm integer,
    upper_price_minor numeric,
    upper_notional_minor numeric,
    cumulative_fee_minor numeric,
    reserve_ceiling_minor numeric
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp
SET row_security=on
SET TimeZone='UTC'
AS $body$
DECLARE
    selected record;
    policy dayu_platform.quant_policy_snapshots%ROWTYPE;
    projection json;
    quantity numeric;
    lot numeric;
    ppm_scale constant integer := 1000000;
    minor_limit constant numeric := 100000000000000000000000000000000000000;
    invalid constant text := 'SHADOW_BUY_ECONOMIC_INPUT_INVALID';
BEGIN
    IF pg_catalog.pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='55000', MESSAGE='SHADOW_MARKET_REFERENCE_SESSION_INVALID';
    END IF;
    PERFORM dayu_shadow_execution._admit_execution_claim_v1(
        p_tenant,p_request,p_job,p_attempt,p_fence,p_raw_lease_token
    );

    -- 市场和政策通过同一 SELECT 的快照定位。Q12 与 Q22 必须引用同一精确 Q09。
    SELECT pop.proposal,pop.line,pop.risk,
           p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256,
           p.policy_bytes,p.currency,p.fee_tax_slippage_sha256,p.state,p.sealed_at,
           m.market_artifact_sha256,m.quote_price_minor,m.quote_event_at,
           s.currency AS security_currency
    INTO STRICT selected
    FROM dayu_shadow_execution._read_single_buy_population_v1(p_tenant,p_request) AS pop
    CROSS JOIN LATERAL (SELECT (pop.line).*) AS l
    JOIN dayu_platform.quant_experiment_units AS u USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,
        unit_id,unit_version,unit_sha256,candidate_id,security_id
    )
    JOIN dayu_platform.baseline_allocation_batches AS b
      ON (b.tenant_id,b.experiment_id,b.experiment_version,b.experiment_config_sha256,
          b.decision_batch_id,b.decision_batch_version,b.decision_batch_sha256,
          b.arm_id,b.arm_code,b.portfolio_id,b.portfolio_version,b.portfolio_sha256,
          b.baseline_allocation_batch_id,b.baseline_version,b.baseline_sha256)
       = (l.tenant_id,l.experiment_id,l.experiment_version,l.experiment_config_sha256,
          l.decision_batch_id,l.decision_batch_version,l.decision_batch_sha256,
          l.arm_id,l.arm_code,l.portfolio_id,l.portfolio_version,l.portfolio_sha256,
          l.baseline_allocation_batch_id,l.baseline_version,l.baseline_sha256)
     AND b.state='SEALED'
    JOIN dayu_platform.quant_policy_snapshots AS p
      ON (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
       = (u.tenant_id,u.policy_snapshot_id,u.policy_snapshot_version,u.policy_snapshot_sha256)
     AND (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
       = (b.tenant_id,b.policy_snapshot_id,b.policy_snapshot_version,b.policy_snapshot_sha256)
    JOIN dayu_platform.securities AS s ON s.id=l.security_id
    CROSS JOIN dayu_shadow_execution._check_buy_market_reference_v1(p_tenant,p_request) AS m;

    proposal := selected.proposal;
    line := selected.line;
    risk := selected.risk;
    quantity := risk.accepted_delta_quantity;
    lot := risk.lot_size;
    IF (selected.currency=selected.security_currency
        AND quantity>0 AND quantity<minor_limit AND quantity=pg_catalog.trunc(quantity)
        AND lot>0 AND lot<minor_limit AND lot=pg_catalog.trunc(lot)
        AND selected.quote_price_minor>0 AND selected.quote_price_minor<minor_limit
        AND selected.quote_price_minor=pg_catalog.trunc(selected.quote_price_minor)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;
    IF pg_catalog.mod(quantity,lot)<>0 THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;

    -- 原 R19 只消费这些实际 Q09 字段；保留列级权限，且不向调用方返回策略字节。
    policy.tenant_id := selected.tenant_id;
    policy.policy_snapshot_id := selected.policy_snapshot_id;
    policy.policy_snapshot_version := selected.policy_snapshot_version;
    policy.policy_snapshot_sha256 := selected.policy_snapshot_sha256;
    policy.policy_bytes := selected.policy_bytes;
    policy.currency := selected.currency;
    policy.fee_tax_slippage_sha256 := selected.fee_tax_slippage_sha256;
    policy.state := selected.state;
    policy.sealed_at := selected.sealed_at;
    projection := dayu_platform.fee_policy_projection_json_v1(policy)::json;
    slippage_ppm := (projection->>'slippage_ppm')::integer;
    IF (slippage_ppm BETWEEN 0 AND ppm_scale) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;

    -- 原账本的整数向上取整公式。所有中间量用无限定精度，写出前逐个核对 M 域。
    quote_price_minor := selected.quote_price_minor;
    upper_price_minor := pg_catalog.div(quote_price_minor*(ppm_scale+slippage_ppm)+ppm_scale-1,ppm_scale);
    upper_notional_minor := quantity*upper_price_minor;
    IF upper_price_minor>=minor_limit OR upper_notional_minor>=minor_limit THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;
    cumulative_fee_minor := dayu_platform.fee_cumulative_v1(policy,'BUY',quantity,upper_notional_minor);
    reserve_ceiling_minor := upper_notional_minor+cumulative_fee_minor;
    IF (cumulative_fee_minor>=0 AND cumulative_fee_minor=pg_catalog.trunc(cumulative_fee_minor)
        AND reserve_ceiling_minor<minor_limit) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
    END IF;

    policy_snapshot_id := policy.policy_snapshot_id;
    policy_snapshot_version := policy.policy_snapshot_version;
    policy_snapshot_sha256 := policy.policy_snapshot_sha256;
    fee_tax_slippage_sha256 := policy.fee_tax_slippage_sha256;
    currency := policy.currency;
    market_artifact_sha256 := selected.market_artifact_sha256;
    quote_event_at := selected.quote_event_at;

    -- 复用已持有的 Job 锁，读取实际时钟并重新验证 actor 授权与 lease。
    PERFORM dayu_shadow_execution._admit_execution_claim_v1(
        p_tenant,p_request,p_job,p_attempt,p_fence,p_raw_lease_token
    );
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._read_buy_claim_economic_inputs_v1(uuid,uuid,uuid,uuid,bigint,text)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._read_buy_claim_economic_inputs_v1(uuid,uuid,uuid,uuid,bigint,text)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
