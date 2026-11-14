-- O33 ingress candidate. A trusted SYSTEM caller supplies only the exact persisted DRAFT identity.
-- The cut is an observation. All economic writes remain with the original writers.
CREATE FUNCTION dayu_platform._outcome_cut_hash_v1(p_domain text,p_value jsonb)
RETURNS character(64) LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET TimeZone='UTC'
AS $body$
    SELECT dayu_platform._economic_hash_v1_internal(
        p_domain,dayu_platform.encode_pg_retained_json_value_v1(p_value::json,1));
$body$;

-- Verify the original O44 economic preimages without invoking its writing entrypoint.
CREATE FUNCTION dayu_platform._outcome_cut_q74_valid_v1(p_row dayu_platform.shadow_projection_receipts)
RETURNS boolean LANGUAGE plpgsql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET TimeZone='UTC'
AS $body$
DECLARE
    scope json;
    seed bytea;
    root character(64);
    commit_hash character(64);
BEGIN
    SELECT json_build_object('tenant_id',p_row.tenant_id,'experiment_id',p_row.experiment_id,
        'experiment_version',p_row.experiment_version,'experiment_config_sha256',p_row.experiment_config_sha256,
        'arm_id',p_row.arm_id,'arm_code',p_row.arm_code,'portfolio_id',p_row.portfolio_id,
        'portfolio_version',p_row.portfolio_version,'portfolio_sha256',p_row.portfolio_sha256) INTO scope;
    seed:=dayu_platform.encode_pg_retained_json_value_v1(scope,1);
    IF p_row.projection_receipt_id IS DISTINCT FROM dayu_platform._economic_uuid_v1_internal(
        seed||convert_to(':'||p_row.economic_operation_key_sha256::text||':ECONOMIC_COMMIT','UTF8')) THEN
        RETURN false;
    END IF;
    IF p_row.authority_commit_ordinal=0 THEN
        seed:=seed||convert_to(':ECONOMIC_GENESIS','UTF8');
        root:=dayu_platform._economic_hash_v1_internal('DAYU_ECONOMIC_GENESIS_MANIFEST_V1',seed);
        commit_hash:=dayu_platform._economic_hash_v1_internal('DAYU_ECONOMIC_GENESIS_COMMIT_V1',seed);
    ELSE
        IF (p_row.economic_operation_kind IN
            ('OPENING','ADMISSION','PARTIAL_FILL','FILL','CANCEL','EXPIRE','SETTLEMENT','REVERSAL')) IS NOT TRUE THEN
            RETURN false;
        END IF;
        seed:=dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
            scope,p_row.prior_commit_ordinal,p_row.prior_manifest_root_sha256,p_row.prior_commit_sha256,
            p_row.economic_operation_key_sha256,p_row.economic_operation_kind,p_row.economic_business_manifest_sha256,
            dayu_platform.knowledge_timestamp_json_v1(p_row.created_at)::json),1);
        root:=dayu_platform._economic_hash_v1_internal('DAYU_ECONOMIC_MANIFEST_ROOT_V1',seed);
        seed:=dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
            scope,p_row.economic_commit_ordinal,p_row.economic_manifest_root_sha256,
            p_row.economic_operation_key_sha256,p_row.economic_operation_kind,p_row.economic_business_manifest_sha256),1);
        commit_hash:=dayu_platform._economic_hash_v1_internal('DAYU_ECONOMIC_COMMIT_V1',seed);
    END IF;
    RETURN ROW(root,commit_hash) IS NOT DISTINCT FROM
        ROW(p_row.economic_manifest_root_sha256,p_row.economic_commit_sha256);
END;
$body$;

CREATE FUNCTION dayu_platform._outcome_cut_ledger_v1(
    p_cut dayu_platform.common_outcome_ledger_cuts
) RETURNS dayu_platform.common_outcome_ledger_cuts
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    result dayu_platform.common_outcome_ledger_cuts:=p_cut;
    tail dayu_platform.shadow_ledger_transactions%ROWTYPE;
    authority_count bigint;
    chain_invalid boolean;
    postings_invalid boolean;
    invalid constant text:='OUTCOME_LEDGER_CUT_INCONSISTENT';
