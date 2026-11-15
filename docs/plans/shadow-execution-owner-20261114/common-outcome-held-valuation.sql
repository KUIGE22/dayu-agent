-- O34 同本位币估值，接受原开仓、BUY/T1 和受保护 SELL 的完整账本。
-- 首次保留 O33 同事务的 Q16/Q17/Q18，重放重算已保留数据和不可变前缀。
DO $install$
BEGIN
    IF pg_catalog.current_setting('session_replication_role')<>'origin'
       OR pg_catalog.to_regprocedure(
          'dayu_platform._read_approved_outcome_mark_grid_v1(uuid,uuid,bigint,character,uuid,bigint,character)') IS NULL
       OR 3<>(SELECT pg_catalog.count(*) FROM pg_catalog.pg_trigger t
          WHERE t.tgrelid='dayu_platform.shadow_portfolio_snapshots'::pg_catalog.regclass
            AND t.tgenabled='A' AND NOT t.tgisinternal
            AND (t.tgname,t.tgfoid,t.tgtype) IN (
               ('outcome_final_stage_guard_v1',
                'dayu_platform._outcome_final_stage_guard_v1()'::pg_catalog.regprocedure,7),
               ('outcome_final_no_change_v1',
                'dayu_shadow_execution._immutable_request_v1()'::pg_catalog.regprocedure,27),
               ('outcome_final_no_truncate_v1',
                'dayu_shadow_execution._immutable_request_v1()'::pg_catalog.regprocedure,34))) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE='OUTCOME_HELD_VALUATION_INSTALL_CONFLICT';
    END IF;
END;
$install$;

CREATE SCHEMA dayu_outcome_held;
REVOKE ALL ON SCHEMA dayu_outcome_held FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT USAGE ON SCHEMA dayu_outcome_held TO dayu_platform_function_owner;

CREATE TABLE dayu_outcome_held.valuation_evidence_v1 (
    tenant_id uuid NOT NULL,experiment_id uuid NOT NULL,experiment_version bigint NOT NULL,
    experiment_config_sha256 character(64) NOT NULL,arm_id uuid NOT NULL,arm_code varchar(2) NOT NULL,
    portfolio_id uuid NOT NULL,portfolio_version bigint NOT NULL,portfolio_sha256 character(64) NOT NULL,
    outcome_snapshot_id uuid NOT NULL,outcome_snapshot_version bigint NOT NULL,
    outcome_snapshot_sha256 character(64) NOT NULL,horizon_id varchar(48) NOT NULL,cost_cutoff_at timestamptz NOT NULL,
    cost_set_id uuid NOT NULL,cost_set_version bigint NOT NULL,cost_set_sha256 character(64) NOT NULL,
    evaluation_version bigint NOT NULL,portfolio_snapshot_sha256 character(64) NOT NULL,
    cash_rows jsonb NOT NULL CHECK (jsonb_typeof(cash_rows)='array'),
    lot_rows jsonb NOT NULL CHECK (jsonb_typeof(lot_rows)='array'),
    reservation_rows jsonb NOT NULL CHECK (jsonb_typeof(reservation_rows)='array'),
    terminal_marks jsonb NOT NULL CHECK (jsonb_typeof(terminal_marks)='array'),
    PRIMARY KEY (tenant_id,outcome_snapshot_id,outcome_snapshot_version,arm_code),
    FOREIGN KEY (tenant_id,experiment_id,experiment_version,experiment_config_sha256,arm_id,arm_code,
        portfolio_id,portfolio_version,portfolio_sha256,outcome_snapshot_id,outcome_snapshot_version,
        outcome_snapshot_sha256,horizon_id,cost_cutoff_at,cost_set_id,cost_set_version,cost_set_sha256,
        evaluation_version,portfolio_snapshot_sha256)
    REFERENCES dayu_platform.shadow_portfolio_snapshots
       (tenant_id,experiment_id,experiment_version,experiment_config_sha256,arm_id,arm_code,
        portfolio_id,portfolio_version,portfolio_sha256,outcome_snapshot_id,outcome_snapshot_version,
        outcome_snapshot_sha256,horizon_id,cost_cutoff_at,cost_set_id,cost_set_version,cost_set_sha256,
        evaluation_version,portfolio_snapshot_sha256) MATCH FULL
);
ALTER TABLE dayu_outcome_held.valuation_evidence_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_outcome_held.valuation_evidence_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY valuation_evidence_owner_v1 ON dayu_outcome_held.valuation_evidence_v1 TO dayu_platform_function_owner
    USING (tenant_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid)
    WITH CHECK (tenant_id=NULLIF(current_setting('app.tenant_id',true),'')::uuid);
