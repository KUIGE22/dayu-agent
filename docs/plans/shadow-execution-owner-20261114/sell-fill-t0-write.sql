-- 隔离共装候选。首笔全量 SELL 复用原 O14、G04 和 O44。
CREATE TABLE dayu_shadow_execution.sell_fill_t0_replay_v1 (
    tenant_id uuid NOT NULL,
    request_id uuid NOT NULL,
    request_record_sha256 character(64) NOT NULL,
    config_hash character(64) NOT NULL,
    operation_bytes bytea NOT NULL,
    economic_anchor dayu_platform.shadow_projection_receipts NOT NULL,
    lot_observation dayu_platform.shadow_projection_receipts NOT NULL,
    reservation_observations dayu_platform.shadow_projection_receipts[] NOT NULL,
    result dayu_shadow_execution.shadow_commit_result_v1 NOT NULL,
    PRIMARY KEY (tenant_id,request_id),
    FOREIGN KEY (tenant_id,request_id) REFERENCES
        dayu_shadow_execution.sell_admission_job_receipts_v1 (tenant_id,request_id) ON DELETE RESTRICT
);
ALTER TABLE dayu_shadow_execution.sell_fill_t0_replay_v1 ENABLE ROW LEVEL SECURITY;
ALTER TABLE dayu_shadow_execution.sell_fill_t0_replay_v1 FORCE ROW LEVEL SECURITY;
CREATE POLICY sell_fill_t0_replay_read ON dayu_shadow_execution.sell_fill_t0_replay_v1
    FOR SELECT TO dayu_platform_function_owner USING (tenant_id::text=current_setting('app.tenant_id',true));
CREATE POLICY sell_fill_t0_replay_insert ON dayu_shadow_execution.sell_fill_t0_replay_v1
    FOR INSERT TO dayu_platform_function_owner WITH CHECK (tenant_id::text=current_setting('app.tenant_id',true));
REVOKE ALL ON dayu_shadow_execution.sell_fill_t0_replay_v1
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
GRANT SELECT,INSERT ON dayu_shadow_execution.sell_fill_t0_replay_v1 TO dayu_platform_function_owner;
CREATE TRIGGER sell_fill_t0_replay_no_change BEFORE UPDATE OR DELETE ON dayu_shadow_execution.sell_fill_t0_replay_v1
    FOR EACH ROW EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
CREATE TRIGGER sell_fill_t0_replay_no_truncate BEFORE TRUNCATE ON dayu_shadow_execution.sell_fill_t0_replay_v1
    FOR EACH STATEMENT EXECUTE FUNCTION dayu_shadow_execution._immutable_request_v1();
ALTER TABLE dayu_shadow_execution.sell_fill_t0_replay_v1 ENABLE ALWAYS TRIGGER sell_fill_t0_replay_no_change;
ALTER TABLE dayu_shadow_execution.sell_fill_t0_replay_v1 ENABLE ALWAYS TRIGGER sell_fill_t0_replay_no_truncate;

-- 由原 G04 核验实际全历史，逐笔比对原生哈希。
CREATE FUNCTION dayu_shadow_execution._verify_sell_fill_t0_ledger_v1(
    p_effect dayu_platform.execution_effect_bundles
) RETURNS dayu_platform.shadow_ledger_transactions[]
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    transactions dayu_platform.shadow_ledger_transactions[];
    one_tx dayu_platform.shadow_ledger_transactions;
    postings dayu_platform.shadow_ledger_postings[];
    plan json;
    roles constant text[]:=ARRAY['FILL_CASH_SELL','FILL_POSITION_SELL','FEE_ACCRUAL','FEE_SETTLEMENT','RELEASE_CASH'];
    invalid constant text:='SHADOW_SELL_FILL_T0_LEDGER_INVALID';
BEGIN
    SELECT array_agg(t ORDER BY t.economic_transaction_ordinal) INTO transactions
    FROM dayu_platform.shadow_ledger_transactions t
    WHERE (t.tenant_id,t.effect_effect_bundle_id,t.effect_effect_bundle_version,t.effect_effect_bundle_sha256)
        =(p_effect.tenant_id,p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version,p_effect.effect_bundle_sha256);
    IF (p_effect.expected_ledger_transaction_count,p_effect.expected_ledger_posting_count)
           NOT IN ((2,4),(4,8),(5,10))
       OR cardinality(transactions) IS DISTINCT FROM p_effect.expected_ledger_transaction_count
       OR ARRAY(SELECT t.economic_transaction_ordinal FROM unnest(transactions) t) IS DISTINCT FROM
          ARRAY(SELECT generate_series(0,p_effect.expected_ledger_transaction_count-1)) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOREACH one_tx IN ARRAY transactions LOOP
        SELECT array_agg(p ORDER BY p.posting_ordinal) INTO postings FROM dayu_platform.shadow_ledger_postings p
        WHERE (p.tenant_id,p.ledger_transaction_id,p.transaction_version,p.transaction_fingerprint)
            =(one_tx.tenant_id,one_tx.ledger_transaction_id,one_tx.transaction_version,one_tx.transaction_fingerprint);
        PERFORM dayu_platform._ledger_native_assert_hashes_v1_internal(
            one_tx,'FILL',roles[one_tx.economic_transaction_ordinal+1],postings);
        PERFORM dayu_platform._ledger_original_relations_v2(one_tx.tenant_id,one_tx.ledger_transaction_id,one_tx.transaction_version);
    END LOOP;
    plan:=dayu_platform._ledger_effect_plan_v2(
        p_effect.tenant_id,p_effect.execution_effect_bundle_id,p_effect.effect_bundle_version);
    IF plan::jsonb IS DISTINCT FROM (convert_from(p_effect.child_manifest_bytes,'UTF8')::jsonb->'transaction_plan') THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    RETURN transactions;