BEGIN
    SELECT count(*),bool_or(
        s.authority_commit_ordinal<>s.ordinal
        OR ROW(s.economic_commit_ordinal,s.economic_manifest_root_sha256,s.economic_commit_sha256)
           IS DISTINCT FROM ROW(s.authority_commit_ordinal,s.authority_manifest_root_sha256,s.authority_commit_sha256)
        OR ROW(s.prior_commit_ordinal,s.prior_manifest_root_sha256,s.prior_commit_sha256)
           IS DISTINCT FROM ROW(s.prior_ordinal,s.prior_root,s.prior_commit)
        OR s.projection_receipt_sha256 IS DISTINCT FROM s.native_hash
        OR s.native_authority_valid IS DISTINCT FROM true
        OR (s.ordinal=0) IS DISTINCT FROM (s.economic_operation_kind='ECONOMIC_GENESIS')
    ) INTO authority_count,chain_invalid
    FROM (
        SELECT h.*,
            row_number() OVER seq-1 AS ordinal,
            lag(h.authority_commit_ordinal) OVER seq AS prior_ordinal,
            lag(h.authority_manifest_root_sha256) OVER seq AS prior_root,
            lag(h.authority_commit_sha256) OVER seq AS prior_commit,
            dayu_platform._economic_hash_v1_internal('DAYU_SHADOW_PROJECTION_RECEIPT_V1',
                convert_to(dayu_platform._economic_q074_hash_json_v1_internal(h),'UTF8')) AS native_hash,
            dayu_platform._outcome_cut_q74_valid_v1(h) AS native_authority_valid
        FROM dayu_platform.shadow_projection_receipts h
        WHERE (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256,
               h.arm_id,h.arm_code,h.portfolio_id,h.portfolio_version,h.portfolio_sha256)
            =(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256,
              p_cut.arm_id,p_cut.arm_code,p_cut.portfolio_id,p_cut.portfolio_version,p_cut.portfolio_sha256)
          AND h.subject_kind='ECONOMIC_COMMIT' AND h.authority_commit_ordinal<=p_cut.economic_commit_ordinal
        WINDOW seq AS (ORDER BY h.authority_commit_ordinal)
    ) s;
    IF authority_count::numeric IS DISTINCT FROM p_cut.economic_commit_ordinal::numeric+1
       OR chain_invalid IS DISTINCT FROM false THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM 1 FROM dayu_platform.shadow_projection_receipts h
    WHERE (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256,
           h.arm_id,h.arm_code,h.portfolio_id,h.portfolio_version,h.portfolio_sha256)
        =(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256,
          p_cut.arm_id,p_cut.arm_code,p_cut.portfolio_id,p_cut.portfolio_version,p_cut.portfolio_sha256)
      AND h.subject_kind='ECONOMIC_COMMIT'
      AND (h.authority_commit_ordinal,h.authority_manifest_root_sha256,h.authority_commit_sha256)
        =(p_cut.economic_commit_ordinal,p_cut.economic_manifest_root_sha256,p_cut.economic_commit_sha256);
    IF NOT FOUND THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- Every ledger fact must name the unique authority for its own ordinal. The head may have no transactions.
    IF EXISTS (
        SELECT 1 FROM (
            SELECT t.economic_commit_ordinal,t.economic_transaction_ordinal,h.authority_commit_ordinal,
                   row_number() OVER (PARTITION BY t.economic_commit_ordinal ORDER BY t.economic_transaction_ordinal)-1
                        AS expected_transaction_ordinal
            FROM dayu_platform.shadow_ledger_transactions t
            LEFT JOIN dayu_platform.shadow_projection_receipts h
              ON (h.tenant_id,h.experiment_id,h.experiment_version,h.experiment_config_sha256,
                  h.arm_id,h.arm_code,h.portfolio_id,h.portfolio_version,h.portfolio_sha256,
                  h.authority_commit_ordinal,h.authority_manifest_root_sha256,h.authority_commit_sha256)
                =(t.tenant_id,t.experiment_id,t.experiment_version,t.experiment_config_sha256,
                  t.arm_id,t.arm_code,t.portfolio_id,t.portfolio_version,t.portfolio_sha256,
                  t.economic_commit_ordinal,t.economic_manifest_root_sha256,t.economic_commit_sha256)
               AND h.subject_kind='ECONOMIC_COMMIT'
            WHERE (t.tenant_id,t.experiment_id,t.experiment_version,t.experiment_config_sha256,
                   t.arm_id,t.arm_code,t.portfolio_id,t.portfolio_version,t.portfolio_sha256)
                =(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256,
                  p_cut.arm_id,p_cut.arm_code,p_cut.portfolio_id,p_cut.portfolio_version,p_cut.portfolio_sha256)
              AND t.economic_commit_ordinal<=p_cut.economic_commit_ordinal
        ) t WHERE t.authority_commit_ordinal IS NULL OR t.economic_transaction_ordinal<>t.expected_transaction_ordinal
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='OUTCOME_LEDGER_CUT_TAIL_INVALID';
    END IF;

    -- Q19's original full effect FK binds its immutable source; additionally match the economic tuple.
    -- Drive counts from Q66 to detect a missing entire transaction and preserve genuine zero-effect commits.
    IF EXISTS (
        SELECT 1 FROM dayu_platform.execution_effect_bundles e
        CROSS JOIN LATERAL (
            SELECT count(*) AS transactions
            FROM dayu_platform.shadow_ledger_transactions t
            WHERE (t.tenant_id,t.effect_effect_bundle_id,t.effect_effect_bundle_version,t.effect_effect_bundle_sha256)
                =(e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256)
              AND (t.economic_commit_ordinal,t.economic_manifest_root_sha256,t.economic_commit_sha256)
                =(e.economic_commit_ordinal,e.economic_manifest_root_sha256,e.economic_commit_sha256)
        ) n
        WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256,
               e.arm_id,e.arm_code,e.portfolio_id,e.portfolio_version,e.portfolio_sha256)
            =(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256,
              p_cut.arm_id,p_cut.arm_code,p_cut.portfolio_id,p_cut.portfolio_version,p_cut.portfolio_sha256)
          AND e.economic_commit_ordinal<=p_cut.economic_commit_ordinal
          AND (n.transactions IS DISTINCT FROM e.expected_ledger_transaction_count::bigint
               OR n.transactions*2 IS DISTINCT FROM e.expected_ledger_posting_count::bigint)
    ) OR EXISTS (
        SELECT 1 FROM dayu_platform.shadow_ledger_transactions t
        WHERE (t.tenant_id,t.experiment_id,t.experiment_version,t.experiment_config_sha256,
               t.arm_id,t.arm_code,t.portfolio_id,t.portfolio_version,t.portfolio_sha256)
            =(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256,
              p_cut.arm_id,p_cut.arm_code,p_cut.portfolio_id,p_cut.portfolio_version,p_cut.portfolio_sha256)
          AND t.economic_commit_ordinal<=p_cut.economic_commit_ordinal
          AND t.effect_effect_bundle_id IS NOT NULL
          AND NOT EXISTS (
              SELECT 1 FROM dayu_platform.execution_effect_bundles e
              WHERE (t.tenant_id,t.effect_effect_bundle_id,t.effect_effect_bundle_version,t.effect_effect_bundle_sha256)
                  =(e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256)
                AND (t.economic_commit_ordinal,t.economic_manifest_root_sha256,t.economic_commit_sha256)
                  =(e.economic_commit_ordinal,e.economic_manifest_root_sha256,e.economic_commit_sha256)
          )
    ) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='OUTCOME_LEDGER_CUT_TAIL_INVALID';
    END IF;

    SELECT t.* INTO tail FROM dayu_platform.shadow_ledger_transactions t
    WHERE (t.tenant_id,t.experiment_id,t.experiment_version,t.experiment_config_sha256,
           t.arm_id,t.arm_code,t.portfolio_id,t.portfolio_version,t.portfolio_sha256)
        =(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256,
          p_cut.arm_id,p_cut.arm_code,p_cut.portfolio_id,p_cut.portfolio_version,p_cut.portfolio_sha256)
      AND t.economic_commit_ordinal<=p_cut.economic_commit_ordinal
    ORDER BY t.economic_commit_ordinal DESC,t.economic_transaction_ordinal DESC LIMIT 1;
    result.last_transaction_economic_commit_ordinal:=tail.economic_commit_ordinal;
    result.last_transaction_economic_manifest_root_sha256:=tail.economic_manifest_root_sha256;
    result.last_transaction_economic_commit_sha256:=tail.economic_commit_sha256;
    result.last_economic_transaction_ordinal:=tail.economic_transaction_ordinal;
    result.ledger_transaction_id:=tail.ledger_transaction_id;
    result.transaction_version:=tail.transaction_version;
    result.transaction_fingerprint:=tail.transaction_fingerprint;
    result.last_ledger_transaction_sha256:=CASE WHEN tail.ledger_transaction_id IS NOT NULL THEN
        dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_LEDGER_TAIL_V1',dayu_platform._outcome_projection_json_v1(to_jsonb(tail))) END;

    SELECT dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_LEDGER_PREFIX_V1',COALESCE(
        jsonb_agg(jsonb_build_array(dayu_platform._outcome_projection_json_v1(to_jsonb(t)),p.rows)
            ORDER BY t.economic_commit_ordinal,t.economic_transaction_ordinal),'[]'::jsonb)),
        COALESCE(bool_or(p.valid IS DISTINCT FROM true),false)
    INTO result.ledger_root_sha256,postings_invalid
    FROM dayu_platform.shadow_ledger_transactions t
    CROSS JOIN LATERAL (
        SELECT jsonb_agg(dayu_platform._outcome_projection_json_v1(to_jsonb(p)) ORDER BY p.posting_ordinal) AS rows,
            array_agg(p.posting_ordinal ORDER BY p.posting_ordinal)=ARRAY[0,1]
            AND bool_and(CASE p.posting_ordinal
                WHEN 0 THEN p.debit=t.transaction_amount_minor AND p.credit=0
                WHEN 1 THEN p.debit=0 AND p.credit=t.transaction_amount_minor
                ELSE false END) AS valid
        FROM dayu_platform.shadow_ledger_postings p
        WHERE (p.tenant_id,p.ledger_transaction_id,p.transaction_version,p.transaction_fingerprint)
            =(t.tenant_id,t.ledger_transaction_id,t.transaction_version,t.transaction_fingerprint)
    ) p
    WHERE (t.tenant_id,t.experiment_id,t.experiment_version,t.experiment_config_sha256,
           t.arm_id,t.arm_code,t.portfolio_id,t.portfolio_version,t.portfolio_sha256)
        =(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256,
          p_cut.arm_id,p_cut.arm_code,p_cut.portfolio_id,p_cut.portfolio_version,p_cut.portfolio_sha256)
      AND t.economic_commit_ordinal<=p_cut.economic_commit_ordinal;
    IF postings_invalid THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='OUTCOME_LEDGER_CUT_TAIL_INVALID';
    END IF;
    RETURN result;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