GRANT SELECT,INSERT ON dayu_outcome_held.valuation_evidence_v1 TO dayu_platform_function_owner;
CREATE TRIGGER held_evidence_no_change_v1 BEFORE UPDATE OR DELETE ON dayu_outcome_held.valuation_evidence_v1
    FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER held_evidence_no_truncate_v1 BEFORE TRUNCATE ON dayu_outcome_held.valuation_evidence_v1
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_outcome_held.valuation_evidence_v1 ENABLE ALWAYS TRIGGER held_evidence_no_change_v1;
ALTER TABLE dayu_outcome_held.valuation_evidence_v1 ENABLE ALWAYS TRIGGER held_evidence_no_truncate_v1;

CREATE FUNCTION dayu_platform._held_valuation_ledger_v1(
    p_cut dayu_platform.common_outcome_ledger_cuts,p_common dayu_platform.common_outcome_snapshots,p_currency character(3)
) RETURNS SETOF dayu_platform.shadow_ledger_postings
LANGUAGE plpgsql VOLATILE SECURITY INVOKER SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    tx dayu_platform.shadow_ledger_transactions%ROWTYPE;
    txs dayu_platform.shadow_ledger_transactions[];
    postings dayu_platform.shadow_ledger_postings[];
    sell_effect dayu_platform.execution_effect_bundles%ROWTYPE;
    verified_sell_effects dayu_platform.execution_effect_bundles[]:=ARRAY[]::dayu_platform.execution_effect_bundles[];
    sell_transactions dayu_platform.shadow_ledger_transactions[];
    sell_postings dayu_platform.shadow_ledger_postings[];
    sell_role boolean;
    role_name text;
    op text;
    invalid constant text:='OUTCOME_HELD_VALUATION_LEDGER_INVALID';
