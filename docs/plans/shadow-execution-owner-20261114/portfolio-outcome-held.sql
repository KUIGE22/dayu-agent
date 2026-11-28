-- O35 持仓候选。以已经保留的 Q54、原 Q19/Q20 前缀和批准网格重建逐点净值。
-- 每个原 FILL 根独立提供一个 Q46，且只能对应一笔现金交易及一笔数量交易。
CREATE FUNCTION dayu_platform._held_portfolio_fill_population_v1(
    p_cut dayu_platform.common_outcome_ledger_cuts,p_opening_at timestamptz
) RETURNS TABLE(gross_minor numeric,fill_count bigint,fill_manifest_sha256 character(64))
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    effect record;
    fill dayu_platform.shadow_fills%ROWTYPE;
    cash_tx dayu_platform.shadow_ledger_transactions%ROWTYPE;
    position_tx dayu_platform.shadow_ledger_transactions%ROWTYPE;
    reserve_credit dayu_platform.shadow_ledger_postings%ROWTYPE;
    reserve_amount numeric;
    position_debit dayu_platform.shadow_ledger_postings%ROWTYPE;
    sell_effect dayu_platform.execution_effect_bundles%ROWTYPE;
    sell_transactions dayu_platform.shadow_ledger_transactions[];
    commitment character(64):=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_HELD_FILL_EMPTY_V1','[]'::jsonb);
    invalid constant text:='HELD_PORTFOLIO_OUTCOME_FILL_INVALID';