-- Raw typed projection numerics can exceed the retained JSON integer grammar.
-- Encode their entire PostgreSQL numeric text, with no cast, rounding or truncation.
CREATE FUNCTION dayu_platform._outcome_projection_json_v1(p_row jsonb)
RETURNS jsonb LANGUAGE sql IMMUTABLE SECURITY INVOKER SET search_path=pg_catalog
AS $body$
    SELECT jsonb_object_agg(name,CASE WHEN jsonb_typeof(value)='number' THEN to_jsonb(value::text) ELSE value END)
    FROM jsonb_each(p_row) x(name,value);
$body$;

CREATE FUNCTION dayu_platform._outcome_cut_projection_v1(
    p_cut dayu_platform.common_outcome_ledger_cuts
) RETURNS dayu_platform.common_outcome_ledger_cuts
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE result dayu_platform.common_outcome_ledger_cuts:=p_cut;
BEGIN
    SELECT dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_CASH_HEAD_V1',
        COALESCE(jsonb_agg(dayu_platform._outcome_projection_json_v1(to_jsonb(s)) ORDER BY s.cash_account_id),'[]'::jsonb)) INTO result.cash_root_sha256
    FROM (
        SELECT x.* FROM dayu_platform.shadow_cash_accounts x
        WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
                   x.arm_id,x.arm_code,x.portfolio_id,x.portfolio_version,x.portfolio_sha256)
            =(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256,
                   p_cut.arm_id,p_cut.arm_code,p_cut.portfolio_id,p_cut.portfolio_version,p_cut.portfolio_sha256)
        ORDER BY x.cash_account_id FOR UPDATE
    ) s;
    SELECT dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_LOT_HEAD_V1',
        COALESCE(jsonb_agg(dayu_platform._outcome_projection_json_v1(to_jsonb(s)) ORDER BY s.lot_id),'[]'::jsonb)) INTO result.lot_root_sha256
    FROM (
        SELECT x.* FROM dayu_platform.shadow_position_lots x
        WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
                   x.arm_id,x.arm_code,x.portfolio_id,x.portfolio_version,x.portfolio_sha256)
            =(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256,
                   p_cut.arm_id,p_cut.arm_code,p_cut.portfolio_id,p_cut.portfolio_version,p_cut.portfolio_sha256)
        ORDER BY x.lot_id FOR UPDATE
    ) s;
    SELECT dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_RESERVATION_HEAD_V1',
        COALESCE(jsonb_agg(dayu_platform._outcome_projection_json_v1(to_jsonb(s)) ORDER BY s.reservation_id),'[]'::jsonb)) INTO result.reservation_root_sha256
    FROM (
        SELECT x.* FROM dayu_platform.shadow_reservations x
        WHERE (x.tenant_id,x.experiment_id,x.experiment_version,x.experiment_config_sha256,
                   x.arm_id,x.arm_code,x.portfolio_id,x.portfolio_version,x.portfolio_sha256)
            =(p_cut.tenant_id,p_cut.experiment_id,p_cut.experiment_version,p_cut.experiment_config_sha256,
                   p_cut.arm_id,p_cut.arm_code,p_cut.portfolio_id,p_cut.portfolio_version,p_cut.portfolio_sha256)
        ORDER BY x.reservation_id FOR UPDATE
    ) s;
    RETURN result;