BEGIN
    SELECT array_agg(t ORDER BY t.economic_commit_ordinal,t.economic_transaction_ordinal) INTO txs
    FROM dayu_platform.shadow_ledger_transactions t
    WHERE (t.tenant_id,t.experiment_id,t.experiment_version,t.experiment_config_sha256,t.arm_id,t.arm_code,
           t.portfolio_id,t.portfolio_version,t.portfolio_sha256)
        =(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256,
          p_cut.arm_id,p_cut.arm_code,p_cut.portfolio_id,p_cut.portfolio_version,p_cut.portfolio_sha256)
      AND t.economic_commit_ordinal<=p_cut.economic_commit_ordinal;
    IF txs IS NULL THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    FOREACH tx IN ARRAY txs LOOP
        SELECT array_agg(p ORDER BY p.posting_ordinal) INTO postings FROM dayu_platform.shadow_ledger_postings p
        WHERE (p.tenant_id,p.ledger_transaction_id,p.transaction_version,p.transaction_fingerprint)
            =(tx.tenant_id,tx.ledger_transaction_id,tx.transaction_version,tx.transaction_fingerprint);
        IF cardinality(postings) IS DISTINCT FROM 2 OR tx.currency IS DISTINCT FROM p_currency
           OR (postings[1]).currency IS DISTINCT FROM p_currency OR (postings[2]).currency IS DISTINCT FROM p_currency
           OR NOT isfinite(tx.created_at) OR tx.created_at>p_common.cutoff_at
           OR (postings[1]).created_at IS DISTINCT FROM tx.created_at
           OR (postings[2]).created_at IS DISTINCT FROM tx.created_at THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        op:=coalesce(tx.effect_effect_kind,'OPENING');
        role_name:=CASE
            WHEN (tx.transaction_kind,op,(postings[1]).account_kind,(postings[2]).account_kind,
                  (postings[2]).system_account_code)=('OPENING','OPENING','CASH_AVAILABLE','SYSTEM_EQUITY','OPENING_EQUITY')
                AND tx.economic_commit_ordinal=1 AND tx.economic_transaction_ordinal=0 THEN 'OPENING_CASH'
            WHEN (tx.transaction_kind,op,(postings[1]).account_kind,(postings[2]).account_kind,
                  (postings[2]).system_account_code)=('OPENING','OPENING','POSITION_AVAILABLE','SYSTEM_EQUITY','OPENING_EQUITY')
                AND tx.economic_commit_ordinal=1 THEN 'OPENING_POSITION'
            WHEN (tx.transaction_kind,op,(postings[1]).account_kind,(postings[2]).account_kind)
                =('RESERVE','ADMISSION','CASH_RESERVED','CASH_AVAILABLE') THEN 'RESERVE_CASH'
            WHEN (tx.transaction_kind,op,(postings[1]).account_kind,(postings[2]).account_kind,
                  (postings[1]).reservation_purpose)
                =('RESERVE','ADMISSION','POSITION_RESERVED','POSITION_AVAILABLE','SELL_QUANTITY')
                THEN 'RESERVE_QUANTITY'
            WHEN (tx.transaction_kind,op,(postings[1]).account_kind,(postings[2]).account_kind,
                  (postings[1]).system_account_code)=('FILL_CASH','FILL','SYSTEM_EQUITY','CASH_RESERVED','TRADE_CLEARING')
                THEN 'FILL_CASH_BUY'
            WHEN (tx.transaction_kind,op,(postings[1]).account_kind,(postings[2]).account_kind,
                  (postings[2]).system_account_code)=('FILL_POSITION','FILL','POSITION_AVAILABLE','SYSTEM_EQUITY','TRADE_CLEARING')
                THEN 'FILL_POSITION_BUY'
            WHEN (tx.transaction_kind,op,(postings[1]).account_kind,(postings[2]).account_kind,
                  (postings[2]).system_account_code)=('FILL_CASH','FILL','CASH_AVAILABLE','SYSTEM_EQUITY','TRADE_CLEARING')
                THEN 'FILL_CASH_SELL'
            WHEN (tx.transaction_kind,op,(postings[1]).account_kind,(postings[2]).account_kind,
                  (postings[1]).system_account_code,(postings[2]).reservation_purpose)
                =('FILL_POSITION','FILL','SYSTEM_EQUITY','POSITION_RESERVED','TRADE_CLEARING','SELL_QUANTITY')
                THEN 'FILL_POSITION_SELL'
            WHEN (tx.transaction_kind,op,(postings[1]).account_kind,(postings[1]).system_account_code,
                  (postings[2]).account_kind,(postings[2]).system_account_code)
                =('FEE_ACCRUAL','FILL','SYSTEM_FEE','FEE_EXPENSE','SYSTEM_EQUITY','FEE_PAYABLE')
                THEN 'FEE_ACCRUAL'
            WHEN (tx.transaction_kind,op,(postings[1]).account_kind,(postings[1]).system_account_code,
                  (postings[2]).account_kind,(postings[2]).reservation_purpose)
                =('FEE_SETTLEMENT','FILL','SYSTEM_EQUITY','FEE_PAYABLE','CASH_RESERVED','SELL_FEE_CASH_CEILING')
                THEN 'FEE_SETTLEMENT'
            WHEN (tx.transaction_kind,op,(postings[1]).account_kind,(postings[2]).account_kind,
                  (postings[2]).reservation_purpose)
                =('RELEASE','FILL','CASH_AVAILABLE','CASH_RESERVED','SELL_FEE_CASH_CEILING')
                THEN 'RELEASE_CASH'
            WHEN (tx.transaction_kind,op,(postings[1]).account_kind,(postings[2]).account_kind)
                =('T1_CREATE','FILL','SETTLEMENT_OBLIGATION','POSITION_AVAILABLE') THEN 'T1_CREATE'
            WHEN (tx.transaction_kind,op,(postings[1]).account_kind,(postings[2]).account_kind)
                =('T1_RELEASE','SETTLEMENT','POSITION_AVAILABLE','SETTLEMENT_OBLIGATION') THEN 'T1_RELEASE'
        END;
        IF role_name IS NULL THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
        PERFORM dayu_platform._ledger_native_assert_hashes_v1_internal(tx,op,role_name,postings);
        -- 形状和哈希只认证当前分录。新增的 SELL 须复验实际 Q66 的完整 G04 群组一次。
        sell_role:=role_name IN ('RESERVE_QUANTITY','FILL_CASH_SELL','FILL_POSITION_SELL',
                                 'FEE_ACCRUAL','FEE_SETTLEMENT','RELEASE_CASH')
            OR (role_name='RESERVE_CASH' AND (postings[1]).reservation_purpose='SELL_FEE_CASH_CEILING');
        IF sell_role AND (sell_effect.execution_effect_bundle_id,sell_effect.effect_bundle_version,
                         sell_effect.effect_bundle_sha256)
            IS DISTINCT FROM (tx.effect_effect_bundle_id,tx.effect_effect_bundle_version,tx.effect_effect_bundle_sha256) THEN
            SELECT e.* INTO STRICT sell_effect FROM dayu_platform.execution_effect_bundles e
            WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256,
                   e.economic_commit_ordinal,e.economic_manifest_root_sha256,e.economic_commit_sha256,
                   e.effect_kind,e.created_at)
                =(tx.tenant_id,tx.effect_effect_bundle_id,tx.effect_effect_bundle_version,tx.effect_effect_bundle_sha256,
                  tx.economic_commit_ordinal,tx.economic_manifest_root_sha256,tx.economic_commit_sha256,op,tx.created_at);
            IF sell_effect.child_manifest_root_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
                    'DAYU_EFFECT_CHILD_MANIFEST_V2',sell_effect.child_manifest_bytes) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            IF op='FILL' THEN
                IF to_regprocedure('dayu_shadow_execution._verify_sell_fill_t0_ledger_v1(dayu_platform.execution_effect_bundles)')
                   IS NULL THEN
                    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
                END IF;
                sell_transactions:=dayu_shadow_execution._verify_sell_fill_t0_ledger_v1(sell_effect);
            ELSE
                SELECT array_agg(t ORDER BY t.economic_transaction_ordinal) INTO sell_transactions
                FROM unnest(txs) t
                WHERE (t.effect_effect_bundle_id,t.effect_effect_bundle_version,t.effect_effect_bundle_sha256)
                    =(sell_effect.execution_effect_bundle_id,sell_effect.effect_bundle_version,sell_effect.effect_bundle_sha256);
                SELECT array_agg(p ORDER BY t.economic_transaction_ordinal,p.posting_ordinal) INTO sell_postings
                FROM unnest(sell_transactions) t
                JOIN dayu_platform.shadow_ledger_postings p
                    USING (tenant_id,ledger_transaction_id,transaction_version,transaction_fingerprint);
                IF cardinality(sell_transactions) IS DISTINCT FROM sell_effect.expected_ledger_transaction_count
                   OR cardinality(sell_postings) IS DISTINCT FROM sell_effect.expected_ledger_posting_count
                   OR dayu_platform._ledger_effect_plan_v2(sell_effect.tenant_id,sell_effect.execution_effect_bundle_id,
                       sell_effect.effect_bundle_version)::jsonb IS DISTINCT FROM
                       (convert_from(sell_effect.child_manifest_bytes,'UTF8')::jsonb->'transaction_plan') THEN
                    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
                END IF;
                PERFORM dayu_platform._ledger_native_effect_operation_v1_internal(sell_effect.tenant_id,
                    sell_effect.execution_effect_bundle_id,sell_effect.effect_bundle_version,sell_transactions,sell_postings);
            END IF;
            verified_sell_effects:=array_append(verified_sell_effects,sell_effect);
        END IF;
        IF sell_role THEN
            IF tx IS DISTINCT FROM sell_transactions[tx.economic_transaction_ordinal+1] THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            IF op='ADMISSION' THEN
                PERFORM dayu_platform._ledger_original_relations_v2(tx.tenant_id,tx.ledger_transaction_id,tx.transaction_version);
            END IF;
        END IF;
        RETURN NEXT postings[1];
        RETURN NEXT postings[2];
    END LOOP;

    -- 从原成交和准入父行反查 SELL。即使效果声称零分录，也不能跳过这轮核验。
    IF EXISTS (
        SELECT 1 FROM dayu_platform.execution_effect_bundles e
        WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,e.arm_id,e.arm_code,
               e.portfolio_id,e.portfolio_version,e.portfolio_sha256)
            =(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256,
              p_cut.arm_id,p_cut.arm_code,p_cut.portfolio_id,p_cut.portfolio_version,p_cut.portfolio_sha256)
          AND e.economic_commit_ordinal<=p_cut.economic_commit_ordinal
          AND (EXISTS (SELECT 1 FROM dayu_platform.shadow_admission_receipts a
                   WHERE (a.tenant_id,a.execution_effect_bundle_id,a.effect_bundle_version,a.effect_bundle_sha256)
                       =(e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256)
                     AND a.side='SELL')
               OR EXISTS (SELECT 1 FROM dayu_platform.shadow_fills f
                   WHERE (f.tenant_id,f.execution_effect_bundle_id,f.effect_bundle_version,f.effect_bundle_sha256)
                       =(e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256)
                     AND f.fill_side='SELL'))
          AND NOT EXISTS (SELECT 1 FROM unnest(verified_sell_effects) v
              WHERE (v.execution_effect_bundle_id,v.effect_bundle_version,v.effect_bundle_sha256)
                  =(e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256))) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN;
