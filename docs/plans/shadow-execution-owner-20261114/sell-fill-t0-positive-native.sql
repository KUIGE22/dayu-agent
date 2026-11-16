-- 隔离共装候选。正费用首笔全量 Q0 SELL 在原 O14 预检前签发事务内见证。
-- Q47 两个原外键默认仍立即检查。写入方只在该笔操作中延迟并在原生分录完成后复查。
CREATE TABLE dayu_shadow_execution.sell_fill_positive_fee_witnesses_v1 (
    tenant_id uuid NOT NULL,
    effect_id uuid NOT NULL,
    effect_version bigint NOT NULL CHECK (effect_version=1),
    effect_sha256 character(64) NOT NULL,
    writer_xid xid8 NOT NULL,
    population dayu_shadow_execution.sell_fill_fee_population_v1 NOT NULL,
    policy dayu_platform.quant_policy_snapshots NOT NULL,
    PRIMARY KEY (tenant_id,effect_id,effect_version),
    FOREIGN KEY (tenant_id,effect_id,effect_version,effect_sha256)
        REFERENCES dayu_platform.execution_effect_bundles
            (tenant_id,execution_effect_bundle_id,effect_bundle_version,effect_bundle_sha256)
        ON DELETE RESTRICT
);
ALTER TABLE dayu_shadow_execution.sell_fill_positive_fee_witnesses_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_shadow_execution.sell_fill_positive_fee_witnesses_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY sell_positive_fee_read ON dayu_shadow_execution.sell_fill_positive_fee_witnesses_v1
    FOR SELECT TO dayu_platform_function_owner USING (tenant_id::text=current_setting('app.tenant_id',true));
CREATE POLICY sell_positive_fee_insert ON dayu_shadow_execution.sell_fill_positive_fee_witnesses_v1
    FOR INSERT TO dayu_platform_function_owner WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));
REVOKE ALL ON dayu_shadow_execution.sell_fill_positive_fee_witnesses_v1
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher,dayu_platform_function_owner;
GRANT SELECT,INSERT ON dayu_shadow_execution.sell_fill_positive_fee_witnesses_v1 TO dayu_platform_function_owner;
CREATE TRIGGER tr_sell_positive_fee_immutable BEFORE UPDATE OR DELETE ON dayu_shadow_execution.sell_fill_positive_fee_witnesses_v1
    FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER tr_sell_positive_fee_no_truncate BEFORE TRUNCATE ON dayu_shadow_execution.sell_fill_positive_fee_witnesses_v1
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_shadow_execution.sell_fill_positive_fee_witnesses_v1 ENABLE ALWAYS TRIGGER tr_sell_positive_fee_immutable;
ALTER TABLE dayu_shadow_execution.sell_fill_positive_fee_witnesses_v1 ENABLE ALWAYS TRIGGER tr_sell_positive_fee_no_truncate;

-- 两笔费用交易各有精确两条分录。其余账本人口必须等于 Q66 原 G04 清单。
CREATE FUNCTION dayu_shadow_execution._assert_sell_fill_positive_fee_plan_v1(
    p_population dayu_shadow_execution.sell_fill_fee_population_v1,p_policy dayu_platform.quant_policy_snapshots
) RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    effect dayu_platform.execution_effect_bundles:=p_population.effect;
    order_row dayu_platform.shadow_orders:=p_population.order_row;
    fill_row dayu_platform.shadow_fills:=p_population.fill_row;
    fee_row dayu_platform.shadow_fee_accruals:=p_population.fee_row;
    accrual dayu_platform.shadow_ledger_transactions:=p_population.transaction_rows[3];
    settlement dayu_platform.shadow_ledger_transactions:=p_population.transaction_rows[4];
    accrual_posts dayu_platform.shadow_ledger_postings[];
    settlement_posts dayu_platform.shadow_ledger_postings[];
    operation jsonb:=dayu_shadow_execution._buy_fill_effect_identity_v1(effect);
    scope jsonb:=operation-ARRAY['effect_kind','effect_ordinal','execution_effect_bundle_id','effect_bundle_version'];
    manifest jsonb;
    invalid constant text:='FEE_CHAIN_CONSTRAINT_VIOLATION';
