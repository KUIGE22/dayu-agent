-- 首笔 BUY 的资金准入。调用方持有同一事务直到后续 ADMISSION 或回滚。
-- 复用已安装原 O44/O14 所有者权限，不向应用或审计角色授予新写权限。
CREATE FUNCTION dayu_shadow_execution._read_locked_buy_funding_v1(
    p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint,p_raw_lease_token text
)
RETURNS TABLE (
    cash_account_id uuid,cash_balance_minor numeric,cash_reserved_minor numeric,reserve_ceiling_minor numeric,
    available_cash_minor numeric,portfolio_economic_ordinal bigint,portfolio_economic_sha256 char(64),
    cash_row_version bigint,cash_projection_sha256 char(64)
)
LANGUAGE plpgsql VOLATILE SECURITY DEFINER CALLED ON NULL INPUT PARALLEL UNSAFE
SET search_path=pg_catalog,dayu_shadow_execution,dayu_platform,pg_temp SET row_security=on SET TimeZone='UTC'
AS $funding$
DECLARE
    initial record;
    inputs record;
    portfolio dayu_platform.shadow_portfolios%ROWTYPE;
    cash dayu_platform.shadow_cash_accounts%ROWTYPE;
    lot dayu_platform.shadow_position_lots%ROWTYPE;
    head dayu_platform.shadow_projection_receipts%ROWTYPE;
    genesis dayu_platform.shadow_projection_receipts%ROWTYPE;
    opening_tx dayu_platform.shadow_ledger_transactions%ROWTYPE;
    postings dayu_platform.shadow_ledger_postings[];
    held_quantity numeric:=0;
    position_count bigint:=0;
    lot_ids uuid[]:=ARRAY[]::uuid[];
    scope_value json;
    scope_bytes bytea;
    genesis_seed bytea;
    opening_seed bytea;
    opening_commit_seed bytea;
