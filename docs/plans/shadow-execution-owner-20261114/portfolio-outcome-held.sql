-- O35 持仓候选。以已经保留的 Q54、原 Q19/Q20 前缀和批准网格重建逐点净值。
CREATE FUNCTION dayu_platform._generate_held_lot_portfolio_outcome_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_sha character(64),
    p_arm_code varchar,p_ledger_cut_sha character(64)
) RETURNS dayu_platform.portfolio_outcomes
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    cut dayu_platform.common_outcome_ledger_cuts%ROWTYPE;
    valuation dayu_platform.shadow_portfolio_snapshots%ROWTYPE;
    expected dayu_platform.portfolio_outcomes%ROWTYPE;
    stored dayu_platform.portfolio_outcomes%ROWTYPE;
    postings dayu_platform.shadow_ledger_postings[];
    marks jsonb;
    points jsonb:='[]'::jsonb;
    point_at timestamptz;
    first_at timestamptz;
    opening_at timestamptz;
    first_trade_at timestamptz;
    base_currency character(3);
    economic record;
    cost record;
    point_cash numeric;
    point_reserve numeric;
    point_market numeric;
    equity numeric;
    equity_0 numeric;
    peak numeric:=0;
    drop_now numeric;
    max_drop_num numeric:=0;
    max_drop_den numeric:=1;
    gross_trade numeric;
    index_count bigint:=0;
    last_tx_at timestamptz;
    invalid_times boolean;
    bad_price boolean;
    ppm constant numeric:=1000000;
    max_minor constant numeric:=99999999999999999999999999999999999999;
    invalid constant text:='HELD_PORTFOLIO_OUTCOME_SOURCE_INVALID';