END;
$body$;



-- 接收由私有锁后来源形成的候选。在任何写入前以同一真实领取、批准报价和原账本重建该候选。
CREATE FUNCTION dayu_shadow_execution._write_sell_fill_t0_v1(
    p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint,
    p_candidate dayu_shadow_execution.sell_fill_candidate_plan_v1
) RETURNS dayu_shadow_execution.shadow_commit_result_v1
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    q dayu_shadow_execution.shadow_execution_requests;
    config dayu_fill_control.producer_config_v1;
    replay dayu_shadow_execution.sell_fill_t0_replay_v1;
    admitted dayu_shadow_execution.sell_admission_job_receipts_v1;
    retained dayu_shadow_execution.sell_admission_replay_v1;
    source record;
    market record;
    parent record;
    origin dayu_platform.execution_effect_bundles;
    policy dayu_platform.quant_policy_snapshots;
    before_checkpoint dayu_platform.unit_arm_continuation_checkpoints;
    after_checkpoint dayu_platform.unit_arm_continuation_checkpoints;
    read_checkpoint dayu_platform.unit_arm_continuation_checkpoints;
    before_portfolio dayu_platform.shadow_portfolios;
    after_portfolio dayu_platform.shadow_portfolios;
    read_portfolio dayu_platform.shadow_portfolios;
    before_order dayu_platform.shadow_orders;
    after_order dayu_platform.shadow_orders;
    read_order dayu_platform.shadow_orders;
    before_cash dayu_platform.shadow_cash_accounts;
    after_cash dayu_platform.shadow_cash_accounts;
    read_cash dayu_platform.shadow_cash_accounts;
    before_lot dayu_platform.shadow_position_lots;
    after_lot dayu_platform.shadow_position_lots;
    read_lot dayu_platform.shadow_position_lots;
    before_reservation dayu_platform.shadow_reservations;
    after_reservation dayu_platform.shadow_reservations;
    read_reservation dayu_platform.shadow_reservations;
    reservations dayu_platform.shadow_reservations[];
    closed_reservations dayu_platform.shadow_reservations[]:=ARRAY[]::dayu_platform.shadow_reservations[];
    cash_population dayu_platform.shadow_cash_accounts[];
    lot_population dayu_platform.shadow_position_lots[];
    members dayu_platform.shadow_admission_reservation_memberships[];
    admission_preimage jsonb;
    cash_detail jsonb;
    order_events dayu_platform.shadow_order_events[];
    prior_lot dayu_platform.shadow_projection_receipts;
    draft dayu_shadow_execution.sell_fill_candidate_plan_v1;
    effect dayu_platform.execution_effect_bundles;
    fill_row dayu_platform.shadow_fills;
    fee_row dayu_platform.shadow_fee_accruals;
    fee_population dayu_shadow_execution.sell_fill_fee_population_v1;
    order_event dayu_platform.shadow_order_events;
    anchor dayu_platform.shadow_projection_receipts;
    lot_observation dayu_platform.shadow_projection_receipts;
    reservation_observation dayu_platform.shadow_projection_receipts;
    reservation_observations dayu_platform.shadow_projection_receipts[]:=ARRAY[]::dayu_platform.shadow_projection_receipts[];
    leaves record;
    operation_key character(64);
    stamp timestamptz;
    transactions dayu_platform.shadow_ledger_transactions[];
    result dayu_shadow_execution.shadow_commit_result_v1;
    invalid constant text:='SHADOW_SELL_FILL_T0_WRITE_INVALID';
