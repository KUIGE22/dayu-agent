-- 首笔全量正费用 SELL。写前接收已锁计划，写后只从原关系读取完整实际人口。
CREATE TYPE dayu_shadow_execution.sell_fill_fee_population_v1 AS (
    effect dayu_platform.execution_effect_bundles,
    order_row dayu_platform.shadow_orders,
    order_event dayu_platform.shadow_order_events,
    fill_row dayu_platform.shadow_fills,
    fee_row dayu_platform.shadow_fee_accruals,
    transaction_rows dayu_platform.shadow_ledger_transactions[],
    posting_rows dayu_platform.shadow_ledger_postings[],
    population_sha256 character(64)
);
ALTER TYPE dayu_shadow_execution.sell_fill_fee_population_v1 OWNER TO dayu_platform_function_owner;
REVOKE ALL ON TYPE dayu_shadow_execution.sell_fill_fee_population_v1
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;

CREATE FUNCTION dayu_shadow_execution._sell_fill_fee_population_sha_v1(
    p_population dayu_shadow_execution.sell_fill_fee_population_v1
) RETURNS character
LANGUAGE sql IMMUTABLE STRICT SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC' SET bytea_output='hex'
AS $body$
    WITH native_postings AS (
        SELECT jsonb_agg((to_jsonb(p)-'ordinality')||jsonb_build_object(
            'debit',dayu_platform.knowledge_numeric_json_v1(p.debit)::json,
            'credit',dayu_platform.knowledge_numeric_json_v1(p.credit)::json) ORDER BY p.ordinality) AS rows
        FROM unnest(p_population.posting_rows) WITH ORDINALITY p
    )
    SELECT dayu_platform._economic_hash_v1_internal('DAYU_SELL_FILL_POSITIVE_FEE_POPULATION_V1',
        dayu_platform.encode_pg_retained_json_value_v1(
            ((to_jsonb(p_population)-'population_sha256')||jsonb_build_object('posting_rows',n.rows))::json,1))
    FROM native_postings n
$body$;

CREATE FUNCTION dayu_shadow_execution._sell_fill_fee_ledger_children_v1(
    p_effect dayu_platform.execution_effect_bundles,p_transactions dayu_platform.shadow_ledger_transactions[],
    p_postings dayu_platform.shadow_ledger_postings[],p_plan json
) RETURNS jsonb
LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
    WITH scope AS (
        SELECT dayu_shadow_execution._buy_fill_effect_scope_v1(
            dayu_shadow_execution._buy_fill_effect_identity_v1(p_effect)) AS portfolio
    )
    SELECT jsonb_build_object(
        'ledger_transactions',(SELECT jsonb_agg(jsonb_build_object(
            'child_ordinal',t.economic_transaction_ordinal,'identity',s.portfolio||jsonb_build_object(
                'ledger_transaction_id',t.ledger_transaction_id,'transaction_version',t.transaction_version,'security_id',t.security_id),
            'detail',jsonb_build_object('plan',p_plan->t.economic_transaction_ordinal,
                'transaction_fingerprint',t.transaction_fingerprint)) ORDER BY t.economic_transaction_ordinal)
            FROM unnest(p_transactions) t),
        'ledger_postings',(SELECT jsonb_agg(jsonb_build_object(
            'child_ordinal',t.economic_transaction_ordinal*2+p.posting_ordinal,
            'identity',s.portfolio||jsonb_build_object('ledger_transaction_id',p.ledger_transaction_id,
                'transaction_version',p.transaction_version,'security_id',p.security_id,'posting_ordinal',p.posting_ordinal),
            'detail',jsonb_build_object('posting_ordinal',p.posting_ordinal,'posting_sha256',p.posting_sha256))
            ORDER BY t.economic_transaction_ordinal,p.posting_ordinal)
            FROM unnest(p_transactions) t JOIN unnest(p_postings) p
              USING (tenant_id,ledger_transaction_id,transaction_version,transaction_fingerprint)))
    FROM scope s
$body$;

-- 费用阶段验证原清单头和账本子族。非账本子项仍由同一原 G04 全量校验。
CREATE FUNCTION dayu_shadow_execution._sell_fill_fee_manifest_header_v1(
    p_effect dayu_platform.execution_effect_bundles,p_manifest jsonb
) RETURNS boolean
LANGUAGE sql IMMUTABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on
AS $body$
    SELECT jsonb_typeof(p_manifest)='object'
        AND p_manifest-ARRAY['schema','operation','families','transaction_plan']='{}'::jsonb
        AND p_manifest->'schema'=jsonb_build_object(
            'schema_name','investment.effect-child-manifest-ledger-v2','schema_version',1)
        AND p_manifest->'operation'=dayu_shadow_execution._buy_fill_effect_identity_v1(p_effect)
        AND jsonb_typeof(p_manifest->'transaction_plan')='array'
        AND jsonb_typeof(p_manifest->'families')='object'
        AND (p_manifest->'families')-ARRAY['order_events','fills','fees','admission_members','reservation_deltas',
            'ledger_transactions','ledger_postings','settlement_obligations','checkpoints','reversal_manifests',
            'cash_created','cash_updated','lots_created','lots_updated']='{}'::jsonb