BEGIN
    IF (p_population.population_sha256=dayu_shadow_execution._sell_fill_fee_population_sha_v1(p_population)
        AND effect.effect_bundle_sha256=dayu_platform._economic_hash_v1_internal('DAYU_EFFECT_BUNDLE_SOURCE_V1',
            convert_to(dayu_platform._economic_q066_hash_json_v1_internal(effect),'UTF8'))
        AND effect.child_manifest_root_sha256=dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_CHILD_MANIFEST_V2',effect.child_manifest_bytes)
        AND effect.arm_code IN ('Q0','A1','A2')
        AND (effect.effect_kind,effect.effect_ordinal,effect.effect_bundle_version,
             effect.expected_fill_count,effect.expected_fee_accrual_count,effect.expected_order_event_count,
             effect.expected_checkpoint_count,effect.expected_settlement_obligation_count,effect.expected_reservation_delta_count)
            =('FILL',0,1,1,1,1,1,0,2)
        AND effect.expected_ledger_transaction_count IN (4,5)
        AND effect.expected_ledger_posting_count=2*effect.expected_ledger_transaction_count
        AND (array_lower(p_population.transaction_rows,1),cardinality(p_population.transaction_rows),
             array_lower(p_population.posting_rows,1),cardinality(p_population.posting_rows))
            =(1,effect.expected_ledger_transaction_count,1,effect.expected_ledger_posting_count)
        AND (order_row.side,order_row.state,fill_row.fill_side,fill_row.fill_ordinal,fee_row.fee_ordinal)
            =('SELL','FILLED','SELL',0,0)
        AND (order_row.ordered_quantity,order_row.filled_quantity)=(fill_row.quantity,fill_row.quantity)
        AND fill_row.quantity>0 AND fill_row.notional_minor=fill_row.quantity*fill_row.price_minor
        AND to_jsonb(order_row)@>scope AND to_jsonb(fill_row)@>scope AND to_jsonb(fee_row)@>scope
        AND (order_row.order_id,order_row.order_version,order_row.order_sha256)
            =(fill_row.order_id,fill_row.order_version,fill_row.order_sha256)
        AND (fee_row.order_id,fee_row.order_version,fee_row.order_sha256,fee_row.fill_id,fee_row.fill_ordinal,fee_row.fill_sha256)
            =(fill_row.order_id,fill_row.order_version,fill_row.order_sha256,fill_row.fill_id,fill_row.fill_ordinal,fill_row.fill_sha256)
        AND (fill_row.bundle_effect_kind,fill_row.bundle_effect_ordinal,fill_row.execution_effect_bundle_id,
             fill_row.effect_bundle_version,fill_row.effect_bundle_sha256,fill_row.occurred_at)
            =(effect.effect_kind,effect.effect_ordinal,effect.execution_effect_bundle_id,
             effect.effect_bundle_version,effect.effect_bundle_sha256,effect.created_at)
        AND (fee_row.bundle_effect_kind,fee_row.bundle_effect_ordinal,fee_row.execution_effect_bundle_id,
             fee_row.effect_bundle_version,fee_row.effect_bundle_sha256,fee_row.occurred_at)
            =(effect.effect_kind,effect.effect_ordinal,effect.execution_effect_bundle_id,
             effect.effect_bundle_version,effect.effect_bundle_sha256,effect.created_at)
        AND fee_row.incremental_fee_minor>0 AND p_policy.tenant_id=effect.tenant_id AND p_policy.state='SEALED'
        AND fee_row.incremental_fee_minor=dayu_platform.fee_cumulative_v1(p_policy,'SELL',fill_row.quantity,fill_row.notional_minor)
        AND fee_row.fee_policy_sha256=p_policy.fee_tax_slippage_sha256 AND fee_row.fee_currency=p_policy.currency
        AND fee_row.cumulative_notional_minor=fill_row.notional_minor AND fee_row.cumulative_fee_minor=fee_row.incremental_fee_minor
        AND fee_row.fee_sha256=dayu_platform.fee_leaf_sha256_v1(fee_row,fill_row,p_policy)
        AND accrual.ledger_transaction_id<>settlement.ledger_transaction_id
        AND (accrual.ledger_transaction_id,accrual.transaction_version,accrual.transaction_fingerprint,
             accrual.economic_transaction_ordinal,accrual.transaction_kind,accrual.transaction_amount_minor)
            =(fee_row.fee_accrual_transaction_id,fee_row.fee_accrual_version,fee_row.fee_accrual_fingerprint,
             2,'FEE_ACCRUAL',fee_row.fee_accrual_amount_minor)
        AND (settlement.ledger_transaction_id,settlement.transaction_version,settlement.transaction_fingerprint,
             settlement.economic_transaction_ordinal,settlement.transaction_kind,settlement.transaction_amount_minor)
            =(fee_row.fee_settlement_transaction_id,fee_row.fee_settlement_version,fee_row.fee_settlement_fingerprint,
             3,'FEE_SETTLEMENT',fee_row.fee_settlement_amount_minor)
        AND (accrual.transaction_amount_minor,settlement.transaction_amount_minor)
            =(fee_row.incremental_fee_minor,fee_row.incremental_fee_minor)
        AND NOT EXISTS (
            SELECT 1 FROM unnest(ARRAY[accrual,settlement]) t
            WHERE (to_jsonb(t)@>dayu_shadow_execution._buy_fill_effect_scope_v1(operation)
                AND (t.effect_effect_bundle_id,t.effect_effect_bundle_version,t.effect_effect_bundle_sha256,
                     t.economic_commit_ordinal,t.economic_manifest_root_sha256,t.economic_commit_sha256,
                     t.security_id,t.currency,t.created_at)
                    =(effect.execution_effect_bundle_id,effect.effect_bundle_version,effect.effect_bundle_sha256,
                     effect.economic_commit_ordinal,effect.economic_manifest_root_sha256,effect.economic_commit_sha256,
                     fill_row.security_id,p_policy.currency,effect.created_at)
                AND num_nonnulls(t.reverse_of_transaction_id,t.reverse_of_version,t.reverse_of_fingerprint)=0) IS NOT TRUE)
       ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT array_agg(p ORDER BY p.posting_ordinal) INTO accrual_posts
    FROM unnest(p_population.posting_rows) p
    WHERE (p.tenant_id,p.ledger_transaction_id,p.transaction_version,p.transaction_fingerprint)
        =(accrual.tenant_id,accrual.ledger_transaction_id,accrual.transaction_version,accrual.transaction_fingerprint);
    SELECT array_agg(p ORDER BY p.posting_ordinal) INTO settlement_posts
    FROM unnest(p_population.posting_rows) p
    WHERE (p.tenant_id,p.ledger_transaction_id,p.transaction_version,p.transaction_fingerprint)
        =(settlement.tenant_id,settlement.ledger_transaction_id,settlement.transaction_version,settlement.transaction_fingerprint);
    IF (cardinality(accrual_posts)=2 AND cardinality(settlement_posts)=2
        AND ((accrual_posts[1]).account_kind,(accrual_posts[1]).system_account_code,
             (accrual_posts[2]).account_kind,(accrual_posts[2]).system_account_code,
             (settlement_posts[1]).account_kind,(settlement_posts[1]).system_account_code,
             (settlement_posts[2]).account_kind,(settlement_posts[2]).reservation_purpose)
            =('SYSTEM_FEE','FEE_EXPENSE','SYSTEM_EQUITY','FEE_PAYABLE',
              'SYSTEM_EQUITY','FEE_PAYABLE','CASH_RESERVED','SELL_FEE_CASH_CEILING')
        AND (settlement_posts[2]).cash_account_id=(settlement_posts[2]).reservation_cash_account_id
        AND (settlement_posts[2]).cash_currency=p_policy.currency
        AND NOT EXISTS (
            SELECT 1 FROM unnest(accrual_posts||settlement_posts) p
            WHERE (p.security_id,p.currency,p.debit,p.credit) IS DISTINCT FROM ROW(
                fill_row.security_id,p_policy.currency,
                CASE p.posting_ordinal WHEN 0 THEN fee_row.incremental_fee_minor ELSE 0::numeric END,
                CASE p.posting_ordinal WHEN 1 THEN fee_row.incremental_fee_minor ELSE 0::numeric END))
       ) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_platform._ledger_native_assert_hashes_v1_internal(accrual,'FILL','FEE_ACCRUAL',accrual_posts);
    PERFORM dayu_platform._ledger_native_assert_hashes_v1_internal(settlement,'FILL','FEE_SETTLEMENT',settlement_posts);
    manifest:=dayu_platform.parse_pg_retained_canonical_document_v1(effect.child_manifest_bytes)::jsonb;
    IF dayu_shadow_execution._sell_fill_fee_manifest_header_v1(effect,manifest) IS NOT TRUE
       OR jsonb_build_object('ledger_transactions',manifest->'families'->'ledger_transactions',
                             'ledger_postings',manifest->'families'->'ledger_postings') IS DISTINCT FROM
          dayu_shadow_execution._sell_fill_fee_ledger_children_v1(effect,p_population.transaction_rows,
              p_population.posting_rows,(manifest->'transaction_plan')::json) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
END;
$body$;

-- 先写真实 Q66/Q46，再签发见证，随后才允许 Q47 引用待写原账本。
CREATE FUNCTION dayu_shadow_execution._register_sell_fill_positive_fee_v1(
    p_population dayu_shadow_execution.sell_fill_fee_population_v1,p_policy dayu_platform.quant_policy_snapshots
) RETURNS void
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    effect dayu_platform.execution_effect_bundles:=p_population.effect;
    actual_effect dayu_platform.execution_effect_bundles;
    actual_fill dayu_platform.shadow_fills;
    actual_policy dayu_platform.quant_policy_snapshots;
    invalid constant text:='FEE_CHAIN_CONSTRAINT_VIOLATION';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR effect.tenant_id IS NULL
       OR effect.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 OR current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR NOT row_security_active('dayu_shadow_execution.sell_fill_positive_fee_witnesses_v1'::regclass) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    PERFORM dayu_shadow_execution._assert_sell_fill_positive_fee_plan_v1(p_population,p_policy);
    SELECT e.* INTO STRICT actual_effect FROM dayu_platform.execution_effect_bundles e
    WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256)
        =(effect.tenant_id,effect.execution_effect_bundle_id,effect.effect_bundle_version,effect.effect_bundle_sha256);
    SELECT f.* INTO STRICT actual_fill FROM dayu_platform.shadow_fills f
    WHERE (f.tenant_id,f.execution_effect_bundle_id,f.effect_bundle_version,f.effect_bundle_sha256)
        =(effect.tenant_id,effect.execution_effect_bundle_id,effect.effect_bundle_version,effect.effect_bundle_sha256);
    SELECT p.* INTO STRICT actual_policy
    FROM dayu_platform.quant_experiment_units u JOIN dayu_platform.quant_policy_snapshots p
        USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,
           u.decision_batch_id,u.decision_batch_version,u.decision_batch_sha256,
           u.unit_id,u.unit_version,u.unit_sha256,u.candidate_id,u.security_id)
        =(effect.tenant_id,effect.experiment_id,effect.experiment_version,effect.experiment_config_sha256,
          effect.decision_batch_id,effect.decision_batch_version,effect.decision_batch_sha256,
          effect.unit_id,effect.unit_version,effect.unit_sha256,effect.candidate_id,effect.security_id);
    IF (actual_effect,actual_fill,actual_policy) IS DISTINCT FROM (effect,p_population.fill_row,p_policy)
       OR EXISTS (SELECT 1 FROM dayu_platform.shadow_fee_accruals f
           WHERE (f.tenant_id,f.order_id,f.order_version)=(effect.tenant_id,actual_fill.order_id,actual_fill.order_version))
       OR EXISTS (SELECT 1 FROM dayu_platform.shadow_ledger_transactions t WHERE t.tenant_id=effect.tenant_id
           AND (t.effect_effect_bundle_id=effect.execution_effect_bundle_id
             OR t.ledger_transaction_id IN ((p_population.fee_row).fee_accrual_transaction_id,
                                           (p_population.fee_row).fee_settlement_transaction_id))) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    INSERT INTO dayu_shadow_execution.sell_fill_positive_fee_witnesses_v1
    VALUES (effect.tenant_id,effect.execution_effect_bundle_id,effect.effect_bundle_version,effect.effect_bundle_sha256,
        pg_current_xact_id(),p_population,p_policy);