END;
$body$;

CREATE FUNCTION dayu_platform._seal_common_outcome_cut_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash character(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_hash character(64)
) RETURNS SETOF dayu_platform.common_outcome_ledger_cuts
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    experiment dayu_platform.quant_experiments%ROWTYPE;
    snapshot dayu_platform.common_outcome_snapshots%ROWTYPE;
    expected dayu_platform.common_outcome_snapshots%ROWTYPE;
    written dayu_platform.common_outcome_snapshots%ROWTYPE;
    portfolio dayu_platform.shadow_portfolios%ROWTYPE;
    portfolios dayu_platform.shadow_portfolios[]:=ARRAY[]::dayu_platform.shadow_portfolios[];
    item dayu_platform.common_outcome_ledger_cuts%ROWTYPE;
    stored dayu_platform.common_outcome_ledger_cuts%ROWTYPE;
    cuts dayu_platform.common_outcome_ledger_cuts[];
    roots jsonb:='[]'::jsonb;
    arms constant text[]:=ARRAY['Q0','A1','A2'];
    observed timestamptz;
    xid bigint;
    i integer;
    invalid constant text:='OUTCOME_LEDGER_CUT_INCONSISTENT';
BEGIN
    IF p_tenant IS NULL OR p_tenant IS DISTINCT FROM NULLIF(current_setting('app.tenant_id',true),'')::uuid
       OR pg_my_temp_schema()<>0 THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF current_setting('transaction_isolation')<>'repeatable read' THEN
        RAISE EXCEPTION USING ERRCODE='25001',MESSAGE='OUTCOME_LEDGER_CUT_REQUIRES_REPEATABLE_READ';
    END IF;
    SELECT e.* INTO STRICT experiment FROM dayu_platform.quant_experiments e
    WHERE (e.tenant_id,e.experiment_id,e.experiment_version,e.experiment_config_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash) FOR UPDATE;
    SELECT s.* INTO STRICT snapshot FROM dayu_platform.common_outcome_snapshots s
    WHERE (s.tenant_id,s.experiment_id,s.experiment_version,s.experiment_config_sha256,
           s.outcome_snapshot_id,s.outcome_snapshot_version,s.outcome_snapshot_sha256)
        =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash,
          p_snapshot,p_snapshot_version,p_snapshot_hash) FOR UPDATE;
    IF experiment.state IS DISTINCT FROM 'FROZEN' OR snapshot.expected_arm_cut_count IS DISTINCT FROM 3
       OR ROW(snapshot.materialized_unit_count,snapshot.materialized_unit_manifest_root_sha256,
              snapshot.policy_snapshot_id,snapshot.policy_snapshot_version,snapshot.policy_snapshot_sha256,snapshot.horizon_id)
          IS DISTINCT FROM ROW(experiment.frozen_materialized_unit_count,experiment.frozen_materialized_unit_manifest_root_sha256,
              experiment.policy_snapshot_id,experiment.policy_snapshot_version,experiment.policy_snapshot_sha256,experiment.horizon_id)
       OR snapshot.cost_set_state IS DISTINCT FROM 'SEALED' THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    SELECT array_agg(c ORDER BY array_position(arms,c.arm_code::text)) INTO cuts
    FROM dayu_platform.common_outcome_ledger_cuts c
    WHERE (c.tenant_id,c.outcome_snapshot_id,c.outcome_snapshot_version)
        =(p_tenant,p_snapshot,p_snapshot_version);

    IF snapshot.snapshot_state IN ('CUT_SEALED','SEALED') THEN
        IF cardinality(cuts) IS DISTINCT FROM 3 THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        -- Verify the historical ledger prefix, never the mutable heads of a later evaluation.
        FOR i IN 1..3 LOOP
            item:=cuts[i];
            IF item.arm_code IS DISTINCT FROM arms[i]
               OR item.cut_observed_at IS DISTINCT FROM snapshot.cut_sealed_at
               OR item.created_at IS DISTINCT FROM snapshot.cut_sealed_at
               OR item.cut_transaction_snapshot_xid IS DISTINCT FROM (cuts[1]).cut_transaction_snapshot_xid
               OR item.ledger_cut_sha256 IS DISTINCT FROM dayu_platform._outcome_cut_hash_v1(
                    'DAYU_OUTCOME_ARM_LEDGER_CUT_V1',to_jsonb(item)-'ledger_cut_sha256')
               OR item IS DISTINCT FROM dayu_platform._outcome_cut_ledger_v1(item) THEN
                RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
            END IF;
            roots:=roots||jsonb_build_array(jsonb_build_array(item.arm_code,item.ledger_cut_sha256));
        END LOOP;
        IF snapshot.ledger_cut_manifest_root_sha256 IS DISTINCT FROM
            dayu_platform._outcome_cut_hash_v1('DAYU_OUTCOME_ORDERED_LEDGER_CUTS_V1',roots) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        FOREACH item IN ARRAY cuts LOOP
            RETURN NEXT item;
        END LOOP;
        RETURN;
    END IF;
    IF snapshot.snapshot_state IS DISTINCT FROM 'DRAFT' OR snapshot.row_version IS DISTINCT FROM 0
       OR cuts IS NOT NULL THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    FOR portfolio IN
        SELECT p.* FROM dayu_platform.shadow_portfolios p
        WHERE (p.tenant_id,p.experiment_id,p.experiment_version,p.experiment_config_sha256)
            =(p_tenant,p_experiment,p_experiment_version,p_experiment_hash)
        ORDER BY array_position(arms,p.arm_code::text),p.portfolio_id,p.portfolio_version FOR UPDATE
    LOOP
        portfolios:=array_append(portfolios,portfolio);
    END LOOP;
    IF cardinality(portfolios)<>3 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    cuts:=ARRAY[]::dayu_platform.common_outcome_ledger_cuts[];
    FOR i IN 1..3 LOOP
        portfolio:=portfolios[i];
        IF portfolio.arm_code IS DISTINCT FROM arms[i] OR EXISTS (
            SELECT 1 FROM dayu_platform.shadow_projection_receipts h
            WHERE (h.tenant_id,h.portfolio_id,h.portfolio_version)
                =(portfolio.tenant_id,portfolio.portfolio_id,portfolio.portfolio_version)
              AND h.subject_kind='ECONOMIC_COMMIT' AND h.authority_commit_ordinal>portfolio.head_economic_commit_ordinal
        ) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        item:=ROW(
            p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash,
            snapshot.horizon_id,snapshot.cost_cutoff_at,snapshot.cost_set_id,snapshot.cost_set_version,
            snapshot.cost_set_sha256,snapshot.evaluation_version,portfolio.arm_id,portfolio.arm_code,
            portfolio.portfolio_id,portfolio.portfolio_version,portfolio.portfolio_sha256,
            portfolio.head_economic_commit_ordinal,portfolio.head_economic_manifest_root_sha256,
            portfolio.head_economic_commit_sha256,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,NULL,
            NULL,NULL,NULL)::dayu_platform.common_outcome_ledger_cuts;
        item:=dayu_platform._outcome_cut_projection_v1(item);
        item:=dayu_platform._outcome_cut_ledger_v1(item);
        cuts:=array_append(cuts,item);
    END LOOP;

    observed:=clock_timestamp();
    xid:=pg_current_xact_id()::text::bigint;
    IF snapshot.cost_cutoff_at>observed OR snapshot.cutoff_at>observed THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOREACH item IN ARRAY cuts LOOP
        item.cut_transaction_snapshot_xid:=xid;
        item.cut_observed_at:=observed;
        item.created_at:=observed;
        item.ledger_cut_sha256:=dayu_platform._outcome_cut_hash_v1(
            'DAYU_OUTCOME_ARM_LEDGER_CUT_V1',to_jsonb(item)-'ledger_cut_sha256');
        INSERT INTO dayu_platform.common_outcome_ledger_cuts AS c SELECT (item).*
        RETURNING c.* INTO STRICT stored;
        IF stored IS DISTINCT FROM item THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        roots:=roots||jsonb_build_array(jsonb_build_array(item.arm_code,item.ledger_cut_sha256));
        RETURN NEXT stored;
    END LOOP;
    expected:=snapshot;
    expected.snapshot_state:='CUT_SEALED';
    expected.row_version:=snapshot.row_version+1;
    expected.cut_sealed_at:=observed;
    expected.ledger_cut_manifest_root_sha256:=dayu_platform._outcome_cut_hash_v1(
        'DAYU_OUTCOME_ORDERED_LEDGER_CUTS_V1',roots);
    UPDATE dayu_platform.common_outcome_snapshots s SET snapshot_state=expected.snapshot_state,
        row_version=expected.row_version,cut_sealed_at=expected.cut_sealed_at,
        ledger_cut_manifest_root_sha256=expected.ledger_cut_manifest_root_sha256
    WHERE (s.tenant_id,s.outcome_snapshot_id,s.outcome_snapshot_version)=(p_tenant,p_snapshot,p_snapshot_version)
      AND s IS NOT DISTINCT FROM snapshot RETURNING s.* INTO STRICT written;
    IF written IS DISTINCT FROM expected THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