$body$;

CREATE FUNCTION dayu_shadow_execution._prepare_sell_fill_fee_population_v1(
    p_effect dayu_platform.execution_effect_bundles,
    p_candidate dayu_shadow_execution.sell_fill_candidate_plan_v1,
    p_order_before dayu_platform.shadow_orders,p_policy dayu_platform.quant_policy_snapshots,
    p_members dayu_platform.shadow_admission_reservation_memberships[],p_reservations dayu_platform.shadow_reservations[],
    p_cash_before dayu_platform.shadow_cash_accounts,p_lot_before dayu_platform.shadow_position_lots
) RETURNS dayu_shadow_execution.sell_fill_fee_population_v1
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    fee_draft dayu_platform.shadow_fee_accruals:=p_candidate.fee_row;
    fill_draft dayu_platform.shadow_fills:=p_candidate.fill_row;
    confirmed_fill dayu_platform.shadow_fills;
    scoped_fee dayu_platform.shadow_fee_accruals;
    anchor dayu_platform.shadow_projection_receipts:=p_candidate.economic_anchor;
    predicted record;
    leaves record;
    rows dayu_platform.shadow_ledger_transactions[]:=ARRAY[]::dayu_platform.shadow_ledger_transactions[];
    tx dayu_platform.shadow_ledger_transactions;
    manifest jsonb;
    outcome dayu_shadow_execution.sell_fill_fee_population_v1;
    closing_fields constant text[]:=ARRAY['effect_bundle_sha256','expected_checkpoint_count','expected_child_count',
        'child_manifest_bytes','child_manifest_root_sha256','cash_projection_before_root_sha256','cash_projection_after_root_sha256',
        'lot_projection_before_root_sha256','lot_projection_after_root_sha256'];
    invalid constant text:='SHADOW_SELL_FILL_FEE_PLAN_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR pg_my_temp_schema()<>0
       OR p_effect.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF (p_effect.effect_kind='FILL' AND p_effect.effect_ordinal=0 AND p_effect.effect_bundle_version=1
        AND p_effect.expected_fill_count=1 AND p_effect.expected_fee_accrual_count=1
        AND (p_effect.tenant_id,p_effect.economic_commit_ordinal,p_effect.economic_manifest_root_sha256,p_effect.economic_commit_sha256)
            =(anchor.tenant_id,anchor.authority_commit_ordinal,anchor.authority_manifest_root_sha256,anchor.authority_commit_sha256)
        AND p_effect.effect_key_sha256=anchor.economic_operation_key_sha256
        AND anchor.economic_operation_kind='FILL' AND anchor.subject_kind='ECONOMIC_COMMIT'
        AND to_jsonb(p_effect)-closing_fields=to_jsonb(p_candidate.effect_shell)-closing_fields
        AND (p_candidate.effect_shell).effect_bundle_sha256 IS NULL
        AND anchor.economic_business_manifest_sha256=dayu_platform._economic_hash_v1_internal(
            'DAYU_ECONOMIC_BUSINESS_MANIFEST_V1',p_candidate.operation_bytes)
        AND anchor.projection_receipt_sha256=dayu_platform._economic_hash_v1_internal('DAYU_SHADOW_PROJECTION_RECEIPT_V1',
            convert_to(dayu_platform._economic_q074_hash_json_v1_internal(anchor),'UTF8'))
        AND p_effect.effect_bundle_sha256=dayu_platform._economic_hash_v1_internal('DAYU_EFFECT_BUNDLE_SOURCE_V1',
            convert_to(dayu_platform._economic_q066_hash_json_v1_internal(p_effect),'UTF8'))
        AND p_effect.child_manifest_root_sha256=dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_CHILD_MANIFEST_V2',p_effect.child_manifest_bytes)
        AND p_policy.tenant_id=p_effect.tenant_id AND p_policy.state='SEALED'
        AND p_policy.currency=p_cash_before.currency AND fee_draft.fee_policy_sha256=p_policy.fee_tax_slippage_sha256
        AND fee_draft.incremental_fee_minor>0
        AND fee_draft.incremental_fee_minor=dayu_platform.fee_cumulative_v1(
            p_policy,'SELL',fill_draft.quantity,fill_draft.notional_minor)
        AND fee_draft.fee_sha256=dayu_platform.fee_leaf_sha256_v1(fee_draft,fill_draft,p_policy)
        AND array_ndims(p_candidate.transaction_rows)=1 AND array_lower(p_candidate.transaction_rows,1)=1) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    -- 原 Q19 指纹不吸收当前 Q66 SHA。只补该字段，再用原生哈希和锁后资源独立复算。
    FOREACH tx IN ARRAY p_candidate.transaction_rows LOOP
        IF tx.effect_effect_bundle_sha256 IS NOT NULL THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        tx.effect_effect_bundle_sha256:=p_effect.effect_bundle_sha256;
        rows:=array_append(rows,tx);
    END LOOP;
    confirmed_fill:=fill_draft;
    scoped_fee:=fee_draft;
    confirmed_fill.effect_bundle_sha256:=p_effect.effect_bundle_sha256;
    scoped_fee.effect_bundle_sha256:=p_effect.effect_bundle_sha256;
    SELECT l.* INTO STRICT predicted FROM dayu_shadow_execution._plan_first_full_sell_fill_ledger_v1(
        p_effect,confirmed_fill,scoped_fee,p_order_before,p_members,p_reservations,p_cash_before,p_lot_before) l;
    manifest:=dayu_platform.parse_pg_retained_canonical_document_v1(p_effect.child_manifest_bytes)::jsonb;
    IF dayu_shadow_execution._sell_fill_fee_manifest_header_v1(p_effect,manifest) IS NOT TRUE
       OR rows IS DISTINCT FROM predicted.transaction_rows
       OR p_candidate.posting_rows IS DISTINCT FROM predicted.posting_rows
       OR p_candidate.transaction_plan::jsonb IS DISTINCT FROM predicted.transaction_plan::jsonb
       OR p_candidate.reservation_deltas::jsonb IS DISTINCT FROM predicted.reservation_deltas::jsonb
       OR manifest->'transaction_plan' IS DISTINCT FROM predicted.transaction_plan::jsonb
       OR jsonb_build_object('ledger_transactions',manifest->'families'->'ledger_transactions',
                             'ledger_postings',manifest->'families'->'ledger_postings') IS DISTINCT FROM
          dayu_shadow_execution._sell_fill_fee_ledger_children_v1(
            p_effect,rows,predicted.posting_rows,predicted.transaction_plan)
       OR (cardinality(rows),cardinality(predicted.posting_rows))
            IS DISTINCT FROM (p_effect.expected_ledger_transaction_count,p_effect.expected_ledger_posting_count) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT b.* INTO STRICT leaves FROM dayu_shadow_execution._bind_sell_fill_native_leaves_v1(
        p_effect,p_order_before,fill_draft,fee_draft,p_candidate.order_event,rows[3],rows[4]) b;
    outcome:=ROW(p_effect,leaves.order_row,leaves.order_event,leaves.fill_row,leaves.fee_row,
        rows,predicted.posting_rows,NULL)::dayu_shadow_execution.sell_fill_fee_population_v1;
    outcome.population_sha256:=dayu_shadow_execution._sell_fill_fee_population_sha_v1(outcome);
    RETURN outcome;