BEGIN
    IF current_user<>'dayu_platform_function_owner' OR pg_my_temp_schema()<>0
       OR current_setting('session_replication_role') IS DISTINCT FROM 'origin' THEN
        RAISE EXCEPTION USING ERRCODE='42501',MESSAGE='SHADOW_AUTHORIZATION_DENIED';
    END IF;
    PERFORM dayu_shadow_execution._assert_sell_fill_t0_native_v1();
    PERFORM dayu_shadow_execution._assert_sell_fill_positive_native_v1();
    PERFORM dayu_shadow_execution._assert_sell_fill_t0_surplus_native_v1();
    q:=dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    config:=dayu_fill_control._resolve_fill_request_config_v1(p_tenant,p_request);
    SELECT t.* INTO replay FROM dayu_shadow_execution.sell_fill_t0_replay_v1 t
    WHERE (t.tenant_id,t.request_id)=(p_tenant,p_request);
    IF FOUND THEN
        IF p_candidate.operation_bytes IS NOT NULL AND p_candidate.operation_bytes IS DISTINCT FROM replay.operation_bytes THEN
            RAISE EXCEPTION USING ERRCODE='23505',MESSAGE='SHADOW_REQUEST_CONFLICT';
        END IF;
        result:=dayu_shadow_execution._read_sell_fill_t0_commit_v1(q,replay,config.config_hash);
        PERFORM dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
        RETURN result;
    END IF;

    stamp:=(p_candidate.fill_row).occurred_at;
    IF (p_candidate.operation_bytes IS NOT NULL AND (p_candidate.fee_row).incremental_fee_minor>=0
        AND (p_candidate.fill_row).fill_side='SELL' AND isfinite(stamp)
        AND stamp>=q.available_at AND stamp<q.deadline_at AND stamp<=clock_timestamp()) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT a.* INTO STRICT admitted FROM dayu_shadow_execution.sell_admission_job_receipts_v1 a
    WHERE (a.tenant_id,a.request_id,a.request_record_sha256,a.config_hash)
        =(p_tenant,p_request,q.request_record_sha256,config.config_hash);
    SELECT a.* INTO STRICT retained FROM dayu_shadow_execution.sell_admission_replay_v1 a
    WHERE (a.tenant_id,a.operation_key_sha256)=(p_tenant,admitted.operation_key_sha256);
    SELECT a.* INTO STRICT origin FROM dayu_platform.execution_effect_bundles a
    WHERE (a.tenant_id,a.execution_effect_bundle_id,a.effect_bundle_version,a.effect_bundle_sha256,a.effect_key_sha256)
        =(p_tenant,retained.effect_id,retained.effect_version,retained.effect_sha256,admitted.operation_key_sha256);
    SELECT s.* INTO STRICT source FROM dayu_shadow_execution._read_single_sell_admission_source_v1(p_tenant,p_request) s;
    PERFORM pg_advisory_xact_lock(hashtextextended(
        'DAYU_BUY_ADMISSION_SLOT_V1:'||p_tenant::text||':'||source.decision_slot_id::text||':'||source.execution_window_id::text,0));
    SELECT c.* INTO STRICT before_checkpoint FROM dayu_platform.unit_arm_continuation_checkpoints c
    WHERE (c.tenant_id,c.experiment_id,c.experiment_version,c.experiment_config_sha256,c.decision_batch_id,
           c.decision_batch_version,c.decision_batch_sha256,c.unit_id,c.unit_version,c.unit_sha256,c.candidate_id,c.security_id,
           c.arm_id,c.arm_code,c.portfolio_id,c.portfolio_version,c.portfolio_sha256,c.execution_window_id)
        =(origin.tenant_id,origin.experiment_id,origin.experiment_version,origin.experiment_config_sha256,origin.decision_batch_id,
          origin.decision_batch_version,origin.decision_batch_sha256,origin.unit_id,origin.unit_version,origin.unit_sha256,
          origin.candidate_id,origin.security_id,origin.arm_id,origin.arm_code,origin.portfolio_id,origin.portfolio_version,
          origin.portfolio_sha256,origin.execution_window_id)
    FOR UPDATE OF c;
    SELECT p.* INTO STRICT before_portfolio FROM dayu_platform.shadow_portfolios p
    WHERE (p.tenant_id,p.portfolio_id,p.portfolio_version,p.portfolio_sha256)
        =(p_tenant,origin.portfolio_id,origin.portfolio_version,origin.portfolio_sha256)
    FOR UPDATE OF p;
    SELECT array_agg(c.row_data ORDER BY (c.row_data).cash_account_id) INTO cash_population FROM (
        SELECT t AS row_data FROM dayu_platform.shadow_cash_accounts t
        WHERE (t.tenant_id,t.portfolio_id,t.portfolio_version,t.portfolio_sha256)
            =(p_tenant,origin.portfolio_id,origin.portfolio_version,origin.portfolio_sha256)
        ORDER BY t.cash_account_id FOR UPDATE OF t
    ) c;
    SELECT array_agg(l.row_data ORDER BY (l.row_data).lot_id) INTO lot_population FROM (
        SELECT t AS row_data FROM dayu_platform.shadow_position_lots t
        WHERE (t.tenant_id,t.portfolio_id,t.portfolio_version,t.portfolio_sha256)
            =(p_tenant,origin.portfolio_id,origin.portfolio_version,origin.portfolio_sha256)
        ORDER BY t.lot_id FOR UPDATE OF t
    ) l;
    SELECT c.* INTO STRICT before_cash FROM unnest(cash_population) c WHERE c.cash_account_id=source.cash_account_id;
    SELECT l.* INTO STRICT before_lot FROM unnest(lot_population) l WHERE l.lot_id=retained.lot_id;
    SELECT array_agg(m ORDER BY m.membership_ordinal) INTO members
    FROM dayu_platform.shadow_admission_reservation_memberships m
    WHERE (m.tenant_id,m.admission_id)=(p_tenant,retained.admission_id);
    IF cardinality(members) IS DISTINCT FROM 2
       OR ((members[2]).required_amount>=(p_candidate.fee_row).incremental_fee_minor
           AND ((members[2]).required_amount=0 OR (p_candidate.fee_row).incremental_fee_minor>0)) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT array_agg(locked.row_data ORDER BY locked.member_ordinal) INTO reservations
    FROM (
        SELECT r AS row_data,m.membership_ordinal AS member_ordinal
        FROM unnest(members) m JOIN dayu_platform.shadow_reservations r
            ON (r.tenant_id,r.reservation_id)=(m.tenant_id,m.reservation_id)
        ORDER BY r.reservation_id FOR UPDATE OF r
    ) locked;
    IF cardinality(reservations) IS DISTINCT FROM 1+((members[2]).required_amount>0)::integer THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT o.* INTO STRICT before_order FROM dayu_platform.shadow_orders o
    WHERE (o.tenant_id,o.admission_id,o.admission_effect_key_sha256)
        =(p_tenant,retained.admission_id,origin.effect_key_sha256)
    FOR UPDATE OF o;

    SELECT a.* INTO STRICT parent FROM dayu_shadow_execution._read_sell_admission_commit_v1(retained) a;
    SELECT r.* INTO STRICT prior_lot FROM dayu_platform.shadow_projection_receipts r
    WHERE (r.tenant_id,r.portfolio_id,r.portfolio_version,r.subject_kind,r.lot_id,r.economic_operation_key_sha256)
        =(p_tenant,origin.portfolio_id,origin.portfolio_version,'LOT',retained.lot_id,origin.effect_key_sha256);
    result:=dayu_shadow_execution._sell_admission_job_result_v1(q,origin,parent.transactions,false);
    PERFORM dayu_shadow_execution._validate_commit_v1(q,result);
    admission_preimage:=convert_from(retained.pre_e_bytes,'UTF8')::jsonb;
    cash_detail:=convert_from(origin.child_manifest_bytes,'UTF8')::jsonb->'families'->'cash_updated'->0->'detail';
    IF (result.result_sha256=admitted.result_sha256 AND origin IS NOT DISTINCT FROM parent.effect
        AND before_order IS NOT DISTINCT FROM parent.order_row AND before_portfolio.state='OPEN'
        AND (before_lot.row_version,before_lot.projection_sha256)
            =(prior_lot.observed_row_version,prior_lot.observed_projection_sha256)
        AND before_lot.projection_sha256=dayu_platform._economic_hash_v1_internal('DAYU_LOT_FULL_PROJECTION_V1',
            convert_to(dayu_platform._economic_q017_hash_json_v1_internal(before_lot),'UTF8'))
        AND before_checkpoint.checkpoint_sha256=(admission_preimage->>2)::character(64)
        AND before_cash.cash_account_id=(admission_preimage->4->>13)::uuid
        AND CASE WHEN (members[2]).required_amount=0 THEN
            (before_cash.row_version,before_cash.projection_sha256)
                =((admission_preimage->4->>14)::bigint,(admission_preimage->4->>15)::character(64))
        ELSE
            (before_cash.row_version,before_cash.balance_minor,before_cash.reserved_minor,before_cash.last_effect_bundle_sha256)
                =((cash_detail->>'after_version')::bigint,(cash_detail->>'after_balance_minor')::numeric,
                  (cash_detail->>'after_reserved_minor')::numeric,origin.effect_bundle_sha256)
        END
        AND before_cash.projection_sha256=CASE WHEN before_cash.last_effect_kind='FILL' THEN
            dayu_shadow_execution._buy_fill_cash_projection_sha256_v1(before_cash)
        ELSE dayu_fill_control._admission_q016_projection_v1(before_cash) END) IS NOT TRUE THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT array_agg(e ORDER BY e.event_ordinal) INTO order_events FROM dayu_platform.shadow_order_events e
    WHERE (e.tenant_id,e.order_id,e.order_version,e.order_sha256)
        =(p_tenant,before_order.order_id,before_order.order_version,before_order.order_sha256);
    SELECT m.* INTO STRICT market FROM dayu_shadow_execution._resolve_shadow_sell_admission_market_v1(p_tenant,p_request) m;
    SELECT p.* INTO STRICT policy FROM dayu_platform.quant_experiment_units u
    JOIN dayu_platform.quant_policy_snapshots p USING (tenant_id,policy_snapshot_id,policy_snapshot_version,policy_snapshot_sha256)
    WHERE (u.tenant_id,u.experiment_id,u.experiment_version,u.experiment_config_sha256,u.decision_batch_id,
           u.decision_batch_version,u.decision_batch_sha256,u.unit_id,u.unit_version,u.unit_sha256,u.candidate_id,u.security_id)
        =(p_tenant,origin.experiment_id,origin.experiment_version,origin.experiment_config_sha256,origin.decision_batch_id,
          origin.decision_batch_version,origin.decision_batch_sha256,origin.unit_id,origin.unit_version,origin.unit_sha256,
          origin.candidate_id,origin.security_id) AND p.state='SEALED';
    operation_key:=dayu_platform._economic_hash_v1_internal('DAYU_STAGED_SELL_FILL_OPERATION_V1',
        dayu_platform.encode_pg_retained_json_value_v1(json_build_array(
            origin.effect_key_sha256,before_order.order_id,before_order.order_version,before_order.order_sha256,'FILL',0),1));
    draft:=dayu_shadow_execution._project_sell_fill_candidate_v1(origin,before_order,order_events,before_portfolio,
        before_cash,before_lot,members,reservations,policy,operation_key,p_candidate.operation_bytes,
        (market.quote->>'price_minor')::numeric,market.market_event_snapshot_sha256,config.config_hash,stamp);
    IF to_jsonb(draft) IS DISTINCT FROM to_jsonb(p_candidate) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    effect:=dayu_shadow_execution._seal_sell_fill_effect_v1(draft,origin,before_order,before_checkpoint,
        cash_population,lot_population,members,reservations);
    IF (draft.fee_row).incremental_fee_minor>0 THEN
        fee_population:=dayu_shadow_execution._prepare_sell_fill_fee_population_v1(
            effect,draft,before_order,policy,members,reservations,before_cash,before_lot);
        after_order:=fee_population.order_row;
        fill_row:=fee_population.fill_row;
        fee_row:=fee_population.fee_row;
        order_event:=fee_population.order_event;
        transactions:=fee_population.transaction_rows;
    ELSE
        SELECT l.* INTO STRICT leaves FROM dayu_shadow_execution._bind_sell_fill_native_leaves_v1(
            effect,before_order,draft.fill_row,draft.fee_row,draft.order_event,NULL,NULL) l;
        after_order:=leaves.order_row;
        fill_row:=leaves.fill_row;
        fee_row:=leaves.fee_row;
        order_event:=leaves.order_event;
        transactions:=ARRAY(SELECT jsonb_populate_record(t,jsonb_build_object('effect_effect_bundle_sha256',effect.effect_bundle_sha256))
            FROM unnest(draft.transaction_rows) t ORDER BY t.economic_transaction_ordinal);
    END IF;

    PERFORM dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    anchor:=dayu_platform._append_shadow_projection_receipt_v1_internal(
        p_tenant,origin.portfolio_id,origin.portfolio_version,'ECONOMIC_COMMIT',NULL,
        operation_key,'FILL',draft.operation_bytes,stamp);
    IF anchor IS DISTINCT FROM draft.economic_anchor THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    INSERT INTO dayu_platform.execution_effect_bundles SELECT (effect).*;
    INSERT INTO dayu_platform.shadow_fills SELECT (fill_row).*;
    IF fee_row.incremental_fee_minor>0 THEN
        PERFORM dayu_shadow_execution._register_sell_fill_positive_fee_v1(fee_population,policy);
        SET CONSTRAINTS dayu_platform.fk_fee_accrual_lt,dayu_platform.fk_fee_settlement_lt DEFERRED;
    END IF;
    INSERT INTO dayu_platform.shadow_fee_accruals SELECT (fee_row).*;
    UPDATE dayu_platform.shadow_orders o SET
        (state,filled_quantity,closed_at,row_version,projection_sha256,last_decision_batch_id,last_decision_batch_version,
         last_decision_batch_sha256,last_unit_id,last_unit_version,last_unit_sha256,last_candidate_id,last_security_id,
         last_execution_window_id,last_effect_kind,last_effect_ordinal,last_effect_bundle_id,last_effect_bundle_version,last_effect_bundle_sha256)
        =(after_order.state,after_order.filled_quantity,after_order.closed_at,after_order.row_version,after_order.projection_sha256,
          after_order.last_decision_batch_id,after_order.last_decision_batch_version,after_order.last_decision_batch_sha256,
          after_order.last_unit_id,after_order.last_unit_version,after_order.last_unit_sha256,after_order.last_candidate_id,
          after_order.last_security_id,after_order.last_execution_window_id,after_order.last_effect_kind,after_order.last_effect_ordinal,
          after_order.last_effect_bundle_id,after_order.last_effect_bundle_version,after_order.last_effect_bundle_sha256)
    WHERE (o.tenant_id,o.order_id,o.order_version)=(p_tenant,before_order.order_id,before_order.order_version)
        AND o IS NOT DISTINCT FROM before_order RETURNING o.* INTO STRICT read_order;
    IF read_order IS DISTINCT FROM after_order THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    INSERT INTO dayu_platform.shadow_order_events SELECT (order_event).*;
    after_checkpoint:=dayu_shadow_execution._record_sell_fill_t0_checkpoint_witness_v1(
        before_checkpoint,origin,effect,before_order,fill_row,draft.operation_bytes);
    UPDATE dayu_platform.unit_arm_continuation_checkpoints c SET
        (state,closed_at,row_version,checkpoint_sha256,last_decision_batch_id,last_decision_batch_version,
         last_decision_batch_sha256,last_unit_id,last_unit_version,last_unit_sha256,last_candidate_id,last_security_id,
         last_execution_window_id,last_effect_kind,last_effect_ordinal,last_effect_bundle_id,last_effect_bundle_version,last_effect_bundle_sha256)
        =(after_checkpoint.state,after_checkpoint.closed_at,after_checkpoint.row_version,after_checkpoint.checkpoint_sha256,
          after_checkpoint.last_decision_batch_id,after_checkpoint.last_decision_batch_version,after_checkpoint.last_decision_batch_sha256,
          after_checkpoint.last_unit_id,after_checkpoint.last_unit_version,after_checkpoint.last_unit_sha256,after_checkpoint.last_candidate_id,
          after_checkpoint.last_security_id,after_checkpoint.last_execution_window_id,after_checkpoint.last_effect_kind,
          after_checkpoint.last_effect_ordinal,after_checkpoint.last_effect_bundle_id,after_checkpoint.last_effect_bundle_version,
          after_checkpoint.last_effect_bundle_sha256)
    WHERE (c.tenant_id,c.checkpoint_id,c.checkpoint_version)=(p_tenant,before_checkpoint.checkpoint_id,before_checkpoint.checkpoint_version)
        AND c IS NOT DISTINCT FROM before_checkpoint RETURNING c.* INTO STRICT read_checkpoint;
    IF read_checkpoint IS DISTINCT FROM after_checkpoint THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;

    -- Q18 释放余款需读取已过账的原生人口和仍锁定的 Q16 前像。
    IF dayu_platform._post_ledger_transaction_v1_internal(transactions,draft.posting_rows) IS DISTINCT FROM transactions THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF fee_row.incremental_fee_minor>0 THEN
        PERFORM dayu_shadow_execution._assert_sell_fill_fee_population_persisted_v1(fee_population);
        SET CONSTRAINTS dayu_platform.fk_fee_accrual_lt,dayu_platform.fk_fee_settlement_lt IMMEDIATE;
    END IF;

    FOREACH after_reservation IN ARRAY draft.reservations_after LOOP
        SELECT r.* INTO STRICT before_reservation FROM unnest(reservations) r
        WHERE r.reservation_id=after_reservation.reservation_id;
        after_reservation.last_effect_bundle_sha256:=effect.effect_bundle_sha256;
        after_reservation.projection_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_FILL_RESERVATION_FULL_PROJECTION_V1',
            convert_to(dayu_platform._economic_q018_hash_json_v1_internal(after_reservation),'UTF8'));
        UPDATE dayu_platform.shadow_reservations r SET
            (filled_amount,released_amount,remaining_amount,state,closed_at,row_version,projection_sha256,last_decision_batch_id,
             last_decision_batch_version,last_decision_batch_sha256,last_unit_id,last_unit_version,last_unit_sha256,last_candidate_id,
             last_security_id,last_execution_window_id,last_effect_kind,last_effect_ordinal,last_effect_bundle_id,
             last_effect_bundle_version,last_effect_bundle_sha256)
            =(after_reservation.filled_amount,after_reservation.released_amount,after_reservation.remaining_amount,after_reservation.state,
              after_reservation.closed_at,after_reservation.row_version,after_reservation.projection_sha256,
              after_reservation.last_decision_batch_id,after_reservation.last_decision_batch_version,after_reservation.last_decision_batch_sha256,
              after_reservation.last_unit_id,after_reservation.last_unit_version,after_reservation.last_unit_sha256,
              after_reservation.last_candidate_id,after_reservation.last_security_id,after_reservation.last_execution_window_id,
              after_reservation.last_effect_kind,after_reservation.last_effect_ordinal,after_reservation.last_effect_bundle_id,
              after_reservation.last_effect_bundle_version,after_reservation.last_effect_bundle_sha256)
        WHERE (r.tenant_id,r.reservation_id)=(p_tenant,before_reservation.reservation_id) AND r IS NOT DISTINCT FROM before_reservation
        RETURNING r.* INTO STRICT read_reservation;
        IF read_reservation IS DISTINCT FROM after_reservation THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        closed_reservations:=array_append(closed_reservations,read_reservation);
    END LOOP;

    after_cash:=draft.cash_after;
    after_cash.last_effect_bundle_sha256:=effect.effect_bundle_sha256;
    after_cash.projection_sha256:=dayu_shadow_execution._buy_fill_cash_projection_sha256_v1(after_cash);
    UPDATE dayu_platform.shadow_cash_accounts c SET
        (balance_minor,reserved_minor,ledger_cursor,row_version,projection_sha256,last_decision_batch_id,last_decision_batch_version,
         last_decision_batch_sha256,last_unit_id,last_unit_version,last_unit_sha256,last_candidate_id,last_security_id,
         last_execution_window_id,last_effect_kind,last_effect_ordinal,last_effect_bundle_id,last_effect_bundle_version,last_effect_bundle_sha256)
        =(after_cash.balance_minor,after_cash.reserved_minor,after_cash.ledger_cursor,after_cash.row_version,after_cash.projection_sha256,
          after_cash.last_decision_batch_id,after_cash.last_decision_batch_version,after_cash.last_decision_batch_sha256,
          after_cash.last_unit_id,after_cash.last_unit_version,after_cash.last_unit_sha256,after_cash.last_candidate_id,
          after_cash.last_security_id,after_cash.last_execution_window_id,after_cash.last_effect_kind,after_cash.last_effect_ordinal,
          after_cash.last_effect_bundle_id,after_cash.last_effect_bundle_version,after_cash.last_effect_bundle_sha256)
    WHERE (c.tenant_id,c.cash_account_id)=(p_tenant,before_cash.cash_account_id) AND c IS NOT DISTINCT FROM before_cash
    RETURNING c.* INTO STRICT read_cash;

    after_lot:=draft.lot_after;
    after_lot.last_effect_bundle_sha256:=effect.effect_bundle_sha256;
    after_lot.projection_sha256:=dayu_platform._economic_hash_v1_internal('DAYU_LOT_FULL_PROJECTION_V1',
        convert_to(dayu_platform._economic_q017_hash_json_v1_internal(after_lot),'UTF8'));
    UPDATE dayu_platform.shadow_position_lots l SET
        (settled_quantity,reserved_quantity,row_version,projection_sha256,last_decision_batch_id,last_decision_batch_version,
         last_decision_batch_sha256,last_unit_id,last_unit_version,last_unit_sha256,last_candidate_id,last_security_id,
         last_execution_window_id,last_effect_kind,last_effect_ordinal,last_effect_bundle_id,last_effect_bundle_version,last_effect_bundle_sha256)
        =(after_lot.settled_quantity,after_lot.reserved_quantity,after_lot.row_version,after_lot.projection_sha256,
          after_lot.last_decision_batch_id,after_lot.last_decision_batch_version,after_lot.last_decision_batch_sha256,
          after_lot.last_unit_id,after_lot.last_unit_version,after_lot.last_unit_sha256,after_lot.last_candidate_id,
          after_lot.last_security_id,after_lot.last_execution_window_id,after_lot.last_effect_kind,after_lot.last_effect_ordinal,
          after_lot.last_effect_bundle_id,after_lot.last_effect_bundle_version,after_lot.last_effect_bundle_sha256)
    WHERE (l.tenant_id,l.lot_id)=(p_tenant,before_lot.lot_id) AND l IS NOT DISTINCT FROM before_lot
    RETURNING l.* INTO STRICT read_lot;

    IF (read_cash,read_lot) IS DISTINCT FROM (after_cash,after_lot) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    lot_observation:=dayu_platform._append_shadow_projection_receipt_v1_internal(
        p_tenant,origin.portfolio_id,origin.portfolio_version,'LOT',after_lot.lot_id,
        operation_key,'FILL',draft.operation_bytes,stamp);
    IF (lot_observation.observed_row_version,lot_observation.observed_projection_sha256)
       IS DISTINCT FROM (after_lot.row_version,after_lot.projection_sha256) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;

    FOREACH after_reservation IN ARRAY closed_reservations LOOP
        reservation_observation:=dayu_platform._append_shadow_projection_receipt_v1_internal(
            p_tenant,origin.portfolio_id,origin.portfolio_version,'RESERVATION',after_reservation.reservation_id,
            operation_key,'FILL',draft.operation_bytes,stamp);
        IF (reservation_observation.observed_row_version,reservation_observation.observed_projection_sha256)
           IS DISTINCT FROM (after_reservation.row_version,after_reservation.projection_sha256) THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
        reservation_observations:=array_append(reservation_observations,reservation_observation);
    END LOOP;

    IF dayu_shadow_execution._verify_sell_fill_t0_ledger_v1(effect) IS DISTINCT FROM transactions THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    result:=dayu_shadow_execution._sell_admission_job_result_v1(q,effect,transactions,false);
    PERFORM dayu_shadow_execution._validate_commit_v1(q,result);
    PERFORM dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    after_portfolio:=before_portfolio;
    after_portfolio.head_economic_commit_ordinal:=anchor.authority_commit_ordinal;
    after_portfolio.head_economic_manifest_root_sha256:=anchor.authority_manifest_root_sha256;
    after_portfolio.head_economic_commit_sha256:=anchor.authority_commit_sha256;
    after_portfolio.row_version:=before_portfolio.row_version+1;
    UPDATE dayu_platform.shadow_portfolios p SET
        (head_economic_commit_ordinal,head_economic_manifest_root_sha256,head_economic_commit_sha256,row_version)
        =(after_portfolio.head_economic_commit_ordinal,after_portfolio.head_economic_manifest_root_sha256,
          after_portfolio.head_economic_commit_sha256,after_portfolio.row_version)
    WHERE (p.tenant_id,p.portfolio_id,p.portfolio_version)=(p_tenant,before_portfolio.portfolio_id,before_portfolio.portfolio_version)
        AND p IS NOT DISTINCT FROM before_portfolio RETURNING p.* INTO STRICT read_portfolio;
    IF read_portfolio IS DISTINCT FROM after_portfolio THEN RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid; END IF;
    INSERT INTO dayu_shadow_execution.sell_fill_t0_replay_v1 VALUES (
        p_tenant,p_request,q.request_record_sha256,config.config_hash,draft.operation_bytes,
        anchor,lot_observation,reservation_observations,result);
    RETURN result;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