EXCEPTION WHEN no_data_found OR too_many_rows OR unique_violation THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

-- 待写证明只在签发事务且尚无账本行时有效。已写路径包含全部实际原生人口。
CREATE FUNCTION dayu_shadow_execution._read_sell_fill_positive_fee_population_v1(
    p_fee dayu_platform.shadow_fee_accruals,p_fill dayu_platform.shadow_fills,
    p_order dayu_platform.shadow_orders,p_policy dayu_platform.quant_policy_snapshots
) RETURNS dayu_shadow_execution.sell_fill_fee_population_v1
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    witness dayu_shadow_execution.sell_fill_positive_fee_witnesses_v1;
    population dayu_shadow_execution.sell_fill_fee_population_v1;
    order_row dayu_platform.shadow_orders;
    invalid constant text:='FEE_CHAIN_CONSTRAINT_VIOLATION';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR p_fee.tenant_id IS NULL
       OR p_fee.tenant_id::text IS DISTINCT FROM current_setting('app.tenant_id',true)
       OR pg_my_temp_schema()<>0 OR current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR NOT row_security_active('dayu_shadow_execution.sell_fill_positive_fee_witnesses_v1'::regclass) THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    SELECT w.* INTO STRICT witness FROM dayu_shadow_execution.sell_fill_positive_fee_witnesses_v1 w
    WHERE (w.tenant_id,w.effect_id,w.effect_version,w.effect_sha256)
        =(p_fee.tenant_id,p_fee.execution_effect_bundle_id,p_fee.effect_bundle_version,p_fee.effect_bundle_sha256);
    population:=witness.population;
    order_row:=population.order_row;
    IF (population.fee_row,population.fill_row,witness.policy) IS DISTINCT FROM (p_fee,p_fill,p_policy)
       OR (p_order.tenant_id,p_order.order_id,p_order.order_version,p_order.order_sha256,
           p_order.side,p_order.ordered_quantity,p_order.lot_size,p_order.admission_id)
          IS DISTINCT FROM (order_row.tenant_id,order_row.order_id,order_row.order_version,order_row.order_sha256,
           order_row.side,order_row.ordered_quantity,order_row.lot_size,order_row.admission_id) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    -- 签发已核验见证计划和清单。历史读回对照同一不可变见证与实际原生人口。
    IF EXISTS (SELECT 1 FROM dayu_platform.shadow_ledger_transactions t WHERE t.tenant_id=witness.tenant_id
        AND (t.effect_effect_bundle_id=witness.effect_id
          OR t.ledger_transaction_id IN (p_fee.fee_accrual_transaction_id,p_fee.fee_settlement_transaction_id))) THEN
        PERFORM dayu_shadow_execution._assert_sell_fill_fee_population_persisted_v1(population);
    ELSIF witness.writer_xid IS DISTINCT FROM pg_current_xact_id_if_assigned() THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN population;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._require_sell_fill_positive_fee_persisted_v1() RETURNS trigger
