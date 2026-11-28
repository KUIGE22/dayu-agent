-- O35 staged first supported valuation: one immutable cash-only OPENING, without any economic flow after it.
CREATE FUNCTION dayu_platform._generate_cash_only_portfolio_outcome_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash character(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_hash character(64),p_arm varchar,p_cut_hash character(64)
) RETURNS dayu_platform.portfolio_outcomes
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET TimeZone='UTC' SET row_security=on
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    cut dayu_platform.common_outcome_ledger_cuts%ROWTYPE;
    valuation dayu_platform.shadow_portfolio_snapshots%ROWTYPE;
    expected dayu_platform.portfolio_outcomes%ROWTYPE;
    stored dayu_platform.portfolio_outcomes%ROWTYPE;
    cost record;
    opening dayu_platform.shadow_ledger_transactions%ROWTYPE;
    invalid constant text:='CASH_PORTFOLIO_OUTCOME_SOURCE_INVALID';
BEGIN
    IF p_tenant IS NULL OR p_tenant IS DISTINCT FROM NULLIF(current_setting('app.tenant_id',true),'')::uuid
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    PERFORM 1 FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash) AND e.state='FROZEN' FOR UPDATE;
    IF NOT FOUND THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash)
    FOR UPDATE;
    IF common.snapshot_state NOT IN ('CUT_SEALED','SEALED') OR common.cut_sealed_at IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT c.* INTO STRICT cut FROM dayu_platform.common_outcome_ledger_cuts c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
           c.outcome_snapshot_id,c.outcome_snapshot_version,c.outcome_snapshot_sha256,c.arm_code,c.ledger_cut_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash,p_arm,p_cut_hash);
    SELECT v.* INTO STRICT valuation FROM dayu_platform.shadow_portfolio_snapshots v
    WHERE (v.tenant_id,v.experiment_id,v.experiment_version,v.experiment_config_sha256,
           v.outcome_snapshot_id,v.outcome_snapshot_version,v.outcome_snapshot_sha256,v.arm_id,v.arm_code,v.ledger_cut_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash,cut.arm_id,p_arm,p_cut_hash);
    -- Q54 校验唯一原生开仓；Q55 用同一笔开仓和实际 Q53 经济时点固定收益区间。
    IF valuation IS DISTINCT FROM dayu_platform._generate_cash_only_shadow_portfolio_snapshot_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash,p_arm,p_cut_hash)
       OR valuation.created_at<common.cut_sealed_at OR valuation.market_value_minor<>0 OR valuation.reserved_minor<>0 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT t.* INTO STRICT opening FROM dayu_platform.shadow_ledger_transactions t
    WHERE (t.tenant_id,t.portfolio_id,t.portfolio_version,t.ledger_transaction_id,t.transaction_version,t.transaction_fingerprint,
           t.economic_commit_ordinal,t.economic_transaction_ordinal,t.economic_manifest_root_sha256,t.economic_commit_sha256)
        =(cut.tenant_id,cut.portfolio_id,cut.portfolio_version,cut.ledger_transaction_id,cut.transaction_version,cut.transaction_fingerprint,
          cut.last_transaction_economic_commit_ordinal,cut.last_economic_transaction_ordinal,
          cut.last_transaction_economic_manifest_root_sha256,cut.last_transaction_economic_commit_sha256)
      AND t.transaction_kind='OPENING';
    IF NOT isfinite(opening.created_at) OR NOT isfinite(common.as_of_at)
       OR opening.created_at>=common.as_of_at THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF common.return_observation_start_at>opening.created_at THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='CASH_PORTFOLIO_OUTCOME_INCEPTION_UNAVAILABLE';
    END IF;
    SELECT * INTO STRICT cost FROM dayu_platform._portfolio_outcome_arm_cost_v1(common,cut);
    -- Positive starting cash and genuine zero cash are both flat in this
    -- supported history. Model cost is a separate measure from net equity.
    expected:=jsonb_populate_record(NULL::dayu_platform.portfolio_outcomes,to_jsonb(valuation)||jsonb_build_object(
        'cost_set_state','SEALED','source_cost_set_expected_invocation_count',cost.invocation_count,
        'source_cost_set_invocation_population_manifest_root_sha256',cost.invocation_root,
        'return_ppm',0,'drawdown_ppm',0,'turnover_ppm',0,'exposure_ppm',0,'fee_minor',0,
        'model_cost_minor',cost.amount_minor,'arm_cost_allocation_state',cost.allocation_state,
        'arm_cost_entry_count',cost.entry_count,'arm_cost_entry_manifest_root_sha256',cost.entry_root,
        'effective_cost_basis',cost.cost_basis,'billing_status',cost.bill_state,'created_at',NULL));
    expected.input_manifest_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_CASH_PORTFOLIO_INPUT_V1',
        jsonb_build_array(valuation.portfolio_snapshot_sha256,valuation.input_manifest_sha256,p_cut_hash,
            common.return_anchor_identity_sha256,opening.transaction_fingerprint,
            dayu_platform.knowledge_timestamp_json_v1(opening.created_at)::jsonb,
            dayu_platform.knowledge_timestamp_json_v1(common.as_of_at)::jsonb,
            common.evaluation_policy_sha256,common.cost_set_sha256,cost.entry_root,expected.algorithm_version));
    SELECT o.* INTO stored FROM dayu_platform.portfolio_outcomes o
    WHERE (o.tenant_id,o.experiment_id,o.experiment_version,o.experiment_config_sha256,
           o.outcome_snapshot_id,o.outcome_snapshot_version,o.outcome_snapshot_sha256,o.arm_id,o.arm_code,
           o.portfolio_id,o.portfolio_version,o.portfolio_sha256)
        =(expected.tenant_id,expected.experiment_id,expected.experiment_version,expected.experiment_config_sha256,
          expected.outcome_snapshot_id,expected.outcome_snapshot_version,expected.outcome_snapshot_sha256,expected.arm_id,
          expected.arm_code,expected.portfolio_id,expected.portfolio_version,expected.portfolio_sha256);
    IF FOUND THEN
        expected.created_at:=stored.created_at;
    ELSIF common.snapshot_state='CUT_SEALED' AND common.row_version=1 THEN
        expected.created_at:=clock_timestamp();
    ELSE
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF NOT isfinite(expected.created_at) OR expected.created_at<valuation.created_at
       OR (common.sealed_at IS NOT NULL AND expected.created_at>common.sealed_at) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    expected.outcome_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_CASH_PORTFOLIO_ROW_V1',
        dayu_platform._outcome_projection_json_v1(to_jsonb(expected)-'outcome_sha256'));
    IF stored.tenant_id IS NULL THEN
        INSERT INTO dayu_platform.portfolio_outcomes AS o SELECT (expected).* RETURNING o.* INTO STRICT stored;
    END IF;
    IF stored IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    RETURN stored;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._generate_cash_only_portfolio_outcome_v1(uuid,uuid,bigint,character,uuid,bigint,character,varchar,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._generate_cash_only_portfolio_outcome_v1(uuid,uuid,bigint,character,uuid,bigint,character,varchar,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT SELECT,INSERT ON dayu_platform.portfolio_outcomes TO dayu_platform_function_owner;
