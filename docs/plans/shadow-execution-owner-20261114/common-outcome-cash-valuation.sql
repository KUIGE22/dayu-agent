-- Private O34 cash-only candidate for a single native OPENING cash transaction.
-- O33 owns the cut; fresh O34 must run inside the same observation transaction.
CREATE FUNCTION dayu_platform._generate_cash_only_shadow_portfolio_snapshot_v1(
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
    authority dayu_platform.shadow_projection_receipts%ROWTYPE;
    opening_tx dayu_platform.shadow_ledger_transactions%ROWTYPE;
    postings dayu_platform.shadow_ledger_postings[];
    cash dayu_platform.shadow_cash_accounts%ROWTYPE;
    expected dayu_platform.shadow_portfolio_snapshots%ROWTYPE;
    stored dayu_platform.shadow_portfolio_snapshots%ROWTYPE;
    currency character(3);
    replay boolean;
    invalid constant text:='OUTCOME_CASH_VALUATION_SOURCE_INVALID';
    unsupported constant text:='OUTCOME_CASH_VALUATION_REQUIRES_OPENING_ONLY';
BEGIN
    IF p_tenant IS NULL OR p_tenant IS DISTINCT FROM NULLIF(current_setting('app.tenant_id',true),'')::uuid
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='OUTCOME_CASH_VALUATION_REQUIRES_REPEATABLE_READ';
    END IF;
    SELECT e.cost_base_currency INTO STRICT currency FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha)
      AND e.state='FROZEN' FOR UPDATE;
    SELECT s.* INTO STRICT common FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_snapshot,p_snapshot_version,p_snapshot_sha)
    FOR UPDATE;
    IF common.snapshot_state NOT IN ('CUT_SEALED','SEALED') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='OUTCOME_CASH_VALUATION_REQUIRES_CUT_SEALED';
    END IF;

    -- This is O33's exact retained readback, including the immutable Q85
    -- population and its commitment to Q53. It takes no mutable resource locks.
    SELECT c.* INTO STRICT cut FROM dayu_platform._seal_common_outcome_cut_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_snapshot,p_snapshot_version,p_snapshot_sha
    ) c WHERE c.arm_code=p_arm_code AND c.ledger_cut_sha256=p_ledger_cut_sha;

    SELECT v.* INTO stored FROM dayu_platform.shadow_portfolio_snapshots v
    WHERE (v.tenant_id,v.portfolio_id,v.portfolio_version,v.outcome_snapshot_id,v.outcome_snapshot_version,
           v.horizon_id,v.cost_cutoff_at,v.cost_set_id,v.cost_set_version,v.evaluation_version)
        =(cut.tenant_id,cut.portfolio_id,cut.portfolio_version,cut.outcome_snapshot_id,cut.outcome_snapshot_version,
          cut.horizon_id,cut.cost_cutoff_at,cut.cost_set_id,cut.cost_set_version,cut.evaluation_version);
    replay:=FOUND;
    IF NOT replay THEN
        IF common.snapshot_state IS DISTINCT FROM 'CUT_SEALED' OR common.row_version IS DISTINCT FROM 1 THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='OUTCOME_CASH_VALUATION_REQUIRES_CUT_SEALED';
        END IF;
        IF cut.cut_transaction_snapshot_xid IS DISTINCT FROM pg_current_xact_id_if_assigned()::text::bigint THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='OUTCOME_CASH_VALUATION_REQUIRES_ORIGINAL_CUT_TRANSACTION';
        END IF;
    END IF;

    IF cut.economic_commit_ordinal IS DISTINCT FROM 1::bigint
       OR cut.lot_root_sha256 IS DISTINCT FROM dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_LOT_HEAD_V1','[]'::jsonb)
       OR cut.reservation_root_sha256 IS DISTINCT FROM
            dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_RESERVATION_HEAD_V1','[]'::jsonb) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=unsupported;
    END IF;
    SELECT q.* INTO STRICT authority FROM dayu_platform.shadow_projection_receipts q
    WHERE (q.tenant_id,q.experiment_id,q.experiment_version,q.experiment_config_sha256,
           q.arm_id,q.arm_code,q.portfolio_id,q.portfolio_version,q.portfolio_sha256,
           q.authority_commit_ordinal,q.authority_manifest_root_sha256,q.authority_commit_sha256)
        =(cut.tenant_id,cut.experiment_id,cut.experiment_version,cut.experiment_config_sha256,
          cut.arm_id,cut.arm_code,cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256,
          cut.economic_commit_ordinal,cut.economic_manifest_root_sha256,cut.economic_commit_sha256)
      AND q.subject_kind='ECONOMIC_COMMIT' AND q.economic_operation_kind='OPENING';
    IF EXISTS (
        SELECT 1 FROM dayu_platform.shadow_projection_receipts q
        WHERE (q.tenant_id,q.portfolio_id,q.portfolio_version)=(cut.tenant_id,cut.portfolio_id,cut.portfolio_version)
          AND q.economic_commit_ordinal<=cut.economic_commit_ordinal AND q.subject_kind<>'ECONOMIC_COMMIT'
    ) OR EXISTS (
        SELECT 1 FROM dayu_platform.execution_effect_bundles e
        WHERE (e.tenant_id,e.portfolio_id,e.portfolio_version)=(cut.tenant_id,cut.portfolio_id,cut.portfolio_version)
          AND e.economic_commit_ordinal<=cut.economic_commit_ordinal
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=unsupported;
    END IF;

    -- Strict cardinality is the supported OPENING-only transaction population.
    SELECT t.* INTO STRICT opening_tx FROM dayu_platform.shadow_ledger_transactions t
    WHERE (t.tenant_id,t.experiment_id,t.experiment_version,t.experiment_config_sha256,
           t.arm_id,t.arm_code,t.portfolio_id,t.portfolio_version,t.portfolio_sha256)
        =(cut.tenant_id,cut.experiment_id,cut.experiment_version,cut.experiment_config_sha256,
          cut.arm_id,cut.arm_code,cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256)
      AND t.economic_commit_ordinal<=cut.economic_commit_ordinal;
    SELECT array_agg(p ORDER BY p.posting_ordinal) INTO postings FROM dayu_platform.shadow_ledger_postings p
    WHERE (p.tenant_id,p.ledger_transaction_id,p.transaction_version,p.transaction_fingerprint)
        =(opening_tx.tenant_id,opening_tx.ledger_transaction_id,opening_tx.transaction_version,
          opening_tx.transaction_fingerprint);
    IF ROW(opening_tx.economic_commit_ordinal,opening_tx.economic_transaction_ordinal,opening_tx.transaction_kind,
           opening_tx.currency,opening_tx.created_at)
       IS DISTINCT FROM ROW(cut.economic_commit_ordinal,0,'OPENING',currency,authority.created_at)
       OR opening_tx.security_id IS NOT NULL OR opening_tx.effect_effect_bundle_id IS NOT NULL
       OR NOT isfinite(opening_tx.created_at)
       OR opening_tx.created_at>common.as_of_at OR opening_tx.created_at>common.cutoff_at
       OR opening_tx.transaction_amount_minor<=0 OR cardinality(postings) IS DISTINCT FROM 2
       OR ROW((postings[1]).posting_ordinal,(postings[1]).account_kind,(postings[1]).currency,
              (postings[1]).cash_currency,(postings[1]).debit,(postings[1]).credit)
          IS DISTINCT FROM ROW(0,'CASH_AVAILABLE',currency,currency,opening_tx.transaction_amount_minor,0)
       OR (postings[1]).cash_account_id IS NULL
       OR ROW((postings[2]).posting_ordinal,(postings[2]).account_kind,(postings[2]).currency,
              (postings[2]).system_account_code,(postings[2]).debit,(postings[2]).credit)
          IS DISTINCT FROM ROW(1,'SYSTEM_EQUITY',currency,'OPENING_EQUITY',0,opening_tx.transaction_amount_minor) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._ledger_native_assert_hashes_v1_internal(opening_tx,'OPENING','OPENING_CASH',postings);

    IF NOT replay THEN
        SELECT p.* INTO STRICT portfolio FROM dayu_platform.shadow_portfolios p
        WHERE (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,
               p.arm_id,p.arm_code,p.portfolio_id,p.portfolio_version,p.portfolio_sha256)
            =(cut.tenant_id,cut.experiment_id,cut.experiment_version,cut.experiment_config_sha256,
              cut.arm_id,cut.arm_code,cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256)
        FOR UPDATE;
        IF ROW(portfolio.head_economic_commit_ordinal,portfolio.head_economic_manifest_root_sha256,
               portfolio.head_economic_commit_sha256,portfolio.base_currency)
           IS DISTINCT FROM ROW(cut.economic_commit_ordinal,cut.economic_manifest_root_sha256,
                               cut.economic_commit_sha256,currency)
           OR dayu_platform._outcome_cut_projection_v1(cut) IS DISTINCT FROM cut THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        SELECT c.* INTO STRICT cash FROM dayu_platform.shadow_cash_accounts c
        WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,
               c.arm_id,c.arm_code,c.portfolio_id,c.portfolio_version,c.portfolio_sha256)
            =(cut.tenant_id,cut.experiment_id,cut.experiment_version,cut.experiment_config_sha256,
              cut.arm_id,cut.arm_code,cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256);
        IF ROW(cash.cash_account_id,cash.currency,cash.creation_origin,cash.balance_minor,cash.reserved_minor,
               cash.ledger_cursor,cash.row_version)
           IS DISTINCT FROM ROW((postings[1]).cash_account_id,currency,'OPENING',opening_tx.transaction_amount_minor,
                               0,0::bigint,0::bigint)
           OR NOT isfinite(cash.created_at)
           OR cash.created_at>common.as_of_at OR cash.created_at>common.cutoff_at THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END IF;

    expected:=ROW(cut.tenant_id,cut.experiment_id,cut.experiment_version,cut.experiment_config_sha256,
        cut.arm_id,cut.arm_code,cut.portfolio_id,cut.portfolio_version,cut.portfolio_sha256,
        cut.outcome_snapshot_id,cut.outcome_snapshot_version,cut.outcome_snapshot_sha256,
        cut.horizon_id,cut.cost_cutoff_at,cut.cost_set_id,cut.cost_set_version,cut.cost_set_sha256,cut.evaluation_version,
        cut.ledger_cut_sha256,cut.economic_commit_ordinal,cut.economic_manifest_root_sha256,cut.economic_commit_sha256,
        opening_tx.transaction_amount_minor,0,0,cut.lot_root_sha256,1,NULL,NULL,
        CASE WHEN replay THEN stored.created_at ELSE clock_timestamp() END)::dayu_platform.shadow_portfolio_snapshots;
    IF NOT isfinite(expected.created_at) OR expected.created_at<common.cut_sealed_at
       OR (common.sealed_at IS NOT NULL AND expected.created_at>common.sealed_at) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    expected.input_manifest_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_CASH_OPENING_INPUT_V1',
        jsonb_build_array(cut.ledger_cut_sha256,cut.ledger_root_sha256,cut.cash_root_sha256,
            cut.lot_root_sha256,cut.reservation_root_sha256,opening_tx.transaction_fingerprint,
            (postings[1]).cash_account_id,currency,common.valuation_method,
            dayu_platform.knowledge_timestamp_json_v1(common.as_of_at)::jsonb,
            dayu_platform.knowledge_timestamp_json_v1(common.cutoff_at)::jsonb));
    expected.portfolio_snapshot_sha256:=dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_CASH_OPENING_SNAPSHOT_V1',
        dayu_platform._outcome_projection_json_v1(to_jsonb(expected)-'portfolio_snapshot_sha256'));
    IF NOT replay THEN
        INSERT INTO dayu_platform.shadow_portfolio_snapshots AS v SELECT (expected).*
        RETURNING v.* INTO STRICT stored;
    END IF;
    IF stored IS DISTINCT FROM expected THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN stored;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._generate_cash_only_shadow_portfolio_snapshot_v1(
    uuid,uuid,bigint,character,uuid,bigint,character,varchar,character) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._generate_cash_only_shadow_portfolio_snapshot_v1(
    uuid,uuid,bigint,character,uuid,bigint,character,varchar,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT SELECT,INSERT ON dayu_platform.shadow_portfolio_snapshots TO dayu_platform_function_owner;

-- This owner can be installed before the independent O33 final-stage guards.
CREATE TRIGGER outcome_cash_snapshot_no_change_v1 BEFORE UPDATE OR DELETE
ON dayu_platform.shadow_portfolio_snapshots FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER outcome_cash_snapshot_no_truncate_v1 BEFORE TRUNCATE
ON dayu_platform.shadow_portfolio_snapshots FOR EACH STATEMENT
EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.shadow_portfolio_snapshots ENABLE ALWAYS TRIGGER outcome_cash_snapshot_no_change_v1;
ALTER TABLE dayu_platform.shadow_portfolio_snapshots ENABLE ALWAYS TRIGGER outcome_cash_snapshot_no_truncate_v1;