END;
$body$;

CREATE FUNCTION dayu_platform._generate_held_lot_shadow_portfolio_snapshot_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_sha character(64),
    p_arm_code varchar,p_ledger_cut_sha character(64)
) RETURNS dayu_platform.shadow_portfolio_snapshots
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    common dayu_platform.common_outcome_snapshots%ROWTYPE;
    cut dayu_platform.common_outcome_ledger_cuts%ROWTYPE;
    portfolio dayu_platform.shadow_portfolios%ROWTYPE;
    expected dayu_platform.shadow_portfolio_snapshots%ROWTYPE;
    stored dayu_platform.shadow_portfolio_snapshots%ROWTYPE;
    evidence dayu_outcome_held.valuation_evidence_v1%ROWTYPE;
    cash dayu_platform.shadow_cash_accounts%ROWTYPE;
    lot dayu_platform.shadow_position_lots%ROWTYPE;
    reservation dayu_platform.shadow_reservations%ROWTYPE;
    postings dayu_platform.shadow_ledger_postings[];
    base_currency character(3);
    marks jsonb;
    total numeric:=0;
    cash_amount numeric;
    held_cash numeric;
    position_amount numeric;
    held_position numeric;
    sold_position numeric;
    pending_amount numeric;
    reservation_totals record;
    replay boolean;
    invalid constant text:='OUTCOME_HELD_VALUATION_SOURCE_INVALID';