EXCEPTION
    WHEN no_data_found OR too_many_rows THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    WHEN serialization_failure OR deadlock_detected THEN
        RAISE EXCEPTION USING ERRCODE='40001',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_platform._outcome_projection_json_v1(jsonb) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._outcome_cut_q74_valid_v1(dayu_platform.shadow_projection_receipts)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._outcome_cut_hash_v1(text,jsonb) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._outcome_cut_ledger_v1(dayu_platform.common_outcome_ledger_cuts)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._outcome_cut_projection_v1(dayu_platform.common_outcome_ledger_cuts)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_platform._seal_common_outcome_cut_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._seal_common_outcome_cut_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
CREATE FUNCTION dayu_platform.seal_common_outcome_snapshot_v1(
    p_tenant uuid,p_experiment uuid,p_experiment_version bigint,p_experiment_hash character(64),
    p_snapshot uuid,p_snapshot_version bigint,p_snapshot_hash character(64)
) RETURNS SETOF dayu_platform.common_outcome_ledger_cuts
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
BEGIN
    PERFORM dayu_platform._stage_o15_assert_system_v1(p_tenant);
    RETURN QUERY SELECT * FROM dayu_platform._seal_common_outcome_cut_v1(
        p_tenant,p_experiment,p_experiment_version,p_experiment_hash,p_snapshot,p_snapshot_version,p_snapshot_hash);