CREATE FUNCTION dayu_shadow_execution._read_sell_fill_t0_commit_v1(
    p_request dayu_shadow_execution.shadow_execution_requests,p_retained dayu_shadow_execution.sell_fill_t0_replay_v1,
    p_config_hash character
) RETURNS dayu_shadow_execution.shadow_commit_result_v1
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    effect dayu_platform.execution_effect_bundles;
    effect_ref dayu_shadow_execution.economic_effect_ref_v1:=(p_retained.result).effects[1];
    observation dayu_platform.shadow_projection_receipts;
    observed dayu_platform.shadow_projection_receipts;
    result dayu_shadow_execution.shadow_commit_result_v1;
    transactions dayu_platform.shadow_ledger_transactions[];
    invalid constant text:='SHADOW_SELL_FILL_T0_REPLAY_INVALID';
BEGIN
    IF (p_retained.tenant_id,p_retained.request_id,p_retained.request_record_sha256,p_retained.config_hash)
        IS DISTINCT FROM (p_request.tenant_id,p_request.request_id,p_request.request_record_sha256,p_config_hash)
       OR cardinality((p_retained.result).effects) IS DISTINCT FROM 1 THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    SELECT e.* INTO STRICT effect FROM dayu_platform.execution_effect_bundles e
    WHERE (e.tenant_id,e.execution_effect_bundle_id,e.effect_bundle_version,e.effect_bundle_sha256,e.effect_kind)
        =(p_request.tenant_id,effect_ref.effect_id,effect_ref.effect_version,effect_ref.effect_sha256,'FILL');
    IF effect.effect_bundle_sha256 IS DISTINCT FROM dayu_platform._economic_hash_v1_internal(
            'DAYU_EFFECT_BUNDLE_SOURCE_V1',convert_to(dayu_platform._economic_q066_hash_json_v1_internal(effect),'UTF8')) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    IF (p_retained.economic_anchor).subject_kind IS DISTINCT FROM 'ECONOMIC_COMMIT'
       OR (p_retained.lot_observation).subject_kind IS DISTINCT FROM 'LOT'
       OR cardinality(p_retained.reservation_observations) IS DISTINCT FROM effect.expected_reservation_delta_count
       OR EXISTS (SELECT 1 FROM unnest(p_retained.reservation_observations) r WHERE r.subject_kind IS DISTINCT FROM 'RESERVATION')
       OR ARRAY(SELECT r.reservation_id FROM unnest(p_retained.reservation_observations) r) IS DISTINCT FROM
          ARRAY(SELECT (r.value->'identity'->>'reservation_id')::uuid
              FROM jsonb_array_elements(convert_from(effect.child_manifest_bytes,'UTF8')::jsonb->'families'->'reservation_deltas')
              WITH ORDINALITY r(value,ordinal) ORDER BY r.ordinal) THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    FOREACH observation IN ARRAY ARRAY[p_retained.economic_anchor,p_retained.lot_observation]||p_retained.reservation_observations LOOP
        -- 历史回读先要求回执存在，避免把缺失历史当成首次写入。
        SELECT r.* INTO STRICT observed FROM dayu_platform.shadow_projection_receipts r
        WHERE (r.tenant_id,r.projection_receipt_id,r.projection_receipt_version,r.projection_receipt_sha256,
               r.economic_commit_ordinal,r.economic_manifest_root_sha256,r.economic_commit_sha256)
            =(effect.tenant_id,observation.projection_receipt_id,observation.projection_receipt_version,
              observation.projection_receipt_sha256,effect.economic_commit_ordinal,effect.economic_manifest_root_sha256,
              effect.economic_commit_sha256);
        IF observed IS DISTINCT FROM observation OR dayu_platform._append_shadow_projection_receipt_v1_internal(
            effect.tenant_id,effect.portfolio_id,effect.portfolio_version,observation.subject_kind,
            COALESCE(observation.lot_id,observation.reservation_id),effect.effect_key_sha256,'FILL',
            p_retained.operation_bytes,effect.created_at) IS DISTINCT FROM observation THEN
            RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
        END IF;
    END LOOP;
    transactions:=dayu_shadow_execution._verify_sell_fill_t0_ledger_v1(effect);
    result:=dayu_shadow_execution._sell_admission_job_result_v1(p_request,effect,transactions,false);
    IF result IS DISTINCT FROM p_retained.result THEN
        RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
    END IF;
    PERFORM dayu_shadow_execution._validate_commit_v1(p_request,result);
    result.replayed:=true;
    RETURN result;