LANGUAGE plpgsql VOLATILE SECURITY DEFINER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
BEGIN
    IF NEW.writer_xid IS DISTINCT FROM pg_current_xact_id_if_assigned()
       OR (NEW.tenant_id,NEW.effect_id,NEW.effect_version,NEW.effect_sha256) IS DISTINCT FROM
          (((NEW.population).effect).tenant_id,((NEW.population).effect).execution_effect_bundle_id,
           ((NEW.population).effect).effect_bundle_version,((NEW.population).effect).effect_bundle_sha256) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE='FEE_CHAIN_CONSTRAINT_VIOLATION';
    END IF;
    PERFORM dayu_shadow_execution._assert_sell_fill_fee_population_persisted_v1(NEW.population);
    RETURN NULL;
END;
$body$;

CREATE CONSTRAINT TRIGGER ct_sell_positive_fee_persisted
AFTER INSERT ON dayu_shadow_execution.sell_fill_positive_fee_witnesses_v1
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
EXECUTE FUNCTION dayu_shadow_execution._require_sell_fill_positive_fee_persisted_v1();
ALTER TABLE dayu_shadow_execution.sell_fill_positive_fee_witnesses_v1 ENABLE ALWAYS TRIGGER ct_sell_positive_fee_persisted;

ALTER FUNCTION dayu_shadow_execution._assert_sell_fill_positive_fee_plan_v1(
    dayu_shadow_execution.sell_fill_fee_population_v1,dayu_platform.quant_policy_snapshots) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._register_sell_fill_positive_fee_v1(
    dayu_shadow_execution.sell_fill_fee_population_v1,dayu_platform.quant_policy_snapshots) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._read_sell_fill_positive_fee_population_v1(
    dayu_platform.shadow_fee_accruals,dayu_platform.shadow_fills,dayu_platform.shadow_orders,
    dayu_platform.quant_policy_snapshots) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._require_sell_fill_positive_fee_persisted_v1() OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._assert_sell_fill_positive_fee_plan_v1(
    dayu_shadow_execution.sell_fill_fee_population_v1,dayu_platform.quant_policy_snapshots),
    dayu_shadow_execution._register_sell_fill_positive_fee_v1(
        dayu_shadow_execution.sell_fill_fee_population_v1,dayu_platform.quant_policy_snapshots),
    dayu_shadow_execution._read_sell_fill_positive_fee_population_v1(
        dayu_platform.shadow_fee_accruals,dayu_platform.shadow_fills,dayu_platform.shadow_orders,dayu_platform.quant_policy_snapshots),
    dayu_shadow_execution._require_sell_fill_positive_fee_persisted_v1()
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;