BEGIN
    gross_minor:=0;
    fill_count:=0;
    FOR effect IN
        SELECT e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256,
               e.economic_commit_ordinal,e.economic_manifest_root_sha256,e.economic_commit_sha256,
               e.created_at,e.expected_fill_count,e.effect_ordinal
        FROM dayu_platform.execution_effect_bundles e
        WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,e.arm_id,e.arm_code,
               e.portfolio_id,e.portfolio_version,e.portfolio_sha256)
            =(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256,p_cut.arm_id,
              p_cut.arm_code,p_cut.portfolio_id,p_cut.portfolio_version,p_cut.portfolio_sha256)
          AND e.economic_commit_ordinal<=p_cut.economic_commit_ordinal AND e.effect_kind='FILL'
        ORDER BY e.economic_commit_ordinal,e.execution_effect_bundle_id
    LOOP
        IF effect.expected_fill_count<>1 OR effect.created_at<=p_opening_at OR fill_count=2147483647 THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        -- 原 Q46/Q19 复合外键共同固定受检效果完整身份。
        SELECT f.* INTO STRICT fill FROM dayu_platform.shadow_fills f
        WHERE (f.tenant_id,f.execution_effect_bundle_id,f.effect_bundle_version,f.effect_bundle_sha256)
            =(effect.tenant_id,effect.execution_effect_bundle_id,effect.effect_bundle_version,effect.effect_bundle_sha256);
        SELECT t.* INTO STRICT cash_tx FROM dayu_platform.shadow_ledger_transactions t
        WHERE (t.tenant_id,t.effect_effect_bundle_id,t.effect_effect_bundle_version,t.effect_effect_bundle_sha256)
            =(effect.tenant_id,effect.execution_effect_bundle_id,effect.effect_bundle_version,effect.effect_bundle_sha256)
          AND t.transaction_kind='FILL_CASH';
        SELECT t.* INTO STRICT position_tx FROM dayu_platform.shadow_ledger_transactions t
        WHERE (t.tenant_id,t.effect_effect_bundle_id,t.effect_effect_bundle_version,t.effect_effect_bundle_sha256)
            =(effect.tenant_id,effect.execution_effect_bundle_id,effect.effect_bundle_version,effect.effect_bundle_sha256)
          AND t.transaction_kind='FILL_POSITION';
        -- Q46 的订单成交序号独立于 Q66 效果序号，各自沿原父键核验。
        IF fill.fill_side NOT IN ('BUY','SELL') OR fill.bundle_effect_ordinal IS DISTINCT FROM effect.effect_ordinal
           OR fill.occurred_at IS DISTINCT FROM effect.created_at
           OR ROW(cash_tx.economic_commit_ordinal,cash_tx.economic_manifest_root_sha256,cash_tx.economic_commit_sha256,
                  cash_tx.security_id,cash_tx.created_at,cash_tx.transaction_amount_minor)
              IS DISTINCT FROM ROW(effect.economic_commit_ordinal,effect.economic_manifest_root_sha256,
                  effect.economic_commit_sha256,fill.security_id,fill.occurred_at,fill.notional_minor)
           OR ROW(position_tx.economic_commit_ordinal,position_tx.economic_manifest_root_sha256,position_tx.economic_commit_sha256,
                  position_tx.security_id,position_tx.created_at,position_tx.transaction_amount_minor)
              IS DISTINCT FROM ROW(effect.economic_commit_ordinal,effect.economic_manifest_root_sha256,
                  effect.economic_commit_sha256,fill.security_id,fill.occurred_at,fill.quantity) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        PERFORM dayu_platform._ledger_assert_fill_source_v2(fill);
        IF fill.fill_side='BUY' THEN
            SELECT p.* INTO STRICT reserve_credit FROM dayu_platform.shadow_ledger_postings p
            WHERE (p.tenant_id,p.ledger_transaction_id,p.transaction_version,p.transaction_fingerprint,p.posting_ordinal)
                =(cash_tx.tenant_id,cash_tx.ledger_transaction_id,cash_tx.transaction_version,cash_tx.transaction_fingerprint,1)
              AND p.account_kind='CASH_RESERVED';
            -- RESERVE 只验证原占用资源，不加入毛成交额。
            SELECT t.transaction_amount_minor INTO STRICT reserve_amount
            FROM dayu_platform.shadow_ledger_transactions t
            JOIN dayu_platform.shadow_ledger_postings p
              ON (p.tenant_id,p.ledger_transaction_id,p.transaction_version,p.transaction_fingerprint)
                =(t.tenant_id,t.ledger_transaction_id,t.transaction_version,t.transaction_fingerprint)
            WHERE (t.tenant_id,t.experiment_id,t.experiment_version,t.experiment_config_sha256,t.arm_id,t.arm_code,
                   t.portfolio_id,t.portfolio_version,t.portfolio_sha256)
                =(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256,p_cut.arm_id,
                  p_cut.arm_code,p_cut.portfolio_id,p_cut.portfolio_version,p_cut.portfolio_sha256)
              AND t.economic_commit_ordinal<effect.economic_commit_ordinal
              AND t.transaction_kind='RESERVE' AND t.effect_effect_kind='ADMISSION'
              AND p.posting_ordinal=0 AND p.account_kind='CASH_RESERVED'
              AND (p.reservation_id,p.reservation_creation_sha256,p.reservation_effect_key_sha256,
                   p.reservation_resource_identity_sha256,p.cash_account_id,p.cash_currency,p.security_id)
                =(reserve_credit.reservation_id,reserve_credit.reservation_creation_sha256,reserve_credit.reservation_effect_key_sha256,
                  reserve_credit.reservation_resource_identity_sha256,reserve_credit.cash_account_id,reserve_credit.cash_currency,
                  fill.security_id);
            SELECT p.* INTO STRICT position_debit FROM dayu_platform.shadow_ledger_postings p
            WHERE (p.tenant_id,p.ledger_transaction_id,p.transaction_version,p.transaction_fingerprint,p.posting_ordinal)
                =(position_tx.tenant_id,position_tx.ledger_transaction_id,position_tx.transaction_version,
                  position_tx.transaction_fingerprint,0)
              AND p.account_kind='POSITION_AVAILABLE';
            -- T1_CREATE 的物理 FK 固定同一个 Q46。它的数量/lot 必须与该笔数量交易对齐。
            PERFORM 1 FROM dayu_platform.shadow_ledger_transactions t
            JOIN dayu_platform.shadow_ledger_postings p
              ON (p.tenant_id,p.ledger_transaction_id,p.transaction_version,p.transaction_fingerprint)
                =(t.tenant_id,t.ledger_transaction_id,t.transaction_version,t.transaction_fingerprint)
            WHERE (t.tenant_id,t.effect_effect_bundle_id,t.effect_effect_bundle_version,t.effect_effect_bundle_sha256,
                   t.economic_commit_ordinal,t.economic_manifest_root_sha256,t.economic_commit_sha256)
                =(effect.tenant_id,effect.execution_effect_bundle_id,effect.effect_bundle_version,effect.effect_bundle_sha256,
                  effect.economic_commit_ordinal,effect.economic_manifest_root_sha256,effect.economic_commit_sha256)
              AND t.transaction_kind='T1_CREATE' AND t.transaction_amount_minor=fill.quantity
              AND p.posting_ordinal=0 AND p.account_kind='SETTLEMENT_OBLIGATION'
              AND (p.obligation_fill_id,p.obligation_fill_ordinal,p.obligation_fill_sha256,
                   p.obligation_lot_id,p.obligation_security_id,p.obligation_lot_creation_sha256)
                =(fill.fill_id,fill.fill_ordinal,fill.fill_sha256,position_debit.position_lot_id,
                  position_debit.position_security_id,position_debit.position_lot_creation_sha256);
            IF NOT FOUND OR reserve_amount<fill.notional_minor THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
        ELSE
            -- SELL 的完整原生 G04 计划固定数量预留、两笔成交和同一个效果的费用或剩余释放。
            IF to_regprocedure('dayu_shadow_execution._verify_sell_fill_t0_ledger_v1(dayu_platform.execution_effect_bundles)')
                   IS NULL THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            SELECT e.* INTO STRICT sell_effect FROM dayu_platform.execution_effect_bundles e
            WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256)
                =(effect.tenant_id,effect.execution_effect_bundle_id,effect.effect_bundle_version,effect.effect_bundle_sha256)
              AND e.expected_settlement_obligation_count=0;
            sell_transactions:=dayu_shadow_execution._verify_sell_fill_t0_ledger_v1(sell_effect);
            IF (sell_transactions[1],sell_transactions[2]) IS DISTINCT FROM (cash_tx,position_tx) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
        END IF;
        gross_minor:=gross_minor+fill.notional_minor;
        fill_count:=fill_count+1;
        commitment:=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_HELD_FILL_MEMBER_V1',
            jsonb_build_array(commitment,effect.economic_commit_ordinal,effect.effect_bundle_sha256,fill.fill_id,
                fill.fill_sha256,cash_tx.transaction_fingerprint,position_tx.transaction_fingerprint,
                trunc(fill.notional_minor)::text));
    END LOOP;
    IF fill_count<>(SELECT count(*) FROM dayu_platform.shadow_ledger_transactions t
        WHERE (t.tenant_id,t.experiment_id,t.experiment_version,t.experiment_config_sha256,t.arm_id,t.arm_code,
               t.portfolio_id,t.portfolio_version,t.portfolio_sha256)
            =(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256,p_cut.arm_id,
              p_cut.arm_code,p_cut.portfolio_id,p_cut.portfolio_version,p_cut.portfolio_sha256)
          AND t.economic_commit_ordinal<=p_cut.economic_commit_ordinal AND t.transaction_kind='FILL_CASH') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    fill_manifest_sha256:=commitment;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

