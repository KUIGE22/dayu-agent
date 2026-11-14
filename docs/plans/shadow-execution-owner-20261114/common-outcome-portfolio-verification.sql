-- Retained portfolio admission for O33. The Q53 lock and immutable child guards
-- keep the existing Q54/Q55 owners on their replay-only branches.
CREATE FUNCTION dayu_platform._verify_retained_portfolio_outcome_v1(
    p_common dayu_platform.common_outcome_snapshots,p_cut dayu_platform.common_outcome_ledger_cuts
) RETURNS dayu_platform.portfolio_outcomes
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    current_common dayu_platform.common_outcome_snapshots%ROWTYPE;
    valuation dayu_platform.shadow_portfolio_snapshots%ROWTYPE;
    retained dayu_platform.portfolio_outcomes%ROWTYPE;
    rederived dayu_platform.portfolio_outcomes%ROWTYPE;
    has_held_evidence boolean;
    invalid constant text:='COMMON_OUTCOME_PORTFOLIO_RECEIPT_INVALID';
BEGIN
    IF p_common.tenant_id IS NULL
       OR p_common.tenant_id IS DISTINCT FROM NULLIF(current_setting('app.tenant_id',true),'')::uuid
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='COMMON_OUTCOME_PORTFOLIO_REQUIRES_REPEATABLE_READ';
    END IF;
    -- Match O33 and both generation owners' Q10 before Q53 ordering.
    PERFORM 1 FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256)
      AND e.state='FROZEN' FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    SELECT s.* INTO STRICT current_common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_common.tenant_id,p_common.experiment_id,p_common.experiment_version,p_common.experiment_config_sha256,
          p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,p_common.outcome_snapshot_sha256)
      AND s.snapshot_state IN ('CUT_SEALED','SEALED') FOR UPDATE;
    IF current_common IS DISTINCT FROM p_common OR NOT EXISTS (
        SELECT 1 FROM dayu_platform.common_outcome_ledger_cuts c
        WHERE (c.tenant_id,c.outcome_snapshot_id,c.outcome_snapshot_version,c.outcome_snapshot_sha256,c.arm_code)
            =(p_common.tenant_id,p_common.outcome_snapshot_id,p_common.outcome_snapshot_version,
              p_common.outcome_snapshot_sha256,p_cut.arm_code) AND c IS NOT DISTINCT FROM p_cut
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT v.* INTO STRICT valuation FROM dayu_platform.shadow_portfolio_snapshots v
    WHERE (v.tenant_id,v.experiment_id,v.experiment_version,v.experiment_config_sha256,v.arm_id,v.arm_code,
           v.portfolio_id,v.portfolio_version,v.portfolio_sha256,v.outcome_snapshot_id,v.outcome_snapshot_version,
           v.outcome_snapshot_sha256,v.horizon_id,v.cost_cutoff_at,v.cost_set_id,v.cost_set_version,v.cost_set_sha256,
           v.evaluation_version,v.ledger_cut_sha256)
        =(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256,p_cut.arm_id,p_cut.arm_code,
          p_cut.portfolio_id,p_cut.portfolio_version,p_cut.portfolio_sha256,p_cut.outcome_snapshot_id,p_cut.outcome_snapshot_version,
          p_cut.outcome_snapshot_sha256,p_cut.horizon_id,p_cut.cost_cutoff_at,p_cut.cost_set_id,p_cut.cost_set_version,
          p_cut.cost_set_sha256,p_cut.evaluation_version,p_cut.ledger_cut_sha256);
    SELECT o.* INTO STRICT retained FROM dayu_platform.portfolio_outcomes o
    WHERE (o.tenant_id,o.experiment_id,o.experiment_version,o.experiment_config_sha256,o.arm_id,o.arm_code,
           o.portfolio_id,o.portfolio_version,o.portfolio_sha256,o.outcome_snapshot_id,o.outcome_snapshot_version,
           o.outcome_snapshot_sha256,o.horizon_id,o.cost_cutoff_at,o.cost_set_id,o.cost_set_version,o.cost_set_sha256,
           o.evaluation_version,o.portfolio_snapshot_sha256)
        =(valuation.tenant_id,valuation.experiment_id,valuation.experiment_version,valuation.experiment_config_sha256,
          valuation.arm_id,valuation.arm_code,valuation.portfolio_id,valuation.portfolio_version,valuation.portfolio_sha256,
          valuation.outcome_snapshot_id,valuation.outcome_snapshot_version,valuation.outcome_snapshot_sha256,valuation.horizon_id,
          valuation.cost_cutoff_at,valuation.cost_set_id,valuation.cost_set_version,valuation.cost_set_sha256,
          valuation.evaluation_version,valuation.portfolio_snapshot_sha256);

    SELECT EXISTS (SELECT 1 FROM dayu_outcome_held.valuation_evidence_v1 e
        WHERE (e.tenant_id,e.outcome_snapshot_id,e.outcome_snapshot_version,e.arm_code,e.portfolio_snapshot_sha256)
            =(valuation.tenant_id,valuation.outcome_snapshot_id,valuation.outcome_snapshot_version,valuation.arm_code,
              valuation.portfolio_snapshot_sha256)) INTO has_held_evidence;
    IF has_held_evidence AND retained.algorithm_version=2 THEN
        rederived:=dayu_platform._generate_held_lot_portfolio_outcome_v1(
            p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256,
            p_cut.outcome_snapshot_id,p_cut.outcome_snapshot_version,p_cut.outcome_snapshot_sha256,p_cut.arm_code,p_cut.ledger_cut_sha256);
    ELSIF NOT has_held_evidence AND retained.algorithm_version=1 THEN
        rederived:=dayu_platform._generate_cash_only_portfolio_outcome_v1(
            p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256,
            p_cut.outcome_snapshot_id,p_cut.outcome_snapshot_version,p_cut.outcome_snapshot_sha256,p_cut.arm_code,p_cut.ledger_cut_sha256);
    ELSE
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF rederived IS DISTINCT FROM retained THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN retained;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_platform._verify_retained_portfolio_outcome_v1(
    dayu_platform.common_outcome_snapshots,dayu_platform.common_outcome_ledger_cuts)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._verify_retained_portfolio_outcome_v1(
    dayu_platform.common_outcome_snapshots,dayu_platform.common_outcome_ledger_cuts)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