DO $install$
DECLARE
    owner_oid constant oid:='dayu_platform_function_owner'::regrole;
    fee_rel constant regclass:='dayu_platform.shadow_fee_accruals'::regclass;
    ledger_rel constant regclass:='dayu_platform.shadow_ledger_transactions'::regclass;
    fk_common constant text[]:=ARRAY['tenant_id','experiment_id','experiment_version','experiment_config_sha256','arm_id','arm_code',
        'portfolio_id','portfolio_version','portfolio_sha256'];
    fk_effect constant text[]:=ARRAY['effect_decision_batch_id','effect_decision_batch_version','effect_decision_batch_sha256',
        'effect_unit_id','effect_unit_version','effect_unit_sha256','effect_candidate_id','effect_security_id',
        'effect_execution_window_id','effect_effect_kind','effect_effect_ordinal','effect_effect_bundle_id',
        'effect_effect_bundle_version','effect_effect_bundle_sha256'];
    original pg_proc%ROWTYPE;
    installed pg_proc%ROWTYPE;
    original_fk pg_constraint%ROWTYPE;
    installed_fk pg_constraint%ROWTYPE;
    fee_kind text;
    source_keys text[];
    target_keys text[];
    successor text;
    begin_marker constant text:=E'\nBEGIN\n';
    branch constant text:=$branch$