BEGIN
    IF p_tenant IS NULL OR p_tenant IS DISTINCT FROM NULLIF(current_setting('app.tenant_id',true),'')::uuid
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='OUTCOME_HELD_VALUATION_REQUIRES_REPEATABLE_READ';
    END IF;
    SELECT e.cost_base_currency INTO STRICT base_currency FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha) AND e.state='FROZEN' FOR UPDATE;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_snapshot,p_snapshot_version,p_snapshot_sha)
    FOR UPDATE;
    IF common.snapshot_state NOT IN ('CUT_SEALED','SEALED') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='OUTCOME_HELD_VALUATION_REQUIRES_CUT_SEALED';
    END IF;
    SELECT c.* INTO STRICT cut FROM dayu_platform._seal_common_outcome_cut_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_snapshot,p_snapshot_version,p_snapshot_sha
    ) c WHERE c.arm_code=p_arm_code AND c.ledger_cut_sha256=p_ledger_cut_sha;
    SELECT v.* INTO stored FROM dayu_platform.shadow_portfolio_snapshots v
    WHERE (v.tenant_id,v.portfolio_id,v.portfolio_version,v.outcome_snapshot_id,v.outcome_snapshot_version,
           v.horizon_id,v.cost_cutoff_at,v.cost_set_id,v.cost_set_version,v.evaluation_version)
        =(cut.tenant_id,cut.portfolio_id,cut.portfolio_version,cut.outcome_snapshot_id,cut.outcome_snapshot_version,
          cut.horizon_id,cut.cost_cutoff_at,cut.cost_set_id,cut.cost_set_version,cut.evaluation_version);
    replay:=FOUND;
    IF replay THEN
        SELECT r.* INTO STRICT evidence FROM dayu_outcome_held.valuation_evidence_v1 r
        WHERE (r.tenant_id,r.outcome_snapshot_id,r.outcome_snapshot_version,r.arm_code,r.portfolio_snapshot_sha256)
            =(cut.tenant_id,cut.outcome_snapshot_id,cut.outcome_snapshot_version,cut.arm_code,stored.portfolio_snapshot_sha256);
    ELSE
        IF common.snapshot_state IS DISTINCT FROM 'CUT_SEALED' OR common.row_version IS DISTINCT FROM 1 THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='OUTCOME_HELD_VALUATION_REQUIRES_CUT_SEALED';
        END IF;
        IF cut.cut_transaction_snapshot_xid IS DISTINCT FROM pg_current_xact_id_if_assigned()::text::bigint THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='OUTCOME_HELD_VALUATION_REQUIRES_ORIGINAL_CUT_TRANSACTION';
        END IF;
        SELECT p.* INTO STRICT portfolio FROM dayu_platform.shadow_portfolios p
        WHERE (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,p.arm_id,p.arm_code,
               p.portfolio_id,p.portfolio_version,p.portfolio_sha256)
            =(cut.tenant_id,cut.experiment_id,cut.experiment_version,cut.experiment_config_sha256,cut.arm_id,cut.arm_code,
              cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256)
        FOR UPDATE;
        IF ROW(portfolio.head_economic_commit_ordinal,portfolio.head_economic_manifest_root_sha256,
               portfolio.head_economic_commit_sha256,portfolio.base_currency)
           IS DISTINCT FROM ROW(cut.economic_commit_ordinal,cut.economic_manifest_root_sha256,
                               cut.economic_commit_sha256,base_currency) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;

        -- O33 已按原始顺序锁住这些行。重建每一原生列和同一个 Q85 根。
        SELECT coalesce(jsonb_agg(dayu_platform._outcome_projection_json_v1(to_jsonb(c)) ORDER BY c.cash_account_id),'[]'::jsonb)
        INTO evidence.cash_rows FROM dayu_platform.shadow_cash_accounts c
        WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,c.arm_id,c.arm_code,
               c.portfolio_id,c.portfolio_version,c.portfolio_sha256)
            =(cut.tenant_id,cut.experiment_id,cut.experiment_version,cut.experiment_config_sha256,cut.arm_id,cut.arm_code,
              cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256);
        SELECT coalesce(jsonb_agg(dayu_platform._outcome_projection_json_v1(to_jsonb(l)) ORDER BY l.lot_id),'[]'::jsonb)
        INTO evidence.lot_rows FROM dayu_platform.shadow_position_lots l
        WHERE (l.tenant_id,l.experiment_id,l.experiment_version,l.experiment_config_sha256,l.arm_id,l.arm_code,
               l.portfolio_id,l.portfolio_version,l.portfolio_sha256)
            =(cut.tenant_id,cut.experiment_id,cut.experiment_version,cut.experiment_config_sha256,cut.arm_id,cut.arm_code,
              cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256);
        SELECT coalesce(jsonb_agg(dayu_platform._outcome_projection_json_v1(to_jsonb(r)) ORDER BY r.reservation_id),'[]'::jsonb)
        INTO evidence.reservation_rows FROM dayu_platform.shadow_reservations r
        WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,r.arm_id,r.arm_code,
               r.portfolio_id,r.portfolio_version,r.portfolio_sha256)
            =(cut.tenant_id,cut.experiment_id,cut.experiment_version,cut.experiment_config_sha256,cut.arm_id,cut.arm_code,
              cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256);
    END IF;
    IF jsonb_array_length(evidence.cash_rows)<>1 OR jsonb_array_length(evidence.lot_rows)=0
       OR cut.cash_root_sha256 IS DISTINCT FROM
           dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_CASH_HEAD_V1',evidence.cash_rows)
       OR cut.lot_root_sha256 IS DISTINCT FROM
           dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_LOT_HEAD_V1',evidence.lot_rows)
       OR cut.reservation_root_sha256 IS DISTINCT FROM
           dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_RESERVATION_HEAD_V1',evidence.reservation_rows) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- 仅使用通过原 Q85 验证的 Q19/Q20 前缀，核算现金、持仓及当前占用。
    SELECT array_agg(p) INTO postings FROM dayu_platform._held_valuation_ledger_v1(cut,common,base_currency) p;
    SELECT c.* INTO STRICT cash FROM jsonb_populate_recordset(NULL::dayu_platform.shadow_cash_accounts,evidence.cash_rows) c;
    IF cash.currency IS DISTINCT FROM base_currency OR cash.creation_origin IS DISTINCT FROM 'OPENING' OR
       EXISTS (SELECT 1 FROM unnest(postings) p WHERE p.account_kind IN ('CASH_AVAILABLE','CASH_RESERVED')
        AND (p.cash_account_id,p.cash_currency) IS DISTINCT FROM (cash.cash_account_id,base_currency)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT coalesce(sum(p.debit-p.credit),0),
           coalesce(sum(p.debit-p.credit) FILTER (WHERE p.account_kind='CASH_RESERVED'),0)
    INTO cash_amount,held_cash FROM unnest(postings) p WHERE p.account_kind IN ('CASH_AVAILABLE','CASH_RESERVED');
    IF (cash.balance_minor,cash.reserved_minor) IS DISTINCT FROM (cash_amount,held_cash)
       OR cash_amount<0 OR held_cash<0 OR held_cash>cash_amount THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF EXISTS (
        SELECT 1 FROM unnest(postings) p WHERE p.account_kind IN ('CASH_RESERVED','POSITION_RESERVED')
          AND NOT EXISTS (
              SELECT 1 FROM jsonb_populate_recordset(NULL::dayu_platform.shadow_reservations,evidence.reservation_rows) r
              WHERE (p.reservation_id,p.reservation_creation_sha256,p.reservation_purpose,
                     p.reservation_resource_kind,p.reservation_resource_identity_sha256)
                  =(r.reservation_id,r.reservation_creation_sha256,r.reservation_purpose,
                    r.resource_kind,r.resource_identity_sha256)
                AND CASE p.account_kind
                    WHEN 'CASH_RESERVED' THEN (p.cash_account_id,p.cash_currency)=(r.cash_account_id,r.cash_currency)
                    WHEN 'POSITION_RESERVED' THEN (p.position_lot_id,p.position_security_id,p.position_lot_creation_sha256)
                        =(r.position_lot_id,r.position_security_id,r.position_lot_creation_sha256)
                END)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOR reservation IN SELECT r.* FROM
        jsonb_populate_recordset(NULL::dayu_platform.shadow_reservations,evidence.reservation_rows) r
    LOOP
        IF (CASE reservation.resource_kind
            WHEN 'CASH' THEN reservation.reservation_purpose IN ('BUY_CASH_CEILING','SELL_FEE_CASH_CEILING')
                AND (reservation.cash_account_id,reservation.cash_currency)=(cash.cash_account_id,base_currency)
            WHEN 'QUANTITY' THEN reservation.reservation_purpose='SELL_QUANTITY'
                AND EXISTS (SELECT 1 FROM
                    jsonb_populate_recordset(NULL::dayu_platform.shadow_position_lots,evidence.lot_rows) l
                    WHERE (l.lot_id,l.security_id,l.lot_creation_sha256)
                        =(reservation.position_lot_id,reservation.position_security_id,reservation.position_lot_creation_sha256))
            END) IS NOT TRUE THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        SELECT sum(p.debit) AS initial_amount,
               coalesce(sum(p.credit) FILTER (WHERE t.transaction_kind<>'RELEASE'),0) AS filled_amount,
               coalesce(sum(p.credit) FILTER (WHERE t.transaction_kind='RELEASE'),0) AS released_amount,
               sum(p.debit-p.credit) AS remaining_amount
        INTO reservation_totals FROM unnest(postings) p
        JOIN dayu_platform.shadow_ledger_transactions t
            USING (tenant_id,ledger_transaction_id,transaction_version,transaction_fingerprint)
        WHERE p.account_kind IN ('CASH_RESERVED','POSITION_RESERVED')
          AND (p.reservation_id,p.reservation_creation_sha256)
              =(reservation.reservation_id,reservation.reservation_creation_sha256);
        IF (reservation.initial_amount,reservation.filled_amount,reservation.released_amount,reservation.remaining_amount)
           IS DISTINCT FROM (reservation_totals.initial_amount,reservation_totals.filled_amount,
                             reservation_totals.released_amount,reservation_totals.remaining_amount) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END LOOP;
    IF EXISTS (
        SELECT 1 FROM unnest(postings) p WHERE p.account_kind IN ('POSITION_AVAILABLE','POSITION_RESERVED','SETTLEMENT_OBLIGATION')
          AND NOT EXISTS (
              SELECT 1 FROM jsonb_populate_recordset(NULL::dayu_platform.shadow_position_lots,evidence.lot_rows) l
              WHERE (p.account_kind='SETTLEMENT_OBLIGATION' AND (l.lot_id,l.security_id,l.lot_creation_sha256)
                      =(p.obligation_lot_id,p.obligation_security_id,p.obligation_lot_creation_sha256))
                 OR (p.account_kind IN ('POSITION_AVAILABLE','POSITION_RESERVED') AND
                     (l.lot_id,l.security_id,l.lot_creation_sha256)
                      =(p.position_lot_id,p.position_security_id,p.position_lot_creation_sha256)))) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- 只取批准网格中 Q53.as_of_at 的标记。未结算数量由义务分录回勾一次。
    SELECT coalesce(jsonb_agg(dayu_platform._outcome_projection_json_v1(to_jsonb(m)) ORDER BY m.security_id),'[]'::jsonb)
    INTO marks FROM dayu_platform._read_approved_outcome_mark_grid_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_snapshot,p_snapshot_version,p_snapshot_sha
    ) m WHERE m.mark_at=common.as_of_at AND EXISTS (
        SELECT 1 FROM jsonb_populate_recordset(NULL::dayu_platform.shadow_position_lots,evidence.lot_rows) l
        WHERE l.security_id=m.security_id);
    IF replay AND evidence.terminal_marks IS DISTINCT FROM marks THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    evidence.terminal_marks:=marks;
    FOR lot IN SELECT l.* FROM jsonb_populate_recordset(NULL::dayu_platform.shadow_position_lots,evidence.lot_rows) l LOOP
        SELECT coalesce(sum(p.debit-p.credit),0),
               coalesce(sum(p.debit-p.credit) FILTER (WHERE p.account_kind='POSITION_RESERVED'),0),
               coalesce(sum(p.credit) FILTER (WHERE p.account_kind='POSITION_RESERVED'),0)
        INTO position_amount,held_position,sold_position FROM unnest(postings) p
        WHERE p.account_kind IN ('POSITION_AVAILABLE','POSITION_RESERVED') AND
            (p.position_lot_id,p.position_security_id,p.position_lot_creation_sha256)
             =(lot.lot_id,lot.security_id,lot.lot_creation_sha256);
        SELECT coalesce(sum(p.debit-p.credit),0) INTO pending_amount FROM unnest(postings) p
        WHERE p.account_kind='SETTLEMENT_OBLIGATION' AND
            (p.obligation_lot_id,p.obligation_security_id,p.obligation_lot_creation_sha256)
             =(lot.lot_id,lot.security_id,lot.lot_creation_sha256);
        IF (lot.currency,lot.reserved_quantity,lot.settled_quantity,lot.quantity)
           IS DISTINCT FROM (base_currency,held_position,position_amount,position_amount+pending_amount+sold_position)
           OR lot.quantity<=0 OR pending_amount<0 OR held_position<0 OR position_amount<held_position THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        SELECT total + (position_amount+pending_amount)*m.price_minor INTO STRICT total
        FROM jsonb_to_recordset(marks) m(security_id uuid,currency character(3),price_minor numeric)
        WHERE m.security_id=lot.security_id AND m.currency=base_currency
          AND m.price_minor>=0 AND m.price_minor=trunc(m.price_minor);
    END LOOP;

    expected:=ROW(cut.tenant_id,cut.experiment_id,cut.experiment_version,cut.experiment_config_sha256,
        cut.arm_id,cut.arm_code,cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256,
        cut.outcome_snapshot_id,cut.outcome_snapshot_version,cut.outcome_snapshot_sha256,
        cut.horizon_id,cut.cost_cutoff_at,cut.cost_set_id,cut.cost_set_version,cut.cost_set_sha256,cut.evaluation_version,
        cut.ledger_cut_sha256,cut.economic_commit_ordinal,cut.economic_manifest_root_sha256,cut.economic_commit_sha256,
        cash.balance_minor,total,cash.reserved_minor,cut.lot_root_sha256,1,NULL,NULL,
        CASE WHEN replay THEN stored.created_at ELSE clock_timestamp() END)::dayu_platform.shadow_portfolio_snapshots;
    IF NOT isfinite(expected.created_at) OR expected.created_at<common.cut_sealed_at
       OR (common.sealed_at IS NOT NULL AND expected.created_at>common.sealed_at) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    expected.input_manifest_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_HELD_VALUATION_INPUT_V1',
        jsonb_build_array(cut.ledger_cut_sha256,cut.ledger_root_sha256,cut.cash_root_sha256,cut.lot_root_sha256,
            cut.reservation_root_sha256,base_currency,common.valuation_method,marks));
    expected.portfolio_snapshot_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_HELD_VALUATION_ROW_V1',
        dayu_platform._outcome_projection_json_v1(to_jsonb(expected)-'portfolio_snapshot_sha256'));
    IF NOT replay THEN
        INSERT INTO dayu_platform.shadow_portfolio_snapshots AS s SELECT (expected).* RETURNING s.* INTO STRICT stored;
        INSERT INTO dayu_outcome_held.valuation_evidence_v1 VALUES (cut.tenant_id,cut.experiment_id,cut.experiment_version,
            cut.experiment_config_sha256,cut.arm_id,cut.arm_code,cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256,
            cut.outcome_snapshot_id,cut.outcome_snapshot_version,cut.outcome_snapshot_sha256,cut.horizon_id,cut.cost_cutoff_at,
            cut.cost_set_id,cut.cost_set_version,cut.cost_set_sha256,cut.evaluation_version,expected.portfolio_snapshot_sha256,
            evidence.cash_rows,evidence.lot_rows,evidence.reservation_rows,marks);
    END IF;
    IF stored IS DISTINCT FROM expected THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    RETURN stored;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._held_valuation_ledger_v1(dayu_platform.common_outcome_ledger_cuts,
    dayu_platform.common_outcome_snapshots,character) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._generate_held_lot_shadow_portfolio_snapshot_v1(
    uuid,uuid,bigint,character,uuid,bigint,character,varchar,character) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._held_valuation_ledger_v1(dayu_platform.common_outcome_ledger_cuts,
    dayu_platform.common_outcome_snapshots,character),dayu_platform._generate_held_lot_shadow_portfolio_snapshot_v1(
    uuid,uuid,bigint,character,uuid,bigint,character,varchar,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT SELECT,INSERT ON dayu_platform.shadow_portfolio_snapshots TO dayu_platform_function_owner;