EXCEPTION WHEN no_data_found OR too_many_rows THEN
    RAISE EXCEPTION USING ERRCODE='23514',MESSAGE=invalid;
END;
$body$;

-- 生产候选入口只从已经认证的原调用链进入，首次读取仍要求完整新窗口来源。
CREATE FUNCTION dayu_shadow_execution._execute_locked_sell_fill_t0_v1(
    p_tenant uuid,p_request uuid,p_job uuid,p_attempt uuid,p_fence bigint
) RETURNS dayu_shadow_execution.shadow_commit_result_v1
LANGUAGE plpgsql VOLATILE SECURITY INVOKER
SET search_path=pg_catalog,pg_temp SET row_security=on SET TimeZone='UTC'
AS $body$
DECLARE
    candidate dayu_shadow_execution.sell_fill_candidate_plan_v1;
BEGIN
    PERFORM dayu_shadow_execution._recheck_locked_execution_claim_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    IF NOT EXISTS (SELECT 1 FROM dayu_shadow_execution.sell_fill_t0_replay_v1 r
                   WHERE (r.tenant_id,r.request_id)=(p_tenant,p_request)) THEN
        candidate:=dayu_shadow_execution._plan_sell_fill_candidate_v1(p_tenant,p_request,p_job,p_attempt,p_fence);
    END IF;
    RETURN dayu_shadow_execution._write_sell_fill_t0_v1(
        p_tenant,p_request,p_job,p_attempt,p_fence,candidate);
