-- Private pre-effect source for the first Q0 BUY candidate. The caller must
-- hold the upstream O26 locks and retain this transaction through its decision.
CREATE FUNCTION dayu_platform._read_o26_eligible_opening_v1(
    p_tenant pg_catalog.uuid, p_experiment pg_catalog.uuid, p_experiment_version pg_catalog.int8,
    p_experiment_sha pg_catalog.bpchar, p_arm pg_catalog.uuid, p_arm_code pg_catalog.varchar,
    p_portfolio pg_catalog.uuid, p_portfolio_version pg_catalog.int8, p_portfolio_sha pg_catalog.bpchar
)
RETURNS TABLE (
    portfolio dayu_platform.shadow_portfolios,
    cash dayu_platform.shadow_cash_accounts,
    lots dayu_platform.shadow_position_lots[],
    genesis dayu_platform.shadow_projection_receipts,
    opening dayu_platform.shadow_projection_receipts,
    transactions dayu_platform.shadow_ledger_transactions[],
    postings dayu_platform.shadow_ledger_postings[],
    as_of_at pg_catalog.timestamptz
)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $opening$
DECLARE
    lot dayu_platform.shadow_position_lots%ROWTYPE;
    tx dayu_platform.shadow_ledger_transactions%ROWTYPE;
    tx_postings dayu_platform.shadow_ledger_postings[];
    seen_lot_ids uuid[]:=ARRAY[]::uuid[];
    tx_role text;
    ordinal integer:=0;
    scope_value json;
    scope_bytes bytea;
    genesis_seed bytea;
    opening_seed bytea;
    commit_seed bytea;
    invalid constant text:='O26_ELIGIBLE_OPENING_SOURCE_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR pg_my_temp_schema()<>0
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR p_tenant IS NULL
       OR NULLIF(current_setting('app.tenant_id',true),'') IS DISTINCT FROM p_tenant::text THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='O26_ELIGIBLE_OPENING_REQUIRES_REPEATABLE_READ';
    END IF;
    IF (p_arm_code IN ('Q0','A1','A2')) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- The native ledger serializes all same-portfolio economic changes on Q15.
    SELECT p.* INTO STRICT portfolio
    FROM dayu_platform.shadow_portfolios p
    WHERE (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256,
           p.arm_id,p.arm_code,p.portfolio_id,p.portfolio_version,p.portfolio_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,
          p_arm,p_arm_code,p_portfolio,p_portfolio_version,p_portfolio_sha)
    FOR UPDATE;
    IF portfolio.state IS DISTINCT FROM 'OPEN' OR portfolio.head_economic_commit_ordinal IS DISTINCT FROM 1 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT c.* INTO STRICT cash
    FROM dayu_platform.shadow_cash_accounts c
    WHERE (c.tenant_id,c.portfolio_id,c.portfolio_version)=(p_tenant,p_portfolio,p_portfolio_version)
    FOR UPDATE;
    IF ROW(cash.experiment_id,cash.experiment_version,cash.experiment_config_sha256,
           cash.arm_id,cash.arm_code,cash.portfolio_sha256,cash.currency,
           cash.creation_origin,cash.row_version,cash.ledger_cursor,cash.reserved_minor)
        IS DISTINCT FROM ROW(p_experiment,p_experiment_version,p_experiment_sha,
           p_arm,p_arm_code,p_portfolio_sha,portfolio.base_currency,'OPENING',0,0,0) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    lots:=ARRAY[]::dayu_platform.shadow_position_lots[];
    FOR lot IN
        SELECT l.* FROM dayu_platform.shadow_position_lots l
        WHERE (l.tenant_id,l.portfolio_id,l.portfolio_version)=(p_tenant,p_portfolio,p_portfolio_version)
        ORDER BY l.lot_id FOR UPDATE
    LOOP
        IF ROW(lot.experiment_id,lot.experiment_version,lot.experiment_config_sha256,
               lot.arm_id,lot.arm_code,lot.portfolio_sha256,lot.currency,
               lot.creation_origin,lot.row_version,lot.settled_quantity,lot.reserved_quantity)
            IS DISTINCT FROM ROW(p_experiment,p_experiment_version,p_experiment_sha,
               p_arm,p_arm_code,p_portfolio_sha,cash.currency,'OPENING',0,lot.quantity,0) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        lots:=array_append(lots,lot);
    END LOOP;

    IF EXISTS (
        SELECT 1 FROM dayu_platform.shadow_reservations r
        WHERE (r.tenant_id,r.portfolio_id,r.portfolio_version)=(p_tenant,p_portfolio,p_portfolio_version)
    ) OR EXISTS (
        SELECT 1 FROM dayu_platform.execution_effect_bundles e
        WHERE (e.tenant_id,e.portfolio_id,e.portfolio_version)=(p_tenant,p_portfolio,p_portfolio_version)
    ) OR (
        SELECT count(*) FROM dayu_platform.shadow_projection_receipts r
        WHERE (r.tenant_id,r.portfolio_id,r.portfolio_version)=(p_tenant,p_portfolio,p_portfolio_version)
          AND r.subject_kind='ECONOMIC_COMMIT'
    )<>2 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT r.* INTO STRICT opening FROM dayu_platform.shadow_projection_receipts r
    WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,
           r.arm_id,r.arm_code,r.portfolio_id,r.portfolio_version,r.portfolio_sha256,
           r.authority_commit_ordinal,r.authority_manifest_root_sha256,r.authority_commit_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_arm,p_arm_code,
          p_portfolio,p_portfolio_version,p_portfolio_sha,portfolio.head_economic_commit_ordinal,
          portfolio.head_economic_manifest_root_sha256,portfolio.head_economic_commit_sha256)
      AND r.subject_kind='ECONOMIC_COMMIT' AND r.economic_operation_kind='OPENING';
    SELECT r.* INTO STRICT genesis FROM dayu_platform.shadow_projection_receipts r
    WHERE (r.tenant_id,r.experiment_id,r.experiment_version,r.experiment_config_sha256,
           r.arm_id,r.arm_code,r.portfolio_id,r.portfolio_version,r.portfolio_sha256,
           r.authority_commit_ordinal,r.authority_manifest_root_sha256,r.authority_commit_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_arm,p_arm_code,
          p_portfolio,p_portfolio_version,p_portfolio_sha,opening.prior_commit_ordinal,
          opening.prior_manifest_root_sha256,opening.prior_commit_sha256)
      AND r.subject_kind='ECONOMIC_COMMIT' AND r.economic_operation_kind='ECONOMIC_GENESIS'
      AND r.authority_commit_ordinal=0;

    -- Recompute the original O44 authority and receipt digests without calling a writer.
    scope_value:=json_build_object(
        'tenant_id',portfolio.tenant_id,'experiment_id',portfolio.experiment_id,
        'experiment_version',portfolio.experiment_version,'experiment_config_sha256',portfolio.experiment_config_sha256,
        'arm_id',portfolio.arm_id,'arm_code',portfolio.arm_code,'portfolio_id',portfolio.portfolio_id,
        'portfolio_version',portfolio.portfolio_version,'portfolio_sha256',portfolio.portfolio_sha256);
    scope_bytes:=dayu_platform.encode_pg_retained_json_value_v1(scope_value,1);
    genesis_seed:=scope_bytes||convert_to(':ECONOMIC_GENESIS','UTF8');
    opening_seed:=dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
        scope_value,opening.prior_commit_ordinal,opening.prior_manifest_root_sha256,
        opening.prior_commit_sha256,opening.economic_operation_key_sha256,opening.economic_operation_kind,
        opening.economic_business_manifest_sha256,dayu_platform.knowledge_timestamp_json_v1(opening.created_at)::json),1);
    commit_seed:=dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
        scope_value,opening.economic_commit_ordinal,opening.economic_manifest_root_sha256,
        opening.economic_operation_key_sha256,opening.economic_operation_kind,opening.economic_business_manifest_sha256),1);
    IF num_nonnulls(genesis.prior_commit_ordinal,genesis.prior_manifest_root_sha256,genesis.prior_commit_sha256)<>0
       OR ROW(genesis.economic_commit_ordinal,genesis.economic_manifest_root_sha256,genesis.economic_commit_sha256)
          IS DISTINCT FROM ROW(0,
              dayu_platform._economic_hash_v1_internal('DAYU_ECONOMIC_GENESIS_MANIFEST_V1',genesis_seed),
              dayu_platform._economic_hash_v1_internal('DAYU_ECONOMIC_GENESIS_COMMIT_V1',genesis_seed))
       OR ROW(genesis.economic_commit_ordinal,genesis.economic_manifest_root_sha256,genesis.economic_commit_sha256)
          IS DISTINCT FROM ROW(genesis.authority_commit_ordinal,genesis.authority_manifest_root_sha256,genesis.authority_commit_sha256)
       OR ROW(opening.economic_commit_ordinal,opening.economic_manifest_root_sha256,opening.economic_commit_sha256)
          IS DISTINCT FROM ROW(opening.authority_commit_ordinal,opening.authority_manifest_root_sha256,opening.authority_commit_sha256)
       OR ROW(opening.economic_manifest_root_sha256,opening.economic_commit_sha256)
          IS DISTINCT FROM ROW(
              dayu_platform._economic_hash_v1_internal('DAYU_ECONOMIC_MANIFEST_ROOT_V1',opening_seed),
              dayu_platform._economic_hash_v1_internal('DAYU_ECONOMIC_COMMIT_V1',commit_seed))
       OR genesis.projection_receipt_id IS DISTINCT FROM dayu_platform._economic_uuid_v1_internal(
          scope_bytes||convert_to(':'||genesis.economic_operation_key_sha256::text||':ECONOMIC_COMMIT','UTF8'))
       OR opening.projection_receipt_id IS DISTINCT FROM dayu_platform._economic_uuid_v1_internal(
          scope_bytes||convert_to(':'||opening.economic_operation_key_sha256::text||':ECONOMIC_COMMIT','UTF8'))
       OR genesis.projection_receipt_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
          'DAYU_SHADOW_PROJECTION_RECEIPT_V1',convert_to(dayu_platform._economic_q074_hash_json_v1_internal(genesis),'UTF8'))
       OR opening.projection_receipt_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
          'DAYU_SHADOW_PROJECTION_RECEIPT_V1',convert_to(dayu_platform._economic_q074_hash_json_v1_internal(opening),'UTF8'))
       OR NOT isfinite(genesis.created_at) OR NOT isfinite(opening.created_at)
       OR NOT isfinite(portfolio.created_at) OR NOT isfinite(cash.created_at)
       OR portfolio.created_at>genesis.created_at OR genesis.created_at>opening.created_at
       OR cash.created_at>opening.created_at
       OR EXISTS (
           SELECT 1 FROM unnest(lots) l
           WHERE NOT isfinite(l.created_at) OR l.created_at>opening.created_at
       ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- Q19/Q20 are immutable under the original profile. Verify the whole prefix,
    -- with cash first, one transaction per locked lot, and two ordered postings each.
    transactions:=ARRAY[]::dayu_platform.shadow_ledger_transactions[];
    postings:=ARRAY[]::dayu_platform.shadow_ledger_postings[];
    FOR tx IN
        SELECT t.* FROM dayu_platform.shadow_ledger_transactions t
        WHERE (t.tenant_id,t.portfolio_id,t.portfolio_version)=(p_tenant,p_portfolio,p_portfolio_version)
        ORDER BY t.economic_transaction_ordinal
    LOOP
        IF ROW(tx.experiment_id,tx.experiment_version,tx.experiment_config_sha256,
               tx.arm_id,tx.arm_code,tx.portfolio_sha256,tx.currency,tx.transaction_kind,
               tx.economic_commit_ordinal,tx.economic_manifest_root_sha256,tx.economic_commit_sha256,
               tx.economic_transaction_ordinal,tx.created_at)
            IS DISTINCT FROM ROW(p_experiment,p_experiment_version,p_experiment_sha,
               p_arm,p_arm_code,p_portfolio_sha,cash.currency,'OPENING',
               opening.authority_commit_ordinal,opening.authority_manifest_root_sha256,opening.authority_commit_sha256,
               ordinal,opening.created_at) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        SELECT array_agg(p ORDER BY p.posting_ordinal) INTO tx_postings
        FROM dayu_platform.shadow_ledger_postings p
        WHERE (p.tenant_id,p.ledger_transaction_id,p.transaction_version)
            =(tx.tenant_id,tx.ledger_transaction_id,tx.transaction_version);
        IF cardinality(tx_postings) IS DISTINCT FROM 2
           OR ROW((tx_postings[2]).posting_ordinal,(tx_postings[2]).account_kind,
                  (tx_postings[2]).system_account_code,(tx_postings[2]).debit,(tx_postings[2]).credit)
              IS DISTINCT FROM ROW(1,'SYSTEM_EQUITY','OPENING_EQUITY',0,tx.transaction_amount_minor) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;

        IF ordinal=0 THEN
            IF tx.security_id IS NOT NULL OR tx.transaction_amount_minor IS DISTINCT FROM cash.balance_minor
               OR ROW((tx_postings[1]).posting_ordinal,(tx_postings[1]).account_kind,
                      (tx_postings[1]).cash_account_id,(tx_postings[1]).cash_currency,
                      (tx_postings[1]).debit,(tx_postings[1]).credit)
                  IS DISTINCT FROM ROW(0,'CASH_AVAILABLE',cash.cash_account_id,cash.currency,cash.balance_minor,0) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            tx_role:='OPENING_CASH';
        ELSE
            SELECT l.* INTO STRICT lot FROM unnest(lots) l
            WHERE l.lot_id=(tx_postings[1]).position_lot_id;
            IF lot.lot_id=ANY(seen_lot_ids)
               OR ROW(tx.security_id,tx.transaction_amount_minor) IS DISTINCT FROM ROW(lot.security_id,lot.quantity)
               OR ROW((tx_postings[1]).posting_ordinal,(tx_postings[1]).account_kind,
                      (tx_postings[1]).position_security_id,(tx_postings[1]).position_lot_creation_sha256,
                      (tx_postings[1]).debit,(tx_postings[1]).credit)
                  IS DISTINCT FROM ROW(0,'POSITION_AVAILABLE',lot.security_id,lot.lot_creation_sha256,lot.quantity,0) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            seen_lot_ids:=array_append(seen_lot_ids,lot.lot_id);
            tx_role:='OPENING_POSITION';
        END IF;
        PERFORM dayu_platform._ledger_native_assert_hashes_v1_internal(tx,'OPENING',tx_role,tx_postings);
        PERFORM dayu_platform._ledger_original_relations_v2(tx.tenant_id,tx.ledger_transaction_id,tx.transaction_version);
        transactions:=array_append(transactions,tx);
        postings:=array_cat(postings,tx_postings);
        ordinal:=ordinal+1;
    END LOOP;
    IF ordinal IS DISTINCT FROM 1+cardinality(lots) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    as_of_at:=opening.created_at;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$opening$;

ALTER FUNCTION dayu_platform._read_o26_eligible_opening_v1(
    pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.uuid,pg_catalog.varchar,
    pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar
) OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_o26_eligible_opening_v1(
    pg_catalog.uuid,pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar,pg_catalog.uuid,pg_catalog.varchar,
    pg_catalog.uuid,pg_catalog.int8,pg_catalog.bpchar
) FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