BEGIN
 IF (p_fee.incremental_fee_minor>0 AND p_order.side='SELL' AND p_fill.fill_side='SELL'
     AND p_fee.arm_code IN ('Q0','A1','A2') AND (p_fee.bundle_effect_kind,p_fee.bundle_effect_ordinal,p_fee.effect_bundle_version,
          p_fee.fill_ordinal,p_fee.fee_ordinal)=('FILL',0,1,0,0)
     AND p_fill.quantity=p_order.ordered_quantity
     AND EXISTS (
        SELECT 1 FROM dayu_shadow_execution.sell_fill_positive_fee_witnesses_v1 w
        WHERE (w.tenant_id,w.effect_id,w.effect_version,w.effect_sha256)
            =(p_fee.tenant_id,p_fee.execution_effect_bundle_id,p_fee.effect_bundle_version,p_fee.effect_bundle_sha256)
     )) IS TRUE THEN
  PERFORM dayu_shadow_execution._read_sell_fill_positive_fee_population_v1(p_fee,p_fill,p_order,p_policy);
  RETURN;
 END IF;
$branch$;
    invalid constant text:='SHADOW_SELL_POSITIVE_FEE_DEPLOYMENT_INVALID';
BEGIN
    IF current_user<>session_user OR current_setting('role',true) IS DISTINCT FROM 'none'
       OR current_setting('server_encoding') IS DISTINCT FROM 'UTF8'
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR pg_my_temp_schema()<>0
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname=session_user AND rolsuper) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
    SELECT p.* INTO STRICT original FROM pg_proc p
    WHERE p.oid=to_regprocedure('dayu_platform.fee_positive_population_exact_v1(dayu_platform.shadow_fee_accruals,dayu_platform.shadow_fills,dayu_platform.shadow_orders,dayu_platform.quant_policy_snapshots)');
    IF original.proowner<>owner_oid OR original.prokind<>'f' OR original.proretset OR original.proisstrict
       OR NOT original.prosecdef OR original.provolatile<>'s' OR original.proparallel<>'u' OR original.pronargdefaults<>0
       OR original.prorettype<>'pg_catalog.void'::regtype
       OR original.prolang IS DISTINCT FROM (SELECT oid FROM pg_language WHERE lanname='plpgsql')
       OR original.proconfig IS DISTINCT FROM ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']
       OR EXISTS (SELECT 1 FROM aclexplode(COALESCE(original.proacl,acldefault('f',owner_oid))) a WHERE a.grantee<>owner_oid)
       OR encode(sha256(convert_to(original.prosrc,'UTF8')),'hex')
          IS DISTINCT FROM '4ed23411f23000f0e68d9fe536d15ecebb9be24e84b7e924cbc6008fe11b8606'
       OR length(original.prosrc)-length(replace(original.prosrc,begin_marker,''))<>length(begin_marker) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL='original fee predicate';
    END IF;
    LOCK TABLE dayu_platform.shadow_fee_accruals IN ACCESS EXCLUSIVE MODE;
    FOREACH fee_kind IN ARRAY ARRAY['accrual','settlement'] LOOP
        SELECT c.* INTO STRICT original_fk FROM pg_constraint c
        WHERE c.conrelid=fee_rel AND c.conname='fk_fee_'||fee_kind||'_lt';
        SELECT array_agg(a.attname::text ORDER BY k.ordinality) INTO source_keys
        FROM unnest(original_fk.conkey) WITH ORDINALITY k(attnum,ordinality)
        JOIN pg_attribute a ON a.attrelid=fee_rel AND a.attnum=k.attnum AND NOT a.attisdropped;
        SELECT array_agg(a.attname::text ORDER BY k.ordinality) INTO target_keys
        FROM unnest(original_fk.confkey) WITH ORDINALITY k(attnum,ordinality)
        JOIN pg_attribute a ON a.attrelid=ledger_rel AND a.attnum=k.attnum AND NOT a.attisdropped;
        IF (original_fk.contype,original_fk.confrelid,original_fk.confmatchtype,
             original_fk.confupdtype,original_fk.confdeltype,original_fk.convalidated,
             original_fk.condeferrable,original_fk.condeferred,original_fk.conparentid)
            IS DISTINCT FROM ROW('f'::"char",ledger_rel::oid,'s'::"char",'a'::"char",'r'::"char",true,false,false,0::oid)
           OR source_keys IS DISTINCT FROM fk_common||ARRAY['fee_'||fee_kind||'_transaction_id','fee_'||fee_kind||'_version',
                'fee_'||fee_kind||'_fingerprint','fee_'||fee_kind||'_kind','fee_currency','fee_'||fee_kind||'_amount_minor']
                ||ARRAY(SELECT 'fee_'||fee_kind||'_'||k FROM unnest(fk_effect) WITH ORDINALITY e(k,o) ORDER BY o)
           OR target_keys IS DISTINCT FROM fk_common||ARRAY['ledger_transaction_id','transaction_version',
                'transaction_fingerprint','transaction_kind','currency','transaction_amount_minor']||fk_effect THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL='original Q47 foreign key '||fee_kind;
        END IF;
        EXECUTE format('ALTER TABLE dayu_platform.shadow_fee_accruals ALTER CONSTRAINT %I DEFERRABLE INITIALLY IMMEDIATE',
            original_fk.conname);
        SELECT c.* INTO STRICT installed_fk FROM pg_constraint c WHERE c.oid=original_fk.oid;
        IF NOT installed_fk.condeferrable OR installed_fk.condeferred OR
           (to_jsonb(installed_fk)-'condeferrable') IS DISTINCT FROM (to_jsonb(original_fk)-'condeferrable') THEN
            RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL='successor Q47 foreign key '||fee_kind;
        END IF;
    END LOOP;
    successor:=replace(original.prosrc,begin_marker,branch);
    EXECUTE replace(pg_get_functiondef(original.oid),original.prosrc,successor);
    SELECT p.* INTO STRICT installed FROM pg_proc p WHERE p.oid=original.oid;
    IF installed.prosrc IS DISTINCT FROM successor
       OR (to_jsonb(installed)-'prosrc') IS DISTINCT FROM (to_jsonb(original)-'prosrc') THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid,DETAIL='successor fee predicate';
    END IF;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
