-- 读取 Q15 指向的原生 Q02 字节；此处使用隔离的合成发行者范围。
CREATE FUNCTION dayu_platform._read_o16_opening_artifact_v1(
    p_tenant uuid,p_artifact uuid,p_version bigint,p_sha character,p_schema text,
    p_scope_sha character,p_before timestamptz
) RETURNS TABLE (identity json,raw_bytes bytea,document json,receipt json)
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    a record;
    invalid constant text:='O16_OPENING_SETTLEMENT_SOURCE_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR p_tenant IS NULL
       OR p_tenant::text IS DISTINCT FROM current_setting('app.tenant_id',true) OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    SELECT q.artifact_id,q.artifact_version,q.artifact_content_sha256,q.schema_name,q.schema_version,q.state,
           q.producer_receipt_schema_name,q.producer_receipt_schema_version,q.producer_receipt_sha256,
           q.producer_receipt_bytes,q.inline_bytes,q.created_at,q.sealed_at
    INTO STRICT a FROM dayu_platform.quant_artifacts q
    WHERE (q.tenant_id,q.artifact_id,q.artifact_version,q.artifact_content_sha256,q.schema_name,q.schema_version,q.state)
       =(p_tenant,p_artifact,p_version,p_sha,p_schema,1,'SEALED')
      AND q.content_mode='INLINE' AND q.media_type='application/json' AND q.resource_reference_bytes IS NULL
      AND q.row_version=2 AND q.created_at<=q.sealed_at AND q.sealed_at<=p_before
      AND octet_length(q.inline_bytes) BETWEEN 1 AND 262144;
    identity:=json_build_object('tenant_id',p_tenant,'artifact_id',a.artifact_id,'artifact_version',a.artifact_version,
        'artifact_content_sha256',a.artifact_content_sha256,'schema_name',a.schema_name,'schema_version',a.schema_version,
        'state',a.state,'producer_receipt_schema_name',a.producer_receipt_schema_name,
        'producer_receipt_schema_version',a.producer_receipt_schema_version,'producer_receipt_sha256',a.producer_receipt_sha256);
    raw_bytes:=a.inline_bytes;
    document:=dayu_platform.parse_pg_retained_canonical_document_v1(raw_bytes);
    receipt:=dayu_platform.check_pg_retained_original_receipt_v1(json_build_object(
        'source',identity,'producer_receipt_bytes_hex',encode(a.producer_receipt_bytes,'hex'),
        'media_type','application/json','content_mode','INLINE'));
    IF receipt->'authentication'->>'kind' IS DISTINCT FROM 'INTERNAL_PRODUCER'
       OR receipt->'authentication'->>'authority_route' IS DISTINCT FROM 'investment.staged-o16-opening'
       OR receipt->'authentication'->>'authority_binding_sha256' IS DISTINCT FROM p_scope_sha::text
       OR receipt->'authentication'->>'execution_schema_name' IS DISTINCT FROM 'investment.staged-o16-opening-execution'
       OR receipt->'authentication'->>'execution_schema_version' IS DISTINCT FROM '1'
       OR dayu_platform.decode_pg_retained_canonical_base64_v1(receipt->'authentication'->>'execution_bytes_base64')
          IS DISTINCT FROM dayu_platform.encode_pg_retained_json_value_v1(json_build_array(p_tenant,p_schema,p_scope_sha),1)
       OR ((receipt->>'issued_at')::timestamptz BETWEEN a.created_at AND a.sealed_at) IS NOT TRUE
       OR (document->'header'->'profile')::jsonb IS DISTINCT FROM (receipt->'producer')::jsonb-'producer_id' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_platform._read_o16_opening_artifact_v1(uuid,uuid,bigint,character,text,character,timestamptz)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_o16_opening_artifact_v1(uuid,uuid,bigint,character,text,character,timestamptz)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