EXCEPTION WHEN no_data_found OR too_many_rows OR data_exception THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._assert_sell_fill_fee_population_persisted_v1(
    p_population dayu_shadow_execution.sell_fill_fee_population_v1
) RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    expected dayu_platform.execution_effect_bundles:=p_population.effect;
    actual dayu_platform.execution_effect_bundles;
    order_event dayu_platform.shadow_order_events;
    fill_row dayu_platform.shadow_fills;
    fee_row dayu_platform.shadow_fee_accruals;
    transactions dayu_platform.shadow_ledger_transactions[];
    postings dayu_platform.shadow_ledger_postings[];
    manifest jsonb;
    invalid constant text:='SHADOW_SELL_FILL_FEE_PERSISTED_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR pg_my_temp_schema()<>0
       OR expected.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    IF (p_population.population_sha256=dayu_shadow_execution._sell_fill_fee_population_sha_v1(p_population)
        AND (p_population.fee_row).incremental_fee_minor>0
        AND (expected.effect_kind,expected.effect_ordinal,expected.expected_fill_count,
             expected.expected_fee_accrual_count,expected.expected_order_event_count)=('FILL',0,1,1,1)
        AND (cardinality(p_population.transaction_rows),cardinality(p_population.posting_rows))
            =(expected.expected_ledger_transaction_count,expected.expected_ledger_posting_count)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT e.* INTO STRICT actual FROM dayu_platform.execution_effect_bundles e
    WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256)
        =(expected.tenant_id,expected.execution_effect_bundle_id,expected.effect_bundle_version,expected.effect_bundle_sha256);
    SELECT f.* INTO STRICT fill_row FROM dayu_platform.shadow_fills f
    WHERE (f.tenant_id,f.execution_effect_bundle_id,f.effect_bundle_version,f.effect_bundle_sha256)
        =(actual.tenant_id,actual.execution_effect_bundle_id,actual.effect_bundle_version,actual.effect_bundle_sha256);
    SELECT f.* INTO STRICT fee_row FROM dayu_platform.shadow_fee_accruals f
    WHERE (f.tenant_id,f.execution_effect_bundle_id,f.effect_bundle_version,f.effect_bundle_sha256)
        =(actual.tenant_id,actual.execution_effect_bundle_id,actual.effect_bundle_version,actual.effect_bundle_sha256);
    SELECT e.* INTO STRICT order_event FROM dayu_platform.shadow_order_events e
    WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256)
        =(actual.tenant_id,actual.execution_effect_bundle_id,actual.effect_bundle_version,actual.effect_bundle_sha256);
    SELECT array_agg(t ORDER BY t.economic_transaction_ordinal) INTO transactions FROM dayu_platform.shadow_ledger_transactions t
    WHERE (t.tenant_id,t.effect_effect_bundle_id,t.effect_effect_bundle_version,t.effect_effect_bundle_sha256)
        =(actual.tenant_id,actual.execution_effect_bundle_id,actual.effect_bundle_version,actual.effect_bundle_sha256);
    SELECT array_agg(p ORDER BY t.economic_transaction_ordinal,p.posting_ordinal) INTO postings
    FROM unnest(transactions) t JOIN dayu_platform.shadow_ledger_postings p
      USING (tenant_id,ledger_transaction_id,transaction_version,transaction_fingerprint);
    manifest:=dayu_platform.parse_pg_retained_canonical_document_v1(actual.child_manifest_bytes)::jsonb;
    -- 写后只承认物理存在的原生人口。历史 Q44 可继续推进，原 Q45 仍唯一且不可变。
    IF dayu_shadow_execution._sell_fill_fee_manifest_header_v1(actual,manifest) IS NOT TRUE
       OR (actual,order_event,fill_row,fee_row,transactions,postings) IS DISTINCT FROM
       (expected,p_population.order_event,p_population.fill_row,p_population.fee_row,
           p_population.transaction_rows,p_population.posting_rows)
       OR jsonb_build_object('ledger_transactions',manifest->'families'->'ledger_transactions',
                             'ledger_postings',manifest->'families'->'ledger_postings') IS DISTINCT FROM
          dayu_shadow_execution._sell_fill_fee_ledger_children_v1(
            actual,transactions,postings,(manifest->'transaction_plan')::json) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._sell_fill_fee_population_sha_v1(dayu_shadow_execution.sell_fill_fee_population_v1)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._sell_fill_fee_ledger_children_v1(dayu_platform.execution_effect_bundles,
    dayu_platform.shadow_ledger_transactions[],dayu_platform.shadow_ledger_postings[],json) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._sell_fill_fee_manifest_header_v1(dayu_platform.execution_effect_bundles,jsonb)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._prepare_sell_fill_fee_population_v1(dayu_platform.execution_effect_bundles,
    dayu_shadow_execution.sell_fill_candidate_plan_v1,dayu_platform.shadow_orders,dayu_platform.quant_policy_snapshots,
    dayu_platform.shadow_admission_reservation_memberships[],dayu_platform.shadow_reservations[],
    dayu_platform.shadow_cash_accounts,dayu_platform.shadow_position_lots) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._assert_sell_fill_fee_population_persisted_v1(dayu_shadow_execution.sell_fill_fee_population_v1)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._sell_fill_fee_population_sha_v1(dayu_shadow_execution.sell_fill_fee_population_v1),
    dayu_shadow_execution._sell_fill_fee_ledger_children_v1(dayu_platform.execution_effect_bundles,
        dayu_platform.shadow_ledger_transactions[],dayu_platform.shadow_ledger_postings[],json),
    dayu_shadow_execution._sell_fill_fee_manifest_header_v1(dayu_platform.execution_effect_bundles,jsonb),
    dayu_shadow_execution._prepare_sell_fill_fee_population_v1(dayu_platform.execution_effect_bundles,
        dayu_shadow_execution.sell_fill_candidate_plan_v1,dayu_platform.shadow_orders,dayu_platform.quant_policy_snapshots,
        dayu_platform.shadow_admission_reservation_memberships[],dayu_platform.shadow_reservations[],
        dayu_platform.shadow_cash_accounts,dayu_platform.shadow_position_lots),
    dayu_shadow_execution._assert_sell_fill_fee_population_persisted_v1(dayu_shadow_execution.sell_fill_fee_population_v1)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