END;
$install$;

-- 写入或重放前核对正费用共装的实际后像。
CREATE FUNCTION dayu_shadow_execution._assert_sell_fill_positive_native_v1() RETURNS void
LANGUAGE plpgsql STABLE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    owner_oid constant oid:='dayu_platform_function_owner'::regrole;
    witness_oid constant regclass:='dayu_shadow_execution.sell_fill_positive_fee_witnesses_v1'::regclass;
    fee_rel constant regclass:='dayu_platform.shadow_fee_accruals'::regclass;
    ledger_rel constant regclass:='dayu_platform.shadow_ledger_transactions'::regclass;
    invalid constant text:='SHADOW_SELL_POSITIVE_FEE_DEPLOYMENT_INVALID';
BEGIN
    IF current_setting('server_encoding') IS DISTINCT FROM 'UTF8'
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin'
       OR pg_my_temp_schema()<>0
       OR NOT EXISTS (
           SELECT 1 FROM pg_proc p
           WHERE p.oid=to_regprocedure('dayu_platform.fee_positive_population_exact_v1(dayu_platform.shadow_fee_accruals,dayu_platform.shadow_fills,dayu_platform.shadow_orders,dayu_platform.quant_policy_snapshots)')
             AND p.proowner=owner_oid AND p.prokind='f' AND NOT p.proretset AND NOT p.proisstrict
             AND p.prosecdef AND p.provolatile='s' AND p.proparallel='u' AND p.pronargdefaults=0
             AND p.prorettype='pg_catalog.void'::regtype
             AND p.prolang=(SELECT oid FROM pg_language WHERE lanname='plpgsql')
             AND p.proconfig=ARRAY['search_path=pg_catalog, dayu_platform','row_security=on']
             AND NOT EXISTS (SELECT 1 FROM aclexplode(COALESCE(p.proacl,acldefault('f',owner_oid))) a
                             WHERE a.grantee<>owner_oid)
             AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')
                 ='e3a6bea8c4ac065829c6f8aedb8dc8a8fac320382d0e87418eae559af897152b'
       ) OR EXISTS (
           SELECT 1 FROM (VALUES
               ('dayu_shadow_execution._assert_sell_fill_positive_fee_plan_v1(dayu_shadow_execution.sell_fill_fee_population_v1,dayu_platform.quant_policy_snapshots)',
                '255fe0c245e97c6b580f3cb10898987eaeee7d5e70afb7da45084fa2f59d5e07','s',false,'pg_catalog.void'),
               ('dayu_shadow_execution._register_sell_fill_positive_fee_v1(dayu_shadow_execution.sell_fill_fee_population_v1,dayu_platform.quant_policy_snapshots)',
                '076e23fa6679dce0eb44c48d936627427a736c4518fd22214631b481ebc2e5f7','v',false,'pg_catalog.void'),
               ('dayu_shadow_execution._read_sell_fill_positive_fee_population_v1(dayu_platform.shadow_fee_accruals,dayu_platform.shadow_fills,dayu_platform.shadow_orders,dayu_platform.quant_policy_snapshots)',
                '8712d52bfa2cf7ec7a13df51a3f2b33343235d64db8eca2a9b1337bca8776550','s',false,'dayu_shadow_execution.sell_fill_fee_population_v1'),
               ('dayu_shadow_execution._require_sell_fill_positive_fee_persisted_v1()',
                '8464faa0434914c6093e2aae1afbf8f80f8b24624cf43ab677c4cf59e04bb942','v',true,'pg_catalog.trigger'),
               ('dayu_shadow_execution._assert_sell_fill_fee_population_persisted_v1(dayu_shadow_execution.sell_fill_fee_population_v1)',
                '1899dfafc8ea07c7368a2ffdb5933490a2c7888578b57c04cf77d35bebf711fc','s',false,'pg_catalog.void')
           ) e(signature,source_sha256,volatility,definer,return_type)
           LEFT JOIN pg_proc p ON p.oid=to_regprocedure(e.signature)
           WHERE p.oid IS NULL OR p.proowner<>owner_oid OR p.prokind<>'f'
              OR p.proretset OR p.proisstrict OR p.prosecdef IS DISTINCT FROM e.definer
              OR p.provolatile::text IS DISTINCT FROM e.volatility OR p.proparallel<>'u' OR p.pronargdefaults<>0
              OR p.prorettype IS DISTINCT FROM to_regtype(e.return_type)
              OR p.prolang IS DISTINCT FROM (SELECT oid FROM pg_language WHERE lanname='plpgsql')
              OR p.proconfig IS DISTINCT FROM ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC']
              OR EXISTS (SELECT 1 FROM aclexplode(COALESCE(p.proacl,acldefault('f',owner_oid))) a WHERE a.grantee<>owner_oid)
              OR encode(sha256(convert_to(p.prosrc,'UTF8')),'hex') IS DISTINCT FROM e.source_sha256
       ) OR NOT EXISTS (
           SELECT 1 FROM pg_proc p
           WHERE p.oid=to_regprocedure('dayu_shadow_execution._sell_fill_fee_population_sha_v1(dayu_shadow_execution.sell_fill_fee_population_v1)')
             AND p.proowner=owner_oid AND p.prokind='f' AND NOT p.proretset AND p.proisstrict
             AND NOT p.prosecdef AND p.provolatile='i' AND p.proparallel='u' AND p.pronargdefaults=0
             AND p.prorettype='pg_catalog.bpchar'::regtype
             AND p.prolang=(SELECT oid FROM pg_language WHERE lanname='sql')
             AND p.proconfig=ARRAY['search_path=pg_catalog, pg_temp','row_security=on','TimeZone=UTC','bytea_output=hex']
             AND NOT EXISTS (SELECT 1 FROM aclexplode(COALESCE(p.proacl,acldefault('f',owner_oid))) a
                             WHERE a.grantee<>owner_oid)
             AND encode(sha256(convert_to(p.prosrc,'UTF8')),'hex')
                 ='075b86708d087f475ef7d2482de39faee6c9d397781dddc084c96efaa7814533'
       ) OR (SELECT count(*) FROM pg_constraint c
             WHERE c.conrelid=fee_rel AND c.confrelid=ledger_rel
               AND c.conname IN ('fk_fee_accrual_lt','fk_fee_settlement_lt')
               AND (c.contype,c.confmatchtype,c.confupdtype,c.confdeltype)=('f','s','a','r')
               AND c.convalidated AND c.condeferrable AND NOT c.condeferred
               AND cardinality(c.conkey)=29 AND cardinality(c.confkey)=29
               AND (SELECT count(*) FROM pg_trigger t
                    WHERE t.tgconstraint=c.oid AND t.tgisinternal AND t.tgenabled IN ('A','O'))=4)<>2
       OR NOT EXISTS (
           SELECT 1 FROM pg_class c
           WHERE c.oid=witness_oid AND c.relkind='r' AND c.relrowsecurity AND c.relforcerowsecurity
             AND c.relowner<>owner_oid
             AND NOT EXISTS (SELECT 1 FROM aclexplode(COALESCE(c.relacl,acldefault('r',c.relowner))) a
                 WHERE a.grantee<>c.relowner AND
                       (a.grantee<>owner_oid OR a.privilege_type NOT IN ('SELECT','INSERT') OR a.is_grantable))
       ) OR EXISTS (
           SELECT 1 FROM (VALUES
               ('tr_sell_positive_fee_immutable','dayu_shadow_execution._immutable_request_v1()',27,false),
               ('tr_sell_positive_fee_no_truncate','dayu_shadow_execution._immutable_request_v1()',34,false),
               ('ct_sell_positive_fee_persisted','dayu_shadow_execution._require_sell_fill_positive_fee_persisted_v1()',5,true)
           ) e(trigger_name,signature,event_mask,deferred)
           WHERE NOT EXISTS (
               SELECT 1 FROM pg_trigger t
               WHERE (t.tgrelid,t.tgname::text,t.tgfoid)
                        =(witness_oid,e.trigger_name,to_regprocedure(e.signature))
                 AND NOT t.tgisinternal AND t.tgenabled='A' AND t.tgtype=e.event_mask
                 AND t.tgqual IS NULL AND t.tgattr::text='' AND t.tgnargs=0
                 AND (t.tgconstraint<>0,t.tgdeferrable,t.tginitdeferred)=(e.deferred,e.deferred,e.deferred))
       ) THEN
        RAISE EXCEPTION USING ERRCODE='55000',MESSAGE=invalid;
    END IF;
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._assert_sell_fill_positive_native_v1() OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._assert_sell_fill_positive_native_v1()
FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;

SELECT dayu_shadow_execution._assert_sell_fill_positive_native_v1();