-- 核对组合自身的原开仓，而不依赖任一单元是否拥有执行槽。
CREATE FUNCTION dayu_platform._read_o16_verified_opening_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_sha character,
    p_arm_id uuid,p_arm_code varchar,p_portfolio uuid,p_portfolio_version bigint,p_portfolio_sha character,
    p_policy dayu_platform.quant_policy_snapshots
) RETURNS TABLE (settlement_cash_account_id uuid,funding_ordinal bigint,funding_artifact json,
    opening_artifact json,opening_manifest_sha256 character,opening_commit_sha256 character,
    funding_bytes bytea,opening_bytes bytea,portfolio dayu_platform.shadow_portfolios,
    cash dayu_platform.shadow_cash_accounts,position_lots dayu_platform.shadow_position_lots[],
    genesis_commit dayu_platform.shadow_projection_receipts,opening_commit dayu_platform.shadow_projection_receipts,
    transactions dayu_platform.shadow_ledger_transactions[],postings dayu_platform.shadow_ledger_postings[])
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    native_opening record;
    lot dayu_platform.shadow_position_lots%ROWTYPE;
    tx dayu_platform.shadow_ledger_transactions%ROWTYPE;
    fund record;
    opened record;
    portfolio_scope json;
    scope_sha character(64);
    funding_sha character(64);
    roster json[];
    policy_document json;
    entry json;
    facts json;
    cash_entry json;
    invalid constant text:='O16_OPENING_SETTLEMENT_SOURCE_INVALID';