BEGIN
    IF p_tenant IS NULL OR p_tenant IS DISTINCT FROM NULLIF(current_setting('app.tenant_id',true),'')::uuid
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='HELD_PORTFOLIO_OUTCOME_REQUIRES_REPEATABLE_READ';
    END IF;
    SELECT e.cost_base_currency INTO STRICT base_currency FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha) AND e.state='FROZEN' FOR UPDATE;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_snapshot,p_snapshot_version,p_snapshot_sha)
    FOR UPDATE;
    IF common.snapshot_state NOT IN ('CUT_SEALED','SEALED') OR common.cut_sealed_at IS NULL THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT c.* INTO STRICT cut FROM dayu_platform.common_outcome_ledger_cuts c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
           c.outcome_snapshot_id,c.outcome_snapshot_version,c.outcome_snapshot_sha256,c.arm_code,c.ledger_cut_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_snapshot,p_snapshot_version,p_snapshot_sha,
          p_arm_code,p_ledger_cut_sha);
    SELECT s.* INTO STRICT valuation FROM dayu_platform.shadow_portfolio_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256,s.arm_id,s.arm_code,
           s.portfolio_id,s.portfolio_version,s.portfolio_sha256,s.ledger_cut_sha256)
        =(cut.tenant_id,cut.experiment_id,cut.experiment_version,cut.experiment_config_sha256,
          cut.outcome_snapshot_id,cut.outcome_snapshot_version,cut.outcome_snapshot_sha256,cut.arm_id,cut.arm_code,
          cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256,cut.ledger_cut_sha256);
    -- Q54 必须先真实存在；调用其 owner 只进入历史回读分支。
    IF valuation IS DISTINCT FROM dayu_platform._generate_held_lot_shadow_portfolio_snapshot_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_snapshot,p_snapshot_version,p_snapshot_sha,
        p_arm_code,p_ledger_cut_sha) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT array_agg(p) INTO postings FROM dayu_platform._held_valuation_ledger_v1(cut,common,base_currency) p;
    SELECT max(t.created_at) FILTER (WHERE t.transaction_kind='OPENING'),
           min(t.created_at) FILTER (WHERE t.transaction_kind<>'OPENING'),
           coalesce(sum(t.transaction_amount_minor) FILTER (WHERE t.transaction_kind='FILL_CASH'
                    AND t.created_at>greatest(common.return_observation_start_at,t.opening_at)),0),
           max(t.created_at),bool_or(t.anchor_at IS DISTINCT FROM t.created_at OR t.created_at<t.prior_at)
    INTO opening_at,first_trade_at,gross_trade,last_tx_at,invalid_times
    FROM (
        SELECT t.*,
            a.created_at AS anchor_at,
            max(t.created_at) FILTER (WHERE t.transaction_kind='OPENING') OVER () AS opening_at,
            lag(t.created_at) OVER (ORDER BY t.economic_commit_ordinal,t.economic_transaction_ordinal) AS prior_at
        FROM dayu_platform.shadow_ledger_transactions t
        JOIN dayu_platform.shadow_projection_receipts a
          ON a.subject_kind='ECONOMIC_COMMIT'
          AND (a.tenant_id,a.portfolio_id,a.portfolio_version,a.authority_commit_ordinal,
               a.authority_manifest_root_sha256,a.authority_commit_sha256)
              =(t.tenant_id,t.portfolio_id,t.portfolio_version,t.economic_commit_ordinal,
                t.economic_manifest_root_sha256,t.economic_commit_sha256)
        WHERE (t.tenant_id,t.experiment_id,t.experiment_version,t.experiment_config_sha256,t.arm_id,t.arm_code,
               t.portfolio_id,t.portfolio_version,t.portfolio_sha256)
            =(cut.tenant_id,cut.experiment_id,cut.experiment_version,cut.experiment_config_sha256,cut.arm_id,cut.arm_code,
              cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256)
          AND t.economic_commit_ordinal<=cut.economic_commit_ordinal
    ) t;
    first_at:=greatest(common.return_observation_start_at,opening_at);
    IF opening_at IS NULL OR first_at>=common.as_of_at OR last_tx_at>common.as_of_at
       OR invalid_times IS DISTINCT FROM false
       OR (first_trade_at IS NOT NULL AND first_trade_at<=opening_at) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- 同一批准网格涵盖期初基准和期末。同一交易提交的双腿共用原时钟。
    SELECT jsonb_agg(dayu_platform._outcome_projection_json_v1(to_jsonb(m))
                     ORDER BY m.mark_at,m.security_id) INTO marks
    FROM dayu_platform._read_approved_outcome_mark_grid_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_snapshot,p_snapshot_version,p_snapshot_sha
    ) m;
    IF marks IS NULL OR NOT EXISTS (
        SELECT 1 FROM jsonb_to_recordset(marks) m(mark_at timestamptz) WHERE m.mark_at=first_at) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOR point_at IN
        SELECT DISTINCT m.mark_at FROM jsonb_to_recordset(marks) m(mark_at timestamptz)
        WHERE m.mark_at>=first_at ORDER BY m.mark_at
    LOOP
        SELECT coalesce(sum(p.debit-p.credit),0),
               coalesce(sum(p.debit-p.credit) FILTER (WHERE p.account_kind='CASH_RESERVED'),0)
        INTO point_cash,point_reserve FROM unnest(postings) p
        WHERE p.account_kind IN ('CASH_AVAILABLE','CASH_RESERVED') AND p.created_at<=point_at;
        SELECT coalesce(sum(q.quantity*m.price_minor),0),
               coalesce(bool_or(q.security_id IS NULL OR q.quantity<0 OR m.price_minor IS NULL OR m.currency IS DISTINCT FROM base_currency
                   OR m.price_minor<0 OR m.price_minor<>trunc(m.price_minor)),false)
        INTO point_market,bad_price
        FROM (
            SELECT CASE WHEN p.account_kind='SETTLEMENT_OBLIGATION'
                        THEN p.obligation_security_id ELSE p.position_security_id END AS security_id,
                   sum(p.debit-p.credit) AS quantity
            FROM unnest(postings) p
            WHERE p.account_kind IN ('POSITION_AVAILABLE','SETTLEMENT_OBLIGATION') AND p.created_at<=point_at
            GROUP BY 1
        ) q LEFT JOIN jsonb_to_recordset(marks) m(security_id uuid,mark_at timestamptz,
             price_minor numeric,currency character(3)) ON m.mark_at=point_at AND m.security_id=q.security_id;
        IF bad_price OR point_cash NOT BETWEEN 0 AND max_minor OR point_market NOT BETWEEN 0 AND max_minor
           OR point_reserve NOT BETWEEN 0 AND point_cash OR point_cash<>trunc(point_cash)
           OR point_reserve<>trunc(point_reserve) OR point_market<>trunc(point_market) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        equity:=point_cash+point_market;
        IF index_count=0 THEN equity_0:=equity; END IF;
        peak:=greatest(peak,equity);
        drop_now:=peak-equity;
        IF drop_now*max_drop_den>max_drop_num*peak THEN
            max_drop_num:=drop_now;
            max_drop_den:=peak;
        END IF;
        points:=points||jsonb_build_array(jsonb_build_array(
            dayu_platform.knowledge_timestamp_json_v1(point_at)::jsonb,trunc(point_cash)::text,
            trunc(point_market)::text,trunc(point_reserve)::text,'0'));
        index_count:=index_count+1;
    END LOOP;
    IF index_count<2 OR point_at IS DISTINCT FROM common.as_of_at OR equity_0<=0
       OR (point_cash,point_market,point_reserve) IS DISTINCT FROM
           (valuation.cash_minor,valuation.market_value_minor,valuation.reserved_minor) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT div((equity-equity_0)*ppm,equity_0) AS raw_return,
           div(max_drop_num*ppm,max_drop_den) AS drawdown,
           div(gross_trade*ppm,equity_0) AS turnover,
           CASE WHEN equity>0 THEN div(point_market*ppm,equity) ELSE 0 END AS exposure
    INTO economic;
    IF economic.raw_return NOT BETWEEN -ppm AND 2147483647 OR economic.turnover NOT BETWEEN 0 AND 2147483647
       OR gross_trade>max_minor THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT * INTO STRICT cost FROM dayu_platform._portfolio_outcome_arm_cost_v1(common,cut);
    expected:=jsonb_populate_record(NULL::dayu_platform.portfolio_outcomes,to_jsonb(valuation)||jsonb_build_object(
        'cost_set_state','SEALED','source_cost_set_expected_invocation_count',cost.invocation_count,
        'source_cost_set_invocation_population_manifest_root_sha256',cost.invocation_root,
        'return_ppm',economic.raw_return,'drawdown_ppm',economic.drawdown,'turnover_ppm',economic.turnover,
        'exposure_ppm',economic.exposure,'fee_minor',0,'model_cost_minor',cost.amount_minor,
        'arm_cost_allocation_state',cost.allocation_state,'arm_cost_entry_count',cost.entry_count,
        'arm_cost_entry_manifest_root_sha256',cost.entry_root,'effective_cost_basis',cost.cost_basis,
        'billing_status',cost.bill_state,'created_at',NULL));
    expected.input_manifest_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_HELD_PORTFOLIO_INPUT_V1',
        jsonb_build_array(valuation.portfolio_snapshot_sha256,valuation.input_manifest_sha256,p_ledger_cut_sha,
            common.return_anchor_identity_sha256,common.evaluation_policy_sha256,common.cost_set_sha256,
            cost.entry_root,expected.algorithm_version,marks->0->>'mark_grid_sha256',points,trunc(gross_trade)::text));
    SELECT o.* INTO stored FROM dayu_platform.portfolio_outcomes o
    WHERE (o.tenant_id,o.experiment_id,o.experiment_version,o.experiment_config_sha256,
           o.outcome_snapshot_id,o.outcome_snapshot_version,o.outcome_snapshot_sha256,
           o.arm_id,o.arm_code,o.portfolio_id,o.portfolio_version,o.portfolio_sha256)
        =(valuation.tenant_id,valuation.experiment_id,valuation.experiment_version,valuation.experiment_config_sha256,
          valuation.outcome_snapshot_id,valuation.outcome_snapshot_version,valuation.outcome_snapshot_sha256,
          valuation.arm_id,valuation.arm_code,valuation.portfolio_id,valuation.portfolio_version,valuation.portfolio_sha256);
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
    expected.outcome_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_HELD_PORTFOLIO_ROW_V1',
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

ALTER FUNCTION dayu_platform._generate_held_lot_portfolio_outcome_v1(
    uuid,uuid,bigint,character,uuid,bigint,character,varchar,character) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._generate_held_lot_portfolio_outcome_v1(
    uuid,uuid,bigint,character,uuid,bigint,character,varchar,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT SELECT,INSERT ON dayu_platform.portfolio_outcomes TO dayu_platform_function_owner;