-- The caller authenticates the entire, already bounded authority array.
CREATE FUNCTION dayu_platform._held_portfolio_interior_authority_v1(
    p_authorities dayu_platform.shadow_projection_receipts[],p_mark_at timestamptz
) RETURNS dayu_platform.shadow_projection_receipts
LANGUAGE sql IMMUTABLE STRICT SECURITY INVOKER SET search_path=pg_catalog,pg_temp
AS $body$
    SELECT h.* FROM unnest(p_authorities) h
    WHERE h.created_at<=p_mark_at ORDER BY h.authority_commit_ordinal DESC LIMIT 1;
$body$;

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
    authorities dayu_platform.shadow_projection_receipts[];
    ledger_transactions dayu_platform.shadow_ledger_transactions[];
    point_authority dayu_platform.shadow_projection_receipts%ROWTYPE;
    point_prefix dayu_platform.common_outcome_ledger_cuts%ROWTYPE;
    schedule record;
    schedule_sha character(64);
    marks jsonb;
    points jsonb:='[]'::jsonb;
    point_at timestamptz;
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
    fills record;
    fee_minor numeric;
    invalid_fee boolean;
    index_count bigint:=0;
    last_tx_at timestamptz;
    invalid_times boolean;
    invalid_authority_time boolean;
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
           max(t.created_at),bool_or(t.anchor_at IS DISTINCT FROM t.created_at OR t.created_at<t.prior_at)
    INTO opening_at,first_trade_at,last_tx_at,invalid_times
    FROM (
        SELECT t.*,
            a.created_at AS anchor_at,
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
    IF opening_at IS NULL OR opening_at>=common.as_of_at OR last_tx_at>common.as_of_at
       OR invalid_times IS DISTINCT FROM false
       OR (first_trade_at IS NOT NULL AND first_trade_at<=opening_at) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF common.return_observation_start_at>opening_at THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='HELD_PORTFOLIO_OUTCOME_INCEPTION_UNAVAILABLE';
    END IF;
    -- O34 replays O33's immutable Q85. Check every bounded economic authority,
    -- including zero-transaction operations, before interpreting its logical clock.
    SELECT array_agg(h.authority ORDER BY h.ordinal),
           bool_or(NOT isfinite(h.stamp) OR h.stamp>common.as_of_at OR h.stamp<h.prior_stamp)
    INTO authorities,invalid_authority_time
    FROM (
        SELECT r AS authority,r.authority_commit_ordinal AS ordinal,r.created_at AS stamp,
               lag(r.created_at) OVER (ORDER BY r.authority_commit_ordinal) AS prior_stamp
        FROM dayu_platform.shadow_projection_receipts r
        WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,
               r.arm_id,r.arm_code,r.portfolio_id,r.portfolio_version,r.portfolio_sha256)
              =(cut.tenant_id,cut.experiment_id,cut.experiment_version,cut.experiment_config_sha256,
                cut.arm_id,cut.arm_code,cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256)
          AND r.subject_kind='ECONOMIC_COMMIT' AND r.authority_commit_ordinal<=cut.economic_commit_ordinal
    ) h;
    IF invalid_authority_time IS DISTINCT FROM false OR
       cardinality(authorities)::bigint IS DISTINCT FROM cut.economic_commit_ordinal+1 OR
       ((authorities[2]).economic_operation_kind,(authorities[2]).created_at) IS DISTINCT FROM ('OPENING',opening_at) OR
       (SELECT count(*) FROM unnest(authorities) h WHERE h.economic_operation_kind='OPENING')<>1 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT array_agg(t) INTO ledger_transactions FROM dayu_platform.shadow_ledger_transactions t
    WHERE (t.tenant_id,t.experiment_id,t.experiment_version,t.experiment_config_sha256,t.arm_id,t.arm_code,
           t.portfolio_id,t.portfolio_version,t.portfolio_sha256)
        =(cut.tenant_id,cut.experiment_id,cut.experiment_version,cut.experiment_config_sha256,cut.arm_id,cut.arm_code,
          cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256)
      AND t.economic_commit_ordinal<=cut.economic_commit_ordinal;
    SELECT * INTO STRICT fills FROM dayu_platform._held_portfolio_fill_population_v1(cut,opening_at);

    -- 完整 SELL FILL 的费用应付在同一经济提交内清零，每个估值点仍使用实际现金。
    SELECT coalesce(sum(f.expense),0),coalesce(bool_or(f.payable<>0),false) INTO fee_minor,invalid_fee
    FROM (
        SELECT coalesce(sum(p.debit-p.credit) FILTER (WHERE p.account_kind='SYSTEM_FEE'),0) AS expense,
               coalesce(sum(p.credit-p.debit) FILTER (WHERE p.account_kind='SYSTEM_EQUITY'),0) AS payable
        FROM unnest(postings) p
        JOIN unnest(ledger_transactions) t USING (tenant_id,ledger_transaction_id,transaction_version,transaction_fingerprint)
        WHERE (p.account_kind,p.system_account_code) IN (('SYSTEM_FEE','FEE_EXPENSE'),('SYSTEM_EQUITY','FEE_PAYABLE'))
        GROUP BY t.economic_commit_ordinal
    ) f;
    IF invalid_fee OR fee_minor NOT BETWEEN 0 AND max_minor OR fee_minor<>trunc(fee_minor) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- 同一批准网格涵盖期初基准和期末。同一交易提交的双腿共用原时钟。
    SELECT jsonb_agg(dayu_platform._outcome_projection_json_v1(to_jsonb(m))
                     ORDER BY m.mark_at,m.security_id) INTO marks
    FROM dayu_platform._read_approved_outcome_mark_grid_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_snapshot,p_snapshot_version,p_snapshot_sha
    ) m;
    IF marks IS NULL OR NOT EXISTS (
        SELECT 1 FROM jsonb_to_recordset(marks) m(mark_at timestamptz) WHERE m.mark_at=opening_at) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOR schedule IN
        SELECT g.* FROM dayu_platform._verify_outcome_calendar_grid_v1(
            p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_snapshot,p_snapshot_version,p_snapshot_sha
        ) g WHERE g.mark_at>=opening_at ORDER BY g.grid_ordinal
    LOOP
        point_at:=schedule.mark_at;
        schedule_sha:=schedule.calendar_schedule_sha256;
        IF schedule.mark_grid_sha256 IS DISTINCT FROM (marks->0->>'mark_grid_sha256')::character(64) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        IF index_count=0 THEN
            IF point_at IS DISTINCT FROM opening_at THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            point_authority:=authorities[2];
        ELSIF point_at=common.as_of_at THEN
            point_authority:=authorities[cardinality(authorities)];
        ELSE
            -- The approved clock rule applies only inside the original Q85 prefix.
            -- Equal logical operation timestamps include the complete last authority.
            point_authority:=dayu_platform._held_portfolio_interior_authority_v1(authorities,point_at);
            IF point_authority.projection_receipt_id IS NULL THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
        END IF;
        point_prefix:=cut;
        point_prefix.economic_commit_ordinal:=point_authority.authority_commit_ordinal;
        point_prefix.economic_manifest_root_sha256:=point_authority.authority_manifest_root_sha256;
        point_prefix.economic_commit_sha256:=point_authority.authority_commit_sha256;
        point_prefix:=dayu_platform._outcome_cut_ledger_v1(point_prefix);
        IF point_at=common.as_of_at AND point_prefix IS DISTINCT FROM cut THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        SELECT coalesce(sum(p.debit-p.credit),0),
               coalesce(sum(p.debit-p.credit) FILTER (WHERE p.account_kind='CASH_RESERVED'),0)
        INTO point_cash,point_reserve FROM unnest(postings) p
        JOIN unnest(ledger_transactions) t USING (tenant_id,ledger_transaction_id,transaction_version,transaction_fingerprint)
        WHERE p.account_kind IN ('CASH_AVAILABLE','CASH_RESERVED')
          AND t.economic_commit_ordinal<=point_prefix.economic_commit_ordinal;
        SELECT coalesce(sum(q.quantity*m.price_minor),0),
               coalesce(bool_or(q.security_id IS NULL OR q.quantity<0 OR m.price_minor IS NULL OR m.currency IS DISTINCT FROM base_currency
                   OR m.price_minor<0 OR m.price_minor<>trunc(m.price_minor)),false)
        INTO point_market,bad_price
        FROM (
            SELECT CASE WHEN p.account_kind='SETTLEMENT_OBLIGATION'
                        THEN p.obligation_security_id ELSE p.position_security_id END AS security_id,
                   sum(p.debit-p.credit) AS quantity
            FROM unnest(postings) p
            JOIN unnest(ledger_transactions) t USING (tenant_id,ledger_transaction_id,transaction_version,transaction_fingerprint)
            WHERE p.account_kind IN ('POSITION_AVAILABLE','POSITION_RESERVED','SETTLEMENT_OBLIGATION')
              AND t.economic_commit_ordinal<=point_prefix.economic_commit_ordinal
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
            schedule.grid_ordinal,dayu_platform.knowledge_timestamp_json_v1(point_at)::jsonb,
            point_authority.projection_receipt_id,point_authority.projection_receipt_sha256,
            point_prefix.economic_commit_ordinal,point_prefix.economic_manifest_root_sha256,point_prefix.economic_commit_sha256,
            point_prefix.ledger_root_sha256,trunc(point_cash)::text,trunc(point_market)::text,trunc(point_reserve)::text,'0'));
        index_count:=index_count+1;
    END LOOP;
    IF index_count<2 OR point_at IS DISTINCT FROM common.as_of_at OR equity_0<=0
       OR (point_cash,point_market,point_reserve) IS DISTINCT FROM
           (valuation.cash_minor,valuation.market_value_minor,valuation.reserved_minor) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT div((equity-equity_0)*ppm,equity_0) AS raw_return,
           div(max_drop_num*ppm,max_drop_den) AS drawdown,
           div(fills.gross_minor*ppm,equity_0) AS turnover,
           CASE WHEN equity>0 THEN div(point_market*ppm,equity) ELSE 0 END AS exposure
    INTO economic;
    IF economic.raw_return NOT BETWEEN -ppm AND 2147483647 OR economic.turnover NOT BETWEEN 0 AND 2147483647 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT * INTO STRICT cost FROM dayu_platform._portfolio_outcome_arm_cost_v1(common,cut);
    expected:=jsonb_populate_record(NULL::dayu_platform.portfolio_outcomes,to_jsonb(valuation)||jsonb_build_object(
        'cost_set_state','SEALED','source_cost_set_expected_invocation_count',cost.invocation_count,
        'source_cost_set_invocation_population_manifest_root_sha256',cost.invocation_root,
        'algorithm_version',2,'return_ppm',economic.raw_return,'drawdown_ppm',economic.drawdown,'turnover_ppm',economic.turnover,
        'exposure_ppm',economic.exposure,'fee_minor',fee_minor,'model_cost_minor',cost.amount_minor,
        'arm_cost_allocation_state',cost.allocation_state,'arm_cost_entry_count',cost.entry_count,
        'arm_cost_entry_manifest_root_sha256',cost.entry_root,'effective_cost_basis',cost.cost_basis,
        'billing_status',cost.bill_state,'created_at',NULL));
    expected.input_manifest_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_HELD_PORTFOLIO_INPUT_V2',
        jsonb_build_array(valuation.portfolio_snapshot_sha256,valuation.input_manifest_sha256,p_ledger_cut_sha,
            common.return_anchor_identity_sha256,common.evaluation_policy_sha256,common.cost_set_sha256,
            cost.entry_root,expected.algorithm_version,schedule_sha,marks->0->>'mark_grid_sha256',points,
            fills.fill_count,fills.fill_manifest_sha256,trunc(fills.gross_minor)::text));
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
    expected.outcome_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_HELD_PORTFOLIO_ROW_V2',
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
ALTER FUNCTION dayu_platform._held_portfolio_fill_population_v1(dayu_platform.common_outcome_ledger_cuts,timestamptz)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._held_portfolio_fill_population_v1(dayu_platform.common_outcome_ledger_cuts,timestamptz)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT SELECT ON dayu_platform.shadow_fills TO dayu_platform_function_owner;
GRANT SELECT (created_at,expected_fill_count,effect_kind,effect_ordinal) ON dayu_platform.execution_effect_bundles TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._held_portfolio_interior_authority_v1(dayu_platform.shadow_projection_receipts[],timestamptz)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION
    dayu_platform._held_portfolio_interior_authority_v1(dayu_platform.shadow_projection_receipts[],timestamptz)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