BEGIN
    -- 与前置组合读取共享 Q15 锁、原 Q74 和原 Q19/Q20 精确读回。
    SELECT * INTO STRICT native_opening FROM dayu_platform._read_o26_eligible_opening_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_sha,p_arm_id,p_arm_code,p_portfolio,p_portfolio_version,p_portfolio_sha);
    portfolio:=native_opening.portfolio;
    cash:=native_opening.cash;
    IF (p_policy.tenant_id,p_policy.state,p_policy.currency) IS DISTINCT FROM (p_tenant,'SEALED',portfolio.base_currency)
       OR (p_policy.sealed_at<=native_opening.as_of_at) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    portfolio_scope:=json_build_object('tenant_id',p_tenant,'experiment_id',portfolio.experiment_id,
        'experiment_version',portfolio.experiment_version,'experiment_config_sha256',portfolio.experiment_config_sha256,
        'arm_id',portfolio.arm_id,'arm_code',portfolio.arm_code,'portfolio_id',p_portfolio,'portfolio_version',p_portfolio_version);
    scope_sha:=dayu_platform._economic_hash_v1_internal('DAYU_STAGED_O16_OPENING_SCOPE_V1',
        dayu_platform.encode_pg_retained_json_value_v1(portfolio_scope,1));
    funding_sha:=dayu_platform._economic_hash_v1_internal('DAYU_STAGED_O16_FUNDING_SCOPE_V1',
        dayu_platform.encode_pg_retained_json_value_v1(json_build_array(p_tenant),1));
    SELECT * INTO STRICT fund FROM dayu_platform._read_o16_opening_artifact_v1(
        p_tenant,portfolio.funding_artifact_id,portfolio.funding_artifact_version,portfolio.funding_artifact_content_sha256,
        'investment.shadow-funding-snapshot',funding_sha,portfolio.created_at);
    SELECT * INTO STRICT opened FROM dayu_platform._read_o16_opening_artifact_v1(
        p_tenant,portfolio.opening_artifact_id,portfolio.opening_artifact_version,portfolio.opening_artifact_content_sha256,
        'investment.shadow-opening-manifest',scope_sha,portfolio.created_at);
    -- 保持原 G02 两种载体、双人口根与每一条资金原序的方程。
    PERFORM dayu_platform._rr_g02_check_opening_funding_v1(opened.document,fund.document);
    roster:=dayu_platform.sources_pg_retained_shadow_opening_manifest_v1(opened.document,opened.identity,opened.receipt);
    IF (opened.document->'scope')::jsonb IS DISTINCT FROM portfolio_scope::jsonb
       OR (opened.document->'funding')::jsonb IS DISTINCT FROM fund.identity::jsonb
       OR (opened.receipt->'source_refs')::jsonb IS DISTINCT FROM to_jsonb(roster)
       OR (fund.receipt->'source_refs')::jsonb IS DISTINCT FROM '[]'::jsonb
       OR dayu_platform.hash_pg_retained_candidate_business_content_v1(
            fund.identity,fund.document,'INLINE',NULL,ARRAY[]::json[])
            IS DISTINCT FROM portfolio.funding_artifact_content_sha256::text
       OR dayu_platform.hash_pg_retained_candidate_business_content_v1(
            opened.identity,opened.document,'INLINE',NULL,roster)
            IS DISTINCT FROM portfolio.opening_artifact_content_sha256::text
       OR dayu_platform._economic_hash_v1_internal('DAYU_SHADOW_OPENING_MANIFEST_V1',opened.raw_bytes)
            IS DISTINCT FROM portfolio.opening_manifest_sha256
       OR json_array_length(opened.document->'cash_lines') IS DISTINCT FROM 1
       OR json_array_length(opened.document->'lot_lines') IS DISTINCT FROM cardinality(native_opening.lots) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    policy_document:=dayu_platform.parse_pg_retained_canonical_document_v1(p_policy.policy_bytes);
    PERFORM dayu_platform._rr_t_i64nonnegative_aea0c137(policy_document->'settlement_funding_cash_ordinal');
    funding_ordinal:=(policy_document->>'settlement_funding_cash_ordinal')::bigint;
    SELECT e.value INTO STRICT cash_entry FROM json_array_elements(opened.document->'cash_lines') e
    WHERE (e.value->>'funding_ordinal')::bigint=funding_ordinal;
    facts:=dayu_platform._rr_g02_opening_cash_facts_v1(cash_entry->'creation_facts');
    tx:=native_opening.transactions[1];
    IF ROW((cash_entry->>'account_id')::uuid,cash_entry->'currency_unit'->>'currency',
           (cash_entry->>'balance_minor')::numeric,(cash_entry->>'reserved_minor')::numeric)
       IS DISTINCT FROM ROW(cash.cash_account_id,cash.currency::text,cash.balance_minor,cash.reserved_minor)
       OR ROW((facts->'transaction_plan'->>'ledger_transaction_id')::uuid,
              (facts->'transaction_plan'->>'transaction_version')::bigint)
            IS DISTINCT FROM ROW(tx.ledger_transaction_id,tx.transaction_version)
       OR facts->>'created_at_native' IS DISTINCT FROM (dayu_platform.fee_timestamp_json_v1(portfolio.created_at)::json#>>'{}') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOR entry IN SELECT e.value FROM json_array_elements(opened.document->'lot_lines') e LOOP
        SELECT l.* INTO STRICT lot FROM unnest(native_opening.lots) l WHERE l.lot_id=(entry->>'lot_id')::uuid;
        facts:=dayu_platform._rr_g02_opening_lot_facts_v1(entry->'creation_facts');
        SELECT t.* INTO STRICT tx FROM unnest(native_opening.transactions) t
        WHERE (t.ledger_transaction_id,t.transaction_version)
           =((facts->'transaction_plan'->>'ledger_transaction_id')::uuid,
             (facts->'transaction_plan'->>'transaction_version')::bigint);
        IF ROW((entry->>'security_id')::uuid,entry->'currency_unit'->>'currency',(entry->>'acquired_market_date')::date,
               (entry->>'quantity')::numeric,(entry->>'settled_quantity')::numeric,(entry->>'reserved_quantity')::numeric,
               (entry->>'unit_cost_minor')::numeric)
           IS DISTINCT FROM ROW(lot.security_id,lot.currency::text,lot.acquired_market_date,lot.quantity,
                                lot.settled_quantity,lot.reserved_quantity,lot.unit_cost_minor)
           OR facts->>'created_at_native' IS DISTINCT FROM (dayu_platform.fee_timestamp_json_v1(portfolio.created_at)::json#>>'{}')
           OR NOT EXISTS (SELECT 1 FROM unnest(native_opening.postings) p
               WHERE (p.ledger_transaction_id,p.transaction_version,p.transaction_fingerprint,p.posting_ordinal,p.position_lot_id)
                   =(tx.ledger_transaction_id,tx.transaction_version,tx.transaction_fingerprint,0,lot.lot_id)) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END LOOP;
    settlement_cash_account_id:=cash.cash_account_id;
    funding_artifact:=fund.identity;
    opening_artifact:=opened.identity;
    opening_manifest_sha256:=portfolio.opening_manifest_sha256;
    opening_commit_sha256:=(native_opening.opening).economic_commit_sha256;
    funding_bytes:=fund.raw_bytes;
    opening_bytes:=opened.raw_bytes;
    position_lots:=native_opening.lots;
    genesis_commit:=native_opening.genesis;
    opening_commit:=native_opening.opening;
    transactions:=native_opening.transactions;
    postings:=native_opening.postings;
    RETURN NEXT;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_platform._read_o16_verified_opening_v1(uuid,uuid,bigint,character,uuid,varchar,uuid,bigint,character,dayu_platform.quant_policy_snapshots)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._read_o16_verified_opening_v1(uuid,uuid,bigint,character,uuid,varchar,uuid,bigint,character,dayu_platform.quant_policy_snapshots)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;

CREATE FUNCTION dayu_platform._resolve_o16_r21_opening_settlement_v1(
    p_tenant uuid,p_unit uuid,p_unit_version bigint,p_unit_sha character,p_slot uuid,
    p_portfolio uuid,p_portfolio_version bigint,p_portfolio_sha character
) RETURNS TABLE (
    settlement_cash_account_id uuid,funding_ordinal bigint,funding_artifact json,
    opening_artifact json,opening_manifest_sha256 character,opening_commit_sha256 character,
    funding_bytes bytea,opening_bytes bytea
)
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    unit_record record;
    invalid constant text:='O16_OPENING_SETTLEMENT_SOURCE_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR p_tenant IS NULL
       OR p_tenant::text IS DISTINCT FROM current_setting('app.tenant_id',true) OR pg_my_temp_schema()<>0
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin' THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    SELECT u.experiment_id,u.experiment_version,u.experiment_config_sha256,s.arm_id,s.arm_code,p AS policy
    INTO STRICT unit_record FROM dayu_platform.quant_experiment_units u
    JOIN dayu_platform.quant_decision_slots s USING (
        tenant_id,experiment_id,experiment_version,experiment_config_sha256,
        decision_batch_id,decision_batch_version,decision_batch_sha256,unit_id,unit_version,unit_sha256,candidate_id,security_id)
    JOIN dayu_platform.quant_policy_snapshots p
      ON (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
       = (u.tenant_id,u.policy_snapshot_id,u.policy_snapshot_version,u.policy_snapshot_sha256)
    JOIN dayu_o08_policy_source.seal_receipts_v1 r
      ON (r.tenant_id,r.policy_snapshot_id,r.policy_snapshot_version,r.policy_snapshot_sha256)
       = (p.tenant_id,p.policy_snapshot_id,p.policy_snapshot_version,p.policy_snapshot_sha256)
      AND r.sealed_policy IS NOT DISTINCT FROM p
    WHERE (u.tenant_id,u.unit_id,u.unit_version,u.unit_sha256)=(p_tenant,p_unit,p_unit_version,p_unit_sha)
      AND s.decision_slot_id=p_slot AND s.arm_code IN ('Q0','A1','A2') AND p.state='SEALED'
      AND u.unit_state='ELIGIBLE' AND u.eligibility_result='ELIGIBLE';
    RETURN QUERY SELECT e.settlement_cash_account_id,e.funding_ordinal,e.funding_artifact,
        e.opening_artifact,e.opening_manifest_sha256,e.opening_commit_sha256,e.funding_bytes,e.opening_bytes
    FROM dayu_platform._read_o16_verified_opening_v1(
        p_tenant,unit_record.experiment_id,unit_record.experiment_version,unit_record.experiment_config_sha256,
        unit_record.arm_id,unit_record.arm_code,p_portfolio,p_portfolio_version,p_portfolio_sha,unit_record.policy) e;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;
ALTER FUNCTION dayu_platform._resolve_o16_r21_opening_settlement_v1(uuid,uuid,bigint,character,uuid,uuid,bigint,character)
OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._resolve_o16_r21_opening_settlement_v1(uuid,uuid,bigint,character,uuid,uuid,bigint,character)
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