END;
$body$;
ALTER FUNCTION dayu_platform.seal_common_outcome_snapshot_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_platform._outcome_cut_hash_v1(text,jsonb),
    dayu_platform._outcome_projection_json_v1(jsonb),
    dayu_platform._outcome_cut_q74_valid_v1(dayu_platform.shadow_projection_receipts),
    dayu_platform._outcome_cut_ledger_v1(dayu_platform.common_outcome_ledger_cuts),
    dayu_platform._outcome_cut_projection_v1(dayu_platform.common_outcome_ledger_cuts),
    dayu_platform.seal_common_outcome_snapshot_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor;
GRANT EXECUTE ON FUNCTION
    dayu_platform.seal_common_outcome_snapshot_v1(uuid,uuid,bigint,character,uuid,bigint,character)
    TO dayu_platform_system_executor;
GRANT USAGE ON SCHEMA dayu_platform TO dayu_platform_system_executor;

GRANT SELECT, UPDATE (row_version) ON dayu_platform.quant_experiments,dayu_platform.shadow_portfolios,
    dayu_platform.shadow_cash_accounts,dayu_platform.shadow_position_lots,dayu_platform.shadow_reservations
    TO dayu_platform_function_owner;
GRANT SELECT ON dayu_platform.shadow_ledger_transactions,dayu_platform.shadow_ledger_postings,
    dayu_platform.shadow_projection_receipts TO dayu_platform_function_owner;