END;
$body$;

ALTER FUNCTION dayu_shadow_execution._verify_sell_fill_t0_ledger_v1(dayu_platform.execution_effect_bundles)
    OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._read_sell_fill_t0_commit_v1(dayu_shadow_execution.shadow_execution_requests,
    dayu_shadow_execution.sell_fill_t0_replay_v1,character) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._write_sell_fill_t0_v1(uuid,uuid,uuid,uuid,bigint,
    dayu_shadow_execution.sell_fill_candidate_plan_v1) OWNER TO dayu_platform_function_owner;
ALTER FUNCTION dayu_shadow_execution._execute_locked_sell_fill_t0_v1(uuid,uuid,uuid,uuid,bigint)
    OWNER TO dayu_platform_function_owner;
REVOKE ALL ON FUNCTION dayu_shadow_execution._verify_sell_fill_t0_ledger_v1(dayu_platform.execution_effect_bundles),
    dayu_shadow_execution._read_sell_fill_t0_commit_v1(dayu_shadow_execution.shadow_execution_requests,
        dayu_shadow_execution.sell_fill_t0_replay_v1,character),
    dayu_shadow_execution._write_sell_fill_t0_v1(uuid,uuid,uuid,uuid,bigint,dayu_shadow_execution.sell_fill_candidate_plan_v1),
    dayu_shadow_execution._execute_locked_sell_fill_t0_v1(uuid,uuid,uuid,uuid,bigint)
    FROM PUBLIC,dayu_platform_app,dayu_platform_audit,dayu_platform_system_executor,dayu_shadow_fill_publisher;