BEGIN
    IF pg_catalog.pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501', MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    PERFORM dayu_shadow_execution._admit_execution_claim_v1(
        p_tenant,p_request,p_job,p_attempt,p_fence,p_raw_lease_token);
    SELECT * INTO STRICT initial FROM dayu_shadow_execution._read_single_buy_population_v1(p_tenant,p_request);

    -- Q15 先于同组合 Q16 和按 UUID 排序的 Q17，使用原账本的资源锁顺序。
    SELECT x.* INTO STRICT portfolio FROM dayu_platform.shadow_portfolios x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.arm_id,x.arm_code,
           x.portfolio_id,x.portfolio_version,x.portfolio_sha256)
        = ((initial.line).tenant_id,(initial.line).experiment_id,(initial.line).experiment_version,
           (initial.line).experiment_config_sha256,(initial.line).arm_id,(initial.line).arm_code,
           (initial.line).portfolio_id,(initial.line).portfolio_version,(initial.line).portfolio_sha256)
    FOR UPDATE;
    SELECT x.* INTO STRICT cash FROM dayu_platform.shadow_cash_accounts x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.arm_id,x.arm_code,
           x.portfolio_id,x.portfolio_version,x.portfolio_sha256,x.currency)
        = (portfolio.tenant_id,portfolio.experiment_id,portfolio.experiment_version,portfolio.experiment_config_sha256,
           portfolio.arm_id,portfolio.arm_code,portfolio.portfolio_id,portfolio.portfolio_version,
           portfolio.portfolio_sha256,portfolio.base_currency)
    FOR UPDATE;
    FOR lot IN
        SELECT x.* FROM dayu_platform.shadow_position_lots x
        WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.arm_id,x.arm_code,
               x.portfolio_id,x.portfolio_version,x.portfolio_sha256)
            = (portfolio.tenant_id,portfolio.experiment_id,portfolio.experiment_version,portfolio.experiment_config_sha256,
               portfolio.arm_id,portfolio.arm_code,portfolio.portfolio_id,portfolio.portfolio_version,
               portfolio.portfolio_sha256)
        ORDER BY x.lot_id FOR UPDATE
    LOOP
        IF lot.currency IS DISTINCT FROM cash.currency OR lot.creation_origin IS DISTINCT FROM 'OPENING'
           OR lot.row_version<>0 OR lot.quantity<>lot.settled_quantity OR lot.reserved_quantity<>0 THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SHADOW_BUY_OPENING_RESOURCE_INVALID';
        END IF;
        lot_ids:=pg_catalog.array_append(lot_ids,lot.lot_id);
        IF lot.security_id=(initial.line).security_id THEN held_quantity:=held_quantity+lot.quantity; END IF;
    END LOOP;

    -- 锁等待后从原 Job、actor 授权和原生来源重新读取。
    SELECT * INTO STRICT inputs FROM dayu_shadow_execution._read_buy_claim_economic_inputs_v1(
        p_tenant,p_request,p_job,p_attempt,p_fence,p_raw_lease_token);
    IF ROW(inputs.proposal,inputs.line,inputs.risk) IS DISTINCT FROM ROW(initial.proposal,initial.line,initial.risk)
       OR portfolio.state IS DISTINCT FROM 'OPEN' OR portfolio.head_economic_commit_ordinal<>1
       OR cash.creation_origin IS DISTINCT FROM 'OPENING' OR cash.row_version<>0
       OR cash.ledger_cursor<>0 OR cash.reserved_minor<>0 OR cash.currency IS DISTINCT FROM inputs.currency
       OR held_quantity IS DISTINCT FROM (inputs.risk).current_quantity THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SHADOW_BUY_OPENING_RESOURCE_INVALID';
    END IF;

    SELECT x.* INTO STRICT head FROM dayu_platform.shadow_projection_receipts x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.arm_id,x.arm_code,
           x.portfolio_id,x.portfolio_version,x.portfolio_sha256,x.authority_commit_ordinal,
           x.authority_manifest_root_sha256,x.authority_commit_sha256)
        = (portfolio.tenant_id,portfolio.experiment_id,portfolio.experiment_version,portfolio.experiment_config_sha256,
           portfolio.arm_id,portfolio.arm_code,portfolio.portfolio_id,portfolio.portfolio_version,
           portfolio.portfolio_sha256,portfolio.head_economic_commit_ordinal,
           portfolio.head_economic_manifest_root_sha256,portfolio.head_economic_commit_sha256)
      AND x.subject_kind='ECONOMIC_COMMIT' AND x.economic_operation_kind='OPENING';
    SELECT x.* INTO STRICT genesis FROM dayu_platform.shadow_projection_receipts x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.arm_id,x.arm_code,
           x.portfolio_id,x.portfolio_version,x.portfolio_sha256,x.authority_commit_ordinal,
           x.authority_manifest_root_sha256,x.authority_commit_sha256)
        = (head.tenant_id,head.experiment_id,head.experiment_version,head.experiment_config_sha256,
           head.arm_id,head.arm_code,head.portfolio_id,head.portfolio_version,head.portfolio_sha256,
           head.prior_commit_ordinal,head.prior_manifest_root_sha256,head.prior_commit_sha256)
      AND x.subject_kind='ECONOMIC_COMMIT' AND x.economic_operation_kind='ECONOMIC_GENESIS'
      AND x.authority_commit_ordinal=0;
    -- 同原 O44 的经济前驱验证，重算创世、开仓头和各自的确定性回执。
    scope_value:=pg_catalog.json_build_object(
        'tenant_id',portfolio.tenant_id,'experiment_id',portfolio.experiment_id,
        'experiment_version',portfolio.experiment_version,'experiment_config_sha256',portfolio.experiment_config_sha256,
        'arm_id',portfolio.arm_id,'arm_code',portfolio.arm_code,'portfolio_id',portfolio.portfolio_id,
        'portfolio_version',portfolio.portfolio_version,'portfolio_sha256',portfolio.portfolio_sha256);
    scope_bytes:=dayu_platform.encode_pg_retained_json_value_v1(scope_value,1);
    genesis_seed:=scope_bytes||pg_catalog.convert_to(':ECONOMIC_GENESIS','UTF8');
    opening_seed:=dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_array(
        scope_value,head.prior_commit_ordinal,head.prior_manifest_root_sha256,head.prior_commit_sha256,
        head.economic_operation_key_sha256,head.economic_operation_kind,head.economic_business_manifest_sha256,
        dayu_platform.knowledge_timestamp_json_v1(head.created_at)::json),1);
    opening_commit_seed:=dayu_platform.encode_pg_retained_json_value_v1(pg_catalog.json_build_array(
        scope_value,head.economic_commit_ordinal,head.economic_manifest_root_sha256,head.economic_operation_key_sha256,
        head.economic_operation_kind,head.economic_business_manifest_sha256),1);
    IF ROW(genesis.economic_commit_ordinal,genesis.economic_manifest_root_sha256,genesis.economic_commit_sha256)
          IS DISTINCT FROM ROW(0::bigint,dayu_platform._economic_hash_v1_internal('DAYU_ECONOMIC_GENESIS_MANIFEST_V1',genesis_seed),
                               dayu_platform._economic_hash_v1_internal('DAYU_ECONOMIC_GENESIS_COMMIT_V1',genesis_seed))
       OR num_nonnulls(genesis.prior_commit_ordinal,genesis.prior_manifest_root_sha256,genesis.prior_commit_sha256)<>0
       OR ROW(head.economic_commit_ordinal,head.economic_manifest_root_sha256,head.economic_commit_sha256)
          IS DISTINCT FROM ROW(head.authority_commit_ordinal,head.authority_manifest_root_sha256,head.authority_commit_sha256)
       OR ROW(head.economic_manifest_root_sha256,head.economic_commit_sha256)
          IS DISTINCT FROM ROW(dayu_platform._economic_hash_v1_internal('DAYU_ECONOMIC_MANIFEST_ROOT_V1',opening_seed),
                               dayu_platform._economic_hash_v1_internal('DAYU_ECONOMIC_COMMIT_V1',opening_commit_seed))
       OR head.projection_receipt_id IS DISTINCT FROM dayu_platform._economic_uuid_v1_internal(
           scope_bytes||pg_catalog.convert_to(':'||head.economic_operation_key_sha256::text||':ECONOMIC_COMMIT','UTF8'))
       OR genesis.projection_receipt_id IS DISTINCT FROM dayu_platform._economic_uuid_v1_internal(
           scope_bytes||pg_catalog.convert_to(':'||genesis.economic_operation_key_sha256::text||':ECONOMIC_COMMIT','UTF8'))
       OR (SELECT count(*) FROM dayu_platform.shadow_projection_receipts x
           WHERE (x.tenant_id,x.portfolio_id,x.portfolio_version)=(p_tenant,portfolio.portfolio_id,portfolio.portfolio_version)
             AND x.subject_kind='ECONOMIC_COMMIT')<>2
       OR head.projection_receipt_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
           'DAYU_SHADOW_PROJECTION_RECEIPT_V1',pg_catalog.convert_to(
               dayu_platform._economic_q074_hash_json_v1_internal(head),'UTF8'))
       OR genesis.projection_receipt_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
           'DAYU_SHADOW_PROJECTION_RECEIPT_V1',pg_catalog.convert_to(
               dayu_platform._economic_q074_hash_json_v1_internal(genesis),'UTF8')) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SHADOW_BUY_OPENING_AUTHORITY_INVALID';
    END IF;

    SELECT x.* INTO STRICT opening_tx FROM dayu_platform.shadow_ledger_transactions x
    WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.arm_id,x.arm_code,
           x.portfolio_id,x.portfolio_version,x.portfolio_sha256)
        = (head.tenant_id,head.experiment_id,head.experiment_version,head.experiment_config_sha256,head.arm_id,
           head.arm_code,head.portfolio_id,head.portfolio_version,head.portfolio_sha256)
      AND x.security_id IS NULL;
    SELECT pg_catalog.array_agg(x ORDER BY x.posting_ordinal) INTO postings
    FROM dayu_platform.shadow_ledger_postings x
    WHERE (x.tenant_id,x.ledger_transaction_id,x.transaction_version,x.transaction_fingerprint)
        = (opening_tx.tenant_id,opening_tx.ledger_transaction_id,opening_tx.transaction_version,
           opening_tx.transaction_fingerprint);
    IF ROW(opening_tx.economic_commit_ordinal,opening_tx.economic_manifest_root_sha256,opening_tx.economic_commit_sha256,
           opening_tx.transaction_kind,opening_tx.economic_transaction_ordinal,opening_tx.transaction_amount_minor,
           opening_tx.currency,opening_tx.created_at)
        IS DISTINCT FROM ROW(head.authority_commit_ordinal,head.authority_manifest_root_sha256,head.authority_commit_sha256,
           'OPENING',0,cash.balance_minor,cash.currency,head.created_at)
       OR pg_catalog.cardinality(postings) IS DISTINCT FROM 2
       OR ROW((postings[1]).posting_ordinal,(postings[1]).account_kind,(postings[1]).cash_account_id,
              (postings[1]).cash_currency,(postings[1]).debit,(postings[1]).credit)
          IS DISTINCT FROM ROW(0,'CASH_AVAILABLE',cash.cash_account_id,cash.currency,cash.balance_minor,0)
       OR ROW((postings[2]).posting_ordinal,(postings[2]).account_kind,(postings[2]).system_account_code,
              (postings[2]).debit,(postings[2]).credit)
          IS DISTINCT FROM ROW(1,'SYSTEM_EQUITY','OPENING_EQUITY',0,cash.balance_minor) THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SHADOW_BUY_OPENING_LEDGER_INVALID';
    END IF;
    PERFORM dayu_platform._ledger_native_assert_hashes_v1_internal(opening_tx,'OPENING','OPENING_CASH',postings);
    PERFORM dayu_platform._ledger_original_relations_v2(
        opening_tx.tenant_id,opening_tx.ledger_transaction_id,opening_tx.transaction_version);
    FOR lot IN SELECT x.* FROM dayu_platform.shadow_position_lots x
        WHERE x.tenant_id=p_tenant AND x.lot_id=ANY(lot_ids) ORDER BY x.lot_id
    LOOP
        SELECT x.* INTO STRICT opening_tx FROM dayu_platform.shadow_ledger_transactions x
        WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,x.arm_id,x.arm_code,
               x.portfolio_id,x.portfolio_version,x.portfolio_sha256,x.security_id)
            = (head.tenant_id,head.experiment_id,head.experiment_version,head.experiment_config_sha256,head.arm_id,
               head.arm_code,head.portfolio_id,head.portfolio_version,head.portfolio_sha256,lot.security_id)
          AND EXISTS (SELECT 1 FROM dayu_platform.shadow_ledger_postings p
              WHERE (p.tenant_id,p.ledger_transaction_id,p.transaction_version,p.transaction_fingerprint,
                     p.posting_ordinal,p.position_lot_id)
                  = (x.tenant_id,x.ledger_transaction_id,x.transaction_version,x.transaction_fingerprint,0,lot.lot_id));
        SELECT pg_catalog.array_agg(x ORDER BY x.posting_ordinal) INTO postings
        FROM dayu_platform.shadow_ledger_postings x
        WHERE (x.tenant_id,x.ledger_transaction_id,x.transaction_version,x.transaction_fingerprint)
            = (opening_tx.tenant_id,opening_tx.ledger_transaction_id,opening_tx.transaction_version,
               opening_tx.transaction_fingerprint);
        IF ROW(opening_tx.economic_commit_ordinal,opening_tx.economic_manifest_root_sha256,opening_tx.economic_commit_sha256,
               opening_tx.transaction_kind,opening_tx.transaction_amount_minor,opening_tx.currency,opening_tx.created_at)
            IS DISTINCT FROM ROW(head.authority_commit_ordinal,head.authority_manifest_root_sha256,head.authority_commit_sha256,
               'OPENING',lot.quantity,lot.currency,head.created_at)
           OR pg_catalog.cardinality(postings) IS DISTINCT FROM 2
           OR ROW((postings[1]).posting_ordinal,(postings[1]).account_kind,(postings[1]).position_lot_id,
                  (postings[1]).position_security_id,(postings[1]).position_lot_creation_sha256,
                  (postings[1]).debit,(postings[1]).credit)
              IS DISTINCT FROM ROW(0,'POSITION_AVAILABLE',lot.lot_id,lot.security_id,lot.lot_creation_sha256,lot.quantity,0)
           OR ROW((postings[2]).posting_ordinal,(postings[2]).account_kind,(postings[2]).system_account_code,
                  (postings[2]).debit,(postings[2]).credit)
              IS DISTINCT FROM ROW(1,'SYSTEM_EQUITY','OPENING_EQUITY',0,lot.quantity) THEN
            RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SHADOW_BUY_OPENING_LEDGER_INVALID';
        END IF;
        PERFORM dayu_platform._ledger_native_assert_hashes_v1_internal(opening_tx,'OPENING','OPENING_POSITION',postings);
        PERFORM dayu_platform._ledger_original_relations_v2(
            opening_tx.tenant_id,opening_tx.ledger_transaction_id,opening_tx.transaction_version);
        position_count:=position_count+1;
    END LOOP;
    IF (SELECT count(*) FROM dayu_platform.shadow_ledger_transactions x
        WHERE (x.tenant_id,x.portfolio_id,x.portfolio_version)=(p_tenant,portfolio.portfolio_id,portfolio.portfolio_version))
           <>position_count+1
       OR EXISTS (SELECT 1 FROM dayu_platform.shadow_cash_accounts x
           WHERE (x.tenant_id,x.portfolio_id,x.portfolio_version)=(p_tenant,portfolio.portfolio_id,portfolio.portfolio_version)
             AND x.cash_account_id<>cash.cash_account_id)
       OR EXISTS (SELECT 1 FROM dayu_platform.shadow_reservations x
           WHERE (x.tenant_id,x.portfolio_id,x.portfolio_version)=(p_tenant,portfolio.portfolio_id,portfolio.portfolio_version))
       OR EXISTS (SELECT 1 FROM dayu_platform.execution_effect_bundles x
           WHERE (x.tenant_id,x.portfolio_id,x.portfolio_version)=(p_tenant,portfolio.portfolio_id,portfolio.portfolio_version))
    THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SHADOW_BUY_OPENING_RESOURCE_INVALID';
    END IF;
    PERFORM dayu_shadow_execution._admit_execution_claim_v1(
        p_tenant,p_request,p_job,p_attempt,p_fence,p_raw_lease_token);
    IF cash.balance_minor-cash.reserved_minor<inputs.reserve_ceiling_minor THEN
        RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SHADOW_BUY_CASH_INSUFFICIENT';
    END IF;
    RETURN QUERY SELECT cash.cash_account_id,cash.balance_minor,cash.reserved_minor,inputs.reserve_ceiling_minor,
        cash.balance_minor-cash.reserved_minor,portfolio.head_economic_commit_ordinal,portfolio.head_economic_commit_sha256,
        cash.row_version,cash.projection_sha256;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514', MESSAGE='SHADOW_BUY_OPENING_RESOURCE_INVALID';
END;
$funding$;

ALTER FUNCTION dayu_shadow_execution._read_locked_buy_funding_v1(uuid,uuid,uuid,uuid,bigint,text)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._read_locked_buy_funding_v1(uuid,uuid,uuid,uuid,bigint,text)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