GRANT SELECT (tenant_id,experiment_id,experiment_version,experiment_config_sha256,
    arm_id,arm_code,portfolio_id,portfolio_version,portfolio_sha256,
    execution_effect_bundle_id,effect_bundle_version,effect_bundle_sha256,
    economic_commit_ordinal,economic_manifest_root_sha256,economic_commit_sha256,
    expected_ledger_transaction_count,expected_ledger_posting_count)
    ON dayu_platform.execution_effect_bundles TO dayu_platform_function_owner;
GRANT SELECT, UPDATE (snapshot_state,row_version,cut_sealed_at,ledger_cut_manifest_root_sha256)
    ON dayu_platform.common_outcome_snapshots TO dayu_platform_function_owner;
GRANT SELECT, INSERT ON dayu_platform.common_outcome_ledger_cuts TO dayu_platform_function_owner;
CREATE TRIGGER common_outcome_ledger_cut_no_change_v1 BEFORE UPDATE OR DELETE
ON dayu_platform.common_outcome_ledger_cuts FOR EACH ROW
EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER common_outcome_ledger_cut_no_truncate_v1 BEFORE TRUNCATE
ON dayu_platform.common_outcome_ledger_cuts FOR EACH STATEMENT
EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_platform.common_outcome_ledger_cuts ENABLE ALWAYS TRIGGER common_outcome_ledger_cut_no_change_v1;
ALTER TABLE dayu_platform.common_outcome_ledger_cuts ENABLE ALWAYS TRIGGER common_outcome_ledger_cut_no_truncate_v1;
